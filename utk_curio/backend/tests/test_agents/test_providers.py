"""Tests for the provider-neutral chat-completion port (Feature 4).

The three backends are dispatched by ``api_type``; the provider SDKs are
monkeypatched so the tests assert routing + config wiring without network calls.
"""

from __future__ import annotations

import sys
import types

import pytest

from utk_curio.backend.app.agents.infrastructure.providers import (
    ProviderConfig,
    run_chat_completion,
)


def _cfg(**kw):
    base = dict(api_key="k", api_type="openai_compatible", base_url="", model="m")
    base.update(kw)
    return ProviderConfig(**base)


#: The longest reply Anthropic's Models API lists for each model here: what
#: an Anthropic request that asks for no limit of its own carries.
LISTED = 128_000


class _AnthropicStream:
    """What a fake ``messages.stream`` gives: the text blocks of *message*,
    then *message* itself as the stream's final message."""

    def __init__(self, message):
        self.message = message
        self.text_stream = iter([getattr(block, "text", "") for block in getattr(message, "content", None) or []
                                 if getattr(block, "type", "text") == "text"])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


def _fake_anthropic_client(answer, sent: list | None = None):
    """A fake client of Anthropic's SDK whose every request, whole
    (``messages.create``) or streamed (``messages.stream``, as a request
    with no limit of its own is sent), ``answer(**request)`` answers, each
    kept in *sent* as ``(how, max_tokens)``. Its Models API lists
    :data:`LISTED` as each model's longest reply (``models.retrieve``), on a
    copy of the client with other settings (``with_options``), which is the
    client itself."""
    sent = [] if sent is None else sent

    def _create(**request):
        sent.append(("create", request.get("max_tokens")))
        return answer(**request)

    def _stream(**request):
        sent.append(("stream", request.get("max_tokens")))
        return _AnthropicStream(answer(**request))

    client = types.SimpleNamespace(
        messages=types.SimpleNamespace(create=_create, stream=_stream),
        models=types.SimpleNamespace(
            retrieve=lambda model, **settings: types.SimpleNamespace(id=model, max_tokens=LISTED)),
    )
    client.with_options = lambda **settings: client
    return client


def _openai_answer(asked: dict, *, content=None, tool_calls=None, finish_reason="stop", usage=None):
    """What an OpenAI-compatible server answers the request *asked*: a
    completion when it is not streamed; when it is, its chunks: the text, each
    call whole, the finish reason, then the usage."""
    if not asked.get("stream"):
        message = types.SimpleNamespace(content=content, tool_calls=tool_calls)
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=message, finish_reason=finish_reason)], usage=usage)

    def _chunk(delta=None, finish=None):
        delta = types.SimpleNamespace(**{"content": None, "tool_calls": None, **(delta or {})})
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(delta=delta, finish_reason=finish)], usage=None)

    chunks = [_chunk({"content": content})] if content is not None else []
    for index, call in enumerate(tool_calls or []):
        chunks.append(_chunk({"tool_calls": [types.SimpleNamespace(
            index=index, id=call.id,
            function=types.SimpleNamespace(name=call.function.name, arguments=call.function.arguments))]}))
    chunks.append(_chunk(finish=finish_reason))
    chunks.append(types.SimpleNamespace(choices=[], usage=usage))
    return iter(chunks)


class TestOpenAICompatible:
    def test_dispatch_wires_model_messages_and_base_url(self, monkeypatch):
        seen = {}

        def _create(model, messages, **asked):
            seen["model"] = model
            seen["messages"] = messages
            return _openai_answer(asked, content="hello")

        class FakeOpenAI:
            def __init__(self, **kwargs):
                seen["kwargs"] = kwargs
                self.chat = types.SimpleNamespace(
                    completions=types.SimpleNamespace(create=_create)
                )

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        msgs = [{"role": "user", "content": "hi"}]
        out = run_chat_completion(
            _cfg(api_key="sk-1", base_url="https://llm.example.org/v1", model="llama4-nim"),
            msgs,
        )
        assert out == "hello"
        assert seen["model"] == "llama4-nim"
        assert seen["messages"] == msgs
        assert seen["kwargs"]["api_key"] == "sk-1"
        assert seen["kwargs"]["base_url"] == "https://llm.example.org/v1"

    def test_missing_key_falls_back_to_no_key_and_omits_base_url(self, monkeypatch):
        seen = {}

        class FakeOpenAI:
            def __init__(self, **kwargs):
                seen["kwargs"] = kwargs
                self.chat = types.SimpleNamespace(
                    completions=types.SimpleNamespace(
                        create=lambda model, messages, **asked: _openai_answer(asked, content="x")
                    )
                )

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        run_chat_completion(_cfg(api_key="", base_url=""), [{"role": "user", "content": "hi"}])
        assert seen["kwargs"]["api_key"] == "no-key"
        assert "base_url" not in seen["kwargs"]  # omitted when unset


class TestAnthropic:
    def test_splits_system_and_returns_first_block(self, monkeypatch):
        seen = {}
        sent: list = []

        def _create(model, system, messages, max_tokens):
            seen.update(model=model, system=system, messages=messages, max_tokens=max_tokens)
            return types.SimpleNamespace(content=[types.SimpleNamespace(text="claude-reply")])

        fake = types.ModuleType("anthropic")
        fake.NOT_GIVEN = object()
        fake.Anthropic = lambda **kw: _fake_anthropic_client(_create, sent)
        monkeypatch.setitem(sys.modules, "anthropic", fake)

        msgs = [
            {"role": "system", "content": "be terse"},
            {"role": "user", "content": "hi"},
        ]
        out = run_chat_completion(_cfg(api_type="anthropic", model="claude-x"), msgs)
        assert out == "claude-reply"
        assert seen["system"] == "be terse"
        assert seen["messages"] == [{"role": "user", "content": "hi"}]  # system removed
        # No limit asked for: the model's longest reply, which the SDK sends only as a stream.
        assert (seen["max_tokens"], sent) == (LISTED, [("stream", LISTED)])

    def test_no_system_uses_not_given(self, monkeypatch):
        sentinel = object()
        seen = {}

        def _create(model, system, messages, max_tokens):
            seen["system"] = system
            return types.SimpleNamespace(content=[types.SimpleNamespace(text="ok")])

        fake = types.ModuleType("anthropic")
        fake.NOT_GIVEN = sentinel
        fake.Anthropic = lambda **kw: _fake_anthropic_client(_create)
        monkeypatch.setitem(sys.modules, "anthropic", fake)
        run_chat_completion(_cfg(api_type="anthropic"), [{"role": "user", "content": "hi"}])
        assert seen["system"] is sentinel


class TestGemini:
    """Gemini through its own SDK, google-genai, over a mock transport
    (``_support/gemini_transport.py``): what each request carries on the
    wire."""

    def test_dispatch_sends_the_key_the_system_instruction_and_the_conversation(self, monkeypatch):
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "gemini-reply"})))
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "mid"},
            {"role": "user", "content": "last"},
        ]
        out = run_chat_completion(_cfg(api_type="gemini", api_key="gk", model="gemini-x"), msgs)
        assert out == "gemini-reply"
        (request,) = requests
        assert gemini.key(request) == "gk"
        assert (request.method, str(request.url)) == (
            "POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent")
        sent = gemini.body(request)
        assert sent["systemInstruction"]["parts"] == [{"text": "sys"}]
        # The whole conversation, the assistant's turn as the model's.
        assert sent["contents"] == [
            {"role": "user", "parts": [{"text": "first"}]},
            {"role": "model", "parts": [{"text": "mid"}]},
            {"role": "user", "parts": [{"text": "last"}]},
        ]

    def test_a_request_goes_out_on_its_key_in_its_header_alone(self, monkeypatch):
        """The key is the request's ``x-goog-api-key`` header and nowhere
        else: not in its URL, which errors and logs may print, nor in what it
        sends."""
        from utk_curio.backend.tests._support import gemini_transport as gemini

        key = "key-that-stays-in-its-header"
        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        run_chat_completion(_cfg(api_type="gemini", api_key=key, model="gemini-x"),
                            [{"role": "user", "content": "hi"}])
        (request,) = requests
        assert gemini.key(request) == key
        assert key not in str(request.url) and "key" not in request.url.params
        assert key not in request.content.decode("utf-8")
        assert [name for name, value in request.headers.items() if key in value] == ["x-goog-api-key"]

    def test_a_configuration_with_no_key_sends_none_of_the_servers(self, monkeypatch):
        """A configuration with no key goes out on a key Google refuses,
        never on one of the server's environment, which the SDK reads when
        it is given none."""
        from utk_curio.backend.tests._support import gemini_transport as gemini

        monkeypatch.setenv("GOOGLE_API_KEY", "key-of-the-servers-environment")
        monkeypatch.setenv("GEMINI_API_KEY", "key-of-the-servers-environment")
        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        run_chat_completion(_cfg(api_type="gemini", api_key="", model="gemini-x"),
                            [{"role": "user", "content": "hi"}])
        (request,) = requests
        assert gemini.key(request) == "no-key"

    def test_no_setting_of_the_servers_environment_moves_a_request(self, monkeypatch, tmp_path):
        """Whatever the server's environment sets for google-genai, a
        request goes to the Gemini API's own address on its configuration's
        key, and on nothing else: not Vertex AI (or the Gemini platform) with
        its project and location, not another base URL, and not the
        application default credentials, which would add an
        ``authorization`` header. The credentials file holds no credential,
        so a read of it fails rather than reach Google."""
        from utk_curio.backend.tests._support import gemini_transport as gemini

        credentials = tmp_path / "credentials.json"
        credentials.write_text('{"type": "not-a-credential"}', encoding="utf-8")
        for name, value in {
            "GOOGLE_GENAI_USE_VERTEXAI": "true",
            "GOOGLE_GENAI_USE_ENTERPRISE": "true",
            "GOOGLE_CLOUD_PROJECT": "project-of-the-servers-environment",
            "GOOGLE_CLOUD_LOCATION": "us-central1",
            "GOOGLE_GEMINI_BASE_URL": "https://gemini.elsewhere.invalid/",
            "GOOGLE_APPLICATION_CREDENTIALS": str(credentials),
            "GOOGLE_API_KEY": "key-of-the-servers-environment",
            "GEMINI_API_KEY": "key-of-the-servers-environment",
        }.items():
            monkeypatch.setenv(name, value)
        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        for key, sent in (("key-of-the-configuration", "key-of-the-configuration"), ("", "no-key")):
            out = run_chat_completion(_cfg(api_type="gemini", api_key=key, model="gemini-x"),
                                      [{"role": "user", "content": "hi"}])
            assert out == "ok"
            request = requests[-1]
            assert (request.method, request.url.scheme, request.url.host, request.url.path) == (
                "POST", "https", "generativelanguage.googleapis.com", "/v1beta/models/gemini-x:generateContent")
            assert gemini.key(request) == sent
            assert "authorization" not in request.headers
        assert len(requests) == 2


class TestProviderConfig:
    def test_is_frozen(self):
        cfg = _cfg()
        with pytest.raises(Exception):
            cfg.model = "other"  # type: ignore[misc]


class TestStreaming:
    """stream_chat_completion yields reply deltas per backend (memo dev/22)."""

    def test_openai_compatible_streams_deltas(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_completion

        seen = {}

        def _chunk(text, finish=None):
            return t.SimpleNamespace(choices=[t.SimpleNamespace(
                delta=t.SimpleNamespace(content=text), finish_reason=finish)])

        def _create(model, messages, stream, **kwargs):
            seen["model"], seen["messages"], seen["stream"] = model, messages, stream
            # A stream ends with its finish reason, as a server ends one.
            return iter([_chunk("he"), _chunk(None), _chunk("llo"), _chunk(None, "stop")])

        class FakeOpenAI:
            def __init__(self, **kwargs):
                seen["kwargs"] = kwargs
                self.chat = t.SimpleNamespace(completions=t.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        msgs = [{"role": "user", "content": "hi"}]
        out = list(stream_chat_completion(_cfg(model="llama4-nim"), msgs))
        assert out == ["he", "llo"]  # empty deltas skipped
        assert seen["stream"] is True
        assert seen["messages"] == msgs

    def test_anthropic_streams_text_events(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_completion

        seen = {}

        class FakeStream:
            text_stream = iter(["a", "", "b"])
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        class FakeClient:
            def __init__(self, api_key, base_url):
                seen["api_key"], seen["base_url"] = api_key, base_url
                self.messages = t.SimpleNamespace(stream=self._stream)
            def _stream(self, model, system, messages, max_tokens):
                seen["model"], seen["system"], seen["messages"] = model, system, messages
                return FakeStream()

        fake_mod = t.SimpleNamespace(Anthropic=FakeClient, NOT_GIVEN="NOT_GIVEN")
        monkeypatch.setitem(sys.modules, "anthropic", fake_mod)
        out = list(
            stream_chat_completion(
                _cfg(api_type="anthropic", model="c"),
                [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            )
        )
        assert out == ["a", "b"]
        assert seen["system"] == "sys"
        assert seen["messages"] == [{"role": "user", "content": "hi"}]
        # A user's own configuration goes to Anthropic's own API, named.
        assert seen["base_url"] == "https://api.anthropic.com/"

    def test_stopping_iteration_stops_consumption(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_completion

        produced = []

        def _chunks():
            for i in range(100):
                produced.append(i)
                yield t.SimpleNamespace(
                    choices=[t.SimpleNamespace(delta=t.SimpleNamespace(content=f"c{i}"))]
                )

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = t.SimpleNamespace(
                    completions=t.SimpleNamespace(create=lambda **kwargs: _chunks())
                )

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        gen = stream_chat_completion(_cfg(), [{"role": "user", "content": "hi"}])
        assert next(gen) == "c0"
        gen.close()
        assert len(produced) <= 2  # generator close stops the provider stream


class TestMaxOutputTokens:
    """A request's own limit reaches each provider call. A request with none
    sends none, but on Anthropic, whose requests carry its model's longest
    reply."""

    def test_openai_compatible_run_and_stream(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import (
            run_chat_completion,
            stream_chat_completion,
        )

        seen = {}

        def _create(**kwargs):
            seen.update(kwargs)
            return _openai_answer(kwargs, content="x")

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = t.SimpleNamespace(completions=t.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        msgs = [{"role": "user", "content": "hi"}]
        run_chat_completion(_cfg(), msgs, max_output_tokens=512)
        assert seen["max_tokens"] == 512
        seen.clear()
        list(stream_chat_completion(_cfg(), msgs, max_output_tokens=256))
        assert seen["max_tokens"] == 256
        seen.clear()
        run_chat_completion(_cfg(), msgs)  # unset → provider default (no kwarg)
        assert "max_tokens" not in seen

    def test_anthropic_uses_the_requests_limit_or_its_models_longest_reply(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_completion

        seen = {}
        sent: list = []

        def _create(model, system, messages, max_tokens):
            seen["max_tokens"] = max_tokens
            return t.SimpleNamespace(content=[t.SimpleNamespace(text="x")])

        # Made with its key and its base URL alone: no HTTP client of Curio's.
        monkeypatch.setitem(sys.modules, "anthropic", t.SimpleNamespace(
            Anthropic=lambda api_key, base_url: _fake_anthropic_client(_create, sent), NOT_GIVEN="NG"))
        run_chat_completion(_cfg(api_type="anthropic"), [{"role": "user", "content": "hi"}], max_output_tokens=999)
        assert seen["max_tokens"] == 999
        run_chat_completion(_cfg(api_type="anthropic"), [{"role": "user", "content": "hi"}])
        assert seen["max_tokens"] == LISTED
        assert sent == [("create", 999), ("stream", LISTED)]

class TestUsageCapture:
    """Actual token usage flows into the caller's sink (memo dev/37)."""

    def test_openai_non_stream_and_stream_usage(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import (
            run_chat_completion,
            stream_chat_completion,
        )

        usage_obj = t.SimpleNamespace(prompt_tokens=11, completion_tokens=7)

        def _create(**kwargs):
            if kwargs.get("stream"):
                assert kwargs["stream_options"] == {"include_usage": True}
                final = t.SimpleNamespace(choices=[], usage=usage_obj)
                delta = t.SimpleNamespace(
                    choices=[t.SimpleNamespace(delta=t.SimpleNamespace(content="x"), finish_reason="stop")],
                    usage=None,
                )
                return iter([delta, final])
            return t.SimpleNamespace(
                choices=[t.SimpleNamespace(message=t.SimpleNamespace(content="x"))],
                usage=usage_obj,
            )

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = t.SimpleNamespace(completions=t.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        msgs = [{"role": "user", "content": "hi"}]
        sink = {}
        run_chat_completion(_cfg(), msgs, usage_out=sink)
        assert sink == {"inputTokens": 11, "outputTokens": 7}
        sink = {}
        assert list(stream_chat_completion(_cfg(), msgs, usage_out=sink)) == ["x"]
        assert sink == {"inputTokens": 11, "outputTokens": 7}

    def test_anthropic_stream_usage_from_final_message(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_completion

        class FakeStream:
            text_stream = iter(["a"])
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def get_final_message(self):
                return t.SimpleNamespace(usage=t.SimpleNamespace(input_tokens=3, output_tokens=5))

        class FakeClient:
            def __init__(self, api_key, base_url):
                self.messages = t.SimpleNamespace(stream=lambda **kw: FakeStream())

        monkeypatch.setitem(
            sys.modules, "anthropic", t.SimpleNamespace(Anthropic=FakeClient, NOT_GIVEN="NG")
        )
        sink = {}
        out = list(
            stream_chat_completion(
                _cfg(api_type="anthropic"), [{"role": "user", "content": "hi"}], usage_out=sink
            )
        )
        assert out == ["a"]
        assert sink == {"inputTokens": 3, "outputTokens": 5}

    def test_missing_usage_leaves_sink_empty(self, monkeypatch):
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_completion

        def _create(**kwargs):
            return _openai_answer(kwargs, content="x", usage=None)

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = t.SimpleNamespace(completions=t.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        sink = {}
        run_chat_completion(_cfg(), [{"role": "user", "content": "hi"}], usage_out=sink)
        assert sink == {}

    def test_a_stream_its_caller_stopped_gives_the_usage_its_server_had_reported(self, monkeypatch):
        """A caller that stops reading, as the turn loop does on a Stop, ends
        the stream at its last piece. A server that reports its usage with
        every chunk, as vLLM's continuous usage stats do, had counted the
        input and that piece by then. That is the turn's usage, which the
        turn loop adds to its total and settles in the ledger, not nothing."""
        import types as t
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_turn

        pulled = []

        def _chunks():
            for count, text in enumerate(["The ", "parks ", "are in the loader."], start=1):
                pulled.append(text)
                yield t.SimpleNamespace(
                    choices=[t.SimpleNamespace(delta=t.SimpleNamespace(content=text), finish_reason=None)],
                    usage=t.SimpleNamespace(prompt_tokens=500, completion_tokens=count),
                )

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = t.SimpleNamespace(completions=t.SimpleNamespace(create=lambda **kwargs: _chunks()))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        sink = {}
        events = stream_chat_turn(_cfg(), [{"role": "user", "content": "hi"}], usage_out=sink)
        assert next(events) == "The "
        events.close()

        assert pulled == ["The "]  # the server was read no further than the piece shown
        assert sink == {"inputTokens": 500, "outputTokens": 1}


# ---------------------------------------------------------------------------
# The typed turn: system slots per provider, cache usage, and the shim
# ---------------------------------------------------------------------------

from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.infrastructure.providers import (
    ChatTurn,
    run_chat_turn,
    stream_chat_completion,
    stream_chat_turn,
)


def _slotted():
    """A system turn the way a run builds it, then the conversation."""
    system = contracts.system_message(contracts.compose_system(
        preamble="PREAMBLE", instruction="INSTRUCTION", configuration="SETTINGS",
        tool_protocol="TOOLS", runtime=("ROSTER",),
    ))
    return [system, {"role": "user", "content": "hi"}]


class TestTheSystemTurnPerProvider:
    def test_the_message_carries_its_slots_and_the_joined_text(self):
        system = _slotted()[0]
        assert system["content"] == "PREAMBLE\n\nINSTRUCTION\n\nSETTINGS\n\nTOOLS\n\nROSTER"
        assert [s["kind"] for s in system["slots"]] == [
            "preamble", "instruction", "configuration", "tool-protocol", "runtime",
        ]

    def test_anthropic_gets_a_block_per_slot_with_the_preamble_cacheable(self, monkeypatch):
        seen = {}
        sent: list = []

        def _create(model, system, messages, max_tokens):
            seen.update(system=system, messages=messages)
            return types.SimpleNamespace(
                content=[types.SimpleNamespace(type="text", text="ok")],
                usage=types.SimpleNamespace(input_tokens=10, output_tokens=4,
                                            cache_read_input_tokens=900, cache_creation_input_tokens=0),
            )

        fake = types.ModuleType("anthropic")
        fake.NOT_GIVEN = object()
        fake.Anthropic = lambda **kw: _fake_anthropic_client(_create, sent)
        monkeypatch.setitem(sys.modules, "anthropic", fake)
        sink = {}
        turn = run_chat_turn(_cfg(api_type="anthropic"), _slotted(), usage_out=sink)
        assert turn == ChatTurn(text="ok")
        assert sent == [("stream", LISTED)]
        assert seen["system"] == [
            {"type": "text", "text": "PREAMBLE", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "INSTRUCTION"},
            {"type": "text", "text": "SETTINGS"},
            {"type": "text", "text": "TOOLS"},
            {"type": "text", "text": "ROSTER"},
        ]
        assert seen["messages"] == [{"role": "user", "content": "hi"}]
        # Every input token is counted, the cached ones too.
        assert sink == {"inputTokens": 910, "outputTokens": 4, "cacheReadTokens": 900, "cacheWriteTokens": 0}

    def test_anthropic_streams_the_same_blocks_and_counts_a_cache_write(self, monkeypatch):
        seen = {}

        class FakeStream:
            text_stream = iter(["a"])
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def get_final_message(self):
                return types.SimpleNamespace(usage=types.SimpleNamespace(
                    input_tokens=10, output_tokens=2, cache_read_input_tokens=0,
                    cache_creation_input_tokens=900))

        def _stream(**kwargs):
            seen.update(kwargs)
            return FakeStream()

        fake = types.SimpleNamespace(
            Anthropic=lambda **kw: types.SimpleNamespace(messages=types.SimpleNamespace(stream=_stream)),
            NOT_GIVEN="NG",
        )
        monkeypatch.setitem(sys.modules, "anthropic", fake)
        sink = {}
        assert list(stream_chat_turn(_cfg(api_type="anthropic"), _slotted(), usage_out=sink)) == ["a"]
        assert seen["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert sink == {"inputTokens": 910, "outputTokens": 2, "cacheReadTokens": 0, "cacheWriteTokens": 900}

    def test_gemini_gets_a_list_of_system_instructions(self, monkeypatch):
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply(
            # A function-call part has no text: the reply's text is the other parts'.
            {"text": "he"}, {"functionCall": {"name": "node__read", "args": {}}}, {"text": "llo"},
            usage={"promptTokenCount": 50, "candidatesTokenCount": 3, "cachedContentTokenCount": 40},
        )))
        sink = {}
        turn = run_chat_turn(_cfg(api_type="gemini"), _slotted(), usage_out=sink)
        assert turn.text == "hello"
        (request,) = requests
        assert gemini.body(request)["systemInstruction"]["parts"] == [
            {"text": "PREAMBLE"}, {"text": "INSTRUCTION"}, {"text": "SETTINGS"}, {"text": "TOOLS"}, {"text": "ROSTER"},
        ]
        assert sink == {"inputTokens": 50, "outputTokens": 3, "cacheReadTokens": 40}

    def test_an_openai_compatible_server_gets_one_joined_system_message(self, monkeypatch):
        seen = {}

        def _create(**kwargs):
            seen.update(kwargs)
            return _openai_answer(
                kwargs, content=None, finish_reason="tool_calls",
                usage=types.SimpleNamespace(prompt_tokens=120, completion_tokens=6,
                                            prompt_tokens_details=types.SimpleNamespace(cached_tokens=100)),
            )

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
        sink = {}
        turn = run_chat_turn(_cfg(), _slotted(), usage_out=sink)
        # Some local chat templates reject several system messages; the slots stay home.
        assert seen["messages"] == [
            {"role": "system", "content": "PREAMBLE\n\nINSTRUCTION\n\nSETTINGS\n\nTOOLS\n\nROSTER"},
            {"role": "user", "content": "hi"},
        ]
        # A reply with no content is an empty text, not None.
        assert turn == ChatTurn(text="", stop_reason="tool_calls")
        assert sink == {"inputTokens": 120, "outputTokens": 6, "cacheReadTokens": 100}


class TestTheShim:
    def test_a_bare_string_is_a_text_turn(self):
        assert ChatTurn.of("reply") == ChatTurn(text="reply")
        turn = ChatTurn(text="x", stop_reason="stop")
        assert ChatTurn.of(turn) is turn
        assert ChatTurn.of(None) == ChatTurn(text="")

    def test_the_text_stream_leaves_out_other_events(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure import providers as providers_mod

        monkeypatch.setattr(providers_mod, "stream_chat_turn",
                            lambda *a, **k: iter(["a", object(), "b"]))
        assert list(stream_chat_completion(_cfg(), [])) == ["a", "b"]


# --- Native tools ------------------------------------------------------------

_TOOLS = [
    {"name": "node__read", "description": "Read one node.",
     "parameters": {"type": "object", "properties": {"nodeId": {"type": "string"}}}},
    {"name": "delegate", "description": "Delegate.",
     "parameters": {"type": "object", "properties": {
         "capability": {"type": "string", "enum": ["node.content.generate"]},
         "inputs": {"type": "object", "description": "What the delegate needs."},
     }, "required": ["capability"]}},
]

#: One native round: the model's call, its result, and the follow-up.
_NATIVE_ROUND = [
    {"role": "system", "content": "sys"},
    {"role": "user", "content": "go"},
    {"role": "assistant", "content": "Reading.", "tool_calls": [
        {"id": "c1", "name": "node__read", "arguments": {"nodeId": "n1"}},
        {"id": "c2", "name": "delegate", "arguments": {"capability": "node.content.generate"}},
    ]},
    {"role": "tool", "tool_call_id": "c1", "name": "node__read", "content": '{"id": "n1"}', "is_error": False},
    {"role": "tool", "tool_call_id": "c2", "name": "delegate", "content": "not run", "is_error": True},
]


class _Refusal(Exception):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def _fake_openai(monkeypatch, *, message=None, chunks=None, error=None):
    seen = {}

    def _create(**kwargs):
        seen.update(kwargs)
        if error is not None:
            raise error
        if chunks is not None:
            return iter(chunks)
        return _openai_answer(kwargs, content=message.content, tool_calls=message.tool_calls,
                              finish_reason="tool_calls")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=_create))

    monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
    return seen


def _openai_call(call_id, name, arguments):
    return types.SimpleNamespace(id=call_id, function=types.SimpleNamespace(name=name, arguments=arguments))


class TestNativeToolsOnOpenAI:
    def test_tools_and_the_choice_are_sent_and_calls_read_back(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            run_chat_turn,
        )

        message = types.SimpleNamespace(content=None, tool_calls=[
            _openai_call("c1", "node__read", '{"nodeId": "n1"}'),
            _openai_call("c2", "node__read", '{"nodeId": '),
        ])
        seen = _fake_openai(monkeypatch, message=message)
        turn = run_chat_turn(_cfg(), [{"role": "user", "content": "go"}], tools=_TOOLS, tool_choice="none")
        assert seen["tool_choice"] == "none"
        assert seen["tools"][0] == {"type": "function", "function": {
            "name": "node__read", "description": "Read one node.", "parameters": _TOOLS[0]["parameters"]}}
        assert turn.text == ""
        assert turn.tool_calls[0] == ToolCall("c1", "node__read", {"nodeId": "n1"})
        assert turn.tool_calls[1].error.startswith("the arguments are not valid JSON")

    def test_a_native_round_is_sent_in_openai_shape(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        seen = _fake_openai(monkeypatch, message=types.SimpleNamespace(content="ok", tool_calls=None))
        run_chat_turn(_cfg(), _NATIVE_ROUND, tools=_TOOLS)
        assert seen["messages"][2] == {"role": "assistant", "content": "Reading.", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "node__read", "arguments": '{"nodeId": "n1"}'}},
            {"id": "c2", "type": "function", "function": {
                "name": "delegate", "arguments": '{"capability": "node.content.generate"}'}},
        ]}
        assert seen["messages"][3:] == [
            {"role": "tool", "tool_call_id": "c1", "content": '{"id": "n1"}'},
            {"role": "tool", "tool_call_id": "c2", "content": "not run"},
        ]

    def test_without_tools_the_request_carries_none(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        seen = _fake_openai(monkeypatch, message=types.SimpleNamespace(
            content="hi", tool_calls=[_openai_call("c1", "node__read", "{}")]))
        turn = run_chat_turn(_cfg(), [{"role": "user", "content": "go"}])
        assert "tools" not in seen and "tool_choice" not in seen
        assert turn.tool_calls == ()

    def test_a_streamed_call_is_put_together_by_index(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            stream_chat_turn,
        )

        def _chunk(text=None, calls=None, finish=None):
            delta = types.SimpleNamespace(content=text, tool_calls=calls)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish)],
                                         usage=None)

        def _piece(index, call_id=None, name=None, arguments=None):
            return types.SimpleNamespace(index=index, id=call_id,
                                         function=types.SimpleNamespace(name=name, arguments=arguments))

        chunks = [
            _chunk("Reading."),
            _chunk(calls=[_piece(0, "c1", "node__read", '{"node')]),
            _chunk(calls=[_piece(0, None, None, 'Id": "n1"}')]),
            _chunk(calls=[_piece(1, "c2", "delegate", '{"capability": "node.content.generate"}')]),
            # A stream ends with its finish reason, as a server ends one.
            _chunk(finish="tool_calls"),
        ]
        seen = _fake_openai(monkeypatch, chunks=chunks)
        events = list(stream_chat_turn(_cfg(), [{"role": "user", "content": "go"}], tools=_TOOLS))
        assert seen["tools"] and seen["tool_choice"] == "auto"
        assert events == [
            "Reading.",
            ToolCall("c1", "node__read", {"nodeId": "n1"}),
            ToolCall("c2", "delegate", {"capability": "node.content.generate"}),
        ]

    @pytest.mark.parametrize("status", [400, 422])
    def test_a_refusal_of_the_tools_is_typed_and_keyless(self, monkeypatch, status):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            NativeToolsRefused,
            run_chat_turn,
            stream_chat_turn,
        )

        _fake_openai(monkeypatch, error=_Refusal("tools not supported for key sk-secret-000", status))
        config = _cfg(api_key="sk-secret-000")
        with pytest.raises(NativeToolsRefused) as refused:
            run_chat_turn(config, [{"role": "user", "content": "go"}], tools=_TOOLS)
        assert "sk-secret-000" not in str(refused.value) and "tools not supported" in str(refused.value)
        with pytest.raises(NativeToolsRefused):
            list(stream_chat_turn(config, [{"role": "user", "content": "go"}], tools=_TOOLS))

    def test_other_errors_and_requests_without_tools_raise_as_they_are(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        _fake_openai(monkeypatch, error=_Refusal("bad request", 400))
        with pytest.raises(_Refusal):
            run_chat_turn(_cfg(), [{"role": "user", "content": "go"}])
        _fake_openai(monkeypatch, error=_Refusal("server error", 500))
        with pytest.raises(_Refusal):
            run_chat_turn(_cfg(), [{"role": "user", "content": "go"}], tools=_TOOLS)


class TestNativeToolsOnAnthropic:
    def _fake(self, monkeypatch, content_blocks, *, stream_text=()):
        seen = {}

        class FakeStream:
            text_stream = iter(stream_text)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                return types.SimpleNamespace(content=content_blocks, usage=None)

        class FakeClient:
            def __init__(self, api_key, base_url):
                self.messages = types.SimpleNamespace(create=self._create, stream=self._stream)

            def _create(self, **kwargs):
                seen.update(kwargs)
                return types.SimpleNamespace(content=content_blocks, usage=None, stop_reason="tool_use")

            def _stream(self, **kwargs):
                seen.update(kwargs)
                return FakeStream()

        monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=FakeClient, NOT_GIVEN="NG"))
        return seen

    def test_tools_calls_and_results_in_anthropic_shape(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            run_chat_turn,
        )

        blocks = [types.SimpleNamespace(type="text", text="Reading."),
                  types.SimpleNamespace(type="tool_use", id="t1", name="node__read", input={"nodeId": "n1"})]
        seen = self._fake(monkeypatch, blocks)
        turn = run_chat_turn(_cfg(api_type="anthropic"), _NATIVE_ROUND, tools=_TOOLS, tool_choice="none")
        assert seen["tool_choice"] == {"type": "none"}
        assert seen["tools"][1] == {"name": "delegate", "description": "Delegate.",
                                    "input_schema": _TOOLS[1]["parameters"]}
        assert seen["messages"][1] == {"role": "assistant", "content": [
            {"type": "text", "text": "Reading."},
            {"type": "tool_use", "id": "c1", "name": "node__read", "input": {"nodeId": "n1"}},
            {"type": "tool_use", "id": "c2", "name": "delegate", "input": {"capability": "node.content.generate"}},
        ]}
        # One user turn answers both calls, the refused one flagged.
        assert seen["messages"][2:] == [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": '{"id": "n1"}'},
            {"type": "tool_result", "tool_use_id": "c2", "content": "not run", "is_error": True},
        ]}]
        assert (turn.text, turn.tool_calls) == ("Reading.", (ToolCall("t1", "node__read", {"nodeId": "n1"}),))

    def test_a_stream_ends_with_the_calls_of_the_final_message(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            stream_chat_turn,
        )

        blocks = [types.SimpleNamespace(type="tool_use", id="t1", name="node__read", input={})]
        seen = self._fake(monkeypatch, blocks, stream_text=["Read", "ing."])
        events = list(stream_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}], tools=_TOOLS))
        assert events == ["Read", "ing.", ToolCall("t1", "node__read", {})]
        assert seen["tool_choice"] == {"type": "auto"}


class TestNativeToolsOnGemini:
    """Native tools on Gemini, through its own SDK over a mock transport
    (``_support/gemini_transport.py``): the declarations, the calls and
    their results as they go out on the wire, and the calls read back."""

    def test_declarations_calls_and_responses_in_gemini_shape(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply(
            {"text": "Delegating."},
            {"functionCall": {"name": "delegate", "args": {
                "capability": "node.content.generate", "inputs": '{"intent": "load", "rows": 3.0}'}}},
        )))
        turn = run_chat_turn(_cfg(api_type="gemini"), _NATIVE_ROUND, tools=_TOOLS, tool_choice="none")
        (request,) = requests
        sent = gemini.body(request)
        (declarations,) = sent["tools"]
        delegate = declarations["functionDeclarations"][1]["parameters"]
        # Gemini has no open objects: inputs is offered as a JSON string.
        assert delegate["properties"]["inputs"]["type"] == "STRING"
        assert delegate["properties"]["capability"] == {
            "type": "STRING", "enum": ["node.content.generate"], "format": "enum"}
        assert sent["toolConfig"] == {"functionCallingConfig": {"mode": "NONE"}}
        assert sent["contents"][-2] == {"role": "model", "parts": [{"text": "Reading."},
            {"functionCall": {"name": "node__read", "args": {"nodeId": "n1"}}},
            {"functionCall": {"name": "delegate", "args": {"capability": "node.content.generate"}}}]}
        assert sent["contents"][-1] == {"role": "user", "parts": [
            {"functionResponse": {"name": "node__read", "response": {"result": '{"id": "n1"}'}}},
            {"functionResponse": {"name": "delegate", "response": {"error": "not run"}}}]}
        (made,) = turn.tool_calls
        assert turn.text == "Delegating."
        assert (made.name, made.arguments) == (
            "delegate", {"capability": "node.content.generate", "inputs": {"intent": "load", "rows": 3}})

    def test_the_sdk_takes_every_declaration_and_the_conversation(self, monkeypatch):
        """The real SDK, offline: every tool the registry offers, and a
        native round, go out on the wire without complaint, each tool a
        declaration of its own."""
        from utk_curio.backend.app.agents.application import tools
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        specs = tools.native_tools(list(tools.REGISTRY), ["node.content.generate"])
        turn = run_chat_turn(_cfg(api_type="gemini"), _NATIVE_ROUND, tools=specs, tool_choice="none")
        assert turn.text == "ok"
        (request,) = requests
        sent = gemini.body(request)
        (declarations,) = sent["tools"]
        assert [d["name"] for d in declarations["functionDeclarations"]] == [spec["name"] for spec in specs]
        assert [content["role"] for content in sent["contents"]] == ["user", "model", "user"]
        assert sent["toolConfig"] == {"functionCallingConfig": {"mode": "NONE"}}

    def test_a_refusal_is_read_from_the_code_gemini_errors_carry(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            NativeToolsRefused,
            run_chat_turn,
            stream_chat_turn,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        gemini.send_to(monkeypatch, lambda request: gemini.refused(
            400, "INVALID_ARGUMENT", "Function calling is not enabled for this model."))
        go = [{"role": "user", "content": "go"}]
        with pytest.raises(NativeToolsRefused, match="Function calling is not enabled"):
            run_chat_turn(_cfg(api_type="gemini"), go, tools=_TOOLS)
        with pytest.raises(NativeToolsRefused, match="Function calling is not enabled"):
            list(stream_chat_turn(_cfg(api_type="gemini"), go, tools=_TOOLS))

    @pytest.mark.parametrize("path", ["whole", "streamed"])
    def test_a_calls_thought_signature_goes_back_on_its_part(self, monkeypatch, path):
        """Gemini 3 refuses a call sent back without the thought signature
        the part it came in carried (a 400, which a run reads as a refusal
        of its tools, so the run goes fenced). The call keeps it, the run's
        conversation carries it to the next request (``tool_rounds``), and
        that request sends it back on the call's part, as it came; a call
        whose part carried none goes back with none."""
        import base64

        from utk_curio.backend.app.agents.application.tool_rounds import _RunConversation
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn, stream_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        def decoded(text: str) -> bytes:
            # Base64 in either of its alphabets: an SDK may write either, and Gemini takes both.
            return base64.b64decode(text.replace("-", "+").replace("_", "/") + "=" * (-len(text) % 4))

        signature = b"\x00the signature of a call\xff\n+/"
        first = gemini.reply(
            {"text": "Reading."},
            {"functionCall": {"name": "node__read", "args": {"nodeId": "n1"}},
             "thoughtSignature": base64.b64encode(signature).decode("ascii")},
            {"functionCall": {"name": "delegate", "args": {"capability": "node.content.generate"}}},
        )
        answers = iter([
            gemini.stream_of(first) if path == "streamed" else gemini.answered(first),
            gemini.answered(gemini.reply({"text": "There is one node."})),
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini", model="gemini-x")
        conversation = _RunConversation([{"role": "system", "content": "sys"}, {"role": "user", "content": "go"}],
                                        {"native_tools": _TOOLS})
        if path == "streamed":
            events = list(stream_chat_turn(cfg, conversation.messages, tools=_TOOLS))
            turn = ChatTurn(text="".join(e for e in events if isinstance(e, str)),
                            tool_calls=tuple(e for e in events if not isinstance(e, str)), stop_reason="STOP")
        else:
            turn = run_chat_turn(cfg, conversation.messages, tools=_TOOLS)
        assert [call.name for call in turn.tool_calls] == ["node__read", "delegate"]
        conversation.add_call_round(turn, {"type": "toolRequest", "tool": "node.read", "params": {"nodeId": "n1"}},
                                    "ok", '{"id": "n1"}', fenced_feedback={"role": "user", "content": "the node"})
        assert run_chat_turn(cfg, conversation.messages, tools=_TOOLS).text == "There is one node."
        assert len(requests) == 2
        model_turn = gemini.body(requests[1])["contents"][1]
        assert model_turn["role"] == "model"
        text, read, delegate = model_turn["parts"]
        assert text == {"text": "Reading."}
        assert read["functionCall"] == {"name": "node__read", "args": {"nodeId": "n1"}}
        assert decoded(read.get("thoughtSignature", "")) == signature
        assert delegate == {"functionCall": {"name": "delegate", "args": {"capability": "node.content.generate"}}}


#: Where an Anthropic request goes, by its configuration: whether it is a
#: section of ``--llm-endpoint-file`` and the ``base_url`` it holds; then the
#: host each request goes to, the path there before the SDK's own
#: (``/v1/...``), and the ``base_url`` the SDK's client is made with.
_ANTHROPIC_PLACES = [
    (True, "https://gw.invalid/anthropic", "gw.invalid", "/anthropic", "https://gw.invalid/anthropic/"),
    (True, "https://gw.invalid/anthropic/", "gw.invalid", "/anthropic", "https://gw.invalid/anthropic/"),
    (True, "https://anthropic.example.invalid", "anthropic.example.invalid", "", "https://anthropic.example.invalid/"),
    (True, "", "api.anthropic.com", "", "https://api.anthropic.com/"),
    (False, "https://gw.invalid/anthropic", "api.anthropic.com", "", "https://api.anthropic.com/"),
    (False, "", "api.anthropic.com", "", "https://api.anthropic.com/"),
]
#: Where a Gemini request goes, as :data:`_ANTHROPIC_PLACES` says, the path
#: before google-genai's own (``/v1beta/...``).
_GEMINI_PLACES = [
    (True, "https://gw.invalid/gemini", "gw.invalid", "/gemini"),
    (True, "https://gw.invalid/gemini/", "gw.invalid", "/gemini"),
    (True, "https://gemini.example.invalid", "gemini.example.invalid", ""),
    (True, "", "generativelanguage.googleapis.com", ""),
    (False, "https://gw.invalid/gemini", "generativelanguage.googleapis.com", ""),
    (False, "", "generativelanguage.googleapis.com", ""),
]
_PLACE_IDS = [
    "a-section-with-a-path",
    "a-section-with-a-path-and-a-slash",
    "a-section-at-a-host",
    "a-section-with-none",
    "a-users-own-with-one",
    "a-users-own-with-none",
]


class TestTheRealSDKs:
    """The OpenAI, Anthropic and Gemini SDKs themselves, over a mock HTTP
    transport: they serialize the request this module builds and parse the
    endpoint's answer into their own types, streamed tool calls included. The
    transport comes from the HTTP library the installed SDK is built on
    (``httpx2``), read off its client class for OpenAI's and Anthropic's, and
    put in Gemini's clients by ``_support/gemini_transport.py``. The three SDKs
    are Curio's requirements, so a missing one fails here rather than passing
    unseen. No client gets an HTTP client of Curio's: each SDK's stand-in
    fails the test on one made on the test's thread before it puts the mock
    transport's in, and OpenAI's and Anthropic's are made with exactly the
    settings Curio passes, besides that client and no retries."""

    @staticmethod
    def _http(sdk_name: str):
        import importlib

        sdk = importlib.import_module(sdk_name)
        return importlib.import_module(sdk.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])

    @staticmethod
    def _sse(events) -> bytes:
        return "".join(events).encode("utf-8")

    @classmethod
    def _openai_reply(cls, request, completion: dict):
        """The endpoint's answer to *request*: *completion* as JSON when the
        request is not streamed; when it is, the same completion as the chunks
        a server streams (the text, each call whole, the finish reason, the
        usage), then ``[DONE]``."""
        import json as _json

        httpx = cls._http("openai")
        if not _json.loads(request.content).get("stream"):
            return httpx.Response(200, json=completion)
        choice = completion["choices"][0]
        head = {"id": completion["id"], "object": "chat.completion.chunk", "created": 0,
                "model": completion["model"]}

        def chunk(delta, finish=None):
            return "data: " + _json.dumps(
                {**head, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"

        events = [chunk({"role": "assistant", "content": choice["message"].get("content")})]
        for index, call in enumerate(choice["message"].get("tool_calls") or []):
            events.append(chunk({"tool_calls": [{"index": index, **call}]}))
        events.append(chunk({}, choice["finish_reason"]))
        if completion.get("usage"):
            events.append("data: " + _json.dumps({**head, "choices": [], "usage": completion["usage"]}) + "\n\n")
        events.append("data: [DONE]\n\n")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=cls._sse(events))

    def _openai(self, monkeypatch, respond):
        import json as _json

        import openai

        httpx = self._http("openai")

        seen: list = []

        def handler(request):
            seen.append(_json.loads(request.content))
            return respond(request)

        real = openai.OpenAI

        def make(**kw):
            # A client given an HTTP client of Curio's fails the test, through
            # pytest.fail, which no ``except Exception`` of the code under
            # test can take for one of its own failures.
            if "http_client" in kw:
                pytest.fail(f"the OpenAI SDK's client was given an HTTP client of Curio's: {kw['http_client']!r}")
            return real(**{**kw, "max_retries": 0, "http_client": httpx.Client(transport=httpx.MockTransport(handler))})

        monkeypatch.setattr(openai, "OpenAI", make)
        return seen

    @classmethod
    def _anthropic_reply(cls, request, message: dict):
        """The endpoint's answer to *request*: *message* as JSON when the
        request is not streamed; when it is, the same message as the events a
        server streams (its start, each block's start, delta and stop, then
        the stop reason with the usage)."""
        import json as _json

        httpx = cls._http("anthropic")
        if not _json.loads(request.content).get("stream"):
            return httpx.Response(200, json=message)

        def event(kind, data):
            return f"event: {kind}\ndata: {_json.dumps({'type': kind, **data})}\n\n"

        usage = message.get("usage") or {}
        events = [event("message_start", {"message": {
            **message, "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {**usage, "output_tokens": 1}}})]
        for index, block in enumerate(message["content"]):
            if block["type"] == "tool_use":
                events.append(event("content_block_start", {"index": index, "content_block": {**block, "input": {}}}))
                events.append(event("content_block_delta", {"index": index, "delta": {
                    "type": "input_json_delta", "partial_json": _json.dumps(block["input"])}}))
            else:
                events.append(event("content_block_start", {"index": index, "content_block": {**block, "text": ""}}))
                events.append(event("content_block_delta", {"index": index, "delta": {
                    "type": "text_delta", "text": block["text"]}}))
            events.append(event("content_block_stop", {"index": index}))
        events.append(event("message_delta", {"delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
                                              "usage": {"output_tokens": usage.get("output_tokens", 0)}}))
        events.append(event("message_stop", {}))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=cls._sse(events))

    def _anthropic(self, monkeypatch, respond):
        """Anthropic's SDK on a mock transport: its Models API lists
        :data:`LISTED` as each model's longest reply, which a request with no
        limit of its own carries (``models.retrieve``), and *respond* answers
        every other request, each kept as it was sent."""
        import json as _json

        import anthropic

        httpx = self._http("anthropic")

        seen: list = []

        def handler(request):
            if request.method == "GET" and request.url.path.startswith("/v1/models/"):
                model = request.url.path.rsplit("/", 1)[-1]
                return httpx.Response(200, json={"type": "model", "id": model, "display_name": model,
                                                 "created_at": "2026-01-01T00:00:00Z", "max_tokens": LISTED})
            seen.append(_json.loads(request.content))
            return respond(request)

        real = anthropic.Anthropic

        def make(**kw):
            # As OpenAI's stand-in: a client given an HTTP client of Curio's
            # fails the test, through pytest.fail, which no ``except
            # Exception`` of the code under test can take for one of its own
            # failures.
            if "http_client" in kw:
                pytest.fail(f"the Anthropic SDK's client was given an HTTP client of Curio's: {kw['http_client']!r}")
            return real(**{**kw, "max_retries": 0, "http_client": httpx.Client(transport=httpx.MockTransport(handler))})

        monkeypatch.setattr(anthropic, "Anthropic", make)
        return seen

    def test_openai_a_call_and_a_native_round(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            run_chat_turn,
        )

        seen = self._openai(monkeypatch, lambda request: self._openai_reply(request, {
            "id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None, "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "node__read", "arguments": '{"nodeId": "n1"}'}}]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }))
        sink: dict = {}
        turn = run_chat_turn(_cfg(base_url="http://endpoint.test/v1"), _NATIVE_ROUND,
                             usage_out=sink, tools=_TOOLS)
        assert turn.tool_calls == (ToolCall("call_1", "node__read", {"nodeId": "n1"}),)
        assert turn.stop_reason == "tool_calls" and sink["inputTokens"] == 10
        (sent,) = seen
        assert sent["tool_choice"] == "auto" and sent["tools"][1]["function"]["name"] == "delegate"
        assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "tool", "tool"]
        assert sent["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"nodeId": "n1"}'

    def test_openai_a_streamed_call(self, monkeypatch):
        import json as _json

        httpx = self._http("openai")

        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            stream_chat_turn,
        )

        def chunk(delta, finish=None):
            return "data: " + _json.dumps({
                "id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"

        body = self._sse([
            chunk({"role": "assistant", "content": "Reading."}),
            chunk({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                   "function": {"name": "node__read", "arguments": ""}}]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"nodeId": '}}]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"n1"}'}}]}, "tool_calls"),
            "data: [DONE]\n\n",
        ])
        seen = self._openai(monkeypatch, lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=body))
        events = list(stream_chat_turn(_cfg(base_url="http://endpoint.test/v1"),
                                       [{"role": "user", "content": "go"}], tools=_TOOLS, tool_choice="none"))
        assert events == ["Reading.", ToolCall("call_1", "node__read", {"nodeId": "n1"})]
        assert seen[0]["stream"] is True and seen[0]["tool_choice"] == "none"

    def test_openai_a_refusal_of_the_tools(self, monkeypatch):
        httpx = self._http("openai")

        from utk_curio.backend.app.agents.infrastructure.providers import (
            NativeToolsRefused,
            run_chat_turn,
        )

        self._openai(monkeypatch, lambda request: httpx.Response(
            400, json={"error": {"message": "tools is not supported", "type": "invalid_request_error"}}))
        with pytest.raises(NativeToolsRefused, match="tools is not supported"):
            run_chat_turn(_cfg(base_url="http://endpoint.test/v1"), [{"role": "user", "content": "go"}],
                          tools=_TOOLS)

    def test_anthropic_a_call_and_a_native_round(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            run_chat_turn,
        )

        seen = self._anthropic(monkeypatch, lambda request: self._anthropic_reply(request, {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "c",
            "stop_reason": "tool_use", "stop_sequence": None,
            "content": [{"type": "text", "text": "Reading."},
                        {"type": "tool_use", "id": "toolu_1", "name": "node__read", "input": {"nodeId": "n1"}}],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }))
        turn = run_chat_turn(_cfg(api_type="anthropic"), _NATIVE_ROUND, tools=_TOOLS)
        assert (turn.text, turn.tool_calls) == ("Reading.", (ToolCall("toolu_1", "node__read", {"nodeId": "n1"}),))
        (sent,) = seen
        # No limit asked for: the model's longest reply, sent as a stream, as the SDK asks of one that long.
        assert (sent.get("stream"), sent["max_tokens"]) == (True, LISTED)
        assert sent["tool_choice"] == {"type": "auto"}
        assert sent["tools"][0]["input_schema"] == _TOOLS[0]["parameters"]
        assert [block["type"] for block in sent["messages"][1]["content"]] == ["text", "tool_use", "tool_use"]
        assert [block["tool_use_id"] for block in sent["messages"][2]["content"]] == ["c1", "c2"]

    def test_anthropic_a_streamed_call(self, monkeypatch):
        import json as _json

        httpx = self._http("anthropic")

        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            stream_chat_turn,
        )

        def event(kind, data):
            return f"event: {kind}\ndata: {_json.dumps({'type': kind, **data})}\n\n"

        body = self._sse([
            event("message_start", {"message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "c", "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}}),
            event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "Reading."}}),
            event("content_block_stop", {"index": 0}),
            event("content_block_start", {"index": 1, "content_block": {
                "type": "tool_use", "id": "toolu_1", "name": "node__read", "input": {}}}),
            event("content_block_delta", {"index": 1, "delta": {
                "type": "input_json_delta", "partial_json": '{"nodeId": '}}),
            event("content_block_delta", {"index": 1, "delta": {
                "type": "input_json_delta", "partial_json": '"n1"}'}}),
            event("content_block_stop", {"index": 1}),
            event("message_delta", {"delta": {"stop_reason": "tool_use", "stop_sequence": None},
                                    "usage": {"output_tokens": 12}}),
            event("message_stop", {}),
        ])
        self._anthropic(monkeypatch, lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=body))
        sink: dict = {}
        events = list(stream_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}],
                                       usage_out=sink, tools=_TOOLS))
        assert events == ["Reading.", ToolCall("toolu_1", "node__read", {"nodeId": "n1"})]
        assert sink["outputTokens"] == 12

    def test_anthropic_a_refusal_of_the_tools(self, monkeypatch):
        httpx = self._http("anthropic")

        from utk_curio.backend.app.agents.infrastructure.providers import (
            NativeToolsRefused,
            run_chat_turn,
            stream_chat_turn,
        )

        self._anthropic(monkeypatch, lambda request: httpx.Response(400, json={
            "type": "error", "error": {"type": "invalid_request_error", "message": "tools: bad schema"}}))
        with pytest.raises(NativeToolsRefused, match="bad schema"):
            run_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}], tools=_TOOLS)
        with pytest.raises(NativeToolsRefused, match="bad schema"):
            list(stream_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}], tools=_TOOLS))

    def test_a_client_given_an_http_client_of_curios_fails_the_test(self, monkeypatch):
        """Each SDK's stand-in, OpenAI's, Anthropic's and Gemini's, fails the
        test on a client given an HTTP client of the caller's own, where it
        would otherwise put the mock transport's client over it and pass. The
        failure passes through an ``except Exception`` around the client's
        making, as code under test may hold one."""
        import anthropic
        import openai
        from google import genai
        from google.genai import types

        from utk_curio.backend.tests._support import gemini_transport as gemini

        def as_code_under_test_makes_it(make):
            try:
                return make()
            except Exception as exc:  # the catch-all code under test may hold
                return exc

        self._openai(monkeypatch, lambda request: None)
        self._anthropic(monkeypatch, lambda request: None)
        gemini.send_to(monkeypatch, lambda request: None)
        curios = object()
        failed: list = []
        for make in (
            lambda: openai.OpenAI(api_key="sk-test", http_client=curios),
            lambda: anthropic.Anthropic(api_key="test-key", http_client=curios),
            lambda: genai.Client(api_key="test-key", vertexai=False,
                                 http_options=types.HttpOptions().model_copy(update={"httpx_client": curios})),
        ):
            try:
                as_code_under_test_makes_it(make)
            except pytest.fail.Exception as exc:
                failed.append(str(exc))
        assert len(failed) == 3 and all("HTTP client" in words for words in failed), failed

    #: How long each wait of a Gemini request lasts at most, per phase, as
    #: the request carries it to its transport: a turn's, and a listing's.
    _GEMINI_TURN_WAITS = dict.fromkeys(("connect", "read", "write", "pool"), 600.0)
    _GEMINI_LISTING_WAITS = dict.fromkeys(("connect", "read", "write", "pool"), 20.0)

    def test_gemini_a_listing_of_two_pages_on_its_key_within_its_limit(self, monkeypatch):
        """Gemini's listing goes out on its own key, each page asked as the
        listing is read, every wait at most 20 s, as the other providers'
        listings wait, which Google's server is told too. A model that cannot
        chat is left out."""
        from utk_curio.backend.app.agents.infrastructure.providers import list_provider_models
        from utk_curio.backend.tests._support import gemini_transport as gemini

        pages = iter([
            gemini.listing(("models/gemini-2.0-flash", ["generateContent", "countTokens"]),
                           ("models/text-embedding-004", ["embedContent"]), next_page="page-2"),
            gemini.listing(("models/gemini-2.5-pro", ["generateContent"])),
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(pages))
        assert list_provider_models(_cfg(api_type="gemini", api_key="listing-key")) == [
            "gemini-2.0-flash", "gemini-2.5-pro"]
        assert [(r.method, r.url.path, r.url.params.get("pageToken")) for r in requests] == [
            ("GET", "/v1beta/models", None), ("GET", "/v1beta/models", "page-2")]
        for request in requests:
            assert gemini.key(request) == "listing-key"
            assert request.extensions["timeout"] == self._GEMINI_LISTING_WAITS
            assert request.headers["x-server-timeout"] == "20"

    def test_gemini_a_listing_that_waits_out_its_limit_ends(self, monkeypatch):
        """A listing whose wait ran out ends with the reason, asked once:
        nothing that waited out its time is sent again."""
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ModelListingUnavailable,
            list_provider_models,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        def silent(request):
            raise gemini.http().ReadTimeout("the listing timed out", request=request)

        requests = gemini.send_to(monkeypatch, silent)
        with pytest.raises(ModelListingUnavailable, match="the listing timed out"):
            list_provider_models(_cfg(api_type="gemini", api_key="listing-key"))
        assert len(requests) == 1

    def test_gemini_a_listing_keeps_its_callers_limit_and_resends(self, monkeypatch):
        """A listing's caller names its limit, and how often a listing the
        server turned down at once as busy is asked again, as for the other
        providers: asked once with none, and past the module's two resend
        waits, the last of them again."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.tests._support import gemini_transport as gemini

        monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
        busy = gemini.refused(503, "UNAVAILABLE", "The model is overloaded.")
        answers = iter([busy, busy, busy, busy, gemini.listing(("models/gemini-x", ["generateContent"]))])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini", api_key="listing-key")
        with pytest.raises(providers.ModelListingUnavailable):
            providers.list_provider_models(cfg, timeout=3, max_retries=0)
        assert len(requests) == 1
        assert requests[0].extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 3.0)
        assert requests[0].headers["x-server-timeout"] == "3"
        assert providers.list_provider_models(cfg, max_retries=3) == ["gemini-x"]
        assert len(requests) == 5
        assert requests[-1].extensions["timeout"] == self._GEMINI_LISTING_WAITS

    def test_gemini_the_monitors_check_reads_a_failure_by_its_kind(self, monkeypatch):
        """/monitor's check of a Gemini endpoint (``model_listing_outcome``)
        asks once, each wait within its seconds, and reads what failed by its
        kind and status, as for the other providers: a status the server
        answered, a wait that ran out, a server not reached."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks
        from utk_curio.backend.tests._support import gemini_transport as gemini

        http = gemini.http()

        def timed_out(request):
            raise http.ReadTimeout("timed out", request=request)

        def unreached(request):
            raise http.ConnectError("connection refused", request=request)

        answers = iter([
            lambda request: gemini.listing(("models/gemini-x", ["generateContent"])),
            lambda request: gemini.refused(503, "UNAVAILABLE", "The model is overloaded."),
            timed_out,
            unreached,
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers)(request))
        cfg = _cfg(api_type="gemini", api_key="listing-key")
        assert [providers.model_listing_outcome(cfg, seconds=3) for _ in range(4)] == [
            service_checks.online(),
            service_checks.offline(service_checks.HTTP_STATUS, http_status=503),
            service_checks.offline(service_checks.TIMED_OUT),
            service_checks.offline(service_checks.NO_ANSWER),
        ]
        assert len(requests) == 4
        for request in requests:
            assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 3.0)

    def test_gemini_the_monitors_check_reads_a_dropped_connection_as_no_answer(self, monkeypatch):
        """Gemini's SDK raises the HTTP library's own errors as they are. A
        server that closed the connection without a whole answer, one that
        dropped it while it was read, and a proxy that could not reach the
        server each mean Gemini gave no answer: Offline, as OpenAI's and
        Anthropic's connection errors read. A request the library would not
        send, as it was at fault itself, stays a query issue."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks
        from utk_curio.backend.tests._support import gemini_transport as gemini

        http = gemini.http()
        kinds = iter([http.RemoteProtocolError, http.ProxyError, http.ReadError, http.LocalProtocolError])

        def failed(request):
            raise next(kinds)("the request failed", request=request)

        requests = gemini.send_to(monkeypatch, failed)
        cfg = _cfg(api_type="gemini", api_key="listing-key")
        assert [providers.model_listing_outcome(cfg, seconds=3) for _ in range(4)] == [
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.query_issue(service_checks.UNREADABLE),
        ]
        assert len(requests) == 4

    def test_gemini_a_call_and_a_native_round(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply(
            {"text": "Reading."}, {"functionCall": {"name": "node__read", "args": {"nodeId": "n1"}}},
            usage={"promptTokenCount": 10, "candidatesTokenCount": 5},
        )))
        sink: dict = {}
        turn = run_chat_turn(_cfg(api_type="gemini", model="gemini-x"), _NATIVE_ROUND, usage_out=sink, tools=_TOOLS)
        (call,) = turn.tool_calls
        assert (turn.text, call.name, call.arguments) == ("Reading.", "node__read", {"nodeId": "n1"})
        assert (turn.stop_reason, sink) == ("STOP", {"inputTokens": 10, "outputTokens": 5})
        (request,) = requests
        assert request.url.path == "/v1beta/models/gemini-x:generateContent"
        sent = gemini.body(request)
        assert sent["toolConfig"] == {"functionCallingConfig": {"mode": "AUTO"}}
        assert [d["name"] for d in sent["tools"][0]["functionDeclarations"]] == ["node__read", "delegate"]
        assert [content["role"] for content in sent["contents"]] == ["user", "model", "user"]
        assert request.extensions["timeout"] == self._GEMINI_TURN_WAITS
        assert request.headers["x-server-timeout"] == "600"

    def test_gemini_a_streamed_call(self, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ToolCall,
            stream_chat_turn,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.stream_of(
            gemini.reply({"text": "Read"}, finish=None),
            gemini.reply({"text": "ing."}, {"functionCall": {"name": "node__read", "args": {"nodeId": "n1"}}},
                         usage={"promptTokenCount": 12, "candidatesTokenCount": 5}),
        ))
        sink: dict = {}
        finish: dict = {}
        events = list(stream_chat_turn(_cfg(api_type="gemini", model="gemini-x"),
                                       [{"role": "user", "content": "go"}],
                                       usage_out=sink, tools=_TOOLS, finish=finish))
        text, (call,) = events[:2], events[2:]
        assert text == ["Read", "ing."]
        assert isinstance(call, ToolCall) and (call.name, call.arguments) == ("node__read", {"nodeId": "n1"})
        assert (finish.get("reason"), sink) == ("STOP", {"inputTokens": 12, "outputTokens": 5})
        (request,) = requests
        assert (request.url.path, request.url.params.get("alt")) == (
            "/v1beta/models/gemini-x:streamGenerateContent", "sse")
        assert request.extensions["timeout"] == self._GEMINI_TURN_WAITS
        assert request.headers["x-server-timeout"] == "600"

    def test_gemini_a_busy_server_is_asked_again_twice_at_most(self, monkeypatch):
        """A request Gemini's server turns down at once as busy (a 503) is
        sent again after each of the module's resend waits, as the old SDK
        sent it again; a stream is too, before anything of it was read."""
        from google.genai import errors

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.tests._support import gemini_transport as gemini

        monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
        busy = gemini.refused(503, "UNAVAILABLE", "The model is overloaded.")
        answers = iter([
            busy, gemini.answered(gemini.reply({"text": "whole"})),
            busy, gemini.stream_of(gemini.reply({"text": "streamed"})),
            busy, busy, busy,
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini")
        go = [{"role": "user", "content": "go"}]
        assert providers.run_chat_turn(cfg, go).text == "whole"
        assert list(providers.stream_chat_turn(cfg, go)) == ["streamed"]
        with pytest.raises(errors.ServerError, match="overloaded"):
            providers.run_chat_turn(cfg, go)
        assert len(requests) == 7

    def test_gemini_a_stream_that_fails_after_its_first_chunk_is_not_sent_again(self, monkeypatch):
        """Nothing is sent again once a reply has begun: a stream whose
        connection drops after its first chunk raises after that piece, and
        its request went out once."""
        from utk_curio.backend.app.agents.infrastructure.providers import stream_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        http = gemini.http()
        requests = gemini.send_to(monkeypatch, lambda request: gemini.stream_of(
            gemini.reply({"text": "first"}, finish=None),
            then=http.ReadError("the connection dropped", request=request),
        ))
        pieces: list = []
        with pytest.raises(http.ReadError, match="the connection dropped"):
            for piece in stream_chat_turn(_cfg(api_type="gemini"), [{"role": "user", "content": "go"}]):
                pieces.append(piece)
        assert pieces == ["first"]
        assert len(requests) == 1

    def test_gemini_each_requests_client_closes_as_it_ends(self, monkeypatch):
        """Each request's client closes once its request ends: after its
        reply, after its failure, and once a stream's reader stops after its
        first piece. Counted where the SDK closes a client used in a
        ``with`` block (``Client.__exit__``), not on the mock's HTTP client,
        which the SDK may leave open since its caller made it."""
        from google.genai import client as sdk_client
        from google.genai import errors

        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn, stream_chat_turn
        from utk_curio.backend.tests._support import gemini_transport as gemini

        closed: list = []
        sdk_exit = sdk_client.Client.__exit__

        def exit_counted(client, *raised):
            closed.append(raised[0])
            return sdk_exit(client, *raised)

        monkeypatch.setattr(sdk_client.Client, "__exit__", exit_counted)
        answers = iter([
            gemini.answered(gemini.reply({"text": "whole"})),
            gemini.refused(500, "INTERNAL", "An internal error has occurred."),
            gemini.stream_of(gemini.reply({"text": "first"}, finish=None), gemini.reply({"text": "second"})),
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini")
        go = [{"role": "user", "content": "go"}]
        assert run_chat_turn(cfg, go).text == "whole"
        assert closed == [None]
        with pytest.raises(errors.ServerError, match="internal error"):
            run_chat_turn(cfg, go)
        assert closed == [None, errors.ServerError]
        stream = stream_chat_turn(cfg, go)
        assert next(stream) == "first"
        assert closed == [None, errors.ServerError]
        stream.close()
        assert closed == [None, errors.ServerError, GeneratorExit]
        assert len(requests) == 3

    def test_gemini_counts_its_thoughts_as_output_and_what_a_withheld_reply_spent(self, monkeypatch):
        """Gemini 2.5 and later think by default and bill their thoughts as
        output, so a turn's output tokens are its reply's and its thoughts',
        on both paths. A reply Gemini withheld spent tokens too, and they
        count: a whole turn it stopped, and a prompt it blocked, whose usage
        names the prompt's tokens alone (Gemini's API leaves a count of 0
        out)."""
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ReplyWithheld,
            run_chat_turn,
            stream_chat_turn,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        spent = {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 7}
        answers = iter([
            gemini.answered(gemini.reply({"text": "whole"}, usage=spent)),
            gemini.stream_of(gemini.reply({"text": "stre"}, finish=None),
                             gemini.reply({"text": "amed"}, usage=spent)),
            gemini.answered(gemini.reply(finish="SAFETY", usage=spent)),
            gemini.stream_of(gemini.reply(blocked="SAFETY", usage={"promptTokenCount": 10})),
        ])
        gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini")
        go = [{"role": "user", "content": "go"}]
        usage: list[dict] = [{}, {}, {}, {}]
        assert run_chat_turn(cfg, go, usage_out=usage[0]).text == "whole"
        assert list(stream_chat_turn(cfg, go, usage_out=usage[1])) == ["stre", "amed"]
        with pytest.raises(ReplyWithheld):
            run_chat_turn(cfg, go, usage_out=usage[2])
        with pytest.raises(ReplyWithheld):
            list(stream_chat_turn(cfg, go, usage_out=usage[3]))
        assert usage == [
            {"inputTokens": 10, "outputTokens": 12},
            {"inputTokens": 10, "outputTokens": 12},
            {"inputTokens": 10, "outputTokens": 12},
            {"inputTokens": 10, "outputTokens": 0},
        ]

    def test_gemini_a_blocked_prompt_or_a_stopped_reply_is_withheld(self, monkeypatch):
        """A prompt Gemini blocked raises, whole or streamed, naming the
        reason; so does a turn Gemini stopped for another reason than the
        reply's end or the cap. A streamed one raises after its last piece,
        as a stream cut short does: what came is only a part of the reply,
        and the turn does not end as a whole one."""
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ReplyWithheld,
            run_chat_turn,
            stream_chat_turn,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        answers = iter([
            gemini.answered(gemini.reply(blocked="PROHIBITED_CONTENT")),
            gemini.stream_of(gemini.reply(blocked="SAFETY")),
            gemini.answered(gemini.reply(finish="SAFETY")),
            gemini.stream_of(gemini.reply({"text": "par"}, finish=None), gemini.reply(finish="SAFETY")),
        ])
        gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini")
        go = [{"role": "user", "content": "go"}]
        with pytest.raises(ReplyWithheld) as withheld:
            run_chat_turn(cfg, go)
        assert str(withheld.value) == agent_text.message("turn.prompt-blocked", reason="PROHIBITED_CONTENT")
        with pytest.raises(ReplyWithheld) as withheld:
            list(stream_chat_turn(cfg, go))
        assert str(withheld.value) == agent_text.message("turn.prompt-blocked", reason="SAFETY")
        with pytest.raises(ReplyWithheld) as withheld:
            run_chat_turn(cfg, go)
        assert str(withheld.value) == agent_text.message("turn.reply-stopped", reason="SAFETY")
        pieces: list = []
        finish: dict = {}
        with pytest.raises(ReplyWithheld) as withheld:
            for piece in stream_chat_turn(cfg, go, finish=finish):
                pieces.append(piece)
        assert str(withheld.value) == agent_text.message("turn.reply-stopped", reason="SAFETY")
        assert pieces == ["par"]
        assert finish == {}

    def test_gemini_a_stream_that_ends_with_no_finish_reason_was_cut_short(self, monkeypatch):
        """A Gemini stream whose pieces name no finish reason ended before the
        model finished, as when a proxy before the server ends a long request:
        it raises :class:`ReplyCutShort` after its last piece, as an
        OpenAI-compatible stream does, and the turn does not end as a whole
        one. A finish reason the API leaves unspecified is none."""
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ReplyCutShort,
            stream_chat_turn,
        )
        from utk_curio.backend.tests._support import gemini_transport as gemini

        answers = iter([
            gemini.stream_of(gemini.reply({"text": "par"}, finish=None),
                             gemini.reply({"text": "t"}, finish=None)),
            gemini.stream_of(gemini.reply({"text": "par"}, finish=None),
                             gemini.reply({"text": "t"}, finish="FINISH_REASON_UNSPECIFIED")),
        ])
        gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini")
        go = [{"role": "user", "content": "go"}]
        for _ending in ("no finish reason", "an unspecified one"):
            pieces: list = []
            finish: dict = {}
            with pytest.raises(ReplyCutShort):
                for piece in stream_chat_turn(cfg, go, finish=finish):
                    pieces.append(piece)
            assert pieces == ["par", "t"], _ending
            assert finish == {}, _ending

    # -- /monitor's check of one of Curio's own models (model_reply_outcome) --

    @staticmethod
    def _short_reply(finish_reason: str) -> dict:
        return {"id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": "m",
                "choices": [{"index": 0, "finish_reason": finish_reason,
                             "message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11}}

    def test_openai_the_monitors_reply_check_asks_once_for_a_short_streamed_reply(self, monkeypatch):
        """/monitor's check of one of Curio's own models asks it as a turn is
        asked, streamed, for "Reply with OK." with a cap of 32 output tokens
        and no tools, on a client that sends nothing again, each read waiting
        at most the check's limit. Online for a whole reply, and for one the
        cap cut (``length``)."""
        import openai

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks

        reasons = iter(["stop", "length"])
        waits: list = []

        def respond(request):
            waits.append(request.extensions["timeout"])
            return self._openai_reply(request, self._short_reply(next(reasons)))

        seen = self._openai(monkeypatch, respond)
        # The settings the check makes its client with, before _openai puts the mock transport in.
        made: list = []
        sdk_client = openai.OpenAI

        def client(**settings):
            made.append(settings)
            return sdk_client(**settings)

        monkeypatch.setattr(openai, "OpenAI", client)
        cfg = _cfg(base_url="http://endpoint.invalid/v1", model="deepseek-chat")
        outcomes = [providers.model_reply_outcome(cfg, seconds=15) for _ in range(2)]
        assert outcomes == [service_checks.online()] * 2
        assert len(seen) == 2
        assert [(settings["max_retries"], settings["timeout"].read) for settings in made] == [(0, 15), (0, 15)]
        for sent in seen:
            assert sent["model"] == "deepseek-chat"
            assert [(message["role"], message["content"]) for message in sent["messages"]] == [
                ("user", "Reply with OK.")]
            assert (sent["max_tokens"], sent["stream"]) == (32, True)
            assert "tools" not in sent
        assert [wait["read"] for wait in waits] == [15, 15]

    def test_openai_the_monitors_reply_check_sends_nothing_again(self, monkeypatch):
        """A 502 and a 429, which a turn sends again, are asked once and read
        Offline with their status; a stream that ends before the model
        finished is a query issue; a model with no key is not asked."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks

        httpx = self._http("openai")
        monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
        cut = self._sse([
            ('data: {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": '
             '[{"index": 0, "delta": {"role": "assistant", "content": "O"}, "finish_reason": null}]}\n\n'),
            "data: [DONE]\n\n",
        ])
        answers = iter([
            httpx.Response(502, json={"error": {"message": "Bad gateway"}}),
            httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "Slow down"}}),
            httpx.Response(200, headers={"content-type": "text/event-stream"}, content=cut),
        ])
        seen = self._openai(monkeypatch, lambda request: next(answers))
        cfg = _cfg(base_url="http://endpoint.invalid/v1")
        outcomes = [providers.model_reply_outcome(cfg, seconds=15) for _ in range(3)]
        assert outcomes == [
            service_checks.offline(service_checks.HTTP_STATUS, http_status=502),
            service_checks.offline(service_checks.HTTP_STATUS, http_status=429),
            service_checks.query_issue(service_checks.UNREADABLE),
        ]
        assert len(seen) == 3
        keyless = providers.model_reply_outcome(_cfg(base_url="http://endpoint.invalid/v1", api_key=""), seconds=15)
        assert keyless == service_checks.offline(service_checks.NO_ANSWER)
        assert len(seen) == 3

    def test_openai_an_error_a_gateway_sends_in_its_stream_reads_offline(self, monkeypatch, caplog):
        """A gateway (LiteLLM) opens a 2xx stream, then sends an error event
        in it when a model's server is down, and OpenAI's SDK raises it with
        no status code. The check reads Offline with the HTTP error status
        (400 to 599) the error's ``code`` names, as digits or a number, else
        no answer: a word, digits out of that range, none, or a number out of
        it (200, 0, 600), which is never read as a status the endpoint
        answered with. The error's text, which names the server behind the
        gateway, reaches no outcome and no log, and no log but the HTTP
        library's names the endpoint."""
        import json as _json
        import logging

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks

        httpx = self._http("openai")
        codes = ["500", 503, "rate_limit_exceeded", "999", None, 200, 0, 600]
        named = iter(codes)

        def respond(request):
            error = {"message": "litellm.APIConnectionError: Cannot connect to host deepseek.zqx.invalid:443",
                     "type": None, "param": None, "code": next(named)}
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=self._sse([
                f"data: {_json.dumps({'error': error})}\n\n", "data: [DONE]\n\n"]))

        seen = self._openai(monkeypatch, respond)
        caplog.set_level(logging.INFO)
        cfg = _cfg(base_url="http://endpoint.invalid/v1", model="deepseek-chat")
        outcomes = [providers.model_reply_outcome(cfg, seconds=15) for _ in codes]
        assert outcomes == [
            service_checks.offline(service_checks.HTTP_STATUS, http_status=500),
            service_checks.offline(service_checks.HTTP_STATUS, http_status=503),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
            service_checks.offline(service_checks.NO_ANSWER),
        ]
        assert len(seen) == len(codes)
        assert "zqx" not in repr(outcomes)
        assert "zqx" not in caplog.text
        # The HTTP library logs each request's URL. A running Curio writes
        # only its app logger's records to backend.log, which leaves the HTTP
        # library's out; every other record names neither the endpoint nor
        # the server behind it, its traceback included.
        http_loggers = {"httpx2", "httpx", "httpcore2", "httpcore"}
        kept = [caplog.handler.format(record) for record in caplog.records
                if record.name.split(".")[0] not in http_loggers]
        assert [line for line in kept if "endpoint.invalid" in line or "deepseek.zqx.invalid" in line] == []

    def test_anthropic_the_monitors_reply_check_asks_once_within_its_limit(self, monkeypatch):
        """One request of a client of the check's limit and no retry, for
        "Reply with OK." with a cap of 32 and no tools: Online for a reply
        the cap cut, Offline with the status of a server that turned it down,
        asked once."""
        import json as _json

        import anthropic

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks

        httpx = self._http("anthropic")
        answers = iter([
            httpx.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-x",
                "stop_reason": "max_tokens", "stop_sequence": None,
                "content": [{"type": "text", "text": "OK"}], "usage": {"input_tokens": 9, "output_tokens": 32}}),
            httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
        ])
        made: list = []
        seen: list = []

        def handler(request):
            seen.append(_json.loads(request.content))
            return next(answers)

        real = anthropic.Anthropic

        def client(**kwargs):
            made.append(kwargs)
            return real(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(handler)))

        monkeypatch.setattr(anthropic, "Anthropic", client)
        cfg = _cfg(api_type="anthropic", model="claude-x")
        outcomes = [providers.model_reply_outcome(cfg, seconds=15) for _ in range(2)]
        assert outcomes == [
            service_checks.online(),
            service_checks.offline(service_checks.HTTP_STATUS, http_status=529),
        ]
        assert len(seen) == 2
        assert [(kwargs["max_retries"], kwargs["timeout"]) for kwargs in made] == [(0, 15), (0, 15)]
        for sent in seen:
            assert (sent["model"], sent["max_tokens"]) == ("claude-x", 32)
            assert not sent.get("stream")
            assert "Reply with OK." in _json.dumps(sent["messages"])
            assert "tools" not in sent and "thinking" not in sent

    def test_gemini_the_monitors_reply_check_asks_once_within_its_limit(self, monkeypatch):
        """One request on the model's key, each wait within the check's
        limit, for "Reply with OK." with a cap of 32: Online for a reply the
        cap cut, Offline with the status of a busy server, which a turn asks
        again and the check does not, and a query issue for a reply Gemini
        withheld."""
        import json as _json

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks
        from utk_curio.backend.tests._support import gemini_transport as gemini

        monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
        answers = iter([
            gemini.answered(gemini.reply(finish="MAX_TOKENS")),
            gemini.refused(503, "UNAVAILABLE", "The model is overloaded."),
            gemini.answered(gemini.reply(finish="SAFETY")),
        ])
        requests = gemini.send_to(monkeypatch, lambda request: next(answers))
        cfg = _cfg(api_type="gemini", api_key="check-key", model="gemini-x")
        outcomes = [providers.model_reply_outcome(cfg, seconds=15) for _ in range(3)]
        assert outcomes == [
            service_checks.online(),
            service_checks.offline(service_checks.HTTP_STATUS, http_status=503),
            service_checks.query_issue(service_checks.UNREADABLE),
        ]
        assert len(requests) == 3
        for request in requests:
            assert request.url.path == "/v1beta/models/gemini-x:generateContent"
            assert gemini.key(request) == "check-key"
            assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 15.0)
            assert request.headers["x-server-timeout"] == "15"
            sent = gemini.body(request)
            assert sent["generationConfig"]["maxOutputTokens"] == 32
            assert "Reply with OK." in _json.dumps(sent["contents"])
            assert "tools" not in sent

    @pytest.mark.parametrize("on_deployment, base_url, host, prefix, made_at", _ANTHROPIC_PLACES, ids=_PLACE_IDS)
    def test_anthropic_requests_go_to_a_sections_base_url_and_nowhere_else(
            self, monkeypatch, on_deployment, base_url, host, prefix, made_at):
        """Every Anthropic request on a section of ``--llm-endpoint-file``
        that names a base URL goes there, any path the URL holds kept before
        the SDK's own: the lookup of its model's longest reply, which a turn
        that asks for no limit carries, a whole turn and a streamed one, both
        streamed for that limit, /monitor's check of its model and the listing
        of its models. A section that names none, and any other configuration,
        a user's own whatever URL it holds among them, go to Anthropic's own
        API. The server's environment moves none of them."""
        import json as _json

        import anthropic

        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks

        httpx = self._http("anthropic")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://environment.invalid/elsewhere")
        # A section's turns count on the monitor; this test's are none of its figures.
        monkeypatch.setattr(providers.monitor_llm_performance, "record", lambda *args, **kwargs: None)

        def event(kind, data):
            return f"event: {kind}\ndata: {_json.dumps({'type': kind, **data})}\n\n"

        whole = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-x",
                 "stop_reason": "end_turn", "stop_sequence": None,
                 "content": [{"type": "text", "text": "OK"}], "usage": {"input_tokens": 9, "output_tokens": 1}}
        streamed = self._sse([
            event("message_start", {"message": {**whole, "content": [], "stop_reason": None}}),
            event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "OK"}}),
            event("content_block_stop", {"index": 0}),
            event("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                    "usage": {"output_tokens": 1}}),
            event("message_stop", {}),
        ])
        model = {"type": "model", "id": "claude-x", "display_name": "Claude X",
                 "created_at": "2026-01-01T00:00:00Z", "max_tokens": LISTED}
        listing = {"data": [model], "has_more": False, "first_id": "claude-x", "last_id": "claude-x"}
        made: list = []
        requests: list = []

        def handler(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, json=model if request.url.path.endswith("/models/claude-x") else listing)
            if _json.loads(request.content).get("stream"):
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=streamed)
            return httpx.Response(200, json=whole)

        real = anthropic.Anthropic

        def client(**kwargs):
            made.append(kwargs)
            return real(**{**kwargs, "max_retries": 0}, http_client=httpx.Client(transport=httpx.MockTransport(handler)))

        monkeypatch.setattr(anthropic, "Anthropic", client)
        go = [{"role": "user", "content": "go"}]
        cfg = _cfg(api_type="anthropic", base_url=base_url, model="claude-x", on_deployment=on_deployment)
        assert providers.run_chat_turn(cfg, go).text == "OK"
        assert list(providers.stream_chat_turn(cfg, go)) == ["OK"]
        assert providers.model_reply_outcome(cfg, seconds=15) == service_checks.online()
        assert providers.list_provider_models(cfg) == ["claude-x"]
        assert [(request.method, request.url.scheme, request.url.host, request.url.path)
                for request in requests] == [
            ("GET", "https", host, f"{prefix}/v1/models/claude-x"),
            ("POST", "https", host, f"{prefix}/v1/messages"),
            ("POST", "https", host, f"{prefix}/v1/messages"),
            ("POST", "https", host, f"{prefix}/v1/messages"),
            ("GET", "https", host, f"{prefix}/v1/models"),
        ]
        sent = [_json.loads(request.content) for request in requests if request.method == "POST"]
        assert [(body.get("stream", False), body["max_tokens"]) for body in sent] == [
            (True, LISTED), (True, LISTED), (False, 32)]
        # The lookup of the model's longest reply, made once for the first
        # turn, goes on that turn's own client, within 20 s.
        assert requests[0].extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 20.0)
        assert made == [
            {"api_key": "k", "base_url": made_at},
            {"api_key": "k", "base_url": made_at},
            {"api_key": "k", "base_url": made_at, "timeout": 15, "max_retries": 0},
            {"api_key": "k", "base_url": made_at, "timeout": 20.0},
        ]

    @pytest.mark.parametrize("on_deployment, base_url, host, prefix", _GEMINI_PLACES, ids=_PLACE_IDS)
    def test_gemini_requests_go_to_a_sections_base_url_and_nowhere_else(
            self, monkeypatch, on_deployment, base_url, host, prefix):
        """Every Gemini request on a section of ``--llm-endpoint-file`` that
        names a base URL goes there, in the API's version and on the model's
        key, any path the URL holds kept before google-genai's own
        (``/v1beta/...``): a whole turn, a streamed turn, /monitor's check of
        its model and the listing of its models. A section that names none,
        and any other configuration, a user's own whatever URL it holds among
        them, go to the Gemini API's own address. The server's environment
        moves none of them."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.common import service_checks
        from utk_curio.backend.tests._support import gemini_transport as gemini

        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://environment.invalid/elsewhere/")
        # A section's turns count on the monitor; this test's are none of its figures.
        monkeypatch.setattr(providers.monitor_llm_performance, "record", lambda *args, **kwargs: None)

        def answer(request):
            if request.method == "GET":
                return gemini.listing(("models/gemini-x", ["generateContent"]))
            if gemini.streamed(request):
                return gemini.stream_of(gemini.reply({"text": "OK"}))
            return gemini.answered(gemini.reply({"text": "OK"}))

        requests = gemini.send_to(monkeypatch, answer)
        go = [{"role": "user", "content": "go"}]
        cfg = _cfg(api_type="gemini", api_key="gemini-key", base_url=base_url, model="gemini-x",
                   on_deployment=on_deployment)
        assert providers.run_chat_turn(cfg, go).text == "OK"
        assert list(providers.stream_chat_turn(cfg, go)) == ["OK"]
        assert providers.model_reply_outcome(cfg, seconds=15) == service_checks.online()
        assert providers.list_provider_models(cfg) == ["gemini-x"]
        assert [(request.method, request.url.scheme, request.url.host, request.url.path)
                for request in requests] == [
            ("POST", "https", host, f"{prefix}/v1beta/models/gemini-x:generateContent"),
            ("POST", "https", host, f"{prefix}/v1beta/models/gemini-x:streamGenerateContent"),
            ("POST", "https", host, f"{prefix}/v1beta/models/gemini-x:generateContent"),
            ("GET", "https", host, f"{prefix}/v1beta/models"),
        ]
        assert [gemini.key(request) for request in requests] == ["gemini-key"] * 4


# --- Reply schemas -----------------------------------------------------------


class TestReplySchemas:
    """A reply held to a schema: OpenAI's strict ``response_format``,
    Anthropic's ``output_config.format``, and a 400 read as a refusal of it."""

    @staticmethod
    def _schema(flavor):
        from utk_curio.backend.app.agents.application import reply_schemas

        return reply_schemas.autk_reply_schema(flavor).request()

    def test_openai_gets_a_strict_response_format(self, monkeypatch):
        from utk_curio.backend.app.agents.application import reply_schemas
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        seen = _fake_openai(monkeypatch, message=types.SimpleNamespace(content='{"map": null}', tool_calls=None))
        schema = self._schema(reply_schemas.FLAVOR_STRICT)
        turn = run_chat_turn(_cfg(), [{"role": "user", "content": "go"}], reply_schema=schema)
        assert seen["response_format"] == {"type": "json_schema", "json_schema": {
            "name": "autk_grammar_document", "schema": schema["schema"], "strict": True}}
        assert turn.text == '{"map": null}'
        plain = _fake_openai(monkeypatch, message=types.SimpleNamespace(content="x", tool_calls=None))
        run_chat_turn(_cfg(), [{"role": "user", "content": "go"}])
        assert "response_format" not in plain

    def test_anthropic_gets_output_config_format(self, monkeypatch):
        from utk_curio.backend.app.agents.application import reply_schemas
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        seen = {}
        sent: list = []

        def _create(**kwargs):
            seen.update(kwargs)
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="{}")],
                                         usage=None, stop_reason="end_turn")

        # Made with its key and its base URL alone: no HTTP client of Curio's.
        monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(
            Anthropic=lambda api_key, base_url: _fake_anthropic_client(_create, sent), NOT_GIVEN="NG"))
        schema = self._schema(reply_schemas.FLAVOR_CLOSED)
        run_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}], reply_schema=schema)
        assert seen["output_config"] == {"format": {"type": "json_schema", "schema": schema["schema"]}}
        assert "tools" not in seen
        assert sent == [("stream", LISTED)]

    @pytest.mark.parametrize("status", [400, 422])
    def test_a_refusal_of_the_schema_is_typed(self, monkeypatch, status):
        from utk_curio.backend.app.agents.application import reply_schemas
        from utk_curio.backend.app.agents.infrastructure.providers import (
            ReplySchemaRefused,
            run_chat_turn,
        )

        _fake_openai(monkeypatch, error=_Refusal("json_schema is not supported", status))
        with pytest.raises(ReplySchemaRefused, match="not supported"):
            run_chat_turn(_cfg(), [{"role": "user", "content": "go"}],
                          reply_schema=self._schema(reply_schemas.FLAVOR_STRICT))
        _fake_openai(monkeypatch, error=_Refusal("server error", 500))
        with pytest.raises(_Refusal):
            run_chat_turn(_cfg(), [{"role": "user", "content": "go"}],
                          reply_schema=self._schema(reply_schemas.FLAVOR_STRICT))

    def test_the_real_sdks_send_it(self, monkeypatch):
        """The OpenAI and Anthropic SDKs serialize the projected schema into
        the request as their APIs define it."""
        from utk_curio.backend.app.agents.application import reply_schemas
        from utk_curio.backend.app.agents.infrastructure.providers import run_chat_turn

        sdks = TestTheRealSDKs()
        sent = sdks._openai(monkeypatch, lambda request: sdks._openai_reply(request, {
            "id": "c", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": '{"map": null}'}}]}))
        strict = self._schema(reply_schemas.FLAVOR_STRICT)
        run_chat_turn(_cfg(base_url="http://endpoint.test/v1"), [{"role": "user", "content": "go"}],
                      reply_schema=strict)
        assert sent[0]["response_format"]["json_schema"]["schema"] == strict["schema"]
        assert sent[0]["response_format"]["json_schema"]["strict"] is True

        sent = sdks._anthropic(monkeypatch, lambda request: sdks._anthropic_reply(request, {
            "id": "msg", "type": "message", "role": "assistant", "model": "c",
            "stop_reason": "end_turn", "stop_sequence": None,
            "content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 1, "output_tokens": 1}}))
        closed = self._schema(reply_schemas.FLAVOR_CLOSED)
        turn = run_chat_turn(_cfg(api_type="anthropic"), [{"role": "user", "content": "go"}], reply_schema=closed)
        assert sent[0]["output_config"] == {"format": {"type": "json_schema", "schema": closed["schema"]}}
        assert (sent[0].get("stream"), sent[0]["max_tokens"]) == (True, LISTED)
        assert turn.text == "{}"

"""Pictures of charts and maps for the agents (``view.picture``).

The asker's tab draws the view with the view's own code and sends the PNG;
the tool's result carries it into the model's request where each provider's
API takes one (``providers.Picture``): an image inside the tool's result on
Anthropic, an ``inline_data`` part beside the function's response on Gemini,
and a user message with an ``image_url`` part right after the round's tool
messages on an OpenAI-compatible endpoint, whose fenced runs get the same
user message. An endpoint that refuses a request carrying a picture, with a
400, a 413 or a 422, raises ``providers.PicturesRefused`` on each provider,
whatever else the request carried. A picture trial decides, per account,
endpoint and model, whether a model sees pictures
(``providers.probe_pictures``); a model that does not gets text. A tab's
answer is read no further than a PNG's
signature and header, within the bounds the tab scales to, and the picture
is kept for whoever asked, until its chat, its attachment or its days go
(``repositories/view_pictures.py``). The turns that ask for pictures are
``test_view_picture_turns.py``'s.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import struct
import sys
import types
import uuid

import pytest

from utk_curio.backend.app.agents.application import view_pictures
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import pictures
from utk_curio.backend.app.agents.infrastructure import chat_capabilities as cc
from utk_curio.backend.app.agents.infrastructure import providers, testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn, Picture, ProviderConfig
from utk_curio.backend.app.agents.repositories import ledger, model_catalog
from utk_curio.backend.app.agents.repositories import view_pictures as picture_store

#: The real picture trial, taken before ``conftest``'s
#: ``_endpoint_not_asked_about_pictures`` puts its stand-in in each test.
_REAL_PROBE = providers.probe_pictures

USER = "7"
#: A picture as a run holds one: a real PNG's bytes.
PNG = pictures.drawn_number("12")
PICTURE = Picture(PNG)

_TOOLS = [{"name": "view__picture", "description": "See a view.",
           "parameters": {"type": "object", "properties": {"nodeId": {"type": "string"}}}}]

#: One native round whose call's result shows a picture, as the run's
#: conversation holds it.
_PICTURE_ROUND = [
    {"role": "system", "content": "sys"},
    {"role": "user", "content": "look at the chart"},
    {"role": "assistant", "content": "Looking.", "tool_calls": [
        {"id": "c1", "name": "view__picture", "arguments": {"nodeId": "n1"}},
        {"id": "c2", "name": "view__picture", "arguments": {"nodeId": "n2"}},
    ]},
    {"role": "tool", "tool_call_id": "c1", "name": "view__picture", "content": "the picture of n1",
     "is_error": False, "pictures": [PICTURE]},
    {"role": "tool", "tool_call_id": "c2", "name": "view__picture", "content": "not run", "is_error": True},
]

#: The same round on the fenced protocol: the result is a user message.
_FENCED_ROUND = [
    {"role": "system", "content": "sys"},
    {"role": "user", "content": "look at the chart"},
    {"role": "assistant", "content": "Looking.\n```curio.v1\n{}\n```"},
    {"role": "user", "content": "[tool result] view.picture: ok\nthe picture of n1", "pictures": [PICTURE]},
]


def _cfg(**kw):
    base = dict(api_key="sk-local-key-0123456789", api_type="openai_compatible",
                base_url="http://localhost:11434/v1", model="llama3", config_id="llm-00000000000a")
    base.update(kw)
    return ProviderConfig(**base)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decoded(text: str) -> bytes:
    # Base64 in either of its alphabets: an SDK may write either.
    return base64.b64decode(text.replace("-", "+").replace("_", "/") + "=" * (-len(text) % 4))


def _no_pictures_key(sent) -> None:
    """Nothing only Curio reads goes out: no message keeps a ``pictures`` key."""
    assert '"pictures"' not in json.dumps(sent, default=str)


class _OpenAI:
    """A fake OpenAI-compatible server: every request it is sent, and a
    streamed answer of *text*, or the error it raises."""

    def __init__(self, monkeypatch, *, text="ok", error=None, usage=None):
        self.requests: list = []

        def _create(**kwargs):
            self.requests.append(kwargs)
            if error is not None:
                raise error

            def chunk(delta=None, finish=None):
                delta = types.SimpleNamespace(**{"content": None, "tool_calls": None, **(delta or {})})
                return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish)],
                                             usage=None)

            return iter([chunk({"content": text}), chunk(finish="stop"),
                         types.SimpleNamespace(choices=[], usage=usage)])

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)


class _Anthropic:
    """A fake Anthropic SDK: every request it is sent, whole or streamed,
    answered with *text*, or the error it raises."""

    def __init__(self, monkeypatch, *, text="ok", error=None):
        self.requests: list = []
        requests = self.requests

        def _message():
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=text)],
                                         usage=None, stop_reason="end_turn")

        class FakeClient:
            def __init__(self, **settings):
                self.messages = types.SimpleNamespace(create=self._create, stream=self._stream)

            def _create(self, **kwargs):
                requests.append(kwargs)
                if error is not None:
                    raise error
                return _message()

            def _stream(self, **kwargs):
                requests.append(kwargs)
                if error is not None:
                    raise error
                final = _message()
                return contextlib.nullcontext(
                    types.SimpleNamespace(text_stream=iter([text]), get_final_message=lambda: final))

        monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=FakeClient, NOT_GIVEN="NG"))


class _Refused(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class TestEachProviderPlacesAPicture:
    """A tool's result carries its picture into the model's request where
    each provider's API takes one."""

    def test_openai_sends_a_user_message_with_the_picture_after_the_rounds_tool_messages(self, monkeypatch):
        server = _OpenAI(monkeypatch)
        providers.run_chat_turn(_cfg(), _PICTURE_ROUND, tools=_TOOLS)
        (request,) = server.requests
        sent = request["messages"]
        assert sent[3:5] == [
            {"role": "tool", "tool_call_id": "c1", "content": "the picture of n1"},
            {"role": "tool", "tool_call_id": "c2", "content": "not run"},
        ]
        (text, image) = sent[5]["content"]
        assert sent[5]["role"] == "user" and len(sent) == 6
        assert text == {"type": "text", "text": "The picture the tool result above describes."}
        assert image == {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(PNG)}"}}
        _no_pictures_key(sent)

    def test_openai_puts_the_picture_before_the_next_message(self, monkeypatch):
        """A round's pictures go right after its tool messages, before the
        reply that follows them."""
        server = _OpenAI(monkeypatch)
        followed = [*_PICTURE_ROUND, {"role": "assistant", "content": "It shows two bars."},
                    {"role": "user", "content": "and now?"}]
        providers.run_chat_turn(_cfg(), followed, tools=_TOOLS)
        roles = [message["role"] for message in server.requests[0]["messages"]]
        assert roles == ["system", "user", "assistant", "tool", "tool", "user", "assistant", "user"]
        assert server.requests[0]["messages"][5]["content"][1]["type"] == "image_url"

    def test_a_fenced_run_on_openai_gets_the_same_user_message(self, monkeypatch):
        server = _OpenAI(monkeypatch)
        providers.run_chat_turn(_cfg(), _FENCED_ROUND)
        sent = server.requests[0]["messages"]
        assert sent[3] == {"role": "user", "content": [
            {"type": "text", "text": "[tool result] view.picture: ok\nthe picture of n1"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(PNG)}"}},
        ]}
        _no_pictures_key(sent)

    def test_anthropic_puts_the_image_inside_the_tools_result(self, monkeypatch):
        server = _Anthropic(monkeypatch)
        providers.run_chat_turn(_cfg(api_type="anthropic", base_url=""), _PICTURE_ROUND,
                                tools=_TOOLS, max_output_tokens=100)
        (request,) = server.requests
        assert request["messages"][2:] == [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": [
                {"type": "text", "text": "the picture of n1"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _b64(PNG)}},
            ]},
            {"type": "tool_result", "tool_use_id": "c2", "content": "not run", "is_error": True},
        ]}]
        _no_pictures_key(request["messages"])

    def test_a_fenced_run_on_anthropic_gets_the_image_after_the_text(self, monkeypatch):
        server = _Anthropic(monkeypatch)
        providers.run_chat_turn(_cfg(api_type="anthropic", base_url=""), _FENCED_ROUND, max_output_tokens=100)
        assert server.requests[0]["messages"][-1] == {"role": "user", "content": [
            {"type": "text", "text": "[tool result] view.picture: ok\nthe picture of n1"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _b64(PNG)}},
        ]}

    def test_a_jpeg_goes_as_a_jpeg_on_openai_and_on_anthropic(self, monkeypatch):
        """A picture of an image a node made is a JPEG (node.output.picture):
        each API is told so, and gets it as data, never a link."""
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", (24, 16), (30, 120, 200)).save(out, "JPEG")
        jpeg = out.getvalue()
        result = {**_FENCED_ROUND[3], "content": "[tool result] node.output.picture: ok\nthe photo of row 1",
                  "pictures": [Picture(jpeg, pictures.JPEG_TYPE)]}
        fenced = [*_FENCED_ROUND[:3], result]

        openai = _OpenAI(monkeypatch)
        providers.run_chat_turn(_cfg(), fenced)
        assert openai.requests[0]["messages"][3]["content"][1] == {
            "type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(jpeg)}"}}
        anthropic = _Anthropic(monkeypatch)
        providers.run_chat_turn(_cfg(api_type="anthropic", base_url=""), fenced, max_output_tokens=100)
        assert anthropic.requests[0]["messages"][-1]["content"][1] == {
            "type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(jpeg)}}

    def test_gemini_puts_inline_data_beside_the_function_responses(self, monkeypatch):
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        providers.run_chat_turn(_cfg(api_type="gemini", base_url="", model="gemini-x"), _PICTURE_ROUND, tools=_TOOLS)
        (request,) = requests
        last = gemini.body(request)["contents"][-1]
        assert last["role"] == "user"
        first, second, picture = last["parts"]
        assert first == {"functionResponse": {"name": "view__picture", "response": {"result": "the picture of n1"}}}
        assert second == {"functionResponse": {"name": "view__picture", "response": {"error": "not run"}}}
        # google-genai writes the fields inside a part by their own names.
        assert picture["inlineData"]["mime_type"] == "image/png"
        assert _decoded(picture["inlineData"]["data"]) == PNG

    def test_a_fenced_run_on_gemini_gets_the_picture_after_the_text(self, monkeypatch):
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "ok"})))
        providers.run_chat_turn(_cfg(api_type="gemini", base_url="", model="gemini-x"), _FENCED_ROUND)
        last = gemini.body(requests[0])["contents"][-1]
        text, picture = last["parts"]
        assert text == {"text": "[tool result] view.picture: ok\nthe picture of n1"}
        assert picture["inlineData"]["mime_type"] == "image/png"
        assert _decoded(picture["inlineData"]["data"]) == PNG

    def test_the_scrubber_leaves_a_pictures_bytes_as_they_are(self, monkeypatch):
        """No saved key is scrubbed from a picture: its bytes are no text the
        model reads, whatever they hold, while the message's text is
        scrubbed as every text a model reads is."""
        server = _OpenAI(monkeypatch)
        held = Picture(PNG + b"sk-local-key-0123456789")
        message = {"role": "user", "content": "the key sk-local-key-0123456789", "pictures": [held]}
        providers.run_chat_turn(_cfg(), [message])
        (text, image) = server.requests[0]["messages"][0]["content"]
        assert "sk-local-key-0123456789" not in text["text"]
        assert image["image_url"]["url"] == f"data:image/png;base64,{_b64(held.data)}"


#: Why an endpoint refused a request, with the key the request went out on
#: in it, as a server may echo one: what the refusal raises keeps the words
#: and never the key.
_REFUSAL = "this request was not accepted for key sk-local-key-0123456789"
#: How a request each provider's API was sent shows a picture: OpenAI's
#: ``image_url`` part, Anthropic's ``image`` block, and Gemini's
#: ``inlineData`` part, as google-genai writes it on the wire.
_PICTURE_SHOWN = {"anthropic": '"type": "image"', "gemini": '"inlineData"', "openai_compatible": '"image_url"'}
#: Each round a turn sends with a picture in it, by its protocol, and the
#: tools it offers.
_ROUNDS = {"native": (_PICTURE_ROUND, _TOOLS), "fenced": (_FENCED_ROUND, None)}


def _refusing(monkeypatch, provider: str, status: int):
    """An endpoint of *provider* that answers every request with *status*
    for :data:`_REFUSAL`: its configuration, and what each request it was
    sent held, as text."""
    if provider == "gemini":
        from utk_curio.backend.tests._support import gemini_transport as gemini

        sent = gemini.send_to(monkeypatch, lambda request: gemini.refused(status, "INVALID_ARGUMENT", _REFUSAL))
        return (_cfg(api_type="gemini", base_url="", model="gemini-x"),
                lambda: [json.dumps(gemini.body(request)) for request in sent])
    error = _Refused(_REFUSAL, status)
    if provider == "anthropic":
        server = _Anthropic(monkeypatch, error=error)
        config = _cfg(api_type="anthropic", base_url="")
    else:
        server = _OpenAI(monkeypatch, error=error)
        config = _cfg()
    return config, lambda: [json.dumps(request, default=str) for request in server.requests]


def _asked(path: str, config, messages: list, offered) -> None:
    """One request of a turn on *config*, offering the tools *offered*:
    asked whole, or streamed and read to its end."""
    if path == "whole":
        providers.run_chat_turn(config, messages, max_output_tokens=100, tools=offered)
    else:
        list(providers.stream_chat_turn(config, messages, max_output_tokens=100, tools=offered))


def _without_pictures(messages: list) -> list:
    return [{key: value for key, value in message.items() if key != "pictures"} for message in messages]


class TestARefusedPicture:
    """An endpoint that refuses a request carrying a picture, with a 400, a
    413 or a 422, raises ``PicturesRefused`` on every provider, whole and
    streamed, native and fenced, whatever else the request carried: the
    picture may be what it refused, or what made the request too large, so
    the refusal says nothing of the tools the request offered, and the turn
    asks again without the picture (``test_view_picture_turns.py``). The
    same refusal of a request with no picture is what it was before
    pictures: a 400 or a 422 refuses the tools it offered, and a 413 is the
    endpoint's error, as it came."""

    @pytest.mark.parametrize("status", [400, 413, 422])
    @pytest.mark.parametrize("form", sorted(_ROUNDS))
    @pytest.mark.parametrize("path", ["whole", "streamed"])
    @pytest.mark.parametrize("provider", sorted(_PICTURE_SHOWN))
    def test_a_refusal_of_a_request_with_a_picture_raises_pictures_refused(
            self, monkeypatch, provider, path, form, status):
        config, sent = _refusing(monkeypatch, provider, status)
        messages, offered = _ROUNDS[form]
        with pytest.raises(providers.PicturesRefused) as refused:
            _asked(path, config, messages, offered)
        (request,) = sent()
        assert _PICTURE_SHOWN[provider] in request
        assert "this request was not accepted" in str(refused.value)
        assert "sk-local-key-0123456789" not in str(refused.value)

    @pytest.mark.parametrize("status", [400, 422])
    @pytest.mark.parametrize("path", ["whole", "streamed"])
    @pytest.mark.parametrize("provider", sorted(_PICTURE_SHOWN))
    def test_a_400_or_a_422_of_a_request_with_no_picture_refuses_its_tools(self, monkeypatch, provider, path, status):
        config, sent = _refusing(monkeypatch, provider, status)
        with pytest.raises(providers.NativeToolsRefused) as refused:
            _asked(path, config, _without_pictures(_PICTURE_ROUND), _TOOLS)
        (request,) = sent()
        assert _PICTURE_SHOWN[provider] not in request
        assert "this request was not accepted" in str(refused.value)

    @pytest.mark.parametrize("path", ["whole", "streamed"])
    @pytest.mark.parametrize("provider", sorted(_PICTURE_SHOWN))
    def test_a_413_of_a_request_with_no_picture_is_the_endpoints_error(self, monkeypatch, provider, path):
        config, sent = _refusing(monkeypatch, provider, 413)
        with pytest.raises(Exception) as failed:
            _asked(path, config, _without_pictures(_PICTURE_ROUND), _TOOLS)
        assert not isinstance(failed.value, (providers.PicturesRefused, providers.NativeToolsRefused,
                                             providers.ContextWindowExceeded))
        assert providers._status_code_of(failed.value) == 413
        assert len(sent()) == 1
        assert "this request was not accepted" in str(failed.value)
        assert "sk-local-key-0123456789" not in str(failed.value)


@pytest.fixture
def picture_trial(monkeypatch, _endpoint_not_asked_about_pictures):
    """These tests are about the picture trial, so it asks the (faked) endpoint."""
    monkeypatch.setattr(providers, "probe_pictures", _REAL_PROBE)


_USAGE = types.SimpleNamespace(prompt_tokens=20, completion_tokens=3)


class TestThePictureTrial:
    """Whether a model sees pictures is a trial's answer, per account,
    endpoint and model, asked the first time a run would send a picture and
    kept as the native-tools trial's is."""

    def test_the_trial_asks_the_checks_pages_question_with_a_picture_of_a_number(
            self, tmp_curio, monkeypatch, picture_trial):
        server = _OpenAI(monkeypatch, text="47")
        cc.picture_capability(_cfg(), USER)
        (request,) = server.requests
        assert "tools" not in request and request["max_tokens"] == providers.TRIAL_MAX_TOKENS
        (message,) = request["messages"]
        assert message["role"] == "user"
        question, image = message["content"]
        assert question == {"type": "text", "text": "What number does this picture show? Reply with the number alone."}
        assert image["image_url"]["url"] == (
            "data:image/png;base64," + _b64(pictures.drawn_number(pictures.TRIAL_NUMBER)))
        assert pictures.png_size(pictures.drawn_number(pictures.TRIAL_NUMBER)) == (150, 110)

    def test_a_model_that_reads_the_number_is_sent_pictures_and_the_answer_is_kept(
            self, tmp_curio, monkeypatch, picture_trial):
        server = _OpenAI(monkeypatch, text="The picture shows 47.", usage=_USAGE)
        found = cc.picture_capability(_cfg(), USER)
        assert (found.pictures, found.source) == (True, cc.SOURCE_TRIAL)
        remembered = model_catalog.remembered_picture_capability(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3")
        assert (remembered["pictures"], remembered["cause"]) == (True, providers.TRIAL_READ)
        # The trial is charged: its tokens are on the ledger, with the configuration.
        (probe,) = [e for e in ledger._read_entries(USER, ledger._today()) if e.get("note") == "picture-probe"]
        assert probe["usage"]["inputTokens"] == 20 and probe["llmConfigId"] == "llm-00000000000a"
        again = cc.picture_capability(_cfg(), USER)
        assert (again.pictures, again.source) == (True, cc.SOURCE_REMEMBERED)
        assert len(server.requests) == 1
        # Another model on the same server is asked on its own.
        cc.picture_capability(_cfg(model="mistral"), USER)
        assert [r["model"] for r in server.requests] == ["llama3", "mistral"]

    @pytest.mark.parametrize("answer, cause", [
        ({"text": "I cannot see any picture."}, providers.TRIAL_MISREAD),
        ({"text": "147"}, providers.TRIAL_MISREAD),
        ({"error": _Refused("image input is not supported for this model", 400)}, providers.TRIAL_REFUSED),
        ({"error": _Refused("unprocessable content", 422)}, providers.TRIAL_REFUSED),
    ], ids=["no-number", "another-number", "refused-400", "refused-422"])
    def test_a_wrong_answer_or_a_refusal_means_text_and_is_kept(
            self, tmp_curio, monkeypatch, picture_trial, answer, cause):
        server = _OpenAI(monkeypatch, **answer)
        found = cc.picture_capability(_cfg(), USER)
        assert (found.pictures, found.source) == (False, cc.SOURCE_TRIAL)
        remembered = model_catalog.remembered_picture_capability(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3")
        assert (remembered["pictures"], remembered["cause"]) == (False, cause)
        assert cc.picture_capability(_cfg(), USER).source == cc.SOURCE_REMEMBERED
        assert len(server.requests) == 1

    def test_an_endpoint_that_cannot_be_asked_gets_text_and_is_asked_again(
            self, tmp_curio, monkeypatch, picture_trial):
        server = _OpenAI(monkeypatch, error=ConnectionError("no route to host"))
        found = cc.picture_capability(_cfg(), USER)
        assert (found.pictures, found.source) == (False, cc.SOURCE_UNKNOWN)
        assert model_catalog.remembered_picture_capability(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3") is None
        cc.picture_capability(_cfg(), USER)
        assert len(server.requests) == 2

    def test_a_trial_the_cap_cut_before_a_word_says_nothing_of_pictures(self, monkeypatch, picture_trial):
        monkeypatch.setattr(providers, "_picture_trial_turn", lambda config, messages, limit, sink: ChatTurn(
            text="", stop_reason="length"))
        found, _reason, cause = providers.probe_pictures(_cfg())
        assert (found, cause) == (None, providers.TRIAL_CUT)

    def test_anthropic_is_asked_with_the_image_after_the_question(self, tmp_curio, monkeypatch, picture_trial):
        server = _Anthropic(monkeypatch, text="47")
        found = cc.picture_capability(_cfg(api_type="anthropic", base_url="", model="claude-x"), USER)
        assert (found.pictures, found.source) == (True, cc.SOURCE_TRIAL)
        (request,) = server.requests
        ((question, image),) = [message["content"] for message in request["messages"]]
        assert question["text"] == "What number does this picture show? Reply with the number alone."
        assert image["source"]["data"] == _b64(pictures.drawn_number(pictures.TRIAL_NUMBER))

    def test_gemini_is_asked_with_the_picture_after_the_question(self, tmp_curio, monkeypatch, picture_trial):
        from utk_curio.backend.tests._support import gemini_transport as gemini

        requests = gemini.send_to(monkeypatch, lambda request: gemini.answered(gemini.reply({"text": "47"})))
        found = cc.picture_capability(_cfg(api_type="gemini", base_url="", model="gemini-x"), USER)
        assert (found.pictures, found.source) == (True, cc.SOURCE_TRIAL)
        ((content,),) = [gemini.body(request)["contents"] for request in requests]
        question, picture = content["parts"]
        assert question == {"text": "What number does this picture show? Reply with the number alone."}
        assert picture["inlineData"]["mime_type"] == "image/png"
        assert _decoded(picture["inlineData"]["data"]) == pictures.drawn_number(pictures.TRIAL_NUMBER)

    def test_the_scripted_provider_answers_what_the_script_says(self, tmp_curio):
        testing_provider.reset()
        assert cc.picture_capability(_cfg(api_type="testing"), USER).pictures is False
        testing_provider.script_chat_capabilities(tools=True, pictures=True)
        found = cc.picture_capability(_cfg(api_type="testing"), USER)
        assert (found.pictures, found.source) == (True, cc.SOURCE_SCRIPTED)
        testing_provider.reset()
        assert cc.picture_capability(_cfg(api_type="testing"), USER).pictures is False

    def test_a_tools_trial_keeps_the_picture_record(self, tmp_curio):
        """The tools' record is written whole; the pictures' is a file of its
        own, so one never takes the other's answer away."""
        model_catalog.remember_picture_capability(USER, "openai_compatible", "http://x.invalid/v1", "m",
                                                  {"pictures": True, "reason": "read", "cause": "read"})
        model_catalog.remember_chat_capabilities(USER, "openai_compatible", "http://x.invalid/v1", "m",
                                                 {"tools": True, "reason": "called", "cause": "called"})
        assert model_catalog.remembered_picture_capability(
            USER, "openai_compatible", "http://x.invalid/v1", "m")["pictures"] is True
        assert model_catalog.remembered_chat_capabilities(
            USER, "openai_compatible", "http://x.invalid/v1", "m")["tools"] is True

    def test_the_trials_picture_is_a_png_of_the_number(self):
        drawn = pictures.drawn_number("47")
        assert drawn.startswith(pictures.PNG_SIGNATURE)
        assert pictures.png_size(drawn) == (150, 110)
        assert pictures.says_number("It shows 47.", "47")
        assert not pictures.says_number("1470", "47") and not pictures.says_number("4.7", "47")


def _png_head(width: int, height: int) -> bytes:
    """A PNG's signature and header giving *width* by *height* pixels, and nothing after."""
    return pictures.PNG_SIGNATURE + struct.pack(">I4sII", 13, b"IHDR", width, height) + bytes(9)


def _answered(body: bytes, content_type=pictures.MEDIA_TYPE, length="body"):
    """The answer a tab's request with *body* reads as, its length declared
    as the body's unless *length* says otherwise."""
    return view_pictures.answer_of(io.BytesIO(body).read, content_type, len(body) if length == "body" else length)


def _refused(body: bytes, content_type=pictures.MEDIA_TYPE, length="body") -> int:
    with pytest.raises(AgentServiceError) as refused:
        _answered(body, content_type, length)
    return refused.value.status


class TestATabsAnswer:
    """A tab's answer is the PNG it drew, read no further than its signature
    and header, within the bounds the tab scales to, or why it drew none."""

    def test_a_png_within_the_bounds_is_taken_with_the_size_its_header_gives(self):
        answer = _answered(PNG)
        assert (answer.png, answer.width, answer.height, answer.declined) == (PNG, 150, 110, None)
        assert _answered(PNG, "image/png; charset=binary").png == PNG
        edge = _png_head(pictures.MAX_SIDE, pictures.MAX_SIDE)
        assert (_answered(edge).width, _answered(edge).height) == (pictures.MAX_SIDE, pictures.MAX_SIDE)

    def test_a_body_whose_length_is_over_the_bound_is_refused_unread(self):
        def never_read(size):
            raise AssertionError("a body whose length is over the bound was read")

        with pytest.raises(AgentServiceError) as refused:
            view_pictures.answer_of(never_read, pictures.MEDIA_TYPE, pictures.MAX_BYTES + 1)
        assert refused.value.status == 413

    def test_a_body_longer_than_the_bound_is_refused_whatever_its_length_says(self):
        assert _refused(PNG + bytes(pictures.MAX_BYTES), length=None) == 413
        assert _refused(PNG + bytes(pictures.MAX_BYTES), length=len(PNG)) == 413

    def test_a_body_read_in_pieces_is_read_whole(self):
        body = io.BytesIO(PNG)
        answer = view_pictures.answer_of(lambda size: body.read(min(size, 7)), pictures.MEDIA_TYPE, None)
        assert answer.png == PNG

    @pytest.mark.parametrize("body", [
        b"", b"GIF89a" + bytes(40), b"\xff\xd8\xff\xe0" + bytes(40), pictures.PNG_SIGNATURE,
        pictures.PNG_SIGNATURE + struct.pack(">I4sII", 13, b"IDAT", 10, 10),
        pictures.PNG_SIGNATURE + struct.pack(">I4sII", 12, b"IHDR", 10, 10),
    ], ids=["empty", "gif", "jpeg", "signature-alone", "no-header", "header-of-another-length"])
    def test_a_body_that_is_no_png_is_refused(self, body):
        assert _refused(body) == 415

    @pytest.mark.parametrize("width, height", [
        (pictures.MAX_SIDE + 1, 10), (10, pictures.MAX_SIDE + 1), (0, 10), (10, 0), (2 ** 32 - 1, 10),
    ])
    def test_a_header_past_the_bounds_is_refused(self, width, height):
        assert _refused(_png_head(width, height)) == 422

    @pytest.mark.parametrize("why", sorted(pictures.DECLINES))
    def test_a_tab_says_why_it_drew_none(self, why):
        answer = _answered(json.dumps({"declined": why}).encode("utf-8"), "application/json")
        assert (answer.png, answer.declined) == (b"", why)

    @pytest.mark.parametrize("body", [b'{"declined": "tired"}', b'{"declined": null}', b"[]", b"not json", b"\xff"])
    def test_a_reason_that_is_none_of_the_tabs_is_refused(self, body):
        assert _refused(body, "application/json") == 400

    def test_the_bounds_are_the_ones_the_tab_reads(self):
        """The tab and the server read one file: 1,600 pixels on the longer
        side and 1 MB, and the reasons a tab gives for drawing none."""
        assert (pictures.MAX_SIDE, pictures.MAX_BYTES) == (1600, 1024 * 1024)
        assert pictures.DECLINES == {"not-drawn", "no-view", "no-picture", "draw-failed"}


#: Who asks in the store's tests: bob's account, and a hosted guest's sign-in.
_BOB = {"account": "5", "name": "Bob"}
_GUEST = {"account": "9", "name": "Guest"}


def _kept(project: str, **overrides) -> str:
    fields = dict(width=150, height=110, asked_by=_BOB, sign_in=None, attachment_id="att-1", session_id="s-1",
                  node_id="chart", view=None)
    fields.update(overrides)
    data = fields.pop("data", PNG)
    return picture_store.keep(USER, project, data, **fields)


class TestThePictureStore:
    """A picture is kept beside the dataflow's chats for whoever asked, and
    goes with its chat, its attachment, or after its days."""

    def test_only_whoever_asked_reads_a_picture(self, tmp_curio):
        project = str(uuid.uuid4())
        picture_id = _kept(project)
        assert picture_store.read(USER, project, picture_id, attachment_id="att-1", account="5", sign_in=None) == PNG
        with pytest.raises(picture_store.NotYours):
            picture_store.read(USER, project, picture_id, attachment_id="att-1", account="6", sign_in=None)
        with pytest.raises(picture_store.NotYours):
            picture_store.read(USER, project, picture_id, attachment_id="att-1", account=None, sign_in=None)

    def test_on_the_guest_account_only_the_sign_in_that_asked_reads_it(self, tmp_curio):
        project = str(uuid.uuid4())
        picture_id = _kept(project, asked_by=_GUEST, sign_in="sign-in-a")
        assert picture_store.read(USER, project, picture_id, attachment_id="att-1", account="9",
                                  sign_in="sign-in-a") == PNG
        for other in ("sign-in-b", None):
            with pytest.raises(picture_store.NotYours):
                picture_store.read(USER, project, picture_id, attachment_id="att-1", account="9", sign_in=other)

    def test_a_picture_is_found_in_its_own_chat_alone(self, tmp_curio):
        project = str(uuid.uuid4())
        picture_id = _kept(project)
        for chat, wanted in (("att-2", picture_id), ("att-1", uuid.uuid4().hex), ("att-1", "../x"),
                             ("att-1", picture_id.upper())):
            with pytest.raises(picture_store.NotKept):
                picture_store.read(USER, project, wanted, attachment_id=chat, account="5", sign_in=None)
        with pytest.raises(picture_store.NotKept):
            picture_store.read(USER, str(uuid.uuid4()), picture_id, attachment_id="att-1", account="5", sign_in=None)

    def test_its_record_names_who_asked_and_what_it_shows_and_never_holds_its_bytes(self, tmp_curio):
        project = str(uuid.uuid4())
        picture_id = _kept(project, view="m2", now=1000.0)
        folder = picture_store.pictures_dir(USER, project)
        record = json.loads((folder / f"{picture_id}.json").read_text(encoding="utf-8"))
        assert record == {"pictureId": picture_id, "askedBy": _BOB, "signIn": None, "attachmentId": "att-1",
                          "sessionId": "s-1", "nodeId": "chart", "view": "m2", "width": 150, "height": 110,
                          "keptAt": 1000.0}
        assert (folder / f"{picture_id}.png").read_bytes() == PNG
        assert sorted(path.name for path in folder.iterdir()) == sorted([f"{picture_id}.json", f"{picture_id}.png"])

    def test_a_picture_past_its_days_is_refused_and_removed(self, tmp_curio):
        project = str(uuid.uuid4())
        now = 2_000_000_000.0
        picture_id = _kept(project, now=now - picture_store.KEPT_S)
        fresh = _kept(project, now=now - picture_store.KEPT_S + 60)
        with pytest.raises(picture_store.NotKept):
            picture_store.read(USER, project, picture_id, attachment_id="att-1", account="5", sign_in=None, now=now)
        folder = picture_store.pictures_dir(USER, project)
        assert not (folder / f"{picture_id}.png").exists() and not (folder / f"{picture_id}.json").exists()
        assert picture_store.read(USER, project, fresh, attachment_id="att-1", account="5", sign_in=None,
                                  now=now) == PNG
        assert picture_store.KEPT_S == 30 * 24 * 3600

    def test_a_chat_or_attachments_that_go_take_their_pictures_and_no_others(self, tmp_curio):
        project = str(uuid.uuid4())
        first, second = _kept(project, attachment_id="att-1"), _kept(project, attachment_id="att-1")
        other, third = _kept(project, attachment_id="att-2"), _kept(project, attachment_id="att-3")
        folder = picture_store.pictures_dir(USER, project)
        picture_store.forget_chat(USER, project, "att-1")
        assert {path.stem for path in folder.iterdir()} == {other, third}
        picture_store.forget_attachments(USER, project, ["att-2", "att-9"])
        assert {path.stem for path in folder.iterdir()} == {third}
        assert first != second

    def test_the_sweep_removes_what_is_past_its_days_in_every_dataflow(self, tmp_curio):
        now = 2_000_000_000.0
        one, two = str(uuid.uuid4()), str(uuid.uuid4())
        old = _kept(one, now=now - picture_store.KEPT_S - 1)
        kept = _kept(one, now=now - 60)
        also_old = picture_store.keep("8", two, PNG, width=150, height=110, asked_by=_BOB, sign_in=None,
                                      attachment_id="att-1", session_id=None, node_id="chart", view=None,
                                      now=now - picture_store.KEPT_S - 1)
        # A PNG no record names, as a keep cut short leaves: removed once it is as old.
        loose_old = picture_store.pictures_dir(USER, one) / f"{uuid.uuid4().hex}.png"
        loose_new = picture_store.pictures_dir(USER, one) / f"{uuid.uuid4().hex}.png"
        loose_old.write_bytes(PNG)
        loose_new.write_bytes(PNG)
        os.utime(loose_old, (now - picture_store.KEPT_S - 1, now - picture_store.KEPT_S - 1))
        os.utime(loose_new, (now - 60, now - 60))

        assert picture_store.sweep(now=now) == 3
        assert {path.name for path in picture_store.pictures_dir(USER, one).iterdir()} == {
            f"{kept}.png", f"{kept}.json", loose_new.name}
        assert list(picture_store.pictures_dir("8", two).iterdir()) == []
        assert old != also_old

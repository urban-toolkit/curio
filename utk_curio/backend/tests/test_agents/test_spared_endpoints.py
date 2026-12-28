"""An endpoint is asked for nothing a turn can do without, for ten minutes, once it does not suit it.

A turn can do without some of its requests, such as the pick of its message's
skills (``application/skill_picks.py``, whose chats are in
``test_skill_picks.py``). An endpoint, its API type, base URL and model as one
key asks it, is spared them (``providers.spared``) from the moment its server
answers any request there with a 429, one that is sent again and answered among
them, or once its model left two of them in a row with no answer. Whoever asks
the same model with another key goes on asking for them.

The 429s are the SDKs' own: a server on 127.0.0.1 answers each request with one,
or its first request alone.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.tests.test_agents import test_model_server_stalls as stalls
from utk_curio.backend.tests.test_agents import test_own_model_failures as failures
from utk_curio.backend.tests.test_agents.test_own_model_failures import failing  # noqa: F401 - a fixture

#: The trials of an endpoint, which this suite's fixtures put aside.
TOOLS_TRIAL, PICTURE_TRIAL = providers.probe_native_tools, providers.probe_pictures

#: Each way a request goes to a model's server.
ASKED = {
    "a whole turn": lambda config: providers.run_chat_turn(config, stalls.MESSAGES),
    "a streamed turn": lambda config: list(providers.stream_chat_turn(config, stalls.MESSAGES)),
    "a picture trial": PICTURE_TRIAL,
    "a listing": lambda config: providers.list_provider_models(config, max_retries=0),
    "/monitor's check": lambda config: providers.model_reply_outcome(config, seconds=5),
}
APIS = ["openai_compatible", "anthropic", "gemini"]


def _spared_by(ask, config: ProviderConfig) -> bool:
    """Whether asking *config*'s server, whatever comes of it, spares it."""
    assert not providers.spared(config)
    with contextlib.suppress(Exception):
        ask(config)
    return providers.spared(config)


@pytest.mark.parametrize("api_type, asked", [
    *((api_type, asked) for api_type in APIS for asked in ASKED), ("openai_compatible", "a native-tools trial"),
])
def test_a_429_of_any_request_spares_its_endpoint(failing, api_type, asked):  # noqa: F811 - the fixture above
    ask = {**ASKED, "a native-tools trial": TOOLS_TRIAL}[asked]
    assert _spared_by(ask, failing(api_type, "429"))


@pytest.mark.parametrize("asked", ["a whole turn", "a streamed turn"])
@pytest.mark.parametrize("api_type", ["openai_compatible", "anthropic"])
def test_a_429_an_open_stream_names_spares_its_endpoint_too(
        failing, monkeypatch, api_type, asked):  # noqa: F811 - the fixture above
    """As a gateway sends one, in a stream it opened with a 200."""
    monkeypatch.setitem(failures._FAILS, "429-in-its-stream",
                        failures._in_its_stream(type="rate_limit_error", code="429"))
    assert _spared_by(ASKED[asked], failing(api_type, "429-in-its-stream"))


@pytest.mark.parametrize("how", ["500", "400", "dropped", "in-its-stream"])
@pytest.mark.parametrize("api_type", ["openai_compatible", "anthropic"])
def test_no_other_failure_spares_an_endpoint(failing, api_type, how):  # noqa: F811 - the fixture above
    assert not _spared_by(ASKED["a whole turn"], failing(api_type, how))


# -- a 429 the request got past -------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    """One request of a server that turns its first one down with a 429 and
    answers the next, as an OpenAI-compatible server or as Anthropic's."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append(self.path)
        if len(self.server.asked) == 1:
            error = {"type": "rate_limit_error", "message": "Too many requests"}
            self._answer(429, "application/json", json.dumps({"type": "error", "error": error}))
        elif self.path.endswith("/messages"):
            self._answer(200, "application/json", json.dumps({
                "id": "msg-stub", "type": "message", "role": "assistant", "model": "test-model",
                "content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1}}))
        else:
            events = [stalls._chunk({"role": "assistant", "content": "OK"}), stalls._chunk({}, "stop")]
            self._answer(200, "text/event-stream",
                         "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n")

    def _answer(self, status: int, kind: str, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        # What an SDK that sends the request again waits first.
        self.send_header("retry-after-ms", "1")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def busy_once(monkeypatch):
    """A server whose first request alone gets a 429."""
    monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads, server.asked = True, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("api_type", ["openai_compatible", "anthropic"])
def test_a_429_that_is_waited_out_and_answered_spares_its_endpoint_too(busy_once, api_type):
    """A turn's call, made under its Stop and its clock, is sent again after
    the 429, by Curio or by the SDK, and answers: its caller sees no failure,
    and the endpoint is spared all the same."""
    port = busy_once.server_address[1]
    config = ProviderConfig(api_key="test-key", api_type=api_type, model="test-model", on_deployment=True,
                            base_url=f"http://127.0.0.1:{port}" + ("/v1" if api_type == "openai_compatible" else ""))
    with providers.bounded(lambda: False):
        turn = providers.run_chat_turn(config, stalls.MESSAGES, max_output_tokens=16)
    assert (turn.text, len(busy_once.asked)) == ("OK", 2), busy_once.asked
    assert providers.spared(config)


# -- for how long, and which ----------------------------------------------------

CONFIG = ProviderConfig(api_key="a-key", api_type="openai_compatible", base_url="http://model.invalid/v1",
                        model="a-model")


@pytest.fixture()
def clock(monkeypatch):
    """The clock an endpoint is spared by, in seconds: ``clock[0]``."""
    now = [5_000.0]
    monkeypatch.setattr(providers, "_lookup_clock", lambda: now[0])
    return now


#: Each part of :data:`CONFIG` that another endpoint, or another person's, differs in.
OTHERS = [dataclasses.replace(CONFIG, **{name: other}) for name, other in (
    ("api_type", "anthropic"), ("base_url", "http://another.invalid/v1"), ("model", "another-model"),
    ("api_key", "another-key"), ("api_key", None))]


def test_an_endpoint_is_spared_for_ten_minutes_by_its_api_type_its_url_its_model_and_its_key(clock):
    providers.spare(CONFIG)
    assert [providers.spared(config) for config in (CONFIG, dataclasses.replace(CONFIG), *OTHERS)] == [
        True, True, False, False, False, False, False]
    clock[0] += 599
    assert providers.spared(CONFIG)
    clock[0] += 1
    assert not providers.spared(CONFIG)


def test_one_persons_busy_key_leaves_the_requests_of_everyone_else_on_that_model(clock):
    """What each key's requests got is counted apart, and what tells the keys
    apart holds none of them: a hash that another start gives anew."""
    another = dataclasses.replace(CONFIG, api_key="another-key")
    for config in (CONFIG, another, CONFIG):
        providers.note_optional(config, answered=False)
    assert (providers.spared(CONFIG), providers.spared(another)) == (True, False)
    kept = repr((providers._spared_at, providers._missed))
    assert CONFIG.model in kept and not [config.api_key for config in (CONFIG, another) if config.api_key in kept]


def test_what_tells_a_key_apart_is_new_at_each_start(monkeypatch):
    now = providers._on_its_key(CONFIG)
    assert providers._on_its_key(CONFIG) == now
    monkeypatch.setattr(providers, "_KEY_SALT", b"another start's")
    assert providers._on_its_key(CONFIG)[:3] == now[:3] and providers._on_its_key(CONFIG)[3] != now[3]


def test_two_requests_in_a_row_with_no_answer_spare_an_endpoint_and_an_answer_begins_the_count_again(clock):
    def left(*answers) -> bool:
        for answered in answers:
            providers.note_optional(CONFIG, answered=answered)
        return providers.spared(CONFIG)

    assert not left(False, True, False)
    assert not left(True) and not left(False)
    assert left(False)
    clock[0] += 600
    # Asked again, one more with no answer is the last of three in a row.
    assert not providers.spared(CONFIG) and left(False)
    clock[0] += 600
    assert not left(True, False) and left(False)
    providers.forget_spared()
    assert not left(False)

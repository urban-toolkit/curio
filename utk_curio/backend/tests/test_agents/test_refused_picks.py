"""A model's server that refuses a request holding the skills picked for its message.

A turn holds the skills picked for its message whole (``skill_picks.py``), so
its requests are longer than the chat's own, by text that is in no other. One
the server refuses with a 400, 413 or 422, for a reason Curio does not know, is
asked once more without them, on the same protocol
(``turn_loop.AttachmentTurn._set_the_picks_aside``). Only a refusal of that one
says what any other does: that the model takes no tools, which the account
keeps, or that the turn failed. A refused picture and a request Curio knows as
too long (``test_skill_picks.py``) keep their own ways.

The server is ``test_view_picture_turns.py``'s, behind each API Curio speaks,
and its model picks one skill for each message.
"""

from __future__ import annotations

import uuid

import pytest

from utk_curio.backend.app.agents.domain import agent_text, builtin
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn
from utk_curio.backend.app.agents.repositories import model_catalog
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_own_model_failures as failures
from utk_curio.backend.tests.test_agents import test_view_picture_turns as pictured
from utk_curio.backend.tests.test_agents.test_own_model_failures import failing  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_skill_picks import picking  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_turn_jobs import _ask, _end, _session
from utk_curio.backend.tests.test_agents.test_view_picture_turns import (  # noqa: F401 - flow and tabs are fixtures
    ALICE,
    SERVER_REPLY,
    flow,
    tabs,
)

#: The skill the model picks, which alice's agent lists and its chat on a
#: chart does not hold.
SKILL = "provenance"
ASKS = "What does the chart show?"


def _holds(request: dict) -> bool:
    """Whether a *request* of a turn holds the picked skill whole."""
    return f'<skill_content name="{SKILL}">' in request["messages"][0]["content"]


class _Server(pictured._ModelServer):
    """The model's server, which answers each pick with :data:`SKILL` and
    keeps every request of the turns, refused or not."""

    def _answer(self, config, messages: list, tools) -> ChatTurn:
        if messages[0]["role"] == "user":
            return ChatTurn(text=SKILL, stop_reason="stop")
        return super()._answer(config, messages, tools)

    def got(self) -> list[tuple]:
        """Of each request of the turns: whether it offered tools, whether it
        held the picked skill, and whether it carried a picture."""
        return [(request["offered"], _holds(request), request["picture"]) for request in self.requests]


class _Endpoint:
    """Curio's own endpoint as alice's turns run on it, and what her account
    keeps of its tools."""

    def __init__(self, flow, monkeypatch, api_type: str = "openai_compatible", *, native: bool):
        self.key, self.on = pictured._owner_key(flow), pictured._on_curios_endpoint(flow, monkeypatch, api_type, native)
        self.kept_before, self.recorded = self.kept(), pictured._refusals_recorded(monkeypatch)

    def kept(self) -> dict | None:
        return model_catalog.remembered_chat_capabilities(self.key, *self.on)

    def says_nothing_of_tools(self) -> bool:
        """Whether nothing was recorded of the endpoint's tools since."""
        return self.recorded == [] and self.kept() == self.kept_before


def _pins(flow) -> dict:
    return _session(flow, ALICE)["turns"][-1]["execution"]["pins"]


def _failed_on(flow, path: str) -> None:
    """alice asks through *path* (``pictured._asked_on``), and her turn fails."""
    if path == "run":
        ran = flow.client.post(f"/api/agents/projects/{flow.project}/attachments/{flow.att}/run",
                               json={"message": ASKS}, headers=_auth(ALICE))
        assert ran.status_code == 502, ran.get_data(as_text=True)
        return
    ask_id = uuid.uuid4().hex
    assert _ask(flow, ALICE, ASKS, ask_id=ask_id).status_code == 202
    ended = _end(flow, ALICE, ask_id)
    assert ended["event"] == "error", ended


@pytest.mark.parametrize("api_type, path, native, status", [
    ("openai_compatible", "run", True, 400),
    ("openai_compatible", "turns", True, 413),
    ("openai_compatible", "turns", True, 422),
    ("openai_compatible", "run", False, 413),
    ("openai_compatible", "turns", False, 400),
    ("anthropic", "turns", True, 400),
    ("anthropic", "run", False, 422),
    ("gemini", "run", True, 400),
    ("gemini", "turns", False, 413),
])
def test_a_request_refused_with_the_picked_skills_is_asked_once_more_without_them(
        flow, picking, monkeypatch, api_type, path, native, status):  # noqa: F811 - the fixtures above
    """The two requests differ in their system turn alone, whose list reads
    under its own words again. The turn answers on the protocol it began on,
    nothing is recorded of the endpoint's tools, and the record names no
    picked skill."""
    endpoint = _Endpoint(flow, monkeypatch, api_type, native=native)
    server = _Server(monkeypatch, status, _holds, looks=())

    assert pictured._asked_on(flow, path, ASKS) == SERVER_REPLY
    assert server.got() == [(native, True, False), (native, False, False)]
    refused, again = (request["messages"] for request in server.requests)
    assert refused[1:] == again[1:]
    picked_words, words = (agent_text.section(builtin.FRAMES_FILE, name)
                           for name in ("skill-catalog-picked", "skill-catalog"))
    assert picked_words in refused[0]["content"] and words not in refused[0]["content"]
    assert words in again[0]["content"] and picked_words not in again[0]["content"]
    assert endpoint.says_nothing_of_tools(), endpoint.recorded
    pins = _pins(flow)
    assert (pins["provider"], pins["toolProtocol"]) == (api_type, "native" if native else "fenced")
    assert "nativeToolsRefused" not in pins and "picked" not in pins["skills"], pins


@pytest.mark.parametrize("asked", ["whole", "streamed"])
@pytest.mark.parametrize("code, refused", [("400", True), ("413", True), ("422", True), ("429", False), ("500", False)])
def test_a_refusal_that_an_open_stream_names_is_one_too(
        failing, monkeypatch, asked, code, refused):  # noqa: F811 - the fixture above
    """As a gateway sends one, in a stream it opened with a 200."""
    monkeypatch.setitem(failures._FAILS, "in-an-open-stream", failures._in_its_stream(code=code))
    failure = failures._failure(failing("openai_compatible", "in-an-open-stream"), asked)
    assert providers.is_refusal(failure) is refused


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("path", ["run", "turns"])
def test_a_refusal_without_the_picked_skills_too_is_of_the_tools(
        flow, picking, monkeypatch, path, status):  # noqa: F811 - the fixtures above
    """The model takes no tools: the turn goes on fenced, once the request
    without the picked skills was refused as well, and holds them again, as
    they were not what the server refused. The account keeps the refusal."""
    endpoint = _Endpoint(flow, monkeypatch, native=True)
    server = _Server(monkeypatch, status, lambda request: request["offered"], looks=())

    assert pictured._asked_on(flow, path, ASKS) == SERVER_REPLY
    assert server.got() == [(True, True, False), (True, False, False), (False, True, False)]
    assert len(endpoint.recorded) == 1
    assert (endpoint.kept()["tools"], endpoint.kept()["cause"]) == (False, providers.TRIAL_REFUSED)
    pins = _pins(flow)
    assert (pins["toolProtocol"], pins["nativeToolsRefused"], pins["skills"]["picked"]) == ("fenced", True, [SKILL])


@pytest.mark.parametrize("native, status, got", [
    (True, 400, [(True, True), (True, False), (False, True), (False, False)]),
    (True, 413, [(True, True), (True, False)]),
    (False, 422, [(False, True), (False, False)]),
])
@pytest.mark.parametrize("path", ["run", "turns"])
def test_a_turn_whose_server_refuses_every_request_fails_and_records_nothing(
        flow, picking, monkeypatch, path, native, status, got):  # noqa: F811 - the fixtures above
    endpoint = _Endpoint(flow, monkeypatch, native=native)
    server = _Server(monkeypatch, status, lambda _request: True, looks=())

    _failed_on(flow, path)
    assert server.got() == [(offered, held, False) for offered, held in got]
    assert endpoint.says_nothing_of_tools(), endpoint.recorded


def test_a_later_request_refused_keeps_what_the_turn_did_before(
        flow, picking, monkeypatch):  # noqa: F811 - the fixtures above
    """The request that holds the first call's result too is refused, and
    asked again without the picked skill, the result still in it."""
    endpoint = _Endpoint(flow, monkeypatch, native=True)
    # A look then answers in words, so no request carries a picture.
    model_catalog.remember_picture_capability(endpoint.key, *endpoint.on, {
        "pictures": False, "reason": "it read no number", "cause": providers.TRIAL_MISREAD})
    server = _Server(monkeypatch, 400, lambda request: _holds(request) and len(server.requests) > 1)

    assert pictured._asked_on(flow, "turns", ASKS) == SERVER_REPLY
    assert server.got() == [(True, True, False), (True, True, False), (True, False, False)]
    refused, again = (request["messages"] for request in server.requests[1:])
    assert refused[1:] == again[1:] and refused[-1]["role"] == "tool"
    assert endpoint.says_nothing_of_tools(), endpoint.recorded


def test_picked_skills_a_server_did_refuse_do_not_come_back_with_a_later_fallback(
        flow, picking, monkeypatch):  # noqa: F811 - the fixtures above
    """The first request was answered once it held none of them. A later one
    is refused for its tools, and its fenced form holds none either."""
    endpoint = _Endpoint(flow, monkeypatch, native=True)
    model_catalog.remember_picture_capability(endpoint.key, *endpoint.on, {
        "pictures": False, "reason": "it read no number", "cause": providers.TRIAL_MISREAD})
    server = _Server(monkeypatch, 400, lambda request: _holds(request) or (
        request["offered"] and len(server.requests) > 2), looks=(2,))

    assert pictured._asked_on(flow, "turns", ASKS) == SERVER_REPLY
    assert server.got() == [(True, True, False), (True, False, False), (True, False, False), (False, False, False)]
    pins = _pins(flow)
    assert pins["nativeToolsRefused"] is True and "picked" not in pins["skills"], pins


@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
def test_a_refused_picture_is_left_out_and_the_picked_skills_stay(
        flow, tabs, picking, monkeypatch, native):  # noqa: F811 - the fixtures above
    endpoint = _Endpoint(flow, monkeypatch, native=native)
    server = _Server(monkeypatch, 400, lambda request: request["picture"])
    pictured._drawn_at_once(monkeypatch)
    tabs(ALICE)

    assert pictured._asked_on(flow, "turns", ASKS) == SERVER_REPLY
    assert server.got() == [(native, True, False), (native, True, True), (native, True, False)]
    assert endpoint.says_nothing_of_tools(), endpoint.recorded
    assert _pins(flow)["skills"]["picked"] == [SKILL]


def test_a_refusal_after_the_answer_began_ends_the_turn(
        flow, picking, monkeypatch):  # noqa: F811 - the fixtures above
    """People read the start of the answer already, so nothing is asked again."""
    class _BreaksOff(_Server):
        def _streamed(self, config, messages, max_output_tokens, usage_out, tools, tool_choice, finish):
            self._answer(config, messages, tools)
            yield "The bars "
            raise pictured._Refusing("the model's server took none of this request (400)", 400)

    endpoint = _Endpoint(flow, monkeypatch, native=True)
    server = _BreaksOff(monkeypatch, 400, lambda _request: False, looks=())

    _failed_on(flow, "turns")
    assert server.got() == [(True, True, False)]
    assert endpoint.says_nothing_of_tools(), endpoint.recorded

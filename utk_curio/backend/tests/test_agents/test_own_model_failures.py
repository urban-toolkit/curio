"""What a failed reply of one of this Curio's own models says.

A chat, a delegate's card, their transcripts and the model that asked a
delegate read one of Curio's own sentences (``messages.md``), by how the request
to the model's server ended. What the server said is in the backend's log, once
for each turn and each delegate that failed. A fault of Curio's own code, in a
turn or in a Solve, names its class alone, and is in that log with its
traceback. An endpoint a person configured keeps the words its server gave, and
the log holds none of them.

The failures are the SDKs' own: a server on 127.0.0.1 fails every request, and
what it says holds a word nothing else here says (:data:`SENTINEL`).
"""
from __future__ import annotations

import dataclasses
import json
import logging
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utk_curio.backend.app.agents.infrastructure import provider_config, providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_source_grounding_routes as grounding_routes
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import project  # noqa: F401 - a dataflow of one loader

#: The word only the model's server says, and what it says as it fails.
SENTINEL = "quillwort"
SAID = f"the {SENTINEL} worker is not ready"
#: The key of this Curio's own model.
KEY = "a-key-only-this-test-uses"
MESSAGES = [{"role": "user", "content": "Where are the parks?"}]
#: The trial of an endpoint's native tools, which this suite's fixture puts aside.
TOOLS_TRIAL = providers.probe_native_tools

#: What is said when a model's server gave no whole answer, and no status that says why.
NO_ANSWER = "the model's server could not be reached, or dropped the request; try again in a moment, or pick another model"
#: How a model's server fails its requests, and what is said of each.
READ = {
    "refused": NO_ANSWER,
    "dropped": NO_ANSWER,
    "no-status": NO_ANSWER,
    "held": "the model's server took too long to answer; try again in a moment, or pick another model",
    "429": "the model's server is busy (HTTP 429); try again in a moment, or pick another model",
    "500": "the model's server failed (HTTP 500); try again in a moment, or pick another model",
    "400": "the model's server refused the request (HTTP 400); pick another model, or tell whoever runs this Curio",
    "in-its-stream": "the model's server failed (HTTP 529); try again in a moment, or pick another model",
    "unreadable": "the model's server sent an answer Curio could not read; try again, or pick another model",
    "too-long": "this is longer than the model can read at once; start a new chat, or pick another model",
}
#: Each API with the ways its model is failed here. An OpenAI-compatible request its server holds says that the
#: server stopped sending (``test_model_server_stalls.py``).
WAYS = [
    *(("openai_compatible", how) for how in READ if how != "held"),
    *(("anthropic", how) for how in READ if how != "held"),
    *(("gemini", how) for how in READ if how not in ("in-its-stream", "no-status")),
]


class _Handler(BaseHTTPRequestHandler):
    """One request, failed the way its server fails them (``server.how``)."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        _FAILS[self.server.how](self)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _FAILS[self.server.how](self)

    def reply(self, status: int, kind: str, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        # The OpenAI and Anthropic SDKs then send the request once.
        self.send_header("x-should-retry", "false")
        self.end_headers()
        self.wfile.write(body)


def _status(status: int, said: str = SAID):
    """A request turned down with *status*, in words that repeat the key it came with, as a gateway's may."""
    def answer(handler) -> None:
        key = next(filter(None, map(handler.headers.get, ("authorization", "x-api-key", "x-goog-api-key"))), "")
        error = {"type": "api_error", "code": status, "status": "FAILED", "message": f"{said} for {key}"}
        handler.reply(status, "application/json", json.dumps({"type": "error", "error": error}))

    return answer


def _in_its_stream(**named):
    """An error event in a stream opened with a 200, as a gateway sends one, and what it names of the error."""
    event = json.dumps({"type": "error", "error": {**named, "message": SAID}})
    return lambda handler: handler.reply(200, "text/event-stream", f"event: error\ndata: {event}\n\n")


def _dropped(handler) -> None:
    """The start of an answer whose connection ends half way, before the length it promised."""
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Content-Length", "1000")
    handler.end_headers()
    handler.wfile.write(b'data: {"')


def _unreadable(handler) -> None:
    handler.reply(200, "text/event-stream", f"event: message_start\ndata: <p>{SAID}</p>\n\n")


_FAILS = {
    "held": lambda handler: handler.server.released.wait(30),
    "429": _status(429), "500": _status(500), "400": _status(400), "dropped": _dropped, "no-status": _in_its_stream(),
    "in-its-stream": _in_its_stream(type="overloaded_error", code="529"), "unreadable": _unreadable,
    "too-long": _status(400, f"{SAID}: this model's maximum context length is 8192 tokens"),
}


def _stop(server) -> None:
    server.released.set()
    server.shutdown()
    server.server_close()


@pytest.fixture()
def failing(monkeypatch):
    """``failing(api_type, how)``: the configuration of one of this Curio's own
    models, the default one, whose server fails every request *how*."""
    monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
    monkeypatch.setattr(providers, "GEMINI_WAIT_S", 0.5)
    servers = []

    def start(api_type: str, how: str) -> ProviderConfig:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        server.daemon_threads, server.how, server.released = True, how, threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}" + ("/v1" if api_type == "openai_compatible" else "")
        if how == "refused":
            _stop(server)
        else:
            servers.append(server)
        endpoint = llm_deployment.change_first(monkeypatch, api_type=api_type, base_url=base_url, api_key=KEY)
        return ProviderConfig(api_key=KEY, api_type=api_type, base_url=base_url, model=endpoint.models[0],
                              on_deployment=True)

    yield start
    for server in servers:
        _stop(server)


@pytest.fixture()
def chat(client, user_and_token, tmp_curio, project):  # noqa: F811 - the fixture imported above
    """The Node Builder on the dataflow's loader, asked with the default
    model, one of this Curio's own."""
    _, token = user_and_token
    grounding_routes._install(client, token, project, grounding_routes.NB)
    att = grounding_routes._attach(client, token, project, grounding_routes.NB,
                                   target={"kind": "node", "targetId": "n1"})
    base = f"/api/agents/projects/{project}/attachments/{att}"

    def ask():
        return client.post(f"{base}/run", json={"message": "fill this node"}, headers=_auth(token))

    ask.turns = lambda: client.get(f"{base}/session", headers=_auth(token)).get_json()["turns"]
    return ask


def _failure(config: ProviderConfig, asked: str) -> Exception:
    """What a turn on *config*'s model raises, asked whole or streamed."""
    with pytest.raises(Exception) as raised:
        if asked == "whole":
            providers.run_chat_turn(config, MESSAGES)
        else:
            list(providers.stream_chat_turn(config, MESSAGES))
    return raised.value


def _failures_logged(caplog) -> list[str]:
    """What the backend's log says of each turn, each delegate and each work
    of a Solve that failed."""
    return [record.getMessage() for record in caplog.records
            if record.name == providers.__name__ and record.levelno == logging.ERROR]


def _nowhere_but_the_log(client, folder, *shown) -> None:
    """The server's word is in nothing *shown*, in no file Curio keeps in
    *folder* and not in what /monitor shows."""
    assert SENTINEL not in json.dumps(shown, ensure_ascii=False, default=str)
    assert [str(path) for path in folder.rglob("*") if path.is_file() and SENTINEL.encode() in path.read_bytes()] == []
    assert SENTINEL not in client.get("/api/monitor/errors").get_data(as_text=True)


@pytest.mark.parametrize("asked", ["whole", "streamed"])
@pytest.mark.parametrize("api_type, how", WAYS)
def test_a_failed_request_is_told_by_how_it_ended(failing, api_type, how, asked):
    config = failing(api_type, how)

    assert provider_config.redact_error(_failure(config, asked), config) == READ[how]


@pytest.mark.parametrize("how", ["refused", "429", "500", "400", "in-its-stream", "unreadable"])
def test_the_chat_says_it_and_the_log_holds_what_the_server_said(client, tmp_curio, chat, failing, caplog, how):
    failing("openai_compatible", how)

    answered = chat()

    assert (answered.status_code, answered.get_json()["error"]) == (502, f"agent run failed: {READ[how]}")
    assert chat.turns()[-1]["text"] == f"(error) {READ[how]}"
    _nowhere_but_the_log(client, tmp_curio, answered.get_json(), chat.turns())
    [logged] = _failures_logged(caplog)
    # A server that was not there said nothing, and the SDK does not quote an answer it could not read.
    assert {"refused": "APIConnectionError", "unreadable": "JSONDecodeError"}.get(how, SENTINEL) in logged
    assert KEY not in caplog.text


@pytest.mark.parametrize("how", ["500", "too-long"])
def test_a_failed_delegate_says_it_on_its_card_and_to_the_model_that_asked(
        client, tmp_curio, chat, failing, monkeypatch, caplog, how):
    config, ask = failing("openai_compatible", how), providers.run_chat_turn
    calls = grounding_routes._script(monkeypatch, [
        grounding_routes._delegate_tail("node.content.generate", {"nodeId": "n1", "intent": "load the rows"}),
        lambda _calls: ask(config, MESSAGES), "The builder's model did not answer.",
    ])

    answered = chat()

    assert answered.status_code == 200, answered.get_data(as_text=True)
    [card] = [part for part in answered.get_json()["content"] if part["type"] == "delegation"]
    assert card["status"] == "failed" and READ[how] in card["summary"], card
    assert READ[how] in calls[2][-1]["content"]
    _nowhere_but_the_log(client, tmp_curio, answered.get_json(), chat.turns(), calls[2])
    assert len(_failures_logged(caplog)) == 1 and SENTINEL in caplog.text


@pytest.mark.parametrize("delegate_on, words", [("deployment", READ["500"]), ("a-persons", SAID)],
                         ids=["delegate-on-curios-model", "delegate-on-a-persons"])
def test_a_delegates_failure_is_told_by_the_model_it_ran_on(
        client, user_and_token, tmp_curio, failing, monkeypatch, caplog, delegate_on, words):
    """The agent that asks runs on a person's endpoint and its delegate on one
    of Curio's models, or the other way round. The log holds what a server of
    Curio's said, and nothing of a person's."""
    from utk_curio.backend.app.agents.application.turns import titles
    from utk_curio.backend.tests.test_agents import test_delegation as delegates

    _, token = user_and_token
    server, ask = failing("openai_compatible", "500").base_url, providers.run_chat_turn
    project_id = delegates._project(client, token)
    att, _calls = delegates._setup(client, token, project_id, monkeypatch, delegate=delegates.RS)
    made = client.post("/api/agents/llm/configs", headers=_auth(token), json={
        "label": "Own", "apiType": "openai_compatible", "baseUrl": server, "apiKey": "a-key-of-a-persons-own", "model": "own"})
    assert made.status_code == 201, made.get_json()
    persons = made.get_json()["config"]["id"]
    choose = delegates.TestTheChildRunsOnItsOwnConfiguration()._choose
    choose(client, token, "agent.curio.researcher", persons if delegate_on == "a-persons" else "deployment")
    choose(client, token, "agent.curio.node-builder", "deployment" if delegate_on == "a-persons" else persons)
    asked = []

    def run(config, messages, **kwargs):
        if messages[0].get("content") == titles.title_prompt():
            return "Title"
        asked.append(messages)
        if len(asked) == 2:
            return ask(config, MESSAGES)
        return delegates._verify_tail() if len(asked) == 1 else "It could not be checked."

    monkeypatch.setattr(providers, "run_chat_turn", run)

    answered = delegates._run(client, token, project_id, att)

    assert answered.status_code == 200, answered.get_data(as_text=True)
    told = asked[2][-1]["content"]
    assert words in told and (SENTINEL in told) == (delegate_on == "a-persons"), told
    assert [SENTINEL in logged for logged in _failures_logged(caplog)] == ([True] if delegate_on == "deployment" else [])


#: A fault of Curio's own code, as each raises it anew.
FAULTS = {"KeyError": lambda: KeyError(SENTINEL), "OSError": lambda: OSError(28, f"No space left on {SENTINEL}")}


@pytest.mark.parametrize("where", ["in-the-call", "beside-the-call"])
@pytest.mark.parametrize("fault", list(FAULTS))
def test_a_fault_of_curios_own_code_names_its_class_alone(client, tmp_curio, chat, monkeypatch, caplog, fault, where):
    def broken(*_args, **_kwargs):
        raise FAULTS[fault]()

    if where == "in-the-call":
        # What makes a request's messages, before anything is sent.
        monkeypatch.setattr(providers, "_openai_messages", broken)
    else:
        grounding_routes._script(monkeypatch, [broken])
    said = f"Curio could not finish this ({fault}); ask again, or tell whoever runs this Curio"

    answered = chat()

    assert (answered.status_code, answered.get_json()["error"]) == (502, f"agent run failed: {said}")
    assert chat.turns()[-1]["text"] == f"(error) {said}"
    _nowhere_but_the_log(client, tmp_curio, answered.get_json(), chat.turns())
    [logged] = _failures_logged(caplog)
    assert "Traceback (most recent call last)" in logged and SENTINEL in logged


@pytest.mark.parametrize("curios, said", [
    (True, "Curio could not finish this (KeyError); ask again, or tell whoever runs this Curio"), (False, repr(SENTINEL)),
], ids=["on-curios-own-model", "on-a-persons"])
def test_a_fault_in_a_solve_is_told_the_same_way(app, tmp_curio, monkeypatch, caplog, curios, said):
    """What a node's card says of a round whose run broke, and of a worker
    that did, and what the log holds of each."""
    from utk_curio.backend.app.agents.application.solve import verified_loop
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.tests.test_agents import test_cuts_keep_no_key as batches
    from utk_curio.backend.tests.test_agents import test_verified_rounds as rounds

    config = ProviderConfig(api_key=KEY, api_type="openai_compatible", base_url="", model="m", on_deployment=curios)

    def broken(*_args, **_kwargs):
        raise KeyError(SENTINEL)

    monkeypatch.setattr(verified_loop.agents_validation, "validate_candidate", broken)
    node = {"id": "n1", "type": rounds.CA, "goal": "stats", "content": ""}
    storage.write_spec(rounds.KEY, rounds.PID, rounds._spec(node))
    with app.test_request_context():
        loop = verified_loop.VerifiedRounds(
            rounds.KEY, rounds.PID, spec=rounds._spec(node), node=node, resolution=rounds._Resolution(), config=config,
            parent_execution_id="exec-1", parent_coord="agent.curio.dataflow-builder@1", attachment_id="att-1",
            exec_fn=rounds._Exec(), grounding_loop_ctx={"granted": [], "manifest": None})
        _events, result = rounds._drive(loop._validate_with(None, "x = 1", {}, None, None))
    assert result == {"verdict": "infrastructure", "evidence": {"kind": "infrastructure", "detail": said}}

    batch = batches._batch()
    batch.config, batch.outcome_queue, batch.should_stop = config, queue.Queue(), broken
    batch.solve_one("n1")
    assert batch.outcome_queue.get_nowait() == ("n1", "failed", f"solve worker error: {said}", None)
    assert [SENTINEL in logged for logged in _failures_logged(caplog)] == ([True, True] if curios else [])


#: What each refusal Curio raises as a class of its own is a refusal of: what
#: the request carries beside its words.
CARRIED = {
    "NativeToolsRefused": {"tools": [{"name": "ping", "description": "Answers.", "parameters": {"type": "object"}}]},
    "ReplySchemaRefused": {"reply_schema": {"name": "answer", "schema": {"type": "object", "properties": {}}}},
    "PicturesRefused": {},
}


@pytest.mark.parametrize("refusal", list(CARRIED))
def test_a_refusal_of_what_a_request_carries_says_it_too(failing, caplog, refusal):
    config = failing("openai_compatible", "400")
    shown = {"pictures": [providers.Picture(b"\x89PNG")]} if refusal == "PicturesRefused" else {}

    with pytest.raises(getattr(providers, refusal)) as raised:
        providers.run_chat_turn(config, [{**MESSAGES[0], **shown}], **CARRIED[refusal])

    assert str(raised.value) == READ["400"]
    assert SENTINEL in caplog.text


def test_a_trial_and_a_listing_say_it_too(failing):
    config = failing("openai_compatible", "400")

    assert TOOLS_TRIAL(config)[:2] == (False, f"the endpoint refused a tool: {READ['400']}")
    with pytest.raises(providers.ModelListingUnavailable) as raised:
        providers.list_provider_models(config)
    assert str(raised.value) == f"Could not list models: {READ['400']}"


@pytest.mark.parametrize("reason, read", [("SAFETY", "SAFETY"), ("", ""), (SAID, "OTHER")], ids=["its-own", "none", "a-text"])
def test_a_reason_that_is_none_of_geminis_reads_other(reason, read):
    assert providers._reason_name(reason) == read


@pytest.mark.parametrize("how", ["429", "500", "400", "in-its-stream", "too-long"])
def test_a_persons_own_endpoint_keeps_the_words_its_server_gave(failing, caplog, how):
    config = dataclasses.replace(failing("openai_compatible", how), on_deployment=False)

    failure = _failure(config, "whole")
    providers.log_failure("a turn", failure, config)

    assert SAID in provider_config.redact_error(failure, config)
    assert SENTINEL not in caplog.text and _failures_logged(caplog) == []

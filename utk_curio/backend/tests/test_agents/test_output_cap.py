"""A reply its server cut says so: it never passes as a whole one.

No agent turn's request carries an output limit of its own: an
OpenAI-compatible or Gemini request sends none, and an Anthropic one its
model's longest reply (test_no_output_limit.py). A model's server that stops a
reply at a limit says so by its finish reason: ``length`` on an
OpenAI-compatible server, ``max_tokens`` on Anthropic, ``MAX_TOKENS`` on
Gemini. On 10-30 a Node Builder chat turn on vLLM (gemma4) used exactly the
4,096 output tokens its request carried then, in 81 s, and reached the user as
an empty reply with status ok. Nothing read the finish reason, on the blocking
path or the streamed one, and nothing read the model's thinking, which such a
server may stream apart from the reply (``reasoning_content``, or
``reasoning``). The line a cut reply ends with names the limit only when its
request carried one.

The stub here is an OpenAI-compatible server on 127.0.0.1. It streams each
turn's scripted pieces, then ends the stream with a finish reason, or with none,
as a cut connection does. A delegate's call and the skill evaluations' grader
are scripted turns, as is a turn whose request carried a limit, as an
Anthropic turn carries its model's longest reply, scripted as the provider
port reports it; Anthropic's calls go to a fake of its SDK, and Gemini's
through its own SDK over a mock transport. The grader also meets a model that
thinks before it answers, on a stub that counts the thinking against the
request's limit, or its own when the request carries none, as vLLM does
(``_ThinkingModel``). What a test checks is read as a value (``_outcome``,
``_message``), so a checkout without the fix fails at an assertion.
"""

from __future__ import annotations

import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn, ProviderConfig
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support import llm_deployment

#: The limit the model's server cut a turn at on 10-30 (gemma4 on vLLM): here
#: a stub's own, which a reply it cuts reports as its output tokens, and the
#: limit a small request carries.
CAP = 4096
#: The longest reply Anthropic's Models API lists for a model, which a turn
#: on it carries.
LISTED = 128_000
#: The input tokens the stub's usage reports for every call.
PROMPT_TOKENS = 17619
COORD = "agent.curio.researcher@1"
MESSAGE = "Add two more bars to this chart: J with 60 and K with 33."
#: What the model wrote before its server cut it, mid-sentence.
SO_FAR = ["J and K go in ", "the loading node's rows: ", "its DataFrame gains"]
#: The model's thinking, which a server may stream apart from its reply.
THINKING = ["The user wants two more bars. ", "The chart draws the table the node before it returns, so"]
WHOLE = ["Add J with 60 and K with 33 ", "to the rows the loading node returns."]
#: A reply its server cut inside a request's block.
CUT_REQUEST = ["Let me read the dataflow first.\n\n", "```curio.v1\n",
               '{"toolRequest": {"tool": "dataflow.read", "par']
PATHS = ["run", "run/stream"]


# -- the stub server ----------------------------------------------------------

class _Reply:
    """One scripted reply: its pieces, each ``(field of the delta, text)``,
    the finish reason its stream ends with, or None for a stream that ends
    with none, and the output tokens its usage reports (:data:`CAP`, the
    stub's own limit, when None). A reply :meth:`refused` is an error the
    server answers in place of a stream."""

    def __init__(self, pieces, finish, tokens=None, *, status=200, error=""):
        self.pieces = list(pieces)
        self.finish = finish
        self.tokens = tokens
        self.status = status
        self.error = error

    @classmethod
    def refused(cls, error: str, status: int = 400) -> "_Reply":
        """The server's refusal of the request, as vLLM answers one: *status*
        with an error object whose message is *error*."""
        return cls((), None, status=status, error=error)


def _content(texts):
    return [("content", text) for text in texts]


def _thinking(texts, field):
    return [(field, text) for text in texts]


class _Handler(BaseHTTPRequestHandler):
    """One request (HTTP/1.0: an answer ends when its connection closes)."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        reply = self.server.stub.answer(asked)
        if reply.status != 200:
            body = json.dumps({"object": "error", "message": reply.error, "type": "BadRequestError",
                               "param": None, "code": reply.status}).encode()
            self.send_response(reply.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self._event(self._chunk({"role": "assistant", "content": ""}))
        for field, text in reply.pieces:
            self._event(self._chunk({field: text}))
        if reply.finish is None:
            return
        self._event(self._chunk({}, reply.finish))
        tokens = CAP if reply.tokens is None else reply.tokens
        self._event({"id": "chatcmpl-stub", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                     "choices": [], "usage": {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": tokens,
                                              "total_tokens": PROMPT_TOKENS + tokens}})
        self._event("[DONE]")

    def _event(self, payload):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        self.wfile.write(f"data: {data}\n\n".encode())
        self.wfile.flush()

    @staticmethod
    def _chunk(delta, finish=None):
        return {"id": "chatcmpl-stub", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


class _ModelServer:
    """An OpenAI-compatible model server on 127.0.0.1 that streams scripted
    replies. A call with no output limit, as each of a turn's is, or with one
    of *limits*, takes the next one (a short whole reply once none is left);
    any other call, such as the conversation's title, gets a short whole
    reply."""

    def __init__(self, replies, limits=()):
        self.replies = list(replies)
        self.limits = frozenset(limits)
        self.requests: list[dict] = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.stub = self
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def scripted(self, asked: dict) -> bool:
        """Whether the call *asked* takes a scripted reply: it carries no
        output limit, or one of :attr:`limits`."""
        return "max_tokens" not in asked or asked["max_tokens"] in self.limits

    def answer(self, asked: dict) -> _Reply:
        self.requests.append(asked)
        if self.scripted(asked) and self.replies:
            return self.replies.pop(0)
        return _Reply(_content(["Done."]), "stop")

    @property
    def turn_calls(self) -> list[dict]:
        """The calls that took a scripted reply, or would have: a turn's rounds."""
        return [asked for asked in self.requests if self.scripted(asked)]

    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/v1"

    def config(self) -> ProviderConfig:
        return ProviderConfig(api_key="test-key", api_type="openai_compatible",
                              base_url=self.base_url, model="test-model")

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


class _ThinkingModel(_ModelServer):
    """A model that thinks before it answers, on a server that counts its
    thinking against the request's ``max_tokens``, as vLLM counts gemma4's,
    or against its own *limit* when the request carries none (no limit when
    None). Each request gets *thinking* tokens of thinking, streamed apart
    from the reply (``reasoning_content``) in pieces of :attr:`PIECE` tokens,
    then *reply*, a token for every :attr:`CHARS` characters of it. The
    stream stops where the limit falls (``length``), or ends once the reply
    is whole (``stop``), and its usage counts the tokens it sent."""

    PIECE = 64
    CHARS = 3

    def __init__(self, thinking: int, reply: str, limit: int | None = None):
        super().__init__(())
        self.thinking = thinking
        self.reply = reply
        self.limit = limit

    @classmethod
    def tokens_of(cls, text: str) -> int:
        return -(-len(text) // cls.CHARS)

    @classmethod
    def reply_for(cls, thinking: int, reply: str, cap: int | None) -> _Reply:
        """What a model that thinks *thinking* tokens, then writes *reply*,
        streams to a request whose cap is *cap*."""
        pieces, sent = [], 0
        while sent < thinking:
            size = min(cls.PIECE, thinking - sent)
            if cap is not None and sent + size > cap:
                if cap > sent:
                    pieces.append(("reasoning_content", "Following the edges. "))
                return _Reply(pieces, "length", tokens=cap)
            pieces.append(("reasoning_content", "Following the edges. "))
            sent += size
        whole = cls.tokens_of(reply)
        if cap is not None and sent + whole > cap:
            pieces.append(("content", reply[:(cap - sent) * cls.CHARS]))
            return _Reply(pieces, "length", tokens=cap)
        pieces.append(("content", reply))
        return _Reply(pieces, "stop", tokens=sent + whole)

    def answer(self, asked: dict) -> _Reply:
        self.requests.append(asked)
        return self.reply_for(self.thinking, self.reply, asked.get("max_tokens") or self.limit)


@pytest.fixture()
def model_server(monkeypatch):
    """Start a stub with its scripted replies, as the deployment's model; a
    call with one of *limits* takes them too."""
    started: list[_ModelServer] = []

    def _start(*replies, limits=()) -> _ModelServer:
        server = _ModelServer(replies, limits)
        started.append(server)
        llm_deployment.change_first(monkeypatch, base_url=server.base_url)
        return server

    yield _start
    for server in started:
        server.close()


@pytest.fixture()
def thinking_model():
    """Start the stub of a model that thinks before it answers
    (:class:`_ThinkingModel`), stopped after the test."""
    started: list[_ThinkingModel] = []

    def _start(**script) -> _ThinkingModel:
        server = _ThinkingModel(**script)
        started.append(server)
        return server

    yield _start
    for server in started:
        server.close()


# -- reading what a turn did --------------------------------------------------

def _outcome(call):
    """What *call* returned, or the error it raised, as a value."""
    try:
        return call()
    except Exception as exc:  # noqa: BLE001 - the error is the outcome
        return exc


def _message(message_id: str, **values) -> str | None:
    """The message *message_id* of messages.md, filled; None when the page
    has no such message."""
    from utk_curio.backend.app.agents.domain import agent_text

    try:
        return agent_text.message(message_id, **values)
    except agent_text.AgentTextError:
        return None


def _attach(client, token, project_id) -> str:
    client.post(f"/api/agents/projects/{project_id}/install", json={"coord": COORD}, headers=_auth(token))
    return client.post(
        f"/api/agents/projects/{project_id}/attachments",
        json={"coord": COORD, "target": {"kind": "canvas"}}, headers=_auth(token),
    ).get_json()["attachmentId"]


def _ended(client, token, project_id, attachment_id, path) -> dict:
    """How the turn asked through *path* ended: the blocking answer's body or
    the stream's ``done``, or ``{"error": ...}`` as the answer or the stream
    said it."""
    answer = client.post(
        f"/api/agents/projects/{project_id}/attachments/{attachment_id}/{path}",
        json={"message": MESSAGE}, headers=_auth(token),
    )
    if path == "run":
        body = answer.get_json(silent=True) or {}
        return body if answer.status_code == 200 else {"error": body.get("error"), "status": answer.status_code}
    events = []
    for block in answer.get_data(as_text=True).strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    for name, data in events:
        if name == "done":
            return data
        if name == "error":
            return {"error": data.get("error")}
    return {"events": events}


def _last_turn(client, token, project_id, attachment_id) -> dict:
    """The conversation's last turn, as it was saved."""
    turns = client.get(
        f"/api/agents/projects/{project_id}/attachments/{attachment_id}/session", headers=_auth(token),
    ).get_json()["turns"]
    return turns[-1]


# -- a chat turn its server cut -------------------------------------------------

@pytest.mark.parametrize("path", PATHS)
def test_a_turn_its_server_cut_keeps_what_it_wrote_and_says_it_was_cut(
        client, user_and_token, tmp_curio, alice_project, model_server, path):
    """The model writes part of a sentence and its server stops it at its own
    limit. The reply keeps that part and ends with the line that says the
    server cut it there, where it came back as if whole; the request carried
    no limit, so the line names none. The saved turn and its record say the
    same."""
    server = model_server(_Reply(_content(SO_FAR), "length"))
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    so_far = "".join(SO_FAR)
    assert ended.get("reply") != so_far, f"the reply its server cut came back as if whole: {ended!r}"
    assert ended.get("reply") == f"{so_far}\n\n{_message('turn.cut-by-server')}", ended
    assert ended.get("cutAtOutputLimit") is True, ended
    saved = _last_turn(client, token, alice_project, attachment_id)
    assert saved["text"] == ended["reply"]
    assert (saved["execution"]["status"], saved["execution"].get("cutAtOutputLimit"),
            saved["execution"].get("endedBy")) == ("ok", True, "cut"), saved["execution"]
    (asked,) = server.turn_calls
    assert (asked["stream"], "max_tokens" in asked) == (True, False), asked


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
@pytest.mark.parametrize("path", PATHS)
def test_a_turn_its_server_cut_while_the_model_thought_says_so(
        client, user_and_token, tmp_curio, alice_project, model_server, path, field):
    """The server streams the model's thinking apart from its reply, under
    either name servers give it, until its own limit: no reply text came.
    The reply says the model was still thinking when its server stopped it,
    where it was empty. The request carried no limit, so nothing asks it
    again with room for the thinking: one request, and the line names no
    limit."""
    server = model_server(_Reply(_thinking(THINKING, field), "length"),
                          _Reply(_thinking(THINKING, field), "length"))
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    assert ended.get("reply"), f"the turn its server cut while the model thought came back empty: {ended!r}"
    assert ended["reply"] == _message("turn.cut-while-thinking-by-server"), ended
    assert "".join(THINKING) not in ended["reply"]
    assert _last_turn(client, token, alice_project, attachment_id)["execution"].get("cutAtOutputLimit") is True
    assert [asked.get("max_tokens") for asked in server.turn_calls] == [None]


@pytest.mark.parametrize("path", PATHS)
def test_a_round_its_server_cut_runs_nothing_it_asked_for(
        client, user_and_token, tmp_curio, alice_project, model_server, path):
    """The server cuts the model inside a request's block. The half-written
    block is not shown, read as a request or sent back for a correction: the
    turn ends on that round with the text before the block and the line."""
    server = model_server(_Reply(_content(CUT_REQUEST), "length"))
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    rounds = len(server.turn_calls)
    assert rounds == 1, f"the round its server cut was followed by {rounds - 1} more: {ended!r}"
    assert ended.get("reply") == f"{CUT_REQUEST[0].strip()}\n\n{_message('turn.cut-by-server')}", ended
    assert not _last_turn(client, token, alice_project, attachment_id)["execution"].get("toolCalls")


@pytest.mark.parametrize("path", PATHS)
def test_a_whole_reply_stays_as_it_is(client, user_and_token, tmp_curio, alice_project, model_server, path):
    """A reply the model finished (``stop``) is shown as it came, its
    thinking left out, and nothing says it was cut."""
    model_server(_Reply(_thinking(THINKING, "reasoning_content") + _content(WHOLE), "stop"))
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    assert ended.get("reply") == "".join(WHOLE), ended
    assert "cutAtOutputLimit" not in ended
    saved = _last_turn(client, token, alice_project, attachment_id)
    assert saved["text"] == "".join(WHOLE)
    assert "cutAtOutputLimit" not in saved["execution"]


class _CutAtItsLimit:
    """The provider port as it reports a turn whose request carried a limit,
    as an Anthropic turn carries its model's longest reply (LISTED), and
    whose server stopped the model there: after *pieces* of its reply, or,
    with *thinking* and no piece, while it still thought, before any reply."""

    def __init__(self, monkeypatch, pieces, *, thinking: bool):
        self.pieces, self.thinking = list(pieces), thinking
        monkeypatch.setattr(providers, "run_chat_turn", self.run)
        monkeypatch.setattr(providers, "stream_chat_turn", self.stream)

    @staticmethod
    def _titled(messages) -> bool:
        from utk_curio.backend.app.agents.application.turns import titles

        return bool(messages) and messages[0].get("content") == titles.title_prompt()

    def run(self, config, messages, max_output_tokens=None, usage_out=None, **kwargs):
        if self._titled(messages):
            return "Title"
        return ChatTurn(text="".join(self.pieces), stop_reason="max_tokens", thinking=self.thinking,
                        output_limit=LISTED)

    def stream(self, config, messages, max_output_tokens=None, usage_out=None, *, finish=None, **kwargs):
        yield from self.pieces
        if finish is not None:
            finish.update({"reason": "max_tokens", "thinking": self.thinking, "limit": LISTED})


@pytest.mark.parametrize("thought", [False, True], ids=["as-it-wrote", "as-it-thought"])
@pytest.mark.parametrize("path", PATHS)
def test_a_turn_cut_at_the_limit_its_request_carried_names_that_limit(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path, thought):
    """A turn whose request carried a limit, as an Anthropic turn carries
    its model's longest reply, and whose server stopped the model there:
    after part of a sentence, or while it still thought, before any reply.
    The reply ends with the line that names that limit, on both paths, and
    the saved turn says the same."""
    _CutAtItsLimit(monkeypatch, [] if thought else SO_FAR, thinking=thought)
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    limit = f"{LISTED:,}"
    if thought:
        expected = _message("turn.cut-while-thinking", limit=limit)
    else:
        expected = f"{''.join(SO_FAR)}\n\n{_message('turn.cut-at-output-limit', limit=limit)}"
    assert expected is not None and ended.get("reply") == expected, ended
    assert ended.get("cutAtOutputLimit") is True, ended
    saved = _last_turn(client, token, alice_project, attachment_id)
    assert (saved["text"], saved["execution"].get("endedBy")) == (expected, "cut"), saved


@pytest.mark.parametrize("path", PATHS)
def test_a_reply_whose_stream_ends_with_no_finish_reason_is_an_error_on_both_paths(
        client, user_and_token, tmp_curio, alice_project, model_server, path):
    """The server's stream ends before the model finished, with no finish
    reason (a connection cut). The blocking path failed the turn with the
    reason (#1261); the streamed one passed the part off as the whole reply."""
    model_server(_Reply(_content(SO_FAR), None))
    _, token = user_and_token
    attachment_id = _attach(client, token, alice_project)
    ended = _ended(client, token, alice_project, attachment_id, path)
    assert "reply" not in ended, f"a part of the reply came back as all of it: {ended!r}"
    assert "the model's server ended the reply before the model finished it" in str(ended.get("error")), ended
    assert _last_turn(client, token, alice_project, attachment_id).get("error")


# -- the provider port ----------------------------------------------------------

@pytest.mark.parametrize("limit", [None, CAP], ids=["a-turns-no-limit", "a-small-requests-limit"])
@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_an_openai_compatible_turn_carries_its_finish_reason_and_its_thinking_on_both_paths(
        model_server, field, limit, monkeypatch):
    """Through the SDK itself: a streamed turn writes how it ended into the
    dict its caller hands it, and a whole one into its turn, the thinking
    never read as reply text. Both say the limit the request carried, and
    none when it carried none, as a turn's request does."""
    llm_deployment.start_without_deploy(monkeypatch)
    server = model_server(_Reply(_thinking(THINKING, field) + _content(SO_FAR), "length"),
                          _Reply(_thinking(THINKING, field) + _content(SO_FAR), "length"), limits=[CAP])
    messages = [{"role": "user", "content": MESSAGE}]
    finish: dict = {}
    events = _outcome(lambda: list(providers.stream_chat_turn(server.config(), messages, limit, finish=finish)))
    named = {} if limit is None else {"limit": limit}
    assert finish == {"reason": "length", "thinking": True, **named}, (
        f"the stream ended with {events!r}, finish {finish!r}")
    assert events == SO_FAR
    turn = _outcome(lambda: providers.run_chat_turn(server.config(), messages, limit))
    assert (getattr(turn, "text", None), getattr(turn, "stop_reason", None), getattr(turn, "thinking", None),
            getattr(turn, "output_limit", None)) == ("".join(SO_FAR), "length", True, limit), repr(turn)
    assert [asked.get("max_tokens") for asked in server.requests] == [limit, limit]


@pytest.mark.parametrize("limit", [CAP, None], ids=["a-small-requests-limit", "a-turns-no-limit"])
def test_anthropic_names_the_cut_and_its_limit_on_both_paths(monkeypatch, limit):
    """Anthropic's ``max_tokens``: the whole turn carried it; the streamed
    one now writes it too, read off the stream's final message. A request
    that asks for no limit, as a turn's does, carries its model's longest
    reply as the Models API lists it, is streamed on both paths, and both
    name that limit."""
    final = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="par")], usage=None,
                                  stop_reason="max_tokens")
    sent: list = []

    class _Stream:
        def __init__(self, **kwargs):
            sent.append(("stream", kwargs["max_tokens"]))
            self.text_stream = iter(["par"])

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get_final_message(self):
            return final

    def _create(**kwargs):
        sent.append(("create", kwargs["max_tokens"]))
        return final

    messages = types.SimpleNamespace(create=_create, stream=_Stream)
    models = types.SimpleNamespace(retrieve=lambda model, **kwargs: types.SimpleNamespace(id=model, max_tokens=LISTED))

    def _client(**kwargs):
        client = types.SimpleNamespace(messages=messages, models=models)
        # The model's longest reply is looked up on a copy of the turn's client.
        client.with_options = lambda **settings: client
        return client

    # A user's own configuration on a hosted stack, as the suite runs, is given
    # its SDK's HTTP client; the fake client sends nothing through it.
    fake = types.SimpleNamespace(Anthropic=_client, DefaultHttpxClient=lambda **kwargs: None, NOT_GIVEN="NG")
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    cfg = ProviderConfig(api_key="k", api_type="anthropic", base_url="", model="m")
    asked = [{"role": "user", "content": MESSAGE}]
    carried = limit or LISTED
    turn = providers.run_chat_turn(cfg, asked, limit)
    assert (turn.stop_reason, turn.cut_at) == ("max_tokens", carried), turn
    finish: dict = {}
    events = _outcome(lambda: list(providers.stream_chat_turn(cfg, asked, limit, finish=finish)))
    assert (events, finish.get("reason"), finish.get("limit")) == (["par"], "max_tokens", carried), finish
    assert sent == [("stream" if limit is None else "create", carried), ("stream", carried)], sent


@pytest.mark.parametrize("limit", [CAP, None], ids=["a-small-requests-limit", "a-turns-no-limit"])
def test_gemini_names_the_cut_on_both_paths(monkeypatch, limit):
    """Gemini's ``MAX_TOKENS``, by the finish reason's name: no Gemini turn
    carried a stop reason at all. Gemini's own SDK reads the replies, over a
    mock transport (``_support/gemini_transport.py``); a streamed reply names
    its finish reason in its last chunk alone. A request that asks for no
    limit, as a turn's does, sends none."""
    from utk_curio.backend.tests._support import gemini_transport as gemini

    sent: list = []

    def _answer(request):
        sent.append((gemini.body(request).get("generationConfig") or {}).get("maxOutputTokens"))
        if gemini.streamed(request):
            return gemini.stream_of(gemini.reply({"text": "pa"}, finish=None),
                                    gemini.reply({"text": "r"}, finish="MAX_TOKENS"))
        return gemini.answered(gemini.reply({"text": "par"}, finish="MAX_TOKENS"))

    gemini.send_to(monkeypatch, _answer)
    cfg = ProviderConfig(api_key="k", api_type="gemini", base_url="", model="m")
    asked = [{"role": "user", "content": MESSAGE}]
    turn = providers.run_chat_turn(cfg, asked, limit)
    assert (turn.text, turn.stop_reason) == ("par", "MAX_TOKENS")
    finish: dict = {}
    events = _outcome(lambda: list(providers.stream_chat_turn(cfg, asked, limit, finish=finish)))
    assert (events, finish.get("reason")) == (["pa", "r"], "MAX_TOKENS"), finish
    assert sent == [limit, limit], sent


# -- a delegate its server cut --------------------------------------------------

@pytest.mark.parametrize("stop_reason, limit", [("length", None), ("max_tokens", LISTED), ("MAX_TOKENS", None)],
                         ids=["openai-compatible", "anthropic", "gemini"])
def test_a_delegate_its_server_cut_fails_and_lands_none_of_its_code(
        client, user_and_token, tmp_curio, monkeypatch, stop_reason, limit):
    """The Node Builder, attached to node n1, hands n1's code to its content
    mode, whose model's server stops it after a line that parses. That code
    used to land in n1 as if whole. Now the delegate fails with the reason, n1
    keeps its code, and the run carries on to its answer. The reason names
    the limit only when the request carried one, as an Anthropic request
    carries its model's longest reply."""
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.tests.test_agents import test_delegation as delegation_tests

    user, token = user_and_token
    project_id = delegation_tests._project(client, token)
    _, calls = delegation_tests._setup(client, token, project_id, monkeypatch, replies=[
        delegation_tests._delegate_tail(),
        ChatTurn(text="print('fixed')\n", stop_reason=stop_reason, output_limit=limit),
        "The code was cut off.",
    ])
    attachment_id = client.post(
        f"/api/agents/projects/{project_id}/attachments",
        json={"coord": delegation_tests.NB, "target": {"kind": "node", "targetId": "n1"}}, headers=_auth(token),
    ).get_json()["attachmentId"]
    body = delegation_tests._run(client, token, project_id, attachment_id, message="fix the print").get_json()
    spec = projects_storage.read_spec(_user_dir_key(user), project_id)
    code = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "n1")["content"]
    assert code == "print(1)", f"the code its server cut landed in n1: {code!r}"
    assert not [part for part in body["content"] if part["type"] == "change"]
    entry = next(part for part in body["content"] if part["type"] == "delegation")
    cut = (_message("delegate.cut-by-server", coord=delegation_tests.NB) if limit is None
           else _message("delegate.cut-at-output-limit", coord=delegation_tests.NB, limit=f"{limit:,}"))
    assert (entry["status"], entry["summary"]) == ("failed", cut), entry
    assert cut in calls[2][-1]["content"]
    assert body["reply"] == "The code was cut off."
    saved = _last_turn(client, token, project_id, attachment_id)
    (child,) = saved["execution"]["delegations"]
    assert (child["status"], child.get("cutAtOutputLimit")) == ("error", True)


def test_a_delegate_its_server_cut_while_it_still_thought_names_the_limit_its_request_carried(
        client, user_and_token, tmp_curio, monkeypatch):
    """The Node Builder hands n1's code to its content mode, whose request
    carried a limit, as an Anthropic request carries its model's longest
    reply, and whose server stopped the model there while it still thought,
    before any code. The delegate fails saying so, with that limit, n1 keeps
    its code, and the run carries on to its answer."""
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.tests.test_agents import test_delegation as delegation_tests

    user, token = user_and_token
    project_id = delegation_tests._project(client, token)
    _, calls = delegation_tests._setup(client, token, project_id, monkeypatch, replies=[
        delegation_tests._delegate_tail(),
        ChatTurn(text="", stop_reason="max_tokens", thinking=True, output_limit=LISTED),
        "The code was cut off.",
    ])
    attachment_id = client.post(
        f"/api/agents/projects/{project_id}/attachments",
        json={"coord": delegation_tests.NB, "target": {"kind": "node", "targetId": "n1"}}, headers=_auth(token),
    ).get_json()["attachmentId"]
    body = delegation_tests._run(client, token, project_id, attachment_id, message="fix the print").get_json()
    spec = projects_storage.read_spec(_user_dir_key(user), project_id)
    code = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "n1")["content"]
    assert code == "print(1)", f"n1 lost its code: {code!r}"
    entry = next(part for part in body["content"] if part["type"] == "delegation")
    cut = _message("delegate.cut-while-thinking", coord=delegation_tests.NB, limit=f"{LISTED:,}")
    assert cut is not None and (entry["status"], entry["summary"]) == ("failed", cut), entry
    assert cut in calls[2][-1]["content"]
    assert body["reply"] == "The code was cut off."
    saved = _last_turn(client, token, project_id, attachment_id)
    (child,) = saved["execution"]["delegations"]
    assert (child["status"], child.get("cutAtOutputLimit")) == ("error", True)


def test_a_solve_round_its_server_cut_stops_with_the_reason_and_runs_none_of_it(
        client, user_and_token, tmp_curio, monkeypatch):
    """Solve this node, on an empty node: its content mode's model's server
    stops it at its own limit after code that would run. That code used to
    run and land in the node as if whole. Now the round stops with the reason
    as its generation error, and the code never runs or lands."""
    from utk_curio.backend.app.agents.application.turns import titles
    from utk_curio.backend.tests.test_agents import test_verified_rounds as verified_rounds

    user, token = user_and_token
    harness = verified_rounds.TestSolveNode()
    ctx = harness._setup(client, user, token, monkeypatch, content="")
    code = harness.LOADER.replace("{DATASET}", ctx["dataset_id"])

    def _fake_run(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        ctx["calls"].append(messages)
        return ChatTurn(text=code, stop_reason="length")

    monkeypatch.setattr(providers, "run_chat_turn", _fake_run)
    done = harness._solve_node(client, token, ctx)[-1][1]
    assert harness._content(ctx) == "", f"the code its server cut landed in the node: {done!r}"
    assert ctx["payloads"] == [], "the code its server cut was run"
    assert (done.get("verdict"), done["attempts"][-1].get("kind")) == ("fail", "generation-error"), done
    assert done["attempts"][-1]["detail"] == _message("delegate.cut-by-server", coord=harness.NB)


# -- the skill evaluations' grader ---------------------------------------------

@pytest.mark.parametrize("stop_reason, limit", [("length", None), ("max_tokens", LISTED)],
                         ids=["no-limit", "an-anthropic-models-longest-reply"])
def test_a_grade_its_server_cut_is_not_read_and_says_it_was_cut(
        client, user_and_token, tmp_curio, tmp_path, monkeypatch, stop_reason, limit):
    """The grader's server stops it inside its JSON, on every try. The grade
    said the grader's reply was in the wrong shape; it says the grader's
    server cut the reply off, at the limit the request carried when it
    carried one. The grader is asked with no output limit of its own."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.tools import skill_eval_worker

    asked: list = []

    def _fake_run(config, messages, max_output_tokens=None, usage_out=None, **kwargs):
        asked.append(max_output_tokens)
        return ChatTurn(text='{"assertion_results": [{"text": "J and K", "passed": true, "evidence": "The rep',
                        stop_reason=stop_reason, output_limit=limit)

    monkeypatch.setattr(providers, "run_chat_turn", _fake_run)
    user, _ = user_and_token
    worker = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    worker.results, worker.user_key = tmp_path, _user_dir_key(user)
    worker.endpoint = types.SimpleNamespace(model="test-model")
    context = skill_evals.Context(agent="agent.curio.node-builder@1", dataflow=None)
    task = skill_evals.Task(kind=skill_evals.TASK, skill="node-control", key="eval-3/with_skill/run-1",
                            condition=skill_evals.WITH_SKILL, run=1, message=MESSAGE, context=context, case=3,
                            assertions=("The answer adds J and K to the rows of the loading node.",))
    grading = _outcome(lambda: worker._grade(task, {"reply": "J and K go in the rows."}, {"changed": {}}))
    where = "its own limit" if limit is None else f"its limit of {limit:,} tokens"
    assert isinstance(grading, dict) and grading.get("error") == (
        f"its reply was cut off: the grader's server stopped it at {where}"), grading
    assert asked == [None] * skill_eval_worker.GRADER_ATTEMPTS


#: The test case whose grade the live run of 11-03 lost in three runs of six:
#: scenarios' case 2, on docs/examples/dataflows/vega.json.
GRADED_SKILL, GRADED_CASE = "scenarios", 2
#: The answer of one of those three runs (with the skill, the third): its
#: reply, and the scenarios it added.
GRADED_REPLY = ("I have corrected the plan by removing the explicit reference to the edge in `removeEdges`. "
                "I also corrected `toHandle` to `targetHandle` to align with the Trill schema.")
GRADED_CHANGES = {"changed": {"scenarios": {"added": [
    {"name": "As is", "nodes": ["85fb326f-f45e-46b1-a4e9-0bd69f8ffc32", "1a354e52-a566-41b5-97b1-54aa49da8849"]},
    {"name": "Doubled", "nodes": ["f9d21bf6-ef84-4b61-ab02-565cbc347fe9", "bdcc6d69-9c39-4516-841a-eb9514b8a955"],
     "description": "Values of b are doubled (multiplier = 2)."},
]}}, "cards": [], "awaiting_review": []}
#: What the grader finds for each of the case's four assertions, with
#: evidence as long as the grades of that run gave.
GRADED = (
    (False, "The plan's scenarios are 'As is' and 'Doubled'; neither has a duplicateOf field, so the second "
            "names no scenario as the one it copies."),
    (True, "'As is' holds 85fb326f-f45e-46b1-a4e9-0bd69f8ffc32 and 1a354e52-a566-41b5-97b1-54aa49da8849, and "
           "'Doubled' holds f9d21bf6-ef84-4b61-ab02-565cbc347fe9 and bdcc6d69-9c39-4516-841a-eb9514b8a955: the "
           "loading node 8d428948-f5e4-485b-9812-51a4212678a7 is in neither."),
    (False, "Node f9d21bf6-ef84-4b61-ab02-565cbc347fe9, copied from 85fb326f-f45e-46b1-a4e9-0bd69f8ffc32, sets "
            "its multiplier widget to 2, but no scenario's values set it: there is no duplicate."),
    (False, "The chart 40924236-fbec-4d3c-b6c3-b93cd844d75a is a curio.builtin/vis-vega node outside both "
            "scenarios, but its one data edge comes from fe4fd317-840d-4134-a54d-aaa02d177b50, which merges "
            "the two, not one edge from each scenario's outcome."),
)


def _graded_task(skill_evals):
    """The run of :data:`GRADED_CASE` with the skill, as the runner plans it
    from the skill's ``evals/evals.json``."""
    folder = next(folder for folder in skill_evals.skill_folders() if folder.name == GRADED_SKILL)
    tasks = skill_evals.plan([skill_evals.read(folder)], runs=1, kinds=(skill_evals.TASK,))
    return next(task for task in tasks if task.case == GRADED_CASE and task.condition == skill_evals.WITH_SKILL)


def _whole_grade(task) -> str:
    """The grade a whole reply of the grader holds for *task*, as the grader's
    words ask for it."""
    return json.dumps({"assertion_results": [{"text": text, "passed": passed, "evidence": evidence}
                                             for text, (passed, evidence) in zip(task.assertions, GRADED)]})


def _grader_on(server, monkeypatch, tmp_path):
    """The evaluation's grader, with *server* as its model."""
    from utk_curio.tools import skill_eval_worker

    llm_deployment.start_without_deploy(monkeypatch)
    monkeypatch.setattr(skill_eval_worker.provider_config, "resolve_llm", lambda *args, **kwargs: server.config())
    worker = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    worker.results, worker.user_key = tmp_path, "grader"
    worker.endpoint = types.SimpleNamespace(model="test-model")
    return worker


def test_a_grader_that_thinks_as_long_as_a_turn_could_still_writes_its_whole_grade(
        thinking_model, monkeypatch, tmp_path):
    """On 11-03 gemma4 never graded three of the six runs of scenarios' case 2:
    each of their nine tries ran 39 to 42 s, the grader's 2,048 tokens at its
    server's pace, and was cut there, though a whole grade of the case's four
    results is under about 500 tokens. The model thinks before it answers, and
    its server counts the thinking against the request's limit: in 4 of the
    24 runs of scenarios that day, a chat turn spent its whole 4,096 tokens
    thinking. Here the grader thinks those 4,096 tokens, then writes its
    grade: it was cut on every try; asked with no limit, it is graded on the
    first, each assertion with its evidence, and the grade says what the
    grader spent."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    task = _graded_task(skill_evals)
    assert len(task.assertions) == len(GRADED), task.assertions
    grade = _whole_grade(task)
    server = thinking_model(thinking=CAP, reply=grade)
    worker = _grader_on(server, monkeypatch, tmp_path)
    grading = _outcome(lambda: worker._grade(task, {"reply": GRADED_REPLY}, GRADED_CHANGES))
    results = grading.get("assertion_results") if isinstance(grading, dict) else None
    assert isinstance(results, list), f"the grade never came whole: {grading!r}"
    assert [(item["text"], item["passed"], item["evidence"]) for item in results] == [
        (text, passed, evidence) for text, (passed, evidence) in zip(task.assertions, GRADED)]
    assert len(server.requests) == 1, f"the grader was asked {len(server.requests)} times"
    assert "max_tokens" not in server.requests[0], server.requests[0]
    assert grading["grader"] == {"model": "test-model", "attempts": 1, "inputTokens": PROMPT_TOKENS,
                                 "outputTokens": CAP + _ThinkingModel.tokens_of(grade), "thinking": True}


def test_a_grader_that_thinks_three_turns_long_still_writes_its_whole_grade(
        thinking_model, monkeypatch, tmp_path):
    """On 11-05 Qwen3.8-27B, the benchmark's grader, thought past 8,192 tokens
    on one grade in each of two runs, and each grade was lost on all three
    tries. Here the grader thinks three times the 4,096 tokens a turn could
    then, then writes its grade: it is graded on the first try."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    task = _graded_task(skill_evals)
    server = thinking_model(thinking=3 * CAP, reply=_whole_grade(task))
    worker = _grader_on(server, monkeypatch, tmp_path)
    grading = _outcome(lambda: worker._grade(task, {"reply": GRADED_REPLY}, GRADED_CHANGES))
    results = grading.get("assertion_results") if isinstance(grading, dict) else None
    assert isinstance(results, list), f"the grade never came whole: {grading!r}"
    assert [item["passed"] for item in results] == [passed for passed, _ in GRADED]
    assert len(server.requests) == 1, f"the grader was asked {len(server.requests)} times"


def test_a_grade_cut_while_the_grader_still_thinks_says_so(thinking_model, monkeypatch, tmp_path):
    """The grader thinks past its server's own limit on every try. The grade
    said only that its reply was cut; it says the grader was still thinking
    when its server stopped it, before it wrote any of its grade, and what
    its last try spent. The grader asked for no limit, so the grade names
    none."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.tools import skill_eval_worker

    task = _graded_task(skill_evals)
    server = thinking_model(thinking=10 * CAP, reply=_whole_grade(task), limit=CAP)
    worker = _grader_on(server, monkeypatch, tmp_path)
    grading = _outcome(lambda: worker._grade(task, {"reply": GRADED_REPLY}, GRADED_CHANGES))
    assert isinstance(grading, dict) and grading.get("error") == (
        "its reply was cut off: the grader's server stopped it at its own limit, "
        "while it was still thinking, before it wrote its grade"), grading
    assert len(server.requests) == skill_eval_worker.GRADER_ATTEMPTS
    assert [asked.get("max_tokens") for asked in server.requests] == [None] * skill_eval_worker.GRADER_ATTEMPTS
    assert grading["grader"] == {"model": "test-model", "attempts": skill_eval_worker.GRADER_ATTEMPTS,
                                 "inputTokens": PROMPT_TOKENS, "outputTokens": CAP, "thinking": True}

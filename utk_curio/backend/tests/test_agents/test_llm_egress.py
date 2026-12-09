"""Where a user's own OpenAI-compatible LLM configuration sends on a hosted
stack: to the server its base URL names, wherever that is, as the SDK sends
it. An Anthropic or Gemini configuration a user chose goes to its provider's
own API, whatever URL it holds (``providers._provider_base_url``).

On a start with ``--deploy``, as on one without, each request of an
OpenAI-compatible configuration a user chose goes out through a client
``providers._sdk`` makes with its caller's settings alone: no HTTP client of
Curio's, no lookup of the address check's, and the base URL as it is
written, an address of this machine or of a private network among them.
This Curio's own endpoints (``--llm-endpoint-file``) send the same way.
:class:`TestTheOneDoor` keeps every client of a provider's SDK made in that
one place.

No request here leaves the machine: one a test answers reaches the test's
own server on 127.0.0.1, or a stand-in under the SDK's own HTTP client, and
the address check's lookup is a stub that keeps each host it is asked for.
"""

from __future__ import annotations

import ast
import functools
import importlib
import ipaddress
import json
import logging
import os
import socket
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import openai
import pytest

from utk_curio.backend import config as backend_config
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.common import egress_policy
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.tls_servers import Server

#: The host of a user's own endpoint, and the private address the stub of
#: the address check's lookup gives every name.
HOST = "llm.example.org"
PRIVATE = "10.0.0.5"
BASE_URL = f"https://{HOST}/v1"
MODEL = "model-test"
MESSAGES = [{"role": "user", "content": "Say hi."}]
LISTING = "/api/agents/provider-models"
#: An OpenAI-compatible server's list of its one model.
MODELS = {"object": "list", "data": [{"id": MODEL, "object": "model", "created": 0, "owned_by": "test"}]}

_REAL_PROBE = providers.probe_native_tools
#: The HTTP library the OpenAI SDK sends with.
_HTTP = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])


@pytest.fixture(autouse=True)
def _on_a_hosted_stack(monkeypatch):
    """Every test here starts on a hosted stack (``--deploy``), as the suite
    does; a test of a start without it says so."""
    monkeypatch.setattr(backend_config, "CURIO_NO_AUTH", False)


def _config(**fields) -> ProviderConfig:
    """An OpenAI-compatible configuration a user chose, not one of this
    Curio's endpoints."""
    settings = {"api_key": "sk-test", "api_type": "openai_compatible", "model": MODEL, "base_url": BASE_URL}
    settings.update(fields)
    return ProviderConfig(**settings)


def _lookups(monkeypatch) -> list:
    """Each host the address check's own lookup
    (``egress_policy._default_resolver``) is asked for from now on. It
    refuses a name under ``.invalid`` as a name no resolver knows, gives an
    address written as the host for itself, and :data:`PRIVATE` for any
    other name, so nothing is looked up on the network."""
    asked: list = []

    def lookup(host: str) -> list[str]:
        asked.append(host)
        if host.endswith(".invalid"):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return [PRIVATE]
        return [host]

    monkeypatch.setattr(egress_policy, "_default_resolver", lookup)
    return asked


def _raised_from(exc: BaseException | None, kind: type) -> bool:
    """Whether *exc*, or a failure it was raised from or while handling, is
    a *kind*."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, kind):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


def _clients_made(monkeypatch, answer=None) -> list:
    """The settings each client of the OpenAI SDK is made with from now on,
    as Curio gave them, each client still the SDK's own. With *answer*, a
    client Curio gives no HTTP client sends through the SDK's own HTTP
    client on a stand-in transport, which answers each request with
    ``answer(request)``, so nothing leaves the machine."""
    made: list = []
    sdk_client = openai.OpenAI

    def make(**settings):
        made.append(dict(settings))
        if answer is not None:
            settings.setdefault("http_client", openai.DefaultHttpxClient(
                transport=_HTTP.MockTransport(answer), trust_env=False))
        return sdk_client(**settings)

    monkeypatch.setattr(openai, "OpenAI", make)
    return made


# -- the test's model server -------------------------------------------------------

def _chunk(delta: dict, finish: str | None = None) -> str:
    """One event of an OpenAI-compatible stream."""
    return json.dumps({"id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 0, "model": MODEL,
                       "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})


class _Handler(BaseHTTPRequestHandler):
    """A request of the test's model server (HTTP/1.0: an answer ends when
    its connection closes), answered as an OpenAI-compatible server answers
    it: a listing with :data:`MODELS`, and a chat completion streamed, a
    call of the first tool offered, else ``Hi.``."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._kept("GET")
        data = json.dumps(MODELS).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self._kept("POST")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        tools = asked.get("tools") or []
        if tools:
            call = {"index": 0, "id": "call-test", "type": "function",
                    "function": {"name": tools[0]["function"]["name"], "arguments": "{}"}}
            delta, finish = {"tool_calls": [call]}, "tool_calls"
        else:
            delta, finish = {"content": "Hi."}, "stop"
        events = [_chunk({"role": "assistant", "content": ""}), _chunk(delta), _chunk({}, finish), "[DONE]"]
        self.wfile.write("".join(f"data: {event}\n\n" for event in events).encode())
        self.wfile.flush()

    def _kept(self, method: str) -> None:
        self.server.test_server.requests.append((method, self.path))


class _ModelServer(Server):
    """The test's own model server, over plain HTTP on a port of 127.0.0.1.
    :attr:`requests` keeps each request answered, as ``(method, path)``."""

    def __init__(self) -> None:
        super().__init__(_Handler)

    @property
    def base_url(self) -> str:
        """Its OpenAI-compatible API."""
        return f"http://127.0.0.1:{self.port}/v1"


@pytest.fixture()
def serve():
    """Start the test's model servers, each closed when the test ends."""
    started: list[_ModelServer] = []

    def start() -> _ModelServer:
        server = _ModelServer()
        started.append(server)
        return server

    yield start
    for server in started:
        server.close()


# -- a server on this machine ------------------------------------------------------

class TestAServerOnThisMachine:
    """A user's own endpoint on 127.0.0.1 is asked, and answers, each way a
    request is asked, on a hosted stack as on a start without ``--deploy``:
    a turn, a streamed turn, the native-tools trial, a listing and API
    Settings' model list. Each client is made with no HTTP client of
    Curio's, and the address check looks no host up."""

    @pytest.mark.parametrize("hosted", [True, False], ids=["hosted-stack", "start-without-deploy"])
    def test_each_request_is_answered(self, hosted, serve, tmp_curio, monkeypatch):
        if not hosted:
            llm_deployment.start_without_deploy(monkeypatch)
        server = serve()
        made = _clients_made(monkeypatch)
        looked_up = _lookups(monkeypatch)
        config = _config(base_url=server.base_url)

        turn = providers.run_chat_turn(config, MESSAGES)
        streamed = list(providers.stream_chat_turn(config, MESSAGES))
        tools = _REAL_PROBE(config)[0]
        listed = providers.list_provider_models(config)

        assert (turn.text, streamed, tools, listed) == ("Hi.", ["Hi."], True, [MODEL])
        assert made and not [settings for settings in made if "http_client" in settings]
        assert looked_up == []
        assert server.requests == [("POST", "/v1/chat/completions")] * 3 + [("GET", "/v1/models")]

    def test_api_settings_lists_its_models(self, client, user_and_token, serve, tmp_curio, monkeypatch):
        server = serve()
        looked_up = _lookups(monkeypatch)
        token = user_and_token[1]

        res = client.post(LISTING, headers=_auth(token), json={
            "apiType": "openai_compatible", "baseUrl": server.base_url, "apiKey": "sk-typed",
        })

        assert res.status_code == 200, res.get_data(as_text=True)
        body = res.get_json()
        assert (body["source"], body["models"], body["warning"]) == ("live", [MODEL], None)
        assert server.requests == [("GET", "/v1/models")]
        assert looked_up == []


# -- any server ---------------------------------------------------------------------

#: Base URLs a user may type for a server of their own: an address of this
#: machine, in IPv4 and IPv6, of a private network, link-local or in the
#: shared space carriers use, a private IPv6 address, an IPv4 address inside
#: an IPv6 one (IPv4-mapped and NAT64's), and a name whose lookup gives a
#: private address, over https and over plain http on a port of its own.
_ANY_SERVER = [
    pytest.param(f"https://{PRIVATE}/v1", id="a-private-address"),
    pytest.param("https://127.0.0.1/v1", id="this-machine"),
    pytest.param("https://[::1]/v1", id="this-machine-in-v6"),
    pytest.param("https://192.168.1.20/v1", id="a-home-network"),
    pytest.param("https://169.254.1.1/v1", id="a-link-local-address"),
    pytest.param("https://100.64.0.1/v1", id="a-shared-address"),
    pytest.param("https://[fd00::5]/v1", id="a-private-v6-address"),
    pytest.param(f"https://[::ffff:{PRIVATE}]/v1", id="an-ipv4-mapped-address"),
    pytest.param("https://[64:ff9b::a00:5]/v1", id="a-nat64-address"),
    pytest.param(BASE_URL, id="a-name-of-a-private-address"),
    pytest.param(f"http://{HOST}:8000/v1", id="plain-http-on-a-port"),
]


class TestAnyServer:
    """A user's own OpenAI-compatible endpoint on a hosted stack is asked
    wherever its base URL points, at the URL as it is written, for a listing
    and a turn alike: the SDK's own client sends each request, Curio gives it
    no HTTP client and looks no host up, and no line of the server's log
    refuses it. An Anthropic or Gemini configuration a user chose goes to its
    provider's own API instead (``providers._provider_base_url``)."""

    @pytest.mark.parametrize("base_url", _ANY_SERVER)
    def test_a_listing_is_sent_to_the_url_as_written(self, base_url, monkeypatch, caplog):
        sent: list = []

        def answer(request):
            sent.append(request.url)
            return _HTTP.Response(200, json=MODELS)

        made = _clients_made(monkeypatch, answer)
        looked_up = _lookups(monkeypatch)
        caplog.set_level(logging.WARNING)
        caplog.set_level(logging.WARNING, logger=egress_policy.log.name)

        listed = providers.list_provider_models(_config(base_url=base_url))

        assert listed == [MODEL]
        assert sent == [_HTTP.URL(f"{base_url}/models")]
        assert made and not [settings for settings in made if "http_client" in settings]
        assert looked_up == []
        said = [record.getMessage() for record in caplog.records]
        assert not [line for line in said if "refused" in line], said

    @pytest.mark.parametrize("base_url", _ANY_SERVER)
    def test_a_turn_is_sent_to_the_url_as_written(self, base_url, monkeypatch, caplog):
        sent: list = []
        events = [_chunk({"role": "assistant", "content": ""}), _chunk({"content": "Hi."}), _chunk({}, "stop"),
                  "[DONE]"]

        def answer(request):
            sent.append((request.method, request.url))
            return _HTTP.Response(200, headers={"content-type": "text/event-stream"},
                                  content="".join(f"data: {event}\n\n" for event in events).encode())

        made = _clients_made(monkeypatch, answer)
        looked_up = _lookups(monkeypatch)
        caplog.set_level(logging.WARNING)
        caplog.set_level(logging.WARNING, logger=egress_policy.log.name)

        turn = providers.run_chat_turn(_config(base_url=base_url), MESSAGES)

        assert turn.text == "Hi."
        assert sent == [("POST", _HTTP.URL(f"{base_url}/chat/completions"))]
        assert made and not [settings for settings in made if "http_client" in settings]
        assert looked_up == []
        said = [record.getMessage() for record in caplog.records]
        assert not [line for line in said if "refused" in line], said


# -- a name that does not resolve ---------------------------------------------------

class TestANameThatDoesNotResolve:
    """A user's own endpoint whose name does not resolve fails as a
    connection that cannot be made fails: the SDK's transport raises its
    connection error (a stand-in's here, as the SDK's own raises it for a
    name no resolver knows), the address check is never asked, and the
    listing says it could not list the models."""

    def test_a_listing_says_it_could_not_list_the_models(self, monkeypatch):
        host = "models.invalid"

        def answer(request):
            raise _HTTP.ConnectError(f"[Errno -2] Name or service not known: {host}", request=request)

        made = _clients_made(monkeypatch, answer)
        looked_up = _lookups(monkeypatch)

        try:
            providers.list_provider_models(_config(base_url=f"https://{host}/v1"), max_retries=0)
        except providers.ModelListingUnavailable as exc:
            failed = exc
        else:
            raise AssertionError(f"a listing at {host} answered")

        assert str(failed).startswith("Could not list models"), str(failed)
        assert _raised_from(failed, openai.APIConnectionError) and _raised_from(failed, _HTTP.ConnectError)
        assert made and looked_up == []


# -- this Curio's own endpoints -----------------------------------------------------

class TestThisCuriosOwnEndpoint:
    """This Curio's own endpoints (``--llm-endpoint-file``) send as the SDK
    makes them on a hosted stack too: no HTTP client of Curio's, and no
    lookup of the address check's."""

    def test_this_curios_own_endpoint_sends_as_it_is_on_a_hosted_stack(self, serve, monkeypatch):
        server = serve()
        made = _clients_made(monkeypatch)
        looked_up = _lookups(monkeypatch)
        config = _config(base_url=server.base_url, on_deployment=True)

        turn = providers.run_chat_turn(config, MESSAGES)
        listed = providers.list_provider_models(config)

        assert (turn.text, listed) == ("Hi.", [MODEL])
        assert made and not [settings for settings in made if "http_client" in settings]
        assert looked_up == []


# -- the one door ----------------------------------------------------------------------

#: Curio's own code: utk_curio/ but its tests and its frontend.
_CODE = Path(__file__).resolve().parents[3]
_NOT_CODE = {"tests", "frontend", "node_modules", "_shipped", "__pycache__"}
_PROVIDERS = "backend/app/agents/infrastructure/providers.py"
_SDK_MODULES = ("openai", "anthropic", "google.genai")
_SDK_CLIENTS = {"OpenAI", "AsyncOpenAI", "Anthropic", "AsyncAnthropic", "DefaultHttpxClient", "DefaultAsyncHttpxClient"}
_HTTP_MODULES = ("httpx", "httpx2")
#: What providers.py may name of an SDK's or httpx's modules outside
#: ``_sdk``, besides a type it checks against: Gemini's request types,
#: OpenAI's timeout and Anthropic's mark of an argument not given, none of
#: which makes a client or sends a request.
_MAKES_NO_CLIENT = ("google.genai.types", "openai.Timeout", "anthropic.NOT_GIVEN")


def _modules():
    """Each module of Curio's own code: its path under utk_curio/ and its tree."""
    for folder, subfolders, files in os.walk(_CODE):
        subfolders[:] = sorted(name for name in subfolders if name not in _NOT_CODE and not name.startswith("."))
        for name in sorted(files):
            if name.endswith(".py"):
                path = Path(folder) / name
                yield path.relative_to(_CODE).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def _with_their_function(tree):
    """Each node of *tree* with the name of the innermost function that
    holds it, None outside any."""
    pending = [(tree, None)]
    while pending:
        node, function = pending.pop()
        yield node, function
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        pending.extend((child, function) for child in ast.iter_child_nodes(node))


def _of_an_sdk(module: str | None) -> bool:
    return bool(module) and any(module == sdk or module.startswith(sdk + ".") for sdk in _SDK_MODULES)


def _client_named(node: ast.Attribute) -> bool:
    """Whether *node* names a client class of a provider's SDK."""
    return node.attr in _SDK_CLIENTS or (
        node.attr == "Client" and isinstance(node.value, ast.Name) and node.value.id == "genai")


def _sets(node: ast.AST, name: str) -> bool:
    """Whether *node* sets the attribute *name*: by assignment, as a
    keyword other than ``False``, or through ``setattr``."""
    if isinstance(node, ast.Attribute):
        return node.attr == name and isinstance(node.ctx, ast.Store)
    if isinstance(node, ast.keyword):
        return node.arg == name and not (isinstance(node.value, ast.Constant) and node.value.value is False)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr"
            and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value == name)


def _within(name: str | None, modules) -> bool:
    """Whether the dotted *name* is one of *modules*, or in one."""
    return bool(name) and any(name == module or name.startswith(module + ".") for module in modules)


def _bindings(scope) -> dict:
    """The names the imports of *scope*, a module or a function, bind in it,
    each to the dotted name it stands for (``from google import genai``
    binds ``genai`` to ``google.genai``). A function's own imports are its
    alone."""
    bound: dict = {}
    pending = list(ast.iter_child_nodes(scope))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                bound[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom):
            source = "." * node.level + (node.module or "")
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{source}.{alias.name}" if node.module else source + alias.name
        pending.extend(ast.iter_child_nodes(node))
    return bound


def _dynamic_import(call: ast.Call, callee: str | None) -> str | None:
    """The module a call of ``importlib.import_module`` or ``__import__``
    imports: its name as the call writes it, or ``"?"`` when the call does
    not write it out. None for any other call. *callee* is the dotted name
    the call's function stands for, when an import binds it."""
    func = call.func
    named = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    imports = named in ("import_module", "__import__") or callee in ("importlib.import_module", "builtins.__import__")
    if not imports:
        return None
    module = call.args[0] if call.args else next((word.value for word in call.keywords if word.arg == "name"), None)
    return module.value if isinstance(module, ast.Constant) and isinstance(module.value, str) else "?"


class _Uses(ast.NodeVisitor):
    """What one module's *tree* does with a provider's SDK or httpx, each
    with the innermost function that does it (None outside any):

    - :attr:`imports`, ``(function, module)``: each SDK it imports, by a
      statement, or by its name written out to ``importlib.import_module``
      or ``__import__``;
    - :attr:`named`, ``(function, name, checked)``: each name of an SDK's
      or httpx's modules it calls or holds, read through the imports in
      scope, their aliases among them (``genai.Client`` is
      ``google.genai.Client``), and whether it is only a type checked
      against (an ``except``, an ``isinstance`` or an annotation);
    - :attr:`dynamic`, ``(function, module)``: each import through
      ``importlib.import_module`` or ``__import__`` of an SDK, or of a
      module whose name the call does not write out (``"?"``).
    """

    def __init__(self, tree) -> None:
        self.imports: set = set()
        self.named: set = set()
        self.dynamic: set = set()
        self._scopes = [_bindings(tree)]
        self._functions: list = [None]
        self._checking = False
        self.visit(tree)

    def visit_FunctionDef(self, node) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._scopes.append(_bindings(node))
        self._functions.append(node.name)
        self.visit(node.args)
        if node.returns is not None:
            self._checked_against(node.returns)
        for statement in node.body:
            self.visit(statement)
        self._scopes.pop()
        self._functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_arg(self, node) -> None:
        if node.annotation is not None:
            self._checked_against(node.annotation)

    def visit_AnnAssign(self, node) -> None:
        self._checked_against(node.annotation)
        self.visit(node.target)
        if node.value is not None:
            self.visit(node.value)

    def visit_ExceptHandler(self, node) -> None:
        if node.type is not None:
            self._checked_against(node.type)
        for statement in node.body:
            self.visit(statement)

    def visit_Import(self, node) -> None:
        for alias in node.names:
            self._imported(alias.name)

    def visit_ImportFrom(self, node) -> None:
        if node.module and not node.level:
            for alias in node.names:
                self._imported(f"{node.module}.{alias.name}")

    def visit_Call(self, node) -> None:
        module = _dynamic_import(node, self._reached(node.func))
        if module is not None:
            self._imported(module)
            if module == "?" or _within(module, _SDK_MODULES):
                self.dynamic.add((self._functions[-1], module))
        if isinstance(node.func, ast.Name) and node.func.id in ("isinstance", "issubclass") and len(node.args) == 2:
            self.visit(node.args[0])
            self._checked_against(node.args[1])
            return
        self.generic_visit(node)

    def visit_Attribute(self, node) -> None:
        reached = self._reached(node)
        if reached is None:
            self.generic_visit(node)
        else:
            self._named(reached)

    def visit_Name(self, node) -> None:
        reached = self._reached(node) if isinstance(node.ctx, ast.Load) else None
        if reached is not None:
            self._named(reached)

    def _checked_against(self, node) -> None:
        checking, self._checking = self._checking, True
        self.visit(node)
        self._checking = checking

    def _imported(self, module: str) -> None:
        if _within(module, _SDK_MODULES):
            self.imports.add((self._functions[-1], module))

    def _named(self, name: str) -> None:
        if _within(name, _SDK_MODULES + _HTTP_MODULES):
            self.named.add((self._functions[-1], name, self._checking))

    def _reached(self, node) -> str | None:
        """The dotted name *node*, a name or a chain of attributes on one,
        stands for through the imports in scope; None when no import binds
        its first name."""
        attributes = []
        while isinstance(node, ast.Attribute):
            attributes.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        for bound in reversed(self._scopes):
            if node.id in bound:
                return ".".join([bound[node.id], *reversed(attributes)])
        return None


def _ways_around(module: str, uses: _Uses) -> set:
    """Each way *module* goes around the one door, as ``(function, what)``.
    Outside providers.py: an SDK imported, or anything of an SDK's modules
    named. In providers.py, outside ``_sdk``: anything of an SDK's or
    httpx's modules called or held, but a type checked against and
    :data:`_MAKES_NO_CLIENT`, and an import through
    ``importlib.import_module`` or ``__import__`` of an SDK or of a module
    whose name the call does not write out."""
    if module != _PROVIDERS:
        return {(function, f"import {name}") for function, name in uses.imports} | {
            (function, name) for function, name, _ in uses.named if _within(name, _SDK_MODULES)}
    return {(function, name) for function, name, checked in uses.named
            if function != "_sdk" and not checked and not _within(name, _MAKES_NO_CLIENT)} | {
            (function, f"import {name}") for function, name in uses.dynamic if function != "_sdk"}


@functools.cache
def _doors() -> dict:
    """Where Curio's own code does what only one place may, by kind, as
    ``(module, function)`` pairs; ``around``, each way around the one door
    (:func:`_ways_around`), as ``(module, function, what)``; and ``door``,
    each name of an SDK's or httpx's modules ``_sdk`` calls or holds."""
    found: dict = {"imports": set(), "clients": set(), "async": set(), "marked": set(), "endpoints": set(),
                   "around": set(), "door": set()}
    for module, tree in _modules():
        uses = _Uses(tree)
        found["imports"] |= {(module, function) for function, _ in uses.imports}
        found["around"] |= {(module, *way) for way in _ways_around(module, uses)}
        if module == _PROVIDERS:
            found["door"] |= {name for function, name, _ in uses.named if function == "_sdk"}
        for node, function in _with_their_function(tree):
            where = (module, function)
            if isinstance(node, ast.Import) and any(_of_an_sdk(alias.name) for alias in node.names):
                found["imports"].add(where)
            if isinstance(node, ast.ImportFrom):
                names = {alias.name for alias in node.names}
                if _of_an_sdk(node.module) or (node.module == "google" and "genai" in names):
                    found["imports"].add(where)
                    if names & (_SDK_CLIENTS | {"Client"}):
                        found["clients"].add(where)
            if isinstance(node, ast.Attribute) and _client_named(node):
                found["clients"].add(where)
            if isinstance(node, ast.Attribute) and node.attr == "aio":
                found["async"].add(where)
            if _sets(node, "on_deployment"):
                found["marked"].add(where)
            if _sets(node, "DEFAULT_LLM_ENDPOINTS") or (
                    isinstance(node, ast.Name) and node.id == "DEFAULT_LLM_ENDPOINTS"
                    and isinstance(node.ctx, ast.Store)):
                found["endpoints"].add(where)
    return found


#: A module of Curio's own code other than providers.py.
_ELSEWHERE = "backend/app/elsewhere.py"
#: Small modules that each go around the door one way: where each lies
#: under utk_curio/, its source and what the scan finds.
_AROUND_THE_DOOR = [
    pytest.param(_PROVIDERS, "import openai\ndef ask():\n    return openai.AzureOpenAI()\n",
                 "openai.AzureOpenAI", id="azure-openai"),
    pytest.param(_PROVIDERS, "import anthropic\ndef ask():\n    return anthropic.AnthropicBedrock()\n",
                 "anthropic.AnthropicBedrock", id="anthropic-bedrock"),
    pytest.param(_PROVIDERS, "from google.genai import client\ndef ask():\n    return client.Client()\n",
                 "google.genai.client.Client", id="genai-client-by-its-module"),
    pytest.param(_PROVIDERS, "from openai import OpenAI as Made\ndef ask():\n    return Made()\n",
                 "openai.OpenAI", id="a-client-by-another-name"),
    pytest.param(_PROVIDERS, "import anthropic\ndef ask():\n    make = anthropic.Anthropic\n    return make()\n",
                 "anthropic.Anthropic", id="a-client-held-then-called"),
    pytest.param(_PROVIDERS, "import openai\ndef ask():\n    return openai.chat.completions.create(model='m')\n",
                 "openai.chat.completions.create", id="the-sdks-own-module-client"),
    pytest.param(_PROVIDERS, "def ask():\n    return genai.Client()\nfrom google import genai\n",
                 "google.genai.Client", id="an-import-below-its-use"),
    pytest.param(_PROVIDERS, "import anthropic\nCLIENT = anthropic.Anthropic()\n",
                 "anthropic.Anthropic", id="outside-any-function"),
    pytest.param(_PROVIDERS, "import importlib\ndef ask():\n    return importlib.import_module('openai')\n",
                 "import openai", id="import-module"),
    pytest.param(_PROVIDERS, "def ask():\n    return __import__('anthropic')\n",
                 "import anthropic", id="dunder-import"),
    pytest.param(_PROVIDERS, "from importlib import import_module\ndef ask(name):\n    return import_module(name)\n",
                 "import ?", id="an-import-of-a-name-not-written-out"),
    pytest.param(_PROVIDERS, "import httpx2\ndef ask():\n    return httpx2.Client()\n",
                 "httpx2.Client", id="an-httpx2-client"),
    pytest.param(_PROVIDERS, "import httpx\ndef ask(url):\n    return httpx.post(url)\n",
                 "httpx.post", id="an-httpx-request"),
    pytest.param(_PROVIDERS, "from httpx2 import Request\ndef ask(url):\n    return Request('GET', url)\n",
                 "httpx2.Request", id="an-httpx2-request"),
    pytest.param(_ELSEWHERE, "import anthropic\n", "import anthropic", id="an-import-elsewhere"),
    pytest.param(_ELSEWHERE, "from google.genai import types\n", "import google.genai.types",
                 id="an-import-from-an-sdk-elsewhere"),
    pytest.param(_ELSEWHERE, "import importlib\nSDK = importlib.import_module('openai')\n", "import openai",
                 id="an-import-by-its-name-elsewhere"),
    pytest.param(_ELSEWHERE, "import google\ndef ask():\n    return google.genai.Client()\n",
                 "google.genai.Client", id="an-sdk-through-its-namespace-elsewhere"),
]
#: A provider port that keeps to the door: its clients made in ``_sdk``,
#: each with the settings it is given, as the real door makes them, and
#: outside it only what makes no client, an SDK's errors checked against and
#: an annotation.
_THROUGH_THE_DOOR = '''
import anthropic
import openai


def _sdk(kind, **settings):
    if kind == "gemini":
        from google import genai

        return genai.Client(**settings)
    if kind == "anthropic":
        import anthropic

        return anthropic.Anthropic(**settings)
    import openai

    return openai.OpenAI(**settings)


def ask(client, messages) -> anthropic.types.Message:
    from google.genai import errors, types

    options = types.HttpOptions(timeout=openai.Timeout(5.0))
    try:
        return client.messages.create(system=anthropic.NOT_GIVEN, messages=messages, options=options)
    except (openai.APIStatusError, errors.APIError) as exc:
        return isinstance(exc, (openai.APIConnectionError, anthropic.APIError))
'''


class TestTheOneDoor:
    """Every request of a provider's SDK goes out through a client
    ``providers._sdk`` makes, and only an endpoint of the endpoint file is
    marked as this Curio's own, so no request of a user's own configuration
    goes out another way."""

    def test_only_the_provider_port_imports_a_providers_sdk(self):
        assert {module for module, _ in _doors()["imports"]} == {_PROVIDERS}

    def test_only_sdk_makes_a_client(self):
        assert _doors()["clients"] == {(_PROVIDERS, "_sdk")}

    def test_nothing_in_curios_code_goes_around_the_door(self):
        assert _doors()["around"] == set()
        # The scan reads the door's own clients through the imports in it.
        assert {"openai.OpenAI", "anthropic.Anthropic", "google.genai.Client"} <= _doors()["door"]

    @pytest.mark.parametrize("module, source, way", _AROUND_THE_DOOR)
    def test_the_scan_finds_each_way_around_the_door(self, module, source, way):
        assert {what for _, what in _ways_around(module, _Uses(ast.parse(source)))} == {way}

    def test_the_scan_finds_nothing_in_a_port_that_keeps_to_the_door(self):
        assert _ways_around(_PROVIDERS, _Uses(ast.parse(_THROUGH_THE_DOOR))) == set()

    def test_no_async_client_of_an_sdk_is_used(self):
        # An SDK's async client (google-genai's ``client.aio``) sends through
        # an HTTP client of its own.
        assert _doors()["async"] == set()

    def test_only_an_endpoint_of_the_endpoint_file_is_marked_as_this_curios(self):
        assert _doors()["marked"] == {("backend/app/agents/infrastructure/provider_config.py", "_on_endpoint")}

    def test_only_the_settings_and_the_test_and_evaluation_runners_set_this_curios_endpoints(self):
        assert {module for module, _ in _doors()["endpoints"]} == {
            "backend/config.py", "backend/app/testing/routes.py", "tools/skill_eval_worker.py"}

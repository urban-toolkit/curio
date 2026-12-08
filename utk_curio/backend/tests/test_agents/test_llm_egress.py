"""A user's own LLM configuration on a hosted stack sends only to public
addresses (``agents/infrastructure/llm_egress.py``).

On a start with ``--deploy`` every request of a configuration a user chose
goes out through ``egress_policy.PinnedTransport``: its host is resolved
once, every address it resolves to must be public, and the connection goes
to an address that lookup returned, TLS still asking for and verifying the
host's name. A refused request is never sent, nor sent again, and whoever
asked reads one sentence (``llm_egress.refusal``). This Curio's own
endpoints (``--llm-endpoint-file``) and every start without ``--deploy``
send as the SDK makes them.

No request here leaves the machine: each host resolves through a stub, and
each connection the check lets through goes to the test's own server, over
TLS with certificates of a certificate authority made for the test as it
runs, never kept.
"""

from __future__ import annotations

import ast
import copy
import datetime
import functools
import ipaddress
import json
import os
import pickle
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx2
import openai
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from utk_curio.backend import config as backend_config
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure import llm_egress
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import model_catalog
from utk_curio.backend.app.common import egress_policy
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.agent_routes import _auth

#: The host of the user's own endpoint, and the public address the stub DNS
#: gives every host a test names no other answer for.
HOST = "llm.example.org"
PUBLIC = "93.184.216.34"
BASE_URL = f"https://{HOST}/v1"
#: Where a user's own Anthropic or Gemini configuration sends: the
#: provider's own API.
ANTHROPIC_HOST = "api.anthropic.com"
GEMINI_HOST = "generativelanguage.googleapis.com"
USER = "7"
MODEL = "model-test"
MESSAGES = [{"role": "user", "content": "Say hi."}]
LISTING = "/api/agents/provider-models"

_REAL_PROBE = providers.probe_native_tools


@pytest.fixture(autouse=True)
def _on_a_hosted_stack(monkeypatch):
    """Every test here starts on a hosted stack (``--deploy``), as the suite
    does; a test of a start without it says so."""
    monkeypatch.setattr(backend_config, "CURIO_NO_AUTH", False)


def _config(api_type: str = "openai_compatible", **fields) -> ProviderConfig:
    """A configuration a user chose, not one of this Curio's endpoints."""
    settings = {"api_key": "sk-test", "api_type": api_type, "model": MODEL,
                "base_url": BASE_URL if api_type == "openai_compatible" else ""}
    settings.update(fields)
    return ProviderConfig(**settings)


class _Resolver:
    """A stub of DNS for the check: each host to the answer *answers* names
    for it (its addresses, or an error to raise), an address written as the
    host to itself, and any other host to :data:`PUBLIC`. Each lookup is
    kept in :attr:`asked`."""

    def __init__(self, answers: dict | None = None) -> None:
        self.answers = dict(answers or {})
        self.asked: list[str] = []

    def __call__(self, host: str) -> list[str]:
        self.asked.append(host)
        answer = self.answers.get(host)
        if isinstance(answer, BaseException):
            raise answer
        if answer is not None:
            return list(answer)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return [PUBLIC]
        return [host]


class _Clock:
    """``providers``' ``time`` module, each wait it would sleep kept in
    :attr:`slept` instead of slept."""

    def __init__(self) -> None:
        self.slept: list = []

    def sleep(self, seconds) -> None:
        self.slept.append(seconds)

    def __getattr__(self, name):
        return getattr(time, name)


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


def _clients_made(monkeypatch) -> list:
    """The settings each client of the OpenAI SDK is made with from now on,
    each client still the SDK's own."""
    made: list = []
    sdk_client = openai.OpenAI

    def make(**settings):
        made.append(settings)
        return sdk_client(**settings)

    monkeypatch.setattr(openai, "OpenAI", make)
    return made


def _sdk_clients(monkeypatch) -> list:
    """Each client ``providers._sdk`` makes for the rest of the test, as it
    made it."""
    made: list = []
    make = providers._sdk

    def kept(kind, config, **settings):
        made.append(make(kind, config, **settings))
        return made[-1]

    monkeypatch.setattr(providers, "_sdk", kept)
    return made


# -- the test's certificate authority and model server ----------------------------

def _key_usage(**granted: bool) -> x509.KeyUsage:
    """A key usage granting the uses named and no other."""
    uses = ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment",
            "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only")
    return x509.KeyUsage(**{use: granted.get(use, False) for use in uses})


class _Authority:
    """A certificate authority made for one test in *folder*, which nothing
    else trusts: its certificate is the one a client of the test trusts
    (:meth:`trusted_by_a_client`), and it signs a certificate for each name
    :meth:`issue` is asked for."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._signer = ec.generate_private_key(ec.SECP256R1())
        self._name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Curio test authority")])
        self._identifier = x509.SubjectKeyIdentifier.from_public_key(self._signer.public_key())
        own = self._signed(
            x509.CertificateBuilder()
            .subject_name(self._name)
            .public_key(self._signer.public_key())
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(_key_usage(key_cert_sign=True, crl_sign=True), critical=True)
            .add_extension(self._identifier, critical=False)
        )
        self._certificate = folder / "authority.pem"
        self._certificate.write_bytes(own.public_bytes(serialization.Encoding.PEM))

    def _signed(self, builder: x509.CertificateBuilder) -> x509.Certificate:
        now = datetime.datetime.now(datetime.timezone.utc)
        return (
            builder.issuer_name(self._name)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(self._signer, hashes.SHA256())
        )

    def issue(self, name: str) -> tuple[str, str]:
        """A server's certificate for *name*, signed by this authority: the
        paths of its certificate and of its key."""
        pair = ec.generate_private_key(ec.SECP256R1())
        made = self._signed(
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .public_key(pair.public_key())
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_key_usage(digital_signature=True), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(pair.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(self._identifier),
                           critical=False)
        )
        certificate = self._folder / f"{name}.crt"
        certificate.write_bytes(made.public_bytes(serialization.Encoding.PEM))
        pair_file = self._folder / f"{name}.pem"
        pair_file.write_bytes(pair.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
        return str(certificate), str(pair_file)

    def trusted_by_a_client(self) -> ssl.SSLContext:
        """A client's TLS context that trusts this authority alone and checks
        the name it asks for."""
        return ssl.create_default_context(cafile=str(self._certificate))


@pytest.fixture()
def authority(tmp_path) -> _Authority:
    return _Authority(tmp_path)


def _chunk(delta: dict, finish: str | None = None) -> str:
    """One event of an OpenAI-compatible stream."""
    return json.dumps({"id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 0, "model": MODEL,
                       "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})


class _Handler(BaseHTTPRequestHandler):
    """A request of the test's model server (HTTP/1.0: an answer ends when
    its connection closes). A listing of the models is answered as
    Gemini's API answers one (``/v1beta/models``), as Anthropic's does (the
    Host it names), else as OpenAI's; a chat completion as an
    OpenAI-compatible server streams one: a call of the first tool offered,
    else ``Hi.``."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        host = self._kept("GET")
        if self.path.startswith("/v1beta/models"):
            self._json({"models": [{"name": "models/gemini-test", "supportedGenerationMethods": ["generateContent"]}]})
        elif host == ANTHROPIC_HOST:
            self._json({"data": [{"type": "model", "id": "claude-test", "display_name": "Claude test",
                                  "created_at": "2026-01-01T00:00:00Z"}],
                        "has_more": False, "first_id": "claude-test", "last_id": "claude-test"})
        else:
            self._json({"object": "list", "data": [{"id": MODEL, "object": "model", "created": 0, "owned_by": "test"}]})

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

    def _kept(self, method: str) -> str:
        host = self.headers.get("Host", "")
        self.server.model_server.requests.append((method, self.path, host))
        return host

    def _json(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _server_tls(certs: dict, names: list) -> ssl.SSLContext:
    """The server's TLS: each connection gets the certificate of the name it
    asks for, and each name asked for is kept in *names*."""
    contexts = {}
    for name, (certificate, pair) in certs.items():
        contexts[name] = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexts[name].load_cert_chain(certificate, pair)
    first = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    first.load_cert_chain(*next(iter(certs.values())))

    def pick(connection, name, _context):
        names.append(name)
        if name in contexts:
            connection.context = contexts[name]

    first.sni_callback = pick
    return first


class _ModelServer:
    """The test's own model server, on a port of this machine: with *certs*
    (a name to the paths of its certificate and key), HTTPS presenting the
    certificate of the name each connection asks for; without, plain HTTP.
    :attr:`names` keeps the name each TLS connection asked for, and
    :attr:`requests` each request answered, as ``(method, path, Host)``."""

    def __init__(self, certs: dict | None = None) -> None:
        self.names: list = []
        self.requests: list = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.model_server = self
        if certs:
            self.httpd.socket = _server_tls(certs, self.names).wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        """Its OpenAI-compatible API over plain HTTP."""
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


@pytest.fixture()
def serve():
    """Start the test's model servers, each closed when the test ends."""
    started: list[_ModelServer] = []

    def start(certs: dict | None = None) -> _ModelServer:
        server = _ModelServer(certs)
        started.append(server)
        return server

    yield start
    for server in started:
        server.close()


class _ToTheServer:
    """The transport the check hands one host's requests to in these tests.
    Each request, which the check addressed to the address it passed, is
    kept in :attr:`sent` and goes on to the test's server instead, with its
    headers, body and extensions (its timeouts, and the name TLS asks for
    and verifies) as they came, through httpx2's own transport, which
    trusts the test's authority alone."""

    def __init__(self, server: _ModelServer, trusted: ssl.SSLContext) -> None:
        self.sent: list = []
        self._port = server.port
        self._inner = httpx2.HTTPTransport(verify=trusted)

    def handle_request(self, request):
        self.sent.append(request)
        moved = request.url.copy_with(host="127.0.0.1", port=self._port)
        return self._inner.handle_request(httpx2.Request(
            request.method, moved, headers=request.headers, stream=request.stream, extensions=request.extensions,
        ))

    def close(self) -> None:
        self._inner.close()


class _Dialer:
    """``llm_egress``'s dialer in these tests: a :class:`_ToTheServer` for
    each host it is asked for, kept in :attr:`made` as ``(host, transport)``."""

    def __init__(self, server: _ModelServer, trusted: ssl.SSLContext) -> None:
        self._server = server
        self._trusted = trusted
        self.made: list = []

    def __call__(self, host: str) -> _ToTheServer:
        transport = _ToTheServer(self._server, self._trusted)
        self.made.append((host, transport))
        return transport

    @property
    def sent(self) -> list:
        """Each request handed over, as ``(host, request)``."""
        return [(host, request) for host, transport in self.made for request in transport.sent]


def _through_the_check(monkeypatch, server: _ModelServer, authority: _Authority, answers: dict | None = None):
    """The check's lookups through a :class:`_Resolver` answering *answers*,
    and its connections to *server* through a :class:`_Dialer` trusting
    *authority*: both, as ``(resolver, dialer)``."""
    resolver = _Resolver(answers)
    dialer = _Dialer(server, authority.trusted_by_a_client())
    monkeypatch.setattr(llm_egress, "_resolver", resolver)
    monkeypatch.setattr(llm_egress, "_dialer", dialer)
    return resolver, dialer


class _Log:
    """``llm_egress``'s log, each warning kept as its text."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def warning(self, message: str, *args) -> None:
        self.lines.append(message % args)


# -- API Settings' model list ------------------------------------------------------

_NOT_PUBLIC = [
    pytest.param(BASE_URL, ["10.0.0.5"], id="10.0.0.5"),
    pytest.param(BASE_URL, ["127.0.0.1"], id="127.0.0.1"),
    pytest.param(BASE_URL, ["100.64.0.1"], id="100.64.0.1"),
    pytest.param(BASE_URL, ["169.254.1.1"], id="169.254.1.1"),
    pytest.param(BASE_URL, ["::1"], id="v6-1"),
    pytest.param(BASE_URL, ["fd00::5"], id="v6-fd00-5"),
    pytest.param(BASE_URL, ["::ffff:10.0.0.5"], id="v6-ffff-10.0.0.5"),
    pytest.param(BASE_URL, ["64:ff9b::a00:5"], id="v6-64-ff9b-a00-5"),
    pytest.param(BASE_URL, [PUBLIC, "10.0.0.5"], id="one-public-one-not"),
    pytest.param(BASE_URL, [], id="no-address"),
    pytest.param(BASE_URL, OSError("no such name"), id="does-not-resolve"),
    pytest.param("https://10.0.0.5/v1", None, id="an-address-as-the-host"),
    pytest.param("https://[fd00::5]/v1", None, id="a-v6-address-as-the-host"),
    pytest.param(f"http://{HOST}:8000/v1", ["10.0.0.5"], id="http-and-a-port"),
]


class TestAUsersOwnEndpoint:
    """API Settings' model list on a hosted stack: a typed endpoint whose
    host has an address that is not public, or none, is never asked, and
    the answer is the check's one sentence, the same whatever the host."""

    @pytest.mark.parametrize("base_url, answer", _NOT_PUBLIC)
    def test_a_host_without_only_public_addresses_is_never_asked(
        self, client, user_and_token, tmp_curio, monkeypatch, base_url, answer
    ):
        resolver = _Resolver({} if answer is None else {HOST: answer})
        dialled: list = []
        logged = _Log()
        monkeypatch.setattr(llm_egress, "_resolver", resolver)
        monkeypatch.setattr(llm_egress, "_dialer", dialled.append)
        monkeypatch.setattr(llm_egress, "log", logged)
        _, token = user_and_token

        res = client.post(LISTING, headers=_auth(token), json={
            "apiType": "openai_compatible", "baseUrl": base_url, "apiKey": "sk-typed",
        })

        assert (res.status_code, res.get_json()) == (400, {"error": llm_egress.refusal()})
        assert len(resolver.asked) == 1 and dialled == []
        # The server's log says which host, and why.
        assert [line for line in logged.lines if repr(resolver.asked[0]) in line], logged.lines

    def test_the_refusal_names_no_host_address_or_port(self):
        words = llm_egress.refusal()
        assert words and HOST not in words
        assert not [character for character in words if character.isdigit()]
        assert str(llm_egress.LlmAddressRefused()) == words

    def test_the_refusal_is_copied_and_pickled_with_its_words(self):
        refused = llm_egress.LlmAddressRefused()
        refused.add_note("a note of the caller's")
        made = [copy.copy(refused), copy.deepcopy(refused)]
        made += [pickle.loads(pickle.dumps(refused, protocol)) for protocol in range(pickle.HIGHEST_PROTOCOL + 1)]
        for again in made:
            assert type(again) is llm_egress.LlmAddressRefused
            assert (str(again), again.args) == (llm_egress.refusal(), (llm_egress.refusal(),))
            assert again.__notes__ == ["a note of the caller's"]
            assert llm_egress.refused(again)


# -- each way a request is asked -----------------------------------------------------

class TestARefusedRequest:
    """Each way a request of a user's own configuration is asked: refused
    before any connection, never sent, and its caller reads the refusal
    alone. Its host is looked up once and not asked again, but for an
    Anthropic turn, whole or streamed, whose client keeps the SDK's own
    retries: each of the SDK's tries looks the host up again and is
    refused."""

    @pytest.fixture(autouse=True)
    def _refused(self, monkeypatch):
        self.resolver = _Resolver({HOST: ["10.0.0.5"], ANTHROPIC_HOST: ["10.0.0.5"], GEMINI_HOST: ["10.0.0.5"]})
        self.dialled: list = []
        self.clock = _Clock()
        monkeypatch.setattr(llm_egress, "_resolver", self.resolver)
        monkeypatch.setattr(llm_egress, "_dialer", self.dialled.append)
        monkeypatch.setattr(providers, "time", self.clock)

    def _asked_once(self, host: str = HOST) -> None:
        assert (self.resolver.asked, self.dialled, self.clock.slept) == ([host], [], [])

    def test_a_turn(self):
        with pytest.raises(llm_egress.LlmAddressRefused) as caught:
            providers.run_chat_turn(_config(), MESSAGES)
        assert str(caught.value) == llm_egress.refusal()
        assert caught.value.__cause__ is None and caught.value.__suppress_context__
        self._asked_once()

    def test_a_streamed_turn(self):
        with pytest.raises(llm_egress.LlmAddressRefused) as caught:
            list(providers.stream_chat_turn(_config(), MESSAGES))
        assert str(caught.value) == llm_egress.refusal()
        self._asked_once()

    def test_a_gemini_turn(self):
        with pytest.raises(llm_egress.LlmAddressRefused):
            providers.run_chat_turn(_config("gemini"), MESSAGES)
        self._asked_once(GEMINI_HOST)

    def _looked_up_at_each_try(self, made: list) -> None:
        """The one Anthropic client the turn made keeps the SDK's retries:
        the host is looked up at most once a try, ``max_retries`` and one,
        each try refused, and nothing is sent. The waits between tries are
        the SDK's own, none of ``providers``'."""
        (client,) = made
        assert 1 <= len(self.resolver.asked) <= client.max_retries + 1
        assert set(self.resolver.asked) == {ANTHROPIC_HOST}
        assert (self.dialled, self.clock.slept) == ([], [])

    def test_an_anthropic_turn(self, monkeypatch):
        made = _sdk_clients(monkeypatch)
        with pytest.raises(llm_egress.LlmAddressRefused) as caught:
            providers.run_chat_turn(_config("anthropic"), MESSAGES)
        assert str(caught.value) == llm_egress.refusal()
        self._looked_up_at_each_try(made)

    def test_an_anthropic_streamed_turn(self, monkeypatch):
        made = _sdk_clients(monkeypatch)
        with pytest.raises(llm_egress.LlmAddressRefused) as caught:
            list(providers.stream_chat_turn(_config("anthropic"), MESSAGES))
        assert str(caught.value) == llm_egress.refusal()
        self._looked_up_at_each_try(made)

    def test_the_native_tools_trial_answers_nothing_and_keeps_nothing(self, tmp_curio, monkeypatch):
        monkeypatch.setattr(providers, "probe_native_tools", _REAL_PROBE)
        found = chat_capabilities.chat_capabilities(_config(), USER)
        assert (found.source, found.reason) == (chat_capabilities.SOURCE_UNKNOWN, llm_egress.refusal())
        assert model_catalog.remembered_chat_capabilities(USER, "openai_compatible", BASE_URL, MODEL) is None
        self._asked_once()

    @pytest.mark.parametrize("api_type, host", [
        ("openai_compatible", HOST), ("anthropic", ANTHROPIC_HOST), ("gemini", GEMINI_HOST),
    ])
    def test_a_listing(self, api_type, host):
        with pytest.raises(providers.ModelListingUnavailable) as caught:
            providers.list_provider_models(_config(api_type))
        assert str(caught.value) == llm_egress.refusal()
        self._asked_once(host)


# -- an endpoint the check lets through ----------------------------------------------

_SDKS = [("openai_compatible", HOST), ("anthropic", ANTHROPIC_HOST), ("gemini", GEMINI_HOST)]


class TestAPublicEndpoint:
    """An endpoint whose host has only public addresses answers as before:
    the connection goes to the address the check passed, and TLS asks for
    and verifies the host's own name, not that address."""

    @pytest.mark.parametrize("api_type, host, models", [
        ("openai_compatible", HOST, [MODEL]),
        ("anthropic", ANTHROPIC_HOST, ["claude-test"]),
        ("gemini", GEMINI_HOST, ["gemini-test"]),
    ])
    def test_each_sdk_lists_over_tls_verified_for_the_host(self, api_type, host, models, authority, serve,
                                                           monkeypatch):
        server = serve({host: authority.issue(host)})
        resolver, dialer = _through_the_check(monkeypatch, server, authority)

        listed = providers.list_provider_models(_config(api_type), timeout=7.5)

        assert listed == models
        assert (resolver.asked, [made for made, _ in dialer.made]) == ([host], [host])
        ((_, request),) = dialer.sent
        assert (request.url.host, request.headers["host"], request.extensions["sni_hostname"]) == (PUBLIC, host, host)
        # The SDK's own limit reaches the connection as it gave it.
        assert request.extensions["timeout"] == {"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}
        assert server.names == [host]
        assert [(method, named) for method, _, named in server.requests] == [("GET", host)]

    def test_a_certificate_for_another_name_is_refused(self, authority, serve, monkeypatch):
        server = serve({HOST: authority.issue("other.example.org")})
        _through_the_check(monkeypatch, server, authority)

        with pytest.raises(providers.ModelListingUnavailable) as caught:
            providers.list_provider_models(_config(), timeout=7.5)

        assert _raised_from(caught.value, ssl.SSLCertVerificationError)
        assert (server.names, server.requests) == ([HOST], [])

    def test_a_streamed_turn_is_read_from_its_own_connection(self, authority, serve, monkeypatch):
        server = serve({HOST: authority.issue(HOST)})
        _, dialer = _through_the_check(monkeypatch, server, authority)
        sockets: list = []
        socket_of = providers._socket_of

        def watched(stream):
            sockets.append(socket_of(stream))
            return sockets[-1]

        monkeypatch.setattr(providers, "_socket_of", watched)
        events = list(providers.stream_chat_turn(_config(), MESSAGES))

        assert events == ["Hi."]
        # The watch for a server that stops sending has its socket to cut.
        assert len(sockets) == 1 and isinstance(sockets[0], socket.socket)
        ((_, request),) = dialer.sent
        waits = providers.FIRST_CHUNK_S
        assert request.extensions["timeout"] == {"connect": providers._CONNECT_S, "read": waits, "write": waits,
                                                 "pool": waits}

    @pytest.mark.parametrize("api_type, host", _SDKS)
    def test_no_proxy_the_environment_names_takes_the_request(self, api_type, host, authority, serve, monkeypatch):
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
            monkeypatch.setenv(name, "http://proxy.invalid:3128")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        server = serve({host: authority.issue(host)})
        _, dialer = _through_the_check(monkeypatch, server, authority)

        listed = providers.list_provider_models(_config(api_type), timeout=7.5)

        assert listed
        assert [(made, request.url.host) for made, request in dialer.sent] == [(host, PUBLIC)]


# -- where nothing is checked --------------------------------------------------------

class TestWhereNothingIsChecked:
    """This Curio's own endpoints, and a user's own on a start without
    ``--deploy``, send as the SDK makes them: no HTTP client of Curio's,
    and no lookup of the check's."""

    def test_a_start_without_deploy_sends_a_users_own_requests_as_they_are(self, serve, tmp_curio, monkeypatch):
        llm_deployment.start_without_deploy(monkeypatch)
        server = serve()
        made = _clients_made(monkeypatch)
        resolver = _Resolver()
        monkeypatch.setattr(llm_egress, "_resolver", resolver)
        config = _config(base_url=server.base_url)

        turn = providers.run_chat_turn(config, MESSAGES)
        streamed = list(providers.stream_chat_turn(config, MESSAGES))
        tools, _, _ = _REAL_PROBE(config)
        listed = providers.list_provider_models(config)

        assert (turn.text, streamed, tools, listed) == ("Hi.", ["Hi."], True, [MODEL])
        assert made and not [settings for settings in made if "http_client" in settings]
        assert resolver.asked == []
        assert [(method, path) for method, path, _ in server.requests] == (
            [("POST", "/v1/chat/completions")] * 3 + [("GET", "/v1/models")])

    def test_this_curios_own_endpoint_sends_as_it_is_on_a_hosted_stack(self, serve, monkeypatch):
        server = serve()
        made = _clients_made(monkeypatch)
        resolver = _Resolver()
        monkeypatch.setattr(llm_egress, "_resolver", resolver)
        config = _config(base_url=server.base_url, on_deployment=True)

        turn = providers.run_chat_turn(config, MESSAGES)
        listed = providers.list_provider_models(config)

        assert (turn.text, listed) == ("Hi.", [MODEL])
        assert made and not [settings for settings in made if "http_client" in settings]
        assert resolver.asked == []


# -- the transport itself --------------------------------------------------------------

def _pinned_client(resolver, seen: list, answer=None):
    """An httpx2 client sending through a ``PinnedTransport`` with
    *resolver*, whose dialer gives each host a mock transport that keeps in
    *seen* each request it is handed, as ``(host, request)``, and answers
    ``answer(request)`` (200 and no body without one). Returns the client
    and the hosts the dialer was asked for."""
    dialled: list = []

    def dial(host):
        dialled.append(host)

        def handle(request):
            request.read()
            seen.append((host, request))
            return answer(request) if answer is not None else httpx2.Response(200)

        return httpx2.MockTransport(handle)

    transport = egress_policy.PinnedTransport(resolver=resolver, dialer=dial)
    return httpx2.Client(transport=transport, trust_env=False, follow_redirects=True), dialled


class TestThePinnedTransport:
    """``egress_policy.PinnedTransport``: a request goes to an address its
    host's one lookup returned and the check passed, with everything else it
    carried."""

    def test_a_request_goes_to_the_checked_address_with_all_it_carried(self):
        seen: list = []
        client, dialled = _pinned_client(_Resolver(), seen)
        with client:
            client.post(f"https://{HOST}/v1/chat/completions", json={"model": MODEL},
                        headers={"Authorization": "Bearer sk-test"}, timeout=httpx2.Timeout(9.0, connect=2.0))
        ((host, request),) = seen
        assert (host, dialled) == (HOST, [HOST])
        assert (request.method, str(request.url)) == ("POST", f"https://{PUBLIC}/v1/chat/completions")
        assert (request.headers["host"], request.headers["authorization"]) == (HOST, "Bearer sk-test")
        assert json.loads(request.content) == {"model": MODEL}
        assert request.extensions["sni_hostname"] == HOST
        assert request.extensions["timeout"] == {"connect": 2.0, "read": 9.0, "write": 9.0, "pool": 9.0}

    def test_an_ipv6_address_is_written_in_brackets(self):
        seen: list = []
        address = "2606:2800:220:1:248:1893:25c8:1946"
        client, _ = _pinned_client(_Resolver({HOST: [address]}), seen)
        with client:
            client.get(f"https://{HOST}:8443/v1/models")
        ((_, request),) = seen
        assert str(request.url) == f"https://[{address}]:8443/v1/models"
        assert (request.url.host, request.headers["host"]) == (address, f"{HOST}:8443")

    def test_plain_http_names_no_tls_host(self):
        seen: list = []
        client, _ = _pinned_client(_Resolver(), seen)
        with client:
            client.get(f"http://{HOST}/v1/models")
        ((_, request),) = seen
        assert str(request.url) == f"http://{PUBLIC}/v1/models"
        assert "sni_hostname" not in request.extensions

    def test_each_request_is_looked_up_once_and_sent_where_that_lookup_said(self):
        asked: list = []

        def answers(host):
            asked.append(host)
            return [PUBLIC] if len(asked) == 1 else ["10.0.0.5"]

        seen: list = []
        client, _ = _pinned_client(answers, seen)
        with client:
            first = client.get(f"https://{HOST}/v1/models")
            with pytest.raises(egress_policy.EgressRefused):
                client.get(f"https://{HOST}/v1/models")
        assert first.status_code == 200
        assert asked == [HOST, HOST]
        assert [request.url.host for _, request in seen] == [PUBLIC]

    def test_every_hop_of_a_redirect_is_checked(self):
        resolver = _Resolver({"next.example.org": ["93.184.216.35"], "inside.example.org": ["10.0.0.5"]})

        def answer(request):
            hops = {"/start": "https://next.example.org/second", "/second": "https://inside.example.org/third"}
            if request.url.path in hops:
                return httpx2.Response(307, headers={"Location": hops[request.url.path]})
            return httpx2.Response(200)

        seen: list = []
        client, dialled = _pinned_client(resolver, seen, answer)
        with client, pytest.raises(egress_policy.EgressRefused):
            client.get(f"https://{HOST}/start")
        assert resolver.asked == [HOST, "next.example.org", "inside.example.org"]
        assert dialled == [HOST, "next.example.org"]
        assert [(host, request.url.host, request.headers["host"]) for host, request in seen] == [
            (HOST, PUBLIC, HOST), ("next.example.org", "93.184.216.35", "next.example.org")]

    def test_an_address_that_takes_no_connection_hands_over_to_the_next(self):
        resolver = _Resolver({HOST: [PUBLIC, "93.184.216.35"]})

        def answer(request):
            if request.url.host == PUBLIC:
                raise httpx2.ConnectError("no connection", request=request)
            return httpx2.Response(200)

        seen: list = []
        client, dialled = _pinned_client(resolver, seen, answer)
        with client:
            response = client.get(f"https://{HOST}/v1/models")
        assert response.status_code == 200
        assert [request.url.host for _, request in seen] == [PUBLIC, "93.184.216.35"]
        assert dialled == [HOST]

    def test_each_host_has_a_transport_of_its_own(self):
        client, dialled = _pinned_client(_Resolver(), [])
        with client:
            for url in (f"https://{HOST}/a", f"https://{HOST}/b", "https://other.example.org/c"):
                client.get(url)
        assert dialled == [HOST, "other.example.org"]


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
#: and outside it only what makes no client, an SDK's errors checked
#: against and an annotation.
_THROUGH_THE_DOOR = '''
import anthropic
import openai


def _sdk(kind, config, **settings):
    from google import genai

    if kind == "gemini":
        return genai.Client(**settings)
    if kind == "anthropic":
        settings["http_client"] = anthropic.DefaultHttpxClient(trust_env=False)
        return anthropic.Anthropic(**settings)
    return openai.OpenAI(http_client=openai.DefaultHttpxClient(trust_env=False), **settings)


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
    ``providers._sdk`` makes, which asks ``llm_egress`` whether to check
    it, and only an endpoint of the endpoint file is marked as this
    Curio's own, so no request of a user's own configuration goes out
    another way."""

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

"""dev/67-4 (DEC-053) — the egress policy: default-deny SSRF shapes, capped
redirects and bodies, auditable. No test touches the network."""

from __future__ import annotations

import base64
import contextlib
import copy
import functools
import ipaddress
import json
import logging
import pickle
import random
import re
import string
import threading
import time
import tracemalloc
import types
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, quote_plus

import pytest

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.tests._support.short_keys import SHORT, WHOLE, WITHIN
from utk_curio.backend.tests._support.tls_servers import Authority, Server
from utk_curio.backend.tests._support.url_readings import ELSEWHERE, dialed, misread_as


def _resolver(mapping):
    def _resolve(host):
        if host in mapping:
            return mapping[host]
        raise OSError(f"unknown host {host}")

    return _resolve


PUBLIC = _resolver({"api.example.org": ["93.184.216.34"]})


def _response(status=200, body=b'{"ok": true}', location=None, content_type="application/json"):
    headers = {"Content-Type": content_type}
    if location:
        headers["Location"] = location
    return status, headers, body, location


class TestCheckUrl:
    def test_schemes_are_allowlisted(self):
        for bad in ("ftp://x/", "file:///etc/passwd", "gopher://x/"):
            ok, reason = egress.check_url(bad, resolver=PUBLIC)
            assert not ok and "scheme" in reason

    def test_ssrf_shapes_are_refused_after_dns(self):
        cases = {
            "metadata.internal": ["169.254.169.254"],   # link-local (cloud metadata)
            "localhost": ["127.0.0.1"],                 # loopback
            "intranet.example": ["10.0.0.5"],           # private
            "rebind.example": ["93.184.216.34", "192.168.1.1"],  # DNS rebind: ANY bad addr refuses
        }
        for host, addrs in cases.items():
            ok, reason = egress.check_url(
                f"https://{host}/x", resolver=_resolver({host: addrs})
            )
            assert not ok, host
            assert "non-public address" in reason

    def test_public_hosts_pass(self):
        ok, reason = egress.check_url("https://api.example.org/data", resolver=PUBLIC)
        assert ok, reason

    @pytest.mark.parametrize("url", [
        *misread_as("api.example.org"),
        "https://127.0.0.1\\@api.example.org/x",
        "https://straße.example/x",
        "https://%61pi.example.org/x",
        "http://api.ex%61mple.org:8080/x",
        "https://api.example.org/x",
    ])
    def test_the_name_it_resolves_is_the_host_the_client_sends_to(self, url):
        """The addresses it checks are those of the host the client connects
        to: a URL the client could read otherwise is refused before anything
        is resolved, and the name resolved is the one the client asks DNS."""
        asked = []

        def _resolve(host):
            asked.append(host)
            return ["93.184.216.34"]

        ok = egress.check_url(url, resolver=_resolve)[0]
        sent = dialed(url)
        assert not ok or (sent is not None and asked == [sent[1]]), (url, asked, sent)

    def test_a_host_in_another_script_still_passes(self):
        public = _resolver({name: ["93.184.216.34"] for name in ("münchen.example", "xn--mnchen-3ya.example")})
        ok, reason = egress.check_url("https://münchen.example/x", resolver=public)
        assert ok, reason


class TestFetch:
    def test_fetch_returns_bounded_result_with_audit(self):
        audit: list = []
        result = egress.fetch(
            "https://api.example.org/data.json",
            request_fn=lambda m, u: _response(),
            resolver=PUBLIC,
            audit=audit,
        )
        assert result.status == 200
        assert result.body == '{"ok": true}'
        assert audit == [{
            "url": "https://api.example.org/data.json",
            "finalUrl": "https://api.example.org/data.json",
            "status": 200, "bytes": 12,
        }]

    def test_redirect_to_a_private_address_is_refused_at_the_hop(self):
        resolver = _resolver({
            "api.example.org": ["93.184.216.34"],
            "internal.example": ["10.0.0.9"],
        })

        def _request(method, url):
            if "api.example.org" in url:
                return _response(status=302, location="https://internal.example/steal")
            return _response()

        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.fetch("https://api.example.org/x", request_fn=_request, resolver=resolver)

    def test_redirect_cap(self):
        def _request(method, url):
            return _response(status=302, location=url + "/again")

        with pytest.raises(egress.EgressRefused, match="redirects"):
            egress.fetch("https://api.example.org/x", request_fn=_request, resolver=PUBLIC)

    def test_body_cap_truncates_with_a_marker(self):
        big = b"x" * (egress.MAX_BODY_BYTES + 100)
        result = egress.fetch(
            "https://api.example.org/big",
            request_fn=lambda m, u: _response(body=big, content_type="text/plain"),
            resolver=PUBLIC,
        )
        assert result.truncated is True
        assert "truncated" in result.body[-80:]
        assert len(result.body) <= egress.MAX_BODY_BYTES + 80


class TestTrustedHost:
    """dev/90 A2 — the operator-declared provider host is exempt from the
    address policy; everything else keeps the full default-deny gate."""

    # staticmethod: a bare function class attribute would bind ``self``.
    LOCAL = staticmethod(_resolver({"localhost": ["127.0.0.1"],
                                    "evil.internal": ["10.0.0.9"]}))

    def test_trusted_host_of_parses_operator_urls(self):
        assert egress.trusted_host_of(
            "http://localhost:8888/search?q={q}&format=json") == ("http", "localhost", 8888)
        assert egress.trusted_host_of("https://searx.example/search?q={q}") == (
            "https", "searx.example", None)
        assert egress.trusted_host_of("not a url") is None
        assert egress.trusted_host_of("") is None

    def test_loopback_refused_by_default_allowed_when_trusted(self):
        url = "http://localhost:8888/search?q=x&format=json"
        ok, reason = egress.check_url(url, resolver=self.LOCAL)
        assert not ok and "non-public address" in reason
        ok, reason = egress.check_url(
            url, resolver=self.LOCAL, trusted_host=("http", "localhost", 8888))
        assert ok, reason
        # The exemption is EXACT (scheme, hostname AND port): another port stays refused.
        ok, _ = egress.check_url(
            url, resolver=self.LOCAL, trusted_host=("http", "localhost", 9999))
        assert not ok

    def test_trusted_host_never_bypasses_the_scheme_allowlist(self):
        ok, reason = egress.check_url(
            "file:///etc/passwd", resolver=self.LOCAL,
            trusted_host=("file", "localhost", None))
        assert not ok and "scheme" in reason

    def test_fetch_works_against_a_trusted_local_provider(self):
        result = egress.fetch(
            "http://localhost:8888/search?q=paris&format=json",
            request_fn=lambda m, u: _response(body=b'{"results": []}'),
            resolver=self.LOCAL,
            trusted_host=("http", "localhost", 8888),
        )
        assert result.status == 200 and '"results"' in result.body

    def test_redirect_off_the_trusted_host_gets_the_full_policy(self):
        # A compromised/misbehaving provider cannot become an SSRF springboard:
        # the redirect hop is a DIFFERENT host and is refused as usual.
        def _request(method, url):
            if "localhost" in url:
                return _response(status=302, location="http://evil.internal/steal")
            return _response()

        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.fetch(
                "http://localhost:8888/search?q=x",
                request_fn=_request,
                resolver=self.LOCAL,
                trusted_host=("http", "localhost", 8888),
            )

    @pytest.mark.parametrize("url", [
        "http://localhost:8888/search?q=x",
        f"http://{ELSEWHERE}\\@localhost:8888/search?q=x",
    ])
    def test_only_the_host_the_client_sends_to_is_exempt(self, url):
        """The exemption holds for the operator's host as the client reads
        the URL: a URL it sends elsewhere gets the full policy."""
        asked = []

        def _resolve(host):
            asked.append(host)
            return ["10.0.0.9"]

        trusted = ("http", "localhost", 8888)
        exempt = egress.check_url(url, resolver=_resolve, trusted_host=trusted)[0] and not asked
        sent = dialed(url)
        assert not exempt or (sent is not None and sent == trusted), (url, sent)

    def test_the_peer_check_exempts_only_the_host_the_client_sends_to(self):
        trusted = ("http", "localhost", 8888)
        egress.confirm_peer(_ConnectedTo("10.0.0.9"), "http://localhost:8888/search?q=x", trusted)
        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.confirm_peer(
                _ConnectedTo("10.0.0.9"), f"http://{ELSEWHERE}\\@localhost:8888/search?q=x", trusted,
            )

    def test_the_exemption_holds_for_the_operators_scheme_only(self):
        """The operator declared a URL, its scheme with it: the same host and
        port over another scheme gets the full policy, in the address check
        and in the peer check."""
        trusted = egress.trusted_host_of("http://localhost:8888/search?q={q}&format=json")
        ok, reason = egress.check_url("https://localhost:8888/search?q=x", resolver=self.LOCAL, trusted_host=trusted)
        assert not ok and "non-public address" in reason
        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.confirm_peer(_ConnectedTo("127.0.0.1"), "https://localhost:8888/search?q=x", trusted)
        ok, reason = egress.check_url("http://localhost:8888/search?q=x", resolver=self.LOCAL, trusted_host=trusted)
        assert ok, reason
        egress.confirm_peer(_ConnectedTo("127.0.0.1"), "http://localhost:8888/search?q=x", trusted)


class _ConnectedTo:
    """A response whose connection is to *address*, as the peer check reads it."""

    def __init__(self, address: str) -> None:
        sock = types.SimpleNamespace(getpeername=lambda: (address, 80))
        self.raw = types.SimpleNamespace(_connection=types.SimpleNamespace(sock=sock))


class _HandedToTheResponse:
    """A response that closes its connection (HTTP/1.0, or ``Connection:
    close``), connected to *address*: http.client hands the socket to the
    response, so urllib3's connection holds none, and the stream the
    response reads from holds it (``fp.raw._sock``, what
    ``socket.makefile`` makes)."""

    def __init__(self, address: str) -> None:
        sock = types.SimpleNamespace(getpeername=lambda: (address, 443))
        stream = types.SimpleNamespace(raw=types.SimpleNamespace(_sock=sock))
        self.raw = types.SimpleNamespace(
            _connection=types.SimpleNamespace(sock=None), _fp=types.SimpleNamespace(fp=stream),
        )


class _NoPeer:
    """A response whose connection holds no socket the peer check can read."""

    def __init__(self) -> None:
        self.raw = types.SimpleNamespace(_connection=types.SimpleNamespace(sock=None))


class TestThePeerCheck:
    """The address a response is connected to is checked once it is
    connected, however the response treats its connection."""

    URL = "https://data.example.gov/x"

    def test_a_response_that_keeps_its_connection_is_checked(self):
        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.confirm_peer(_ConnectedTo("10.0.0.9"), self.URL)
        egress.confirm_peer(_ConnectedTo("93.184.216.34"), self.URL)

    @pytest.mark.parametrize("address", ["10.0.0.9", "169.254.169.254", "127.0.0.1"])
    def test_a_response_that_closes_its_connection_is_checked_too(self, address):
        with pytest.raises(egress.EgressRefused, match="non-public address"):
            egress.confirm_peer(_HandedToTheResponse(address), self.URL)

    def test_a_public_peer_of_a_response_that_closes_its_connection_passes(self):
        egress.confirm_peer(_HandedToTheResponse("93.184.216.34"), self.URL)

    def test_a_response_whose_peer_cannot_be_read_is_refused(self):
        """Refused in words of its own, never "non-public address": the
        checks over a real connection below tell a peer read and refused
        from one never read by that phrase."""
        with pytest.raises(egress.EgressRefused) as refused:
            egress.confirm_peer(_NoPeer(), self.URL)
        assert "non-public address" not in str(refused.value)

    def test_the_operators_own_url_needs_no_peer(self):
        """The one URL the address policy exempts (dev/90 A2) is exempt here too."""
        trusted = egress.trusted_host_of("http://localhost:8888/search")
        egress.confirm_peer(_NoPeer(), "http://localhost:8888/search?q=x", trusted)


#: Each shape of answer a transport reads, by the path that asks for it.
_SHAPES = {
    "kept": "/kept",
    "closed": "/close",
    "chunked": "/chunked",
    "no length": "/no-length",
    "empty": "/empty",
    "no content": "/no-content",
    "redirect": "/redirect",
    "redirect, closed": "/redirect-close",
}
_CLOSES = ("/close", "/no-length", "/redirect-close")


class _Answer(BaseHTTPRequestHandler):
    """A small JSON answer over HTTP/1.1, of the shape its path asks for
    (:data:`_SHAPES`): a 200 whose connection is kept or closed after it,
    sent in chunks, with no length (it ends with the connection) or no body,
    a 204, or a 302 whose connection is kept or closed."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        path = self.path.split("?", 1)[0]
        status = 302 if path.startswith("/redirect") else 204 if path == "/no-content" else 200
        body = b"" if path in ("/empty", "/no-content") else b"{}"
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/kept")
        if status != 204:
            self.send_header("Content-Type", "application/json")
            if path == "/chunked":
                self.send_header("Transfer-Encoding", "chunked")
            elif path != "/no-length":
                self.send_header("Content-Length", str(len(body)))
        if path in _CLOSES:
            self.send_header("Connection", "close")
        self.end_headers()
        if path == "/chunked":
            self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body))
        elif body:
            self.wfile.write(body)

    def log_message(self, *args):
        pass


class _AnswerOverHttp10(_Answer):
    """The same answer over HTTP/1.0, which closes the connection after it."""

    protocol_version = "HTTP/1.0"


class _Loopback(ThreadingHTTPServer):
    """A server on 127.0.0.1 that keeps its handlers' errors out of the
    test's output: a transport that refuses an answer closes the
    connection while the answer is still being sent."""

    def handle_error(self, request, client_address):
        """Nothing to report: the client closed its connection."""


def _serve(*handlers):
    """A :class:`_Loopback` server per handler, each serving on a thread of
    its own; stop them with :func:`_stop`."""
    servers = [_Loopback(("127.0.0.1", 0), handler) for handler in handlers]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return servers


def _stop(servers) -> None:
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def no_proxy(monkeypatch):
    """No proxy between a transport and the loopback servers."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


def _transports():
    """Each transport that sends a request and checks its peer: the agents'
    fetch and download, and the Discovery Catalog's metadata."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    return {
        "fetch": egress._default_request,
        "download": egress._default_stream_request,
        "metadata": transport._metadata_request,
    }


#: Two public addresses, and two private ones, as the stand-in lookups give
#: them.
_A_PUBLIC_ADDRESS = "93.184.216.34"
_ANOTHER_PUBLIC_ADDRESS = "93.184.216.35"
_A_PRIVATE_ADDRESS = "10.0.0.9"
_ANOTHER_PRIVATE_ADDRESS = "192.168.0.9"


class _Network:
    """The name lookups and the dials of a test's connections, stood in for,
    so a real egress session (``egress._session_type``) connects with no
    socket leaving the machine.

    Each lookup of a name :meth:`answer` set gives the next of its answers,
    the last for every lookup after it; an address gives itself; any other
    name goes to the socket guard (``tests/netguard.py``). An IPv6 address
    written with a scope (``fe80::1%7``) is answered with that scope id, as
    a lookup answers it. A dial of an address :meth:`route` names lands on
    a server on 127.0.0.1; any other dial of the test's thread is refused.
    :attr:`lookups` keeps each name looked up, :attr:`dials` each address
    the test's thread dialled, whole (``(address, port)``, and an IPv6
    address's flow info and scope id after them), and :attr:`made` counts
    the sockets it made."""

    def __init__(self, monkeypatch) -> None:
        import socket

        self.lookups: list = []
        self.dials: list = []
        self.made = 0
        self._answers: dict = {}
        self._routes: dict = {}
        self._lock = threading.Lock()
        self._thread = threading.get_ident()
        self._guarded_lookup = socket.getaddrinfo
        guarded_dial, make = socket.socket.connect, socket.socket.__init__

        def _dial(sock, address, *args, **kwargs):
            landing = self._routes.get(tuple(address[:2]))
            if threading.get_ident() == self._thread:
                self.dials.append(tuple(address))
                if landing is None:
                    raise ConnectionRefusedError(f"no dial of {tuple(address)} is routed in this test")
            return guarded_dial(sock, landing or address, *args, **kwargs)

        def _made(sock, *args, **kwargs):
            if threading.get_ident() == self._thread:
                self.made += 1
            make(sock, *args, **kwargs)

        monkeypatch.setattr(socket, "getaddrinfo", self._lookup)
        monkeypatch.setattr(socket.socket, "connect", _dial)
        monkeypatch.setattr(socket.socket, "__init__", _made)

    def answer(self, name: str, *answers) -> None:
        """The lookups of *name* give *answers* in turn: each a list of
        addresses, an error the lookup raises, or a callable that gives
        one of those."""
        self._answers[name] = list(answers)

    def route(self, address: str, port: int, to: int | None = None) -> None:
        """A dial of ``(address, port)`` lands on the server on 127.0.0.1
        at port *to*, *port* itself when None."""
        self._routes[(address, port)] = ("127.0.0.1", port if to is None else to)

    def _lookup(self, host, port, *args, **kwargs):
        try:
            ipaddress.ip_address(host)
            given = [host]
        except ValueError:
            if host not in self._answers:
                return self._guarded_lookup(host, port, *args, **kwargs)
            with self._lock:
                self.lookups.append(host)
                answers = self._answers[host]
                given = answers.pop(0) if len(answers) > 1 else answers[0]
            if callable(given):
                given = given()
            if isinstance(given, BaseException):
                raise given
        return [self._answer_of(address, port or 0) for address in given]

    @staticmethod
    def _answer_of(address: str, port: int) -> tuple:
        """*address* at *port*, as a lookup answers it: an IPv6 address
        written with a scope (``%`` and a number) with that scope id."""
        import socket

        if ":" not in address:
            return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))
        address, _, scope = address.partition("%")
        return (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port, 0, int(scope or 0)))


@pytest.fixture
def network(no_proxy, monkeypatch):
    """The lookups and the dials of the test's connections, stood in for
    (:class:`_Network`), with no proxy between them. The egress session's
    libraries load first, so no socket they make as they load is counted."""
    egress._session_type()
    return _Network(monkeypatch)


def _check_words(url: str, answer) -> tuple[str, str | None]:
    """What the address check says of *url*'s host when its lookup gives
    *answer*, its addresses or an error the lookup raises: the refusal's
    words, and the address it refused, None when the lookup failed
    (``public_addresses``)."""

    def _resolve(host):
        if isinstance(answer, BaseException):
            raise answer
        return answer

    try:
        egress.public_addresses(egress.url_host(url), resolver=_resolve)
    except egress.EgressRefused as refused:
        return str(refused), refused.address
    raise AssertionError(f"the check passes {url} when its lookup gives {answer!r}")


#: The peer check's refusal of a connection whose peer is not public.
_PEER_REFUSED = re.escape(
    "resolves to a non-public address - refused (connected peer differed from the checked address)"
)


class TestThePeerCheckOverARealConnection:
    """Each transport reads the peer of a real connection, for every shape of
    answer: a 200 whose connection is kept or closed after it, over
    HTTP/1.0, sent in chunks, with no length or no body, a 204, and a 302
    whose connection is kept or closed. The host's name gives the
    connection a public address, which the address check passes, and its
    dial lands on 127.0.0.1 (:class:`_Network`), which the address policy
    refuses: so a connection that reached an address other than the one its
    check passed is refused. Each refusal is the peer check's, carrying the
    address it read ("connected peer differed from the checked address"): a
    peer the check could not read is refused in other words, so none of
    these passes on a peer left unread."""

    @pytest.fixture
    def urls(self, network):
        servers = _serve(_Answer, _AnswerOverHttp10)
        one_one, one_oh = (server.server_address[1] for server in servers)
        network.answer("peer.example", [_A_PUBLIC_ADDRESS])
        for port in (one_one, one_oh):
            network.route(_A_PUBLIC_ADDRESS, port)
        yield {
            **{shape: f"http://peer.example:{one_one}{path}" for shape, path in _SHAPES.items()},
            "http/1.0": f"http://peer.example:{one_oh}/one-oh",
        }
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    @pytest.mark.parametrize("answer", [
        "kept", "closed", "http/1.0", "chunked", "no length", "empty", "no content", "redirect", "redirect, closed",
    ])
    def test_each_transport_checks_the_peer_of_each_answer(self, urls, transport, answer):
        with pytest.raises(egress.EgressRefused, match=_PEER_REFUSED) as refused:
            _transports()[transport]("GET", urls[answer])
        assert refused.value.address == "127.0.0.1"


class _Recorded(BaseHTTPRequestHandler):
    """A small JSON 200, or for ``/moved`` a 302 to ``rebind.example`` on the
    server's own port, or for ``/short`` a 200 that says its body is 64
    bytes, sends 2 and closes its connection; each request is kept as
    ``(method, path, Host)`` (``tls_servers.Server``'s ``requests``)."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.server.test_server.requests.append(("GET", self.path, self.headers.get("Host")))
        moved, short = self.path == "/moved", self.path == "/short"
        self.send_response(302 if moved else 200)
        if moved:
            self.send_header("Location", f"http://rebind.example:{self.server.server_address[1]}/next")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "64" if short else "2")
        self.end_headers()
        self.wfile.write(b"{}")
        if short:
            self.close_connection = True

    def log_message(self, *args):
        pass


@pytest.fixture
def start_server():
    """Start servers on 127.0.0.1 that :class:`_Recorded` answers, over TLS
    with the certificates given (``tls_servers.Server``), each closed when
    the test ends."""
    started: list = []

    def start(certs: dict | None = None) -> Server:
        started.append(Server(_Recorded, certs))
        return started[-1]

    yield start
    for server in started:
        server.close()


@pytest.fixture
def authority(tmp_path) -> Authority:
    """A certificate authority made for the test (``tls_servers.Authority``)."""
    return Authority(tmp_path)


def _sent_through(call: str, url: str, **kwargs):
    """*url* asked through the address policy's hop and the real session, as
    *call* asks it: the agents' fetch or download, or the Discovery
    Catalog's metadata (``HttpDiscoveryTransport.get_page``, through
    ``_metadata_request``), which is asked with no other argument."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    if call == "fetch":
        return egress.fetch(url, **kwargs)
    if call == "download":
        return egress.download(url, sink=[].append, max_bytes=1024, **kwargs)
    return transport.HttpDiscoveryTransport().get_page(url, **kwargs)


class TestAConnectionDialsOnlyWhatTheCheckPassed:
    """Each connection an egress session opens, but one to the web search
    provider's origin, looks its host up and dials only an address the
    address check passed (``public_addresses``): through the real session
    (``egress._session_type``), its lookups and dials stood in for
    (:class:`_Network`). A host whose name the check saw public, and whose
    connection's lookup then gives an address the check refuses, or none,
    is refused before anything is dialled, in the check's words, as an
    ``EgressRefused``, never a connection error, and no socket is made, so
    none is left open. Each address a connection dials is dialled as its
    lookup gave it, in the lookup's order, the next when one cannot be
    reached."""

    @pytest.mark.parametrize("call", ["fetch", "download", "metadata"])
    def test_a_name_that_turns_private_at_the_connection_is_never_dialled(self, network, start_server, call):
        """The check's lookup gives a public address, the connection's a
        private one, which a server would answer were it dialled."""
        server = start_server()
        url = f"http://rebind.example:{server.port}/data"
        network.answer("rebind.example", [_A_PUBLIC_ADDRESS], [_A_PRIVATE_ADDRESS])
        network.route(_A_PRIVATE_ADDRESS, server.port)
        made = network.made
        with pytest.raises(egress.EgressRefused) as refused:
            _sent_through(call, url)
        assert type(refused.value) is egress.EgressRefused
        assert (str(refused.value), refused.value.address) == _check_words(url, [_A_PRIVATE_ADDRESS])
        assert network.lookups == ["rebind.example", "rebind.example"]
        assert (network.dials, network.made - made, server.requests) == ([], 0, [])

    @pytest.mark.parametrize("call", ["fetch", "download"])
    def test_a_redirects_next_hop_is_checked_at_its_connection(self, network, start_server, call):
        """The web search provider's origin, dialled unchecked, moves the
        request to another host, whose check's lookup gives a public address
        and whose connection's a private one: the exemption is that
        origin's alone."""
        server = start_server()
        url = f"http://search.internal:{server.port}/moved"
        network.answer("search.internal", [_A_PRIVATE_ADDRESS])
        network.answer("rebind.example", [_A_PUBLIC_ADDRESS], [_ANOTHER_PRIVATE_ADDRESS])
        for address in (_A_PRIVATE_ADDRESS, _ANOTHER_PRIVATE_ADDRESS):
            network.route(address, server.port)
        with pytest.raises(egress.EgressRefused) as refused:
            _sent_through(call, url, trusted_host=egress.trusted_host_of(url))
        moved_to = f"http://rebind.example:{server.port}/next"
        assert (str(refused.value), refused.value.address) == _check_words(moved_to, [_ANOTHER_PRIVATE_ADDRESS])
        assert network.lookups == ["search.internal", "rebind.example", "rebind.example"]
        assert network.dials == [(_A_PRIVATE_ADDRESS, server.port)]
        assert server.requests == [("GET", "/moved", f"search.internal:{server.port}")]

    @pytest.mark.parametrize("answer", ["public first", "private first", "none"])
    def test_a_connection_whose_lookup_gives_a_refused_address_or_none_dials_nothing(self, network, answer):
        import socket

        given = {
            "public first": [_A_PUBLIC_ADDRESS, _A_PRIVATE_ADDRESS],
            "private first": [_A_PRIVATE_ADDRESS, _A_PUBLIC_ADDRESS],
            "none": socket.gaierror(socket.EAI_NONAME, "Name or service not known"),
        }[answer]
        url = "http://rebind.example/data"
        network.answer("rebind.example", [_A_PUBLIC_ADDRESS], given)
        made = network.made
        with pytest.raises(egress.EgressRefused) as refused:
            egress.fetch(url)
        assert (str(refused.value), refused.value.address) == _check_words(url, given)
        assert (network.dials, network.made - made) == ([], 0)

    @pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
    @pytest.mark.parametrize("call", ["fetch", "download", "metadata"])
    def test_a_connection_whose_lookup_cannot_be_made_now_dials_nothing_and_keeps_its_number(
        self, network, call, error,
    ):
        """The check's lookup gives a public address, and the connection's
        meets the error of a lookup this process cannot make now, out of
        open files or memory: refused before anything is dialled, in words
        that say the host could not be looked up now, and carrying the
        number of the error (``not_opened_now``), through each transport."""
        import errno
        import os

        number = getattr(errno, error)
        url = "http://rebind.example/data"
        network.answer("rebind.example", [_A_PUBLIC_ADDRESS], OSError(number, os.strerror(number)))
        made = network.made
        with pytest.raises(egress.EgressRefused) as refused:
            _sent_through(call, url)
        assert str(refused.value) == f"the host could not be looked up now: [Errno {number}] {os.strerror(number)}"
        assert getattr(refused.value, "not_opened_now", None) == number
        assert network.lookups == ["rebind.example", "rebind.example"]
        assert (network.dials, network.made - made) == ([], 0)

    @pytest.mark.parametrize("deadline", [None, 30], ids=["no deadline", "a deadline"])
    def test_a_public_answer_is_dialled_at_that_address_and_port_over_tls_for_the_name(
        self, network, start_server, authority, monkeypatch, deadline,
    ):
        name = "public.example"
        server = start_server({name: authority.issue(name)})
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(authority.certificate))
        network.answer(name, [_A_PUBLIC_ADDRESS])
        network.route(_A_PUBLIC_ADDRESS, server.port)
        with egress.deadline_of(deadline) if deadline else contextlib.nullcontext():
            answer = egress._session_request("GET", f"https://{name}:{server.port}/data", timeout=5)
            try:
                assert (answer.status_code, answer.content) == (200, b"{}")
            finally:
                answer.close()
        assert network.lookups == [name]
        assert network.dials == [(_A_PUBLIC_ADDRESS, server.port)]
        assert server.names == [name]
        assert server.requests == [("GET", "/data", f"{name}:{server.port}")]

    def test_a_certificate_for_another_name_is_refused(self, network, start_server, authority, monkeypatch):
        """TLS verifies the host's name, not the address it dialled."""
        import requests

        name = "public.example"
        server = start_server({name: authority.issue("other.example")})
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(authority.certificate))
        network.answer(name, [_A_PUBLIC_ADDRESS])
        network.route(_A_PUBLIC_ADDRESS, server.port)
        with pytest.raises(requests.exceptions.SSLError):
            egress._session_request("GET", f"https://{name}:{server.port}/data", timeout=5)
        assert network.dials == [(_A_PUBLIC_ADDRESS, server.port)]
        assert (server.names, server.requests) == ([name], [])

    def test_the_next_checked_address_is_dialled_when_one_cannot_be_reached(self, network, start_server):
        """Every address of the lookup is checked, then dialled in its
        order: the first is not reached, and the second answers."""
        server = start_server()
        network.answer("two.example", [_A_PUBLIC_ADDRESS, _ANOTHER_PUBLIC_ADDRESS])
        network.route(_ANOTHER_PUBLIC_ADDRESS, server.port)
        answer = egress._session_request("GET", f"http://two.example:{server.port}/data", timeout=5)
        try:
            assert (answer.status_code, answer.content) == (200, b"{}")
        finally:
            answer.close()
        assert network.lookups == ["two.example"]
        assert network.dials == [(_A_PUBLIC_ADDRESS, server.port), (_ANOTHER_PUBLIC_ADDRESS, server.port)]
        assert server.requests == [("GET", "/data", f"two.example:{server.port}")]

    def test_the_web_search_providers_origin_is_dialled_unchecked(self, network, start_server):
        server = start_server()
        url = f"http://search.internal:{server.port}/search?q=x"
        network.answer("search.internal", [_A_PRIVATE_ADDRESS])
        network.route(_A_PRIVATE_ADDRESS, server.port)
        result = egress.fetch(url, trusted_host=egress.trusted_host_of(url))
        assert (result.status, result.body) == (200, "{}")
        assert network.lookups == ["search.internal"]
        assert network.dials == [(_A_PRIVATE_ADDRESS, server.port)]
        assert server.requests == [("GET", "/search?q=x", f"search.internal:{server.port}")]

    def test_the_providers_link_local_address_is_dialled_with_its_scope(self, network):
        """The web search provider's origin, whose lookup is dialled
        unchecked, can give a link-local IPv6 address, which only the
        interface its scope id names reaches: it is dialled with that scope
        id, which the address's text alone loses."""
        import requests

        url = "http://search.internal:8888/search?q=x"
        network.answer("search.internal", ["fe80::1%7"])
        with pytest.raises(requests.exceptions.ConnectionError):
            egress.fetch(url, trusted_host=egress.trusted_host_of(url))
        assert network.lookups == ["search.internal"]
        assert network.dials == [("fe80::1", 8888, 0, 7)]

    @pytest.mark.parametrize("other", ["port", "scheme", "none"])
    def test_any_other_url_is_checked_at_its_connection(self, network, start_server, other):
        """``send`` reads the web search provider's origin as the check
        does: the same host on another port or over another scheme, or no
        such origin at all, is checked."""
        server = start_server()
        url = f"http://search.internal:{server.port}/search?q=x"
        trusted = {
            "port": ("http", "search.internal", server.port + 1),
            "scheme": ("https", "search.internal", server.port),
            "none": None,
        }[other]
        network.answer("search.internal", [_A_PRIVATE_ADDRESS])
        network.route(_A_PRIVATE_ADDRESS, server.port)
        deadline = egress.Deadline(30)
        try:
            with pytest.raises(egress.EgressRefused) as refused:
                egress.send("GET", url, deadline=deadline, trusted_host=trusted, timeout=5)
        finally:
            deadline.stop()
        assert (str(refused.value), refused.value.address) == _check_words(url, [_A_PRIVATE_ADDRESS])
        assert (network.dials, server.requests) == ([], [])

    def test_a_connection_with_no_deadline_is_checked_too(self, network):
        """Outside ``send``, with no deadline and no provider's origin, the
        real session itself refuses, with an ``EgressRefused``."""
        url = "http://rebind.example/data"
        network.answer("rebind.example", [_A_PRIVATE_ADDRESS])
        assert egress._DEADLINE.get() is None
        made = network.made
        with pytest.raises(egress.EgressRefused) as refused:
            egress._session_request("GET", url, timeout=5)
        assert type(refused.value) is egress.EgressRefused
        assert (str(refused.value), refused.value.address) == _check_words(url, [_A_PRIVATE_ADDRESS])
        assert (network.lookups, network.dials, network.made - made) == (["rebind.example"], [], 0)

    def test_a_checked_connections_lookup_that_does_not_answer_ends_by_the_deadline(self, network, monkeypatch):
        monkeypatch.setattr(egress, "DEADLINE_S", 1.5)
        network.answer("slow.example", [_A_PUBLIC_ADDRESS], lambda: time.sleep(6) or [_A_PUBLIC_ADDRESS])
        started = time.monotonic()
        with pytest.raises(egress.EgressDeadlinePassed):
            egress.fetch("http://slow.example/data")
        assert time.monotonic() - started < 1.5 + 3
        assert network.dials == []

    def test_through_a_proxy_the_environment_names_the_proxy_is_dialled_and_looks_the_host_up(
        self, network, start_server, monkeypatch,
    ):
        """The connection dials the proxy, at an address the check passed,
        and never looks the URL's host up: the proxy does."""
        proxy = start_server()
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")
        network.answer("proxy.example", [_A_PUBLIC_ADDRESS])
        network.route(_A_PUBLIC_ADDRESS, 3128, proxy.port)
        answer = egress._session_request("GET", "http://target.example/data", timeout=5)
        try:
            assert answer.status_code == 200
        finally:
            answer.close()
        assert network.lookups == ["proxy.example"]
        assert network.dials == [(_A_PUBLIC_ADDRESS, 3128)]
        assert proxy.requests == [("GET", "http://target.example/data", "target.example")]

    @pytest.mark.parametrize("scheme", ["http", "https"])
    def test_a_proxy_whose_name_gives_a_private_address_is_never_dialled(self, network, monkeypatch, scheme):
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv(f"{scheme.upper()}_PROXY", "http://proxy.example:3128")
        network.answer("proxy.example", [_A_PRIVATE_ADDRESS])
        made = network.made
        with pytest.raises(egress.EgressRefused) as refused:
            egress._session_request("GET", f"{scheme}://target.example/data", timeout=5)
        assert (str(refused.value), refused.value.address) == _check_words("http://proxy.example:3128", [_A_PRIVATE_ADDRESS])
        assert (network.lookups, network.dials, network.made - made) == (["proxy.example"], [], 0)


#: The refusal of an earlier request, which a caller handles as it sends the
#: next one.
_EARLIER_REFUSAL = "host 'earlier.example' resolves to a non-public address - refused"


class TestARefusalIsFoundWhereverItIsWrapped:
    """What a request raised is its refusal when one is in its chain
    (``egress._refusal_of``, through ``egress._in_chain``): the error, then
    the exception each was raised from, or else the one it was raised
    during, or else one it carries among its arguments, as requests and
    urllib3 wrap an error. A connection error that holds none is no
    refusal. Nor is what the caller was handling as the request began,
    given as such, which what the request raises is chained to last of
    all: the walk passes over a link to it for the next link, and finds a
    refusal of the request's own beside it."""

    @pytest.fixture
    def deadline(self):
        deadline = egress.Deadline(30)
        yield deadline
        deadline.stop()

    @pytest.mark.parametrize("wrapped", ["raised from", "raised during", "carried"])
    def test_a_wrapped_refusal_is_the_refusal(self, deadline, wrapped):
        import requests

        refusal = egress.EgressRefused("host 'rebind.example' resolves to a non-public address - refused")
        if wrapped == "carried":
            raised = requests.exceptions.ConnectionError(refusal)
        else:
            try:
                try:
                    raise refusal
                except egress.EgressRefused as reason:
                    if wrapped == "raised from":
                        raise requests.exceptions.ConnectionError("the connection failed") from reason
                    raise requests.exceptions.ConnectionError("the connection failed")
            except requests.exceptions.ConnectionError as caught:
                raised = caught
        assert egress._refusal_of(raised, deadline) is refusal

    def test_a_connection_error_that_holds_no_refusal_is_none(self, deadline):
        import requests

        assert egress._refusal_of(requests.exceptions.ConnectionError("the connection failed"), deadline) is None

    @pytest.mark.parametrize("handled", ["a refusal", "an over-long line"])
    def test_what_the_caller_was_handling_is_no_refusal_of_the_request(self, deadline, handled):
        """A connection error raised while the caller handles an exception
        is chained to that exception: given as what the caller was handling,
        neither a refusal in it nor a line longer than 64 KiB is the
        request's refusal."""
        import http.client

        import requests

        earlier = (
            egress.EgressRefused(_EARLIER_REFUSAL) if handled == "a refusal"
            else requests.exceptions.ConnectionError(http.client.LineTooLong("chunk size"))
        )
        try:
            raise earlier
        except (egress.EgressRefused, requests.exceptions.ConnectionError):
            try:
                raise requests.exceptions.ConnectionError("the connection failed")
            except requests.exceptions.ConnectionError as caught:
                raised = caught
        assert raised.__context__ is earlier
        assert egress._refusal_of(raised, deadline, earlier) is None

    @pytest.mark.parametrize("wrapped", ["raised from", "raised during", "carried"])
    def test_the_requests_own_refusal_is_found_beside_what_the_caller_was_handling(self, deadline, wrapped):
        """A connection error raised while the caller handles an earlier
        refusal, from the request's own refusal, while it was handled, or
        carrying it: that own refusal is the refusal. The error that carries
        it is chained to the earlier refusal, which the walk passes over to
        the refusal it carries."""
        import requests

        earlier = egress.EgressRefused(_EARLIER_REFUSAL)
        refusal = egress.EgressRefused("host 'rebind.example' resolves to a non-public address - refused")
        try:
            raise earlier
        except egress.EgressRefused:
            try:
                if wrapped == "carried":
                    raise requests.exceptions.ConnectionError(refusal)
                try:
                    raise refusal
                except egress.EgressRefused as reason:
                    if wrapped == "raised from":
                        raise requests.exceptions.ConnectionError("the connection failed") from reason
                    raise requests.exceptions.ConnectionError("the connection failed")
            except requests.exceptions.ConnectionError as caught:
                raised = caught
        if wrapped == "carried":
            assert raised.__context__ is earlier
        assert egress._refusal_of(raised, deadline, earlier) is refusal


def _while_handling(earlier, handling: str, call):
    """What *call* raises, None when it raises nothing, called while
    *earlier*, a refusal, is being handled: in an ``except`` of it, in a
    ``finally`` it passes through, which it leaves as it came, or in an
    ``except`` of an error raised from it."""
    raised: list = [None]

    def _call() -> None:
        try:
            call()
        except Exception as exc:  # noqa: BLE001 - the test reads whatever the call raises
            raised[0] = exc

    if handling == "except":
        try:
            raise earlier
        except egress.EgressRefused:
            _call()
    elif handling == "finally":
        # The refusal that leaves the ``finally``, which must be the one that
        # passed through it.
        left: list = []
        try:
            try:
                raise earlier
            finally:
                _call()
        except egress.EgressRefused as passed:
            left.append(passed)
        assert len(left) == 1 and left[0] is earlier, left
    else:
        try:
            try:
                raise earlier
            except egress.EgressRefused as reason:
                raise RuntimeError("a provider's own failure") from reason
        except RuntimeError:
            _call()
    return raised[0]


class TestARequestFailsAsItselfWhileItsCallerHandlesARefusal:
    """A request sent, or a body read, while its caller handles a refusal of
    an earlier request, fails as it fails anywhere: with its network error,
    the one main raises, never with that refusal. What it raises is chained
    to what the caller is handling, last of all, and the walk of what it
    raised (``egress._refusal_of``) passes over that. Through the real
    session (:class:`_Network`)."""

    @pytest.mark.parametrize("handling", ["except", "finally", "except of an error raised from it"])
    def test_a_connection_that_fails_raises_its_own_error(self, network, handling):
        """The host's lookup gives a public address, whose dial is refused."""
        import requests

        network.answer("down.example", [_A_PUBLIC_ADDRESS])
        earlier = egress.EgressRefused(_EARLIER_REFUSAL)
        raised = _while_handling(earlier, handling, lambda: egress.fetch("http://down.example/data"))
        assert type(raised) is requests.exceptions.ConnectionError, repr(raised)
        assert raised is not earlier
        assert network.dials == [(_A_PUBLIC_ADDRESS, 80)]

    @pytest.mark.parametrize("call", ["fetch", "download"])
    @pytest.mark.parametrize("handling", ["except", "finally", "except of an error raised from it"])
    def test_a_body_whose_read_fails_raises_its_own_error(self, network, start_server, handling, call):
        """The web search provider's origin answers a 200 whose body ends
        before the length it says, so its read fails, in a fetch's body and
        in a download's stream alike."""
        from urllib3.exceptions import ProtocolError

        server = start_server()
        url = f"http://search.internal:{server.port}/short"
        network.answer("search.internal", [_A_PRIVATE_ADDRESS])
        network.route(_A_PRIVATE_ADDRESS, server.port)
        earlier = egress.EgressRefused(_EARLIER_REFUSAL)
        raised = _while_handling(
            earlier, handling, lambda: _sent_through(call, url, trusted_host=egress.trusted_host_of(url)),
        )
        assert type(raised) is ProtocolError, repr(raised)
        assert server.requests == [("GET", "/short", f"search.internal:{server.port}")]


class _HeldRedirect(BaseHTTPRequestHandler):
    """A 302 whose ``Content-Length`` is far past every transport's bound:
    it sends a little more than the largest bound, then holds the rest back
    until the test ends. A transport that read further than its bound would
    wait for bytes that never come, and end on its read timeout."""

    protocol_version = "HTTP/1.1"
    #: What the answer says its body is, and what it sends of it.
    DECLARED = 64 * 1024 * 1024
    SENT = 2 * 1024 * 1024

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.send_response(302)
        self.send_header("Location", "/next")
        self.send_header("Content-Length", str(self.DECLARED))
        self.end_headers()
        chunk = b"x" * (64 * 1024)
        try:
            for _ in range(self.SENT // len(chunk)):
                self.wfile.write(chunk)
        except OSError:
            return  # the transport closed the connection: what it should do
        self.server.held.wait(30)
        self.close_connection = True

    def log_message(self, *args):
        pass


class TestARedirectIsReadNoFurtherThanTheBound:
    """A transport reads a redirect's body no further than its own byte
    bound, as it reads any other answer: the 256 KiB of a fetch, the 1 MiB of
    the Discovery Catalog's metadata, and none at all for a download, which
    only follows the redirect. The answer comes from the operator's own URL
    (dev/90 A2), which the address policy exempts, so the transports read
    it."""

    @pytest.fixture
    def held(self, no_proxy, monkeypatch):
        from utk_curio.backend.app.discovery.infrastructure import transport

        # A transport that read past its bound waits this long, then fails.
        monkeypatch.setattr(egress, "TIMEOUT_S", 5)
        monkeypatch.setattr(transport, "METADATA_TIMEOUT_S", 5)
        servers = _serve(_HeldRedirect)
        servers[0].held = threading.Event()
        yield f"http://127.0.0.1:{servers[0].server_address[1]}/moved"
        servers[0].held.set()
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    def test_each_transport_reads_a_redirect_no_further_than_its_bound(self, held, transport):
        from utk_curio.backend.app.discovery.infrastructure.transport import MAX_METADATA_BYTES

        trusted = egress.trusted_host_of(held)
        if transport == "download":
            answer = egress._default_stream_request("GET", held, trusted_host=trusted, timeout_s=5)
            answer[3].close()
            assert (answer[0], answer[2]) == (302, "/next")
        else:
            answer = _transports()[transport]("GET", held, trusted_host=trusted)
            bound = egress.MAX_BODY_BYTES if transport == "fetch" else MAX_METADATA_BYTES
            assert (answer[0], answer[3]) == (302, "/next")
            assert len(answer[2]) <= bound + 1


def _answered(transport: str, url: str):
    """What *transport* answers *url*, the operator's own URL (dev/90 A2),
    which the address policy exempts: its body is read to its end or to the
    transport's bound, and a download's stream is closed. A download waits
    :data:`egress.DOWNLOAD_TIMEOUT_S` for each read, as it is when called."""
    trusted = egress.trusted_host_of(url)
    if transport == "download":
        answer = egress._default_stream_request("GET", url, trusted_host=trusted, timeout_s=egress.DOWNLOAD_TIMEOUT_S)
        try:
            return answer[0], answer[1], b"".join(answer[3])
        finally:
            answer[3].close()
    return _transports()[transport]("GET", url, trusted_host=trusted)


class _EndlessChunkSize(BaseHTTPRequestHandler):
    """A chunked 200 whose first chunk-size line never ends: hex digits and
    no line break. It sends twice the 64 KiB http.client reads of a line,
    then holds the rest back until the test ends, as :class:`_HeldRedirect`
    holds its body: a transport that read the line past that bound would
    wait for bytes that never come, and end on its read timeout."""

    protocol_version = "HTTP/1.1"
    SENT = 2 * 64 * 1024

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            self.wfile.write(b"f" * self.SENT)
        except OSError:
            return  # the transport closed the connection: what it should do
        self.server.held.wait(30)
        self.close_connection = True

    def log_message(self, *args):
        pass


class TestAChunkSizeLineIsReadNoFurtherThanItsBound:
    """Each transport reads an answer's body through http.client's reader,
    which ends a line at 64 KiB. An answer whose chunk-size line never ends
    is refused at once, in Curio's words, well before the read timeout a
    transport that read on would wait for."""

    @pytest.fixture
    def endless(self, no_proxy, monkeypatch):
        from utk_curio.backend.app.discovery.infrastructure import transport

        # A transport that read past the bound waits this long, then fails.
        monkeypatch.setattr(egress, "TIMEOUT_S", 5)
        monkeypatch.setattr(transport, "METADATA_TIMEOUT_S", 5)
        monkeypatch.setattr(egress, "DOWNLOAD_TIMEOUT_S", 5)
        servers = _serve(_EndlessChunkSize)
        servers[0].held = threading.Event()
        yield f"http://127.0.0.1:{servers[0].server_address[1]}/endless"
        servers[0].held.set()
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    def test_an_endless_chunk_size_line_is_refused_at_once(self, endless, transport):
        started = time.monotonic()
        with pytest.raises(egress.EgressRefused, match="a line longer than 64 KiB"):
            _answered(transport, endless)
        assert time.monotonic() - started < 4, "the transport read the line past its bound"


class _RecordsAuthorization(BaseHTTPRequestHandler):
    """A JSON 200 that keeps the ``Authorization`` header each request came
    with, None for a request with none, and its ``Accept-Encoding``."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.server.seen.append(self.headers.get("Authorization"))
        self.server.codings.append(self.headers.get("Accept-Encoding"))
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestNoCredentialOfTheEnvironmentIsSent:
    """requests reads ``.netrc``, or the file ``NETRC`` names, for a request
    that names no credential of its own. No transport sends an entry of it:
    neither its ``default`` entry, which names every host, nor the entry of
    the host asked. The credentials a request's own URL names still go."""

    @pytest.fixture
    def server(self, no_proxy):
        servers = _serve(_RecordsAuthorization)
        servers[0].seen = []
        servers[0].codings = []
        yield servers[0]
        _stop(servers)

    @pytest.mark.parametrize("transport, asked", [("fetch", "gzip"), ("download", "identity"), ("metadata", "identity")])
    def test_each_transport_asks_only_for_the_coding_it_reads(self, server, transport, asked):
        """A fetch reads one gzip layer; a download and Discovery's metadata
        ask for the body as it is."""
        _answered(transport, f"http://127.0.0.1:{server.server_address[1]}/data")
        assert server.codings == [asked]

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    @pytest.mark.parametrize("entry", ["default", "machine 127.0.0.1"])
    def test_no_netrc_entry_is_sent(self, server, tmp_path, monkeypatch, transport, entry):
        netrc = tmp_path / "netrc"
        netrc.write_text(f"{entry} login curio password fake-netrc-password\n", encoding="utf-8")
        monkeypatch.setenv("NETRC", str(netrc))
        _answered(transport, f"http://127.0.0.1:{server.server_address[1]}/data")
        assert server.seen == [None]

    def test_the_credentials_a_url_names_still_go(self, server):
        _answered("fetch", f"http://fake-user:fake-pass@127.0.0.1:{server.server_address[1]}/data")
        assert server.seen == ["Basic " + base64.b64encode(b"fake-user:fake-pass").decode("ascii")]


class _Drip(BaseHTTPRequestHandler):
    """An answer that sends a byte every :data:`EVERY` seconds, each well
    inside every read timeout: in its headers (path ``/headers``) or in its
    body (``/body``), for :data:`DRIP_FOR` seconds, then closes the
    connection; or a redirect to itself whose headers take :data:`HOP_FOR`
    seconds each time (``/hop``)."""

    protocol_version = "HTTP/1.1"
    EVERY = 0.05
    DRIP_FOR = 8
    HOP_FOR = 0.9

    def _drip(self, seconds: float) -> bool:
        ends = time.monotonic() + seconds
        try:
            while time.monotonic() < ends:
                self.wfile.write(b"a")
                time.sleep(self.EVERY)
        except OSError:
            return False  # the transport closed the connection
        return True

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.close_connection = True
        try:
            if self.path == "/hop":
                self.wfile.write(b"HTTP/1.1 302 Found\r\nX-Drip: ")
                if self._drip(self.HOP_FOR):
                    self.wfile.write(b"\r\nLocation: /hop\r\nContent-Length: 0\r\n\r\n")
            elif self.path == "/headers":
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Drip: ")
                self._drip(self.DRIP_FOR)
            else:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 1048576\r\n\r\n")
                self._drip(self.DRIP_FOR)
        except OSError:
            return

    def log_message(self, *args):
        pass


class TestEveryRequestEndsByItsDeadline:
    """A server that sends a byte now and then, each inside the read
    timeout, keeps no request open past its deadline: every hop and the
    body's read together. Each transport ends at the deadline whether the
    headers or the body drip, refused in Curio's words, and a redirect
    chain whose hops each take less than the deadline ends at it too."""

    DEADLINE = 1.5

    @pytest.fixture
    def drip(self, no_proxy, monkeypatch):
        monkeypatch.setattr(egress, "DEADLINE_S", self.DEADLINE)
        monkeypatch.setattr(egress, "DOWNLOAD_DEADLINE_S", self.DEADLINE)
        servers = _serve(_Drip)
        yield f"http://127.0.0.1:{servers[0].server_address[1]}"
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    @pytest.mark.parametrize("where", ["headers", "body"])
    def test_a_dripping_answer_ends_by_the_deadline(self, drip, transport, where):
        started = time.monotonic()
        with pytest.raises(egress.EgressRefused, match="deadline"):
            _answered(transport, f"{drip}/{where}")
        assert time.monotonic() - started < self.DEADLINE + 3

    @pytest.mark.parametrize("call", ["fetch", "download"])
    def test_the_deadline_covers_every_hop(self, drip, call):
        url = f"{drip}/hop"
        trusted = egress.trusted_host_of(url)
        started = time.monotonic()
        with pytest.raises(egress.EgressRefused, match="deadline"):
            if call == "fetch":
                egress.fetch(url, trusted_host=trusted)
            else:
                egress.download(url, sink=lambda chunk: None, max_bytes=1024, trusted_host=trusted)
        assert time.monotonic() - started < self.DEADLINE + 3


#: Addresses no connection to which is ever answered (TEST-NET-3).
_SILENT = [f"203.0.113.{n}" for n in range(1, 7)]


class TestTheDeadlineCoversTheConnection:
    """A request ends by its deadline before its connection is made too: when
    its host's name gives many addresses and none of them answers, and when
    a lookup of its name does not answer. No socket leaves the process: the
    lookup and the dial are stood in for."""

    DEADLINE = 1.5
    URL = "http://slow.example/data"

    @pytest.fixture
    def silent(self, monkeypatch):
        import socket

        from utk_curio.backend.app.discovery.infrastructure import transport

        monkeypatch.setattr(egress, "DEADLINE_S", self.DEADLINE)
        monkeypatch.setattr(egress, "DOWNLOAD_DEADLINE_S", self.DEADLINE)
        for module, name in ((egress, "TIMEOUT_S"), (egress, "DOWNLOAD_TIMEOUT_S"), (transport, "METADATA_TIMEOUT_S")):
            monkeypatch.setattr(module, name, 1)

        def _lookup(host, port, *args, **kwargs):
            addresses = [host] if host[0].isdigit() else _SILENT
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in addresses]

        def _never_answered(sock, address):
            time.sleep(sock.gettimeout() or 0)
            raise TimeoutError("timed out")

        monkeypatch.setattr(socket, "getaddrinfo", _lookup)
        monkeypatch.setattr(socket.socket, "connect", _never_answered)
        return monkeypatch

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    def test_many_addresses_that_never_answer_end_by_the_deadline(self, silent, transport):
        started = time.monotonic()
        with pytest.raises(egress.EgressRefused, match="deadline"):
            _answered(transport, self.URL)
        assert time.monotonic() - started < self.DEADLINE + 3

    @pytest.mark.parametrize("lookup", ["policy", "connection"])
    def test_a_lookup_that_does_not_answer_ends_by_the_deadline(self, silent, lookup):
        import socket

        def _slow(host, *args, **kwargs):
            time.sleep(6)
            return ["93.184.216.34"] if lookup == "policy" else []

        started = time.monotonic()
        with pytest.raises(egress.EgressRefused, match="deadline"):
            if lookup == "policy":
                egress.fetch(self.URL, resolver=_slow)
            else:
                silent.setattr(socket, "getaddrinfo", _slow)
                _answered("fetch", self.URL)
        assert time.monotonic() - started < self.DEADLINE + 3


@functools.cache
def _gzip_of_zeros(size: int) -> bytes:
    """A gzip stream of *size* zero bytes, made a MiB at a time."""
    packer = zlib.compressobj(9, zlib.DEFLATED, 31)
    block = bytes(1024 * 1024)
    return b"".join([packer.compress(block) for _ in range(size // len(block))] + [packer.flush()])


#: The ``Content-Encoding`` lines of the answers, coded otherwise than as one
#: gzip layer, that urllib3 would decode in more than one layer or as
#: deflate (:func:`_coded`).
_LAYERED = {
    "/identity-gzip": ["identity, gzip"],
    "/gzip-identity": ["gzip, identity"],
    "/gzip-comma": ["gzip,"],
    "/comma-gzip": [", gzip"],
    "/x-gzip-identity": ["x-gzip, identity"],
    "/two-lines": ["gzip", "identity"],
}


@functools.cache
def _coded(path: str) -> tuple[list[str], bytes]:
    """The ``Content-Encoding`` lines and the body of each coded answer
    :class:`_Compressed` sends, by its path:
    - one gzip layer that expands to :data:`_Compressed.EXPANDED` bytes;
    - three gzip layers;
    - a deflate stream of empty blocks, which decodes to nothing however
      long it is;
    - a coding no transport asks for;
    - the codings of :data:`_LAYERED`;
    - ``/as-is/<word>``: a word urllib3 decodes nothing for, over a body as
      it is."""
    import gzip

    if path == "/gzip3":
        return ["gzip, gzip, gzip"], gzip.compress(gzip.compress(_gzip_of_zeros(16 * 1024 * 1024)))
    if path == "/deflate":
        empty = bytes([0x78, 0x9C]) + bytes([0, 0, 0, 0xFF, 0xFF]) * 13000 + bytes([3, 0])
        return ["deflate"], empty + zlib.adler32(b"").to_bytes(4, "big")
    if path == "/br":
        return ["br"], b"no brotli stream"
    if path in _LAYERED:
        return _LAYERED[path], gzip.compress(b'{"ok": true}')
    if path.startswith("/as-is/"):
        return [path.removeprefix("/as-is/")], b'{"ok": true}'
    return ["gzip"], _gzip_of_zeros(_Compressed.EXPANDED)


class _Compressed(BaseHTTPRequestHandler):
    """A coded answer, as :func:`_coded` makes it for the path asked."""

    protocol_version = "HTTP/1.1"
    EXPANDED = 64 * 1024 * 1024

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        codings, body = _coded(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        for coding in codings:
            self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            return  # the transport closed the connection at its bound

    def log_message(self, *args):
        pass


class TestACompressedAnswerIsDecodedNoFurtherThanTheBound:
    """A small gzip answer that expands far past a transport's bound is cut
    at the bound, and decoded no further than it: urllib3 2.6 decodes no
    more than a read asks, where an older one decoded every byte it read at
    once, and the backend asks for 2.6 or later."""

    @pytest.fixture
    def server(self, no_proxy):
        _gzip_of_zeros(_Compressed.EXPANDED)
        servers = _serve(_Compressed)
        yield f"http://127.0.0.1:{servers[0].server_address[1]}"
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    def test_a_small_gzip_answer_is_cut_at_the_bound(self, server, transport):
        from utk_curio.backend.app.discovery.infrastructure.transport import MAX_METADATA_BYTES

        compressed = f"{server}/compressed"
        trusted = egress.trusted_host_of(compressed)
        tracemalloc.start()
        try:
            if transport == "download":
                written = []
                with pytest.raises(egress.EgressTooLarge):
                    egress.download(compressed, sink=lambda chunk: written.append(len(chunk)),
                                    max_bytes=egress.MAX_BODY_BYTES, trusted_host=trusted)
                read, bound = sum(written), egress.MAX_BODY_BYTES
            else:
                read = len(_transports()[transport]("GET", compressed, trusted_host=trusted)[2])
                bound = (egress.MAX_BODY_BYTES if transport == "fetch" else MAX_METADATA_BYTES) + 1
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert read <= bound
        assert peak < 16 * 1024 * 1024, f"decoding took {peak} bytes at its peak: it went past the bound"

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    @pytest.mark.parametrize("path", ["/gzip3", "/deflate", "/br", *_LAYERED])
    def test_an_answer_coded_otherwise_than_one_gzip_layer_is_refused(self, server, transport, path):
        """Several layers, however written (a word urllib3 decodes nothing
        for among them, an empty one, or two header lines), deflate, or a
        coding no transport asks for: refused before any of the body is
        read, in Curio's words."""
        with pytest.raises(egress.EgressRefused, match="is coded as"):
            _answered(transport, f"{server}{path}")

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    @pytest.mark.parametrize("word", ["identity", "utf-8", "binary", "aws-chunked"])
    def test_an_answer_coded_as_a_word_urllib3_decodes_nothing_for_is_read_as_it_is(self, server, transport, word):
        """A server's mislabelled coding, one word urllib3 decodes nothing
        for: the body is read as it came."""
        assert _answered(transport, f"{server}/as-is/{word}")[2] == b'{"ok": true}'

    def test_the_backend_asks_for_a_urllib3_that_decodes_no_further_than_a_read(self):
        """Both lists of the backend's libraries ask for urllib3 2.6 or later."""
        root = Path(__file__).resolve().parents[4]
        for name in ("requirements.txt", "pyproject.toml"):
            floors = re.findall(r"urllib3\s*>=\s*(\d+)\.(\d+)", (root / name).read_text(encoding="utf-8"))
            assert floors and (int(floors[0][0]), int(floors[0][1])) >= (2, 6), f"{name} asks for no urllib3 2.6"


# ---------------------------------------------------------------------------
# The gaps the merge review found
# ---------------------------------------------------------------------------


class TestAddressPolicyIsAnAllowlist:
    """``is_global`` rather than a denylist of the ranges we remembered."""

    def test_carrier_grade_nat_space_is_refused(self):
        # RFC 6598 100.64.0.0/10 is not private, loopback, link-local,
        # reserved, multicast or unspecified, so the old six-predicate
        # denylist let it through. It is routable internal space on any
        # CGNAT or cloud-NAT deployment.
        ok, reason = egress.check_url(
            "https://cgnat.example", resolver=lambda h: ["100.64.1.1"]
        )
        assert not ok
        assert "non-public" in reason

    @pytest.mark.parametrize(
        "address",
        [
            "127.0.0.1",
            "10.0.0.1",
            "192.168.1.1",
            "169.254.169.254",   # cloud metadata
            "::1",
            "fc00::1",
            "::ffff:169.254.169.254",  # IPv4-mapped metadata address
            "::ffff:127.0.0.1",
        ],
    )
    def test_the_classic_internal_addresses_stay_refused(self, address):
        ok, _reason = egress.check_url(
            "https://host.example", resolver=lambda h: [address]
        )
        assert not ok

    def test_a_public_address_is_still_allowed(self):
        ok, reason = egress.check_url(
            "https://ok.example", resolver=lambda h: ["93.184.216.34"]
        )
        assert ok, reason

    @pytest.mark.parametrize(
        "address",
        [
            "64:ff9b::7f00:1",       # 127.0.0.1 inside
            "64:ff9b::a00:5",        # 10.0.0.5 inside
            "64:ff9b::c0a8:101",     # 192.168.1.1 inside
            "64:ff9b::6440:101",     # 100.64.1.1 inside
            "64:ff9b:1::a00:5",      # the local-use NAT64 block, 10.0.0.5 inside
            "::7f00:1",              # 127.0.0.1 inside
            "::a00:5",               # 10.0.0.5 inside
            "::a9fe:101",            # 169.254.1.1 inside
            "::ffff:0:7f00:1",       # IPv4-translated, 127.0.0.1 inside
            "::ffff:0:a00:5",        # IPv4-translated, 10.0.0.5 inside
            "::ffff:0:a9fe:a9fe",    # IPv4-translated, 169.254.169.254 inside
        ],
    )
    def test_an_ipv4_address_inside_an_ipv6_one_is_read_as_that_ipv4_address(self, address):
        # NAT64 (64:ff9b::/96, 64:ff9b:1::/48), IPv4-compatible (::/96) and
        # IPv4-translated (::ffff:0:0:0/96) addresses carry an IPv4 address
        # in their last 32 bits, which the check reads as well.
        ok, reason = egress.check_url("https://host.example", resolver=lambda h: [address])
        assert not ok
        assert "non-public" in reason
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=lambda h: [address])
        assert refused.value.address == address

    def test_a_nat64_address_of_a_public_ipv4_address_is_allowed(self):
        ok, reason = egress.check_url("https://nat64.example", resolver=lambda h: ["64:ff9b::5db8:d822"])
        assert ok, reason

    def test_an_ipv4_translated_address_of_a_public_ipv4_address_is_allowed(self):
        ok, reason = egress.check_url("https://siit.example", resolver=lambda h: ["::ffff:0:5db8:d822"])
        assert ok, reason

    @pytest.mark.parametrize(
        "address",
        [
            "224.0.0.1",             # every host on the link
            "239.255.255.250",       # SSDP
            "ff02::1",               # every node on the link
            "ff0e::1",               # a group of global scope
            "::ffff:224.0.0.1",      # IPv4-mapped, 224.0.0.1
            "64:ff9b::e000:1",       # NAT64, 224.0.0.1 inside
            "::e000:1",              # IPv4-compatible, 224.0.0.1 inside
            "::ffff:0:e000:1",       # IPv4-translated, 224.0.0.1 inside
            "fec0::1",               # IPv6 site-local
            "feff::1",               # the last block of fec0::/10
        ],
    )
    def test_multicast_and_ipv6_site_local_addresses_are_refused(self, address):
        # ``is_global`` passes both kinds, so the check refuses them itself.
        ok, reason = egress.check_url("https://host.example", resolver=lambda h: [address])
        assert not ok
        assert "non-public" in reason
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=lambda h: [address])
        assert refused.value.address == address


#: The logger of the address check, whose line names what it refused.
_POLICY_LOG = "utk_curio.backend.app.common.egress_policy"


class TestARefusalOfAnAddressGivesTheHostAndTheReason:
    """The address check's refusal of an address it read gives whoever asked
    the host and the policy's reason, in words that hold no address but the
    host's own text. The address rides on the refusal (``host``,
    ``address``), and one line of the server's log names the host and the
    address."""

    @pytest.mark.parametrize(("address", "inside"), [
        pytest.param("10.0.0.5", None, id="private"),
        pytest.param("127.0.0.1", None, id="loopback"),
        pytest.param("169.254.169.254", None, id="link-local"),
        pytest.param("100.64.1.1", None, id="carrier-grade NAT"),
        pytest.param("::ffff:169.254.169.254", "169.254.169.254", id="IPv4-mapped"),
        pytest.param("64:ff9b::a00:5", "10.0.0.5", id="NAT64"),
        pytest.param("::7f00:1", "127.0.0.1", id="IPv4-compatible"),
        pytest.param("::ffff:0:a9fe:a9fe", "169.254.169.254", id="IPv4-translated"),
        pytest.param("224.0.0.1", None, id="multicast"),
        pytest.param("fec0::1", None, id="site-local"),
        pytest.param("fe80::1%7", "fe80::1", id="scoped link-local"),
    ])
    def test_each_refused_address_is_refused_in_words_that_name_the_host_and_the_reason(self, address, inside):
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=lambda host: [address])
        words = str(refused.value)
        assert address not in words and (inside is None or inside not in words), words
        assert "'host.example'" in words and "non-public address" in words, words
        assert (refused.value.host, refused.value.address) == ("host.example", address)
        ok, reason = egress.check_url("https://host.example/x", resolver=lambda host: [address])
        assert (ok, reason) == (False, words)

    def test_the_peer_checks_refusal_carries_the_peer_it_read(self):
        with pytest.raises(egress.EgressRefused) as refused:
            egress.confirm_peer(_ConnectedTo("10.0.0.9"), "https://data.example.gov/x")
        words = str(refused.value)
        assert "10.0.0.9" not in words, words
        assert "'data.example.gov'" in words and "non-public address" in words, words
        assert words.endswith("(connected peer differed from the checked address)"), words
        assert (refused.value.host, refused.value.address) == ("data.example.gov", "10.0.0.9")

    def test_an_address_the_check_cannot_read_is_refused_without_the_resolvers_text(self):
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=lambda host: ["10.0.0.256"])
        words = str(refused.value)
        assert "10.0.0.256" not in words, words
        assert "'host.example'" in words and "cannot read" in words, words
        assert (refused.value.host, refused.value.address) == ("host.example", "10.0.0.256")
        ok, reason = egress.check_url("https://host.example/x", resolver=lambda host: ["10.0.0.256"])
        assert (ok, reason) == (False, words)

    @pytest.mark.parametrize("check", ["lookup", "peer"])
    def test_each_refusal_writes_one_line_that_names_the_host_and_the_address(self, caplog, check):
        """The lookup gives two refused addresses: the check refuses at the
        first, and its one line names that one."""
        caplog.set_level(logging.WARNING, logger=_POLICY_LOG)
        with pytest.raises(egress.EgressRefused):
            if check == "lookup":
                egress.public_addresses("host.example", resolver=lambda host: ["10.0.0.5", "10.0.0.6"])
            else:
                egress.confirm_peer(_ConnectedTo("10.0.0.5"), "https://host.example/x")
        lines = [record for record in caplog.records if record.name == _POLICY_LOG]
        assert len(lines) == 1, [record.getMessage() for record in lines]
        said = lines[0].getMessage()
        assert lines[0].levelno == logging.WARNING
        assert "'host.example'" in said and "'10.0.0.5'" in said and "10.0.0.6" not in said, said

    def test_a_name_that_does_not_resolve_and_the_providers_origin_write_no_refusal_line(self, caplog):
        caplog.set_level(logging.DEBUG, logger=_POLICY_LOG)
        ok, reason = egress.check_url("https://gone.example/x", resolver=_resolver({}))
        assert not ok and "does not resolve" in reason, reason
        provider = "http://localhost:8888/search?q=x"
        trusted = egress.trusted_host_of("http://localhost:8888/search")
        ok, reason = egress.check_url(provider, resolver=lambda host: ["127.0.0.1"], trusted_host=trusted)
        assert ok, reason
        egress.confirm_peer(_ConnectedTo("127.0.0.1"), provider, trusted)
        with pytest.raises(egress.EgressRefused):
            egress.confirm_peer(_NoPeer(), "https://data.example.gov/x")
        assert [record.getMessage() for record in caplog.records if record.name == _POLICY_LOG] == []

    def test_a_copy_and_a_pickle_keep_the_host_and_the_address(self):
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=lambda host: ["10.0.0.5"])
        words = str(refused.value)
        assert refused.value.args == (words,)
        for kept in (copy.copy(refused.value), pickle.loads(pickle.dumps(refused.value))):
            assert type(kept) is egress.EgressRefused
            assert kept.args == (words,)
            assert (kept.host, kept.address) == ("host.example", "10.0.0.5")

    def test_a_refusal_made_from_its_words_carries_no_address(self):
        made = egress.EgressRefused("host 'host.example' resolves to a non-public address - refused")
        assert (made.host, made.address) == (None, None)


class TestALookupThisProcessCannotMakeNow:
    """A name lookup that fails on the error of a lookup this process cannot
    make now, out of open files or memory, is refused in words that say the
    host could not be looked up now, naming no host and writing no line,
    and the refusal carries the number of the error (``not_opened_now``),
    as a fetch's refusal at its lookup does. Any other failure of a lookup
    is a host that does not resolve, as it was."""

    @pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
    def test_it_is_refused_with_the_number_of_its_error(self, caplog, error):
        import errno
        import os

        number = getattr(errno, error)

        def unlooked(host):
            raise OSError(number, os.strerror(number))

        caplog.set_level(logging.DEBUG, logger=_POLICY_LOG)
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=unlooked)
        words = str(refused.value)
        assert words == f"the host could not be looked up now: [Errno {number}] {os.strerror(number)}", words
        assert getattr(refused.value, "not_opened_now", None) == number
        assert (refused.value.host, refused.value.address) == (None, None)
        assert egress.check_url("https://host.example/x", resolver=unlooked) == (False, words)
        with pytest.raises(egress.EgressRefused) as fetched:
            egress.fetch("https://host.example/x", resolver=unlooked, request_fn=lambda method, url: _response())
        assert str(fetched.value) == words
        assert getattr(fetched.value, "not_opened_now", None) == number
        assert [record.getMessage() for record in caplog.records if record.name == _POLICY_LOG] == []

    @pytest.mark.parametrize("failure", ["a-name-error", "a-lookup-code-that-is-an-errors-number", "another-error"])
    def test_any_other_failure_is_a_host_that_does_not_resolve(self, caplog, failure):
        """A name the lookup does not know (``socket.gaierror``), a lookup's
        own code that is also the number of one of those errors, or any
        other error, is refused as it was: the host does not resolve, naming
        no host, with no line and no number."""
        import errno
        import os
        import socket

        made = {
            "a-name-error": lambda: socket.gaierror(socket.EAI_NONAME, "Name or service not known"),
            "a-lookup-code-that-is-an-errors-number": lambda: socket.gaierror(errno.ENOMEM, "a lookup's own code"),
            "another-error": lambda: OSError(errno.EACCES, os.strerror(errno.EACCES)),
        }[failure]

        def unresolved(host):
            raise made()

        caplog.set_level(logging.DEBUG, logger=_POLICY_LOG)
        with pytest.raises(egress.EgressRefused) as refused:
            egress.public_addresses("host.example", resolver=unresolved)
        words = str(refused.value)
        assert words == f"the host does not resolve: {made()}", words
        assert getattr(refused.value, "not_opened_now", None) is None
        assert (refused.value.host, refused.value.address) == (None, None)
        with pytest.raises(egress.EgressRefused) as fetched:
            egress.fetch("https://host.example/x", resolver=unresolved, request_fn=lambda method, url: _response())
        assert str(fetched.value) == words
        assert getattr(fetched.value, "not_opened_now", None) is None
        assert [record.getMessage() for record in caplog.records if record.name == _POLICY_LOG] == []

    def test_its_errors_are_those_of_an_open_a_read_cannot_make_now(self):
        """The address check, which imports no other module of Curio's,
        holds its own copy of the errors of an open the sandbox's reads
        cannot make now."""
        from utk_curio.backend.app.common import egress_policy
        from utk_curio.sandbox.reads import CANNOT_OPEN_NOW

        assert egress_policy.NOT_LOOKED_UP_NOW == CANNOT_OPEN_NOW


class TestCallBudgetCountsRequests:
    def test_redirect_hops_are_charged(self):
        """A redirect chain costs what it actually costs.

        The budget used to be counted one tick per candidate row, so a chain
        of hops was free and a row could issue many more requests than the
        documented bound.
        """
        budget = egress.CallBudget(limit=3)
        hops = {"n": 0}

        def _request(method, url, **kwargs):
            hops["n"] += 1
            return 302, {}, b"", "https://next.example/again"

        with pytest.raises(egress.EgressRefused, match="budget"):
            egress.fetch(
                "https://start.example",
                request_fn=_request,
                resolver=lambda h: ["93.184.216.34"],
                budget=budget,
            )
        assert budget.used == 3
        assert hops["n"] == 3

    def test_an_unbudgeted_fetch_is_unchanged(self):
        called = {"n": 0}

        def _request(method, url, **kwargs):
            called["n"] += 1
            return 200, {"Content-Type": "application/json"}, b"{}", None

        result = egress.fetch(
            "https://ok.example",
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
        )
        assert result.status == 200
        assert called["n"] == 1


class TestKeyedRequests:
    """dev/116: a probe may carry a connection key as a query parameter or a
    header — the parameters join the URL BEFORE the policy check, the header
    reaches only a request_fn that accepts one."""

    def test_params_join_the_url_before_the_policy_check(self):
        seen = []

        def _fn(method, url, trusted_host=None):
            seen.append(url)
            return _response()

        result = egress.fetch("https://api.example.org/data?get=NAME", request_fn=_fn, resolver=PUBLIC,
                              params={"key": "s3cr3t-value-0123"})
        assert seen == ["https://api.example.org/data?get=NAME&key=s3cr3t-value-0123"]
        # What it hands back holds none of the keys it sent: the URL it sent,
        # with the mark of the parameter that carried the key in its place.
        marked = "https://api.example.org/data?get=NAME&key=«redacted:key»"
        assert result.url == marked and result.final_url == marked
        assert egress.with_params("https://x.org/a", {"k": "v w"}) == "https://x.org/a?k=v+w"
        assert egress.with_params("https://x.org/a", None) == "https://x.org/a"

    def test_a_content_type_that_names_a_key_sent_comes_back_without_it(self):
        """An answer whose content type echoes the key the request sent: the
        content type fetch and download hand back holds it nowhere, and is
        the answer's but for the key's mark."""
        key = "fake-echoed-key-" + "0123456789" * 2
        answered = {"Content-Type": f"text/csv; charset=utf-8; note={key}"}

        def _fn(method, url, trusted_host=None):
            return 200, dict(answered), b"a,b\n", None

        fetched = egress.fetch("https://api.example.org/data", request_fn=_fn, resolver=PUBLIC,
                               params={"key": key})
        request_fn, _ = _stream([b"a,b\n"], headers=answered)
        downloaded = egress.download("https://api.example.org/data.csv", sink=lambda chunk: None, max_bytes=1024,
                                     request_fn=request_fn, resolver=PUBLIC, params={"key": key})
        for said, result in (("fetch", fetched), ("download", downloaded)):
            held = key in result.content_type
            assert not held, f"the content type {said} hands back holds the key it sent"
            marked = result.content_type == "text/csv; charset=utf-8; note=«redacted:key»"
            assert marked, f"the content type {said} hands back is not the answer's with the key's mark"

    def test_a_page_holds_no_part_of_a_key_of_the_scope_it_is_fetched_in(self):
        """A page fetched for a model to read (``scope_keys``) that holds a
        saved key of the scope the fetch is made in (``sink_keys.scope``), a
        key the request did not send, whole or where the fetch's bound cuts
        the page: what fetch hands back holds no part of it, the key taken
        out before the page is cut, so no cut after it, as a tool's of what
        a model reads, can keep a part of it."""
        chooser = random.Random(7171)
        key = "".join(chooser.choice(string.ascii_letters + string.digits) for _ in range(40))
        at = 3961
        page = ("w" * at + key + " and the rest.").encode()

        def _fn(method, url, trusted_host=None):
            return 200, {"Content-Type": "text/plain"}, page, None

        with sink_keys.scope(also={"bobs-key": key}):
            whole = egress.fetch("https://api.example.org/page", request_fn=_fn, resolver=PUBLIC, scope_keys=True)
            cut = egress.fetch("https://api.example.org/page", request_fn=_fn, resolver=PUBLIC, max_bytes=at + 20,
                               scope_keys=True)
        for said, result in (("whole", whole), ("cut", cut)):
            held = any(key[start:start + 8] in result.body for start in range(len(key) - 7))
            assert not held, f"the {said} page fetch hands back holds a part of the scope's key"
        marked = whole.body == "w" * at + "«redacted:bobs-key» and the rest."
        assert marked, "the whole page fetch hands back is not the page with the key's mark in its place"

    def test_an_answer_a_caller_reads_comes_back_as_it_came_but_for_the_keys_sent(self):
        """An answer of one line of JSON, fetched in a scope whose keys it
        holds once its escapes are read (a short key after a ``\\n``), with
        no key sent and no ``scope_keys``: fetch hands it back as it came, so
        its caller reads it; every text is scrubbed where it leaves."""
        chooser = random.Random(7272)
        short = "".join(chooser.choice(string.ascii_letters + string.digits) for _ in range(6))
        answer = json.dumps({"results": [{"title": "Trees", "notes": f"the notes\n{short} follow"}]})

        def _fn(method, url, trusted_host=None):
            return 200, {"Content-Type": "application/json"}, answer.encode(), None

        with sink_keys.scope(also={"bobs-key": short}):
            result = egress.fetch("https://api.example.org/search", request_fn=_fn, resolver=PUBLIC)
        same = result.body == answer
        assert same, "the answer fetch hands back is not the one that came"

    def test_headers_reach_a_request_fn_that_accepts_them(self):
        seen = {}

        def _with(method, url, headers=None):
            seen["headers"] = headers
            return _response()

        def _without(method, url):
            return _response()

        egress.fetch("https://api.example.org/x", request_fn=_with, resolver=PUBLIC,
                     headers={"X-Api-Key": "s3cr3t-value-0123"})
        assert seen["headers"] == {"X-Api-Key": "s3cr3t-value-0123"}
        # A request_fn without the keyword is still called (the header is dropped, not an error).
        egress.fetch("https://api.example.org/x", request_fn=_without, resolver=PUBLIC,
                     headers={"X-Api-Key": "s3cr3t-value-0123"})


TWO_HOSTS = _resolver({
    "api.example.org": ["93.184.216.34"],
    "cdn.example.net": ["93.184.216.35"],
})
KEY = {"X-Api-Key": "s3cr3t-value-0123"}
#: A fake key with characters a URL escapes: no test holds a real key.
ESCAPED = "fake+hdr/key=0123456789"
#: Origins other than ``https://api.example.org``'s: another host, and the
#: same host over http or on another port.
ELSEWHERE_ORIGINS = ["https://cdn.example.net/c", "http://api.example.org/c", "https://api.example.org:8443/c"]
#: How a URL may write a key.
WRITTEN = ["as written", "quote", "quote_plus", "small escapes", "twice"]


def _written(value: str, how: str) -> str:
    """*value* as a URL may write it (:data:`WRITTEN`)."""
    once = quote(value, safe="")
    head, *escapes = once.split("%")
    return {
        "as written": value,
        "quote": once,
        "quote_plus": quote_plus(value),
        "small escapes": head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes),
        "twice": quote(once, safe=""),
    }[how]


class TestASecretStaysOnItsOrigin:
    """A source's key goes to the source, never to where it redirects."""

    def _redirecting(self, seen, target):
        def _fn(method, url, headers=None):
            seen.append((url, dict(headers or {})))
            if url.startswith("https://api.example.org/"):
                return _response(status=302, location=target, body=b"")
            return _response()

        return _fn

    def test_a_redirect_to_another_host_gets_no_key(self):
        seen = []
        egress.fetch(
            "https://api.example.org/file", resolver=TWO_HOSTS,
            request_fn=self._redirecting(seen, "https://cdn.example.net/signed?sig=1"),
            headers={"User-Agent": "Curio"}, secret_headers=KEY,
        )
        assert seen[0] == ("https://api.example.org/file", {"User-Agent": "Curio", **KEY})
        assert seen[1] == ("https://cdn.example.net/signed?sig=1", {"User-Agent": "Curio"})

    def test_a_redirect_on_the_same_origin_keeps_it(self):
        seen = []

        def _fn(method, url, headers=None):
            seen.append((url, dict(headers or {})))
            if url.endswith("/a"):
                return _response(status=302, location="/b", body=b"")
            return _response()

        egress.fetch("https://api.example.org/a", resolver=TWO_HOSTS, request_fn=_fn,
                     secret_headers=KEY)
        assert seen == [("https://api.example.org/a", KEY), ("https://api.example.org/b", KEY)]

    def test_another_port_is_another_origin(self):
        seen = []
        egress.fetch(
            "https://api.example.org/file", resolver=TWO_HOSTS,
            request_fn=self._redirecting(seen, "https://api.example.org:8443/x"),
            secret_headers=KEY,
        )
        assert seen[1] == ("https://api.example.org:8443/x", {})

    def test_the_default_port_written_out_is_the_same_origin(self):
        seen = []
        egress.fetch(
            "https://api.example.org/file", resolver=TWO_HOSTS,
            request_fn=self._redirecting(seen, "https://api.example.org:443/x"),
            secret_headers=KEY,
        )
        assert seen[1] == ("https://api.example.org:443/x", KEY)

    def test_the_other_schemes_default_port_is_another_origin(self):
        seen = []
        egress.fetch(
            "https://api.example.org/file", resolver=TWO_HOSTS,
            request_fn=self._redirecting(seen, "https://api.example.org:80/x"),
            secret_headers=KEY,
        )
        assert seen[1] == ("https://api.example.org:80/x", {})

    def test_the_discovery_transport_compares_origins_the_same_way(self):
        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        assert egress.url_origin is egress_policy.url_origin
        assert transport.url_origin is egress_policy.url_origin

    def test_a_download_redirect_to_another_host_gets_no_key(self):
        seen = []

        def _fn(method, url, **kwargs):
            seen.append((url, dict(kwargs.get("headers") or {})))
            if url.startswith("https://api.example.org/"):
                return 302, {}, "https://cdn.example.net/blob", _NoBody()
            return 200, {"Content-Length": "3"}, None, iter([b"abc"])

        out = []
        egress.download(
            "https://api.example.org/file", sink=out.append, max_bytes=10,
            request_fn=_fn, resolver=TWO_HOSTS, secret_headers=KEY,
        )
        assert seen[0][1] == KEY
        assert seen[1] == ("https://cdn.example.net/blob", {})
        assert b"".join(out) == b"abc"

    @pytest.mark.parametrize("location", [
        f"https://{ELSEWHERE}\\@api.example.org/next",
        f"https://{ELSEWHERE}\\@api.example.org:443/next",
    ])
    def test_no_hop_the_client_sends_elsewhere_carries_the_key(self, location):
        seen = []
        with contextlib.suppress(egress.EgressRefused):
            egress.fetch(
                "https://api.example.org/file", resolver=TWO_HOSTS,
                request_fn=self._redirecting(seen, location), secret_headers=KEY,
            )
        own = dialed("https://api.example.org/file")
        assert seen[0] == ("https://api.example.org/file", KEY)
        assert [(url, dialed(url)) for url, headers in seen[1:] if "X-Api-Key" in headers and dialed(url) != own] == []

    @pytest.mark.parametrize("location", [
        f"https://{ELSEWHERE}\\@api.example.org/next",
        f"https://{ELSEWHERE}\\@api.example.org:443/next",
    ])
    def test_no_download_hop_the_client_sends_elsewhere_carries_the_key(self, location):
        seen = []

        def _fn(method, url, **kwargs):
            seen.append((url, dict(kwargs.get("headers") or {})))
            if url.startswith("https://api.example.org/"):
                return 302, {}, location, _NoBody()
            return 200, {"Content-Length": "3"}, None, iter([b"abc"])

        with contextlib.suppress(egress.EgressRefused):
            egress.download(
                "https://api.example.org/file", sink=[].append, max_bytes=10,
                request_fn=_fn, resolver=TWO_HOSTS, secret_headers=KEY,
            )
        own = dialed("https://api.example.org/file")
        assert seen[0] == ("https://api.example.org/file", KEY)
        assert [(url, dialed(url)) for url, headers in seen[1:] if "X-Api-Key" in headers and dialed(url) != own] == []

    def test_the_key_is_kept_by_the_origin_the_client_sends_to(self):
        first = "https://api.example.org/file"
        assert egress._hop_headers({}, KEY, "https://api.example.org/next", first) == KEY
        assert [hop for hop in misread_as("api.example.org", "/next") if egress._hop_headers({}, KEY, hop, first)] == []

    @pytest.mark.parametrize("elsewhere", ELSEWHERE_ORIGINS)
    @pytest.mark.parametrize("how", WRITTEN)
    def test_a_redirect_to_another_origin_whose_url_carries_the_header_key_is_not_followed(self, elsewhere, how):
        seen = []
        with pytest.raises(egress.EgressRefused):
            egress.fetch(
                "https://api.example.org/file", resolver=TWO_HOSTS,
                request_fn=self._redirecting(seen, f"{elsewhere}?k={_written(ESCAPED, how)}"),
                secret_headers={"X-Api-Key": ESCAPED},
            )
        assert [hop[0] for hop in seen] == ["https://api.example.org/file"]

    @pytest.mark.parametrize("elsewhere", ELSEWHERE_ORIGINS)
    @pytest.mark.parametrize("how", WRITTEN)
    def test_a_download_redirect_to_another_origin_whose_url_carries_the_header_key_is_not_followed(self, elsewhere, how):
        seen = []

        def _fn(method, url, **kwargs):
            seen.append(url)
            if url.startswith("https://api.example.org/"):
                return 302, {}, f"{elsewhere}?k={_written(ESCAPED, how)}", _NoBody()
            return 200, {"Content-Length": "3"}, None, iter([b"abc"])

        with pytest.raises(egress.EgressRefused):
            egress.download(
                "https://api.example.org/file", sink=[].append, max_bytes=10,
                request_fn=_fn, resolver=TWO_HOSTS, secret_headers={"X-Api-Key": ESCAPED},
            )
        assert seen == ["https://api.example.org/file"]

    def test_the_token_of_a_header_key_is_the_key_too(self):
        """``Authorization: Bearer <token>``: a redirect elsewhere whose URL
        carries the token alone is not followed either."""
        token = "fake-bearer-token-0123456789"
        seen = []
        with pytest.raises(egress.EgressRefused):
            egress.fetch(
                "https://api.example.org/file", resolver=TWO_HOSTS,
                request_fn=self._redirecting(seen, f"https://cdn.example.net/c?t={token}"),
                secret_headers={"Authorization": f"Bearer {token}"},
            )
        assert [hop[0] for hop in seen] == ["https://api.example.org/file"]

    @pytest.mark.parametrize("elsewhere", ELSEWHERE_ORIGINS)
    def test_a_query_key_never_follows_a_redirect_to_another_origin(self, elsewhere):
        """The key's own host over http, or on another port, is another
        origin, as another host is."""
        seen = []
        with pytest.raises(egress.EgressRefused):
            egress.fetch(
                "https://api.example.org/file", resolver=TWO_HOSTS, params={"key": ESCAPED},
                request_fn=self._redirecting(seen, f"{elsewhere}?key={quote_plus(ESCAPED)}"),
            )
        assert [dialed(hop[0]) for hop in seen] == [("https", "api.example.org", 443)]

    def test_a_redirect_on_the_keys_own_origin_still_carries_it(self):
        seen = []
        egress.fetch(
            "https://api.example.org/file", resolver=TWO_HOSTS, secret_headers={"X-Api-Key": ESCAPED},
            request_fn=self._redirecting(seen, f"https://api.example.org:443/next?k={quote_plus(ESCAPED)}"),
        )
        assert [dialed(hop[0]) for hop in seen] == [("https", "api.example.org", 443)] * 2
        assert seen[1][1] == {"X-Api-Key": ESCAPED}


class TestAShortKeyIsMatchedOnlyWhole:
    """A key shorter than 8 characters is a part of many words. A redirect to
    another origin is refused when its URL carries such a key as a whole
    piece of it, as written or escaped: a path segment or one of its
    parameters, a query piece, name or value, a host label, a user name or a
    password. It is followed when the key is only a part of a longer word."""

    def _fetch(self, location: str) -> list:
        seen = []

        def _fn(method, url, headers=None):
            seen.append(url)
            if url.startswith("https://api.example.org/"):
                return _response(status=302, location=location, body=b"")
            return _response()

        egress.fetch("https://api.example.org/file", resolver=TWO_HOSTS, request_fn=_fn,
                     secret_headers={"X-Api-Key": SHORT})
        return seen

    @pytest.mark.parametrize("location", WHOLE)
    def test_a_redirect_that_carries_it_whole_is_not_followed(self, location):
        with pytest.raises(egress.EgressRefused, match="with the request's key in its URL"):
            self._fetch(location)

    @pytest.mark.parametrize("location", WITHIN)
    def test_a_redirect_whose_longer_word_holds_it_is_followed(self, location):
        assert self._fetch(location) == ["https://api.example.org/file", location]


class TestFetchReportsTheResponseHeaders:
    def test_the_result_carries_what_the_server_answered(self):
        """A paginated listing reads ``Link`` from here."""
        def _fn(method, url, headers=None):
            return 200, {"Content-Type": "application/json",
                         "Link": '<https://api.example.org/p2>; rel="next"'}, b"[]", None

        result = egress.fetch("https://api.example.org/p1", request_fn=_fn, resolver=PUBLIC,
                              headers={"User-Agent": "Curio"}, secret_headers=KEY)
        assert result.headers["Link"] == '<https://api.example.org/p2>; rel="next"'
        assert "X-Api-Key" not in result.headers
        assert "s3cr3t-value-0123" not in repr(result)


# ── The policy moved to common/egress_policy.py; the transport stayed here ──


class TestTheSplitIsInvisibleToCallers:
    """``agents/egress`` re-exports the policy, so callers see the SAME objects.

    Identity, not equality: ``except egress.EgressRefused`` in tools.py and
    verify.py must catch what ``egress_policy`` raises. A second class with the
    same name would be caught by neither.
    """

    def test_the_names_are_the_same_objects(self):
        from utk_curio.backend.app.common import egress_policy

        for name in (
            "EgressRefused",
            "EgressTooLarge",
            "CallBudget",
            "check_url",
            "trusted_host_of",
            "ALLOWED_SCHEMES",
            "MAX_REDIRECTS",
            "MAX_CALLS_PER_RUN",
        ):
            assert getattr(egress, name) is getattr(egress_policy, name), name

    def test_too_large_is_a_refusal(self):
        """So every existing ``except EgressRefused`` still catches it."""
        assert issubclass(egress.EgressTooLarge, egress.EgressRefused)


class TestFetchBodyBound:
    def test_the_default_is_still_256_KiB(self):
        """Pinned. It bounds what becomes prompt text; raising it by accident
        is how a tool result blows the model's context."""
        assert egress.MAX_BODY_BYTES == 256 * 1024

    def test_the_default_truncates_at_that_bound(self):
        body = b"x" * (egress.MAX_BODY_BYTES + 100)
        result = egress.fetch(
            "https://big.example",
            request_fn=lambda m, u: (200, {"Content-Type": "text/plain"}, body, None),
            resolver=lambda h: ["93.184.216.34"],
        )
        assert result.truncated
        assert result.body.startswith("x" * 100)
        assert "truncated" in result.body

    def test_a_caller_may_raise_it(self):
        """A portal's package_search page routinely exceeds 256 KiB, and it is
        not going into a prompt."""
        body = b"y" * (egress.MAX_BODY_BYTES + 100)
        result = egress.fetch(
            "https://big.example",
            request_fn=lambda m, u: (200, {"Content-Type": "application/json"}, body, None),
            resolver=lambda h: ["93.184.216.34"],
            max_bytes=egress.MAX_BODY_BYTES * 4,
        )
        assert not result.truncated
        assert len(result.body) == len(body)

    def test_a_caller_may_lower_it(self):
        result = egress.fetch(
            "https://small.example",
            request_fn=lambda m, u: (200, {"Content-Type": "text/plain"}, b"abcdef", None),
            resolver=lambda h: ["93.184.216.34"],
            max_bytes=3,
        )
        assert result.truncated
        assert result.body.startswith("abc")


class _NoBody:
    """An empty, closeable chunk stream - for hops that only redirect."""

    def __iter__(self):
        return iter(())

    def close(self):
        pass


def _stream(chunks, *, status=200, headers=None, location=None):
    """A ``download`` transport double. Records whether it was closed."""
    state = {"closed": False}

    class _Chunks:
        def __iter__(self):
            return iter(chunks)

        def close(self):
            state["closed"] = True

    def _request(method, url, **kwargs):
        return status, dict(headers or {}), location, _Chunks()

    return _request, state


class TestDownload:
    def test_it_streams_to_the_sink_and_hashes_what_it_wrote(self):
        import hashlib

        payload = [b"hello ", b"world"]
        request_fn, _ = _stream(payload, headers={"Content-Type": "text/csv"})
        written = []
        result = egress.download(
            "https://portal.example/data.csv",
            sink=written.append,
            max_bytes=1024,
            request_fn=request_fn,
            resolver=lambda h: ["93.184.216.34"],
        )
        assert b"".join(written) == b"hello world"
        assert result.bytes_written == 11
        assert result.sha256 == hashlib.sha256(b"hello world").hexdigest()
        assert result.content_type == "text/csv"

    def test_it_closes_the_stream(self):
        request_fn, state = _stream([b"x"])
        egress.download(
            "https://portal.example/d",
            sink=lambda c: None,
            max_bytes=1024,
            request_fn=request_fn,
            resolver=lambda h: ["93.184.216.34"],
        )
        assert state["closed"]

    def test_a_declared_length_over_the_bound_is_refused_before_any_body(self):
        request_fn, state = _stream(
            [b"z" * 100], headers={"Content-Length": "999999"}
        )
        written = []
        with pytest.raises(egress.EgressTooLarge, match="declares"):
            egress.download(
                "https://portal.example/huge",
                sink=written.append,
                max_bytes=1024,
                request_fn=request_fn,
                resolver=lambda h: ["93.184.216.34"],
            )
        assert written == []      # not one byte read
        assert state["closed"]

    def test_a_lying_content_length_is_still_caught_while_streaming(self):
        """The bound is enforced against bytes actually written, so an absent
        or dishonest Content-Length cannot get past it."""
        request_fn, _ = _stream([b"a" * 60, b"b" * 60], headers={"Content-Length": "10"})
        written = []
        with pytest.raises(egress.EgressTooLarge, match="while streaming"):
            egress.download(
                "https://portal.example/liar",
                sink=written.append,
                max_bytes=100,
                request_fn=request_fn,
                resolver=lambda h: ["93.184.216.34"],
            )
        # Checked before writing: the sink never saw the chunk that crossed it.
        assert b"".join(written) == b"a" * 60

    def test_it_shares_the_ssrf_policy(self):
        request_fn, _ = _stream([b"x"])
        with pytest.raises(egress.EgressRefused, match="non-public"):
            egress.download(
                "https://metadata.internal/latest",
                sink=lambda c: None,
                max_bytes=1024,
                request_fn=request_fn,
                resolver=_resolver({"metadata.internal": ["169.254.169.254"]}),
            )

    def test_it_shares_the_scheme_allowlist(self):
        with pytest.raises(egress.EgressRefused, match="scheme"):
            egress.download(
                "file:///etc/passwd",
                sink=lambda c: None,
                max_bytes=1024,
                request_fn=_stream([b"x"])[0],
                resolver=PUBLIC,
            )

    def test_every_redirect_hop_is_re_checked(self):
        """The hop off the public host lands on link-local and is refused."""
        seen = []

        def _request(method, url, **kwargs):
            seen.append(url)
            if "start" in url:
                return 302, {"Location": "https://metadata.internal/x"}, "https://metadata.internal/x", _NoBody()
            return 200, {}, None, _NoBody()

        with pytest.raises(egress.EgressRefused, match="non-public"):
            egress.download(
                "https://start.example/f",
                sink=lambda c: None,
                max_bytes=1024,
                request_fn=_request,
                resolver=_resolver(
                    {
                        "start.example": ["93.184.216.34"],
                        "metadata.internal": ["169.254.169.254"],
                    }
                ),
            )
        assert seen == ["https://start.example/f"]

    def test_the_redirect_cap_is_shared(self):
        def _request(method, url, **kwargs):
            return 302, {"Location": "https://a.example/next"}, "https://a.example/next", _NoBody()

        with pytest.raises(egress.EgressRefused, match="redirects"):
            egress.download(
                "https://a.example/start",
                sink=lambda c: None,
                max_bytes=1024,
                request_fn=_request,
                resolver=lambda h: ["93.184.216.34"],
            )

    def test_one_held_to_its_host_is_refused_a_redirect_elsewhere_before_it_is_followed(self):
        seen = []

        def _request(method, url, **kwargs):
            seen.append(url)
            return 303, {}, "https://cdn.example/f", _NoBody()

        with pytest.raises(egress.EgressRedirectRefused, match="another host") as refused:
            egress.download(
                "https://start.example/f",
                sink=lambda c: None,
                max_bytes=1024,
                request_fn=_request,
                resolver=lambda h: ["93.184.216.34"],
                own_host=True,
            )
        assert (seen, refused.value.status) == (["https://start.example/f"], 303)

    def test_the_budget_is_charged_per_hop(self):
        def _request(method, url, **kwargs):
            if url.endswith("start"):
                return 302, {"Location": "https://a.example/end"}, "https://a.example/end", _NoBody()
            return 200, {}, None, _NoBody()

        budget = egress.CallBudget(limit=4)
        egress.download(
            "https://a.example/start",
            sink=lambda c: None,
            max_bytes=1024,
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
            budget=budget,
        )
        assert budget.used == 2      # the redirect cost what it cost

    def test_progress_reports_bytes_and_the_declared_total(self):
        request_fn, _ = _stream(
            [b"a" * 10, b"b" * 10], headers={"Content-Length": "20"}
        )
        seen = []
        egress.download(
            "https://portal.example/d",
            sink=lambda c: None,
            max_bytes=1024,
            request_fn=request_fn,
            resolver=lambda h: ["93.184.216.34"],
            progress=lambda written, total: seen.append((written, total)),
        )
        assert seen == [(10, 20), (20, 20)]

    def test_audit_records_what_was_written(self):
        request_fn, _ = _stream([b"x" * 7])
        audit = []
        egress.download(
            "https://portal.example/d",
            sink=lambda c: None,
            max_bytes=1024,
            request_fn=request_fn,
            resolver=lambda h: ["93.184.216.34"],
            audit=audit,
        )
        assert audit == [
            {
                "url": "https://portal.example/d",
                "finalUrl": "https://portal.example/d",
                "status": 200,
                "bytes": 7,
            }
        ]


class TestTheBodyBoundReachesTheTransport:
    """``max_bytes`` has to stop the READ, not just truncate what arrived.

    Reading a fixed 256 KiB while the caller asked for more made the parameter
    a lie: the body came back pre-cut, and ``truncated`` then compared that
    short body against the larger bound and reported False. A caller got a
    silently truncated document with no indication - which is how a 425 KB WFS
    capabilities response became an XML parse error a long way from here.
    """

    def test_the_default_request_fn_honours_the_callers_bound(self):
        seen = {}

        def _request(method, url, *, trusted_host=None, max_bytes=None):
            seen["max_bytes"] = max_bytes
            return 200, {"Content-Type": "text/plain"}, b"x" * 10, None

        egress.fetch(
            "https://big.example",
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
            max_bytes=2 * 1024 * 1024,
        )
        assert seen["max_bytes"] == 2 * 1024 * 1024

    def test_the_default_is_passed_when_the_caller_says_nothing(self):
        seen = {}

        def _request(method, url, *, trusted_host=None, max_bytes=None):
            seen["max_bytes"] = max_bytes
            return 200, {}, b"ok", None

        egress.fetch(
            "https://ok.example",
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
        )
        assert seen["max_bytes"] == egress.MAX_BODY_BYTES

    def test_a_two_argument_double_is_still_called_with_two_arguments(self):
        """Every existing test double takes ``(method, url)``. Widening the
        call unconditionally would break all of them."""
        calls = []

        def _request(method, url):
            calls.append((method, url))
            return 200, {}, b"ok", None

        egress.fetch(
            "https://ok.example",
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
            max_bytes=999,
        )
        assert calls == [("GET", "https://ok.example")]

    def test_a_kwargs_double_receives_both_extras(self):
        seen = {}

        def _request(method, url, **kwargs):
            seen.update(kwargs)
            return 200, {}, b"ok", None

        egress.fetch(
            "https://ok.example",
            request_fn=_request,
            resolver=lambda h: ["93.184.216.34"],
            max_bytes=4096,
        )
        assert seen == {"trusted_host": None, "max_bytes": 4096}


# ---------------------------------------------------------------------------
# A deadline's words and its watch, the policy's reasons, the coding read, and
# the redirect check's work
# ---------------------------------------------------------------------------


class TestADeadlineSaysHowLongItWas:
    def test_a_deadline_under_a_tenth_of_a_second_says_its_length(self):
        """A deadline nested in a request with little time left is short."""
        deadline = egress.Deadline(0.04)
        time.sleep(0.06)
        with pytest.raises(egress.EgressDeadlinePassed) as passed:
            deadline.check()
        assert "0.04 seconds" in str(passed.value), str(passed.value)


class TestEveryConnectionIsWatchedOrRefused:
    """A request's deadline watches each connection it opens through a
    duplicate of its socket. A connection whose socket cannot be duplicated,
    which TLS would then take over unwatched, is refused."""

    def test_a_connection_its_deadline_cannot_watch_is_refused(self):
        class _Undupable:
            def dup(self):
                raise OSError(24, "Too many open files")

            def shutdown(self, how):
                pass

            def close(self):
                pass

        deadline = egress.Deadline(60)
        try:
            with pytest.raises(egress.EgressRefused, match="deadline"):
                deadline.watch(_Undupable())
        finally:
            deadline.stop()

    @pytest.mark.parametrize("error, not_now", [("EMFILE", True), ("ENOMEM", True), ("EBADF", False)])
    def test_a_connection_its_deadline_cannot_watch_now_says_so(self, error, not_now):
        """A connection whose socket cannot be duplicated now, out of open
        files or memory, is refused carrying the number of its error
        (``not_opened_now``), which a probe reads as finding nothing of its
        URL (``verify.verify_endpoint``'s ``notMadeNow``); one that cannot be
        duplicated for a reason of its own carries none."""
        import errno
        import os

        number = getattr(errno, error)

        class _Undupable:
            def dup(self):
                raise OSError(number, os.strerror(number))

            def shutdown(self, how):
                pass

            def close(self):
                pass

        deadline = egress.Deadline(60)
        try:
            with pytest.raises(egress.EgressRefused, match="deadline") as refused:
                deadline.watch(_Undupable())
        finally:
            deadline.stop()

        assert refused.value.not_opened_now == (number if not_now else None)


class TestThePolicysRefusalKeepsItsReason:
    """A hop the address policy refuses says the policy's reason, though the
    deadline passed while the policy read the URL: only a name lookup the
    deadline cut short is the deadline's refusal."""

    def test_a_refusal_the_policy_made_past_the_deadline_is_the_policys(self, monkeypatch):
        reason = "host 'api.example.org' resolves to a non-public address - refused"

        def _slow_refusal(url, **kwargs):
            time.sleep(0.3)
            return False, reason

        monkeypatch.setattr(egress, "check_url", _slow_refusal)
        with pytest.raises(egress.EgressRefused) as refused:
            egress.fetch("https://api.example.org/data", deadline_s=0.1, request_fn=lambda method, url: _response())
        assert not isinstance(refused.value, egress.EgressDeadlinePassed), str(refused.value)
        assert str(refused.value) == reason


class _SmallGzip(BaseHTTPRequestHandler):
    """A JSON 200 in one small gzip layer, whatever coding was asked for,
    which it keeps."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        import gzip

        self.server.codings.append(self.headers.get("Accept-Encoding"))
        body = gzip.compress(b'{"ok": true}')
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestAGzipAnswerIsReadOnlyByAUrllib3ThatDecodesNoFurtherThanARead:
    """One gzip layer is read only through urllib3 2.6 or later, which
    decodes no further than each read asks. Through an older one, which a
    start that installs no libraries may hold, a fetch asks for no coding,
    and a gzip answer is refused before any of its body is read."""

    @pytest.fixture
    def server(self, no_proxy):
        servers = _serve(_SmallGzip)
        servers[0].codings = []
        yield servers[0]
        _stop(servers)

    @pytest.mark.parametrize("transport", ["fetch", "download", "metadata"])
    def test_a_gzip_answer_is_read_only_by_a_urllib3_that_decodes_no_further_than_a_read(
        self, server, monkeypatch, transport,
    ):
        import urllib3

        url = f"http://127.0.0.1:{server.server_address[1]}/data"
        monkeypatch.setattr(urllib3, "__version__", "2.6.0")
        assert _answered(transport, url)[2] == b'{"ok": true}'
        monkeypatch.setattr(urllib3, "__version__", "2.5.0")
        with pytest.raises(egress.EgressRefused, match="is coded as"):
            _answered(transport, url)

    def test_a_fetch_asks_for_no_coding_through_an_older_urllib3(self, server, monkeypatch):
        import urllib3

        monkeypatch.setattr(urllib3, "__version__", "2.5.0")
        with contextlib.suppress(egress.EgressRefused):
            _answered("fetch", f"http://127.0.0.1:{server.server_address[1]}/data")
        assert server.codings == ["identity"]


class TestARedirectsCheckReadsItsLocationAFewTimes:
    """Whether a redirect's Location carries the request's key is read from
    the Location decoded a few times, however many pieces it has: not once
    more for each piece of it."""

    def test_a_location_of_many_pieces_is_decoded_a_few_times(self, monkeypatch):
        from utk_curio.common import redaction

        decoded = []
        for name in ("unquote", "unquote_plus", "_json_unescaped"):
            monkeypatch.setattr(
                redaction, name, lambda text, _decode=getattr(redaction, name): decoded.append(1) or _decode(text),
            )
        location = "https://cdn.example.net/" + "/".join(["piece"] * 10000)
        seen = []

        def _fn(method, url, headers=None):
            seen.append(url)
            if url.startswith("https://api.example.org/"):
                return _response(status=302, location=location, body=b"")
            return _response()

        egress.fetch("https://api.example.org/file", resolver=TWO_HOSTS, request_fn=_fn,
                     secret_headers={"X-Api-Key": SHORT})
        assert seen == ["https://api.example.org/file", location]
        assert len(decoded) < 100, f"the Location was decoded {len(decoded)} times"

"""The session a read of the sandbox is made under goes to it in a header,
never in the URL: the URL is what a request line, a log line and a
transport's error name. Over a real connection on 127.0.0.1, and to a port
where nothing answers; every token is fake."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utk_curio.backend.app.execution import sandbox_client

#: A fake sign-in token: no test holds a real one.
TOKEN = "fake-sign-in-token-0123456789abcdef"


class _Sandbox(BaseHTTPRequestHandler):
    """A sandbox that answers every read with an empty JSON object, and
    keeps each request's path and headers."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - the handler's name for a GET
        self.server.seen.append((self.path, dict(self.headers)))
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def no_proxy(monkeypatch):
    """No proxy between the client and the sandbox."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def sandbox(monkeypatch, no_proxy):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Sandbox)
    server.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", server.server_address[1])
    yield server
    server.shutdown()
    server.server_close()


def test_a_reads_session_goes_in_a_header_and_never_in_its_url(sandbox):
    """And a read under no session sends no session header, as it sent
    none in its URL."""
    for session in (TOKEN, None):
        response = sandbox_client.sandbox_request(
            "get", "/get", label="/get", timeout=5, params={"fileName": "art-1", "sessionId": session},
        )
        response.close()
    assert len(sandbox.seen) == 2, sandbox.seen
    (signed_in, signed_in_headers), (no_session, no_session_headers) = sandbox.seen[0], sandbox.seen[1]
    assert TOKEN not in signed_in and signed_in == "/get?fileName=art-1", signed_in
    assert signed_in_headers.get("X-Curio-Session") == TOKEN, signed_in_headers
    assert no_session == "/get?fileName=art-1" and "X-Curio-Session" not in no_session_headers, no_session_headers


def test_a_sandbox_that_cannot_be_reached_is_told_without_the_session(monkeypatch, no_proxy, capsys):
    """The backend's log line and the error it answers name the read, and
    no session: no connection is made to a port nothing listens on, and the
    transport's error names the URL."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", port)
    with pytest.raises(sandbox_client.SandboxTransportError) as failed:
        sandbox_client.sandbox_request(
            "get", "/get", label="/get", timeout=5, params={"fileName": "art-1", "sessionId": TOKEN},
        )
    printed = capsys.readouterr()
    assert "art-1" in printed.out, printed.out
    assert TOKEN not in printed.out + printed.err, printed.out
    assert TOKEN not in str(failed.value) and TOKEN not in json.dumps(failed.value.payload), failed.value.payload

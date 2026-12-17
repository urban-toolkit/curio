"""A connection that sends no request is closed; one that does keeps its server.

Werkzeug's request handler under the backend and the standard library's under
the page server waited for a request line with no timeout. On 11-06 the hosted
stable backend held 867 connections from the internet that had sent nothing,
its 1024 open files were gone, and every request after them failed with "Too
many open files": every node showed "Missing node package".

Each test serves with the handler that server really uses, its deadline
(``request_start_timeout``) cut to a fraction of a second, and checks what a
client sees: a silent connection is closed by the server and its file goes,
while a request whose body comes late, a kept page connection's next request
and a Socket.IO WebSocket are not cut.

A silent connection's deadline starts when the server starts waiting for its
request. The server takes one connection at a time and waits for each one's
thread to start, so a loaded runner can take the last of many silent
connections seconds after they connected (run 50153727530). The handler notes
when it starts waiting on each connection and when it lets it go, and the
backend's check times each connection from there.
"""
from __future__ import annotations

import http.client
import os
import socket
import threading
import time
import urllib.request

import pytest
from werkzeug.serving import WSGIRequestHandler, make_server

DEADLINE_S = 0.5
SILENT = 20
#: How long after connecting the server may take to start waiting for a
#: silent connection's request; past it, the connection was never taken.
TAKEN_WITHIN_S = 30
#: How long ``late_backend``'s accept loop holds the last two silent
#: connections before it takes them.
HELD_S = 3.0


def _open_files():
    for folder in ("/proc/self/fd", "/dev/fd"):
        if os.path.isdir(folder):
            return len(os.listdir(folder))
    pytest.skip("this platform does not list a process's open files")
    return None


def _quick(handler):
    """*handler*, with a deadline a test can wait out. Its class notes, by the
    client's port, when it last started waiting for a request on a
    connection, where that request's deadline starts (``waits``), and when it
    let the connection go (``ends``)."""

    class Quick(handler):
        request_start_timeout = DEADLINE_S
        waits = {}
        ends = {}

        def handle_one_request(self):
            self.waits[self.client_address[1]] = time.monotonic()
            super().handle_one_request()

        def handle(self):
            try:
                super().handle()
            finally:
                self.ends[self.client_address[1]] = time.monotonic()

    Quick.__name__ = Quick.__qualname__ = f"Quick{handler.__name__}"
    return Quick


def _ended_by_server(sock):
    """True when the server has closed *sock*: its read ends, or is reset."""
    sock.settimeout(0.2)
    try:
        return sock.recv(1) == b""
    except socket.timeout:
        return False
    except ConnectionResetError:
        return True


def _backend_handler():
    """The request handler the backend hands Werkzeug through Socket.IO."""
    from utk_curio.backend import server as backend_server

    return backend_server._socketio_run_kwargs().get("request_handler") or WSGIRequestHandler


def _serve(app, handler):
    httpd = make_server("127.0.0.1", 0, app, threaded=True, request_handler=_quick(handler))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture(scope="module")
def backend():
    """The backend app on its own request handler, in a thread."""
    from utk_curio.backend import server as backend_server

    httpd = _serve(backend_server.app, _backend_handler())
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def late_backend():
    """The backend on its own request handler, its accept loop held HELD_S
    seconds before it takes the last two silent connections, as a loaded
    runner held it (run 50153727530). ``taken`` holds when it took each
    connection."""
    from utk_curio.backend import server as backend_server

    httpd = _serve(backend_server.app, _backend_handler())
    accept = httpd.get_request
    httpd.taken = []

    def take():
        if len(httpd.taken) == SILENT - 2:
            time.sleep(HELD_S)
        connection = accept()
        httpd.taken.append(time.monotonic())
        return connection

    # No connection comes before the test's, so none is taken before this.
    httpd.get_request = take
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _each_checked_past_its_deadline(handler, silent, since):
    """Checks each of the *silent* connections (their sockets by client port)
    1.5 s past its deadline, which starts when *handler*'s server starts
    waiting for its request; a loaded runner's accept loop can start that
    late. Only a wait from *since* on is the connection's own, not an earlier
    one's on its port. Returns when the server started waiting on each, the
    ports of those still open when checked, and those of the connections it
    never started waiting on within TAKEN_WITHIN_S."""
    waits, still_open = {}, []
    unchecked = dict(silent)
    give_up_at = time.monotonic() + TAKEN_WITHIN_S
    while True:
        now = time.monotonic()
        for client in list(unchecked):
            started = handler.waits.get(client, since - 1)
            if client not in waits and started >= since:
                waits[client] = started
            if client in waits and now >= waits[client] + DEADLINE_S + 1.5:
                if not _ended_by_server(unchecked.pop(client)):
                    still_open.append(client)
        never = [client for client in unchecked if client not in waits]
        if not unchecked or (len(never) == len(unchecked) and now >= give_up_at):
            return waits, still_open, never
        time.sleep(0.01)


def _silent_connections_are_closed(httpd):
    """SILENT connections to *httpd* that send nothing: its server starts
    waiting for each one's request, lets none go before the deadline from
    then, has closed each 1.5 s past it, and their files go; then it still
    answers."""
    port = httpd.server_port
    handler = httpd.RequestHandlerClass
    before = _open_files()
    since = time.monotonic()
    silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(SILENT)]
    try:
        waits, still_open, never = _each_checked_past_its_deadline(
            handler, {sock.getsockname()[1]: sock for sock in silent}, since,
        )
        assert not never, (
            f"the server never started waiting for a request on {len(never)} of {SILENT} "
            f"connections that sent nothing, {TAKEN_WITHIN_S}s after they connected"
        )
        assert not still_open, (
            f"{len(still_open)} of {SILENT} connections that sent nothing were still open "
            f"{DEADLINE_S + 1.5:.1f}s after the server started waiting for their requests, "
            f"past the {DEADLINE_S}s deadline; the server was still waiting on "
            f"{sum(handler.ends.get(client, 0) < waits[client] for client in still_open)} of them"
        )
        # Only the deadline ends a silent connection: none goes sooner.
        held = {client: handler.ends.get(client, waits[client]) - waits[client] for client in waits}
        early = [client for client in waits if held[client] < DEADLINE_S]
        assert not early, (
            f"{len(early)} of {SILENT} connections that sent nothing were let go before the "
            f"{DEADLINE_S}s deadline, the soonest {min(held[client] for client in early):.2f}s "
            f"after the server started waiting for its request"
        )
        # The clients' own sockets are still open here; the server's are gone.
        assert _open_files() <= before + SILENT + 3
    finally:
        for sock in silent:
            sock.close()

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as response:
        assert response.status == 200
        assert response.read() == b"OK"


def test_the_backend_closes_connections_that_send_no_request(backend):
    _silent_connections_are_closed(backend)


def test_the_backend_closes_connections_it_takes_late_at_their_deadline(late_backend):
    """The server takes one connection at a time and waits for each one's
    thread to start, so a loaded runner can take the last of many connections
    late: in run 50153727530 (unit backend-2, 12-17) 2 of 20 silent
    connections were still open 2.0 s after connecting. A connection's
    deadline starts when the server starts waiting for its request
    (``request_deadline.py``). Here the accept loop holds the last two
    connections HELD_S seconds, and each is still closed at its deadline."""
    _silent_connections_are_closed(late_backend)
    # The hold took effect: the server took the last two connections HELD_S
    # after the one before them.
    assert len(late_backend.taken) > SILENT
    assert late_backend.taken[SILENT - 2] - late_backend.taken[SILENT - 3] >= HELD_S


def test_the_check_fails_a_server_that_keeps_connections_that_send_no_request():
    """Werkzeug's own request handler has no deadline: it keeps a silent
    connection until its client goes, and the check above fails it."""
    from utk_curio.backend import server as backend_server

    httpd = _serve(backend_server.app, WSGIRequestHandler)
    kept = f"{SILENT} of {SILENT} connections that sent nothing were still open"
    try:
        with pytest.raises(AssertionError, match=kept):
            _silent_connections_are_closed(httpd)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_check_fails_a_server_that_lets_them_go_before_the_deadline():
    """A server that lets a silent connection go at once, without waiting for
    its request: the check fails it for letting it go before the deadline."""
    from utk_curio.backend import server as backend_server

    class LetsGoAtOnce(WSGIRequestHandler):
        def handle_one_request(self):
            self.close_connection = True

    httpd = _serve(backend_server.app, LetsGoAtOnce)
    let_go = rf"\d+ of {SILENT} connections that sent nothing were let go before"
    try:
        with pytest.raises(AssertionError, match=let_go):
            _silent_connections_are_closed(httpd)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_request_whose_body_comes_after_the_deadline_is_answered():
    """The deadline covers the request line and headers only."""
    def echo(environ, start_response):
        body = environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))
        start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
        return [body]

    httpd = _serve(echo, _backend_handler())
    try:
        with socket.create_connection(("127.0.0.1", httpd.server_port), timeout=10) as sock:
            sock.sendall(b"POST / HTTP/1.1\r\nHost: curio\r\nContent-Length: 5\r\n\r\n")
            time.sleep(DEADLINE_S * 3)
            sock.sendall(b"hello")
            reply = b""
            while chunk := sock.recv(4096):
                reply += chunk
        assert reply.startswith(b"HTTP/1.1 200"), reply[:80]
        assert reply.endswith(b"hello")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_socketio_websocket_outlives_the_deadline(backend):
    socketio = pytest.importorskip("socketio")
    client = socketio.Client(reconnection=False)
    client.connect(f"http://127.0.0.1:{backend.server_port}", transports=["websocket"], wait_timeout=10)
    try:
        time.sleep(DEADLINE_S * 4)
        assert client.connected, "the backend cut a WebSocket at the request deadline"
        assert client.transport() == "websocket"
    finally:
        client.disconnect()


@pytest.fixture
def page_server(tmp_path, monkeypatch):
    """``run_spa_static_server`` on its own handler, in a thread; returns its port."""
    from http.server import ThreadingHTTPServer

    from utk_curio.cli import static_server

    class QuickServer(ThreadingHTTPServer):
        def __init__(self, address, handler):
            super().__init__(address, _quick(handler))

    (tmp_path / "index.html").write_text("<!doctype html><title>curio</title>", encoding="utf-8")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    monkeypatch.setattr(static_server, "ThreadingHTTPServer", QuickServer)
    threading.Thread(
        target=static_server.run_spa_static_server, args=(str(tmp_path), port), daemon=True,
    ).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=1).read()
            return port
        except OSError:
            time.sleep(0.05)
    pytest.fail("run_spa_static_server never came up")
    return None


def test_the_page_server_closes_connections_that_send_no_request(page_server):
    with socket.create_connection(("127.0.0.1", page_server)) as silent:
        time.sleep(DEADLINE_S + 1.5)
        assert _ended_by_server(silent), "the page server kept a connection that sent nothing"


def test_the_page_server_closes_a_kept_connection_once_it_goes_quiet(page_server):
    connection = http.client.HTTPConnection("127.0.0.1", page_server, timeout=10)
    try:
        connection.request("GET", "/index.html")
        first = connection.getresponse()
        assert first.status == 200
        first.read()
        # A second request inside the deadline is served on the same connection.
        connection.request("GET", "/index.html")
        second = connection.getresponse()
        assert second.status == 200
        second.read()
        time.sleep(DEADLINE_S + 1.5)
        assert _ended_by_server(connection.sock), "the page server kept an idle connection open"
    finally:
        connection.close()

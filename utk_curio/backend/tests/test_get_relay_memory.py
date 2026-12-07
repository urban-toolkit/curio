"""The backend relays an artifact without rebuilding it (#408).

``/get`` is a proxy: the sandbox serializes the artifact, and the backend only
has to pass the bytes on. On the JSON path it used to parse the whole body
(``resp.json()``) and then encode it again (``jsonify``), so for one fetch the
backend held the artifact as Python objects - several times its size in bytes -
on top of the sandbox's own copy. On a 16 GB laptop running both processes,
that is the difference between a chart rendering and the OOM killer.

The measure is ``tracemalloc``'s peak while the route relays a GeoJSON body:
a relay should need about one copy of the body (the test client joins the
stream into one ``bytes``), never the parsed tree.
"""

import contextlib
import io
import json
import tracemalloc
import unittest.mock

import requests

from utk_curio.backend.app import create_app
from utk_curio.backend.app.api import routes
from utk_curio.backend.app.execution import sandbox_client
from utk_curio.backend.tests._unit_fixtures import TestConfig

#: The routes' own call of the sandbox, which each test's set-up replaces.
_SANDBOX_CALL = routes._sandbox_call


def _geojson_body(features: int) -> bytes:
    """A FeatureCollection shaped like the sandbox's geodataframe envelope."""
    ring = [[-87.6 + i * 1e-5, 41.8 + i * 1e-5] for i in range(9)]
    payload = {
        "dataType": "geodataframe",
        "data": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"bldg_id": n, "stories": n % 40, "status": "ACTIVE"},
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                }
                for n in range(features)
            ],
        },
    }
    return json.dumps(payload).encode("utf-8")


class FakeSandboxResponse:
    """What ``requests`` hands back for the sandbox's ``/get`` reply."""

    status_code = 200
    ok = True

    def __init__(self, body: bytes):
        self._body = body
        self.headers = {"Content-Type": "application/json",
                        "Content-Length": str(len(body))}

    @property
    def content(self):
        return self._body

    def json(self):
        return json.loads(self._body)

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=1, decode_unicode=False):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start:start + chunk_size]

    def close(self):
        return None


class GetRelayMemoryTest(unittest.TestCase):
    def setUp(self):
        self.body = _geojson_body(40_000)
        self.app = create_app(TestConfig)
        self.client = self.app.test_client()
        self.calls = []

        def fake_sandbox_call(method, path, *, label, timeout, **kwargs):
            self.calls.append(kwargs)
            return FakeSandboxResponse(self.body)

        patch = unittest.mock.patch.object(routes, "_sandbox_call", fake_sandbox_call)
        patch.start()
        self.addCleanup(patch.stop)
        from utk_curio.backend.app.users import dependencies

        for module, name in ((dependencies, "get_current_user"),
                             (routes, "get_current_token")):
            patched = unittest.mock.patch.object(
                module, name,
                lambda *a, **k: ("session-1" if name == "get_current_token"
                                 else unittest.mock.Mock(id=1)),
            )
            patched.start()
            self.addCleanup(patched.stop)

    def _relay_peak(self):
        """Peak Python allocation while the route relays the body.

        The body is consumed a chunk at a time and dropped, as a browser
        reading the response would: the test client's own buffering (it
        collects every chunk, then joins them) is not the backend's memory.
        """
        tracemalloc.start()
        try:
            response = self.client.get("/get", query_string={"fileName": "a1"},
                                       buffered=False)
            size = 0
            for chunk in response.response:
                size += len(chunk)
            response.close()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return response, size, peak

    def test_the_json_path_relays_without_parsing_the_artifact(self):
        response, size, peak = self._relay_peak()

        self.assertEqual(response.status_code, 200)
        # A relay that held even half the artifact would not be relaying it.
        self.assertLess(
            peak, len(self.body) / 2,
            f"relaying a {len(self.body) / 1e6:.0f} MB body peaked at "
            f"{peak / 1e6:.0f} MB of Python allocations",
        )
        # Byte for byte: re-encoding changed the whitespace, and so the size.
        self.assertEqual(size, len(self.body))

    def test_the_relayed_body_is_the_sandbox_body(self):
        response = self.client.get("/get", query_string={"fileName": "a1"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.get_data()), json.loads(self.body))
        self.assertTrue(response.content_type.startswith("application/json"))

    def test_a_sandbox_error_is_still_reported_as_a_load_error(self):
        failing = FakeSandboxResponse(b'{"error": "KeyError"}')
        failing.status_code = 404
        failing.ok = False

        def raise_for_status():
            raise RuntimeError("404 Client Error: NOT FOUND")

        failing.raise_for_status = raise_for_status
        with unittest.mock.patch.object(routes, "_sandbox_call", lambda *a, **k: failing):
            response = self.client.get("/get", query_string={"fileName": "a1"})

        self.assertEqual(response.status_code, 500)
        self.assertIn("Error loading artifact: 404 Client Error", response.get_data(as_text=True))

    def test_a_read_the_sandbox_refused_is_answered_with_the_refusals_message(self):
        """The sandbox refuses a read when its isolated runner cannot start:
        503 ``runner-unavailable``, with a message saying why. ``/get`` and
        ``/get-preview`` answer that message after their own words, at 500
        as for any failed read, and not the status line of the sandbox's
        reply, which names the sandbox's address."""
        message = (
            "Node code cannot run now: Curio could not start its isolated runner. "
            "Try again in a moment, or tell the server's administrator."
        )
        body = json.dumps({"error": "runner-unavailable", "message": message, "fileName": "a1"}).encode("utf-8")

        def refusing(*_args, **_kwargs):
            refused = FakeSandboxResponse(body)
            refused.status_code = 503
            refused.ok = False

            def raise_for_status():
                raise RuntimeError(
                    "503 Server Error: SERVICE UNAVAILABLE for url: http://127.0.0.1:5003/get?fileName=a1"
                )

            refused.raise_for_status = raise_for_status
            return refused

        for route, words in (("/get", "Error loading artifact"), ("/get-preview", "Error loading preview")):
            with unittest.mock.patch.object(routes, "_sandbox_call", refusing):
                response = self.client.get(route, query_string={"fileName": "a1"})
            answer = response.get_data(as_text=True)

            self.assertEqual(response.status_code, 500, f"{route}: {answer}")
            self.assertEqual(answer, f"{words}: {message}", f"{route} did not answer with the refusal's message")
            self.assertNotIn("127.0.0.1", answer, f"{route} named the sandbox's address")

    def _replying(self, status, body):
        """A sandbox call answered with *status* and the JSON *body*, whose
        status line names the sandbox's address, as ``requests`` words it."""
        payload = json.dumps(body).encode("utf-8")

        def call(*_args, **_kwargs):
            reply = FakeSandboxResponse(payload)
            reply.status_code = status
            reply.ok = False

            def raise_for_status():
                raise RuntimeError(f"{status} Error for url: http://127.0.0.1:5003/get?fileName=a1")

            reply.raise_for_status = raise_for_status
            return reply

        return call

    def test_a_read_refused_for_its_json_is_answered_with_the_refusals_message(self):
        """The sandbox refuses a dict or list output whose JSON holds more
        than it reads, 400 ``too-large``, or whose JSON it cannot
        decompress, 500 ``unreadable``, with a message saying so. ``/get``
        and ``/get-preview`` answer that message after their own words, at
        500, and not the status line of the sandbox's reply."""
        refusals = (
            (400, "too-large", "This output holds more than 256 MiB of JSON, more than Curio reads."),
            (500, "unreadable",
             "Could not decompress this output to read it: a1.json.zlib ends before its compressed JSON does"),
        )
        for status, code, message in refusals:
            body = {"error": code, "message": message, "fileName": "a1"}
            for route, words in (("/get", "Error loading artifact"), ("/get-preview", "Error loading preview")):
                with unittest.mock.patch.object(routes, "_sandbox_call", self._replying(status, body)):
                    response = self.client.get(route, query_string={"fileName": "a1"})
                answer = response.get_data(as_text=True)

                self.assertEqual((response.status_code, answer), (500, f"{words}: {message}"), f"{route}, {code}")

    def test_a_read_that_failed_otherwise_is_answered_without_its_words(self):
        """Any other failed read, whose answer holds its exception's words
        and its traceback, is answered as a failed read alone, naming no
        address."""
        body = {
            "error": "RuntimeError", "message": "the read failed", "fileName": "a1",
            "traceback": "Traceback (most recent call last): the read failed",
        }
        with unittest.mock.patch.object(routes, "_sandbox_call", self._replying(500, body)):
            response = self.client.get("/get", query_string={"fileName": "a1"})
        answer = response.get_data(as_text=True)

        self.assertEqual(
            (response.status_code, answer.startswith("Error loading artifact: "), "the read failed" in answer),
            (500, True, False),
            answer,
        )
        self.assertNotIn("127.0.0.1", answer, "the answer named the sandbox's address")

    def _failing(self, status, reason, url):
        """A sandbox call answered with *status* and no refusal of the
        sandbox's own, whose status line, as ``requests`` words it, names
        *url*: the sandbox's address and what the read was asked with."""
        payload = json.dumps({"error": "KeyError", "fileName": "a1"}).encode("utf-8")
        kind = "Client" if status < 500 else "Server"

        def call(*_args, **_kwargs):
            reply = FakeSandboxResponse(payload)
            reply.status_code = status
            reply.ok = False
            reply.url = url

            def raise_for_status():
                raise requests.HTTPError(f"{status} {kind} Error: {reason} for url: {url}")

            reply.raise_for_status = raise_for_status
            return reply

        return call

    def test_any_other_failed_read_is_answered_with_its_status_in_words_and_the_log_keeps_the_rest(self):
        """A read that failed with no refusal of the sandbox's own is answered
        with its status alone, in words, at 500. What the sandbox was asked,
        at which address, stays in the backend's log."""
        url = "http://127.0.0.1:5003/get?fileName=a1&savedPath=/srv/x/a1.json.zlib"
        failures = ((404, "NOT FOUND", "404 Client Error"), (500, "INTERNAL SERVER ERROR", "500 Server Error"))
        for status, reason, words in failures:
            for route, prefix in (("/get", "Error loading artifact"), ("/get-preview", "Error loading preview")):
                log = io.StringIO()
                with unittest.mock.patch.object(routes, "_sandbox_call", self._failing(status, reason, url)), \
                        contextlib.redirect_stdout(log):
                    response = self.client.get(route, query_string={"fileName": "a1"})
                answer = response.get_data(as_text=True)

                self.assertEqual((response.status_code, answer), (500, f"{prefix}: {words}"), f"{route}, {status}")
                self.assertEqual([part for part in ("127.0.0.1", "savedPath", "/srv/") if part in answer], [], route)
                self.assertIn(url, log.getvalue(), f"{route}, {status}: the backend's log does not keep the URL")

    def test_a_sandbox_that_cannot_be_reached_is_answered_without_its_address(self):
        """A read whose sandbox cannot be reached answers 502 in words that
        name the route the read was asked on, and not the sandbox's address,
        which the backend's log keeps."""
        address = f"{sandbox_client.api_address}:{sandbox_client.api_port}"
        unreachable = unittest.mock.Mock()
        unreachable.get.side_effect = requests.ConnectionError(f"{address}/get could not be reached")
        log = io.StringIO()
        with unittest.mock.patch.object(routes, "_sandbox_call", _SANDBOX_CALL), \
                unittest.mock.patch.object(sandbox_client, "_sandbox_session", unreachable), \
                contextlib.redirect_stdout(log):
            response = self.client.get("/get", query_string={"fileName": "a1"})
        body = response.get_json()

        self.assertEqual((response.status_code, body["error"]), (502, "sandbox_unreachable"), body)
        self.assertEqual([part for part in (address, sandbox_client.api_address) if part in body["message"]], [])
        self.assertIn(address, log.getvalue(), "the backend's log does not keep the sandbox's address")

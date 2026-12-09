"""The errors route, the backend exception hook, and the browser ingest.

The 404 exclusion below is the one worth reading. Every routing refusal flows
through `handle_http_exception`, so hooking that handler would fill the log
with 404s and bury the faults it exists to surface. #279 already fixed the
mirror image of this bug (refusals being logged as 500s).
"""

import json
import socket

from utk_curio.backend.app.monitor import errors, routes

#: A file on a host the address check refuses, the private address its
#: lookup gives, and a public address (as ``test_agents/test_egress.py``'s)
#: for a check that passes. Constants, so no line of a route's traceback
#: holds the address.
_REFUSED_URL = "https://files.example.org/data.csv"
_REFUSED_HOST = "files.example.org"
_PRIVATE_ADDRESS = "10.213.17.44"
_PUBLIC_ADDRESS = "93.184.216.34"
#: What a refusal of that host's address says.
_REFUSAL = f"host '{_REFUSED_HOST}' resolves to a non-public address - refused"
_PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy")


def _hold_the_clock(monkeypatch, start):
    """The rate limiter's clock, read from a list the test moves by hand."""
    clock = [start]
    monkeypatch.setattr(routes.time, "monotonic", lambda: clock[0])
    return clock


def _post_reports(client, count, first=0, address="127.0.0.1"):
    """Post *count* browser reports from one address.

    Each has its own message, because identical reports inside a minute
    collapse into one entry.
    """
    for i in range(first, first + count):
        client.post("/api/monitor/errors/client", json={"message": f"m{i}"},
                    environ_base={"REMOTE_ADDR": address})


class TestErrorsRoute:
    def test_an_empty_instance_returns_an_empty_list(self, client):
        body = client.get("/api/monitor/errors").get_json()
        assert body["errors"] == []
        assert body["serverWindow"] == errors.SERVER_WINDOW
        assert body["clientWindow"] == errors.CLIENT_WINDOW
        assert body["droppedClient"] == 0

    def test_entries_carry_the_documented_fields(self, client):
        errors.record("node", summary="KeyError: 'x'", detail="Traceback...",
                      context={"nodeType": "pkg/node"})
        entry = client.get("/api/monitor/errors").get_json()["errors"][0]
        assert entry["source"] == "node"
        assert entry["summary"] == "KeyError: 'x'"
        assert entry["detail"] == "Traceback..."
        assert entry["context"]["nodeType"] == "pkg/node"
        assert entry["count"] == 1

    def test_sandbox_entries_are_merged_in(self, client, monkeypatch):
        monkeypatch.setattr(routes, "_sandbox_monitor", lambda: {
            "errorWindow": 50,
            "errors": [{"at": "2099-01-01T00:00:00Z", "source": "sandbox",
                        "summary": "killed at 4096 MB", "detail": "",
                        "context": {}, "count": 1}],
        })
        body = client.get("/api/monitor/errors").get_json()
        assert body["sandboxWindow"] == 50
        assert body["errors"][0]["source"] == "sandbox"

    def test_an_unreachable_sandbox_still_returns_local_errors(self, client):
        errors.record("backend", summary="local failure")
        body = client.get("/api/monitor/errors").get_json()
        assert [e["summary"] for e in body["errors"]] == ["local failure"]
        assert body["sandboxWindow"] is None


class TestBackendExceptionHook:
    def test_an_unhandled_exception_is_logged(self, app, client):
        @app.route("/__boom__")
        def boom():
            raise RuntimeError("deliberate")

        client.get("/__boom__")

        entries = client.get("/api/monitor/errors").get_json()["errors"]
        assert len(entries) == 1
        assert entries[0]["source"] == "backend"
        assert "RuntimeError" in entries[0]["summary"]
        assert "/__boom__" in entries[0]["summary"]
        # The traceback is the reason this feature exists; it must be intact.
        assert "deliberate" in entries[0]["detail"]

    def test_a_404_is_not_logged(self, client):
        """Routing refusals are normal outcomes, not faults.

        They arrive through handle_http_exception, which is deliberately NOT
        hooked. If this starts failing, someone has hooked it, and the error
        log is about to become a 404 feed.
        """
        client.get("/no/such/route")
        assert client.get("/api/monitor/errors").get_json()["errors"] == []

    def test_a_403_is_not_logged(self, client):
        client.get("/")  # the root route aborts with 403
        assert client.get("/api/monitor/errors").get_json()["errors"] == []

    @staticmethod
    def _a_refusal_answered_and_logged(client, path: str) -> None:
        """The request to *path*, whose egress request the address check
        refuses, answers 500 with the refusal's words, the host and the
        policy's reason, and the error log has one entry naming the route
        and the refusal, its traceback ending in those words. None of them
        holds the address."""
        res = client.get(path)
        assert res.status_code == 500, res.get_data(as_text=True)
        assert res.get_json() == {"error": _REFUSAL}
        entries = client.get("/api/monitor/errors").get_json()["errors"]
        assert len(entries) == 1, entries
        summary, detail = entries[0]["summary"], entries[0]["detail"]
        assert entries[0]["source"] == "backend"
        assert path in summary and "EgressRefused" in summary, summary
        assert detail.rstrip().endswith(_REFUSAL), detail
        assert _PRIVATE_ADDRESS not in summary and _PRIVATE_ADDRESS not in detail, detail

    def test_a_refusal_at_the_urls_check_is_answered_with_its_words_and_no_address(
        self, app, client, monkeypatch,
    ):
        """No live route lets an egress refusal reach the catch-all today, so
        this route of the test's own makes one: the URL's own check refuses,
        its lookup giving a private address, and the route leaves the
        refusal to the catch-all."""
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.app.common import egress_policy

        @app.route("/__refused_at_the_check__")
        def refused_at_the_check():
            return egress.fetch(_REFUSED_URL).body

        def _lookup(host):
            if host == _REFUSED_HOST:
                return [_PRIVATE_ADDRESS]
            raise OSError(f"no stand-in answer for {host}")

        monkeypatch.setattr(egress_policy, "_default_resolver", _lookup)
        self._a_refusal_answered_and_logged(client, "/__refused_at_the_check__")

    def test_a_refusal_at_the_connections_own_lookup_is_answered_with_its_words_and_no_address(
        self, app, client, monkeypatch,
    ):
        """The same for a refusal of the lookup the request's connection
        makes as it dials: the URL's check passes, its lookup giving a
        public address, and the connection's lookup gives a private one, so
        nothing is dialled."""
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.app.common import egress_policy

        @app.route("/__refused_at_the_connection__")
        def refused_at_the_connection():
            return egress.fetch(_REFUSED_URL).body

        guarded_lookup = socket.getaddrinfo

        def _connections_lookup(host, port, *args, **kwargs):
            if host == _REFUSED_HOST:
                return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (_PRIVATE_ADDRESS, port or 0))]
            return guarded_lookup(host, port, *args, **kwargs)

        for name in _PROXIES:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: [_PUBLIC_ADDRESS])
        monkeypatch.setattr(socket, "getaddrinfo", _connections_lookup)
        self._a_refusal_answered_and_logged(client, "/__refused_at_the_connection__")


class TestClientIngest:
    def test_a_browser_report_shows_up_as_a_client_error(self, client):
        client.post("/api/monitor/errors/client", json={
            "message": "TypeError: x is not a function",
            "stack": "at render (bundle.js:1)",
            "url": "http://localhost:8080/monitor",
            "userAgent": "TestBrowser/1.0",
        })
        entry = client.get("/api/monitor/errors").get_json()["errors"][0]
        assert entry["source"] == "client"
        assert entry["summary"] == "TypeError: x is not a function"
        assert entry["detail"] == "at render (bundle.js:1)"

    def test_client_spam_cannot_evict_a_server_error(self, client):
        """The reason the two windows are separate.

        This endpoint is unauthenticated. If a browser report could push a real
        failure out of the window, anyone could erase the error log by posting
        junk at it.
        """
        errors.record("node", summary="the real failure")
        for i in range(errors.CLIENT_WINDOW * 3):
            errors.record("client", summary=f"spam {i}")

        summaries = [e["summary"] for e in
                     client.get("/api/monitor/errors").get_json()["errors"]]
        assert "the real failure" in summaries

    def test_an_oversized_body_is_refused_and_counted(self, client):
        response = client.post(
            "/api/monitor/errors/client",
            data=json.dumps({"message": "x" * (routes.MAX_CLIENT_REPORT_BYTES + 100)}),
            content_type="application/json",
        )
        assert response.status_code == 204
        body = client.get("/api/monitor/errors").get_json()
        assert body["errors"] == []
        assert body["droppedClient"] == 1

    def test_message_and_stack_are_capped(self, client):
        # Under the 16KB body cap, over both per-field caps: this exercises the
        # truncation rather than the refusal the previous test covers.
        client.post("/api/monitor/errors/client", json={
            "message": "m" * 2500, "stack": "s" * 8500,
        })
        entry = client.get("/api/monitor/errors").get_json()["errors"][0]
        assert len(entry["summary"]) == routes.MAX_CLIENT_MESSAGE_CHARS
        assert len(entry["detail"]) == routes.MAX_CLIENT_STACK_CHARS

    def test_a_malformed_body_still_answers_204(self, client):
        response = client.post("/api/monitor/errors/client",
                               data="not json at all",
                               content_type="application/json")
        assert response.status_code == 204

    def test_an_empty_report_is_dropped_rather_than_logged(self, client):
        client.post("/api/monitor/errors/client", json={})
        body = client.get("/api/monitor/errors").get_json()
        assert body["errors"] == []
        assert body["droppedClient"] == 1

    def test_the_rate_limiter_stops_a_flood(self, client, monkeypatch):
        _hold_the_clock(monkeypatch, 1000.0)
        for i in range(30):
            client.post("/api/monitor/errors/client", json={"message": f"m{i}"})

        body = client.get("/api/monitor/errors").get_json()
        # Ten per address per minute; the rest are counted, not stored.
        assert len(body["errors"]) == 10
        assert body["droppedClient"] == 20

    def test_a_burst_across_a_minute_boundary_stops_at_the_limit(self, client, monkeypatch):
        clock = _hold_the_clock(monkeypatch, 59.5)
        _post_reports(client, 10)
        clock[0] = 60.5  # one second later, in the next minute
        _post_reports(client, 10, first=10)

        body = client.get("/api/monitor/errors").get_json()
        assert len(body["errors"]) == 10
        assert body["droppedClient"] == 10

    def test_the_allowance_refills_at_ten_a_minute(self, client, monkeypatch):
        clock = _hold_the_clock(monkeypatch, 1000.0)
        _post_reports(client, 11)  # ten stored, one dropped
        clock[0] += 6.5  # six seconds earn one report
        _post_reports(client, 2, first=11)  # one stored, one dropped
        clock[0] += 60  # a quiet minute earns all ten back
        _post_reports(client, 11, first=13)  # ten stored, one dropped

        body = client.get("/api/monitor/errors").get_json()
        assert len(body["errors"]) == 21
        assert body["droppedClient"] == 3

    def test_a_looping_browser_leaves_other_addresses_their_allowance(self, client, monkeypatch):
        """Its refused reports spend nothing from the ceiling all addresses share."""
        _hold_the_clock(monkeypatch, 1000.0)
        _post_reports(client, 120)
        _post_reports(client, 10, first=120, address="10.0.0.2")

        body = client.get("/api/monitor/errors").get_json()
        assert len(body["errors"]) == 20
        assert body["droppedClient"] == 110

    def test_the_global_ceiling_stops_a_spread_out_flood(self, client, monkeypatch):
        _hold_the_clock(monkeypatch, 1000.0)
        for n in range(11):
            _post_reports(client, 10, first=10 * n, address=f"10.0.1.{n}")

        body = client.get("/api/monitor/errors").get_json()
        # A hundred a minute from all addresses together.
        assert body["droppedClient"] == 10

    def test_addresses_quiet_for_a_minute_are_forgotten(self, client, monkeypatch):
        """The endpoint is public, so the table of addresses must not grow forever."""
        clock = _hold_the_clock(monkeypatch, 1000.0)
        for n in range(5):
            _post_reports(client, 1, first=n, address=f"10.0.2.{n}")
        clock[0] = 1059.0
        _post_reports(client, 10, first=5, address="10.0.2.0")
        clock[0] = 1061.0
        _post_reports(client, 1, first=15, address="10.0.3.1")

        assert set(routes._client_reports.per_address) == {"10.0.2.0", "10.0.3.1"}
        # The address kept is still held to its allowance.
        _post_reports(client, 1, first=16, address="10.0.2.0")
        assert client.get("/api/monitor/errors").get_json()["droppedClient"] == 1

    def test_the_endpoint_never_answers_anything_a_caller_would_retry(self, client):
        """A window.onerror handler must not be able to start a request loop."""
        for payload in ({}, {"message": "ok"}, {"message": "x" * 99999}):
            response = client.post("/api/monitor/errors/client", json=payload)
            assert response.status_code == 204
            assert response.get_data() == b""

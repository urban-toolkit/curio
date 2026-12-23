"""The transport: the fixture one, and how the real one is selected.

The fixture transport is the mechanism that lets the whole backend stack run
under test without a socket, so its own guarantees are worth pinning: an exact
lookup, a loud miss, and a refusal to activate anywhere that is not a test rig.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, quote_plus, unquote

import pytest

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.discovery.application import source_checks
from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge
from utk_curio.backend.app.discovery.infrastructure import transport as T
from utk_curio.backend.tests._support.peers import as_urllib3_reads, connected_to
from utk_curio.backend.tests._support.short_keys import SHORT, WHOLE, WITHIN, forms, pieces_word
from utk_curio.common import redaction

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def corpus(tmp_path):
    """A tiny hand-built corpus, so these tests do not depend on the recorded one."""
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "ok.json").write_text('{"hello": "world"}', encoding="utf-8")
    (tmp_path / "p" / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    with zipfile.ZipFile(tmp_path / "p" / "tiles.zip", "w") as tiles:
        tiles.writestr("0a.jpg", b"\xff\xd8 the first tile")
        tiles.writestr("0b.png", b"\x89PNG the second")
    (tmp_path / "index.json").write_text(
        json.dumps(
            {
                "https://portal.example/ok": {
                    "file": "p/ok.json",
                    "status": 200,
                    "headers": {"Content-Type": "application/json"},
                },
                "https://portal.example/data.csv": {
                    "file": "p/data.csv",
                    "status": 200,
                    "headers": {"Content-Type": "text/csv", "Content-Length": "8"},
                },
                "https://portal.example/huge": {
                    "file": "p/data.csv",
                    "status": 200,
                    "headers": {"Content-Length": "999999999"},
                },
                "https://portal.example/boom": {"status": 500, "file": "p/ok.json"},
                "https://portal.example/slow": {"error": "timeout"},
                "https://portal.example/toobig": {"error": "too-large"},
                "https://portal.example/tile?x=0": {
                    "file": "p/tiles.zip",
                    "member": "0a.jpg",
                    "status": 200,
                    "headers": {"Content-Type": "image/jpeg", "Content-Length": "17"},
                },
                "https://portal.example/tile?x=1": {
                    "file": "p/tiles.zip",
                    "member": "0b.png",
                    "status": 200,
                    "headers": {"Content-Type": "image/png"},
                },
                "https://portal.example/tile?x=2": {"file": "p/tiles.zip", "member": "0c.jpg", "status": 200},
                "https://portal.example/tile?x=3": {"file": "p/lost.zip", "member": "0a.jpg", "status": 200},
                "https://portal.example/tile?x=4": {"file": "p/data.csv", "member": "0a.jpg", "status": 200},
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


class TestFixtureLookup:
    def test_an_exact_url_returns_the_recorded_body(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        assert json.loads(t.json_get("https://portal.example/ok")) == {"hello": "world"}

    def test_it_records_every_url_asked_for(self, corpus):
        """So a test can assert a cached search issued ZERO requests, which is
        otherwise unobservable."""
        t = T.FixtureDiscoveryTransport(corpus)
        t.json_get("https://portal.example/ok")
        t.json_get("https://portal.example/ok")
        assert t.calls == ["https://portal.example/ok"] * 2

    def test_a_miss_names_the_url_and_how_to_record_it(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(T.FixtureMissing) as exc:
            t.json_get("https://portal.example/never")
        assert "https://portal.example/never" in str(exc.value)
        assert "record_discovery_fixtures" in str(exc.value)

    def test_a_missing_index_is_refused_at_construction(self, tmp_path):
        with pytest.raises(T.DiscoveryTransportError, match="no fixture index"):
            T.FixtureDiscoveryTransport(tmp_path)

    def test_a_recorded_error_status_behaves_like_the_real_one(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(T.DiscoveryTransportError, match="500"):
            t.json_get("https://portal.example/boom")

    def test_a_recorded_transport_error_raises(self, corpus):
        """This is how the federated partial-failure path gets a deterministic
        failing leg instead of being mocked at a higher level."""
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(T.DiscoveryTransportError, match="timeout"):
            t.json_get("https://portal.example/slow")

    @pytest.mark.parametrize("url, unanswered", [
        ("https://portal.example/boom", True),
        ("https://portal.example/slow", True),
        ("https://portal.example/never", False),
    ])
    def test_a_recorded_failure_says_whether_the_portal_answered(self, corpus, url, unanswered):
        """As the real transport says it: a recorded 500 and a recorded
        transport error are no answer this time. A URL the corpus never
        recorded is no transport failure, so a describe of a resource the
        corpus does not hold is refused, as a portal's 404 is."""
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(T.DiscoveryTransportError) as raised:
            t.json_get(url)
        assert raised.value.unanswered is unanswered, raised.value


class TestFixtureDownload:
    def test_it_writes_to_the_sink_and_hashes(self, corpus):
        import hashlib

        t = T.FixtureDiscoveryTransport(corpus)
        got = []
        result = t.download("https://portal.example/data.csv", got.append, max_bytes=1024)
        assert b"".join(got) == b"a,b\n1,2\n"
        assert result.sha256 == hashlib.sha256(b"a,b\n1,2\n").hexdigest()
        assert result.content_type == "text/csv"

    def test_a_declared_length_over_the_bound_refuses_before_any_bytes(self, corpus):
        """The real transport refuses on Content-Length before reading a body,
        so the fixture one must too or that branch is never exercised."""
        t = T.FixtureDiscoveryTransport(corpus)
        got = []
        with pytest.raises(DownloadTooLarge, match="declares"):
            t.download("https://portal.example/huge", got.append, max_bytes=16)
        assert got == []

    def test_an_oversized_body_is_refused_too(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(DownloadTooLarge):
            t.download("https://portal.example/data.csv", lambda b: None, max_bytes=2)

    def test_a_recorded_too_large_entry_raises_the_typed_error(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(DownloadTooLarge):
            t.download("https://portal.example/toobig", lambda b: None, max_bytes=1024)

    def test_an_answer_kept_in_a_zip_with_others_comes_back_by_its_exact_address(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        first, second = [], []
        result = t.download("https://portal.example/tile?x=0", first.append, max_bytes=1024)
        t.download("https://portal.example/tile?x=1", second.append, max_bytes=1024)
        assert (first, second) == ([b"\xff\xd8 the first tile"], [b"\x89PNG the second"])
        assert (result.content_type, result.bytes_written) == ("image/jpeg", 17)
        with pytest.raises(T.FixtureMissing):
            t.download("https://portal.example/tile?x=0&y=0", first.append, max_bytes=1024)

    def test_an_answer_in_a_zip_is_held_to_the_bound_too(self, corpus):
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(DownloadTooLarge):
            t.download("https://portal.example/tile?x=1", lambda b: None, max_bytes=14)

    @pytest.mark.parametrize("url, lost", [
        ("https://portal.example/tile?x=2", "0c.jpg could not be read from"),
        ("https://portal.example/tile?x=3", "lost.zip"),
        ("https://portal.example/tile?x=4", "not a zip file"),
    ], ids=["no such member", "no such zip", "no zip at all"])
    def test_a_zip_that_does_not_hold_the_answer_is_a_loud_miss(self, corpus, url, lost):
        """Named with the URL, and with how to record it, as a URL the corpus
        never recorded is."""
        t = T.FixtureDiscoveryTransport(corpus)
        got = []
        with pytest.raises(T.FixtureMissing) as missed:
            t.download(url, got.append, max_bytes=1024)
        assert got == []
        for word in (url, lost, "record_discovery_fixtures"):
            assert word in str(missed.value)

    def test_the_server_ceiling_still_applies(self, corpus, monkeypatch):
        """A caller may ask for more than the server allows; it does not get it."""
        monkeypatch.setattr(T, "MAX_DISCOVERY_DOWNLOAD_BYTES", 4)
        t = T.FixtureDiscoveryTransport(corpus)
        with pytest.raises(DownloadTooLarge):
            t.download("https://portal.example/data.csv", lambda b: None, max_bytes=10 ** 9)


class TestSelection:
    def test_without_the_env_var_the_real_transport_is_built(self, monkeypatch):
        monkeypatch.delenv(T.ENV_FIXTURES, raising=False)
        assert isinstance(T.build_transport(), T.HttpDiscoveryTransport)

    def test_with_the_env_var_in_a_test_rig_the_fixture_one_is_built(self, monkeypatch, corpus):
        monkeypatch.setenv(T.ENV_FIXTURES, str(corpus))
        monkeypatch.setenv("CURIO_TESTING", "1")
        assert isinstance(T.build_transport(), T.FixtureDiscoveryTransport)

    def test_it_refuses_to_serve_fixtures_outside_a_test_rig(self, monkeypatch, corpus):
        """Double-gated exactly as app/testing/routes.py is, and checked at CALL
        time rather than import, so a stray env var on a real deployment cannot
        quietly start serving stale recordings."""
        monkeypatch.setenv(T.ENV_FIXTURES, str(corpus))
        monkeypatch.delenv("CURIO_TESTING", raising=False)
        with pytest.raises(T.DiscoveryTransportError, match="not a test rig"):
            T.build_transport()

    def test_the_metadata_bound_is_bigger_than_the_agent_one(self):
        """Portal metadata is not prompt text. GeoSampa's capabilities document
        is 425 KB and a CKAN package_search routinely passes 256 KiB."""
        from utk_curio.backend.app.agents.infrastructure import egress

        assert T.MAX_METADATA_BYTES > egress.MAX_BODY_BYTES
        assert T.MAX_METADATA_BYTES == 1024 * 1024


class TestCredentialHandling:
    def test_a_credential_becomes_a_header_and_nothing_else(self):
        assert T._merge(None, "X-App-Token:secret") == {"X-App-Token": "secret"}

    def test_no_credential_adds_no_header(self):
        assert T._merge({"Accept": "application/json"}, None) == {"Accept": "application/json"}

    def test_a_malformed_credential_is_dropped_rather_than_sent_raw(self):
        """Sending a half-parsed secret as a header NAME would put it somewhere
        it could be logged."""
        assert T._merge(None, "no-colon-here") == {}
        assert T._merge(None, ":novalue") == {}


class TestTheCorpusAnswersWhatTheAppAsks:
    """A recording is only useful at the limit a real request carries.

    Socrata, CKAN and ArcGIS all put the page size in the request URL, and the
    corpus is keyed on the exact URL. So a corpus recorded at one limit is
    simply absent when the app asks at another, and the symptom is not an
    error anyone reads: the browser renders "nothing matches" and the test
    that only checks the page loaded still passes. That is how this went
    unnoticed until the browser specs ran for the first time.
    """

    def test_the_recorder_records_at_the_limit_the_app_uses(self):
        import ast
        from pathlib import Path

        from utk_curio.backend.app.discovery.service import DEFAULT_SEARCH_LIMIT

        recorder = (
            Path(__file__).resolve().parents[4] / "scripts" / "record_discovery_fixtures.py"
        )
        tree = ast.parse(recorder.read_text(encoding="utf-8"))
        limits = [
            kw.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "SearchQuery"
            for kw in node.keywords
            if kw.arg == "limit"
        ]
        assert limits, "the recorder no longer passes a limit - check it still records at the app's"
        for value in limits:
            assert isinstance(value, ast.Name) and value.id == "DEFAULT_SEARCH_LIMIT", (
                "the recorder must record at the app's own default, not a literal: "
                "a corpus at any other limit answers a question the app never asks"
            )
        assert DEFAULT_SEARCH_LIMIT == 20

    def test_every_shipped_search_is_recorded_at_that_limit(self):
        """And the corpus on disk actually holds those recordings."""
        from pathlib import Path
        from urllib.parse import parse_qs

        from utk_curio.backend.app.discovery.service import DEFAULT_SEARCH_LIMIT

        index = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "index.json").read_text(
                encoding="utf-8"
            )
        )
        # Each portal's search, with its API's word for the page size.
        wanted = {
            "https://data.cityofchicago.org/api/catalog/v1": "limit",
            "https://ckan.publishing.service.gov.uk/api/3/action/package_search": "rows",
            "https://hub.arcgis.com/api/search/v1/collections/dataset/items": "limit",
        }
        for search, word in wanted.items():
            sizes = [parse_qs(url.partition("?")[2]).get(word) for url in index if url.partition("?")[0] == search]
            assert [str(DEFAULT_SEARCH_LIMIT)] in sizes, (
                f"no recorded search of {search} carries {word}={DEFAULT_SEARCH_LIMIT}: it is "
                "recorded at a page size the app never requests"
            )


class _Wire:
    """The egress session's request (``egress._session_request``) for the
    real transport: answers by URL, from a public peer, and records what each
    hop sent. No socket is opened."""

    def __init__(self, routes):
        self.routes = routes
        self.sent = []

    def __call__(self, method, url, **kwargs):
        self.sent.append((url, dict(kwargs.get("headers") or {})))
        status, headers, body = self.routes[url]
        return _FakeResponse(status, headers, body)


class _FakeResponse:
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = dict(headers)
        self.raw = connected_to(body=body)

    def close(self):
        pass


@pytest.fixture()
def wire(monkeypatch):
    from utk_curio.backend.app.common import egress_policy

    monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: ["93.184.216.34"])

    def _install(routes):
        fake = _Wire(routes)
        monkeypatch.setattr(egress, "_session_request", fake)
        return fake

    return _install


class TestTheRealTransport:
    KEY = "X-App-Token:s3cr3t-value-0123"

    def test_a_listing_page_returns_the_servers_headers(self, wire):
        """The Hugging Face listing follows ``Link: rel="next"``; reading the
        request's own headers instead stopped every listing after page one."""
        link = '<https://portal.example/api/tree?cursor=2>; rel="next"'
        wire({"https://portal.example/api/tree": (200, {"Link": link}, b"[]")})
        body, headers = T.HttpDiscoveryTransport().get_page(
            "https://portal.example/api/tree", credential=self.KEY
        )
        assert body == "[]"
        assert headers["Link"] == link
        assert "s3cr3t-value-0123" not in json.dumps(headers)

    def test_a_listing_redirected_elsewhere_carries_no_key(self, wire):
        fake = wire({
            "https://portal.example/api/x": (302, {"Location": "https://cdn.example/x"}, b""),
            "https://cdn.example/x": (200, {}, b"{}"),
        })
        T.HttpDiscoveryTransport().get_page("https://portal.example/api/x", credential=self.KEY)
        assert fake.sent[0][1]["X-App-Token"] == "s3cr3t-value-0123"
        assert "X-App-Token" not in fake.sent[1][1]

    @pytest.mark.parametrize("status, unanswered", [
        (403, False), (404, False), (408, True), (429, True), (500, True), (503, True),
    ])
    def test_an_error_answer_says_whether_it_was_an_answer(self, wire, status, unanswered):
        """A 404 is the portal's answer; a 408, a 429 or a 5xx is no answer
        this time, which asking again later may get. A Dataset Finder row's
        describe reads which (``proposals.acquire._source_describes``)."""
        url = "https://portal.example/api/views/abcd-1234.json"
        wire({url: (status, {"Content-Type": "application/json"}, b'{"error": true}')})
        with pytest.raises(T.DiscoveryTransportError, match=f"answered {status}") as raised:
            T.HttpDiscoveryTransport().get_page(url)
        assert raised.value.unanswered is unanswered

    @pytest.mark.parametrize("credential", [None, "?key=s3cr3t-value-0123"], ids=["no-key", "query-key"])
    @pytest.mark.parametrize("ask", ["listing", "download"])
    def test_an_answer_that_outlasts_the_deadline_gave_no_answer(self, wire, monkeypatch, ask, credential):
        """A portal whose answer outlasts the request's deadline gave no
        answer this time, which asking again later may get, as a portal
        never reached gave none: said in the deadline's own words."""
        import time

        monkeypatch.setattr(egress, "DEADLINE_S", 0.5)
        monkeypatch.setattr(egress, "DOWNLOAD_DEADLINE_S", 0.5)

        def _slow(method, url, **kwargs):
            time.sleep(1.0)
            return _FakeResponse(200, {"Content-Length": "2"}, b"{}")

        monkeypatch.setattr(egress, "_session_request", _slow)
        live = T.HttpDiscoveryTransport()
        with pytest.raises(T.DiscoveryTransportError, match="deadline") as raised:
            if ask == "listing":
                live.get_page("https://portal.example/api/x", credential=credential)
            else:
                live.download("https://portal.example/file.csv", [].append, max_bytes=100, credential=credential)
        assert raised.value.unanswered is True
        assert "s3cr3t-value-0123" not in str(raised.value)

    @pytest.mark.parametrize("ask", ["listing", "download"])
    def test_an_answer_past_the_deadline_names_its_portal(self, wire, monkeypatch, ask):
        """What a portal past the deadline is told names the portal, as a
        portal never reached is."""
        import time

        monkeypatch.setattr(egress, "DEADLINE_S", 0.5)
        monkeypatch.setattr(egress, "DOWNLOAD_DEADLINE_S", 0.5)

        def _slow(method, url, **kwargs):
            time.sleep(1.0)
            return _FakeResponse(200, {"Content-Length": "2"}, b"{}")

        monkeypatch.setattr(egress, "_session_request", _slow)
        live = T.HttpDiscoveryTransport()
        with pytest.raises(T.DiscoveryTransportError, match="deadline") as raised:
            if ask == "listing":
                live.get_page("https://portal.example/api/x")
            else:
                live.download("https://portal.example/file.csv", [].append, max_bytes=100)
        assert "portal.example" in str(raised.value), str(raised.value)

    def test_a_portal_never_reached_gave_no_answer(self, wire, monkeypatch):
        """``wire`` answers the policy's name lookup; the connection fails."""
        import requests

        def _refused(method, url, **kwargs):
            raise requests.ConnectionError("connection refused")

        monkeypatch.setattr(egress, "_session_request", _refused)
        with pytest.raises(T.DiscoveryTransportError, match="could not reach") as raised:
            T.HttpDiscoveryTransport().get_page("https://portal.example/api/views/abcd-1234.json")
        assert raised.value.unanswered is True

    @pytest.mark.parametrize("status", [401, 403, 404, 500])
    def test_a_download_that_answers_an_error_is_refused(self, wire, status):
        """As the recorded transport refuses one. Returned as a result instead,
        an error page was the file: a portal's JSON error installed as a JSON
        dataset, a CDN's 403 kept as an image."""
        wire({"https://portal.example/file.json": (status, {"Content-Type": "application/json"},
                                                   b'{"error": "not found"}')})
        with pytest.raises(T.DiscoveryTransportError, match=f"answered {status}"):
            T.HttpDiscoveryTransport().download(
                "https://portal.example/file.json", lambda b: None, max_bytes=100
            )

    def test_a_download_redirected_elsewhere_carries_no_key(self, wire):
        fake = wire({
            "https://portal.example/file.csv": (302, {"Location": "https://cdn.example/signed"}, b""),
            "https://cdn.example/signed": (200, {"Content-Length": "8"}, b"a,b\n1,2\n"),
        })
        out = []
        T.HttpDiscoveryTransport().download(
            "https://portal.example/file.csv", out.append, max_bytes=100, credential=self.KEY
        )
        assert b"".join(out) == b"a,b\n1,2\n"
        assert fake.sent[0][1]["X-App-Token"] == "s3cr3t-value-0123"
        assert "X-App-Token" not in fake.sent[1][1]

    #: A fake key with characters a URL escapes, sent as a query key or a header.
    ESCAPED = "s3cr3t+value/0123=="
    CREDENTIALS = [f"?key={ESCAPED}", f"X-App-Token:{ESCAPED}"]

    @pytest.mark.parametrize("credential", CREDENTIALS, ids=["query-key", "header-key"])
    def test_a_listing_never_follows_a_redirect_elsewhere_whose_url_carries_its_key(self, wire, credential):
        url = "https://portal.example/api/x"
        sent = T._keyed(url, credential)[0]
        elsewhere = f"https://cdn.example/x?k={quote_plus(self.ESCAPED)}"
        fake = wire({sent: (302, {"Location": elsewhere}, b""), elsewhere: (200, {}, b"{}")})
        with pytest.raises(egress.EgressRefused):
            T.HttpDiscoveryTransport().get_page(url, credential=credential)
        assert [hop[0] for hop in fake.sent] == [sent]

    @pytest.mark.parametrize("credential", CREDENTIALS, ids=["query-key", "header-key"])
    def test_a_download_never_follows_a_redirect_elsewhere_whose_url_carries_its_key(self, wire, credential):
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, credential)[0]
        elsewhere = f"https://cdn.example/signed?k={quote_plus(self.ESCAPED)}"
        fake = wire({sent: (302, {"Location": elsewhere}, b""),
                     elsewhere: (200, {"Content-Length": "8"}, b"a,b\n1,2\n")})
        with pytest.raises(egress.EgressRefused):
            T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=credential)
        assert [hop[0] for hop in fake.sent] == [sent]

    def test_a_query_key_follows_a_redirect_on_its_own_origin(self, wire):
        url = "https://portal.example/api/x"
        credential = f"?key={self.ESCAPED}"
        sent = T._keyed(url, credential)[0]
        moved = sent.replace("/api/x?", "/api/x/?")
        fake = wire({sent: (301, {"Location": moved}, b""), moved: (200, {}, b"{}")})
        body = T.HttpDiscoveryTransport().get_page(url, credential=credential)[0]
        assert body == "{}"
        assert [hop[0] for hop in fake.sent] == [sent, moved]


#: A fake key with characters a URL escapes.
SECRET = "s3cr3t+value/0123=="
#: The key sent as a query key, or in a header.
CREDENTIALS = {"query key": f"?key={SECRET}", "header key": f"X-App-Token:{SECRET}"}
#: How a text may write the key: as written, escaped once or twice as a URL
#: escapes it, or each character in JSON's escape of four hex digits.
FORMS = {
    "as written": lambda value: value,
    "escaped once": lambda value: quote(value, safe=""),
    "escaped twice": lambda value: quote(quote(value, safe=""), safe=""),
    "in json escapes": lambda value: "".join(chr(92) + "u" + format(ord(c), "04x") for c in value),
}
_JSON_ESCAPE = re.compile(re.escape(chr(92)) + "u([0-9a-fA-F]{4})")


def _holds_a_part(text: str, value: str) -> bool:
    """Whether *text* holds a run of 8 characters of *value*, as written, or
    once its URL escapes (up to three times) and JSON escapes are read."""
    readings = [text]
    for _ in range(3):
        readings.append(unquote(readings[-1]))
    readings += [unquote(_JSON_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), reading)) for reading in readings]
    return any(value[at:at + 8] in reading for reading in readings for at in range(len(value) - 7))


class TestNoKeyInWhatTheTransportSays:
    """A source's key, a query key or a header key, is taken out of every
    text the transport hands back, in each form a URL or JSON writes it: a
    listing's error, a download's error, a download's final URL after a
    redirect on the source's own origin, which carries the key, the final
    URL the caller's look before the body gets, and that look's refusal."""

    @pytest.mark.parametrize("form", list(FORMS))
    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_an_error_holds_no_part_of_the_key(self, wire, monkeypatch, credential, form):
        import requests

        def _refused(method, url, **kwargs):
            raise requests.ConnectionError(f"Max retries exceeded with url: /login?next={FORMS[form](SECRET)}")

        monkeypatch.setattr(egress, "_session_request", _refused)
        live = T.HttpDiscoveryTransport()
        with pytest.raises(T.DiscoveryTransportError) as listing:
            live.get_page("https://portal.example/api/x", credential=CREDENTIALS[credential])
        with pytest.raises(T.DiscoveryTransportError) as download:
            live.download("https://portal.example/file.csv", [].append, max_bytes=100,
                          credential=CREDENTIALS[credential])
        assert str(listing.value).startswith("could not reach portal.example")
        assert str(download.value).startswith("could not download from portal.example")
        assert not _holds_a_part(str(listing.value), SECRET), str(listing.value)
        assert not _holds_a_part(str(download.value), SECRET), str(download.value)

    @pytest.mark.parametrize("form", list(FORMS))
    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_a_downloads_final_url_holds_no_part_of_the_key(self, wire, credential, form):
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        moved = f"https://portal.example/moved?next={FORMS[form](SECRET)}"
        wire({sent: (302, {"Location": moved}, b""), moved: (200, {"Content-Length": "8"}, b"a,b\n1,2\n")})
        result = T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100,
                                                     credential=CREDENTIALS[credential])
        assert not _holds_a_part(result.final_url, SECRET), result.final_url
        assert not any(_holds_a_part(str(value), SECRET) for value in result.audit.values()), result.audit

    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_the_look_before_the_body_is_handed_a_final_url_with_no_key(self, wire, credential):
        """The caller's look at the answer before its body (``before_body``)
        gets its final URL with the key taken out: here a redirect on the
        source's own origin to a path that holds the key."""
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        moved = f"https://portal.example/{quote(SECRET, safe='')}/file.csv"
        wire({sent: (302, {"Location": moved}, b""), moved: (200, {"Content-Length": "8"}, b"a,b\n1,2\n")})
        handed = []
        T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=CREDENTIALS[credential],
                                            before_body=lambda headers, final_url: handed.append(final_url))
        assert handed and not any(_holds_a_part(final_url, SECRET) for final_url in handed), handed

    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_a_refusal_before_the_body_holds_no_key(self, wire, credential):
        """The caller's own refusal from that look, which names the file the
        answer names (its ``Content-Disposition``, which echoes the key
        here), comes back with the key taken out."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        named = {"Content-Disposition": f'attachment; filename="{SECRET}.7z"', "Content-Length": "8"}
        wire({sent: (200, named, b"a,b\n1,2\n")})

        def _refuses(headers, final_url):
            raise UnsupportedFormatError(f"'{headers['Content-Disposition']}' is a 7z archive")

        with pytest.raises(UnsupportedFormatError) as refused:
            T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=CREDENTIALS[credential],
                                                before_body=_refuses)
        assert not _holds_a_part(str(refused.value), SECRET), str(refused.value)

    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_what_else_a_refusal_before_the_body_carries_holds_no_key(self, wire, credential):
        """The texts that refusal carries besides its message come back with
        the key taken out too."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        wire({sent: (200, {"Content-Length": "8"}, b"a,b\n1,2\n")})

        def _refuses(headers, final_url):
            refusal = UnsupportedFormatError("that file is a 7z archive")
            refusal.named = f"{SECRET}.7z"
            refusal.parts = [f"next={quote(SECRET, safe='')}"]
            raise refusal

        with pytest.raises(UnsupportedFormatError) as refused:
            T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=CREDENTIALS[credential],
                                                before_body=_refuses)
        carried = [refused.value.named, *refused.value.parts]
        assert not any(_holds_a_part(text, SECRET) for text in carried), carried

    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_the_sets_and_bytes_a_refusal_before_the_body_carries_hold_no_key(self, wire, credential):
        """A set, a frozen set and bytes that refusal carries come back of
        their own kind, with the key taken out of each text they hold."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        wire({sent: (200, {"Content-Length": "8"}, b"a,b\n1,2\n")})

        def _refuses(headers, final_url):
            refusal = UnsupportedFormatError("that file is a 7z archive")
            refusal.names = {f"{SECRET}.7z", "other.7z"}
            refusal.frozen = frozenset({f"next={quote(SECRET, safe='')}"})
            refusal.head = f"7z archive of {SECRET}".encode()
            raise refusal

        with pytest.raises(UnsupportedFormatError) as refused:
            T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=CREDENTIALS[credential],
                                                before_body=_refuses)
        carried = refused.value
        assert isinstance(carried.names, set) and isinstance(carried.frozen, frozenset), vars(carried)
        assert isinstance(carried.head, bytes), vars(carried)
        texts = [*carried.names, *carried.frozen, carried.head.decode()]
        assert not any(_holds_a_part(text, SECRET) for text in texts), texts

    @pytest.mark.parametrize("form", list(FORMS))
    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_the_headers_a_download_hands_back_hold_no_part_of_the_key(self, wire, credential, form):
        """An answer whose headers echo the key, its ``Content-Disposition``
        and ``Content-Type`` among them: the headers the caller's look before
        the body gets, and the result's headers and content type, hold none
        of it."""
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        echoed = FORMS[form](SECRET)
        wire({sent: (200, {
            "Content-Disposition": f'attachment; filename="{echoed}.csv"',
            "Content-Type": f"text/csv; name={echoed}",
            "X-Echo": echoed,
            "Content-Length": "8",
        }, b"a,b\n1,2\n")})
        looked = []
        result = T.HttpDiscoveryTransport().download(
            url, [].append, max_bytes=100, credential=CREDENTIALS[credential],
            before_body=lambda headers, final_url: looked.append(dict(headers)),
        )
        texts = [*(value for headers in looked for value in headers.values()),
                 *result.headers.values(), result.content_type]
        assert looked and not any(_holds_a_part(str(text), SECRET) for text in texts), texts

    @pytest.mark.parametrize("form", list(FORMS))
    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_the_headers_a_listing_hands_back_hold_no_part_of_the_key(self, wire, credential, form):
        url = "https://portal.example/api/tree"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        link = f'<https://portal.example/api/tree?cursor={FORMS[form](SECRET)}>; rel="next"'
        wire({sent: (200, {"Link": link, "X-Echo": FORMS[form](SECRET)}, b"[]")})
        headers = T.HttpDiscoveryTransport().get_page(url, credential=CREDENTIALS[credential])[1]
        assert set(headers) == {"Link", "X-Echo"}
        assert not any(_holds_a_part(str(value), SECRET) for value in headers.values()), headers

    @pytest.mark.parametrize("credential", list(CREDENTIALS))
    def test_an_answer_a_provider_reads_comes_back_as_it_came_but_for_the_key_sent(self, wire, credential):
        """A listing asked through a source's bound transport in a scope
        (``sink_keys.scope``) whose saved key its answer holds, in its body
        and in a header, a key the request did not send: what the transport
        hands back is the source's answer with the key it sent as its mark
        and nothing else changed, so the provider reads what the source
        wrote; a text that leaves the server is scrubbed of the scope's keys
        where it leaves."""
        import random
        import string

        from utk_curio.backend.app.common import sink_keys

        chooser = random.Random(8383)
        scoped = "".join(chooser.choice(string.ascii_letters + string.digits) for _ in range(40))
        url = "https://portal.example/api/x"
        sent = T._keyed(url, CREDENTIALS[credential])[0]
        answer = json.dumps({"results": [{"title": "Trees", "notes": f"the notes {scoped} and {SECRET}"}]})
        wire({sent: (200, {"Content-Type": "application/json", "X-Note": scoped}, answer.encode())})
        bound = T.CredentialedTransport(T.HttpDiscoveryTransport(), CREDENTIALS[credential],
                                        origins=("https://portal.example",))
        with sink_keys.scope(also={"bobs-key": scoped}):
            body, headers = bound.get_page(url)
        same = body == answer.replace(SECRET, T.KEY_MARK)
        assert same, "the answer the bound transport hands back is not the one that came but for the key sent"
        kept = headers.get("X-Note") == scoped
        assert kept, "a header the bound transport hands back is not the one that came"


#: A fake key with a character a URL escapes and none that a file's name
#: drops what comes before (``/``).
NAMED_KEY = "s3cr3t+value-0123"
#: How an answer's ``Content-Disposition`` names its file after the key: as
#: written, or in a ``filename*`` escaped once or twice.
DISPOSITIONS = {
    "as written": lambda key: f'attachment; filename="{key}.csv"',
    "escaped once": lambda key: f"attachment; filename*=UTF-8''{quote(key, safe='')}.csv",
    "escaped twice": lambda key: f"attachment; filename*=UTF-8''{quote(quote(key, safe=''), safe='')}.csv",
}


#: A fake key with an underscore, a character a file's name keeps, and none
#: that a name drops what comes before.
UNDERSCORED_KEY = "s3cr3t_value-0123"


def _zipped_files(files: dict) -> bytes:
    """A zip archive of *files*, each its name and its data."""
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _zipped(name: str, data: bytes) -> bytes:
    """A zip archive of one file named *name*."""
    return _zipped_files({name: data})


#: How an answer names its file so that the name a file is stored under
#: spells the key, which no text of the answer holds as written: where the
#: key has its underscore the answer has another character a file's name
#: turns into one, in its ``Content-Disposition`` or its final URL; or the
#: one file of its zip is named after the key.
SPELLED = {
    "disposition": lambda key: ({
        "Content-Disposition": f'attachment; filename="{key.replace("_", " ")}.csv"',
        "Content-Type": "text/csv",
    }, b"a,b\n1,2\n", None),
    "final URL": lambda key: ({"Content-Type": "text/csv"}, b"a,b\n1,2\n", f"/files/{key.replace('_', '!')}.csv"),
    "zip member": lambda key: ({"Content-Type": "application/zip"}, _zipped(f"{key}.csv", b"a,b\n1,2\n"), None),
}


def _acquired(wire, monkeypatch, tmp_path, key: str, answer: tuple) -> dict:
    """What a Discovery download through the real transport installs, with
    the source's credential *key*, of an answer (headers, body, and the
    path a redirect on the source's origin sends it to first, or None)."""
    work, manifest, installed = _download(wire, monkeypatch, tmp_path, key, answer)
    work.acquire(manifest, "r1")
    assert len(installed) == 1 and installed[0]["format"] == "csv", installed
    return installed[0]


def _download(wire, monkeypatch, tmp_path, key: str, answer: tuple, formats=("csv",), made=None,
              served=None) -> tuple:
    """A Discovery download through the real transport of an answer, as
    :func:`_acquired` takes one, for a source that offers *formats*: the
    work that acquires it, its source, and the list each install joins.
    *made*, when given, is how the portal says where a file it makes on
    request is (``DownloadTarget.made``), and *served* where the answer is."""
    from types import SimpleNamespace

    from utk_curio.backend.app.discovery.application import acquire as A

    monkeypatch.setattr(A, "users_base", lambda: tmp_path)
    url = "https://portal.example/export"
    sent = T._keyed(served or url, key)[0]
    headers, body, moved = answer
    routes = {sent: (200, {**headers, "Content-Length": str(len(body))}, body)}
    if moved is not None:
        routes = {
            sent: (302, {"Location": f"https://portal.example{moved}"}, b""),
            f"https://portal.example{moved}": routes[sent],
        }
    wire(routes)
    installed = []
    manifest = SimpleNamespace(
        name="Portal", dir_name="source.portal@1",
        capabilities=SimpleNamespace(download=True, max_download_bytes=100000, formats=tuple(formats)),
    )
    work = A.DiscoveryAcquire(
        user=None, user_key="1",
        transport_for=lambda _manifest: T.CredentialedTransport(
            T.HttpDiscoveryTransport(), key, origins=("https://portal.example",)
        ),
        download_target=lambda *_args: SimpleNamespace(
            url=url, area=None, filename_hint=None, declared_format=None, made=made,
        ),
        install_path=lambda _path, filename, fmt, **kwargs: installed.append(
            {"filename": filename, "format": fmt, **kwargs}
        ) or {"id": "d1"},
        find_held=lambda *_args: None,
    )
    return work, manifest, installed


#: A fake key in small hex digits, which a GTFS feed's table may be named.
HEX_KEY = "0123456789abcdef0123456789abcdef"
#: A fake key in hex digits of both cases: a GTFS feed's table, which Curio
#: names in small letters, may be named after it.
MIXED_HEX_KEY = "0123456789AbCdEf0123456789aBcDeF"
#: The two tables of a small GTFS feed.
GTFS_TABLES = {
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\ns1,One,40.0,-73.0\n",
    "routes.txt": "route_id,route_short_name,route_type\nr1,1,3\n",
}


class TestAFileIsNeverNamedAfterTheKey:
    """A Discovery download whose answer names its file after the source's
    key is stored under a name, and a title, that hold no part of the key,
    and its record of where it came from holds none either: whether the
    answer's texts hold the key, or the name made of them would spell it.
    The download runs through the real transport, which a stand-in for the
    egress session's request answers from a public peer."""

    @pytest.mark.parametrize("disposition", list(DISPOSITIONS))
    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_the_stored_name_holds_no_part_of_the_key(self, wire, monkeypatch, tmp_path, credential, disposition):
        key = {"query key": f"?key={NAMED_KEY}", "header key": f"X-App-Token:{NAMED_KEY}"}[credential]
        answer = ({"Content-Disposition": DISPOSITIONS[disposition](NAMED_KEY), "Content-Type": "text/csv"},
                  b"a,b\n1,2\n", None)
        installed = _acquired(wire, monkeypatch, tmp_path, key, answer)
        texts = [installed["filename"], installed["title"], *map(str, installed["discovery_source"].values())]
        assert not any(_holds_a_part(text, NAMED_KEY) for text in texts), texts

    @pytest.mark.parametrize("spelled", list(SPELLED))
    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_the_stored_name_never_spells_the_key(self, wire, monkeypatch, tmp_path, credential, spelled):
        """The name and title Curio makes of the answer: the portal's own
        final URL, which spells the key otherwise, is kept as it is."""
        key = {"query key": f"?key={UNDERSCORED_KEY}", "header key": f"X-App-Token:{UNDERSCORED_KEY}"}[credential]
        installed = _acquired(wire, monkeypatch, tmp_path, key, SPELLED[spelled](UNDERSCORED_KEY))
        texts = [installed["filename"], installed["title"]]
        assert not any(_holds_a_part(text, UNDERSCORED_KEY) for text in texts), texts

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_a_feeds_tables_are_never_named_after_the_key(self, wire, monkeypatch, tmp_path, credential):
        """A GTFS feed whose zip holds a table named after the key: each of
        its datasets' file, title and table name holds no part of it."""
        key = {"query key": f"?key={HEX_KEY}", "header key": f"X-App-Token:{HEX_KEY}"}[credential]
        body = _zipped_files({**GTFS_TABLES, f"{HEX_KEY}.txt": "x,y\n1,2\n"})
        work, manifest, installed = _download(wire, monkeypatch, tmp_path, key,
                                              ({"Content-Type": "application/zip"}, body, None),
                                              formats=("parquet", "csv"))
        work.acquire(manifest, "r1")
        texts = [str(item.get(field)) for item in installed for field in ("filename", "title", "layer_name")]
        assert len(installed) == 3 and not any(_holds_a_part(text, HEX_KEY) for text in texts), texts

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_what_a_download_says_of_the_files_it_holds_holds_no_key(self, wire, monkeypatch, tmp_path, credential):
        """A zip of two data files, one named after the key, which Curio
        does not take: what the refusal says names no part of the key."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        key = {"query key": f"?key={UNDERSCORED_KEY}", "header key": f"X-App-Token:{UNDERSCORED_KEY}"}[credential]
        body = _zipped_files({f"{UNDERSCORED_KEY}.csv": "a,b\n1,2\n", "x.csv": "a,b\n3,4\n"})
        download = _download(wire, monkeypatch, tmp_path, key, ({"Content-Type": "application/zip"}, body, None))
        with pytest.raises(UnsupportedFormatError, match="data files") as refused:
            download[0].acquire(download[1], "r1")
        assert not _holds_a_part(str(refused.value), UNDERSCORED_KEY), str(refused.value)

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_a_file_the_portal_makes_is_recorded_without_the_key(self, wire, monkeypatch, tmp_path, credential):
        """A portal that makes the file on request says where it is with a
        URL that holds the key: the dataset's record of where it came from,
        its name and its title hold no part of it."""
        key = {"query key": f"?key={NAMED_KEY}", "header key": f"X-App-Token:{NAMED_KEY}"}[credential]
        made = f"https://portal.example/files/x.csv?token={quote_plus(NAMED_KEY)}"
        download = _download(wire, monkeypatch, tmp_path, key, ({"Content-Type": "text/csv"}, b"a,b\n1,2\n", None),
                             made=lambda again: made, served=made)
        download[0].acquire(download[1], "r1")
        installed = download[2]
        texts = [installed[0]["filename"], installed[0]["title"], *map(str, installed[0]["discovery_source"].values())]
        assert len(installed) == 1 and not any(_holds_a_part(text, NAMED_KEY) for text in texts), texts

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_a_portal_that_could_not_make_the_file_is_told_without_the_key(
        self, wire, monkeypatch, tmp_path, credential,
    ):
        """What a portal that could not make the file says, which names the
        key, is told with no part of it."""
        from utk_curio.backend.app.discovery.domain.errors import ProviderError

        key = {"query key": f"?key={NAMED_KEY}", "header key": f"X-App-Token:{NAMED_KEY}"}[credential]

        def _made(again):
            raise ProviderError(f"Portal could not make the file (the token {NAMED_KEY} is not valid)")

        download = _download(wire, monkeypatch, tmp_path, key, ({"Content-Type": "text/csv"}, b"a,b\n1,2\n", None),
                             made=_made)
        with pytest.raises(ProviderError, match="could not make the file") as failed:
            download[0].acquire(download[1], "r1")
        assert not _holds_a_part(str(failed.value), NAMED_KEY), str(failed.value)

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_what_a_failure_carries_besides_its_words_holds_no_key(self, wire, monkeypatch, tmp_path, credential):
        """A portal that could not make the file, whose failure names the key
        only in what it carries besides its words: in a text, a list and a
        set, each kept of its own kind with the key taken out."""
        from utk_curio.backend.app.discovery.domain.errors import ProviderError

        key = {"query key": f"?key={NAMED_KEY}", "header key": f"X-App-Token:{NAMED_KEY}"}[credential]

        def _made(again):
            failure = ProviderError("Portal could not make the file")
            failure.detail = f"the token {NAMED_KEY} is not valid"
            failure.tried = [f"https://portal.example/x?token={quote_plus(NAMED_KEY)}"]
            failure.hosts = {f"{NAMED_KEY}.portal.example"}
            raise failure

        download = _download(wire, monkeypatch, tmp_path, key, ({"Content-Type": "text/csv"}, b"a,b\n1,2\n", None),
                             made=_made)
        with pytest.raises(ProviderError, match="could not make the file") as failed:
            download[0].acquire(download[1], "r1")
        carried = failed.value
        assert isinstance(carried.tried, list) and isinstance(carried.hosts, set), vars(carried)
        texts = [carried.detail, *carried.tried, *carried.hosts]
        assert not any(_holds_a_part(text, NAMED_KEY) for text in texts), texts

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_a_feeds_tables_are_never_named_after_the_key_in_any_case(self, wire, monkeypatch, tmp_path, credential):
        """A GTFS feed whose zip holds a table named after a key of both
        cases, which Curio names in small letters: each of its datasets'
        file, title and table name holds no part of the key, whatever its
        case."""
        key = {"query key": f"?key={MIXED_HEX_KEY}", "header key": f"X-App-Token:{MIXED_HEX_KEY}"}[credential]
        body = _zipped_files({**GTFS_TABLES, f"{MIXED_HEX_KEY}.txt": "x,y\n1,2\n"})
        work, manifest, installed = _download(wire, monkeypatch, tmp_path, key,
                                              ({"Content-Type": "application/zip"}, body, None),
                                              formats=("parquet", "csv"))
        work.acquire(manifest, "r1")
        texts = [str(item.get(field)).casefold() for item in installed for field in ("filename", "title", "layer_name")]
        assert len(installed) == 3 and not any(_holds_a_part(text, MIXED_HEX_KEY.casefold()) for text in texts), texts

    @pytest.mark.parametrize("spelled", ["capitals", "small letters"])
    def test_a_feeds_table_named_after_the_key_in_other_letters_is_stored_without_it(
        self, wire, monkeypatch, tmp_path, spelled,
    ):
        """A table the feed's archive names after the key in capitals, or in
        small letters, where the key has both: no file, title or table name
        Curio makes of it holds a part of the key, in any case."""
        key = f"?key={MIXED_HEX_KEY}"
        member = MIXED_HEX_KEY.upper() if spelled == "capitals" else MIXED_HEX_KEY.lower()
        body = _zipped_files({**GTFS_TABLES, f"{member}.txt": "x,y\n1,2\n"})
        work, manifest, installed = _download(wire, monkeypatch, tmp_path, key,
                                              ({"Content-Type": "application/zip"}, body, None),
                                              formats=("parquet", "csv"))
        work.acquire(manifest, "r1")
        texts = [str(item.get(field)).casefold() for item in installed for field in ("filename", "title", "layer_name")]
        assert len(installed) == 3 and not any(_holds_a_part(text, MIXED_HEX_KEY.casefold()) for text in texts), texts

    def test_what_a_feed_says_of_a_table_named_after_the_key_holds_no_part_of_it(self, wire, monkeypatch, tmp_path):
        """A table named after the key whose text Curio cannot read: what the
        download's failure says holds no part of the key, in any case."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        # UTF-8 that holds a character of two bytes, then bytes that are not.
        unreadable = ("x,y\nS" + chr(227) + "o,1\n").encode("utf-8") + b"\xff\xfe,2\n"
        body = _zipped_files({**GTFS_TABLES, f"{MIXED_HEX_KEY}.txt": unreadable})
        download = _download(wire, monkeypatch, tmp_path, f"?key={MIXED_HEX_KEY}",
                             ({"Content-Type": "application/zip"}, body, None), formats=("parquet", "csv"))
        with pytest.raises(UnsupportedFormatError, match="as text") as refused:
            download[0].acquire(download[1], "r1")
        said = str(refused.value)
        assert not _holds_a_part(said.casefold(), MIXED_HEX_KEY.casefold()), said

    def test_a_feeds_tables_named_anew_never_take_a_name_that_holds_the_key(self, wire, monkeypatch, tmp_path):
        """Tables named after a key that a name Curio gives a table could
        hold (``table_10``): each is named anew, and no new name holds it."""
        key = "table_10"
        named = {f"{key}{letter}.txt": "x,y\n1,2\n" for letter in "abcdefghijk"}
        body = _zipped_files({**GTFS_TABLES, **named})
        work, manifest, installed = _download(wire, monkeypatch, tmp_path, f"?key={key}",
                                              ({"Content-Type": "application/zip"}, body, None),
                                              formats=("parquet", "csv"))
        work.acquire(manifest, "r1")
        texts = [str(item.get(field)) for item in installed for field in ("filename", "title", "layer_name")]
        assert len(installed) == 13 and not any(key in text for text in texts), texts

    def test_a_feeds_tables_are_read_from_files_curio_names(self, tmp_path):
        """Each table of a feed is read from a file Curio names itself, never
        after the archive's member, in any case."""
        from utk_curio.backend.app.discovery.application import archives

        path = tmp_path / "feed.zip"
        path.write_bytes(_zipped_files({**GTFS_TABLES, f"{MIXED_HEX_KEY}.txt": "x,y\n1,2\n"}))
        work = tmp_path / "work"
        work.mkdir()
        feed = archives.unpack("zip", path, name="feed.zip", work=work)
        files = [table.name.casefold() for table in feed.tables.values()]
        assert len(files) == 3 and not any(_holds_a_part(name, MIXED_HEX_KEY.casefold()) for name in files), files
        assert not any(name.removesuffix(".txt") in ("stops", "routes") for name in files), files

    def test_what_converting_a_table_named_after_the_key_says_holds_no_part_of_it(self, wire, monkeypatch, tmp_path):
        """A table named after the key whose rows Curio cannot convert: what
        the download's failure says, which names the file read, holds no
        part of the key, in any case."""
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        # Rows a sniff reads well, then a line longer than a CSV reader takes.
        rows = "x,y\n" + "1,2\n" * 30000 + "3," + "9" * (2200 * 1024) + "\n"
        body = _zipped_files({**GTFS_TABLES, f"{MIXED_HEX_KEY}.txt": rows})
        download = _download(wire, monkeypatch, tmp_path, f"?key={MIXED_HEX_KEY}",
                             ({"Content-Type": "application/zip"}, body, None), formats=("parquet", "csv"))
        download[1].capabilities.max_download_bytes = 10 * 1024 * 1024
        with pytest.raises(UnsupportedFormatError, match="could not be converted") as refused:
            download[0].acquire(download[1], "r1")
        said = str(refused.value)
        assert not _holds_a_part(said.casefold(), MIXED_HEX_KEY.casefold()), said[:400]


class TestAnAnswersHeadersAreReadInBoundedTime:
    """An answer whose many long headers a short key fills, word after word
    and within longer words, its escapes deep: the headers the transport
    hands back hold the key nowhere it stands whole, read in time that
    grows with them, not with their square."""

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_many_long_headers_full_of_a_short_key(self, wire, credential):
        import time

        key = {"query key": f"?key={SHORT}", "header key": f"X-App-Token:{SHORT}"}[credential]
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, key)[0]
        size = 64 * 1024
        deep = "%" + "25" * 400 + "41"
        whole = (f"{SHORT} " * (size // (len(SHORT) + 1)))[:size]
        within = (f"x{SHORT}y " * (size // (len(SHORT) + 3)))[:size - len(deep) - 1] + " " + deep
        echoes = {**{f"X-Whole-{at}": whole for at in range(4)}, **{f"X-Within-{at}": within for at in range(4)}}
        wire({sent: (200, {**echoes, "Content-Length": "8"}, b"a,b\n1,2\n")})
        started = time.monotonic()
        result = T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=key,
                                                     before_body=lambda headers, final_url: None)
        took = time.monotonic() - started
        assert not any(redaction.holds(str(value), [SHORT]) for value in result.headers.values())
        assert took < 20, f"reading the headers took {took:.1f} s"

    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_many_long_headers_whose_pieces_are_much_work(self, wire, credential):
        """Headers whose short key stands before a URL of many nested
        pieces, their escapes deep: the work of reading them all is bounded
        for the whole answer, its look before the body and its result
        together."""
        import time

        key = {"query key": f"?key={SHORT}", "header key": f"X-App-Token:{SHORT}"}[credential]
        url = "https://portal.example/file.csv"
        sent = T._keyed(url, key)[0]
        echoes = {f"X-Pieces-{at}": pieces_word() for at in range(8)}
        wire({sent: (200, {**echoes, "Content-Length": "8"}, b"a,b\n1,2\n")})
        started = time.monotonic()
        result = T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100, credential=key,
                                                     before_body=lambda headers, final_url: None)
        took = time.monotonic() - started
        assert set(echoes) <= set(result.headers), sorted(result.headers)
        assert took < 20, f"reading the headers took {took:.1f} s"


class TestAShortKeyIsTakenOutByTheProbesRule:
    """A source's key under 8 characters is taken out of what the transport
    says by the rule a probe's evidence is redacted by
    (``redaction.redact_text``): where it stands as a whole piece, and never
    out of a longer word."""

    @pytest.mark.parametrize("location", WHOLE + WITHIN)
    @pytest.mark.parametrize("credential", ["query key", "header key"])
    def test_an_error_says_a_short_key_as_a_probe_would(self, wire, monkeypatch, credential, location):
        import requests

        message = f"Max retries exceeded with url: {location}"

        def _refused(method, url, **kwargs):
            raise requests.ConnectionError(message)

        monkeypatch.setattr(egress, "_session_request", _refused)
        key = {"query key": f"?key={SHORT}", "header key": f"X-App-Token:{SHORT}"}[credential]
        with pytest.raises(T.DiscoveryTransportError) as raised:
            T.HttpDiscoveryTransport().get_page("https://portal.example/api/x", credential=key)
        said = str(raised.value).removeprefix("could not reach portal.example: ")
        assert said == redaction.redact_text(message, {"key0": SHORT}, template=T.KEY_MARK), said
        if location in WITHIN:
            assert said == message
        else:
            assert not any(form in said for form in forms(SHORT)), said

    @pytest.mark.parametrize("location", WHOLE)
    def test_an_error_says_no_short_token_of_a_scheme_and_a_token(self, wire, monkeypatch, location):
        """A header key sent as a scheme and a token (``Bearer <token>``),
        whose token is under 8 characters: the token alone is taken out
        where it stands whole."""
        import requests

        def _refused(method, url, **kwargs):
            raise requests.ConnectionError(f"Max retries exceeded with url: {location}")

        monkeypatch.setattr(egress, "_session_request", _refused)
        with pytest.raises(T.DiscoveryTransportError) as raised:
            T.HttpDiscoveryTransport().get_page("https://portal.example/api/x", credential=f"Authorization:Bearer {SHORT}")
        said = str(raised.value)
        assert said.startswith("could not reach portal.example") and not any(form in said for form in forms(SHORT)), said

    def test_a_redirect_elsewhere_that_carries_the_short_token_of_a_scheme_and_a_token_is_not_followed(self, wire):
        """The token of a ``Bearer <token>`` header key, under 8 characters,
        whole in the URL a redirect to another origin names: the redirect is
        refused, as one that carries a short key is."""
        url = "https://portal.example/file.csv"
        elsewhere = f"https://cdn.example.net/a?k={SHORT}"
        fake = wire({
            url: (302, {"Location": elsewhere}, b""),
            elsewhere: (200, {"Content-Length": "8"}, b"a,b\n1,2\n"),
        })
        with pytest.raises(egress.EgressRefused):
            T.HttpDiscoveryTransport().download(url, [].append, max_bytes=100,
                                                credential=f"Authorization:Bearer {SHORT}")
        assert [sent for sent, _headers in fake.sent] == [url], fake.sent


def _cancels():
    """Every exception a Discovery job maps to "cancelled"."""
    from utk_curio.backend.app.discovery import service

    return (service._Cancelled, service.StorageCancelled, service.ServiceCancelled)


class TestACancelledDownload:
    """A sink raises to stop a download when its job is cancelled. Through the
    real transport that exception has to come out as it went in: wrapped as a
    transport error, a cancelled download ended "failed"."""

    URL = "https://portal.example/model.onnx"

    @pytest.mark.parametrize("credential", [None, "X-App-Token:s3cr3t-value-0123", "?key=s3cr3t-value-0123"],
                             ids=["no-key", "header-key", "query-key"])
    @pytest.mark.parametrize("cancel", _cancels(), ids=lambda cls: f"{cls.__module__}.{cls.__name__}")
    def test_the_sinks_own_exception_passes_unchanged(self, wire, cancel, credential):
        sent, _key = T._keyed(self.URL, credential)
        wire({sent: (200, {"Content-Length": "4"}, b"\x00\x01\x02\x03")})
        raised = cancel()

        def sink(_chunk):
            raise raised

        with pytest.raises(cancel) as exc:
            T.HttpDiscoveryTransport().download(self.URL, sink, max_bytes=100, credential=credential)
        assert exc.value is raised

    def test_a_model_download_cancelled_mid_file_ends_as_cancelled(self, wire, tmp_path):
        """The model path: the job is cancelled after the file started, so the
        sink is the one that raises."""
        from types import SimpleNamespace

        from utk_curio.backend.app.discovery.application.model_acquire import ModelAcquire

        wire({self.URL: (200, {"Content-Length": "4"}, b"\x00\x01\x02\x03")})
        checks = []

        def cancelled():
            # False when the file starts, True by the time its first chunk lands.
            checks.append(None)
            return len(checks) > 1

        provider = SimpleNamespace(
            transport=T.HttpDiscoveryTransport(), file_url=lambda plan, path: self.URL
        )
        plan = SimpleNamespace(files=[("model.onnx", 4)], total_bytes=4, repo="org/model", gated=False)
        acquire_ = ModelAcquire(user=None, user_key="alice", provider_for=lambda m: provider)
        with pytest.raises(_cancels()):
            acquire_._fetch(provider, plan, tmp_path, progress=None, stage=None, cancelled=cancelled)
        assert len(checks) == 2


class TestADownloadHeldToItsHostAndItsTime:
    """What a map tile's request asks beyond an ordinary download: no redirect
    to another host, so many seconds in all, and when a refusal says to ask
    again."""

    URL = "https://maps.example.org/tiles/19/1/2"

    @pytest.mark.parametrize("location", [
        "https://cdn.example.net/2.jpg", "//cdn.example.net/2.jpg", "https://a.maps.example.org/2.jpg",
        "https://maps.example.org.example.net/2.jpg", "https://cdn.example.net\\@maps.example.org/2.jpg",
    ])
    def test_a_redirect_to_another_host_is_not_followed(self, wire, location):
        """It is the portal's answer, raised with its status: nothing is asked
        of the other host."""
        fake = wire({self.URL: (302, {"Location": location, "Retry-After": "60"}, b"")})
        got = []
        with pytest.raises(T.DiscoveryTransportError) as refused:
            T.HttpDiscoveryTransport().download(self.URL, got.append, max_bytes=100, own_host=True)
        assert (refused.value.portal_status, refused.value.unanswered) == (302, False)
        assert [url for url, _headers in fake.sent] == [self.URL] and got == []

    @pytest.mark.parametrize("location, asked", [
        ("2.jpg", "https://maps.example.org/tiles/19/1/2.jpg"),
        ("https://MAPS.example.org/kept/2.jpg", "https://MAPS.example.org/kept/2.jpg"),
        ("http://maps.example.org:8080/2.jpg", "http://maps.example.org:8080/2.jpg"),
    ])
    def test_a_redirect_on_its_own_host_is_followed(self, wire, location, asked):
        fake = wire({self.URL: (302, {"Location": location}, b""), asked: (200, {}, b"a picture")})
        got = []
        T.HttpDiscoveryTransport().download(self.URL, got.append, max_bytes=100, own_host=True)
        assert [url for url, _headers in fake.sent] == [self.URL, asked] and got == [b"a picture"]

    def test_a_download_not_held_to_its_host_goes_where_the_portal_sends_it(self, wire):
        elsewhere = "https://cdn.example.net/2.jpg"
        wire({self.URL: (302, {"Location": elsewhere}, b""), elsewhere: (200, {}, b"a picture")})
        got = []
        T.HttpDiscoveryTransport().download(self.URL, got.append, max_bytes=100)
        assert got == [b"a picture"]

    def test_redirects_without_end_are_the_portals_answer_too(self, wire):
        fake = wire({self.URL: (307, {"Location": self.URL}, b"")})
        live = T.HttpDiscoveryTransport()
        with pytest.raises(T.DiscoveryTransportError) as refused:
            live.download(self.URL, [].append, max_bytes=100, own_host=True)
        assert (refused.value.portal_status, refused.value.unanswered) == (307, False)
        assert len(fake.sent) == egress.MAX_REDIRECTS + 1
        with pytest.raises(egress.EgressRefused, match="redirects"):
            live.download(self.URL, [].append, max_bytes=100)

    def test_a_recorded_answer_from_another_host_is_refused_the_same_way(self, corpus):
        index = json.loads((corpus / "index.json").read_text(encoding="utf-8"))
        for name, final in (("moved", "https://cdn.example.net/x"), ("here", "https://portal.example/kept/x")):
            index[f"https://portal.example/{name}"] = {"file": "p/data.csv", "status": 200, "finalUrl": final}
        (corpus / "index.json").write_text(json.dumps(index), encoding="utf-8")
        t = T.FixtureDiscoveryTransport(corpus)
        got = []
        with pytest.raises(T.DiscoveryTransportError) as refused:
            t.download("https://portal.example/moved", got.append, max_bytes=100, own_host=True)
        assert (refused.value.portal_status, refused.value.unanswered, got) == (302, False, [])
        t.download("https://portal.example/here", got.append, max_bytes=100, own_host=True)
        t.download("https://portal.example/moved", got.append, max_bytes=100)
        assert got == [b"a,b\n1,2\n"] * 2

    @pytest.mark.parametrize("headers, said", [
        ({"Retry-After": "60"}, "60"),
        ({"retry-after": "Tue, 22 Dec 2026 18:00:00 GMT"}, "Tue, 22 Dec 2026 18:00:00 GMT"),
        ({"Content-Type": "text/html"}, None),
    ])
    @pytest.mark.parametrize("status", [429, 503, 403])
    def test_a_refusal_says_when_to_ask_again_as_the_portal_wrote_it(self, wire, tmp_path, status, headers, said):
        wire({self.URL: (status, headers, b"busy")})
        (tmp_path / "index.json").write_text(
            json.dumps({self.URL: {"status": status, "headers": headers}}), encoding="utf-8",
        )
        for transport in (T.HttpDiscoveryTransport(), T.FixtureDiscoveryTransport(tmp_path)):
            for ask in (
                lambda: transport.download(self.URL, [].append, max_bytes=100),
                lambda: transport.get_page(self.URL),
            ):
                with pytest.raises(T.DiscoveryTransportError) as refused:
                    ask()
                assert (refused.value.portal_status, refused.value.retry_after) == (status, said)

    def test_a_body_that_comes_a_byte_a_second_ends_at_the_time_it_was_given(self, wire, monkeypatch):
        now = [1000.0]
        monkeypatch.setattr(egress, "time", SimpleNamespace(monotonic=lambda: now[0]))
        slow = _FakeResponse(200, {"Content-Length": "5000"}, b"")

        def a_byte(amount=None, decode_content=None):
            now[0] += 1
            return b"x"

        slow.raw.read = a_byte
        monkeypatch.setattr(egress, "_session_request", lambda method, url, **kwargs: slow)
        with pytest.raises(T.DiscoveryTransportError) as late:
            T.HttpDiscoveryTransport().download(self.URL, [].append, max_bytes=5000, deadline_s=15)
        assert (late.value.unanswered, late.value.timed_out, late.value.portal_status) == (True, True, None)
        assert now[0] == 1015.0

    @pytest.mark.parametrize("framing, body", [
        (b"Content-Length: 100", b"x" * 40),
        (b"Transfer-Encoding: chunked", b"64\r\n" + b"x" * 40),
    ], ids=["shorter than its length", "in the middle of a chunk"])
    def test_an_answer_cut_short_is_no_answer(self, wire, monkeypatch, framing, body):
        """As http.client and urllib3 themselves read one: egress hands on
        their refusal, so no caller takes the part for the whole."""
        start = b"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n"
        cut, whole = (
            start + framing + b"\r\n\r\n" + body,
            start + b"Content-Length: 40\r\n\r\n" + b"x" * 40,
        )
        live = T.HttpDiscoveryTransport()
        monkeypatch.setattr(egress, "_session_request", lambda method, url, **kwargs: as_urllib3_reads(cut))
        with pytest.raises(T.DiscoveryTransportError) as short:
            live.download(self.URL, [].append, max_bytes=1000)
        assert (short.value.unanswered, short.value.portal_status) == (True, None)
        monkeypatch.setattr(egress, "_session_request", lambda method, url, **kwargs: as_urllib3_reads(whole))
        assert live.download(self.URL, [].append, max_bytes=1000).bytes_written == 40

    @pytest.mark.parametrize("around", [
        lambda inner: T.CredentialedTransport(inner, None, origins=("https://maps.example.org",)),
        source_checks.MonitorTransport,
    ], ids=["a source's credential", "the monitor's"])
    def test_a_transport_around_another_hands_both_on_and_names_neither_unasked(self, around):
        asked = []

        class _Inner:
            def download(self, url, sink, **kwargs):
                asked.append(kwargs)
                return ""

        around(_Inner()).download(self.URL, [].append, max_bytes=9)
        around(_Inner()).download(self.URL, [].append, max_bytes=9, deadline_s=15, own_host=True)
        plain, held = asked
        assert not {"deadline_s", "own_host"} & set(plain)
        assert (held["deadline_s"], held["own_host"]) == (15, True)

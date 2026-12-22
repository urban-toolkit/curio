"""Whoever holds a signed link reads what it names, so the backend's log and
the monitor's error log keep none of its token: ``signed_links.without_tokens``
takes every token out of a text, and every log record and every kept failure
goes through it, whatever keys are saved.
"""

from __future__ import annotations

import http.client
import logging
import threading
import time

import pytest
from werkzeug.serving import WSGIRequestHandler, make_server

from utk_curio.backend.app.common import signed_links, sink_keys
from utk_curio.backend.app.monitor import errors
from utk_curio.backend.tests._unit_fixtures import app, tmp_curio  # noqa: F401
from utk_curio.common.request_deadline import RequestHeadDeadline

#: What a link says: short, as its token holds it plain, and long enough for
#: the token to hold it compressed.
CLAIMS = {
    "plain": {"d": "0f2c"},
    "compressed": {"k": ["0a1b2c3d" * 8] * 6, "d": "0f2c4e60-1a2b-4c3d-8e9f-a0b1c2d3e4f5"},
}

#: Texts that hold a link's token, by where in them it stands.
TEXTS = {
    "a map tile's address": "GET /api/projects/0f2c4e60-1a2b-4c3d-8e9f-a0b1c2d3e4f5/map-tiles/12/655/1583?t={} HTTP/1.1",
    "a map tile's address with no dataflow": "GET /api/map-tiles/12/655/1583?t={} HTTP/1.1",
    "among a map tile's other arguments": "/api/map-tiles/1/0/0?v=2&t={}&again=1",
    "the address template a page holds": '"urlTemplate": "/api/map-tiles/{{z}}/{{x}}/{{y}}?t={}", "minZoom": 3',
    "a media link": "HTTP 404 on /api/media/{}: 404 Not Found",
    "a media link's poster": "https://curio.example/api/media/{}?variant=poster",
    "an address in another's query": "https://curio.example/?next=%2Fapi%2Fmap-tiles%2F1%2F0%2F0%3Ft%3D{}",
    "an address escaped twice": "next=%252Fapi%252Fmap-tiles%252F1%252F0%252F0%253Ft%253D{}",
    "a failure's words": "itsdangerous.exc.BadSignature: Signature b'x' of {} does not match",
}


def _token(claims: dict) -> str:
    return signed_links.serializer("test-signed-links").dumps(claims)


@pytest.mark.parametrize("kind", CLAIMS)
@pytest.mark.parametrize("where", TEXTS)
def test_no_part_of_a_token_stays_in_a_text(tmp_curio, where, kind):  # noqa: F811
    token = _token(CLAIMS[kind])
    assert token.startswith("." if kind == "compressed" else "eyJ"), "the claims do not make this form of token"
    cleaned = signed_links.without_tokens(TEXTS[where].format(token))
    assert [part for part in token.split(".") if part and part in cleaned] == []
    assert signed_links.TOKEN_MARK in cleaned
    # Once taken out, a text cleaned again stays as it is: a log line that is
    # kept as a failure too is cleaned twice.
    assert signed_links.without_tokens(cleaned) == cleaned


@pytest.mark.parametrize("kind", CLAIMS)
@pytest.mark.parametrize("address", ["/api/map-tiles/12/655/1583?t=", "https://curio.example/api/media/"])
def test_a_token_its_text_cuts_short_goes_too(tmp_curio, address, kind):  # noqa: F811
    token = _token(CLAIMS[kind])
    for kept in (12, len(token) // 2, len(token) - 1):
        cleaned = signed_links.without_tokens(address + token[:kept])
        assert token[:12] not in cleaned, (kept, cleaned)
        assert cleaned.startswith(address.split("?")[0])


@pytest.mark.parametrize("text", [
    "POST /api/projects/0f2c4e60-1a2b-4c3d-8e9f-a0b1c2d3e4f5/map-tiles HTTP/1.1",
    "GET /api/datasets/imported.survey%401/media/0a1b2c3d4e5f?variant=thumb HTTP/1.1",
    "utk_curio.backend.app.projects.map_tiles_of_one_dataflow_or_none",
    "keyJson.string.a_function_with_a_rather_long_name",
    "eJob.runner.a_function_with_a_rather",
    "https://curio.example/dataflow/0f2c4e60-1a2b-4c3d-8e9f-a0b1c2d3e4f5?tab=data",
])
def test_a_text_that_holds_no_link_stays_as_it_is(text):
    assert signed_links.without_tokens(text) == text


@pytest.mark.parametrize("piece", ["A", "eyJ", "A-", "eyJ.", "map-tiles/", "api/media/", "eyJA.AAAAAA."])
def test_a_long_text_is_read_in_a_time_in_step_with_its_length(piece):
    text = piece * (60_000 // len(piece))
    start = time.monotonic()
    signed_links.without_tokens(text)
    assert time.monotonic() - start < 2.0


class TestTheLog:
    """The backend's log, with no key saved: its keys' scrub alone would let
    every line by."""

    @pytest.fixture()
    def served(self, app):  # noqa: F811
        """The backend on its request handler (``server.RequestHandler``),
        which writes the request log. Made here: importing ``server`` makes
        an app of its own."""
        handler = type("RequestHandler", (RequestHeadDeadline, WSGIRequestHandler), {})
        httpd = make_server("127.0.0.1", 0, app, threaded=True, request_handler=handler)
        serving = threading.Thread(target=httpd.serve_forever, daemon=True)
        serving.start()
        yield httpd
        httpd.shutdown()
        httpd.server_close()
        serving.join(timeout=10)

    @staticmethod
    def _ask(httpd, path: str) -> int:
        connection = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        try:
            connection.request("GET", path)
            answer = connection.getresponse()
            answer.read()
            return answer.status
        finally:
            connection.close()

    @pytest.mark.parametrize(("place", "address"), [
        ("/api/media/", "/api/media/{}"),
        ("/api/map-tiles/3/2/1", "/api/map-tiles/3/2/1?t={}"),
    ])
    def test_the_request_log_holds_no_links_token(self, served, caplog, place, address):
        assert not sink_keys.keys(ask=False), "a key is saved, whose scrub could be what cleans the lines"
        caplog.set_level(logging.DEBUG)
        caplog.set_level(logging.INFO, logger="werkzeug")
        token = _token(CLAIMS["plain"])
        status = self._ask(served, address.format(token))
        asked = [record.getMessage() for record in caplog.records
                 if record.name == "werkzeug" and place in record.getMessage()]
        assert len(asked) == 1 and str(status) in asked[0], caplog.text
        assert signed_links.TOKEN_MARK in asked[0]
        assert [part for part in token.split(".") if part in caplog.text] == []

    def test_a_failures_traceback_holds_no_links_token_and_no_saved_key(self, app, caplog):  # noqa: F811
        caplog.set_level(logging.ERROR)
        token, key = _token(CLAIMS["plain"]), "sk-a-key-saved-for-this-test"
        with sink_keys.scope(also={"MY_KEY": key}):
            try:
                raise RuntimeError(f"/api/map-tiles/1/0/0?t={token} could not be asked with {key}")
            except RuntimeError:
                logging.getLogger("utk_curio.tests.signed_links").exception("no answer for /api/media/%s", token)
        lines = [caplog.handler.format(record) for record in caplog.records]
        assert len(lines) == 1 and "Traceback" in lines[0] and "could not be asked" in lines[0], lines
        assert token not in lines[0] and token.rsplit(".", 1)[1] not in lines[0], lines
        assert key not in lines[0], lines


class TestTheErrorLog:
    """What ``GET /api/monitor/errors`` returns, with no sign-in."""

    @pytest.fixture(autouse=True)
    def an_empty_log(self, tmp_curio):  # noqa: F811
        errors.reset()
        yield
        errors.reset()

    def test_a_kept_failure_holds_no_links_token(self):
        token = _token(CLAIMS["plain"])
        errors.record(
            "backend",
            summary=f"GET /api/media/{token} -> RuntimeError",
            detail=f"Traceback\nRuntimeError: /api/map-tiles/1/0/0?t={token}",
            context={"method": "GET", "path": f"/api/media/{token}", "asked": {"url": f"/api/map-tiles/1/0/0?t={token}"}},
        )
        entry = errors.snapshot()["errors"][0]
        assert token.rsplit(".", 1)[1] not in repr(entry) and token not in repr(entry), entry
        assert entry["summary"] == f"GET /api/media/{signed_links.TOKEN_MARK} -> RuntimeError"
        assert entry["context"]["method"] == "GET"

    def test_a_token_at_the_cut_of_a_long_failure_goes_too(self):
        token = _token(CLAIMS["plain"])
        # The kept part ends inside the token, wherever the token stands.
        detail = "x" * (errors.DETAIL_CHARS - 20) + " " + token
        summary = "y" * (errors.SUMMARY_CHARS - 20) + " " + token
        errors.record("client", summary=summary, detail=detail)
        entry = errors.snapshot()["errors"][0]
        assert token[:12] not in entry["detail"] and token[:12] not in entry["summary"], entry

    def test_the_sandboxs_entries_come_without_a_links_token(self):
        token = _token(CLAIMS["plain"])
        theirs = [{"at": "2026-12-21T00:00:00Z", "source": "sandbox", "summary": f"/api/media/{token}",
                   "detail": "", "context": {"path": f"/api/map-tiles/1/0/0?t={token}"}, "count": 1}]
        for answer in (errors.snapshot(sandbox_entries=theirs), errors.merged({0: errors.part()}, theirs)):
            assert [entry["source"] for entry in answer["errors"]] == ["sandbox"]
            assert token.rsplit(".", 1)[1] not in repr(answer), answer

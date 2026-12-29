"""A web search that failed says what kind of failure it was, and no part of the address it asked.

The operator names the agents' search provider by a URL (``--agent-search-url``,
``CURIO_SEARCH_URL``), with any key in it (``docs/DEPLOYMENT.md``). What the
model reads of a search that failed, the line its chat shows for it and what
the turn's record keeps say in Curio's own words what kind of failure it was:
the provider could not be reached, no answer came in time, the egress policy
refused, or the URL is none Curio can ask. A refusal of the policy names the
other host a redirect led to, and never the provider's own.
"""

from __future__ import annotations

import json
import socket

import pytest
import requests

from utk_curio.backend.app.agents.application import tool_rounds, tools
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import egress, testing_provider
from utk_curio.backend.app.common import egress_policy
from utk_curio.backend.tests.test_agents.test_skill_runs import (  # noqa: F401 - scripted is a fixture
    RS,
    _attach,
    _project,
    _run,
    _tail,
    _turns,
    scripted,
)

#: A made-up key of a search provider, the provider, and the parts of the URLs below.
KEY = "made-up-search-key-0123456789"
HOST = "search.example.org"
PARTS = (KEY, HOST, "8443", "/v1", "/find", "api_key", "me:")
URLS = [
    pytest.param(f"https://{HOST}:8443/v1/find?api_key={KEY}&q={{q}}", id="a key in the query"),
    pytest.param(f"https://{HOST}:8443/v1/{KEY}/find?q={{q}}", id="a key in the path"),
    pytest.param(f"https://me:{KEY}@{HOST}:8443/v1/find?q={{q}}", id="a key as the password"),
]


def _searched(monkeypatch, url: str, answer) -> tuple[str, str, list[str]]:
    """web.search asked of *url*, the operator's, each request answered by
    ``answer(url)``: its status, its words, and the URLs asked."""
    monkeypatch.setenv("CURIO_SEARCH_URL", url)
    asked = []

    def request(_method, sent, **_kwargs):
        asked.append(sent)
        return answer(sent)

    monkeypatch.setattr(egress, "_default_request", request)
    return *tools._execute_web_search({"q": "oaks"}), asked


def _told(status: str, text: str) -> str:
    """All that is said of the call: what its model reads, the line its chat
    shows and what its record keeps."""
    fields = tool_rounds._failure_fields(status, text)
    return json.dumps([text, fields, tool_rounds._failure_record(status, text, {"q": "oaks"})], ensure_ascii=False)


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("failure, words, said", [
    pytest.param(requests.exceptions.ConnectionError, "Max retries exceeded with url: {url}",
                 "tools.search-provider-failed", id="no connection"),
    pytest.param(requests.exceptions.SSLError, "certificate verify failed for {url}",
                 "tools.search-provider-failed", id="no trusted certificate"),
    pytest.param(requests.exceptions.ChunkedEncodingError, "{url} broke off", "tools.search-provider-failed",
                 id="a broken answer"),
    pytest.param(requests.exceptions.ConnectTimeout, "{url} timed out", "tools.request-past-deadline",
                 id="no connection in time"),
    pytest.param(requests.exceptions.ReadTimeout, "{url}: read timed out", "tools.request-past-deadline",
                 id="no answer in time"),
    pytest.param(egress.EgressDeadlinePassed, "{url} still ran at its deadline", "tools.request-past-deadline",
                 id="past the deadline"),
])
def test_a_search_that_failed_says_its_kind_and_nothing_of_the_address_it_asked(
        monkeypatch, url, failure, words, said):
    def fails(sent):
        raise failure(words.format(url=sent))

    status, text, asked = _searched(monkeypatch, url, fails)
    assert asked == [url.replace("{q}", "oaks")]
    assert (status, text) == ("error", agent_text.message(said))
    assert not [part for part in PARTS if part in _told(status, text)]


def test_a_provider_that_refuses_the_connection_could_not_be_reached(monkeypatch):
    """Over the network's own transport, to a port of this machine that
    nothing listens at: no time ran out."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
        monkeypatch.setenv("CURIO_SEARCH_URL", f"http://127.0.0.1:{port}/{KEY}/find?q={{q}}")
        status, text = tools._execute_web_search({"q": "oaks"})
    assert (status, text) == ("error", agent_text.message("tools.search-provider-failed"))
    assert not [part for part in (KEY, "127.0.0.1", str(port), "/find") if part in _told(status, text)]


@pytest.mark.parametrize("url", [*URLS, pytest.param("http://searxng:8080/find?q={q}", id="a host of one word")])
def test_a_refusal_never_names_the_providers_own_host(monkeypatch, url):
    """The provider's answer leads to another port of its own host, whose
    address is not public: the policy refuses that request, and its words
    say why without the host."""
    host = "searxng" if "searxng" in url else HOST
    monkeypatch.setattr(egress_policy, "_default_resolver", lambda _host: ["10.213.17.43"])
    status, text, asked = _searched(monkeypatch, url, lambda _sent: (302, {}, b"", f"http://{host}:9000/v1/find"))
    assert len(asked) == 1 and status == "error"
    assert text.startswith(agent_text.message("tools.egress-refused") + ": ") and "non-public address" in text, text
    assert tool_rounds._failure_fields(status, text)["egress"] is True
    assert not [part for part in (*PARTS, "searxng", "9000", "10.213") if part in _told(status, text)], text


@pytest.mark.parametrize("url", [
    pytest.param(f"https://{HOST}:8443/v1/find?api_key={KEY}", id="no place for the query"),
    pytest.param(f"http://{HOST}:80a/v1/find?api_key={KEY}&q={{q}}", id="a port that is no number"),
    pytest.param(f"ftp://{HOST}/v1/find?api_key={KEY}&q={{q}}", id="another scheme"),
    pytest.param(f"/v1/find?api_key={KEY}&q={{q}}", id="no host"),
])
def test_a_url_curio_cannot_ask_is_no_search_set_up(monkeypatch, url):
    status, text, asked = _searched(monkeypatch, url, lambda _sent: pytest.fail("the URL was asked"))
    assert (status, asked) == ("error", [])
    assert text == agent_text.message("tools.search-not-configured", q="{q}")
    assert not [part for part in PARTS if part in _told(status, text)]


def test_nothing_of_the_address_reaches_the_chat_its_record_or_the_model(
        client, user_and_token, tmp_curio, scripted, monkeypatch):  # noqa: F811 - the fixture above
    """A whole turn of the Researcher, whose search could not reach its
    provider: its answer, the saved chat and every request to its model."""
    monkeypatch.setenv("CURIO_SEARCH_URL", f"https://{HOST}:8443/v1/{KEY}/find?q={{q}}")

    def fails(_method, sent, **_kwargs):
        raise requests.exceptions.ConnectionError(f"Max retries exceeded with url: {sent}")

    monkeypatch.setattr(egress, "_default_request", fails)
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, RS)
    testing_provider.push_replies(
        _tail({"toolRequest": {"tool": "web.search", "params": {"q": "oaks"}}}), "The search did not work.")
    payload = _run(client, scripted, pid, att, "How many oaks are there?")
    turns = _turns(client, scripted, pid, att)
    (call,) = turns[-1]["execution"]["toolCalls"]
    said = agent_text.message("tools.search-provider-failed")
    assert (call["tool"], call["status"], call["reason"], call["detail"]) == ("web.search", "error", said, said)
    read = json.dumps(testing_provider.captured(), default=str)
    assert said in read
    for held in (json.dumps(payload), json.dumps(turns), read):
        assert KEY not in held and HOST not in held

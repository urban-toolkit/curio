"""A web search that failed tells its model why, and nothing of its URL's query.

``CURIO_SEARCH_URL`` (``--agent-search-url``) can hold a search provider's key
in its query, and the words of a request that failed repeat the URL it failed
on. The chat and the turn's record cut that query (``tool_rounds``), but the
call's result, which the model reads and could repeat in its reply, held it.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.infrastructure import egress

#: A made-up key of a search provider, whose URL holds it.
KEY = "made-up-search-key-0123456789"
HOST = "search.example.org"


@pytest.mark.parametrize("words", [
    pytest.param(f"HTTPSConnectionPool(host='{HOST}', port=443): Max retries exceeded with url: /v1?api_key={KEY}&q=oaks "
                 "(Caused by ConnectTimeoutError(None, 'the connection timed out'))", id="a connection"),
    pytest.param(f"the request failed for https://{HOST}/v1?q=oaks&api_key={KEY}", id="a whole URL"),
])
def test_a_failed_search_says_why_without_its_urls_key(monkeypatch, words):
    monkeypatch.setenv("CURIO_SEARCH_URL", f"https://{HOST}/v1?api_key={KEY}&q={{q}}")
    asked = []

    def fetch(url, **_kwargs):
        asked.append(url)
        raise ConnectionError(words)

    monkeypatch.setattr(egress, "fetch", fetch)
    status, text = tools._execute_web_search({"q": "oaks"})
    assert asked == [f"https://{HOST}/v1?api_key={KEY}&q=oaks"]
    assert status == "error" and HOST in text and "failed" in text, text
    assert KEY not in text, "the search provider's key is in what the model reads"

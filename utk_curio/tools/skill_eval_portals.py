"""The Discovery Catalog's portals as the skill evaluations' text runs meet them: recorded, never live.

An agent that looks for data searches the portals of the Discovery Catalog,
has a dataset described before it proposes its download, and has the links of
its candidates and of its node code probed. A worker of the text set
(``skill_eval_worker.py``) answers each of those requests from the copy CI's
tests read (:data:`RECORDED`, which ``scripts/record_discovery_fixtures.py``
records), so every model meets the same portals and none of them is asked
anything:

- a request the copy holds gets its recorded answer;
- a search gets the one the copy holds of the same portal whose every word is
  among its own (``text_match.matches``), so ``Chicago crime reports`` finds
  what the recorded ``crimes`` found. A portal's own search works so, and no
  two models word a search alike;
- any other request gets no answer, as from a portal that is down
  (:class:`RecordedPortals`), and the agent reads that.

The tests' own way to that copy, ``CURIO_DISCOVERY_FIXTURES``, needs
``CURIO_TESTING``, which makes a backend a test rig: another database, another
state folder, the test routes. A worker is none, so :func:`install` takes the
place of the functions that decide it, in the worker's process alone.
``web.search`` and ``web.fetch`` ask the web as they always do.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

from utk_curio import shipped
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.common.egress_policy import url_host
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.domain import text_match
from utk_curio.backend.app.discovery.infrastructure import transport

#: The recorded answers, in a checkout's tests.
RECORDED = shipped.CODE_ROOT / "utk_curio" / "backend" / "tests" / "test_discovery" / "fixtures"
#: The parameter every portal's search takes its words in.
_WORDS = "q"
#: What the name of a portal's host is looked up as, so that none is: an
#: address the egress policy takes, and nothing connects to it.
_ADDRESS = "93.184.216.34"
#: The functions :func:`install` takes the place of, by their module and name.
SEAMS = (
    (transport, "build_transport"),
    (transport, "fixture_root"),
    (verify, "verify_endpoint"),
)


def _search(url: str) -> tuple[str, tuple]:
    """The words *url* searches for, "" when it searches for none, and all
    else it asks."""
    parts = urlsplit(url)
    asked = parse_qsl(parts.query, keep_blank_values=True)
    words = " ".join(value for name, value in asked if name == _WORDS)
    return words, (parts.netloc, parts.path, *((name, value) for name, value in asked if name != _WORDS))


class RecordedPortals(transport.FixtureDiscoveryTransport):
    """Every portal, answering from the recorded copy."""

    def __init__(self) -> None:
        super().__init__(RECORDED)
        self._searches = [(words, rest, url) for url in self.index for words, rest in [_search(url)] if words]
        sources = DiscoveryCatalog().manifests()
        named = [url for source in sources for url in (source.provider.base_url, source.homepage) if url]
        self._hosts = {url_host(url.split(" ")[0]) for url in (*self.index, *named)} - {None}

    def answers_for(self, url: str) -> bool:
        """Whether *url* is on a portal's host, or on one under it: a source's
        of the Discovery Catalog, or one the copy holds answers of."""
        host = url_host(url) or ""
        return any(host == held or host.endswith(f".{held}") for held in self._hosts)

    def _entry(self, url: str) -> dict:
        words, rest = _search(url)
        held = [(len(text_match.query_words(said)), of) for said, asked, of in self._searches
                if words and asked == rest and text_match.matches(said, words)]
        try:
            return super()._entry(url if url in self.index or not held else max(held)[1])
        except transport.FixtureMissing:
            raise transport.DiscoveryTransportError(
                f"{urlsplit(url).hostname} gave no answer to this request", unanswered=True) from None

    def probe(self, _method: str, url: str) -> tuple[int, dict, bytes, None]:
        """What a probe of the link *url* is answered, as ``egress.fetch``
        takes a request's answer: its status, headers and body, and no
        redirect."""
        entry = self._entry(url)
        body = self._bytes(url, entry) if "file" in entry else b""
        return int(entry.get("status", 200)), dict(entry.get("headers") or {}), body, None


def install() -> None:
    """Have this process's Discovery Catalog, and the probes of links on its
    portals' hosts, answer from the recorded copy, for good: each of
    :data:`SEAMS`, by a function that takes the same parameters."""
    portals = RecordedPortals()
    verify_endpoint = verify.verify_endpoint

    def _build_transport(*, budget=None):
        return portals

    def _fixture_root():
        # For what took build_transport by its name as it was imported, and
        # for the OpenStreetMap loader, which asks from Node.
        return str(RECORDED)

    def _verify_endpoint(url, *, request_fn=None, resolver=None, budget=None, headers=None, params=None):
        if request_fn is None and isinstance(url, str) and portals.answers_for(url):
            request_fn, resolver = portals.probe, lambda _host: [_ADDRESS]
        return verify_endpoint(url, request_fn=request_fn, resolver=resolver, budget=budget, headers=headers,
                               params=params)

    for (module, name), stand_in in zip(SEAMS, (_build_transport, _fixture_root, _verify_endpoint)):
        setattr(module, name, stand_in)

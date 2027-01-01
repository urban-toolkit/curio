"""The data portals answer the skill evaluations' text runs from a recorded copy, the same for every model.

``agent_eval.py skills`` asks an agent for data, and the agent searches the
Discovery Catalog's portals, which change from day to day. So a worker of the
text set (``skill_eval_worker.Worker``) answers every request to one from the
copy these tests read (``skill_eval_portals.py``, over
``test_discovery/fixtures``): what the copy holds as it was recorded, a search
in other words by the one the copy holds of it, and anything else as a portal
that gave no answer, which the agent reads. Nothing here asks a portal
(``netguard`` ends a test that does), and none of it goes through
``CURIO_DISCOVERY_FIXTURES``, which the tests' own rig reads and a worker,
being none, does not.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import json
import os

import pytest

from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_retries import _parameters

CHICAGO = "source.cityofchicago.data-portal@1"
#: The portal's table of every crime since 2001, and its page.
CRIMES = "ijzp-q8t2"
PAGE = f"https://data.cityofchicago.org/d/{CRIMES}"
#: Each search of that portal the copy holds, with what it finds first, and
#: other words that ask the same.
WORDINGS = {
    "crimes": (CRIMES, ("crime", "Crimes - 2001 to Present", "Chicago reported crimes since 2001")),
    "building footprints": ("syp8-uezg", (
        "Chicago building footprint", "building footprints of the City of Chicago, from its data portal")),
}
#: The portals whose search the copy holds other words of alone.
SILENT = {CHICAGO, "source.esri.hub-opendata@1", "source.uk.data-gov@1"}


@pytest.fixture()
def portals(app, monkeypatch):
    """The recorded portals in place of the live ones, as a worker puts them
    for its whole life, taken off after the test."""
    from utk_curio.tools import skill_eval_portals

    monkeypatch.delenv("CURIO_DISCOVERY_FIXTURES", raising=False)
    for module, name in skill_eval_portals.SEAMS:
        monkeypatch.setattr(module, name, getattr(module, name))
    skill_eval_portals.install()
    return skill_eval_portals


def _asked(tool: str, **params) -> tuple[str, str]:
    """What an agent's call of *tool* answers: its status and its text."""
    from utk_curio.backend.app.agents.application import tools

    return tools.execute_read_tool(tool, user_key="guest", project_id="", target=None, params=params)


def _found(**params) -> tuple[list, dict]:
    """What a search of the portals finds, each by its source and resource,
    and the sources that did not answer it, each with its status."""
    status, text = _asked("discovery.search", **params)
    assert status == "ok", text
    found = json.loads(text)
    return ([(row["sourceId"], row["resourceId"]) for row in found["resources"]],
            {row["sourceId"]: row["status"] for row in found.get("unavailableSources") or []})


@pytest.mark.parametrize("held", WORDINGS)
def test_a_portals_search_finds_what_the_copy_holds_of_it_in_whatever_words(portals, held):
    """No two models word a search alike, and a portal finds the same table
    by any of them."""
    first, others = WORDINGS[held]
    recorded, _ = _found(q=held, sourceId=CHICAGO)
    assert recorded[0] == (CHICAGO, first) and {source for source, _ in recorded} == {CHICAGO}
    for words in others:
        assert _found(q=words, sourceId=CHICAGO)[0] == recorded, words
    # A search of every source asks that portal too.
    found, silent = _found(q=others[-1])
    assert found == recorded and CHICAGO not in silent


def test_a_request_the_copy_does_not_hold_is_a_portal_that_gave_no_answer(portals):
    """The agent reads which portal it was, and no portal is asked: of one
    source, the tool's own failure; of every source, each silent one by its
    id, beside what the others found; of a table, why none can be proposed."""
    from utk_curio.backend.app.agents.application.proposals import acquire

    status, text = _asked("discovery.search", q="police incidents", sourceId=CHICAGO)
    assert status == "error" and "data.cityofchicago.org gave no answer to this request" in text, text
    found, silent = _found(q="aerial photo Nairobi")
    assert found == [] and {source for source, said in silent.items() if said == "failed"} == SILENT, silent
    status, text, part = acquire._mint_discovery_acquire(
        "guest", "", {}, {"params": {"sourceId": CHICAGO, "resourceId": "aaaa-1111"}})
    assert (status, part) == ("refused", None), text
    assert "'aaaa-1111': data.cityofchicago.org gave no answer to this request" in text, text


def test_a_search_is_answered_by_one_that_asks_the_same_but_for_its_words(portals):
    """A search that lacks the recorded one's words, one of another page of
    the results and one of another portal get no answer."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    recorded = portals.RecordedPortals()
    [url] = [url for url in recorded.index if "data.cityofchicago.org" in url and "q=crimes" in url]
    answered = recorded.json_get(url)
    assert recorded.json_get(url.replace("q=crimes", "q=crimes+near+schools")) == answered
    for other in (url.replace("q=crimes", "q=schools"), f"{url}&offset=10",
                  url.replace("data.cityofchicago.org", "data.cityofnewyork.us")):
        with pytest.raises(transport.DiscoveryTransportError) as silent:
            recorded.json_get(other)
        assert silent.value.unanswered and "gave no answer to this request" in str(silent.value)


def test_a_candidates_link_to_a_portal_is_checked_in_the_copy_and_any_other_as_ever(app, monkeypatch):
    """The links of a card's rows are probed before the user sees them, and
    those of node code before it lands: one on a portal's host is answered as
    the portal was recorded, so a link to a real dataset that a model writes
    from memory checks out as it does live, and one on any other host goes to
    the probe as it came."""
    from utk_curio.backend.app.agents.application import verify
    from utk_curio.tools import skill_eval_portals

    probe, asked = verify.verify_endpoint, []

    def _probe(url, *, request_fn=None, resolver=None, budget=None, headers=None, params=None):
        asked.append((url, request_fn is None, resolver is None))
        return probe(url, request_fn=request_fn, resolver=resolver) if request_fn else {"status": "verified"}

    for module, name in skill_eval_portals.SEAMS:
        monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setattr(verify, "verify_endpoint", _probe)
    skill_eval_portals.install()
    page = verify.verify_external_source(PAGE)
    assert (page["status"], page["datasetId"]) == ("verified", CRIMES), page
    written = verify.verify_external_source("https://data.cityofchicago.org/resource/hz9b-7nh8.json")
    assert (written["status"], written["datasetId"]) == ("verified", "hz9b-7nh8"), written
    gone = verify.verify_external_source("https://data.cityofchicago.org/resource/aaaa-1111.json")
    assert gone["status"] == "unreachable" and "gave no answer to this request" in gone["detail"], gone
    assert asked and not any(live for _, live, _ in asked), asked
    asked.clear()
    elsewhere = "https://data.example.org/areas.geojson"
    assert verify.verify_endpoint(elsewhere) == {"status": "verified"}
    assert asked == [(elsewhere, True, True)]


def test_the_web_is_asked_as_ever(portals, monkeypatch):
    """web.fetch and web.search ask the web, a portal's page among it."""
    from utk_curio.backend.app.agents.infrastructure import egress

    asked = []

    def _fetch(url, **given):
        asked.append((url, given.get("request_fn"), given.get("resolver")))
        raise egress.EgressRefused("no test asks the web")

    monkeypatch.setattr(egress, "fetch", _fetch)
    monkeypatch.setenv("CURIO_SEARCH_URL", "http://searxng:8080/search?q={q}&format=json")
    _asked("web.fetch", url=PAGE)
    _asked("web.search", q="crimes")
    assert asked == [(PAGE, None, None), ("http://searxng:8080/search?q=crimes&format=json", None, None)]


def test_the_recorded_portals_change_nothing_else_of_the_process(app, monkeypatch):
    """Each stand-in takes what its function takes, by the same names, kinds
    and defaults, so a call reaches it as it would the function; no variable
    changes, CURIO_TESTING's among them; and a module that took the transport
    by its name as it was imported is answered from the copy too."""
    from utk_curio.backend.app.discovery.application import source_tiles
    from utk_curio.tools import skill_eval_portals

    monkeypatch.delenv("CURIO_DISCOVERY_FIXTURES", raising=False)
    before = {}
    for module, name in skill_eval_portals.SEAMS:
        before[module, name] = getattr(module, name)
        monkeypatch.setattr(module, name, before[module, name])
    environment = dict(os.environ)
    skill_eval_portals.install()
    for (module, name), function in before.items():
        stand_in = getattr(module, name)
        assert stand_in is not function, f"{module.__name__}.{name} is as it was"
        assert _parameters(stand_in) == _parameters(function), f"{module.__name__}.{name}"
    assert dict(os.environ) == environment
    assert source_tiles.build_transport().root == skill_eval_portals.RECORDED


@pytest.mark.parametrize("looks", [False, True], ids=["text", "visual"])
def test_a_worker_of_the_text_set_asks_no_portal_and_one_of_the_visual_set_is_as_it_was(
        looks, app, tmp_path, monkeypatch):
    """A visual run's maps draw the tiles their photos' services send, and its
    agents search no portal."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.tools import skill_eval_portals, skill_eval_tab, skill_eval_worker

    installed = []
    calls._taken_off_after(monkeypatch)
    monkeypatch.setattr(skill_eval_portals, "install", lambda: installed.append(True))
    monkeypatch.setattr(skill_eval_worker, "create_app", lambda settings: app)
    monkeypatch.setattr(skill_eval_tab, "serve", lambda app: "http://localhost:1")
    monkeypatch.setattr(skill_eval_tab, "Tab", lambda page, backend: None)
    monkeypatch.setattr(dataflow_docs, "BACKGROUND", dataflow_docs.BACKGROUND)
    endpoint = skill_evals.Endpoint(base_url="https://llm.example.org/v1", api_key="k", model="finder")
    if looks:
        worker = skill_eval_worker.VisualWorker(endpoint, tmp_path / "results", page="http://localhost:2")
    else:
        worker = skill_eval_worker.Worker(endpoint, tmp_path / "results", stop_early=True)
    worker.context.pop()
    assert installed == ([] if looks else [True])

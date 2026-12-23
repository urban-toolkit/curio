"""The Dataset Finder finds an aerial photo, and a person adds it from its chat.

A photo that the Discovery Catalog lists as map tiles is an endpoint: adding it
downloads nothing, and a map asks the photo's own service for each tile it
draws. The Dataset Finder finds one with ``discovery.search``. A person then adds
it in one of two ways, and both are here:

- on the card of the Finder's candidates, whose button says Add to Data Catalog,
  then Added. Nothing on that card speaks of a download;
- by applying the Finder's own proposal (``discovery.acquire``), whose review
  says that adding the photo downloads nothing. Once applied, the review says so
  and offers its Apply no more.

The photo is in the account's Data Catalog from then on, and not before. All of
it is Curio's own work on the shipped source of Cook County's photo, but for the
model's replies, which are scripted. Nothing asks the photo's service for a
single tile: neither the page nor Curio's backend.

Frame for the owner: the card of the candidates once the photo is added.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_dataset_finder_photo_e2e.py -v
"""

from __future__ import annotations

import contextlib
import json
import uuid
from collections import Counter
from collections.abc import Iterator
from typing import NamedTuple

import pytest
from playwright.sync_api import Locator, expect

from utk_curio.backend.app.agents.domain import builtin

from .test_agent_chat_e2e import CHAT_PANEL_SELECTOR, _open_chat, _open_dataflow_with_agent, _send
from .utils import (
    api_json,
    captured_agent_prompts,
    install_session_cookie,
    photo_service,
    save_workflow_test_screenshot,
    stub_db_user,
    use_scripted_llm,
)

pytestmark = pytest.mark.accounts

STEM = "dataset-finder-photo"
FINDER = "agent.curio.dataset-finder@1"
#: The shipped source of Cook County's photo, and the photo, by their ids and by
#: the names the Discovery Catalog gives them.
SOURCE, SOURCE_NAME = "source.cookcounty.aerial-imagery-2025@1", "Cook County Aerial Imagery 2025"
RESOURCE, PHOTO = "photo", "Cook County aerial photo 2025"

#: What the person asks for.
ASK = "Find an aerial photo of Cook County."


def _calls(tool: str, **arguments) -> dict:
    """A reply of the model that calls *tool*."""
    return {"text": "", "toolCalls": [{"name": tool, "arguments": arguments}]}


#: The search names its source, which answers it from its manifest: one that
#: names none asks every portal.
SEARCH = _calls("discovery.search", q="aerial photo", sourceId=SOURCE)
PROPOSE = _calls("discovery.acquire", sourceId=SOURCE, resourceId=RESOURCE)

#: The reply that puts the photo on a card of candidates, and its words.
FOUND = "Cook County publishes a photo of the whole county from the air."
CANDIDATES = {"datasetCandidates": {"lanes": {
    "external": [{
        "name": PHOTO, "sourceType": "discovery", "provider": "Cook County", "coverage": "Cook County, 2025",
        "sourceId": SOURCE, "resourceId": RESOURCE,
        # The photo needs nothing, and the prompt asks for an empty requirement then.
        "requirement": "",
        "fit": {"score": 96, "rationale": "the whole county from the air, its streets and sidewalks in sight"},
    }],
    "catalog": [],
}}}
OFFER = f"{FOUND}\n```curio.v1\n{json.dumps(CANDIDATES)}\n```"
CARD = "Dataset candidates"
#: The last reply of a turn that proposed to add the photo.
PROPOSED = "Review it above to add it."

#: All that a card says: its text, and the names and the tooltips of its parts.
_SAYS_JS = """(card) => [card.innerText, ...[card, ...card.querySelectorAll('*')].flatMap(
    (part) => ['aria-label', 'data-tooltip', 'title'].map((name) => part.getAttribute(name) || ''))].join('\\n')"""


class Chat(NamedTuple):
    """A Dataset Finder's chat, and the account and the dataflow it is of."""

    panel: Locator
    backend: str
    token: str
    dataflow: str

    def told(self, call: int) -> str:
        """What Curio answered the model's tool call number *call* with, counted
        from 1."""
        answer = captured_agent_prompts(self.backend, dataflow=self.dataflow)[call][-1]
        assert (answer["role"], answer["is_error"]) == ("tool", False), answer
        return answer["content"]

    def photos_added(self) -> list[str]:
        """The titles of what the account added of the source to its Data Catalog."""
        listed = api_json(f"{self.backend}/api/datasets/catalog", self.token)["items"]
        return [
            item["title"] for item in listed
            if item["origin"] == "imported" and (item["discoverySource"] or {}).get("sourceId") == SOURCE
        ]


@contextlib.contextmanager
def _the_finder_answered(page, frontend: str, backend: str, *replies, last: str) -> Iterator[Chat]:
    """The chat of a Dataset Finder, on a new account's own dataflow, that
    answered :data:`ASK` with the model's *replies*, the last of which says
    *last*. The photo is not in the account's Data Catalog as the block starts,
    and as it ends nothing has asked the photo's service for anything."""
    username = f"photo_finder_{uuid.uuid4().hex[:8]}"
    page.emulate_media(reduced_motion="reduce")
    token = stub_db_user(backend, username=username, name="Photo Finder")["token"]
    install_session_cookie(page, frontend, token)
    use_scripted_llm(backend, token)
    finder = builtin.get_builtin_manifest(FINDER)
    with photo_service(page, SOURCE) as photo:
        before = Counter(photo.asked_by_the_backend(backend))
        dataflow, _attachment, _base = _open_dataflow_with_agent(
            {"page": page, "frontend": frontend, "backend": backend, "token": token, "username": username},
            finder, project_name="A county from the air", replies=replies, native_tools=True,
        )
        panel = _open_chat(page, finder)
        _send(panel, ASK)
        expect(panel.get_by_text(last, exact=True)).to_be_visible(timeout=30000)
        # The box offers Send again once the turn is over.
        expect(panel.get_by_role("button", name="Send", exact=True)).to_be_visible(timeout=30000)
        chat = Chat(panel, backend, token, dataflow)
        assert chat.photos_added() == []
        yield chat
        assert photo.hosts == set(), "the page asked for something outside the stack"
        asked = Counter(photo.asked_by_the_backend(backend)) - before
        assert not asked, f"Curio's backend asked the photo's service for {list(asked)}"


def test_the_card_of_a_finders_candidates_adds_the_photo_and_speaks_of_no_download(
    page, frontend_server, current_server,
):
    with _the_finder_answered(page, frontend_server, current_server, SEARCH, OFFER, last=FOUND) as chat:
        # The search found the photo, and told the model that it comes as map tiles.
        [found] = json.loads(chat.told(1))["resources"]
        assert (found["sourceId"], found["resourceId"], found["name"]) == (SOURCE, RESOURCE, PHOTO)
        assert (found["returns"], found["alreadyInDataCatalog"]) == ("tiles", False)

        card = chat.panel.get_by_role("group", name=CARD, exact=True)
        expect(card.get_by_role("checkbox", name=f"Select {PHOTO}", exact=True)).to_be_visible(timeout=15000)
        add = card.get_by_role("button")
        expect(add).to_have_text("Add to Data Catalog")
        assert "download" not in card.evaluate(_SAYS_JS).lower()

        add.click()
        expect(add).to_have_text("Added", timeout=30000)
        expect(add).to_be_disabled()
        expect(card.get_by_role("status")).to_have_text(f"{PHOTO} is in your Data Catalog.")
        assert "download" not in card.evaluate(_SAYS_JS).lower()
        assert chat.photos_added() == [PHOTO]

        page.mouse.move(0, 0)
        save_workflow_test_screenshot(
            page, STEM, test_name="added", fit_reactflow=False, sweep_toasts=True,
            clip_selector=f'{CHAT_PANEL_SELECTOR} [role="group"][aria-label="{CARD}"]',
        )


def test_a_photo_the_finder_proposes_is_added_as_its_review_is_applied_which_settles_it(
    page, frontend_server, current_server,
):
    """The review went on offering Apply once the photo was in the Data Catalog."""
    with _the_finder_answered(page, frontend_server, current_server, SEARCH, PROPOSE, PROPOSED, last=PROPOSED) as chat:
        # The model is told that nothing is added yet, and that nothing downloads.
        told = chat.told(2)
        assert "which downloads nothing" in told and "do NOT assume it was added" in told, told

        review = chat.panel.get_by_role("group", name=f"Review proposal: Add endpoint · {PHOTO}", exact=True)
        expect(review.get_by_text(f"Review: Add endpoint · {PHOTO}", exact=True)).to_be_visible(timeout=15000)
        expect(review.get_by_text(f"{PHOTO} · {SOURCE_NAME} · Adding it downloads nothing", exact=True)).to_be_visible()
        assert "download" not in review.evaluate(_SAYS_JS).lower().replace("adding it downloads nothing", "")

        review.get_by_role("button", name="Apply", exact=True).click()
        expect(review.get_by_text("Applied", exact=True)).to_be_visible(timeout=30000)
        expect(review.get_by_role("button")).to_have_count(0)
        expect(chat.panel.get_by_text(f"Applied: {PHOTO} is in your Data Catalog.", exact=True)).to_be_visible()
        assert chat.photos_added() == [PHOTO]

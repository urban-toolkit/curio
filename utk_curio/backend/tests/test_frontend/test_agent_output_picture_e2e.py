"""Playwright E2E: the View Analyst sees a photo a Simple View shows (node.output.picture).

Ana owns a dataflow whose Python node returns the committed street survey's
three photos, as a collection's rows come to node code, and a Simple View,
"Survey photos", shows them as cards. The View Analyst is on her canvas. She
runs the photos, and her Simple View draws them. She asks what the first
photo shows; the scripted model calls node.output.picture on the Simple View,
for the file its first row names in ``image_url``, and the server draws that
photo.

The model's next request holds the picture, a JPEG within the bounds of a
picture, on the call's result, which says the server drew row 0's file from
the last results. Her chat shows the same picture on its card, which names
the Simple View and the row and says the server drew it; the server keeps it
for her, and the chat it keeps holds the picture's id, never its bytes.
(``test_agent_view_pictures_e2e.py`` has the chart's case, drawn by the
asker's tab.)

The model is Curio's scripted one, on Ana's settings, which calls tools
natively and takes pictures.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import (
    IMAGE_JS,
    MAX_BYTES,
    MAX_SIDE,
    TIMES,
    Room,
    _node,
    dataflow,
    kept_for_the_asker,
    send,
)
from .test_dashboard_page_e2e import _CARD_PHOTOS_DREW_JS, PHOTOS_CODE
from .utils import (
    api_json,
    captured_agent_prompts,
    play_node,
    script_agent_replies,
    use_scripted_llm,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER_NAME = "Output Picture Owner"
PROJECT = "Agent output picture"
AGENT = "agent.curio.view-analyst@1"
AGENT_NAME = "View Analyst"
PHOTOS, VIEW = "output-picture-photos", "output-picture-view"
TITLE = "Survey photos"
ASKED = "What does the first photo show?"
REPLY = "The first photo shows a street."
#: How every JPEG starts in base64, as a JSON field would hold its bytes.
JPEG_IN_BASE64 = "/9j/"

#: The model's native call: the file row 0 of the Simple View's rows names
#: in ``image_url``, a collection's link to the photo itself.
LOOK = {"text": "", "toolCalls": [{
    "name": "node.output.picture", "arguments": {"nodeId": VIEW, "row": 0, "column": "image_url"},
}]}


def _spec() -> dict:
    return dataflow(PROJECT, [
        _node(PHOTOS, "curio.builtin/python-computation", 0, PHOTOS_CODE),
        _node(VIEW, "curio.builtin/vis-simple", 700, "", title=TITLE),
    ], PHOTOS, VIEW)


class _Room(Room):
    """Ana's dataflow, with the View Analyst on its canvas."""

    def attach_analyst(self) -> None:
        """The View Analyst on the canvas, answering on Ana's scripted model."""
        token = self.tokens[self.owner]
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": AGENT})
        self.attachment_id = api_json(
            f"{base}/attachments", token, method="POST", payload={"coord": AGENT, "target": {"kind": "canvas"}},
        )["attachmentId"]


@pytest.fixture()
def room(app_frontend: "FrontendPage", current_server: str, browser):
    opened = _Room(app_frontend.base_url, current_server, browser, _spec())
    try:
        yield opened
    finally:
        opened.close()


def _open_chat(page):
    """Click the View Analyst's avatar in the canvas's dock, and return its chat panel."""
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {AGENT_NAME}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {AGENT_NAME}"))
    expect(panel).to_be_visible(timeout=20000)
    return panel


def _the_picture_sent(room: Room) -> dict:
    """The one picture the model was shown, as the scripted model's capture
    names it (``{mediaType, bytes, sha256, width, height}``): a JPEG within a
    picture's bounds, on the result of the call that asked for it, which
    says what the server drew and from whose results."""
    captured = captured_agent_prompts(room.backend, dataflow=room.project_id)
    shown = [
        (index, message, picture["picture"])
        for index, messages in enumerate(captured)
        for message in messages if isinstance(message, dict)
        for picture in message.get("pictures") or () if isinstance(picture, dict) and "picture" in picture
    ]
    results = [str(message.get("content"))[:300] for messages in captured for message in messages
               if isinstance(message, dict) and message.get("role") == "tool"]
    assert len(shown) == 1, f"the model was shown {len(shown)} pictures, not one; the calls' results said {results}"
    index, message, picture = shown[0]
    assert index >= 1 and message.get("role") == "tool", (
        f"the picture came in request {index}, on a {message.get('role')} message, not on the call's result"
    )
    assert picture["mediaType"] == "image/jpeg", picture
    assert 0 < picture["width"] <= MAX_SIDE and 0 < picture["height"] <= MAX_SIDE, picture
    assert 0 < picture["bytes"] <= MAX_BYTES, picture
    said = (f"the server drew row 0's file in 'image_url' from the dataflow's last results, "
            f"{picture['width']} {TIMES} {picture['height']} pixels")
    assert said in str(message.get("content")), f"the call's result said {str(message.get('content'))[:300]!r}"
    return picture


def _askers_card(panel, picture: dict) -> str:
    """The asker's card in *panel*: it names the Simple View and the row, shows
    *picture* (the same JPEG, decoded at its size) and says the server drew
    it and only she sees it. Returns the card's picture id."""
    card = panel.locator("[data-curio-picture]")
    expect(card).to_have_count(1, timeout=30000)
    expect(card).to_contain_text(f"Looked at {TITLE}, row 0")
    image = card.locator("img")
    expect(image).to_be_visible(timeout=30000)
    width, height = picture["width"], picture["height"]
    expect(card).to_contain_text(f"As the server drew it, {width} {TIMES} {height}. Only you see this picture.")
    drawn = image.evaluate(IMAGE_JS)
    held = base64.b64decode(drawn["base64"])
    assert (drawn["width"], drawn["height"], drawn["type"]) == (width, height, "image/jpeg"), (
        f"the card shows a {drawn['width']} x {drawn['height']} {drawn['type']}, not the {width} x {height} JPEG"
    )
    assert hashlib.sha256(held).hexdigest() == picture["sha256"], "the card shows another picture than the model's"
    return card.get_attribute("data-curio-picture")


def _chat_holds_only_its_id(room: Room, picture_id: str, picture: dict) -> None:
    """The chat as the server keeps it holds the picture's part, with its id,
    the row and its size, and never its bytes."""
    session = room.session()
    assert JPEG_IN_BASE64 not in json.dumps(session), "the chat the server keeps holds a picture's bytes"
    parts = [part for turn in session["turns"] for part in turn.get("content") or [] if part.get("type") == "picture"]
    assert [{key: value for key, value in part.items() if key != "askedBy"} for part in parts] == [{
        "type": "picture", "pictureId": picture_id, "nodeId": VIEW, "tool": "node.output.picture", "row": 0,
        "title": TITLE, "width": picture["width"], "height": picture["height"],
    }], parts
    assert parts[0]["askedBy"]["name"] == OWNER_NAME, parts


def test_the_view_analyst_sees_a_photo_a_simple_view_shows_and_the_askers_chat_shows_its_picture(room):
    owner = room.person(f"output_picture_owner_{uuid.uuid4().hex[:8]}", OWNER_NAME, owns=True)
    room.attach_analyst()
    room.open(owner, "owner")

    # Ana runs the photos, and her Simple View draws the survey's three.
    play_node(owner, PHOTOS)
    wait_for_node_done(owner, PHOTOS, timeout_ms=180000)
    owner.wait_for_function(_CARD_PHOTOS_DREW_JS, arg=[VIEW, 3], timeout=60000)

    # Ana asks, and the model looks at the first photo.
    script_agent_replies(room.backend, LOOK, REPLY, dataflow=room.project_id, native_tools=True, pictures=True)
    panel = _open_chat(owner)
    send(panel, ASKED)
    expect(panel.get_by_text(REPLY)).to_be_visible(timeout=90000)

    # The model's request after its call held the photo the server drew from
    # the last results; her chat shows that picture on its card, which the
    # server serves her.
    picture = _the_picture_sent(room)
    picture_id = _askers_card(panel, picture)
    kept_for_the_asker(room, picture_id, picture, others=())
    _chat_holds_only_its_id(room, picture_id, picture)

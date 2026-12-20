"""Playwright E2E: an agent sees a chart as the asker's tab draws it (view.picture).

Ana owns a dataflow whose loader feeds a Vega-Lite chart, "Rides by hour".
She imported an agent that looks at charts (no agent Curio ships asks for a
picture yet) and attached it to the chart. Ben, an editor she invited, has
the dataflow open too, and both have the agent's chat open.

Ana's tab has drawn the chart. She asks what it shows; the scripted model
calls view.picture on the chart, and the turn asks Ana's tab for a picture:
her tab draws the chart with the chart's own view and sends it, once, and
Ben's tab sends nothing. The model's next request holds that picture, as
large as the chart Ana's tab shows and with its bars, and it is the picture
Ana's chat shows on its card, read for her alone. Ben's chat shows the card
too, saying the picture showed Ana's view of her own results, without the
picture, which the server refuses him. The chat as the server keeps it holds
the picture's id, never its bytes.

The model is Curio's scripted one, on Ana's settings, which calls tools
natively and takes pictures.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from io import BytesIO
from typing import TYPE_CHECKING
from urllib.error import HTTPError

import pytest
from playwright.sync_api import expect

from .utils import (
    api_json,
    assert_vega_canvas_rendered,
    captured_agent_prompts,
    frame_nodes,
    node_locator,
    read_node_error_text,
    run_all_and_wait,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER, EDITOR = "pictures_owner_e2e", "pictures_editor_e2e"
OWNER_NAME, EDITOR_NAME = "Pictures Owner", "Pictures Editor"
PROJECT = "Agent pictures"
LOADER, CHART = "pictures-rides", "pictures-chart"
TITLE = "Rides by hour"
LOADER_CODE = (
    "import pandas as pd\n"
    "\n"
    'return pd.DataFrame({"hour": [6, 7, 8, 9, 10], "rides": [3, 9, 14, 8, 5]})\n'
)
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {"x": {"field": "hour", "type": "ordinal"}, "y": {"field": "rides", "type": "quantitative"}},
}, indent=2)

#: The agent Ana imports, as the Agent Catalog's import takes it: it reads
#: the dataflow and its nodes, and sees pictures of its charts and maps.
AGENT = "agent.test.chart-looker"
COORD = f"{AGENT}@1"
AGENT_NAME = "Chart Looker"
MANIFEST = {
    "id": AGENT,
    "name": AGENT_NAME,
    "category": "node",
    "version": "1.0.0",
    "capabilities": [{"id": "conversation.respond", "contractVersion": "1"}],
    "compatibleTargets": [{"kind": "node", "requires": []}],
    "prompts": {
        "system": {"path": "prompts/system.md", "variables": []},
        "instruction": {"path": "prompts/chat.md", "variables": []},
    },
    "inputs": {"reads": ["userMessage", "nodeContext", "dataflowContext"], "requiredConfig": []},
    "tools": [{"id": "dataflow.read"}, {"id": "node.read"}, {"id": "view.picture"}],
    "provenance": {"publisher": "e2e", "trust": "imported"},
}
PROMPTS = {
    "prompts/system.md": "You are part of a visual analytics dataflow editor.",
    "prompts/chat.md": "You are Chart Looker. Look at a chart before you say what it shows.",
}

ASKED = "What does the chart show?"
REPLY = "Rides peak at eight."
#: How every PNG starts in base64, as a JSON field would hold its bytes.
PNG_IN_BASE64 = "iVBORw0KGgo"
#: The bounds of a picture (src/contracts/agentPictures.json).
MAX_SIDE, MAX_BYTES = 1600, 1048576
#: The sign between a picture's width and height on its card.
TIMES = "\N{MULTIPLICATION SIGN}"


def look(node_id: str) -> dict:
    """The model's native call of view.picture on the node *node_id*."""
    return {"text": "", "toolCalls": [{"name": "view.picture", "arguments": {"nodeId": node_id}}]}


def _node(node_id: str, node_type: str, x: int, content: str, **more) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": 0, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}, **more,
    }


def dataflow(name: str, nodes: list, source: str, target: str) -> dict:
    """The dataflow *name* of *nodes*, *source* feeding *target*."""
    edge = {"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": "in"}
    return {"name": name, "dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": nodes, "edges": [edge],
    }}


def _spec() -> dict:
    return dataflow(PROJECT, [
        _node(LOADER, "curio.builtin/data-loading", 0, LOADER_CODE),
        _node(CHART, "curio.builtin/vis-vega", 645, CHART_SPEC, title=TITLE),
    ], LOADER, CHART)


class Room:
    """The owner's dataflow, the agent she imported on one of its nodes, and
    a browser for each person who opens it."""

    def __init__(self, base: str, backend: str, browser, spec: dict):
        self.base, self.backend, self.browser, self.spec = base, backend, browser, spec
        self.contexts = []
        self.tokens: dict[str, str] = {}
        self.owner = None
        self.project_id = None
        self.attachment_id = None

    def person(self, username: str, name: str, *, owns: bool = False):
        context = self.browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
        self.contexts.append(context)
        page = context.new_page()
        login = stub_db_login(
            page, frontend_url=self.base, backend_url=self.backend, username=username, name=name,
            **({"project_name": self.spec["name"], "project_spec": self.spec} if owns else {}),
        )
        self.tokens[username] = login["token"]
        if owns:
            self.owner, self.project_id = username, login["project"]["id"]
        return page

    def attach(self, node_id: str) -> None:
        """The owner imports the agent, once, adds it to her dataflow and
        attaches it to the node *node_id*; it answers on her scripted model."""
        token = self.tokens[self.owner]
        held = api_json(f"{self.backend}/api/agents/imports", token)["agents"]
        if COORD not in {row.get("dirName") for row in held}:
            api_json(f"{self.backend}/api/agents/imports/upload", token, method="POST",
                     payload={"manifest": MANIFEST, "prompts": PROMPTS})
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": COORD})
        self.attachment_id = api_json(
            f"{base}/attachments", token, method="POST",
            payload={"coord": COORD, "target": {"kind": "node", "targetId": node_id}},
        )["attachmentId"]

    def invite(self, username: str) -> None:
        api_json(f"{self.backend}/api/projects/{self.project_id}/editors", self.tokens[self.owner],
                 method="POST", payload={"username": username})

    def open(self, page, role: str) -> None:
        """Open the dataflow's link, and wait until its room names this tab
        *role* and the canvas is bound to the dataflow's doc."""
        page.goto(f"{self.base}/dataflow/{self.project_id}", timeout=120000)
        for node in self.spec["dataflow"]["nodes"]:
            node_locator(page, node["id"]).wait_for(timeout=45000)
        try:
            page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
            page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        except Exception as exc:  # noqa: BLE001 - said in the test's words
            raise AssertionError(f"the dataflow's room never named this tab its {role}, with its doc bound") from exc

    def picture_url(self, picture_id: str) -> str:
        return (f"{self.backend}/api/agents/projects/{self.project_id}"
                f"/attachments/{self.attachment_id}/pictures/{picture_id}")

    def session(self) -> dict:
        """The chat as the server keeps it."""
        return api_json(
            f"{self.backend}/api/agents/projects/{self.project_id}/attachments/{self.attachment_id}/session",
            self.tokens[self.owner],
        )

    def close(self) -> None:
        for context in self.contexts:
            try:
                context.close()
            except Exception:  # noqa: BLE001 - a context the test closed already
                pass


@pytest.fixture()
def room(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Room(app_frontend.base_url, current_server, browser, _spec())
    try:
        yield opened
    finally:
        opened.close()


#: How a tab's console line begins when the tab could not draw a picture, and
#: says which check declined it (utils/viewPictures ``drawFailed``).
TAB_SAYS = "[view.picture]"


class PictureRequests:
    """The requests a page sends about pictures: its answers to a picture a
    turn asked (POST), and its reads of a picture kept (GET); and what its
    console said of a picture it could not draw (``said``)."""

    def __init__(self, page):
        self.seen: list[tuple[str, str]] = []
        self.said: list[str] = []
        page.on("request", self._record)
        page.on("console", self._console)

    def _record(self, request) -> None:
        if "/pictures/" in request.url:
            self.seen.append((request.method, request.url))

    def _console(self, message) -> None:
        if message.text.startswith(TAB_SAYS):
            self.said.append(message.text)

    def answers(self) -> list[str]:
        return [url for method, url in self.seen if method == "POST" and "/turns/" in url]


def open_chat(page, node_id: str):
    """The agent's chat, opened from its badge on the node *node_id*. Matched
    by prefix: once a turn has run, the chat's title follows the agent's name."""
    frame_nodes(page, [node_id])
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {re.escape(AGENT_NAME)}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {re.escape(AGENT_NAME)}"))
    expect(panel).to_be_visible(timeout=20000)
    return panel


def send(panel, message: str) -> None:
    panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill(message)
    panel.get_by_role("button", name="Send", exact=True).click()


def the_picture_sent(room: Room, said: list[str] | tuple[str, ...] = ()) -> dict:
    """The one picture the model was shown, as the scripted model's capture
    names it (``{mediaType, bytes, sha256, width, height}``): on the result
    of the call that asked for it, in the request after that call. *said*,
    what the asker's tab said of a picture it could not draw, goes into the
    failure."""
    captured = captured_agent_prompts(room.backend, dataflow=room.project_id)
    shown = [
        (index, message, picture["picture"])
        for index, messages in enumerate(captured)
        for message in messages if isinstance(message, dict)
        for picture in message.get("pictures") or () if isinstance(picture, dict) and "picture" in picture
    ]
    # What each call's result said: a tab that drew nothing says why there.
    results = [str(message.get("content"))[:300] for messages in captured for message in messages
               if isinstance(message, dict) and message.get("role") == "tool"]
    assert len(shown) == 1, (
        f"the model was shown {len(shown)} pictures, not one; the calls' results said {results}; "
        f"the asker's tab said {list(said)}"
    )
    index, message, picture = shown[0]
    assert index >= 1 and message.get("role") == "tool", (
        f"the picture came in request {index}, on a {message.get('role')} message, not on the call's result"
    )
    assert picture["mediaType"] == "image/png", picture
    assert 0 < picture["width"] <= MAX_SIDE and 0 < picture["height"] <= MAX_SIDE, picture
    assert 0 < picture["bytes"] <= MAX_BYTES, picture
    return picture


# The picture an <img> on a card shows: its size once decoded, and the bytes
# of the blob it reads, in base64.
IMAGE_JS = """async (img) => {
    await img.decode();
    const blob = await (await fetch(img.src)).blob();
    const url = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
    });
    return {width: img.naturalWidth, height: img.naturalHeight, type: blob.type, base64: url.split(',', 2)[1]};
}"""


def askers_card(panel, picture: dict, title: str):
    """The asker's card in *panel*: it names the node *title*, shows *picture*
    (the same bytes, decoded at its size) and says only she sees it. Returns
    the card's picture id."""
    card = panel.locator("[data-curio-picture]")
    expect(card).to_have_count(1, timeout=30000)
    expect(card).to_contain_text(f"Looked at {title}")
    image = card.locator("img")
    expect(image).to_be_visible(timeout=30000)
    width, height = picture["width"], picture["height"]
    expect(card).to_contain_text(f"As your tab showed it, {width} {TIMES} {height}. Only you see this picture.")
    drawn = image.evaluate(IMAGE_JS)
    held = base64.b64decode(drawn["base64"])
    assert (drawn["width"], drawn["height"], drawn["type"]) == (width, height, "image/png"), (
        f"the card shows a {drawn['width']} x {drawn['height']} {drawn['type']}, not the {width} x {height} PNG"
    )
    assert hashlib.sha256(held).hexdigest() == picture["sha256"], "the card shows another picture than the model's"
    return card.get_attribute("data-curio-picture")


def kept_for_the_asker(room: Room, picture_id: str, picture: dict, others: tuple[str, ...]) -> bytes:
    """The picture's bytes as the server serves them to the owner, who asked:
    the model's picture. Everyone in *others* is refused it."""
    url = room.picture_url(picture_id)
    kept = api_json(url, room.tokens[room.owner], raw=True)
    assert hashlib.sha256(kept).hexdigest() == picture["sha256"], "the server keeps another picture than the model's"
    for username in others:
        with pytest.raises(HTTPError) as refused:
            api_json(url, room.tokens[username], raw=True)
        assert refused.value.code == 403, f"{username} read the asker's picture: {refused.value.code}"
    return kept


def chat_holds_only_its_id(room: Room, picture_id: str, node_id: str, title: str, picture: dict, asker: str) -> None:
    """The chat as the server keeps it holds the picture's part, its id and
    size, and never its bytes."""
    session = room.session()
    assert PNG_IN_BASE64 not in json.dumps(session), "the chat the server keeps holds a picture's bytes"
    parts = [part for turn in session["turns"] for part in turn.get("content") or [] if part.get("type") == "picture"]
    assert [{key: value for key, value in part.items() if key != "askedBy"} for part in parts] == [{
        "type": "picture", "pictureId": picture_id, "nodeId": node_id, "title": title,
        "width": picture["width"], "height": picture["height"],
    }], parts
    assert parts[0]["askedBy"]["name"] == asker, parts


def pixels(png: bytes) -> list[tuple]:
    from PIL import Image

    return list(Image.open(BytesIO(png)).convert("RGBA").getdata())


# The chart's canvas in the page, at the size its view laid it out at (a
# canvas holds the device's pixels).
_CHART_SIZE_JS = """(id) => {
    const canvas = document.querySelector(`.react-flow__node[data-id="${id}"] #vega${id} canvas`);
    return canvas ? [canvas.width / devicePixelRatio, canvas.height / devicePixelRatio] : null;
}"""


def test_the_askers_tab_draws_the_chart_for_the_agent_and_only_she_sees_its_picture(room):
    owner = room.person(OWNER, OWNER_NAME, owns=True)
    room.attach(CHART)
    editor = room.person(EDITOR, EDITOR_NAME)
    room.invite(EDITOR)
    anas, bens = PictureRequests(owner), PictureRequests(editor)

    # Ana's tab draws the chart.
    room.open(owner, "owner")
    run_all_and_wait(owner, timeout_ms=180000)
    status = wait_for_node_settled(owner, CHART, node_type="vis-vega", timeout_ms=120000)
    detail = read_node_error_text(node_locator(owner, CHART)) if status == "error" else ""
    assert status == "done", f"the chart did not draw in Ana's tab: {detail}"
    assert_vega_canvas_rendered(owner, CHART)
    room.open(editor, "editor")
    ana, ben = open_chat(owner, CHART), open_chat(editor, CHART)

    # Ana asks, and the model looks at the chart.
    script_agent_replies(room.backend, look(CHART), REPLY, dataflow=room.project_id,
                         native_tools=True, pictures=True)
    send(ana, ASKED)
    expect(ana.get_by_text(REPLY)).to_be_visible(timeout=90000)
    expect(ben.get_by_text(REPLY)).to_be_visible(timeout=60000)

    # The model's request after its call held the picture Ana's tab drew: as
    # large as the chart her tab shows, with its bars in Vega-Lite's blue.
    picture = the_picture_sent(room)
    shown = owner.evaluate(_CHART_SIZE_JS, CHART)
    assert shown and abs(shown[0] - picture["width"]) <= 1 and abs(shown[1] - picture["height"]) <= 1, (
        f"the picture is {picture['width']} x {picture['height']}, the chart Ana's tab shows {shown}"
    )
    assert len(anas.answers()) == 1, f"Ana's tab answered {len(anas.answers())} times: {anas.seen}"

    # Ana's chat shows that picture on its card, which the server serves her
    # alone.
    picture_id = askers_card(ana, picture, TITLE)
    kept = kept_for_the_asker(room, picture_id, picture, others=(EDITOR,))
    bars = sum(1 for r, g, b, a in pixels(kept)
               if a >= 200 and abs(r - 76) < 12 and abs(g - 120) < 12 and abs(b - 168) < 12)
    assert bars > 300, f"the picture shows {bars} pixels of the chart's bars"

    # Ben's chat shows the card without the picture, and his tab neither sent
    # one nor read one.
    theirs = ben.locator(f'[data-curio-picture="{picture_id}"]')
    expect(theirs).to_be_visible(timeout=30000)
    expect(theirs).to_contain_text(f"Looked at {TITLE}")
    expect(theirs).to_contain_text(
        f"The picture showed {OWNER_NAME}'s view of their own results, so only {OWNER_NAME} sees it.")
    expect(theirs.locator("img")).to_have_count(0)
    assert bens.seen == [], f"Ben's tab sent or read a picture: {bens.seen}"

    chat_holds_only_its_id(room, picture_id, CHART, TITLE, picture, OWNER_NAME)

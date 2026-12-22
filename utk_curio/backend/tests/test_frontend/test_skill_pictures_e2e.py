"""Playwright E2E: a skill's pictures, in the skill's details and sent to the model.

A person imports a skill of their own whose folder holds two pictures, drawn
here: a wide one, which the skill's text leads to with a caption, and a small
one, which it names nowhere. The skill's details show both under Pictures,
right after the description, each with its caption under it and as its alt
text, the small one's its path: the wide one as wide as its card, the small
one at its own size. Then an agent the import gave the skill reads the wide one
by its path in the skill's folder. The model's next request holds that picture,
on the call's result, and none of its bytes as text, and the chat shows no card
of it.

The model is Curio's scripted one, on the person's settings, which calls tools
natively and takes pictures.

A frame for the owner: the skill's details, with its pictures.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_skill_pictures_e2e.py -v
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

from utk_curio.backend.app.agents.domain import builtin

from .test_agent_chat_e2e import _goto_when_served, _open_chat, _open_dataflow_with_agent, _send
from .test_agent_view_pictures_e2e import IMAGE_JS, PNG_IN_BASE64, the_picture_sent
from .utils import (
    captured_agent_prompts,
    install_session_cookie,
    save_workflow_test_screenshot,
    script_agent_replies,
    stub_db_user,
    use_scripted_llm,
)

pytestmark = pytest.mark.accounts

STEM = "skill-pictures"
USERNAME = "skillpictures"
ANALYST = "agent.curio.view-analyst@1"
MODAL = '[data-curio-modal-shell="true"]'

NAME = "tree-pits"
CAPTION = "The five kinds of tree pit, a disc each"
WIDE, SMALL = "assets/kinds.png", "assets/a-pit.png"
SIZES = {WIDE: (900, 300), SMALL: (120, 40)}
SKILL = f"""---
name: {NAME}
description: Use this skill when a dataflow counts or maps the city's tree pits.
---

# Tree pits

A survey names five kinds of pit. The picture shows them from left to right: open, planted, fenced, grated and
paved over.

![{CAPTION}]({WIDE})
"""

ASKED = "Which kinds of tree pit does the skill show?"
REPLY = "It shows five, from an open pit to one paved over."
#: The model's native call: the picture, by its path in the skill's folder.
READ = {"text": "", "toolCalls": [{"name": "skill.read", "arguments": {"name": NAME, "path": WIDE}}]}

#: How large a skill's picture is drawn in its card (the ``figure``), and how
#: wide the card has room for.
DRAWN_JS = """(figure) => {
    const {width, height} = figure.querySelector('img').getBoundingClientRect();
    const {paddingLeft, paddingRight} = getComputedStyle(figure);
    return {width, height, room: figure.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight)};
}"""


def _png(width: int, height: int) -> bytes:
    """Five discs in a row on white, a PNG of *width* by *height* pixels."""
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(picture)
    step, radius = width / 5, height / 4
    for index, color in enumerate(["#1d4e89", "#2a9d8f", "#e9c46a", "#e76f51", "#6d597a"]):
        x, y = step * (index + 0.5), height / 2
        draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=color)
    sink = io.BytesIO()
    picture.save(sink, "PNG")
    return sink.getvalue()


def _zip(pictures: dict[str, bytes]) -> bytes:
    """The skill's folder, with *pictures* by their paths in it."""
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{NAME}/SKILL.md", SKILL)
        for path, data in pictures.items():
            archive.writestr(f"{NAME}/{path}", data)
    return sink.getvalue()


def _import(page, pictures: dict[str, bytes]) -> None:
    """Import the skill on the Skill Catalog page, given to every agent the
    review offers."""
    page.get_by_role("button", name="Import skill").click()
    dialog = page.locator(MODAL)
    with page.expect_response(lambda r: r.url.endswith("/api/agents/skills/imports/check"), timeout=20000) as checked:
        dialog.get_by_label("Skill files").set_input_files(
            files=[{"name": f"{NAME}.zip", "mimeType": "application/zip", "buffer": _zip(pictures)}],
        )
    assert checked.value.ok, checked.value.text()[:300]
    expect(dialog.locator('[data-curio-skill-review="true"]')).to_be_visible(timeout=15000)
    with page.expect_response(
        lambda r: r.url.endswith("/api/agents/skills/imports") and r.request.method == "POST", timeout=20000,
    ) as imported:
        dialog.get_by_role("button", name="Import", exact=True).click()
    assert imported.value.status == 201, imported.value.text()[:300]
    expect(dialog).to_have_count(0, timeout=15000)


def _its_details_show(page, pictures: dict[str, bytes]) -> None:
    """The skill's details draw *pictures*, the one its text leads to first."""
    page.locator(f'article[data-skill-name="{NAME}"]').get_by_role("button", name="View details").click()
    details = page.get_by_role("dialog", name="Skill details")
    expect(details.get_by_role("heading", level=3)).to_have_text(
        ["Description", "Pictures", "Serves", "Used by", "Skill info", "Text", "Files"], timeout=15000,
    )
    cards = details.locator("figure[data-curio-skill-picture]")
    expect(cards).to_have_count(2)
    for at, (path, caption) in enumerate([(WIDE, CAPTION), (SMALL, SMALL)]):
        card = cards.nth(at)
        expect(card).to_have_attribute("data-curio-skill-picture", path)
        expect(card.locator("figcaption")).to_have_text(caption)
        image = card.get_by_role("img", name=caption, exact=True)
        expect(image).to_be_visible(timeout=15000)
        shown = image.evaluate(IMAGE_JS)
        width, height = SIZES[path]
        assert (shown["width"], shown["height"], shown["type"]) == (width, height, "image/png"), path
        assert base64.b64decode(shown["base64"]) == pictures[path], f"the window shows another picture than {path}"
        # As wide as the card, never wider than it is, and in its own shape.
        drawn = card.evaluate(DRAWN_JS)
        assert abs(drawn["width"] - min(width, drawn["room"])) < 1, f"{path} is drawn at {drawn}"
        assert abs(drawn["height"] - drawn["width"] * height / width) < 1, f"{path} is drawn at {drawn}"
    # The files are listed as ever, the pictures among them.
    files = details.locator("section").filter(has=page.get_by_role("heading", name="Files", exact=True))
    expect(files.get_by_role("listitem")).to_have_text([SMALL, WIDE])
    page.mouse.move(0, 0)
    save_workflow_test_screenshot(page, STEM, test_name="skill-details", fit_reactflow=False, clip_selector=MODAL)
    page.keyboard.press("Escape")
    expect(details).to_have_count(0, timeout=10000)


def test_a_skills_pictures_show_in_its_details_and_an_agent_that_reads_one_sees_it(
    page, frontend_server, current_server,
):
    page.emulate_media(reduced_motion="reduce")
    token = stub_db_user(current_server, username=USERNAME, name="Skill Pictures User")["token"]
    install_session_cookie(page, frontend_server, token)
    pictures = {path: _png(*size) for path, size in SIZES.items()}

    _goto_when_served(page, f"{frontend_server}/catalog/skills")
    expect(page.get_by_role("heading", name="Skill Catalog", level=1)).to_be_visible(timeout=30000)
    _import(page, pictures)
    _its_details_show(page, pictures)

    # The View Analyst, which the import gave the skill, reads the picture in
    # its chat.
    use_scripted_llm(current_server, token)
    analyst = builtin.get_builtin_manifest(ANALYST)
    session = {"page": page, "frontend": frontend_server, "backend": current_server, "token": token,
               "username": USERNAME}
    project_id, _attachment_id, _base = _open_dataflow_with_agent(
        session, analyst, project_name="A skill's pictures", replies=())
    script_agent_replies(current_server, READ, REPLY, dataflow=project_id, native_tools=True, pictures=True)
    panel = _open_chat(page, analyst)
    _send(panel, ASKED)
    expect(panel.get_by_text(REPLY)).to_be_visible(timeout=60000)

    # The model's request after its call held the picture itself, on the
    # call's result, and its bytes nowhere as text.
    sent = the_picture_sent(SimpleNamespace(backend=current_server, project_id=project_id))
    assert sent == {
        "mediaType": "image/png", "bytes": len(pictures[WIDE]),
        "sha256": hashlib.sha256(pictures[WIDE]).hexdigest(), "width": SIZES[WIDE][0], "height": SIZES[WIDE][1],
    }
    prompts = json.dumps(captured_agent_prompts(current_server, dataflow=project_id))
    assert PNG_IN_BASE64 not in prompts, "the model was sent the picture's bytes as text"
    # A skill's picture is no view's or output's: the chat shows no card of it.
    expect(panel.locator("[data-curio-picture]")).to_have_count(0)

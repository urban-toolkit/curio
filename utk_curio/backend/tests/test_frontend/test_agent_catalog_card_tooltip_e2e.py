"""A card's tooltip in the Agent Catalog drawer leaves the drawer's tabs
clickable.

The catalog drawers list their cards under two tabs, Browse all and In
project. A card's square, the way into its details, said so in a tooltip above
it, 6 px away, so with a square at the top of the scrolled list the tooltip
lay over the lower part of the tabs. The tooltip takes the pointer, since the
pointer may cross onto a tooltip without it closing, so a click on Browse all
there landed on the tooltip and the tab did not open. Found by the guide
recorder: after a card left the project, the pointer rested on the square at
the top of the scrolled list, and its tooltip lay over the tabs. A square now
opens its tooltip to the right, as the tool rail's buttons do
(``test_tools_rail_fits.py``); the Jest tests of each drawer's card check the
same.

The test scrolls the In project list until the first card's square is at its
top and rests the pointer on the square until its tooltip shows. It checks
that the square lies close enough under the tabs for a tooltip above it to
reach the lower half of Browse all, then what lies there, glides the real
pointer there, clicks, and checks that the tab opened.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_agent_catalog_card_tooltip_e2e.py -v
"""
from __future__ import annotations

import re
import time

import pytest
from playwright.sync_api import expect

from .test_tools_rail_fits import CLICK_POINT_JS, _box_text
from .utils import (
    api_json,
    hover_until_tooltip_says,
    require_owner_view,
    stub_db_login,
)

# The test signs in and installs agents into its own dataflow.
pytestmark = pytest.mark.accounts

#: Short enough that the In project list scrolls.
VIEWPORT = {"width": 1280, "height": 600}

#: The agents the catalog lists, which the dataflow holds.
AGENTS = (
    "agent.curio.researcher@1",
    "agent.curio.node-builder@1",
    "agent.curio.dataset-finder@1",
    "agent.curio.dataflow-builder@1",
)

#: How far from its target a tooltip opens, in px (TOOLTIP_GAP,
#: tooltipPlacement.ts).
TOOLTIP_GAP_PX = 6

DRAWER_ROOT = '[data-curio-agent-catalog-drawer="true"]'
SCOPES = 'nav[aria-label="Agent catalog scopes"]'
BROWSE_ALL = f"{SCOPES} > button:first-child"

#: The first card of the drawer's list: its coordinate and the name its title
#: says.
FIRST_CARD_JS = r"""(root) => {
    const card = document.querySelector(`${root} article[data-agent-coord]`);
    return card && {
        coord: card.getAttribute("data-agent-coord"),
        name: (card.querySelector("h3")?.textContent || "").trim(),
    };
}"""

#: The square of the card of *coord*, the drawer's list it scrolls in, and how
#: far that list scrolls; with *toTop*, the list scrolled first until the
#: square's top is at its own.
SQUARE_JS = r"""({ root, coord, toTop }) => {
    const card = document.querySelector(`${root} article[data-agent-coord="${coord}"]`);
    const square = card && card.querySelector('button[aria-label^="View "][aria-label$=" details"]');
    let list = card && card.parentElement;
    while (list && !["auto", "scroll"].includes(getComputedStyle(list).overflowY)) list = list.parentElement;
    if (!square || !list) return null;
    if (toTop) {
        const by = square.getBoundingClientRect().top - list.getBoundingClientRect().top;
        list.scrollTo({ top: list.scrollTop + by, behavior: "instant" });
    }
    const asBox = (r) => ({ left: r.left, top: r.top, right: r.right, bottom: r.bottom });
    return {
        square: asBox(square.getBoundingClientRect()),
        list: asBox(list.getBoundingClientRect()),
        scrollTop: list.scrollTop,
        room: list.scrollHeight - list.clientHeight,
    };
}"""


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "CardTooltip",
            "task": "",
            "nodes": [
                {
                    "id": "card-tooltip-node",
                    "type": "curio.builtin/python-computation",
                    "x": 420,
                    "y": 300,
                    "content": "return [1]",
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "metadata": {"keywords": []},
                }
            ],
            "edges": [],
        }
    }


def _card(drawer, coord: str):
    return drawer.locator(f'article[data-agent-coord="{coord}"]')


def _square_selector(coord: str, name: str) -> str:
    return f'{DRAWER_ROOT} article[data-agent-coord="{coord}"] button[aria-label="View {name} details"]'


def test_resting_on_the_top_cards_square_leaves_browse_all_clickable(
    browser, frontend_server: str, current_server: str
):
    """With the first card's square scrolled to the top of the In project list
    and the pointer resting on it until its tooltip shows, a click on the lower
    half of Browse all opens that tab."""
    context = browser.new_context(viewport=VIEWPORT)
    page = context.new_page()
    # The drawer slides in at once.
    page.emulate_media(reduced_motion="reduce")
    try:
        session = stub_db_login(
            page,
            frontend_url=frontend_server,
            backend_url=current_server,
            username="catalog_card_tooltip",
            name="Card Tooltip",
            project_name="CardTooltip",
            project_spec=_spec(),
        )
        project_id, token = session["project"]["id"], session["token"]
        for coord in AGENTS:
            api_json(
                f"{current_server}/api/agents/projects/{project_id}/install", token,
                method="POST", payload={"coord": coord},
            )
        page.goto(f"{frontend_server}/dataflow/{project_id}")
        page.wait_for_load_state("domcontentloaded")
        page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
        require_owner_view(page)

        page.get_by_role("button", name="Agent Catalog", exact=True).click()
        drawer = page.get_by_role("dialog").filter(
            has=page.get_by_role("heading", name="Agent Catalog", exact=True)
        )
        expect(drawer).to_be_visible(timeout=10000)
        in_project = drawer.locator(SCOPES).get_by_role("button", name=re.compile(r"^In project"))
        in_project.click()
        expect(in_project).to_have_attribute("aria-pressed", "true", timeout=10000)
        for coord in AGENTS:
            expect(_card(drawer, coord)).to_have_count(1, timeout=20000)

        first = page.evaluate(FIRST_CARD_JS, DRAWER_ROOT)
        assert first and first["name"], f"the In project list shows no card with a title: {first}"
        coord, name = first["coord"], first["name"]
        placed = page.evaluate(SQUARE_JS, {"root": DRAWER_ROOT, "coord": coord, "toTop": True})
        assert placed and abs(placed["square"]["top"] - placed["list"]["top"]) <= 1, (
            f"the In project list does not scroll {name}'s square to its top: {placed}"
        )

        # On either side the tooltip says View and details; above the square
        # it also named the card between them.
        tip = hover_until_tooltip_says(
            page, _square_selector(coord, name), f"{name}'s square, at the top of the list", ["View", "details"]
        )
        square = tip["hovered"]

        browse_all = page.locator(BROWSE_ALL)
        expect(browse_all).to_have_text("Browse all")
        click = page.evaluate(CLICK_POINT_JS, {"selector": BROWSE_ALL, "fraction": 0.75})
        assert click, f"the drawer shows no Browse all tab ({BROWSE_ALL})"
        # A tooltip above the square, as far from it and as tall as this one,
        # would lie across the height the click is made at.
        reach_top = square["top"] - TOOLTIP_GAP_PX - tip["box"]["height"]
        reach_bottom = square["top"] - TOOLTIP_GAP_PX
        assert reach_top <= click["y"] <= reach_bottom, (
            f"{name}'s square lies too far under the tabs for a tooltip above it to reach the lower half of "
            f"Browse all at ({click['x']:.0f}, {click['y']:.0f}): a tooltip above it would lie from y "
            f"{reach_top:.0f} to {reach_bottom:.0f}\n"
            f"  {name}'s square: {_box_text(square)}\n"
            f"  its tooltip: {_box_text(tip['box'])}\n"
            f"  Browse all: {_box_text(click['box'])}\n"
            f"  the list: {page.evaluate(SQUARE_JS, {'root': DRAWER_ROOT, 'coord': coord, 'toTop': False})}"
        )
        assert click["on"], (
            f"with the tooltip of {name}'s square open, a click on the lower half of Browse all at "
            f"({click['x']:.0f}, {click['y']:.0f}) lands on {click['under']}, not on the tab:\n"
            f"  the tooltip: {_box_text(tip['box'])}\n"
            f"  Browse all: {_box_text(click['box'])}\n"
            f"  {name}'s square: {_box_text(square)}"
        )

        # The real pointer, gliding over from where it rests, then a click.
        page.mouse.move(click["x"], click["y"], steps=12)
        page.mouse.down()
        page.mouse.up()
        deadline = time.time() + 10
        while browse_all.get_attribute("aria-pressed") != "true" and time.time() < deadline:
            page.wait_for_timeout(100)
        assert browse_all.get_attribute("aria-pressed") == "true", (
            f"after resting on {name}'s square, a click on the lower half of Browse all at "
            f"({click['x']:.0f}, {click['y']:.0f}) did not open the tab; before the pointer moved, "
            f"{click['under']} lay there"
        )
    finally:
        context.close()

"""A card's tooltip in the Agent Catalog drawer leaves the drawer's tabs
clickable.

The catalog drawers list their cards under two tabs, Browse all and In
project. A card's square, the way into its details, said so in a tooltip above
it, 6 px away, so with a card at the top of the list the tooltip lay over the
lower part of the tabs. The tooltip takes the pointer, since the pointer may
cross onto a tooltip without it closing, so a click on Browse all there landed
on the tooltip and the tab did not open. Found by the guide recorder: a card
taken out of the project slid the next card's square under the resting
pointer, and its tooltip showed over the tabs. A square opens its tooltip to
the right since, as the tool rail's buttons do (``test_tools_rail_fits.py``);
the Jest tests of each drawer's card check the same.

The test scrolls the In project list until a card's square is at its top,
rests the pointer on it, and takes that card out of the project with the
keyboard, so the pointer stays where it was. The next card's square slides
under the pointer, which moves 1 px, as a hand at rest does, and its tooltip
shows. Then it checks what lies under the lower part of Browse all, glides the
real pointer there, clicks, and checks that the tab opened.

The window is short, so the list still scrolls with a card fewer.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_agent_catalog_card_tooltip_e2e.py -v
"""
from __future__ import annotations

import re
import time

from playwright.sync_api import expect

from .test_tools_rail_fits import CLICK_POINT_JS, _box_text
from .utils import (
    api_json,
    box_middle,
    require_owner_view,
    require_project_page,
    require_user_auth,
    stub_db_login,
    tooltip_saying,
)

#: Short enough that the In project list scrolls with one card fewer.
VIEWPORT = {"width": 1280, "height": 600}

#: The agents the catalog lists, which the dataflow holds.
AGENTS = (
    "agent.curio.researcher@1",
    "agent.curio.node-builder@1",
    "agent.curio.dataset-finder@1",
    "agent.curio.dataflow-builder@1",
)

DRAWER_ROOT = '[data-curio-agent-catalog-drawer="true"]'
SCOPES = 'nav[aria-label="Agent catalog scopes"]'
BROWSE_ALL = f"{SCOPES} > button:first-child"

#: The cards of the drawer's list, top to bottom: each one's coordinate and
#: the name its title says.
ORDER_JS = r"""(root) => Array.from(document.querySelectorAll(`${root} article[data-agent-coord]`))
    .map((card) => ({
        coord: card.getAttribute("data-agent-coord"),
        name: (card.querySelector("h3")?.textContent || "").trim(),
    }))"""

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


def test_a_cards_tooltip_leaves_the_tabs_above_the_list_clickable(
    browser, frontend_server: str, current_server: str
):
    """A card taken out of the project slides the next card's square under
    the pointer; its tooltip shows, and a click on Browse all opens that tab."""
    require_project_page()
    require_user_auth()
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
        catalog = {row["dirName"]: row for row in api_json(f"{current_server}/api/agents/catalog", token)["items"]}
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

        # The first card no other card requires, so the project lets it go,
        # with a card after it.
        cards = page.evaluate(ORDER_JS, DRAWER_ROOT)
        order = [card["coord"] for card in cards]
        names = {card["coord"]: card["name"] for card in cards}
        required = {r["coord"] for coord in order for r in catalog.get(coord, {}).get("requiresAgents", [])}
        gone = next((coord for coord in order[:-1] if coord not in required), None)
        assert gone, f"every card of the In project list but the last is required by another: {order}"
        after = order[order.index(gone) + 1]
        gone_name, after_name = names[gone], names[after]

        placed = page.evaluate(SQUARE_JS, {"root": DRAWER_ROOT, "coord": gone, "toTop": True})
        assert placed and abs(placed["square"]["top"] - placed["list"]["top"]) <= 1, (
            f"the In project list does not scroll {gone_name}'s square to its top: {placed}"
        )
        x, y = box_middle(placed["square"])
        page.mouse.move(x, y)

        # Remove from project, and the dialog's Remove, with the keyboard: the
        # pointer stays on the square. Focused without a scroll, so the list
        # stays where it is.
        remove = _card(drawer, gone).get_by_role("button", name="Remove from project", exact=True)
        remove.evaluate("(el) => el.focus({ preventScroll: true })")
        page.keyboard.press("Enter")
        dialog = page.get_by_role("dialog", name=f"Remove {gone_name} from this project?")
        expect(dialog).to_be_visible(timeout=10000)
        dialog.get_by_role("button", name="Remove", exact=True).evaluate("(el) => el.focus({ preventScroll: true })")
        with page.expect_response(
            lambda r: f"/api/agents/projects/{project_id}/" in r.url and r.request.method == "DELETE" and r.ok,
            timeout=60000,
        ):
            page.keyboard.press("Enter")
        expect(dialog).to_have_count(0, timeout=10000)
        expect(_card(drawer, gone)).to_have_count(0, timeout=20000)

        slid = page.evaluate(SQUARE_JS, {"root": DRAWER_ROOT, "coord": after, "toTop": False})
        assert slid and abs(slid["square"]["top"] - placed["square"]["top"]) <= 1, (
            f"taking {gone_name} out did not slide {after_name}'s square under the pointer, at "
            f"({x:.0f}, {y:.0f}): {after_name}'s square is at {slid and _box_text(slid['square'])}, "
            f"{gone_name}'s was at {_box_text(placed['square'])}; the list: {slid}"
        )
        page.mouse.move(x + 1, y)
        square = _square_selector(after, after_name)
        tip = tooltip_saying(
            page, f"{after_name}'s square, slid under the pointer", [f"View {after_name} details"], square
        )

        browse_all = page.locator(BROWSE_ALL)
        expect(browse_all).to_have_text("Browse all")
        click = page.evaluate(CLICK_POINT_JS, {"selector": BROWSE_ALL, "fraction": 0.75})
        assert click, f"the drawer shows no Browse all tab ({BROWSE_ALL})"
        assert click["on"], (
            f"with the tooltip of {after_name}'s square open, a click on the lower half of Browse all at "
            f"({click['x']:.0f}, {click['y']:.0f}) lands on {click['under']}, not on the tab:\n"
            f"  the tooltip: {_box_text(tip['box'])}\n"
            f"  Browse all: {_box_text(click['box'])}\n"
            f"  {after_name}'s square: {_box_text(slid['square'])}"
        )

        # The real pointer, gliding over from where it rests, then a click.
        page.mouse.move(click["x"], click["y"], steps=12)
        page.mouse.down()
        page.mouse.up()
        deadline = time.time() + 10
        while browse_all.get_attribute("aria-pressed") != "true" and time.time() < deadline:
            page.wait_for_timeout(100)
        assert browse_all.get_attribute("aria-pressed") == "true", (
            f"after {after_name}'s square slid under the pointer, a click on the lower half of Browse all at "
            f"({click['x']:.0f}, {click['y']:.0f}) did not open the tab; before the pointer moved, "
            f"{click['under']} lay there"
        )
    finally:
        context.close()

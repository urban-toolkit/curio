"""Resting on an entry of the agent chat's rail, then clicking the one beside
it, opens that one; and the same for the rows of a group's list.

The chat panel lists the dataflow's agents down its left side, an agent
attached three times or more as one entry whose list of nodes opens beside the
rail (``AgentRail.tsx``). An entry's tooltip opened above it, 6 px away, and
the entries are 2 px apart, so the card lay over the lower half of the entry
above; the rows of a group's list touch, so a row's card lay over the row
above. The card takes the pointer, since the pointer may cross onto a tooltip
without it closing, so a click there landed on the card: nothing opened, and a
press on a row's card closed the list. Found by the guide recorder. The same
was true of the tool rail (``test_tools_rail_fits.py``), whose cards open to
the right since.

Each case rests on one entry or row until its tooltip shows, checks what lies
under the half of its neighbor nearest it (75% down going up, 25% going
down), then glides the real pointer there, clicks, and checks what the click
opened. The case going down is a guard: a card that opened below an entry
would cover the one under it.

The dataflow has three nodes with a Node Builder on each, so the rail shows
the Node Builder as one entry with a list; with no list there is nothing to
test, and the tests fail.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_agent_chat_rail_e2e.py -v
"""
from __future__ import annotations

import re
import time

import pytest
from playwright.sync_api import expect

from .test_tools_rail_fits import CLICK_POINT_JS, _box_text
from .utils import (
    _wait_for_reactflow_ready,
    api_json,
    hover_until_tooltip_says,
    require_owner_view,
    require_project_page,
    require_user_auth,
    stub_db_login,
)

VIEWPORT = {"width": 1280, "height": 720}

DFB = "agent.curio.dataflow-builder@1"
NB = "agent.curio.node-builder@1"
RESEARCHER = "agent.curio.researcher@1"
FINDER = "agent.curio.dataset-finder@1"

#: The dataflow's nodes, by id and title, each with a Node Builder of its own.
NODES = (("rail-parks", "Load parks"), ("rail-trees", "Count trees"), ("rail-shade", "Shade map"))

RAIL = 'nav[aria-label="Agents on this dataflow"]'
GROUP = f'{RAIL} [data-curio-rail-group="{NB}"]'
LIST = '[role="menu"][aria-label="Node Builder on"]'

#: The rail's entries, top to bottom: the agent each is, and what its tooltip
#: says. The agents are attached in this order, the Node Builder three times,
#: so its one entry is where its first attachment is.
ENTRIES = {
    "Dataflow Builder": (DFB, "Dataflow Builder on the canvas"),
    "Node Builder": (NB, "Node Builder on 3 nodes"),
    "Researcher": (RESEARCHER, "Researcher on the canvas"),
    "Dataset Finder": (FINDER, "Dataset Finder on the canvas"),
}
ORDER = tuple(ENTRIES)

#: Neighbors on the rail: the entry the pointer rests on, then the one beside
#: it that the pointer moves to and clicks. Every pair going up, and one going
#: down.
RAIL_NEIGHBORS = (
    ("Node Builder", "Dataflow Builder"),
    ("Researcher", "Node Builder"),
    ("Dataset Finder", "Researcher"),
    ("Dataflow Builder", "Node Builder"),
)

#: Neighbors in the Node Builder's list, by row: the row the pointer rests on,
#: then the row above it, which the pointer moves to and clicks.
LIST_NEIGHBORS = ((1, 0), (2, 1))

#: The rail's entries in the order it shows them: a group by its agent, any
#: other entry by its attachment.
RAIL_ORDER_JS = """(rail) => Array.from(document.querySelector(rail).children).map((entry) =>
    entry.getAttribute('data-curio-rail-group') || entry.getAttribute('data-curio-rail-entry'))"""


def _going_up(rest: str, neighbor: str) -> bool:
    return ORDER.index(neighbor) < ORDER.index(rest)


def _neighbors_id(pair: tuple[str, str]) -> str:
    rest, neighbor = pair
    way = "up" if _going_up(rest, neighbor) else "down"
    return f"{rest} {way} to {neighbor}".lower().replace(" ", "-")


def _rows_id(pair: tuple[int, int]) -> str:
    rest, above = pair
    return f"{NODES[rest][1]} up to {NODES[above][1]}".lower().replace(" ", "-")


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "AgentRail",
            "task": "",
            "nodes": [
                {
                    "id": node_id,
                    "type": "curio.builtin/python-computation",
                    "x": 120 + 300 * index,
                    "y": 160,
                    "content": "return [1]",
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "title": title,
                    "metadata": {"keywords": []},
                }
                for index, (node_id, title) in enumerate(NODES)
            ],
            "edges": [],
        }
    }


def _canvas_with_the_agents(browser, frontend_server: str, current_server: str):
    """The dataflow open on the canvas with its agents attached, in
    ``ENTRIES``' order: the Dataflow Builder, Researcher and Dataset Finder on
    the canvas, a Node Builder on each node. Returns the context, the page,
    each canvas agent's attachment by its coordinate, and the Node Builders'
    attachments in the nodes' order."""
    context = browser.new_context(viewport=VIEWPORT)
    page = context.new_page()
    page.emulate_media(reduced_motion="reduce")
    session = stub_db_login(
        page,
        frontend_url=frontend_server,
        backend_url=current_server,
        username="agent_rail_tips",
        name="Agent Rail",
        project_name="AgentRail",
        project_spec=_spec(),
    )
    project_id, token = session["project"]["id"], session["token"]
    base = f"{current_server}/api/agents/projects/{project_id}"
    for coord in (DFB, NB, RESEARCHER, FINDER):
        api_json(f"{base}/install", token, method="POST", payload={"coord": coord})
    targets = [(DFB, {"kind": "canvas"})]
    targets += [(NB, {"kind": "node", "targetId": node_id}) for node_id, _ in NODES]
    targets += [(RESEARCHER, {"kind": "canvas"}), (FINDER, {"kind": "canvas"})]
    attached: dict[str, str] = {}
    builders: list[str] = []
    for coord, target in targets:
        attachment = api_json(f"{base}/attachments", token, method="POST", payload={"coord": coord, "target": target})
        if coord == NB:
            builders.append(attachment["attachmentId"])
        else:
            attached[coord] = attachment["attachmentId"]
    page.goto(f"{frontend_server}/dataflow/{project_id}")
    page.wait_for_url(f"**/dataflow/{project_id}", timeout=20000)
    require_owner_view(page)
    _wait_for_reactflow_ready(page)
    return context, page, attached, builders


def _open_chat_with(page, name: str, attached: dict[str, str]) -> None:
    """Open the chat of the canvas agent *name* from the dock, and wait for
    its rail, which must show the Node Builder as one entry with the others
    around it."""
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {re.escape(name)}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    expect(page.get_by_role("dialog", name=re.compile(rf"^Chat with {re.escape(name)}"))).to_be_visible(timeout=20000)
    expect(page.locator(GROUP)).to_be_visible(timeout=20000)
    shown = page.evaluate(RAIL_ORDER_JS, RAIL)
    wanted = [NB if coord == NB else attached[coord] for coord, _ in ENTRIES.values()]
    assert shown == wanted, f"the rail does not show {list(ENTRIES)} in that order: {shown}, not {wanted}"


def _entry(name: str, attached: dict[str, str]) -> str:
    coord = ENTRIES[name][0]
    return GROUP if coord == NB else f'{RAIL} [data-curio-rail-entry="{attached[coord]}"]'


def _within(page, check, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while not check() and time.time() < deadline:
        page.wait_for_timeout(100)
    return check()


def _rest_then_click(page, rest_selector: str, rest: str, rest_says: str, neighbor_selector: str,
                     neighbor: str, up: bool) -> dict:
    """Rest on *rest* until its tooltip says *rest_says*, check that a click
    on the half of *neighbor* nearest it lands on *neighbor*, then glide the
    real pointer there and click. Returns where the click went."""
    fraction, half, where = (0.75, "lower half", "above") if up else (0.25, "upper half", "below")
    tip = hover_until_tooltip_says(page, rest_selector, rest, [rest_says])
    click = page.evaluate(CLICK_POINT_JS, {"selector": neighbor_selector, "fraction": fraction})
    assert click, f"the page shows no {neighbor} ({neighbor_selector})"
    assert click["on"], (
        f"with {rest}'s tooltip open, a click on the {half} of {neighbor} {where} it, at "
        f"({click['x']:.0f}, {click['y']:.0f}), lands on {click['under']}, not on {neighbor}:\n"
        f"  {rest}'s tooltip: {_box_text(tip['box'])}\n"
        f"  {neighbor}: {_box_text(click['box'])}\n"
        f"  {rest}: {_box_text(tip['hovered'])}"
    )
    # The real pointer, gliding over from where it rests, then a click.
    page.mouse.move(click["x"], click["y"], steps=12)
    page.mouse.down()
    page.mouse.up()
    return {**click, "half": half}


@pytest.mark.parametrize(
    ("rest", "neighbor"), RAIL_NEIGHBORS, ids=[_neighbors_id(pair) for pair in RAIL_NEIGHBORS]
)
def test_a_rail_entrys_tooltip_leaves_the_entry_beside_it_clickable(
    browser, frontend_server: str, current_server: str, rest: str, neighbor: str
):
    """Resting on an entry of the rail, then clicking the one beside it, opens
    that one: its agent's chat, or, for the Node Builder's entry, its list."""
    require_project_page()
    require_user_auth()
    context, page, attached, _builders = _canvas_with_the_agents(browser, frontend_server, current_server)
    try:
        # The chat of an agent that is neither of the two.
        canvas_agents = ("Dataflow Builder", "Researcher", "Dataset Finder")
        _open_chat_with(page, next(name for name in canvas_agents if name not in (rest, neighbor)), attached)
        neighbor_selector = _entry(neighbor, attached)
        click = _rest_then_click(
            page, _entry(rest, attached), f"the {rest} entry", ENTRIES[rest][1],
            neighbor_selector, f"the {neighbor} entry", _going_up(rest, neighbor),
        )
        if ENTRIES[neighbor][0] == NB:
            opened_it = _within(page, lambda: page.locator(GROUP).get_attribute("aria-expanded") == "true"
                                and page.locator(LIST).is_visible())
            what = "open its list of nodes"
        else:
            opened_it = _within(page, lambda: page.locator(neighbor_selector).get_attribute("aria-current") == "true")
            what = "open its agent's chat"
        assert opened_it, (
            f"after resting on the {rest} entry, a click on the {click['half']} of the {neighbor} entry at "
            f"({click['x']:.0f}, {click['y']:.0f}) did not {what}; before the pointer moved, {click['under']} lay there"
        )
    finally:
        context.close()


@pytest.mark.parametrize(("rest", "above"), LIST_NEIGHBORS, ids=[_rows_id(pair) for pair in LIST_NEIGHBORS])
def test_a_list_rows_tooltip_leaves_the_row_above_it_clickable(
    browser, frontend_server: str, current_server: str, rest: int, above: int
):
    """With the Node Builder's list open, resting on a row, then clicking the
    row above it, opens that row's chat: the Node Builder's entry then names
    that node as the open one."""
    require_project_page()
    require_user_auth()
    context, page, attached, builders = _canvas_with_the_agents(browser, frontend_server, current_server)
    try:
        _open_chat_with(page, "Dataflow Builder", attached)
        page.locator(GROUP).click()
        expect(page.locator(LIST)).to_be_visible(timeout=10000)
        expect(page.locator(f'{LIST} [role="menuitem"]')).to_have_count(len(NODES))
        rest_title, above_title = NODES[rest][1], NODES[above][1]
        click = _rest_then_click(
            page, f'{LIST} [data-curio-rail-entry="{builders[rest]}"]', f"the {rest_title} row",
            f"Node Builder on {rest_title}", f'{LIST} [data-curio-rail-entry="{builders[above]}"]',
            f"the {above_title} row", True,
        )
        named = f"open on {above_title}"
        opened_it = _within(page, lambda: named in (page.locator(GROUP).get_attribute("aria-label") or ""))
        assert opened_it, (
            f"after resting on the {rest_title} row, a click on the lower half of the {above_title} row at "
            f"({click['x']:.0f}, {click['y']:.0f}) did not open its chat (the Node Builder's entry reads "
            f"{page.locator(GROUP).get_attribute('aria-label')!r}); before the pointer moved, "
            f"{click['under']} lay there"
        )
    finally:
        context.close()

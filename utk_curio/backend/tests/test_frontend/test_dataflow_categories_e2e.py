"""Playwright E2E: the Projects rail, and categories set on the canvas.

The unit tests cover the pieces: ``test_projects/test_categories.py`` the
server's derivation and the approved placement of the 51 shipped dataflows,
``projectsPageChrome.test.tsx`` the rail's arithmetic. What only a browser on a
seeded stack shows is the whole trip: the fixtures seeded as tests, the
categories the server computes reaching the canvas title, and a category added
there saved with the dataflow and listed on the rail.
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    own_copy_of_a_shipped_dataflow,
    project_card,
    save_dataflow,
    signup_e2e_user,
    wait_for_projects_page,
)

if TYPE_CHECKING:
    from .utils import FrontendPage


#: Needs the shipped dataflows, which ``--with-examples`` seeds.
pytestmark = [pytest.mark.examples, pytest.mark.accounts]

FIXTURE = "interaction-vega-autark"


def _rail(page):
    return page.get_by_role("complementary", name="Filter dataflows")


def _rail_entry(page, label: str, count: int):
    """A rail button by its label and count, which its accessible name joins."""
    return _rail(page).get_by_role(
        "button", name=re.compile(rf"^{re.escape(label)}\s*{count}$")
    )


def _sign_up(page, frontend_server: str) -> None:
    username = f"categories_{uuid.uuid4().hex[:10]}"
    signup_e2e_user(page, frontend_server, name="Categories User", username=username)
    wait_for_projects_page(page, timeout=30000)
    project_card(page, "Vega-Lite chained transforms").first.wait_for(
        state="visible", timeout=30000
    )


def test_the_rail_lists_the_tests(app_frontend: "FrontendPage", frontend_server: str, page):
    """The deploy question that started this: the fixtures were never seeded."""
    _sign_up(page, frontend_server)

    # 36 test dataflows: 28 when #662 added scenarios, quad-cities-flood-vulnerability, chicago-loop-shadow-towers,
    # chicago-rain-wind-routing and netcdf-hourly-rain, the plan for #914 lower-manhattan-park-shade,
    # and komar41's #914 the scenario comparison charts; 29 with chicago-loop-layers, 30 with
    # komar41's crown-heights-1550-bedford-shadow, 31 with filter-rows-with-widgets, 34 with
    # the three that keep the WGSL passes of examples 06, 07 and 38, which test the Autark grammar,
    # 35 with views-of-a-city, which measures the views that example 43 learns from, and 36 with
    # streets-and-their-sky, which makes the streets of example 46.
    _rail_entry(page, "Tests", 36).click()

    expect(project_card(page, FIXTURE)).to_have_count(1, timeout=10000)
    expect(page.locator("[data-curio-projects-scroll] [data-project-id]")).to_have_count(36)

    # One entry per section: picking the use cases, the fifteen that
    # docs/examples/use-cases.json names, replaces the tests.
    _rail_entry(page, "Use cases", 15).click()
    expect(page.locator("[data-curio-projects-scroll] [data-project-id]")).to_have_count(15)
    expect(project_card(page, "Heterogeneous data + linked views")).to_have_count(1)
    expect(project_card(page, "Tile2Net: a review of the West Loop's sidewalk map")).to_have_count(1)
    expect(project_card(page, "What can be seen from where")).to_have_count(1)
    expect(project_card(page, "What a new tower takes")).to_have_count(1)
    expect(project_card(page, "Manhattan: where to build, and what a tower would take")).to_have_count(1)
    expect(project_card(page, "Central Park: the shade of the seven towers")).to_have_count(1)
    expect(project_card(page, "Urban Pulse: places with the same rhythm in two cities")).to_have_count(1)
    expect(project_card(page, "x-weather: heavy rain in 160 weather runs")).to_have_count(1)
    expect(project_card(page, "TaxiVis: where taxis drop off but rarely pick up")).to_have_count(1)
    expect(project_card(page, "Downtown Brooklyn: lots that split, merged and changed use")).to_have_count(1)
    expect(project_card(page, FIXTURE)).to_have_count(0)

    # And sections combine: Seattle's three are all tests.
    _rail_entry(page, "Use cases", 15).click()
    _rail_entry(page, "Seattle", 3).click()
    _rail_entry(page, "Tests", 3).click()
    expect(page.locator("[data-curio-projects-scroll] [data-project-id]")).to_have_count(3)


def test_a_category_set_on_the_canvas_reaches_the_rail(
    app_frontend: "FrontendPage", frontend_server: str, current_server: str, page
):
    """The shipped dataflow, Curio's, shows its categories on the canvas. The
    account sets one of its own on its copy, and the rail lists the copy."""
    _sign_up(page, frontend_server)

    project_card(page, FIXTURE).first.dblclick()
    page.wait_for_url("**/dataflow/**", timeout=15000)

    chips = page.locator("[data-curio-category-chips]").first
    # Computed by the server from the nodes, and not removable.
    expect(chips.get_by_text("Autark", exact=True)).to_be_visible(timeout=30000)
    expect(chips.get_by_text("Tests", exact=True)).to_be_visible()
    expect(chips.get_by_role("button", name="Remove Autark")).to_have_count(0)
    # Set in the shipped file.
    expect(chips.get_by_text("Seattle", exact=True)).to_be_visible()

    token = next(c["value"] for c in page.context.cookies() if c["name"] == "session_token")
    copy = own_copy_of_a_shipped_dataflow(current_server, token, FIXTURE)
    page.goto(f"{frontend_server}/dataflow/{copy}")
    # The copy has what its nodes and its file say, and is none of the shipped tests.
    expect(chips.get_by_text("Autark", exact=True)).to_be_visible(timeout=30000)
    expect(chips.get_by_role("button", name="Remove Autark")).to_have_count(0)
    expect(chips.get_by_role("button", name="Remove Seattle")).to_be_visible()
    expect(chips.get_by_text("Tests", exact=True)).to_have_count(0)

    topic = f"Topic {uuid.uuid4().hex[:6]}"
    chips.get_by_role("button", name="+ Category").click()
    form = page.get_by_role("group", name="Add a category")
    form.get_by_role("combobox", name="Category section").select_option("topic")
    form.get_by_role("combobox", name="Category name").fill(topic)
    form.get_by_role("button", name="Add", exact=True).click()
    expect(chips.get_by_text(topic, exact=True)).to_be_visible()
    save_dataflow(page)

    page.goto(f"{frontend_server}/projects")
    wait_for_projects_page(page, timeout=30000)
    _rail_entry(page, topic, 1).click()
    expect(page.locator("[data-curio-projects-scroll] [data-project-id]")).to_have_count(1)
    expect(project_card(page, FIXTURE)).to_have_count(1)

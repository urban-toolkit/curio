"""Playwright E2E: a signed-up account's gallery lists the example dataflows (#200).

The examples were seeded to exactly one user - the shared guest - and project
listing is a plain owner filter, so under ``--deploy`` every account signed in to
an empty gallery. ``--deploy`` carried the identical defect.

The reason nothing caught it is visible in ``fixtures.py``: the harness launched
with ``--deploy`` but never ``--with-examples``, so the one configuration where
the gallery is empty was the one configuration never exercised. This module
turns the flag on (``--with-examples``) and walks the reporter's path -
create an account, land on /projects, read what is there.

Cheaper coverage that already exists, and what this adds on top of it:

* ``tests/test_projects/test_example_seed_for_registered_users.py`` covers the
  seeding itself, both landmines (the global primary key, the destructive
  prune), idempotence and the marker that stops a deleted example coming back.
* ``tests/test_projects/test_routes.py`` covers ``GET /api/projects`` answering
  with the examples for a registered user's token.
* ``test_scripts/test_launcher_env.py`` pins ``--deploy --with-examples`` to the
  two env vars.

None of those boot a browser against a real ``curio.py start``, which is where
the defect actually lived: seeding at startup, an account created afterwards,
and a listing filtered by owner are three separate pieces that were each
individually correct.
"""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    save_workflow_test_screenshot,
    signup_e2e_user,
    wait_for_projects_page,
)

if TYPE_CHECKING:
    from .utils import FrontendPage


#: Needs a stack seeded with the examples, which is what ``--with-examples``
#: arranges - the harness passes the flag through to ``curio.py start`` and
#: ``scripts/test.sh`` turns it on by default. Opt-in because seeding eleven
#: dataflows costs real boot time, a marker rather than an env var because that
#: is how ``--videos`` and ``--live-eval`` already work.
pytestmark = [pytest.mark.examples, pytest.mark.accounts]

#: A handful of the curated examples, by the ``dataflow.name`` the seeder uses
#: as the project title. Named rather than counted so adding a twelfth example
#: does not break this, and so a gallery full of *something else* still fails.
EXPECTED_EXAMPLES = [
    "Vega-Lite chained transforms",
    "Vega-Lite spatial density",
]


def test_a_new_account_lands_on_a_gallery_of_examples(
    app_frontend: "FrontendPage", frontend_server: str, page
):
    # A fresh username per run: the account is what the test is about, and
    # reusing one would pass on the second run for the wrong reason.
    username = f"examples_{uuid.uuid4().hex[:10]}"
    signup_e2e_user(page, frontend_server, name="Examples User", username=username)
    wait_for_projects_page(page, timeout=30000)

    # THE POINT: this list was empty for every registered account.
    for name in EXPECTED_EXAMPLES:
        page.get_by_text(name, exact=True).first.wait_for(
            state="visible", timeout=30000
        )

    cards = page.locator("[data-project-id]")
    assert cards.count() >= len(EXPECTED_EXAMPLES), (
        f"the gallery holds {cards.count()} project(s); the examples were not seeded "
        "for this account"
    )

    save_workflow_test_screenshot(
        page,
        "examples-gallery-registered-user",
        test_name="test_a_new_account_lands_on_a_gallery_of_examples",
        fit_reactflow=False,
    )


def test_each_account_gets_its_own_copy(
    app_frontend: "FrontendPage", frontend_server: str, page, browser
):
    """Two accounts, two disjoint sets of project ids.

    ``Project.id`` is a global primary key and the example ids were derived
    from the filename alone, so the second account's seed collided on insert -
    an IntegrityError swallowed by a broad ``except`` into a silent zero-seed.
    Reading the ids from two browsers is what makes the collision visible.
    """

    def ids_for_a_new_account(target_page) -> set[str]:
        username = f"examples_{uuid.uuid4().hex[:10]}"
        signup_e2e_user(
            target_page, frontend_server, name="Examples User", username=username
        )
        wait_for_projects_page(target_page, timeout=30000)
        target_page.get_by_text(EXPECTED_EXAMPLES[0], exact=True).first.wait_for(
            state="visible", timeout=30000
        )
        return set(
            target_page.locator("[data-project-id]").evaluate_all(
                "els => els.map(e => e.getAttribute('data-project-id'))"
            )
        )

    first = ids_for_a_new_account(page)

    # A second CONTEXT, not a second tab. Cookies are per-context, so a new page
    # on the same one arrives already signed in as the first account - and the
    # app redirects an authenticated visitor away from /auth/signup, so the form
    # never appears and the signup helper times out looking for it. Two accounts
    # means two browsers, which is what the docstring above claims this does.
    second_context = browser.new_context()
    try:
        second_page = second_context.new_page()
        second = ids_for_a_new_account(second_page)
    finally:
        second_context.close()

    assert first, "the first account's gallery was empty"
    assert second, "the second account's gallery was empty"
    assert first.isdisjoint(second), (
        "both accounts were served the same project ids, so they are sharing "
        f"one set of rows rather than owning a copy each: {sorted(first & second)}"
    )


def test_a_seeded_example_offers_no_way_to_delete_it(
    app_frontend: "FrontendPage", frontend_server: str, page
):
    """What Curio seeded is the account's to use, not to remove.

    The Data Catalog has hidden Delete for anything that came from the shared
    catalog for a while; dataflows had no equivalent, so every example card
    offered it. #270 is what made that dangerous rather than untidy: keying the
    seeding marker to the account means a deleted example is never seeded
    again, and nothing in the product restores one.

    Both surfaces are checked here because they render from one list
    (``projectActions``) and the point is that neither can disagree with it. The
    unit tests cover that list and the server's refusal; what only a browser can
    show is that ``is_example`` survives the trip from the seeder through
    ``GET /api/projects`` to the card.
    """

    username = f"exdel_{uuid.uuid4().hex[:10]}"
    signup_e2e_user(page, frontend_server, name="Example Delete User", username=username)
    wait_for_projects_page(page, timeout=30000)

    card = page.locator("[data-project-id]").first
    card.wait_for(state="visible", timeout=30000)
    card.click()

    # The detail drawer, open on the selected example: opened and copied, and
    # nothing that would change it for everyone.
    expect(page.get_by_role("button", name="Copy to my account", exact=True)).to_be_visible(
        timeout=20000
    )
    expect(page.get_by_role("button", name="Open dataflow", exact=True)).to_be_visible()
    for change in ("Rename", "Edit categories", "Duplicate", "Delete"):
        expect(page.get_by_role("button", name=change, exact=True)).to_have_count(0)

    # And the right-click menu, which renders the same list.
    card.click(button="right")
    menu = page.get_by_role("menu", name="Dataflow actions")
    expect(menu).to_be_visible(timeout=10000)
    expect(menu.get_by_role("menuitem")).to_have_text(["Open dataflow", "Copy to my account"])

"""Playwright E2E: a signed-up account's gallery lists the example dataflows (#200).

The examples are Curio's own account's: a start with ``--with-examples`` puts
them in place once, and every account's gallery lists them beside its own
dataflows. This module walks the reporter's path on a stack started so: create
an account, land on /projects, read what is there.

Cheaper coverage that already exists, and what this adds on top of it:

* ``tests/test_projects/test_example_seed_for_registered_users.py`` covers the
  one set itself: who owns it, what a second start puts back, and what an
  account's own copy keeps.
* ``tests/test_projects/test_routes.py`` covers ``GET /api/projects`` answering
  with the examples for a registered user's token.
* ``test_scripts/test_launcher_env.py`` pins ``--deploy --with-examples`` to the
  two env vars.

None of those boot a browser against a real ``curio.py start``: the examples
put in place as it starts, an account created afterwards, and what its gallery
lists are three separate pieces.
"""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    api_json,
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


def test_a_new_account_gets_no_copy_of_its_own(
    app_frontend: "FrontendPage", frontend_server: str, current_server: str, page, browser
):
    """Two accounts, one set of dataflows, and each of them is Curio's.

    Their galleries show the same ids, as two browsers read them, and the
    listing names Curio as the owner of every one: signing up copied nothing
    into either account.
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
        shown = set(
            target_page.locator("[data-project-id]").evaluate_all(
                "els => els.map(e => e.getAttribute('data-project-id'))"
            )
        )
        token = next(c["value"] for c in target_page.context.cookies() if c["name"] == "session_token")
        listed = api_json(f"{current_server}/api/projects", token)
        assert {row["owner"] for row in listed} == {"curio"}, (
            f"the new account {username} owns dataflows it never made: "
            f"{sorted(row['name'] for row in listed if row['owner'] != 'curio')}"
        )
        assert shown == {row["id"] for row in listed}
        return shown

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
    assert first == second, (
        "the two accounts' galleries differ, so one holds dataflows of its own "
        f"or lacks one of Curio's: {sorted(first ^ second)}"
    )


def test_a_seeded_example_offers_no_way_to_delete_it(
    app_frontend: "FrontendPage", frontend_server: str, page
):
    """What Curio owns is every account's to use, and nobody's to remove.

    Both surfaces are checked here because they render from one list
    (``projectActions``) and the point is that neither can disagree with it. The
    unit tests cover that list and the server's refusal; what only a browser can
    show is that ``owner`` survives the trip from the set a start put in place
    through ``GET /api/projects`` to the card.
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

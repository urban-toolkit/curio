"""Playwright E2E: which pages a Curio without accounts signs in with no password.

The browser itself says which page asks (the request's ``Origin`` header), so
the stack's own page is opened here under two names of this computer:
``localhost``, which every start signs in, and ``curio.localhost``, which Chrome
resolves to this computer too and which no option of the stack names. The rule
is ``users/own_page.py``; ``test_users/test_own_page.py`` holds its cases.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Page, expect


def _is_signed_in(page: Page, address: str) -> bool:
    return any(cookie["name"] == "session_token" for cookie in page.context.cookies(address))


@pytest.mark.no_accounts
def test_a_page_at_an_address_no_option_names_says_how_to_open_it_there(frontend_server: str, page: Page):
    elsewhere = f"http://curio.localhost:{urlsplit(frontend_server).port}"

    page.goto(f"{elsewhere}/projects")

    refusal = page.get_by_role("alert").filter(has_text="Curio did not sign you in")
    expect(refusal).to_contain_text(f"--collab-origins {elsewhere},", timeout=30_000)
    assert not _is_signed_in(page, elsewhere)

    # The same page at localhost signs in.
    page.goto(f"{frontend_server}/projects")

    page.wait_for_function("document.cookie.includes('session_token=')", timeout=30_000)
    expect(refusal).to_have_count(0)
    assert _is_signed_in(page, frontend_server)

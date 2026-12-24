"""Playwright E2E: a package a dataflow lists that neither the account nor the
catalog has, as when the dataflow comes from another Curio.

* The Node Catalog drawer's In project tab has a row for it, as for every
  package the tab counts. The row says that nobody has the package, with Remove
  from project alone.
* Nothing can install it, so opening the dataflow asks for no install and shows
  no notice, the first time and the next.
* Remove from project, on its row, takes it off the dataflow's list for good.

``test_packages/test_workflow_deps.py`` has which packages the check of an
opening names, and ``test_unknown_node_type_e2e.py`` the card of a node whose
package nobody has.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_package_nobody_has_e2e.py -v
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .test_drop_while_opening_e2e import _within
from .test_map_tiles_e2e import _KEEP_TOASTS_JS
from .test_node_catalog import BUILTIN_DIR, DRAWER_ROOT, _open_drawer_from_menu
from .test_package_libraries_offline_e2e import _adds, _record_package_writes
from .utils import (
    accept_confirm_dialog,
    api_json,
    node_locator,
    require_owner_view,
    save_workflow_test_screenshot,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PROJECT = "A package nobody has"
NOBODY_HAS = "curio.nowhere@1"
#: What the dataflow lists: a package the account has, and that one.
LISTED = [BUILTIN_DIR, NOBODY_HAS]
NODE = "nobody-has-node"
PYTHON_TYPE = "curio.builtin/python-computation"
#: A type of the package nobody has.
NOWHERE_TYPE = "curio.nowhere/missing-node"

#: The number the In project tab shows and the packages the drawer has a row
#: of, read at once.
_IN_PROJECT_JS = r"""(root) => {
    const drawer = document.querySelector(root);
    const tab = [...drawer.querySelectorAll('[aria-label="Catalog sections"] button')]
        .find((button) => button.textContent.startsWith('In project'));
    return {
        number: Number(tab.textContent.replace(/\D/g, '')),
        rows: [...drawer.querySelectorAll('[data-pkg-dir]')].map((row) => row.dataset.pkgDir).sort(),
    };
}"""


def _enter(page, app_frontend, current_server: str, *, prefix: str, node_type: str) -> dict:
    """Sign in as a fresh owner, on the canvas of a dataflow that lists both
    packages and has one node, of *node_type*."""
    page.emulate_media(reduced_motion="reduce")
    return stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        username=f"{prefix}_{uuid.uuid4().hex[:8]}",
        name="Nobody Has",
        project_name=PROJECT,
        project_spec={
            "dataflow": {
                "name": PROJECT,
                "task": "",
                "description": "",
                "packages": LISTED,
                "datasets": [],
                "nodes": [{
                    "id": NODE,
                    "type": node_type,
                    "x": 0,
                    "y": 0,
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "metadata": {"keywords": []},
                    "content": "return 1\n",
                }],
                "edges": [],
            },
        },
    )


def _open_in_project(page):
    """The Node Catalog drawer on its In project tab, once the dataflow's node
    is on the canvas: the packages the dataflow lists come with its nodes."""
    require_owner_view(page)
    expect(node_locator(page, NODE)).to_be_visible(timeout=45000)
    drawer = _open_drawer_from_menu(page)
    tab = drawer.get_by_role("button", name=re.compile(r"^In project"))
    tab.click()
    expect(tab).to_have_attribute("aria-pressed", "true")
    return drawer


def _in_project(page, expected: dict) -> dict:
    """The In project tab's number and rows, once they are *expected* or after
    20 seconds."""
    return _within(page, 20, lambda: page.evaluate(_IN_PROJECT_JS, DRAWER_ROOT), lambda seen: seen == expected)


def _opening(page, writes: list[str]) -> dict:
    """The installs the page asked for and the notices it showed as the dataflow
    opened. The node's card says that nobody has its package only once nothing
    is being installed."""
    card = node_locator(page, NODE).get_by_test_id("unresolved-node")
    expect(card).to_contain_text("neither your account nor the catalog has", timeout=60000)
    # Its wait for a watcher's banner gives a late notice the time to show.
    require_owner_view(page)
    notices = page.evaluate("window.__curioSaid")
    return {"installs": _adds(writes), "notices": notices}


def _listed(current_server: str, login: dict) -> list[str]:
    """The packages the dataflow lists, as the server has it."""
    project = api_json(f"{current_server}/api/projects/{login['project']['id']}", login["token"])
    return project["spec"]["dataflow"]["packages"]


def test_the_in_project_tab_has_a_row_for_every_package_it_counts(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, prefix="nobody_rows", node_type=PYTHON_TYPE)
    _open_in_project(page)

    shown = _in_project(page, {"number": len(LISTED), "rows": LISTED})
    assert shown["number"] == len(shown["rows"]) and NOBODY_HAS in shown["rows"], (
        f"the In project tab counts {shown['number']} packages and lists {shown['rows']}"
    )


def test_its_row_says_that_nobody_has_it_and_offers_remove_alone(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, prefix="nobody_row", node_type=PYTHON_TYPE)
    drawer = _open_in_project(page)

    row = drawer.locator(f'[data-pkg-dir="{NOBODY_HAS}"]')
    expect(row).to_contain_text("Neither your account nor the catalog has this package.", timeout=30000)
    expect(row).to_contain_text("curio.nowhere · v1")
    buttons = row.get_by_role("button")
    expect(buttons).to_have_text(["Remove from project"])
    expect(buttons).to_be_enabled()
    save_workflow_test_screenshot(
        page, "package-nobody-has", test_name="in-project-row", fit_reactflow=False,
        clip_selector=f'{DRAWER_ROOT} [data-pkg-dir="{NOBODY_HAS}"]', sweep_toasts=True,
    )


def test_opening_the_dataflow_installs_nothing_and_shows_no_notice(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.add_init_script(_KEEP_TOASTS_JS)
    writes = _record_package_writes(page)
    _enter(page, app_frontend, current_server, prefix="nobody_opens", node_type=NOWHERE_TYPE)
    first = _opening(page, writes)

    writes.clear()
    page.reload()
    second = _opening(page, writes)

    quiet = {"installs": [], "notices": []}
    assert (first, second) == (quiet, quiet), f"the first opening: {first}; the second: {second}"


def test_remove_from_project_takes_it_off_the_dataflows_list_for_good(
    app_frontend: "FrontendPage", current_server: str, page,
):
    login = _enter(page, app_frontend, current_server, prefix="nobody_remove", node_type=PYTHON_TYPE)
    drawer = _open_in_project(page)
    before = _in_project(page, {"number": len(LISTED), "rows": LISTED})
    assert NOBODY_HAS in before["rows"], (
        f"the In project tab counts {before['number']} packages and has no row of {NOBODY_HAS}: {before['rows']}"
    )
    after = {"number": before["number"] - 1, "rows": [row for row in before["rows"] if row != NOBODY_HAS]}

    row = drawer.locator(f'[data-pkg-dir="{NOBODY_HAS}"]')
    row.get_by_role("button", name="Remove from project", exact=True).click()
    with page.expect_response(
        lambda r: "/api/packages/projects/" in r.url and r.request.method == "DELETE",
        timeout=30000,
    ) as removal:
        accept_confirm_dialog(page, title=re.compile(r"^Remove "), button="Remove")
    assert removal.value.status == 200, f"{removal.value.status} {removal.value.text()}"
    assert _in_project(page, after) == after
    assert _listed(current_server, login) == [BUILTIN_DIR]

    # A page opened anew reads the list from the server.
    page.reload()
    _open_in_project(page)
    assert _in_project(page, after) == after
    assert _listed(current_server, login) == [BUILTIN_DIR]

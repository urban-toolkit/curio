"""Playwright E2E: every destructive catalog action asks first, and says what it will do.

Three of these confirmations did not exist, and the two that did understated
their reach. The audit that produced this list is in the session notes; each
test below states the specific defect it pins.

- **Data "Remove from project" had no dialog at all** and, for an upload no
  other dataflow used, permanently deleted the file from the account while the
  toast said only "Removed ... from this dataflow."
- **Node "Remove from project" confirmed, but understated.** The prune deletes
  the package from the user store, drops it from defaults, and uninstalls the
  Python libraries Curio installed for it alone from the account's own
  environment. The dialog said none of that, and the response fields
  reporting it (`pruned`, `removedFromDefaults`) were discarded by the UI.
- **Publish had no dialog on any surface**, though it is the only write in the
  product that leaves the account, and its inverse (Unpublish) always confirmed.

The publish-ownership test is the one to read first: publishing only makes sense
for something the user made or brought. Everything in a default installation
came FROM the shared catalog, so offering to publish it back would write a
duplicate - and the backend has no guard, so the affordance is the guard.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_catalog_destructive_confirms_e2e.py -v
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from utk_curio.backend.tests._support.ui_test_package import UI_TEST_PACKAGE, UI_TEST_PACKAGE_NAME

from .test_package_refresh_e2e import _install_from_the_node_catalog
from .utils import (
    accept_confirm_dialog,
    api_json,
    drag_builtin_to_canvas,
    require_owner_view,
    enable_save_output,
    run_node_and_wait,
    save_workflow_test_screenshot,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_drawer_closed,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

# The catalog pages' cards and details say how long ago each item was made.
pytestmark = [pytest.mark.catalog_calendar, pytest.mark.accounts]

DATA_DRAWER = '[data-curio-dataset-catalog-drawer="true"]'
NODE_DRAWER = '[data-curio-node-catalog-drawer="true"]'
#: The catalog PAGES' detail drawer. Publishing lives here and nowhere else.
BROWSE_DRAWER = '[data-curio-browse-drawer="true"]'

LOADING_TILE = "#tile-data-loading"
LOADING_TYPE = "curio.builtin/data-loading"

#: A shipped dataset, as the drawer's card and a loader's code name it. No
#: dataflow Curio seeds loads it, so a Remove names only the test's own.
COMMUNITY_AREAS = "data.utk.chicago-community-areas"
#: The dataflow these tests open.
DATAFLOW = "Destructive confirms"
#: Another dataflow of the account, whose node loads the areas in code.
OTHER_DATAFLOW = "Areas in code"

#: A node body that outputs a frame, so running it with save-output on leaves a
#: ``computed.`` dataset behind - the toggle is the half that registers it, see
#: ``enable_save_output``. Shared by the two publish tests, which differ only in
#: where they then look for the Publish action.
OWN_DATASET_CODE = (
    "import pandas as pd\n"
    "df = pd.DataFrame({'a': [1, 2, 3], 'b': ['x', 'y', 'z']})\n"
    "return df\n"
)
#: The node that makes it, at an id of its own. The catalog pages print the
#: dataset's id, ``computed.<node id>@1``, and a dropped node's random id put
#: new text in the two frames that show it on every run.
OWN_DATASET_NODE = "own-dataset"
#: That id, as the card and its details print it.
OWN_DATASET = f"computed.{OWN_DATASET_NODE}@1"


def _expect_actions_in_view(drawer) -> None:
    """The drawer's actions are on screen without scrolling anything (#526).

    They used to sit at the end of the drawer's one scroll box, about 220 px
    below the fold for a dataset, so the capture had to scroll the drawer to
    show them. Only the body between the header and the actions scrolls now.
    """
    expect(drawer.locator('[data-curio-drawer-ctas="true"]')).to_be_in_viewport(ratio=1)


def _modal(page, name):
    """The ConfirmDialog, by accessible name.

    The drawers are themselves ``role="dialog"``, so a bare role query matches
    two things whenever one is open.
    """
    dialog = page.get_by_role("dialog", name=name)
    dialog.wait_for(state="visible", timeout=15000)
    return dialog


def _open_data_drawer(page):
    page.get_by_role("button", name="Data Catalog", exact=True).click()
    root = page.locator(DATA_DRAWER)
    root.wait_for(state="attached", timeout=15000)
    expect(root).to_have_attribute("aria-hidden", "false", timeout=10000)
    return page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Data Catalog", exact=True)
    )


def _open_node_drawer(page):
    page.get_by_role("button", name="Node Catalog", exact=True).click()
    root = page.locator(NODE_DRAWER)
    root.wait_for(state="attached", timeout=15000)
    expect(root).to_have_attribute("aria-hidden", "false", timeout=10000)
    return page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Node Catalog", exact=True)
    )


def _enter(page, frontend, backend, username, *, spec: dict | None = None) -> dict:
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=frontend,
        backend_url=backend,
        name="Confirm User",
        username=username,
        project_name=DATAFLOW,
        project_spec=spec,
    )
    require_owner_view(page)
    page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
    return session


def _makes_its_own_dataset() -> dict:
    """The dataflow the publish tests open: one Data Loading node, at
    OWN_DATASET_NODE, for the code that makes the user's own dataset."""
    return {"dataflow": {"name": DATAFLOW, "task": "", "edges": [], "nodes": [{
        "id": OWN_DATASET_NODE, "type": LOADING_TYPE, "x": 0, "y": 0,
        "content": "", "in": "DEFAULT", "out": "DEFAULT", "goal": "",
        "metadata": {"keywords": []},
    }]}}


def _loads_the_areas_in_code(name: str) -> dict:
    """A dataflow whose one node loads the community areas in its code alone."""
    return {"dataflow": {"name": name, "task": "", "edges": [], "nodes": [{
        "id": "loads-in-code", "type": "curio.builtin/python-computation", "x": 0, "y": 0,
        "content": f'gdf = curio_load_data("{COMMUNITY_AREAS}")\nreturn gdf\n',
        "in": "DEFAULT", "out": "DEFAULT", "goal": "",
        "metadata": {"keywords": []},
    }]}}


def test_removing_a_dataset_from_the_dataflow_asks_first(
    app_frontend: "FrontendPage", current_server: str, page
):
    """It had no confirmation at all - the one catalog of three without one."""
    _enter(page, app_frontend.base_url, current_server, "confirm_data_remove")

    drawer = _open_data_drawer(page)
    # A catalog row, not "the first card". The drawer also lists the account's
    # own imported and computed datasets, and those are already in the dataflow
    # - so the first card can arrive offering "Remove from project" and the add
    # below never finds its button. Whether it does depends on leftover per-user
    # state, which is what made this fail intermittently rather than always.
    card = drawer.locator('article[data-dataset-id^="data."]').first
    card.wait_for(state="visible", timeout=30000)
    dataset_id = card.get_attribute("data-dataset-id")

    add = card.get_by_role("button", name="Add to project", exact=True)
    add.click()
    with page.expect_response(
        lambda r: "/datasets/install" in r.url and r.request.method == "POST" and r.ok,
        timeout=60000,
    ):
        accept_confirm_dialog(page, title=re.compile(r"^Add "), button="Add to project")

    row = drawer.locator(f'article[data-dataset-id="{dataset_id}"]')
    remove = row.get_by_role("button", name="Remove from project", exact=True)
    expect(remove).to_be_visible(timeout=30000)

    # THE POINT: a dialog, where there used to be none.
    remove.click()
    modal = _modal(page, re.compile(r"^Remove "))
    expect(modal).to_contain_text("from this project?")
    save_workflow_test_screenshot(
        page, "data-remove-confirm",
        test_name="test_removing_a_dataset_from_the_dataflow_asks_first",
        fit_reactflow=False,
        sweep_toasts=True,
    )

    # Cancel really cancels: still in the dataflow afterwards.
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_have_count(0, timeout=10000)
    expect(
        drawer.locator(f'article[data-dataset-id="{dataset_id}"]').get_by_role(
            "button", name="Remove from project", exact=True
        )
    ).to_be_visible(timeout=10000)

    # And confirming removes it.
    drawer.locator(f'article[data-dataset-id="{dataset_id}"]').get_by_role(
        "button", name="Remove from project", exact=True
    ).click()
    with page.expect_response(
        lambda r: "/datasets/" in r.url and r.request.method == "DELETE",
        timeout=60000,
    ):
        _modal(page, re.compile(r"^Remove ")).get_by_role(
            "button", name=re.compile(r"^Remove")
        ).click()

    expect(
        drawer.locator(f'article[data-dataset-id="{dataset_id}"]').get_by_role(
            "button", name="Add to project", exact=True
        )
    ).to_be_visible(timeout=30000)


def test_removing_a_dataset_names_every_dataflow_whose_code_alone_loads_it(
    app_frontend: "FrontendPage", current_server: str, page
):
    """This dataflow too, read from its canvas, as the Model Catalog's Remove does.

    Its saved row cannot name it: the ref the Remove takes out keeps the
    dataset in it until then.
    """
    session = _enter(
        page, app_frontend.base_url, current_server,
        f"confirm_code_only_{uuid.uuid4().hex[:8]}",
        spec=_loads_the_areas_in_code(DATAFLOW),
    )
    # Another dataflow of the account loads the areas in its code alone.
    created = api_json(
        f"{current_server}/api/projects", session["token"], method="POST",
        payload={"name": OTHER_DATAFLOW, "spec": _loads_the_areas_in_code(OTHER_DATAFLOW), "outputs": []},
    )
    assert created and created.get("id"), created

    drawer = _open_data_drawer(page)
    # Not the "Adding..." placeholder, an article with the same id.
    card = drawer.locator(f'article:not([role="status"])[data-dataset-id="{COMMUNITY_AREAS}"]')
    expect(card).to_have_count(1, timeout=30000)
    card.get_by_role("button", name="Add to project", exact=True).click()
    with page.expect_response(
        lambda r: "/datasets/install" in r.url and r.request.method == "POST" and r.ok,
        timeout=60000,
    ):
        accept_confirm_dialog(page, title=re.compile(r"^Add "), button="Add to project")
    remove = card.get_by_role("button", name="Remove from project", exact=True)
    expect(remove).to_be_visible(timeout=30000)

    # THE POINT: both dataflows are named, this one included, and the
    # person cancels.
    remove.click()
    modal = _modal(page, re.compile(r"^Remove "))
    expect(modal).to_contain_text(
        f"Nodes in {OTHER_DATAFLOW}, {DATAFLOW} load this dataset in code. "
        "That code is left as it is and will fail the next time those nodes run."
    )
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_have_count(0, timeout=10000)
    expect(remove).to_be_visible(timeout=10000)


def test_removing_a_package_says_what_leaves_with_it(
    app_frontend: "FrontendPage", current_server: str, page, ui_node_in_catalog
):
    """The dialog existed but described a dataflow-scoped edit.

    `prune_unreferenced_packages` deletes the user's store copy, drops it from
    defaults, and uninstalls the Python libraries Curio installed for it alone
    from the account's own environment, never one that was there already or
    that something else uses. None of that was disclosed.

    The test adds a package of its own to remove, ``test.ui-node@1``, which
    declares no Python libraries, so the add downloads nothing, and takes it
    out of the account again at the end. It used to open the In project tab as
    it found it: on an account holding only the builtin, which offers no
    Remove, it returned there having asserted nothing.
    """
    session = _enter(page, app_frontend.base_url, current_server, "confirm_pkg_remove")
    try:
        _install_from_the_node_catalog(page)
        wait_for_drawer_closed(page, NODE_DRAWER)

        drawer = _open_node_drawer(page)
        in_project = drawer.get_by_role("button", name=re.compile(r"^In project"))
        in_project.click()
        # The Browse tab draws the same card with the same Remove, so the row
        # below has to be the In project tab's.
        expect(in_project).to_have_attribute("aria-pressed", "true")
        # The package this test added, by its folder, not the tab's first row:
        # that can be the builtin, which no dataflow can remove.
        row = drawer.locator(f'[data-pkg-dir="{UI_TEST_PACKAGE}"]')
        expect(row).to_be_visible(timeout=30000)
        remove = row.get_by_role("button", name="Remove from project", exact=True)
        expect(remove).to_be_visible(timeout=10000)
        remove.click()

        modal = _modal(page, re.compile(rf"^Remove {UI_TEST_PACKAGE_NAME}\?$"))
        expect(modal).to_contain_text(
            f"Remove {UI_TEST_PACKAGE_NAME} ({UI_TEST_PACKAGE}) from this project?"
        )
        # THE POINT: the second paragraph, which did not exist.
        expect(modal).to_contain_text("If no other dataflow uses it and no other package needs it")
        expect(modal).to_contain_text("deleted from your account")
        expect(modal).to_contain_text("may be uninstalled from your environment")
        expect(modal).to_contain_text("Libraries that were already installed")
        # One account's removal changes no one else's environment.
        expect(modal).not_to_contain_text("everyone using this Curio")
        save_workflow_test_screenshot(
            page, "node-remove-confirm",
            test_name="test_removing_a_package_says_what_leaves_with_it",
            fit_reactflow=False,
            # The add's toast, "Added UI Node to this project.", may still be up.
            sweep_toasts=True,
        )
        modal.get_by_role("button", name="Cancel", exact=True).click()
        expect(modal).to_have_count(0, timeout=10000)
    finally:
        # The account as the test found it, whatever happened above: the
        # package out of this dataflow through the route the dialog's Remove
        # calls, whose prune takes it out of the account too. It answers 200
        # when the add never happened as well.
        try:
            api_json(
                f"{current_server}/api/packages/projects/{session['project']['id']}/{UI_TEST_PACKAGE}",
                session["token"],
                method="DELETE",
            )
        except Exception as exc:  # noqa: BLE001 - must not hide the test's own failure
            print(f"[teardown] removing {UI_TEST_PACKAGE} failed: {exc}")


def test_publishing_is_not_a_canvas_drawer_action(
    app_frontend: "FrontendPage", current_server: str, page
):
    """The canvas drawer offers no Publish at all - not even for your own data.

    It used to, and this test used to prove it there. ``29a4e902`` moved
    publishing onto the Data Catalog PAGE's detail drawer, on the reasoning that
    publishing is an account-level decision about an item rather than a decision
    about whichever dataflow you happen to have open. ``DatasetCard`` and
    ``DatasetDetailPanel`` both say so in comments, and ``InstalledDatasetsList``,
    which carried the pill, has been deleted.

    So the claim splits in two. This half pins the absence, which is the part
    that changed; the test below pins the presence, on the surface that owns it.
    """
    _enter(page, app_frontend.base_url, current_server, "confirm_no_canvas_publish")

    # 1. A catalog dataset offers no Publish.
    drawer = _open_data_drawer(page)
    catalog_card = drawer.locator('article[data-dataset-id^="data."]').first
    catalog_card.wait_for(state="visible", timeout=30000)
    expect(
        catalog_card.get_by_role("button", name=re.compile(r"^Publish"))
    ).to_have_count(0)

    drawer.locator("header").get_by_role(
        "button", name="Close Data Catalog drawer"
    ).click()
    expect(page.locator(DATA_DRAWER)).to_have_count(0, timeout=10000)

    # 2. Produce a dataset of the user's own: run a node that outputs a frame.
    loading = drag_builtin_to_canvas(page, LOADING_TILE, at=(220, 200))
    set_node_code(page, loading, OWN_DATASET_CODE)
    # Saving the output is opt-in per node and off by default, so a plain run
    # leaves a parquet and no catalog row. See ``enable_save_output``.
    enable_save_output(page, loading)
    run_node_and_wait(page, loading, node_type=LOADING_TYPE)

    # 3. THE POINT: not even that one offers Publish here. Name the computed row
    #    explicitly - a first-card check would pass for the wrong reason - and
    #    then sweep the whole drawer, since the pill could have moved rather
    #    than gone.
    drawer = _open_data_drawer(page)
    drawer.get_by_role("button", name=re.compile(r"^Computed")).first.click()
    own = drawer.locator('article[data-dataset-id^="computed."]').first
    own.wait_for(state="visible", timeout=60000)
    expect(
        own.get_by_role("button", name=re.compile(r"^Publish"))
    ).to_have_count(0, timeout=30000)
    expect(
        drawer.get_by_role("button", name=re.compile(r"^(Publish|Unpublish)"))
    ).to_have_count(0)

    save_workflow_test_screenshot(
        page, "no-publish-in-the-canvas-drawer",
        test_name="test_publishing_is_not_a_canvas_drawer_action",
        fit_reactflow=False,
    )


def test_publish_is_offered_only_for_the_users_own_data_and_asks_first(
    app_frontend: "FrontendPage", current_server: str, page
):
    """Publish is for what the user made or brought, not for what shipped.

    Everything in a default installation came FROM the shared catalog, so
    republishing it writes a duplicate - and the backend has no guard, so the
    affordance is the guard. ``isUserOwnedDataset`` is what decides, and the Data
    Catalog page's detail drawer is the only surface that renders the control.
    """
    _enter(page, app_frontend.base_url, current_server, "confirm_publish", spec=_makes_its_own_dataset())

    # Something of the user's own, so there is a Publish to find.
    loading = OWN_DATASET_NODE
    set_node_code(page, loading, OWN_DATASET_CODE)
    # Saving the output is opt-in per node and off by default, so a plain run
    # leaves a parquet and no catalog row. See ``enable_save_output``.
    enable_save_output(page, loading)
    run_node_and_wait(page, loading, node_type=LOADING_TYPE)

    page.goto(f"{app_frontend.base_url}/catalog/data")
    page.wait_for_load_state("domcontentloaded")
    drawer = page.locator(BROWSE_DRAWER)

    # 1. A catalog dataset: no Publish in its details. Explicitly a ``data.`` row,
    #    because the page lists the user's own alongside it and those SHOULD
    #    offer it - a first-card assertion would fail for the right reason and
    #    look like the bug.
    catalog_card = page.locator('article[data-dataset-id^="data."]').first
    catalog_card.wait_for(state="visible", timeout=60000)
    catalog_card.click()
    drawer.wait_for(state="visible", timeout=30000)
    expect(
        drawer.get_by_role("button", name=re.compile(r"^Publish"))
    ).to_have_count(0, timeout=30000)

    # 2. THE POINT: the user's own does offer it.
    own_card = page.locator('article[data-dataset-id^="computed."]').first
    own_card.wait_for(state="visible", timeout=60000)
    # The frame below prints its id, on the card and in its details.
    expect(own_card).to_contain_text(OWN_DATASET)
    own_card.scroll_into_view_if_needed()
    own_card.click()
    publish = drawer.get_by_role("button", name=re.compile(r"^Publish"))
    expect(publish).to_have_count(1, timeout=30000)
    expect(drawer).to_contain_text(OWN_DATASET)
    _expect_actions_in_view(drawer)

    save_workflow_test_screenshot(
        page, "publish-offered-for-own-dataset",
        test_name="test_publish_is_offered_only_for_the_users_own_data_and_asks_first",
        fit_reactflow=False,
        sweep_toasts=True,
    )

    # 3. And publishing asks first - it is the only deployment-wide write.
    publish.click()
    modal = _modal(page, re.compile(r"^Publish "))
    expect(modal).to_contain_text("Everyone using this Curio")
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_have_count(0, timeout=10000)
    # Cancelling published nothing, so the action is still on offer.
    expect(
        drawer.get_by_role("button", name=re.compile(r"^Publish"))
    ).to_have_count(1, timeout=10000)


def test_uploading_a_file_then_deleting_it_warns_about_every_dataflow(
    app_frontend: "FrontendPage", current_server: str, page, tmp_path
):
    """An uploaded file can be deleted on purpose, and says what that reaches.

    It used to have no Delete at all. The only way to be rid of an upload was to
    remove it from the last dataflow using it, at which point the backend
    deleted the account copy as a side effect of an action called "Remove from
    dataflow" - a deletion the user never asked for by name.

    So: upload one, delete it, and check the dialog is honest about the scope.
    Delete removes the dataset AND strips its references from every dataflow
    that holds one (``delete_dataset`` step 2).
    """
    _enter(page, app_frontend.base_url, current_server, "confirm_upload_delete")

    source = tmp_path / "my-observations.csv"
    source.write_text("station,reading\nalpha,1\nbeta,2\n", encoding="utf-8")

    drawer = _open_data_drawer(page)
    import_button = drawer.get_by_role("button", name="Import dataset")
    expect(import_button).to_be_visible(timeout=30000)

    with page.expect_response(
        lambda r: r.url.endswith("/api/datasets/import")
        and r.request.method == "POST"
        and r.ok,
        timeout=120000,
    ) as imported:
        with page.expect_file_chooser() as chooser:
            import_button.click()
        chooser.value.set_files(str(source))
    dataset_id = imported.value.json()["id"]

    card = drawer.locator(f'article[data-dataset-id="{dataset_id}"]')
    expect(card).to_have_count(1, timeout=30000)

    # THE POINT, part one: an upload now offers Delete. It carries no producer
    # node, which is exactly why it used to fall outside the affordance.
    delete = card.get_by_role("button", name="Delete", exact=True)
    expect(delete).to_be_visible(timeout=20000)

    # No Publish beside it: that action left the canvas drawer entirely, for
    # every dataset including the user's own. See
    # ``test_publishing_is_not_a_canvas_drawer_action``.
    expect(card.get_by_role("button", name=re.compile(r"^Publish"))).to_have_count(0)

    # THE POINT, part two: the dialog states the every-dataflow scope.
    delete.click()
    # The title says "Permanently delete", the same question the projects page
    # asks for the same act (#285) - the button is plain "Delete" on both, so
    # the permanence claim lives here.
    modal = _modal(page, re.compile(r"^Permanently delete "))
    expect(modal).to_contain_text("every dataflow that uses it")
    expect(modal).to_contain_text("not just this one")
    save_workflow_test_screenshot(
        page, "upload-delete-confirm",
        test_name="test_uploading_a_file_then_deleting_it_warns_about_every_dataflow",
        fit_reactflow=False,
        sweep_toasts=True,
    )

    # Cancelling leaves it alone.
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_have_count(0, timeout=10000)
    expect(
        drawer.locator(f'article[data-dataset-id="{dataset_id}"]')
    ).to_have_count(1, timeout=10000)

    # Confirming really deletes it, and the card goes.
    drawer.locator(f'article[data-dataset-id="{dataset_id}"]').get_by_role(
        "button", name="Delete", exact=True
    ).click()
    with page.expect_response(
        lambda r: "/api/datasets/" in r.url and r.request.method == "DELETE",
        timeout=60000,
    ):
        _modal(page, re.compile(r"^Permanently delete ")).get_by_role(
            "button", name="Delete", exact=True
        ).click()

    expect(
        drawer.locator(f'article[data-dataset-id="{dataset_id}"]')
    ).to_have_count(0, timeout=30000)


def _button_fill(locator) -> str:
    return locator.evaluate("el => getComputedStyle(el).backgroundColor")


def test_the_catalog_pages_use_one_button_vocabulary(
    app_frontend: "FrontendPage", current_server: str, page
):
    """Black is an action, white is destructive, on the browse pages too.

    Publish used to be a small blue pill in its own size and colour, on every
    surface, which read as a status chip rather than as a button. The rule has
    to hold on `/catalog/*` as well as in the drawers, because those are the
    same cards with the same actions.
    """
    _enter(page, app_frontend.base_url, current_server, "catalog_button_vocab", spec=_makes_its_own_dataset())

    # Produce something of the user's own, so a Publish action exists to look at.
    loading = OWN_DATASET_NODE
    set_node_code(page, loading, OWN_DATASET_CODE)
    # Saving the output is opt-in per node and off by default, so a plain run
    # leaves a parquet and no catalog row. See ``enable_save_output``.
    enable_save_output(page, loading)
    run_node_and_wait(page, loading, node_type=LOADING_TYPE)

    page.goto(f"{app_frontend.base_url}/catalog/data")
    page.wait_for_load_state("domcontentloaded")
    card = page.locator('article[data-dataset-id^="computed."]').first
    card.wait_for(state="visible", timeout=60000)
    # The frame below prints its id, on the card and in its details.
    expect(card).to_contain_text(OWN_DATASET)
    card.scroll_into_view_if_needed()

    # Publishing is not a card action on any surface any more, so the button to
    # inspect is in the detail drawer the card opens. The vocabulary rule is what
    # is under test, not the location - but the rule can only be read where the
    # button actually renders.
    card.click()
    drawer = page.locator(BROWSE_DRAWER)
    drawer.wait_for(state="visible", timeout=30000)
    publish = drawer.get_by_role("button", name=re.compile(r"^Publish"))
    expect(publish).to_have_count(1, timeout=30000)
    expect(drawer).to_contain_text(OWN_DATASET)

    # The action fill, not a blue pill of its own. `--curio-top-bar-bg` is the
    # same token `.btnInstall` uses for "Add to project".
    fill = _button_fill(publish.first)
    assert fill not in ("rgba(0, 0, 0, 0)", "transparent"), (
        f"Publish renders unfilled ({fill}); it should carry the action fill"
    )
    channels = [int(n) for n in re.findall(r"\d+", fill)[:3]]
    assert channels and max(channels) < 90, (
        f"Publish is not the dark action fill: {fill}. Black is an action, "
        f"white with a border is destructive, and Publish is an action."
    )
    _expect_actions_in_view(drawer)

    save_workflow_test_screenshot(
        page, "catalog-page-button-vocabulary",
        test_name="test_the_catalog_pages_use_one_button_vocabulary",
        fit_reactflow=False,
        sweep_toasts=True,
    )

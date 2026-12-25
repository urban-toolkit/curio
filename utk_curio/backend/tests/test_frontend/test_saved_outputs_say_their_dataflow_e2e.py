"""Playwright E2E: a saved output says which dataflow it comes from.

A node that saves its output gives it the node's own name, and every copy of a
dataflow has the same nodes and the same name. So the outputs that three copies
of an example leave in the Data Catalog read the same, and the line that could
tell them apart ended in an internal name and was cut there.

Here three dataflows of one account each saved an output of one name: two are
called the same, as two copies are, and one is not. In the Data Catalog drawer,
in the list beside the canvas once two of them are added, and on the Data
Catalog's own page, each says **From** and its dataflow's name, whole, however
many lines that takes, and the two that would still read the same say the day
and the time they were saved. Once a dataflow is deleted, what it saved says so.
What the open dataflow saved itself stays as it was.

Which datasets say it, and to whom, is held by
``test_datasets/test_saved_outputs_name_their_dataflow.py``, and what each
surface shows of it by the Jest suite ``tests/catalog/savedOutputSource.test.tsx``.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_saved_outputs_say_their_dataflow_e2e.py -v
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

from .test_catalog_destructive_confirms_e2e import BROWSE_DRAWER
from .test_computed_json_output_e2e import _purge_existing_computed, delete_computed_datasets  # noqa: F401
from .test_data_catalog import CARD, SEARCH_PLACEHOLDER, _enter_dataflow, _open_drawer_from_menu
from .test_server_run_e2e import _wait_for_run_to_end
from .utils import (
    CATALOG_CALENDAR,
    accept_confirm_dialog,
    api_json,
    open_tools_palette,
    save_workflow_test_screenshot,
    stand_record_clock_at,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = [pytest.mark.accounts, pytest.mark.catalog_calendar]

STEM = "saved-output-sources"
NODE = "mended-network"
#: The node's name, which its output takes.
TITLE = "Mended sidewalks"
#: The name two copies of one example have, too long for one line of a card, and another dataflow's.
COPY, OTHER = "Tile2Net: a review of the West Loop's sidewalk map (copy)", "West Loop, second reader"

# The text of *element*, and whether any of it is cut: by its own box, or by one
# around it, up to its card or its row.
_WHOLE_JS = """(element) => {
    const frame = element.closest('article, [data-dataset-id]');
    const inside = element.getBoundingClientRect();
    let cut = element.scrollWidth > element.clientWidth + 1 || element.scrollHeight > element.clientHeight + 1;
    for (let up = element.parentElement; frame.contains(up); up = up.parentElement) {
        const box = up.getBoundingClientRect();
        if (inside.right > box.right + 1 || inside.bottom > box.bottom + 1) cut = true;
    }
    return { text: element.textContent.trim(), cut };
}"""
# How the page writes the day and the time *iso*, in the browser's own zone.
_WRITTEN_JS = """(iso) => new Date(iso).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
})"""


def _saves_an_output(backend: str, token: str, name: str, at: datetime) -> tuple[str, str]:
    """A dataflow of the account called *name*, run on the server at the time
    *at*, whose node saved its output: the ids of both."""
    stand_record_clock_at(backend, at)
    dataflow = api_json(f"{backend}/api/projects", token, method="POST", payload={"name": name, "spec": {"dataflow": {
        "name": name, "task": "", "packages": [], "datasets": [], "edges": [], "nodes": [{
            "id": NODE, "type": "curio.builtin/python-computation", "title": TITLE, "x": 0, "y": 0,
            "content": 'return {"segments": 4522}\n', "in": "DEFAULT", "out": "DEFAULT", "goal": "",
            "metadata": {"keywords": []}, "saveOutputDataset": True,
        }],
    }}})["id"]
    api_json(f"{backend}/api/projects/{dataflow}/runs", token, method="POST", payload={})
    step = next(step for step in _wait_for_run_to_end(backend, token, dataflow)["steps"] if step["nodeId"] == NODE)
    saved = computed_dataset_id(NODE, dataflow)
    assert (step["status"], step["installedDatasetId"]) == ("ok", saved), step
    return dataflow, saved


def _says(entry, source: str, when: str) -> None:
    """The card or the row *entry* says *source*, whole, and *when* it was
    saved, and nothing of its name in the store."""
    line = entry.get_by_text(source, exact=True)
    expect(line).to_be_visible(timeout=15000)
    assert line.evaluate(_WHOLE_JS) == {"text": source, "cut": False}
    expect(entry).to_contain_text(when)
    expect(entry).not_to_contain_text(NODE)


def test_the_outputs_of_two_copies_say_their_dataflow_and_when_they_were_saved(
    app_frontend: "FrontendPage", current_server: str, page, delete_computed_datasets,  # noqa: F811
):
    session = _enter_dataflow(page, app_frontend, current_server, username="saved_sources", project="Two readings")
    token = session["token"]
    # What an earlier test left in the store of an account of this one's id.
    _purge_existing_computed(current_server, token)
    # Whole hours ago, or near enough, that the minutes this test takes change none.
    saved_at = [CATALOG_CALENDAR - timedelta(minutes=minutes) for minutes in (155, 120, 60)]
    (copy, first), (_, other), (second_copy, second) = [
        _saves_an_output(current_server, token, name, at) for name, at in zip((COPY, OTHER, COPY), saved_at)
    ]
    for saved in (first, other, second):
        delete_computed_datasets(token, saved)
    first_at, _, second_at = (page.evaluate(_WRITTEN_JS, at.isoformat()) for at in saved_at)

    # The drawer, searched for their name: the two copies' say the day and the time.
    drawer = _open_drawer_from_menu(page)
    drawer.get_by_placeholder(SEARCH_PLACEHOLDER).fill(TITLE)
    expect(drawer.locator(CARD)).to_have_count(3, timeout=20000)

    def card(saved: str):
        return drawer.locator(f'{CARD}[data-dataset-id="{saved}"]')

    _says(card(first), f"From {COPY}", first_at)
    _says(card(other), f"From {OTHER}", "2h ago")
    _says(card(second), f"From {COPY}", second_at)
    save_workflow_test_screenshot(page, STEM, test_name="drawer", fit_reactflow=False, sweep_toasts=True)

    # Two of them in this dataflow: the list beside the canvas says it of each.
    for saved in (first, other):
        card(saved).get_by_role("button", name="Add to project", exact=True).click()
        with page.expect_response(
            lambda r: "/datasets/install" in r.url and r.request.method == "POST" and r.ok, timeout=30000,
        ):
            accept_confirm_dialog(page, title=re.compile(r"^Add "), button="Add to project")
        expect(card(saved).get_by_role("button", name="Remove from project", exact=True)).to_be_visible(timeout=20000)
    drawer.locator("header").get_by_role("button", name="Close Data Catalog drawer").click()
    palette = open_tools_palette(page, "datasets")
    _says(palette.locator(f'[data-dataset-id="{first}"]'), f"From {COPY}", "3h ago")
    _says(palette.locator(f'[data-dataset-id="{other}"]'), f"From {OTHER}", "2h ago")
    save_workflow_test_screenshot(
        page, STEM, test_name="list", fit_reactflow=False, sweep_toasts=True,
        clip_selector='#datasets-palette [role="region"]',
    )

    # The Data Catalog's own page, once one of the two copies was deleted.
    api_json(f"{current_server}/api/projects/{second_copy}", token, method="DELETE")
    page.goto(f"{app_frontend.base_url}/catalog/data")
    page.wait_for_load_state("domcontentloaded")
    for saved, source, when in (
        (other, f"From {OTHER}", "2h ago"), (second, f"From {COPY} (deleted)", "1h ago"), (first, f"From {COPY}", "3h ago"),
    ):
        tile = page.locator(f'article[data-dataset-id="{saved}"]')
        tile.wait_for(state="visible", timeout=60000)
        tile.scroll_into_view_if_needed()
        _says(tile, source, when)
    tile.click()
    expect(page.locator(BROWSE_DRAWER).get_by_text(f"From {COPY}", exact=True)).to_be_visible(timeout=15000)

    # In the dataflow that saved it, under Saved outputs, it is known by its folder, as before.
    page.goto(f"{app_frontend.base_url}/dataflow/{copy}")
    page.wait_for_load_state("domcontentloaded")
    own = open_tools_palette(page, "datasets").locator(f'[data-dataset-id="{first}"]')
    expect(own).to_contain_text(f"computed.{NODE}@1", timeout=45000)
    expect(own).not_to_contain_text("From ")

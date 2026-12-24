"""Playwright E2E: an aerial photo given as map tiles, from its source to a node.

Against the recorded corpus, like ``test_discovery_catalog.py``: the whole
backend runs and only the socket is replaced. The tiles are a few that the
photo's service really sent.

What only a browser settles here:

* the source's row adds the photo at once and opens its page, which counts none
  of its tiles as here, and shows the whole address a map asks its service at;
* that page draws a tile all the same. The server hands out the tile's address,
  and the page asks the photo's service for it: the test answers that one
  address in the page, with the tile recorded under it, and refuses every other
  request to an outside site;
* a Python node wired to the photo reads the tiles inside a box, a Simple View
  shows their pictures, and the photo's page then counts them.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_photo_tiles_e2e.py -v
"""
from __future__ import annotations

import json
import re
import uuid
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit

import pytest
from playwright.sync_api import expect

from .test_discovery_catalog import _goto_discovery, _require_recorded_corpus
from .utils import (
    REPO_ROOT,
    PhotoService,
    api_json,
    node_locator,
    require_owner_view,
    run_node_and_wait,
    save_workflow_test_screenshot,
    stub_db_login,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

#: The photo's page names the day it was added, so its frame needs a fixed date.
pytestmark = [pytest.mark.accounts, pytest.mark.catalog_calendar]

STEM = "photo-tiles"
SOURCE, RESOURCE = "source.cookcounty.aerial-imagery-2025@1", "photo"
#: The recorded answers, and the file among them of the tile the photo's page draws.
FIXTURES = Path(REPO_ROOT, "utk_curio", "backend", "tests", "test_discovery", "fixtures")
PICTURE = "0d000082f0000be6.jpg"

LOAD, READ, VIEW = "photo-tiles-load", "photo-tiles-read", "photo-tiles-view"
#: A box in degrees that takes 16 recorded tiles of zoom 19, none of which comes
#: with Curio, the first of them, and what the photo's page says once they are here.
BOX = (-87.6266, 41.878, -87.6245, 41.8795)
FIRST, HERE = "19/134528/194860", "16 (226.5 KB)"


def _answer_for_the_service(page, *stack: str) -> tuple[str, list[str]]:
    """Answer the page's requests for PICTURE, by the exact address it was
    recorded at, and refuse any other that would leave the *stack*. Returns that
    address, and the list every address asked for is added to."""
    index = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
    [(address, answer)] = [(url, kept) for url, kept in index.items() if kept.get("member") == PICTURE]
    with zipfile.ZipFile(FIXTURES / answer["file"]) as tiles:
        body = tiles.read(PICTURE)
    asked: list[str] = []

    def handle(route, request) -> None:
        asked.append(request.url)
        if request.url == address:
            # The service lets the pages of any site read its tiles.
            route.fulfill(status=answer["status"], body=body,
                          headers={**answer["headers"], "Access-Control-Allow-Origin": "*"})
        else:
            route.abort()

    hosts = "|".join(re.escape(host) for host in {"localhost", "127.0.0.1", *(urlsplit(url).hostname for url in stack)})
    page.route(re.compile(rf"^https?://(?!(?:{hosts})[:/])"), handle)
    return address, asked


def _dataflow(photo: str) -> dict:
    """The dataflow that loads the dataset *photo*, reads its tiles inside BOX
    and shows them."""
    steps = [
        (LOAD, "data-loading", f'collection = curio_load_collection("{photo}")\n\nreturn collection\n'),
        (READ, "python-computation", f"return curio_load_tiles(input_0, bounds={BOX}, zoom=19)"),
        (VIEW, "vis-simple", ""),
    ]
    return {
        "name": "Photo tiles", "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [{
            "id": node, "type": f"curio.builtin/{kind}", "x": 650 * place, "y": 0, "content": code,
            "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        } for place, (node, kind, code) in enumerate(steps)],
        "edges": [{
            "id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": "in",
        } for source, target in ((LOAD, READ), (READ, VIEW))],
    }


def test_an_added_photo_draws_a_tile_and_counts_those_a_node_reads(
    app_frontend: "FrontendPage", current_server: str, page
):
    address, asked = _answer_for_the_service(page, app_frontend.base_url, current_server)
    page.emulate_media(reduced_motion="reduce")
    token = stub_db_login(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        name="Photo Tiles User", username=f"photo_tiles_{uuid.uuid4().hex[:10]}",
    )["token"]
    _require_recorded_corpus(current_server, token)

    _goto_discovery(page, app_frontend, f"/catalog/discovery/{SOURCE}")
    row = page.locator(f'[data-discovery-resource="{RESOURCE}"]')
    row.get_by_role("button", name="Add to Data Catalog").click()
    view = row.get_by_role("button", name="View endpoint")
    expect(view).to_be_visible(timeout=120000)
    expect(row.get_by_text("In your Data Catalog", exact=True)).to_be_visible()
    expect(row).to_contain_text("maps stream it straight from its service")
    save_workflow_test_screenshot(page, STEM, test_name="row-after-the-add", fit_reactflow=False, sweep_toasts=True)

    view.click()
    details = page.get_by_role("dialog", name="Dataset details")
    here = details.get_by_text("Tiles downloaded", exact=True).locator("xpath=following-sibling::dd[1]")
    tile = details.get_by_role("group", name="Map tiles").locator("img")
    expect(here).to_have_text("0", timeout=30000)
    expect(tile).to_have_js_property("naturalWidth", 256, timeout=30000)
    for_maps = details.get_by_text(PhotoService(SOURCE).address, exact=True)
    expect(for_maps).to_be_visible()
    assert for_maps.evaluate("(box) => box.scrollWidth <= box.clientWidth"), "the address for maps is cut"

    # The photo is the one endpoint the account added to its Data Catalog.
    endpoints = api_json(f"{current_server}/api/datasets/catalog?format=endpoint", token)["items"]
    [photo] = [item for item in endpoints if item["origin"] == "imported"]
    dataflow = api_json(f"{current_server}/api/projects", token, method="POST",
                        payload={"name": "Photo tiles", "spec": {"dataflow": _dataflow(photo["id"])}})["id"]
    api_json(f"{current_server}/api/dataflows/{dataflow}/datasets/install", token, method="POST",
             payload={"datasetId": photo["id"]})
    page.goto(f"{app_frontend.base_url}/dataflow/{dataflow}")
    require_owner_view(page)
    run_node_and_wait(page, READ, node_type="python-computation", timeout_ms=180000)
    cards = node_locator(page, VIEW).locator(f'[id^="imageBox_content_{VIEW}_"]')
    expect(cards).to_have_count(16, timeout=60000)
    expect(cards.first).to_contain_text(f"tile_id: {FIRST}")
    pictures = cards.locator("img")
    expect(pictures).to_have_count(16, timeout=60000)
    for each in pictures.all():
        expect(each).to_have_js_property("naturalWidth", 256)

    page.goto(f"{app_frontend.base_url}/catalog/data/{quote(photo['id'], safe='')}")
    expect(here).to_have_text(HERE, timeout=60000)
    expect(tile).to_have_js_property("naturalWidth", 256, timeout=30000)
    # Each section alone: beside them the page shows the dataset's random id.
    save_workflow_test_screenshot(page, STEM, test_name="endpoint-section", fit_reactflow=False, sweep_toasts=True,
                                  clip_selector='div:has(> p:text-is("Endpoint"))')
    save_workflow_test_screenshot(page, STEM, test_name="address-for-maps", fit_reactflow=False, sweep_toasts=True,
                                  clip_selector='div:has(> div > p:text-is("Address for maps"))')

    # The tiles the view shows came from the server, and the photo's page asked
    # for no address but the one the server handed out.
    assert set(asked) == {address}, f"the pages asked outside sites for {sorted(set(asked))}, not for {address} alone"

"""Playwright E2E: an Autark map saved as a package node works as the map it came from.

Ana's map of sixteen buildings, saved into a package of her own:

1. Someone her dataflow is shared with, whose account has none of her packages,
   sees the map drawn, with Play, and playing it draws it again.
2. The View Analyst is shown the map's picture, and selects on it: the chart an
   interaction edge links to the map lights the buildings it selected.

It fails without a WebGPU adapter, so it runs on test-gpu (runner_split.py).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import look, send, the_picture_sent
from .test_agent_view_select_e2e import AGENT_NAME, Dataflow, badge_of, open_chat, select_tail, wait_for_lit
from .test_agent_view_select_map_e2e import BARS, HEIGHTS, MAP, TALL, UNITS
from .test_agent_view_select_map_e2e import _spec as _buildings
from .test_package_roundtrip_e2e import (
    _save_into_package,
    uninstall_packages,  # noqa: F401 - a fixture of these tests
)
from .test_saved_package_nodes_e2e import FRAMES, PLAY, _is_of_the_package
from .utils import (
    api_json,
    assert_autark_map_drawn,
    node_locator,
    play_node_and_wait_for_its_run,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    script_agent_replies,
    wait_for_changes_kept,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

NODES = (UNITS, MAP, BARS)
PACKAGE = "E2E Maps"


@pytest.fixture()
def dataflow(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "saved_map")
    try:
        yield opened
    finally:
        opened.close()


def _with_her_map_saved(dataflow, uninstall_packages, name: str, *, agent: bool = False):  # noqa: F811
    """Ana's canvas of the buildings, whose map is a node of her own package, drawn."""
    spec = _buildings()
    spec["dataflow"]["name"] = name
    units, the_map, _bars = spec["dataflow"]["nodes"]
    # Saved with the dataflow, which opens with them for everyone.
    units["saveOutputDataset"] = True
    the_map["title"] = "Buildings by height"
    ana = dataflow.person(dataflow.owner, "Ana", spec=spec)
    if agent:
        dataflow.attach_agent()
    dataflow.open(ana, "owner", NODES)
    require_webgpu(ana)
    package = _save_into_package(ana, MAP, new_package=PACKAGE)
    uninstall_packages(dataflow.tokens[dataflow.owner], package)
    _is_of_the_package(ana, MAP, package)
    run_all_and_wait(ana, timeout_ms=180000)
    assert_autark_map_drawn(ana, MAP, timeout=60000, attach_as="the owner's saved map")
    wait_for_lit(ana, BARS, list(HEIGHTS), [], "the chart linked to the saved map, before a selection")
    return ana, package


def test_a_shared_dataflows_saved_map_draws_for_someone_without_its_package(
    dataflow, uninstall_packages,  # noqa: F811
):
    ana, package = _with_her_map_saved(dataflow, uninstall_packages, "A shared saved map")
    kept = [output.get("node_id") for output in save_dataflow(ana).get("outputs") or []]
    assert UNITS in kept, f"the dataflow was saved with the outputs of {kept}, not the buildings"
    # Everyone on a canvas sees the others' pointers: hers is no part of the
    # picture below.
    ana.close()

    # Bob is no editor of it: he has its link alone, and none of her packages.
    bob = dataflow.person(dataflow.editor, "Bob")
    held = api_json(f"{dataflow.backend}/api/packages", dataflow.tokens[dataflow.editor])["packages"]
    assert package not in {row["dirName"] for row in held}, "Bob's account has the owner's package"
    dataflow.open(bob, "watcher", NODES)
    require_webgpu(bob)

    expect(node_locator(bob, MAP).locator(PLAY)).to_have_count(1)
    assert_autark_map_drawn(bob, MAP, timeout=60000, attach_as="the saved map as it opens for Bob")
    save_node_closeup(bob, FRAMES, MAP, test_name="shared-map", still=True, sweep_toasts=True)

    ended = play_node_and_wait_for_its_run(bob, MAP, node_type="autk-grammar", timeout_ms=120000)
    assert ended == "done", f"Bob's Play of the map ended in {ended}"
    assert_autark_map_drawn(bob, MAP, timeout=60000, attach_as="the saved map Bob played")


def test_an_agent_sees_a_saved_map_and_selects_on_it(dataflow, uninstall_packages):  # noqa: F811
    ana, _package = _with_her_map_saved(dataflow, uninstall_packages, "An agent and a saved map", agent=True)
    wait_for_changes_kept(ana)

    # The View Analyst asks for the map's picture, and its model is shown it.
    seen = "The tallest buildings are yellow."
    script_agent_replies(dataflow.backend, look(MAP), seen, dataflow=dataflow.project_id,
                         native_tools=True, pictures=True)
    panel = open_chat(ana)
    send(panel, "What color are the tallest buildings on the map?")
    expect(panel.get_by_text(seen, exact=True).first).to_be_visible(timeout=90000)
    the_picture_sent(dataflow)

    # It selects the buildings of 80 m and up, which the linked chart lights.
    where = {"nodeId": MAP, "where": {"column": "height_m", "op": ">=", "value": 80}}
    panel = dataflow.ask(ana, "Select the buildings of 80 m and up on the map.", select_tail(where),
                         "I selected the 12 buildings of 80 m and up on the map.")
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Selected 12 buildings in "))).to_be_visible(timeout=10000)
    wait_for_lit(ana, BARS, list(HEIGHTS), TALL, "the chart linked to the saved map, after the agent's selection")
    expect(badge_of(ana, MAP)).to_have_text(re.compile(rf"^{AGENT_NAME}, asked by Ana: 12 buildings\s*Clear$"))
    assert_autark_map_drawn(ana, MAP, timeout=60000, attach_as="the saved map after the selection")

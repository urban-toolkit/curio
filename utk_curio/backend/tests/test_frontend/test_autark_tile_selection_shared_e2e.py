"""Whom a selection of map tiles reaches, beyond the map it was made on.

The dataflow is the one of ``test_autark_tile_selection_e2e.py``: a Python node
makes a picture of 16 map tiles, each of a color of its own, an Autark map draws
it and lets people select its tiles, and a second Python node returns what the
map's selection tag holds. The checks are that module's too: the tiles the map
says are selected, their color on its canvas, and the ids the tag holds. Here are:

- a chart linked to the map: each lights the tiles picked on the other;
- another person: an editor's pick writes the dataflow's one tag, and the pick
  of someone who only watches writes none;
- the View Analyst, who selects tiles by their ids, and a person who then drops
  one of them;
- a run on the server that no page follows;
- the dashboard, for a visitor who is not signed in.

In all but the first, the picture is made and saved before any page opens, so a
page's map draws as it opens and nothing has to run. The maps need WebGPU, so
these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
import re
from contextlib import closing
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from utk_curio.common.tile_grid import Tile

from .test_agent_view_pictures_e2e import _node
from .test_agent_view_select_e2e import (
    AGENT_NAME,
    EDITOR_NAME,
    OWNER_NAME,
    Dataflow,
    badge_of,
    open_chat,
    select_tail,
    wait_for_editors_changes_kept,
    wait_to_see,
)
from .test_autark_tile_selection_e2e import (
    EMPTY_TAG,
    MAP,
    PICTURE,
    PICTURE_CODE,
    READER,
    READER_CODE,
    TILES,
    WHOLE,
    _are_lit,
    _are_read,
    _double_click,
    _holds,
    _ids,
    _map_of_the_picture,
    _picture_dataflow,
    _read_in,
    _saved_tag,
    _sign_in,
)
from .test_keyed_selection_between_charts_e2e import VEGA, _interaction, _vega_lit, _wait_for_lit
from .test_map_tile_links_e2e import _account
from .test_map_tiles_e2e import PYTHON, WINDOW, _new_dataflow, _open_dashboard
from .test_photo_tiles_map_e2e import _open, _open_and_run, _play_and_save
from .test_selection_tags_e2e import _TAB_JS, _bars_by_tooltip
from .test_server_run_e2e import _wait_for_run_to_end
from .utils import (
    api_json,
    assert_autark_map_drawn,
    frame_nodes,
    node_locator,
    play_node_and_wait_for_its_run,
    save_dataflow,
    wait_for_changes_kept,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: The four tiles in the north-west of the picture, which one tile of zoom 18
#: holds, and a tile that is not one of them.
FOUR, OTHER = [TILES[0], TILES[1], TILES[4], TILES[5]], TILES[10]


def _reader_of(tiles: list[Tile]) -> dict:
    """The node that returns what the map's tag holds, with a tag that holds
    *tiles* already."""
    return _node(READER, PYTHON, 1800, READER_CODE,
                 metadata={"keywords": [], "selections": [{**EMPTY_TAG, "ids": _ids(tiles)}]})


def _save_the_picture(backend: str, token: str, dataflow: str) -> None:
    """Make the picture of *dataflow* and save it, as its owner's canvas does:
    the map of whoever opens the dataflow then draws it, with no run."""
    made = _node(PICTURE, PYTHON, 0, PICTURE_CODE)
    _play_and_save(backend, token, dataflow, {"dataflow": {"nodes": [made]}})


def _open_drawn(page, base: str, dataflow: str, role: str, *, whose: str) -> None:
    """Open the canvas of *dataflow*, whose picture is saved, as its *role*, and
    wait until its map is drawn: *whose* map, as the report names it."""
    _open(page, base, dataflow, role)
    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as=f"the picture on {whose} map")
    wait_for_node_done(page, MAP, node_type="autk-grammar")


# ---------------------------------------------------------------------------
# A linked chart
# ---------------------------------------------------------------------------

#: The node that returns a table of the tiles, and the chart of that table.
TABLE, CHART = "tiles-table", "tiles-chart"
TABLE_CODE = f"""import pandas as pd

return pd.DataFrame({{
    "tile_id": {_ids(TILES)},
    "trees": list(range(5, 21)),
}})"""
#: A bar for each tile, from left to right in the order of their ids. A click on
#: a bar picks its tile, and a bar is red where the map selects its tile.
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "params": [{"name": "pick", "select": {"type": "point", "fields": ["tile_id"]}}],
    "mark": {"type": "bar", "cursor": "pointer"},
    "encoding": {
        "x": {"field": "tile_id", "type": "ordinal", "axis": None},
        "y": {"field": "trees", "type": "quantitative", "axis": None},
        "color": {"condition": {"test": "datum.interacted === '1'", "value": "red"}, "value": "blue"},
        "tooltip": [{"field": "tile_id"}, {"field": "trees"}],
    },
}, indent=2)


def _bars_are_lit(page, tiles: list[Tile], when: str) -> None:
    """The bars of *tiles*, and no other, are red on the chart *when*."""
    _wait_for_lit(page, lambda shown: _vega_lit(shown, CHART, _ids(TILES)), _ids(tiles), when, view="the linked chart")


def _bar(page, tile: Tile) -> tuple[float, float]:
    """A point on the bar of *tile*, with the chart framed."""
    return _bars_by_tooltip(page, CHART, "tile_id", {tile.tile_id})[tile.tile_id]


def test_a_chart_linked_to_a_map_and_the_map_each_light_the_tiles_picked_on_the_other(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A chart has a bar for each tile, and an interaction edge joins it to the
    map. A block of 4 tiles selected on the map lights their bars. A click on the
    bar of another tile lights that tile on the map in their place, while the
    map's own tag still holds the 4. Once the chart's selection is taken off, the
    map shows its 4 again. A tile added on the map to the one a bar lit stays
    selected with it when the map is run again."""
    backend, base = current_server, app_frontend.base_url
    spec = _picture_dataflow("Map tiles and a chart of them", more=(
        _node(TABLE, PYTHON, 0, TABLE_CODE, y=700), _node(CHART, VEGA, 1800, CHART_SPEC, y=520),
    ), fed=((TABLE, CHART, "in"),))
    spec["dataflow"]["edges"].append(_interaction(MAP, CHART))
    token = _sign_in(page, base, backend, "tile_charter")
    _open_and_run(page, base, _new_dataflow(backend, token, spec), MAP)
    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture on a map linked to a chart")
    page.locator(f"#vega{CHART} canvas").first.wait_for(state="attached", timeout=60000)
    _are_lit(page, [], "before anything is selected")
    _bars_are_lit(page, [], "before anything is selected")

    # On the map: a block of 4, from one zoom farther out.
    _double_click(page, TILES[5], zoom=18)
    _are_lit(page, FOUR, "after a double-click from one zoom farther out")
    _bars_are_lit(page, FOUR, "after a double-click on the map")

    # On the chart: the bar of another tile.
    page.mouse.click(*_bar(page, OTHER))
    frame_nodes(page, [MAP, READER])
    _are_lit(page, [OTHER], "after a click on the bar of another tile")
    _holds(page, _ids(FOUR), "after a click on the bar of another tile")

    # A click on that bar with Shift held takes the chart's selection off.
    bar = _bar(page, OTHER)
    page.keyboard.down("Shift")
    try:
        page.mouse.click(*bar)
    finally:
        page.keyboard.up("Shift")
    frame_nodes(page, [MAP, READER])
    _are_lit(page, FOUR, "once the chart's selection is taken off")
    _holds(page, _ids(FOUR), "once the chart's selection is taken off")

    # On the map, one more tile beside the one the bar lights, and the map run again.
    page.mouse.click(*_bar(page, OTHER))
    frame_nodes(page, [MAP, READER])
    _are_lit(page, [OTHER], "after another click on the bar of that tile")
    _double_click(page, TILES[6], zoom=19)
    both = [TILES[6], OTHER]
    _are_lit(page, both, "after a double-click on one more tile")
    _holds(page, _ids(both), "after a double-click on one more tile")
    assert play_node_and_wait_for_its_run(page, MAP, node_type="autk-grammar") == "done"
    _are_lit(page, both, "on the map run again")
    _holds(page, _ids(both), "once the map is run again")


# ---------------------------------------------------------------------------
# Another person, and the View Analyst
# ---------------------------------------------------------------------------

@pytest.fixture()
def shared(app_frontend: "FrontendPage", current_server: str, browser):
    """A dataflow of Ana's that others work on too, with a browser for each of
    them."""
    opened = Dataflow(app_frontend.base_url, current_server, browser, "map_tiles")
    try:
        yield opened
    finally:
        opened.close()


def _anas_page(shared: Dataflow, name: str):
    """The page of Ana, who is signed in and owns the new dataflow *name* of the
    picture. The picture is saved, and no page shows the dataflow yet."""
    spec = {"dataflow": _picture_dataflow(name, kept=True)["dataflow"]}
    page = shared.person(shared.owner, OWNER_NAME, spec=spec)
    _save_the_picture(shared.backend, shared.tokens[shared.owner], shared.project_id)
    return page


def test_an_editors_pick_writes_the_dataflows_one_tag_which_the_owners_map_shows_once_it_is_drawn_again(
    shared: Dataflow,
):
    """Ana selects a tile in a dataflow that Bob edits too. Bob then selects
    another one: the dataflow's one tag holds Bob's tile alone and names Bob's
    tab, and Ana's map still shows the tile Ana selected. Once Ana's map is drawn
    again it shows what the tag holds, Bob's tile, and the tag stays as Bob's tab
    wrote it."""
    ana = _anas_page(shared, "Map tiles that two people select")
    bob = shared.person(shared.editor, EDITOR_NAME)
    shared.invite(shared.editor)
    _open_drawn(ana, shared.base, shared.project_id, "owner", whose="Ana's")
    _open_drawn(bob, shared.base, shared.project_id, "editor", whose="Bob's")
    wait_to_see(ana, shared.editor, "Ana's tab")
    wait_to_see(bob, shared.owner, "Bob's tab")
    tabs = {"Ana's tab": ana, "Bob's tab": bob}

    _double_click(ana, TILES[5], zoom=19)
    _are_lit(ana, [TILES[5]], "in Ana's tab, after Ana's double-click")
    for tab, page in tabs.items():
        _holds(page, _ids([TILES[5]]), f"in {tab}, after Ana's double-click")
    _are_lit(bob, [], "in Bob's tab, whose map is not drawn again since Ana's double-click")

    _double_click(bob, OTHER, zoom=19)
    _are_lit(bob, [OTHER], "in Bob's tab, after Bob's double-click")
    for tab, page in tabs.items():
        _holds(page, _ids([OTHER]), f"in {tab}, after Bob's double-click")
    _are_lit(ana, [TILES[5]], "in Ana's tab, whose map is not drawn again since Bob's double-click")
    wait_for_editors_changes_kept(bob, ana)
    written = {**EMPTY_TAG, "ids": _ids([OTHER]), "tab": bob.evaluate(_TAB_JS)}
    saved = _saved_tag(shared.backend, shared.tokens[shared.owner], shared.project_id)
    assert saved == written, f"after Bob's double-click the dataflow is saved with the tag {saved}, not {written}"

    assert play_node_and_wait_for_its_run(ana, MAP, node_type="autk-grammar") == "done"
    _are_lit(ana, [OTHER], "in Ana's tab, once Ana's map is drawn again")
    wait_for_changes_kept(ana)
    saved = _saved_tag(shared.backend, shared.tokens[shared.owner], shared.project_id)
    assert saved == written, f"Ana's map drawn again changed the tag that Bob's tab wrote, {written}, into {saved}"


def test_someone_who_only_watches_sees_the_tiles_a_tag_holds_and_their_own_pick_changes_no_tag(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """Another account opens the dataflow by its link, and may only watch. The
    map shows the 4 tiles that the tag holds. A double-click of theirs adds a tile
    on the map of their own page, and the dataflow is saved with the tag it had."""
    backend, base = current_server, app_frontend.base_url
    _name, owners = _account(backend, "tile_sharer")
    spec = _picture_dataflow("Map tiles that someone watches", reader=_reader_of(FOUR), kept=True)
    dataflow = _new_dataflow(backend, owners, spec)
    _save_the_picture(backend, owners, dataflow)
    before = _saved_tag(backend, owners, dataflow)
    assert before["ids"] == _ids(FOUR), f"the dataflow starts with the tag {before}"

    with closing(browser.new_context(**WINDOW)) as watchers:
        page = watchers.new_page()
        _sign_in(page, base, backend, "tile_watcher")
        _open_drawn(page, base, dataflow, "watcher", whose="a watcher's")
        _are_lit(page, FOUR, "as someone who only watches opens the dataflow")
        _double_click(page, OTHER, zoom=19)
        _are_lit(page, [*FOUR, OTHER], "after the double-click of someone who only watches")
    after = _saved_tag(backend, owners, dataflow)
    assert after == before, f"the pick of someone who only watches changed the saved tag {before} into {after}"


#: What the badge below the map says of the View Analyst's 16 tiles, and what it
#: says once a person's own selection has taken their place.
SHOWN = re.compile(rf"^{AGENT_NAME}, asked by {OWNER_NAME}: 16 tiles\s*Clear$")
REPLACED = re.compile(rf"^{AGENT_NAME}, asked by {OWNER_NAME}: 16 tiles\s*Show\s*Clear$")


def _the_view_analyst_selects_all_16(shared: Dataflow, name: str):
    """Ana's page of the new dataflow *name*, once the View Analyst has selected
    the 16 tiles there for Ana. It names them by one id, that of the tile of zoom
    17 that holds them. The chat's card and the badge below the map both say 16
    tiles, the map lights them, and the tag holds them."""
    ana = _anas_page(shared, name)
    shared.attach_agent()
    _open_drawn(ana, shared.base, shared.project_id, "owner", whose="Ana's")
    _are_lit(ana, [], "before the View Analyst selects anything")

    panel = shared.ask(ana, f"Select the tile {WHOLE.tile_id} on the map.",
                       select_tail({"nodeId": MAP, "values": [WHOLE.tile_id]}),
                       f"I selected the 16 tiles of the map inside {WHOLE.tile_id}.")
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Selected 16 tiles in "))).to_be_visible(timeout=10000)
    panel.get_by_role("button", name="Close chat").click()
    expect(panel).to_be_hidden(timeout=10000)

    frame_nodes(ana, [MAP, READER])
    _are_lit(ana, TILES, "after the View Analyst's selection")
    _holds(ana, _ids(TILES), "after the View Analyst's selection")
    expect(badge_of(ana, MAP)).to_have_text(SHOWN, timeout=15000)
    return ana


def test_the_view_analyst_selects_the_16_tiles_that_one_coarser_tile_holds_and_undo_takes_them_off(shared: Dataflow):
    """The View Analyst selects all 16 tiles by one id of zoom 17, and the node
    that reads the tag returns the 16. Undo, on the card in the chat, takes them
    off the map and out of the tag."""
    ana = _the_view_analyst_selects_all_16(shared, "The View Analyst selects map tiles")
    _are_read(ana, TILES, "after the View Analyst's selection")

    card = open_chat(ana).get_by_role("group", name=re.compile(r"^Change: ")).first
    card.get_by_role("button", name="Undo").click()
    expect(card.get_by_text("Undone")).to_be_visible(timeout=30000)
    _are_lit(ana, [], "after Undo")
    _holds(ana, [], "after Undo")
    expect(badge_of(ana, MAP)).to_have_count(0, timeout=15000)


def test_a_tile_dropped_from_the_view_analysts_stays_dropped_in_the_dataflow_opened_again_until_show(
    shared: Dataflow,
):
    """Ana drops one of the View Analyst's 16 tiles. The dataflow is saved, left
    and opened again: its map shows the other 15, which the tag holds, and the
    badge offers Show, which lights all 16."""
    ana = _the_view_analyst_selects_all_16(shared, "The View Analyst's map tiles without one")
    left = [tile for tile in TILES if tile != TILES[5]]

    _double_click(ana, TILES[5], zoom=19)
    _are_lit(ana, left, "after Ana's double-click on one of the View Analyst's tiles")
    _holds(ana, _ids(left), "after Ana's double-click on one of the View Analyst's tiles")
    expect(badge_of(ana, MAP)).to_have_text(REPLACED, timeout=15000)

    save_dataflow(ana)
    ana.goto(f"{shared.base}/projects")
    ana.wait_for_load_state("domcontentloaded")
    _open_drawn(ana, shared.base, shared.project_id, "owner", whose="Ana's, in the dataflow opened again,")
    _are_lit(ana, left, "in the dataflow opened again")
    _holds(ana, _ids(left), "in the dataflow opened again")
    expect(badge_of(ana, MAP)).to_have_text(REPLACED, timeout=15000)

    # Framed with the picture's node too, the map leaves room below it for the badge.
    frame_nodes(ana, [PICTURE, MAP, READER])
    badge_of(ana, MAP).get_by_role("button", name="Show", exact=True).click()
    _are_lit(ana, TILES, "after Show, on the badge below the map")
    expect(badge_of(ana, MAP)).to_have_text(SHOWN, timeout=15000)


# ---------------------------------------------------------------------------
# With nobody on the canvas
# ---------------------------------------------------------------------------

def test_a_run_on_the_server_that_no_page_follows_reads_the_tiles_a_person_selected(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A person selects a block of 4 tiles, saves the dataflow and closes the
    page. A run on the server, which no page follows, then reads those 4."""
    backend, base = current_server, app_frontend.base_url
    with closing(browser.new_context(**WINDOW)) as owners:
        page = owners.new_page()
        token = _sign_in(page, base, backend, "tile_leaver")
        dataflow = _new_dataflow(backend, token,
                                 _picture_dataflow("Map tiles that a run on the server reads", kept=True))
        _save_the_picture(backend, token, dataflow)
        _open_drawn(page, base, dataflow, "owner", whose="the owner's")
        _double_click(page, TILES[5], zoom=18)
        _are_lit(page, FOUR, "after a double-click from one zoom farther out")
        _holds(page, _ids(FOUR), "after a double-click from one zoom farther out")
        save_dataflow(page)

    started = api_json(f"{backend}/api/projects/{dataflow}/runs", token, method="POST", payload={})
    run = _wait_for_run_to_end(backend, token, dataflow)
    assert run["id"] == started["id"], f"the run that ended is {run['id']}, not {started['id']}, the one started here"
    returned = _read_in(run)
    assert returned == _ids(FOUR), f"the run on the server read {returned}, not the tiles selected, {_ids(FOUR)}"


def test_a_dashboards_visitor_sees_the_tiles_a_tag_holds_and_their_own_pick_changes_nothing_saved(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """The map is on the dataflow's dashboard, and the node that holds its tag is
    not. A visitor who is not signed in sees the 4 tiles that the tag holds. A
    double-click of theirs adds a tile on the map of their own page, and the
    dataflow is saved with the tag it had."""
    backend = current_server
    _name, token = _account(backend, "tile_exhibitor")
    pinned = _map_of_the_picture(dashboardPinned=True, dashboardX=0, dashboardY=0, dashboardWidth=1000,
                                 dashboardHeight=1000)
    spec = _picture_dataflow("Map tiles on a dashboard", pinned, _reader_of(FOUR), kept=True)
    dataflow = _new_dataflow(backend, token, spec)
    _save_the_picture(backend, token, dataflow)
    before = _saved_tag(backend, token, dataflow)
    assert before["ids"] == _ids(FOUR), f"the dataflow starts with the tag {before}"

    with closing(browser.new_context(**WINDOW)) as visitors:
        page = visitors.new_page()
        _open_dashboard(page, app_frontend.base_url, dataflow)
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture on a dashboard")
        expect(node_locator(page, READER)).to_be_hidden()
        _are_lit(page, FOUR, "as a visitor opens the dashboard")
        _double_click(page, OTHER, zoom=19)
        _are_lit(page, [*FOUR, OTHER], "after a visitor's double-click on the dashboard")
    after = _saved_tag(backend, token, dataflow)
    assert after == before, f"a visitor's pick on the dashboard changed the saved tag {before} into {after}"

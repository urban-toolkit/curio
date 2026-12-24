"""``view.select`` on a map whose tiles people select (``proposals/view_tiles.py``).

The map's basemap sets ``isPick``. A tile is a row of no table, so the call
names tiles by their ids, ``tile_id``, in ``values``, whoever may ask the agent
may ask it for them, and nothing is read. The ids land in the map's view as the
agent gave them, naming no layer. The card and the agent's words count the
tiles of the map's own zoom, its basemap's ``pickZoom``, that the ids stand
for: a coarser id stands for all it holds, a finer one for the one that holds
it, and no tile counts twice. A document that writes no ``pickZoom`` leaves the
zoom to its photo, so nothing is counted. A value that names no tile, a
condition, and more than 10,000 tiles are refused.

On such a map a layer's rows are selected when the call names the layer, and a
map whose layer takes the map's picks selects that layer's rows alone. A read
of the rows selected there says that they are tiles, and which.

A map nobody has written draws the document Curio starts it with, whose tiles
people select when a photo reaches its input. So an agent selects them there
too, at the zoom the photo's row gives, and the map stays unwritten.

alice's dataflow is ``test_view_select.py``'s, bob invited to edit it, with one
map more, fed by the heights node.
"""
from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.tests.test_agents.test_node_output_rows import _read
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - fixtures
    AUTARK,
    BOB_TOKEN,
    _alices_result,
    _ask,
    _card,
    _held,
    _message,
    _refused,
    _said,
    _saved,
    _undo,
    flow,
    sandbox,
    script,
)

#: The map a photo of tiles starts with, its tiles selected at zoom 17.
PHOTO = {"map": {"basemap": {"source": {"urlTemplate": "input_0", "attribution": ""}, "isPick": True, "pickZoom": 17},
                 "layerRefs": []}}
#: Two tiles of zoom 17, side by side.
A_TILE, THE_NEXT = "17/33632/48716", "17/33633/48716"
#: The tile of zoom 15 that holds both among its 16 of zoom 17, and one of
#: zoom 19 inside the first.
COARSER, FINER = "15/8408/12179", "19/134528/194864"
#: A tile of zoom 10, which holds 16,384 of zoom 17.
A_REGION = "10/262/380"


def _photo(**basemap) -> dict:
    """:data:`PHOTO` with *basemap* written over its basemap, a key given as
    None taken out."""
    written = {**PHOTO["map"]["basemap"], **basemap}
    return {"map": {**PHOTO["map"], "basemap": {key: value for key, value in written.items() if value is not None}}}


def _add(flow, document) -> None:
    """A map of *document*, or one nobody has written when it is None, joins
    alice's dataflow, fed by the heights node."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"].append({"id": "photo", "type": AUTARK, "title": "Aerial photo",
                                      "content": "" if document is None else json.dumps(document)})
    spec["dataflow"]["edges"].append({"id": "heights-photo", "source": "heights", "target": "photo",
                                      "targetHandle": "in"})
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def _a_photo_comes_in(flow, client=None, *, zoom=17, times=1) -> None:
    """The heights node gives the one row of a photo of tiles, read at *zoom*,
    or that row *times* over: alice's result with a *client* to play it with,
    else the dataflow's saved output."""
    import pandas as pd

    name = _alices_result(client, flow) if client is not None else _saved(flow)
    flow.sandbox["frames"][name] = pd.DataFrame(
        {"dataset_id": ["discovered.the-county.photo"] * times, "ext": "tiles", "zoom": zoom, "path": None})


def _content_of(flow, node_id: str) -> str:
    from utk_curio.backend.app.collaboration import dataflow_docs

    nodes = dataflow_docs.live(flow.key, flow.pid)["dataflow"]["nodes"]
    return next(node for node in nodes if node["id"] == node_id).get("content") or ""


def _tiles(*ids) -> str:
    """*ids* as a line of the card names them."""
    return ", ".join(f'"{each}"' for each in ids)


def test_tiles_land_by_their_ids_as_the_agent_gave_them_and_nothing_is_read(
    client, flow, script, monkeypatch,
):
    from utk_curio.backend.app.projects import output_reads

    _add(flow, PHOTO)
    _alices_result(client, flow)
    reads = []
    monkeypatch.setattr(output_reads, "node_output", lambda *args, **kwargs: reads.append("node_output"))
    monkeypatch.setattr(output_reads, "sandbox_request", lambda *args, **kwargs: reads.append("sandbox_request"))

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE, THE_NEXT, A_TILE]}))

    assert reads == []
    assert {key: card[key] for key in ("nodeId", "view", "field", "count", "source", "summary")} == {
        "nodeId": "photo", "view": "*", "field": "tile_id", "count": 2, "source": None,
        "summary": _message("view-select.summary", count="2", view="Aerial photo")}
    assert card["lines"] == [
        _message("view-select.picked-tiles", count="2", s="s", zoom=17, values=_tiles(A_TILE, THE_NEXT)),
        _message("view-select.tags-stay", name="Alice")]
    assert _message("change.selection-written", view="Aerial photo", lines=" ".join(card["lines"])) in _said(script)
    entry = _held(flow, "photo")["*"]
    assert (entry["field"], entry["values"]) == ("tile_id", [A_TILE, THE_NEXT])
    assert "layer" not in entry and entry["changeId"] == card["changeId"]


def test_an_editors_agent_selects_tiles_as_the_owners_does_and_his_undo_takes_them_off(
    client, flow, script,
):
    """A map of rows only the browser holds takes no selection from bob's
    agent. A map's tiles are no such rows."""
    _add(flow, PHOTO)

    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "photo", "values": [A_TILE]}))

    assert (card["count"], card["source"]) == (1, None)
    assert card["lines"] == [_message("view-select.picked-tiles", count="1", s="", zoom=17, values=_tiles(A_TILE)),
                             _message("view-select.tags-stay", name="Bob")]
    entry = _held(flow, "photo")["*"]
    assert (entry["values"], entry["asker"]) == ([A_TILE], {"account": str(flow.bob.id), "name": "Bob"})

    assert _undo(client, flow, BOB_TOKEN, card["changeId"]).status_code == 200
    assert _held(flow, "photo") == {}


def test_clear_takes_an_agents_tiles_off_the_map(client, flow, script):
    _add(flow, PHOTO)
    _ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]})

    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "photo", "clear": True}))

    assert (card["field"], card["count"], _held(flow, "photo")) == ("tile_id", 0, {})


def test_with_a_tab_of_the_askers_open_the_card_says_nothing_of_the_tags(client, flow, script):
    from utk_curio.backend.app.collaboration import room_state

    _add(flow, PHOTO)
    room_state.add_user(room_state.room_for(flow.pid), "alices-tab",
                        {"user_id": flow.alice.id, "participant_id": "p-alice", "role": "owner"})
    try:
        card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}))
    finally:
        room_state.remove_user(room_state.room_for(flow.pid), "alices-tab")

    assert card["lines"] == [_message("view-select.picked-tiles", count="1", s="", zoom=17, values=_tiles(A_TILE))]


@pytest.mark.parametrize("ids, count", [
    ([COARSER], 16),
    ([FINER], 1),
    ([A_TILE, FINER], 1),
    ([COARSER, THE_NEXT, FINER], 16),
    ([COARSER, "17/33640/48716"], 17),
])
def test_an_id_of_another_zoom_counts_the_maps_own_tiles_each_once_and_is_kept_as_given(
    client, flow, script, ids, count,
):
    _add(flow, PHOTO)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": ids}))

    assert card["count"] == count
    assert card["lines"][0] == _message("view-select.picked-tiles", count=str(count), s="" if count == 1 else "s",
                                        zoom=17, values=_tiles(*ids))
    assert _held(flow, "photo")["*"]["values"] == ids


def test_more_tiles_than_a_selection_holds_are_refused_with_how_many_they_are(client, flow, script):
    _add(flow, PHOTO)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_REGION]}), script)

    assert _message("view-select.too-many-tiles", count="16,384", zoom=17, view="Aerial photo", most="10,000") in said
    assert _held(flow, "photo") == {}


def test_a_selection_holds_ten_thousand_tiles_and_not_one_more():
    from utk_curio.backend.app.agents.application.proposals import view_tiles

    # 624 tiles of zoom 15 hold 9,984 of zoom 17: with 16 of zoom 17 more, 10,000.
    ids = [f"15/{8408 + at % 100}/{12179 + at // 100}" for at in range(624)]
    ids += [f"17/{40_000 + at}/48716" for at in range(16)]
    tiles = view_tiles.TilePicks(17)

    assert view_tiles.picked(tiles, "Aerial photo", "values", ids).count == 10_000
    with pytest.raises(view_tiles.Refused) as refused:
        view_tiles.picked(tiles, "Aerial photo", "values", [*ids, "17/40016/48716"])
    assert str(refused.value) == _message("view-select.too-many-tiles", count="10,001", zoom=17, view="Aerial photo",
                                          most="10,000")


@pytest.mark.parametrize("zoom", [None, 25, 26, 16.5, "17"])
def test_a_map_that_does_not_say_the_zoom_of_its_tiles_has_none_counted(client, flow, script, zoom):
    """With no ``pickZoom``, or one this server's grid of tiles does not reach
    or that is no zoom, how many tiles the ids stand for is known to the
    browser alone: the ids land, up to 10,000 of them, and no word gives a
    number of tiles."""
    _add(flow, _photo(pickZoom=zoom))

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_REGION, A_TILE]}))

    assert "count" not in card and card["source"] is None
    assert card["summary"] == _message("view-select.summary-tiles", view="Aerial photo")
    assert card["lines"][0] == _message("view-select.picked-tiles-uncounted", view="Aerial photo",
                                        values=_tiles(A_REGION, A_TILE))
    assert _held(flow, "photo")["*"]["values"] == [A_REGION, A_TILE]

    said = _refused(_ask(client, flow, flow.token, script, {
        "nodeId": "photo", "values": [f"17/{column}/48716" for column in range(10_001)]}), script)
    assert _message("view-select.too-many", count="10,001", most="10,000") in said
    assert _held(flow, "photo")["*"]["values"] == [A_REGION, A_TILE]


def test_values_that_name_no_tile_are_refused_by_name_and_nothing_lands(client, flow, script):
    """A column past the last of its zoom, a number, a word and an id with a
    zero before its column are no tiles' ids, though another value is one."""
    _add(flow, PHOTO)

    said = _refused(_ask(client, flow, flow.token, script, {
        "nodeId": "photo", "values": [A_TILE, "17/200000/1", 19, "west", "17/033632/48716"]}), script)

    named = _message("view-select.and-more", values='"17/200000/1", 19, "west"', more="1")
    assert _message("view-select.no-such-tile", view="Aerial photo", values=named) in said
    assert _held(flow, "photo") == {}


@pytest.mark.parametrize("way", [{"where": {"column": "height_m", "op": ">", "value": 200}},
                                 {"top": {"column": "height_m", "n": 3}}])
def test_a_condition_is_refused_on_tiles_though_the_map_is_given_rows(client, flow, script, way):
    _add(flow, PHOTO)
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "photo", **way}), script)

    assert _message("view-select.tiles-by-id", view="Aerial photo") in said
    assert _held(flow, "photo") == {} and flow.sandbox["matches"] == []


def test_a_node_of_several_views_takes_the_tiles_in_the_map_named_and_rows_in_its_plot(
    client, flow, script,
):
    _add(flow, {"map": {"id": "aerial", **PHOTO["map"]},
                "plot": {"id": "heights", "dataRef": "input_0", "mark": "bar", "selectFields": ["building_id"]}})
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}), script)
    assert _message("view-select.which-view", node="Aerial photo", views="'aerial', 'heights'") in said

    of_tiles = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "view": "aerial", "values": [A_TILE]}))
    of_rows = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "view": "heights", "values": [3]}))

    assert [of_tiles[key] for key in ("view", "field", "count", "source")] == ["aerial", "tile_id", 1, None]
    assert of_tiles["summary"] == _message("view-select.summary", count="1", view="Aerial photo (aerial)")
    assert [of_rows[key] for key in ("view", "field", "count", "source")] == ["heights", "building_id", 1, "last"]
    assert {view: (entry["field"], entry["values"]) for view, entry in _held(flow, "photo").items()} == {
        "aerial": ("tile_id", [A_TILE]), "heights": ("building_id", [3])}


def test_the_rows_of_a_layer_over_the_photo_are_selected_when_the_call_names_the_layer(
    client, flow, script,
):
    """The photo is the node's second input, and buildings are drawn over it."""
    buildings = {"dataRef": "input_0", "title": "Buildings", "selectFields": ["building_id"]}
    over = _photo(source={"urlTemplate": "input_1", "attribution": ""})
    _add(flow, {"map": {**over["map"], "layerRefs": [buildings]}})
    _alices_result(client, flow)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}))
    assert (card["field"], card["count"]) == ("tile_id", 1) and "layer" not in _held(flow, "photo")["*"]

    card = _card(_ask(client, flow, flow.token, script, {
        "nodeId": "photo", "layer": "Buildings", "where": {"column": "height_m", "op": ">", "value": 200}}))
    entry = _held(flow, "photo")["*"]
    assert (card["field"], card["count"], card["source"]) == ("building_id", 21, "last")
    assert (entry["field"], entry["layer"], entry["values"]) == ("building_id", "input_0", list(range(10, 31)))


def test_a_map_whose_layer_takes_its_picks_selects_that_layers_rows(client, flow, script):
    buildings = {"dataRef": "input_0", "isPick": True, "selectFields": ["building_id"]}
    _add(flow, {"map": {**PHOTO["map"], "layerRefs": [buildings]}})
    _alices_result(client, flow)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [3, 4]}))
    assert (card["field"], card["count"], card["source"]) == ("building_id", 2, "last")

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}), script)
    assert _message("view-select.values-not-held", count="1", field="building_id", missing=_tiles(A_TILE),
                    source=_message("view-select.source-last")) in said
    assert _held(flow, "photo")["*"]["values"] == [3, 4]


def test_a_photo_that_lets_no_tile_be_selected_says_what_its_basemap_lacks(client, flow, script):
    _add(flow, _photo(isPick=None, pickZoom=None))

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}), script)

    refusal = _message("view-select.no-select-fields", view="Aerial photo")
    assert refusal in said and "isPick on its basemap" in refusal
    assert _held(flow, "photo") == {}


def test_a_read_of_what_is_selected_says_it_is_tiles_and_names_them(client, flow, script):
    """The map hands on the heights' rows, none of which a tile is: a read of
    the agents' selection there says so with its ids, and values with no
    column are found in none."""
    _add(flow, PHOTO)
    _alices_result(client, flow)
    _ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [COARSER, FINER]})

    selected = _read(client, flow, flow.token, script, {"nodeId": "photo", "selected": True})
    keyed = _read(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]})

    assert selected == ("error", _message("output-rows.tiles", view=repr("Aerial photo"), field="tile_id",
                                          values=_tiles(COARSER, FINER)))
    assert keyed == ("refused", _message("output-rows.values-column"))
    assert flow.sandbox["matches"] == []


def test_tiles_land_on_a_map_nobody_has_written_that_draws_a_photo(client, flow, script):
    """The map is as Curio starts one on a photo: people select its tiles, and
    its document is not in the dataflow. The ids land and are counted at the
    zoom the photo's row gives, in the saved output while nobody ran the node,
    then in the last result, and the map stays unwritten. A read of what is
    selected there names the tiles. The row of alice's saved output is read
    for her account, though bob asks."""
    _add(flow, None)
    _a_photo_comes_in(flow)
    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "photo", "values": [A_TILE]}))
    assert (card["count"], _held(flow, "photo")["*"]["asker"]["name"]) == (1, "Bob")
    assert [match["account"] for match in flow.sandbox["matches"]] == [str(flow.alice.id)]

    _a_photo_comes_in(flow, client)
    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [COARSER, FINER]}))

    assert [card[key] for key in ("view", "field", "count", "source")] == ["*", "tile_id", 16, None]
    assert card["lines"][0] == _message("view-select.picked-tiles", count="16", s="s", zoom=17,
                                        values=_tiles(COARSER, FINER))
    entry = _held(flow, "photo")["*"]
    assert (entry["field"], entry["values"]) == ("tile_id", [COARSER, FINER])
    assert _content_of(flow, "photo") == ""
    assert _read(client, flow, flow.token, script, {"nodeId": "photo", "selected": True}) == (
        "error", _message("output-rows.tiles", view=repr("Aerial photo"), field="tile_id",
                          values=_tiles(COARSER, FINER)))


def test_the_tiles_of_a_photo_that_gives_no_zoom_are_not_counted_on_a_map_nobody_has_written(
    client, flow, script,
):
    _add(flow, None)
    _a_photo_comes_in(flow, client, zoom=None)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "photo", "values": [A_TILE]}))

    assert "count" not in card
    assert card["lines"][0] == _message("view-select.picked-tiles-uncounted", view="Aerial photo",
                                        values=_tiles(A_TILE))


def test_a_map_nobody_has_written_is_refused_by_what_its_starter_lacks(client, flow, script):
    """The document Curio starts a map with has tiles to select only when it
    draws a photo. Before anything reaches the map nobody knows which one that
    is, and a table's names no column to select rows by. Nor does one of
    several rows, a photo's each: a photo is a table of one row."""
    _add(flow, None)
    call = {"nodeId": "photo", "values": [A_TILE]}

    assert _message("view-select.no-data", view="Aerial photo") in _refused(
        _ask(client, flow, flow.token, script, call), script)

    _alices_result(client, flow)
    assert _message("view-select.no-select-fields", view="Aerial photo") in _refused(
        _ask(client, flow, flow.token, script, call), script)

    _a_photo_comes_in(flow, client, times=2)
    assert _message("view-select.no-select-fields", view="Aerial photo") in _refused(
        _ask(client, flow, flow.token, script, call), script)
    assert _held(flow, "photo") == {}


def test_a_condition_is_refused_on_the_tiles_of_a_map_nobody_has_written(client, flow, script):
    _add(flow, None)
    _a_photo_comes_in(flow, client)

    said = _refused(_ask(client, flow, flow.token, script, {
        "nodeId": "photo", "where": {"column": "height_m", "op": ">", "value": 200}}), script)

    assert _message("view-select.tiles-by-id", view="Aerial photo") in said


def test_a_chart_nobody_has_written_is_refused_for_what_its_starter_lacks_not_as_unreadable(
    client, flow, script,
):
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    next(node for node in spec["dataflow"]["nodes"] if node["id"] == "chart")["content"] = ""
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [3]}), script)

    assert _message("view-select.no-point-selection", view="Building heights") in said


def test_what_an_agent_reads_of_selecting_tiles_is_what_the_call_does():
    """guard: the tool's description, the one a native call gets in its place,
    and the skill an agent is handed with a map name the key a map's tiles
    are selected by, the one way the call takes them, how many at most, and
    only ids that name a tile."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.application.proposals import view_tiles
    from utk_curio.backend.tests._support.prompt_files import prompt_text
    from utk_curio.common import tile_grid

    text = tools.tool_text("view.select")
    told = (text.description, text.native_description)
    skill = prompt_text("autark-views/SKILL.md")

    for tool in told:
        assert 'A map whose basemap has "isPick" selects its tiles' in tool and "values alone" in tool
        assert f"at most {view_tiles.MOST:,} tiles" in tool
    assert 'whose "basemap" has "isPick": true' in skill and "view.select takes tile ids alone, in values" in skill
    assert f"up to {view_tiles.MOST:,} tiles" in skill
    assert f"Their field is {view_tiles.FIELD}," in skill
    for words in (*told, skill):
        named = re.findall(r"\b\d+/\d+/\d+\b", words)
        assert named and [tile_grid.tile_of_id(each).z for each in named] == [17] * len(named)

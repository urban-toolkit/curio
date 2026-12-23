"""Web Mercator map tiles as arithmetic (``utk_curio/common/tile_grid.py``).

The boxes a tile is held to here were worked out apart from the module, with
decimals of 60 digits, from pi and the radius of EPSG:3857's sphere, 6378137 m:
half the side of its square is 20037508.342789243076588... m.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

from utk_curio.common import tile_grid
from utk_curio.common.tile_grid import Block, Tile, TileError, call_key, tile_at, tile_of_file, tile_of_id
from utk_curio.common.tile_grid import tiles_of_box, tiles_of_ids

#: Where Cook County's photo lies, as its manifest says.
COUNTY = (-88.2942, 41.4410, -87.4912, 42.1782)

#: Every tile of zoom 19: 4 to the 19th.
EVERY_TILE_AT_19 = 274_877_906_944

#: The tiles lists of ids stand for, which a map's selection is read by too
#: (``tilesAt`` in ``utils/references/tileSelections.ts``).
SELECTED = (Path(__file__).resolve().parents[2] / "frontend" / "urban-workflows" / "src" / "utils" / "references"
            / "tileSelections.cases.json")


@pytest.fixture
def made(monkeypatch) -> list[Tile]:
    """Each tile made from here on, in turn."""
    tiles: list[Tile] = []
    check = Tile.__post_init__

    def recorded(self) -> None:
        check(self)
        tiles.append(self)

    monkeypatch.setattr(Tile, "__post_init__", recorded)
    return tiles


# ---------------------------------------------------------------------------
# A tile, its two ids and its box
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("numbers, tile_id, file_id", [
    ((19, 134528, 194864), "19/134528/194864", "130020d80002f930"),
    ((17, 33535, 48749), "17/33535/48749", "1100082ff000be6d"),
    ((0, 0, 0), "0/0/0", "0000000000000000"),
    ((24, 16777215, 16777215), "24/16777215/16777215", "180ffffff0ffffff"),
])
def test_a_tile_has_two_ids_and_each_reads_back_as_the_tile(numbers, tile_id, file_id):
    tile = Tile(*numbers)

    assert (tile.tile_id, tile.file_id) == (tile_id, file_id)
    assert tile_of_id(tile_id) == tile_of_file(file_id) == tile


@pytest.mark.parametrize("text", [
    "", "19", "19/134528", "19/134528/194864/1", "/19/134528/194864", "19,134528,194864",
    " 19/134528/194864", "19/134528/194864\n", "19/ 134528/194864", "19/134528/194864.png",
    "019/134528/194864", "19/0134528/194864", "19/134528/00", "19/-1/0", "+19/1/1", "19/1.0/1", "19/1e3/1",
    "1_9/1/1", "\u0661\u0669/1/1", "130020d80002f930",
    "25/0/0", "19/524288/0", "19/0/524288", "0/1/0", "19/99999999/1",
    None, 19, 19.0, b"19/134528/194864", (19, 134528, 194864), ["19/134528/194864"],
])
def test_what_is_no_tile_id_is_refused_with_words_that_show_a_right_one(text):
    with pytest.raises(TileError) as caught:
        tile_of_id(text)

    assert "is not a map tile's id, which is its zoom/column/row, such as 19/134528/194864" in str(caught.value)


@pytest.mark.parametrize("text", [
    "", "130020d80002f93", "130020d80002f9300", "130020D80002F930", "130020d80002f930\n", " 130020d80002f93",
    "130020d80002f93g", "0x0020d80002f930", "13_020d80002f930", "19/134528/194864",
    # A zoom of 25, a column past zoom 19's last and a row past zoom 0's.
    "1900000000000000", "1300800000000000", "0000000000000001",
    None, 1, b"130020d80002f930",
])
def test_what_is_no_file_id_is_refused_with_words_that_show_a_right_one(text):
    with pytest.raises(TileError) as caught:
        tile_of_file(text)

    assert "is not a map tile's file id, which is 16 hex digits, such as 130020d80002f930" in str(caught.value)


def test_a_refused_id_says_what_its_zoom_holds():
    with pytest.raises(TileError, match="a column of zoom 19 is a whole number from 0 to 524287, not 524288$"):
        tile_of_id("19/524288/0")
    with pytest.raises(TileError, match="a row of zoom 0 is a whole number from 0 to 0, not 1$"):
        tile_of_file("0000000000000001")
    with pytest.raises(TileError, match="a zoom is a whole number from 0 to 24, not 25$"):
        tile_of_id("25/0/0")


@pytest.mark.parametrize("numbers", [
    (-1, 0, 0), (25, 0, 0), (19, -1, 0), (19, 524288, 0), (19, 0, -1), (19, 0, 524288), (1, 2, 0),
    (19.0, 1, 1), (19, 1.0, 1), (True, 0, 0), (1, True, 0), ("19", 1, 1), (None, 0, 0),
])
def test_a_tile_outside_the_grid_or_of_no_whole_numbers_is_never_made(numbers):
    with pytest.raises(TileError):
        Tile(*numbers)


def test_the_row_counted_from_the_south_is_the_same_tile_upside_down():
    assert Tile(19, 134528, 194864).tmsy == 329423
    assert (Tile(0, 0, 0).tmsy, Tile(1, 0, 0).tmsy, Tile(1, 0, 1).tmsy) == (0, 1, 0)


@pytest.mark.parametrize("tile, box", [
    ("0/0/0", (-20037508.342789243, -20037508.342789243, 20037508.342789243, 20037508.342789243)),
    ("2/1/1", (-10018754.171394622, 0, 0, 10018754.171394622)),
    ("3/5/2", (5009377.085697311, 5009377.085697311, 10018754.171394622, 10018754.171394622)),
    ("17/33632/48716", (-9754587.801641052, 5142377.514913517, -9754282.053527912, 5142683.263026658)),
    ("19/134528/194864", (-9754587.801641052, 5142606.825998373, -9754511.364612767, 5142683.263026658)),
])
def test_a_tiles_box_in_metres_is_the_one_worked_out_by_hand(tile, box):
    # Within 10 nanometres, the last digits a float holds of such a number.
    assert tile_of_id(tile).metres == pytest.approx(box, rel=0, abs=1e-8)


@pytest.mark.parametrize("tile, box", [
    ("0/0/0", (-180, -85.051128779807, 180, 85.051128779807)),
    ("1/0/0", (-180, 0, 0, 85.051128779807)),
    ("2/1/1", (-90, 0, 0, 66.513260443112)),
    ("3/5/2", (45, 40.979898069620, 90, 66.513260443112)),
    ("17/33632/48716", (-87.626953125, 41.875696393231, -87.624206542969, 41.877741451097)),
    ("19/134528/194864", (-87.626953125, 41.877230192765, -87.626266479492, 41.877741451097)),
])
def test_a_tiles_box_in_degrees_is_the_one_worked_out_by_hand(tile, box):
    assert tile_of_id(tile).degrees == pytest.approx(box, rel=0, abs=1e-11)


def test_two_neighbors_have_the_very_same_number_for_the_edge_they_share():
    for z, x, y in [(19, 134528, 194864), (20, 269056, 389728), (24, 5000001, 7000003)]:
        tile, east, south = Tile(z, x, y), Tile(z, x + 1, y), Tile(z, x, y + 1)

        assert (tile.metres[2], tile.metres[1]) == (east.metres[0], south.metres[3])
        assert (tile.degrees[2], tile.degrees[1]) == (east.degrees[0], south.degrees[3])


# ---------------------------------------------------------------------------
# The tiles of a box
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("zoom", [0, 1, 8, 19, 24])
def test_a_tiles_own_box_takes_that_tile_and_none_of_its_neighbors(zoom):
    """The edges a box in degrees shares with other tiles take none of them,
    at the poles' rows and at the last column too."""
    last = 2 ** zoom - 1
    for x in sorted({0, last // 3, last // 2, last}):
        for y in sorted({0, min(1, last), last // 3, last // 2, last}):
            tile = Tile(zoom, x, y)

            assert tiles_of_box(tile.degrees, zoom).blocks == (Block(x, y, x, y),)


def test_a_box_whose_edges_lie_on_tiles_edges_takes_the_tiles_inside_it():
    west, _, _, north = Tile(19, 134528, 194864).degrees
    _, south, east, _ = Tile(19, 134531, 194867).degrees

    inside = tiles_of_box((west, south, east, north), 19)

    assert (inside.blocks, inside.count) == ((Block(134528, 194864, 134531, 194867),), 16)
    # A millimetre more on each side takes the tiles around it too.
    more = 1e-8
    around = tiles_of_box((west - more, south - more, east + more, north + more), 19)
    assert (around.blocks, around.count) == ((Block(134527, 194863, 134532, 194868),), 36)


def test_a_box_takes_every_tile_it_touches():
    """A box in the Loop, 83 m by 89 m, whose corners lie inside tiles."""
    loop = (-87.6305, 41.8835, -87.6295, 41.8843)

    assert tiles_of_box(loop, 19).blocks == (Block(134522, 194851, 134524, 194852),)
    assert tiles_of_box(loop, 17).blocks == (Block(33630, 48712, 33631, 48713),)


@pytest.mark.parametrize("place, corner", [
    ((-87.6305, 41.8843), (134522, 194851)),
    # On the corner four tiles share: the one to the east and to the south.
    ((-87.626953125, Tile(19, 134528, 194864).degrees[3]), (134528, 194864)),
    ((-180, 90), (0, 0)),
    ((180, -90), (524287, 524287)),
    ((180, 85.0511287798066), (524287, 0)),
])
def test_a_box_as_small_as_one_place_takes_one_tile(place, corner):
    tiles = tiles_of_box((*place, *place), 19)

    assert (tiles.blocks, tiles.count) == ((Block(*corner, *corner),), 1)
    assert tile_at(*place, 19) == Tile(19, *corner)


def test_a_box_past_the_end_of_the_map_takes_its_last_row():
    assert tiles_of_box((10, 86, 11, 89), 3).blocks == (Block(4, 0, 4, 0),)
    assert tiles_of_box((10, -89, 11, -86), 3).blocks == (Block(4, 7, 4, 7),)


@pytest.mark.parametrize("box", [
    None, "box", 5, {}, (), (1, 2, 3), (1, 2, 3, 4, 5), ("-88", "41", "-87", "42"), (True, 0, 1, 1),
    (-87, 41, -88, 42), (-88, 42, -87, 41), (-181, 0, 0, 1), (0, 0, 181, 1), (0, -91, 1, 0), (0, 0, 1, 91),
    (float("nan"), 0, 1, 1), (0, 0, 1, float("nan")), (float("-inf"), 0, 1, 1), (0, 0, 10 ** 400, 1),
])
def test_what_is_no_box_is_refused_with_words_that_show_a_right_one(box):
    with pytest.raises(TileError) as caught:
        tiles_of_box(box, 19)

    assert str(caught.value).startswith(
        "a box is its west, south, east and north in degrees, such as (-87.64, 41.87, -87.62, 41.88), not "
    )


@pytest.mark.parametrize("zoom", [-1, 25, 19.5, "19", True, None, float("nan"), float("inf")])
def test_a_zoom_that_is_no_whole_number_from_0_to_24_is_refused(zoom):
    for ask in (lambda: tiles_of_box(COUNTY, zoom), lambda: tiles_of_ids(["0/0/0"], zoom)):
        with pytest.raises(TileError, match="^a zoom is a whole number from 0 to 24, not "):
            ask()


def test_a_zoom_written_as_19_0_is_19():
    assert tiles_of_box(COUNTY, 19.0) == tiles_of_box(COUNTY, 19)
    assert tiles_of_ids(["17/33632/48716"], 19.0) == tiles_of_ids(["17/33632/48716"], 19)


# ---------------------------------------------------------------------------
# The tiles of a list of ids
# ---------------------------------------------------------------------------


def test_a_coarser_id_stands_for_every_tile_it_holds():
    tiles = tiles_of_ids(["17/33632/48716"], 19)

    assert (tiles.zoom, tiles.blocks, tiles.count) == (19, (Block(134528, 194864, 134531, 194867),), 16)


def test_a_finer_id_stands_for_the_tile_that_holds_it():
    """Four tiles of zoom 20 in one of zoom 19, and one of zoom 21 beside it."""
    finer = ["20/269056/389728", "20/269057/389728", "20/269056/389729", "20/269057/389729", "21/538116/779456"]

    assert tiles_of_ids(finer, 19).listed(9) == [Tile(19, 134528, 194864), Tile(19, 134529, 194864)]


def test_ids_of_mixed_zooms_are_added_up_and_one_inside_another_counts_once():
    """A window of 16, an id inside it, one named twice, a finer one inside
    that, and a tile of its own outside the window."""
    named = [
        "19/134529/194865", "17/33632/48716", "19/134540/194864", "19/134540/194864", "20/269080/389728",
        "18/67265/97433",
    ]

    tiles = tiles_of_ids(named, 19)

    assert tiles.count == 17
    assert tiles.blocks == (Block(134528, 194864, 134531, 194867), Block(134540, 194864, 134540, 194864))
    assert tiles_of_ids(list(reversed(named)), 19) == tiles_of_ids(tuple(named), 19) == tiles


@pytest.mark.parametrize("case", [
    pytest.param(case, id=case["name"]) for case in json.loads(SELECTED.read_text(encoding="utf-8"))["cases"]
])
def test_a_node_reads_the_tiles_a_map_selects_by_the_same_ids(case):
    """``src/tests/utils/tileSelections.test.ts`` runs the same cases through the map's own reading."""
    tiles = tiles_of_ids(case["ids"], case["zoom"])

    assert tiles.count == case["count"]
    if case["tiles"] is not None:
        assert [tile.tile_id for tile in tiles.listed(case["count"])] == case["tiles"]


def test_no_id_stands_for_no_tile():
    assert (tiles_of_ids([], 19).count, tiles_of_ids([], 19).listed(0)) == (0, [])


@pytest.mark.parametrize("ids", ["19/134528/194864", None, 19, {"19/134528/194864"}])
def test_ids_that_are_no_list_are_refused_with_words_that_show_one(ids):
    with pytest.raises(TileError) as caught:
        tiles_of_ids(ids, 19)

    assert str(caught.value).startswith('tiles are a list of ids, such as ["19/134528/194864"], not ')


def test_one_wrong_id_in_a_list_is_refused_by_name():
    with pytest.raises(TileError, match="^'19/134528' is not a map tile's id, "):
        tiles_of_ids(["19/134528/194864", "19/134528"], 19)


# ---------------------------------------------------------------------------
# Counted before anything is listed
# ---------------------------------------------------------------------------


def test_the_whole_world_is_counted_at_zoom_19_with_no_tile_listed(made):
    """Millions of millions of tiles are never made to be counted, nor to be
    told which of them are on a photo, nor to be refused."""
    by_id, by_box = tiles_of_ids(["0/0/0"], 19), tiles_of_box((-180, -90, 180, 90), 19)

    assert (by_id.count, by_box.count) == (EVERY_TILE_AT_19, EVERY_TILE_AT_19)
    assert (by_id.on(COUNTY).count, by_box.on(COUNTY).count) == (1_687_140, 1_687_140)
    with pytest.raises(TileError, match="^274,877,906,944 tiles are more than the 2,000 that may be listed$"):
        by_id.listed(2_000)
    # The one tile made is the one the id names.
    assert [tile.tile_id for tile in made] == ["0/0/0"]


def test_a_list_is_never_longer_than_it_was_told_it_may_be(made):
    window = tiles_of_box(Tile(17, 33632, 48716).degrees, 19)
    made.clear()

    with pytest.raises(TileError, match="^16 tiles are more than the 15 that may be listed$"):
        window.listed(15)

    assert made == []
    assert len(window.listed(16)) == 16


def test_tiles_are_listed_row_by_row_and_each_row_by_column():
    """Two blocks side by side share their rows, whatever order they were
    named in."""
    tiles = tiles_of_ids(["19/134533/194864", "18/67265/97432", "19/134528/194865", "19/134532/194865"], 19)

    assert [tile.tile_id for tile in tiles.listed(100)] == [
        "19/134530/194864", "19/134531/194864", "19/134533/194864",
        "19/134528/194865", "19/134530/194865", "19/134531/194865", "19/134532/194865",
    ]


# ---------------------------------------------------------------------------
# On the photo
# ---------------------------------------------------------------------------


def test_the_tiles_that_meet_the_photo_are_told_from_those_that_do_not():
    """The photo ends in column 134725 of zoom 19: two of the three tiles
    named, and the first two of the window's four columns, are on it."""
    named = ["19/134724/194990", "19/134725/194990", "19/134726/194990", "17/33681/48750"]

    tiles = tiles_of_ids(named, 19)
    on = tiles.on(COUNTY)

    assert (tiles.count, on.count) == (19, 10)
    assert [tile.tile_id for tile in on.listed(10)] == [
        f"19/{x}/{y}" for y in (194990, 195000, 195001, 195002, 195003) for x in (134724, 134725)
    ]
    # A photo none of them is on leaves none, and what was named keeps its count.
    assert (tiles.on((10, 10, 11, 11)).count, tiles.count) == (0, 19)


def test_a_tile_that_only_shares_an_edge_with_the_photo_does_not_meet_it():
    tile = Tile(19, 134528, 194864)
    around = tiles_of_ids([f"19/{x}/{y}" for x in (134527, 134528, 134529) for y in (194863, 194864, 194865)], 19)

    assert around.on(tile.degrees).listed(9) == [tile]
    assert [each for each in around.listed(9) if each.meets(tile.degrees)] == [tile]


def test_a_tile_meets_a_box_that_lies_inside_it_and_one_that_it_lies_in():
    inside = (-87.6266, 41.8774, -87.6265, 41.8775)

    assert Tile(19, 134528, 194864).meets(inside) and Tile(8, 65, 95).meets(inside)
    assert Tile(19, 134528, 194864).meets(COUNTY)
    assert not Tile(19, 134529, 194864).meets(inside) and not Tile(8, 66, 95).meets(COUNTY)


# ---------------------------------------------------------------------------
# One key for one call
# ---------------------------------------------------------------------------


def test_a_call_has_one_key_however_its_lists_and_whole_numbers_are_written():
    key = call_key(["19/134528/194864"], None, 19, 768)

    assert key == call_key(("19/134528/194864",), None, 19.0, 768.0)
    assert key == call_key(tiles=["19/134528/194864"], zoom=19, most=16 * 48)
    assert call_key(bounds=(-88, 41.5, -87.0, 42)) == call_key(bounds=[-88.0, 41.5, -87, 42.0])
    assert call_key() == call_key(None, None, None, None)
    assert len(key) == 64 and set(key) <= set("0123456789abcdef")


def test_two_calls_that_ask_for_something_else_have_two_keys():
    calls = [
        call_key(), call_key(tiles=[]), call_key(tiles=["19/134528/194864"]), call_key(tiles="19/134528/194864"),
        call_key(tiles=["19/134528/194865"]), call_key(tiles=["19/134528/194864", "19/134528/194865"]),
        call_key(tiles=["19/134528/194865", "19/134528/194864"]), call_key(bounds=[]),
        call_key(bounds=(-88, 41, -87, 42)), call_key(bounds=(-88, 41, -87, 42.5)), call_key(zoom=19),
        call_key(zoom="19"), call_key(zoom=19.5), call_key(zoom=1), call_key(zoom=True), call_key(most=19),
        call_key(zoom=19, most=768),
    ]

    assert len(set(calls)) == len(calls)


def test_a_value_only_code_can_work_out_has_no_key_a_list_or_a_number_has():
    """An array, a set or a mapping in a call is answered with a key, never
    with an error, and it is no key that a list, a number or a text gives."""
    import numpy as np

    worked_out = [np.array(["19/134528/194864"]), {"19/134528/194864"}, {"kind": "ndarray"}, np.int64(19), object()]
    literal = [["19/134528/194864"], ["kind", "ndarray"], ["ndarray"], "ndarray", 19, "19", None, []]

    keys = {call_key(tiles=value) for value in worked_out} | {call_key(zoom=value) for value in worked_out}
    assert not keys & ({call_key(tiles=value) for value in literal} | {call_key(zoom=value) for value in literal})


def test_the_module_reads_nothing_but_the_standard_library():
    """The sandbox reads it as the backend does, so it brings nothing along."""
    tree = ast.parse(Path(tile_grid.__file__).read_text(encoding="utf-8"))
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in ([node.module or "."] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names])
    }

    assert imported and imported <= set(sys.stdlib_module_names) | {"__future__"}

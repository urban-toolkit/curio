"""Which tiles the calls of ``curio_load_tiles`` in a node's code come to
(``execution/tile_asks.py``), and what the node says when it cannot have them,
word for word (``execution/tile_words.py``).

Each is asked of two photos that share no number, so that a zoom, a limit, a
place or an id written into the code instead of read from the photo shows."""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.discovery.application import tile_rules
from utk_curio.backend.app.discovery.application.tile_rules import Why
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.domain.request_form import TileSpec
from utk_curio.backend.app.execution import tile_words
from utk_curio.backend.app.execution.tile_asks import Asked, Refused, tiles_for
from utk_curio.backend.app.execution.tile_calls import calls_in
from utk_curio.backend.app.execution.tile_words import Count, Photo
from utk_curio.backend.tests._support.tile_sources import COUNTY, HARBOR
from utk_curio.common import tile_grid
from utk_curio.common.tile_grid import call_key

#: How the tests name the two photos (:func:`photos`).
county, harbor = "county", "harbor"

#: A tile of each photo, and the id that holds it with 15 of its neighbors.
ONE = {county: "19/134528/194864", harbor: "15/30148/19663"}
SIXTEEN = {county: "17/33632/48716", harbor: "13/7537/4915"}


@pytest.fixture()
def photos(tmp_path) -> dict[str, Photo]:
    """The two photos as a run reads them, each from its source's manifest."""
    found = {}
    for name, manifest in ((county, COUNTY), (harbor, HARBOR)):
        folder = tmp_path / f"{manifest['id']}@1"
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        found[name] = Photo.of(load_source_manifest(folder), "photo")
    return found


def asked(photo: Photo, code: str, dataset: str = "a.photo") -> list[Asked]:
    """The calls of *code*, each about *photo*."""
    return [Asked(dataset, photo, call) for call in calls_in(code)]


def refused(calls: list[Asked]) -> str:
    """What the node says of *calls*, which come to no tile: something other
    code would put right, unless it is that no tile is selected."""
    with pytest.raises(Refused) as caught:
        tiles_for(calls)
    said = str(caught.value)
    assert caught.value.in_code is (said != tile_words.NONE_SELECTED)
    return said


def only(calls: list[Asked]) -> list:
    """The tiles of the one call among *calls*."""
    ((tiles,),) = [found.values() for found in tiles_for(calls).values()]
    return tiles


def ids(tiles) -> list[str]:
    return [tile.tile_id for tile in tiles]


# ---- The tiles a call comes to ----


@pytest.mark.parametrize("name", [county, harbor])
def test_a_calls_tiles_are_listed_by_its_dataset_and_its_key(photos, name):
    code = f'rows = curio_load_tiles(input_0, tiles=["{SIXTEEN[name]}", "{ONE[name]}"], most=20)'

    listed = tiles_for(asked(photos[name], code, "the.dataset"))

    zoom, column, row = (int(part) for part in SIXTEEN[name].split("/"))
    assert {dataset: {key: ids(tiles) for key, tiles in calls.items()} for dataset, calls in listed.items()} == {
        "the.dataset": {
            call_key(tiles=(SIXTEEN[name], ONE[name]), most=20): [
                f"{zoom + 2}/{x}/{y}" for y in range(row * 4, row * 4 + 4) for x in range(column * 4, column * 4 + 4)
            ],
        },
    }


@pytest.mark.parametrize("name, box, tiles", [
    (county, (-87.62678, 41.87736, -87.62575, 41.87761), ["19/134528/194864", "19/134529/194864"]),
    (harbor, (151.21857, -33.86814, 151.23505, -33.86357), ["15/30148/19663", "15/30149/19663"]),
])
def test_a_boxs_tiles_are_those_it_touches_at_the_photos_own_zoom(photos, name, box, tiles):
    assert ids(only(asked(photos[name], f"curio_load_tiles(input_0, bounds={box})"))) == tiles


@pytest.mark.parametrize("name, zoom, tiles", [
    (county, 18, ["18/67264/97432"]),
    (county, 20, ["20/269056/389728", "20/269057/389728", "20/269056/389729", "20/269057/389729"]),
    (harbor, 14, ["14/15074/9831"]),
    (harbor, 16, ["16/60296/39326", "16/60297/39326", "16/60296/39327", "16/60297/39327"]),
])
def test_the_zoom_the_code_asks_for_wins_over_the_photos_own(photos, name, zoom, tiles):
    listed = only(asked(photos[name], f'curio_load_tiles(input_0, tiles=["{ONE[name]}"], zoom={zoom})'))

    assert ids(listed) == tiles


@pytest.mark.parametrize("name, west, north", [(county, -88.2942, 42.1782), (harbor, 151.1, -33.78)])
def test_the_tiles_off_the_photo_are_left_out(photos, name, west, north):
    """A box across the photo's northwest corner: of its tiles only those that
    touch the photo are asked for."""
    photo = photos[name]
    side = 360 / 2 ** photo.tile.zoom
    box = (west - 3 * side, north - side / 4, west + side / 4, north + 3 * side)

    listed = only(asked(photo, f"curio_load_tiles(input_0, bounds={box})"))

    named = tile_grid.tiles_of_box(box, photo.tile.zoom)
    assert listed == [tile for tile in named.listed(100) if tile.meets(photo.tile.bounds)]
    assert 0 < len(listed) < named.count


# ---- What is wrong with a call ----


def not_read(argument: str, kind: str) -> dict[str, str]:
    """What the node says of an argument that was not read, which must be
    *kind*: the same for each photo."""
    return dict.fromkeys((county, harbor), (
        f"{argument} must be {kind} in the code, or a name given one on a line above. Curio reads it before the node "
        "runs, so it cannot be worked out by the code."
    ))


#: What the code gives ``curio_load_tiles`` beside the photo, and what the node
#: then says, for each photo.
OF_ONE_CALL = {
    "no tile named": ("", dict.fromkeys(
        (county, harbor),
        "No tile is named yet. Select tiles on a map of this photo, press Add selection in this node's Widgets tab, "
        "and put its tag after tiles=.",
    )),
    "no tile selected": ("tiles=[]", dict.fromkeys(
        (county, harbor), "No tile is selected. Double-click tiles on the map, then run this node again.",
    )),
    "both ways": ("tiles=['0/0/0'], bounds=(-180, -85, 180, 85)", dict.fromkeys(
        (county, harbor), "Give curio_load_tiles either tiles or bounds, not both.",
    )),
    "a list the code works out": ("tiles=sorted(['0/0/0'])", not_read("tiles", "a list")),
    "a box the code works out": ("bounds=table.total_bounds", not_read("bounds", "a box")),
    "a zoom the code works out": ("zoom=10 + 9", not_read("zoom", "a whole number")),
    "a limit the code works out": ("most=len(rows)", not_read("most", "a whole number")),
    "arguments in a dict": ("**options", not_read("tiles", "a list")),
    "one id, in no list": ("tiles='12/0/0'", not_read("tiles", "a list")),
    "a zoom that is a text": ("tiles=['0/0/0'], zoom='12'", not_read("zoom", "a whole number")),
    "a zoom between two": ("tiles=['0/0/0'], zoom=12.5", not_read("zoom", "a whole number")),
    "a zoom the photo has not": ("tiles=['0/0/0'], zoom=21", {
        county: "Cook County Aerial Imagery 2025 has tiles of zooms 8 to 20, and this node's code asks for zoom 21. "
                "Write a zoom it has in curio_load_tiles, or, if the node needs zoom 21, use a photo that has it.",
        harbor: "Harbor Photos 1998 has tiles of zooms 5 to 16, and this node's code asks for zoom 21. "
                "Write a zoom it has in curio_load_tiles, or, if the node needs zoom 21, use a photo that has it.",
    }),
    "a zoom coarser than the photo has": ("tiles=['0/0/0'], zoom=4", {
        county: "Cook County Aerial Imagery 2025 has tiles of zooms 8 to 20, and this node's code asks for zoom 4. "
                "Write a zoom it has in curio_load_tiles, or, if the node needs zoom 4, use a photo that has it.",
        harbor: "Harbor Photos 1998 has tiles of zooms 5 to 16, and this node's code asks for zoom 4. "
                "Write a zoom it has in curio_load_tiles, or, if the node needs zoom 4, use a photo that has it.",
    }),
    "a limit of none": ("tiles=['0/0/0'], zoom=8, most=0", dict.fromkeys(
        (county, harbor),
        "The selection holds 65,536 tiles, and this node takes at most 0 (most in its code). Select fewer, or raise "
        "that limit. Nothing was downloaded.",
    )),
    "a text that is no id": ("tiles=['0/0/0', '12/7']", {
        county: "In curio_load_tiles, '12/7' is not a map tile's id, which is its zoom/column/row, such as "
                "19/134140/194997.",
        harbor: "In curio_load_tiles, '12/7' is not a map tile's id, which is its zoom/column/row, such as "
                "15/30148/19663.",
    }),
    "a column past the last of its zoom": ("tiles=['3/8/0']", {
        county: "In curio_load_tiles, '3/8/0' is not a map tile's id, which is its zoom/column/row, such as "
                "19/134140/194997: a column of zoom 3 is a whole number from 0 to 7, not 8.",
        harbor: "In curio_load_tiles, '3/8/0' is not a map tile's id, which is its zoom/column/row, such as "
                "15/30148/19663: a column of zoom 3 is a whole number from 0 to 7, not 8.",
    }),
    "a box with its sides out of order": ("bounds=(20, 10, -20, -10)", {
        county: "In curio_load_tiles, a box is its west, south, east and north in degrees, such as "
                "(-87.8934, 41.8092, -87.8927, 41.8097), not (20, 10, -20, -10).",
        harbor: "In curio_load_tiles, a box is its west, south, east and north in degrees, such as "
                "(151.2158, -33.8704, 151.2268, -33.8613), not (20, 10, -20, -10).",
    }),
    "a box past the end of the world": ("bounds=(-181, 10, 20, 30)", {
        county: "In curio_load_tiles, a box is its west, south, east and north in degrees, such as "
                "(-87.8934, 41.8092, -87.8927, 41.8097), not (-181, 10, 20, 30).",
        harbor: "In curio_load_tiles, a box is its west, south, east and north in degrees, such as "
                "(151.2158, -33.8704, 151.2268, -33.8613), not (-181, 10, 20, 30).",
    }),
    "a list past the code's own limit": ("tiles=['0/0/0'], zoom=8, most=768", {
        county: "The selection holds 65,536 tiles, and this node takes at most 768 (most in its code). Select "
                "fewer, or raise that limit. Nothing was downloaded.",
        harbor: "The selection holds 65,536 tiles, and this node takes at most 768 (most in its code). Select "
                "fewer, or raise that limit. Nothing was downloaded.",
    }),
    "a box past the code's own limit": ("bounds=(-180, -85, 180, 85), zoom=8, most=768", {
        county: "The box holds 65,536 tiles, and this node takes at most 768 (most in its code). Select fewer, or "
                "raise that limit. Nothing was downloaded.",
        harbor: "The box holds 65,536 tiles, and this node takes at most 768 (most in its code). Select fewer, or "
                "raise that limit. Nothing was downloaded.",
    }),
    "a list past the source's limit": ("tiles=['0/0/0'], zoom=8", {
        county: "The selection holds 65,536 tiles, and Cook County Aerial Imagery 2025 gives at most 2,000 in a run. "
                "Select fewer. Nothing was downloaded.",
        harbor: "The selection holds 65,536 tiles, and Harbor Photos 1998 gives at most 40 in a run. "
                "Select fewer. Nothing was downloaded.",
    }),
    "a box past the source's limit": ("bounds=(-180, -85, 180, 85), zoom=8", {
        county: "The box holds 65,536 tiles, and Cook County Aerial Imagery 2025 gives at most 2,000 in a run. "
                "Select fewer. Nothing was downloaded.",
        harbor: "The box holds 65,536 tiles, and Harbor Photos 1998 gives at most 40 in a run. "
                "Select fewer. Nothing was downloaded.",
    }),
    "tiles off the photo": ("tiles=['14/0/0'], zoom=16", {
        county: "None of the 16 selected tiles is on the photo, which covers 41.4410 to 42.1782 north and 88.2942 to "
                "87.4912 west. Select tiles on it.",
        harbor: "None of the 16 selected tiles is on the photo, which covers 33.9500 to 33.7800 south and 151.1000 to "
                "151.3400 east. Select tiles on it.",
    }),
    "one tile off the photo": ("tiles=['16/0/0'], zoom=16", {
        county: "The selected tile is not on the photo, which covers 41.4410 to 42.1782 north and 88.2942 to 87.4912 "
                "west. Select tiles on it.",
        harbor: "The selected tile is not on the photo, which covers 33.9500 to 33.7800 south and 151.1000 to 151.3400 "
                "east. Select tiles on it.",
    }),
}


@pytest.mark.parametrize("what, name", [(what, name) for what, (_given, said) in OF_ONE_CALL.items() for name in said])
def test_what_is_wrong_with_a_call_is_said_with_the_photos_own_numbers(photos, what, name):
    given, said = OF_ONE_CALL[what]

    assert refused(asked(photos[name], f"rows = curio_load_tiles(input_0, {given})")) == said[name]


@pytest.mark.parametrize("given, what", [
    ("tiles=None", "no tile named"),
    ("bounds=None", "no tile named"),
    ("bounds=()", "no tile named"),
    ("tiles=[]", "no tile selected"),
    ("tiles=[], most=3", "no tile selected"),
])
def test_a_list_with_no_tile_in_it_is_told_apart_from_no_list(photos, given, what):
    """A selection tag writes an empty list while no tile is selected."""
    said = refused(asked(photos[county], f"curio_load_tiles(input_0, {given})"))

    assert said == OF_ONE_CALL[what][1][county]


def test_a_zoom_the_photo_has_not_is_told_before_a_tile_is_asked_for(photos):
    """A node made for another zoom, on a photo it can never read: naming a
    tile first would only lead to this."""
    assert "asks for zoom 19" in refused(asked(photos[harbor], "curio_load_tiles(input_0, tiles=None, zoom=19)"))


@pytest.mark.parametrize("name", [county, harbor])
def test_the_example_a_message_shows_works_in_the_code(photos, name):
    """What it shows is an id of the photo it is about."""
    said = refused(asked(photos[name], "curio_load_tiles(input_0, tiles=['a'])"))
    example = re.search(r"such as ([0-9/]+)", said)[1]

    assert only(asked(photos[name], f"curio_load_tiles(input_0, tiles=['{example}'])")) == [photos[name].middle]


@pytest.mark.parametrize("name", [county, harbor])
def test_the_box_a_message_shows_is_a_small_one_on_its_photo(photos, name):
    said = refused(asked(photos[name], "curio_load_tiles(input_0, bounds=(1, 2))"))
    box = re.search(r"such as (\(.*?\))", said)[1]

    assert photos[name].middle in only(asked(photos[name], f"curio_load_tiles(input_0, bounds={box}, most=4)"))


# ---- How many tiles a run takes ----


@pytest.mark.parametrize("first, second, count", [
    # Two lists, two boxes, and one of each: together they are "the code".
    ("tiles=['14/4204/6089']", "tiles=['14/4205/6089']", "2,048"),
    ("bounds=(-87.62, 41.87, -87.59, 41.885)", "bounds=(-87.65, 41.87, -87.62, 41.885)", "2,759"),
    ("tiles=['14/4204/6089']", "bounds=(-87.65, 41.87, -87.62, 41.885)", "2,419"),
])
def test_all_the_calls_about_a_sources_photos_keep_to_its_limit_together(photos, first, second, count):
    each = [asked(photos[county], f"curio_load_tiles(input_0, {given})") for given in (first, second)]
    for calls in each:
        assert tiles_for(calls)

    assert refused(each[0] + each[1]) == (
        f"The code names {count} tiles, and Cook County Aerial Imagery 2025 gives at most 2,000 in a run. "
        "Select fewer. Nothing was downloaded."
    )


def test_the_calls_of_a_run_keep_to_its_limit_over_all_sources(photos):
    """Two sources, each within its own limit."""
    of_a_source = [
        asked(Photo(source, "photo", photos[county].name, photos[county].tile, 2_000, photos[county].digest),
              "curio_load_tiles(input_0, tiles=['14/4204/6089'])", f"dataset.{source}")
        for source in ("one", "two")
    ]
    assert tiles_for(of_a_source[0]) and tiles_for(of_a_source[1])

    assert refused(of_a_source[0] + of_a_source[1]) == (
        "The code names 2,048 tiles, and Cook County Aerial Imagery 2025 gives at most 2,000 in a run. Select fewer. "
        "Nothing was downloaded."
    )


def test_the_calls_of_a_run_keep_to_the_smallest_limit_of_their_photos(photos):
    of_the_county = asked(photos[county], f"curio_load_tiles(input_0, tiles=['{SIXTEEN[county]}'])", "one")
    of_the_harbor = asked(photos[harbor], f"curio_load_tiles(input_0, tiles=['{SIXTEEN[harbor]}', '13/7538/4915'])")
    assert tiles_for(of_the_county) and tiles_for(of_the_harbor)

    for calls in (of_the_county + of_the_harbor, of_the_harbor + of_the_county):
        assert refused(calls) == (
            "The code names 48 tiles, and Harbor Photos 1998 gives at most 40 in a run. Select fewer. Nothing was "
            "downloaded."
        )


def test_a_call_written_twice_counts_once(photos):
    once = "curio_load_tiles(input_0, tiles=['14/4204/6089'])"

    assert len(only(asked(photos[county], f"a = {once}\nb = {once}"))) == 1024


def test_the_same_call_about_two_datasets_counts_for_each(photos):
    """A run's request holds the tiles of each dataset for itself, so a photo
    that is in the Data Catalog twice counts twice."""
    code = "curio_load_tiles(input_0, tiles=['14/4204/6089'])"

    said = refused(asked(photos[county], code, "first") + asked(photos[county], code, "second"))

    assert said.startswith("The code names 2,048 tiles, and Cook County Aerial Imagery 2025 gives at most 2,000")


@pytest.mark.parametrize("name", [county, harbor])
@pytest.mark.parametrize("given", ["tiles=['0/0/0']", "bounds=(-180, -90, 180, 90)", "tiles=['0/0/0'], most=1"])
def test_the_whole_world_is_counted_with_none_of_it_listed(photos, monkeypatch, name, given):
    made = []
    monkeypatch.setattr(tile_grid.Tiles, "listed", lambda *_args: made.append("a list"))

    assert "Nothing was downloaded." in refused(asked(photos[name], f"curio_load_tiles(input_0, {given})"))

    assert made == []


def test_the_last_call_past_its_limit_keeps_the_first_from_being_listed(photos, monkeypatch):
    made = []
    monkeypatch.setattr(tile_grid.Tiles, "listed", lambda *_args: made.append("a list"))
    code = f"curio_load_tiles(input_0, tiles=['{ONE[county]}'])\ncurio_load_tiles(input_0, tiles=['0/0/0'], most=5)"

    refused(asked(photos[county], code))

    assert made == []


# ---- What came of the downloads ----


@pytest.mark.parametrize("why, count, said", [
    (
        Why(tile_rules.DAY, minutes=27, needed=768, left=400, per_day=20_000), Count(768, 0),
        "This run needs 768 tiles that are not here yet, and you can download 400 more of {name} for now, of 20,000 a "
        "day. Select fewer tiles, or run this node again in 27 minutes. Nothing was downloaded.",
    ),
    (
        Why(tile_rules.DAY, minutes=1, needed=1, left=0, per_day=100), Count(3, 2),
        "This run needs 1 tile that is not here yet, and you can download 0 more of {name} for now, of 100 a day. "
        "Select fewer tiles, or run this node again in 1 minute. Nothing was downloaded.",
    ),
    (
        Why(tile_rules.DAY, needed=1_500, left=1_000, per_day=1_000), Count(1_500, 0),
        "This run needs 1,500 tiles that are not here yet, and you can download 1,000 more of {name} for now, of 1,000 "
        "a day. Select fewer tiles. Nothing was downloaded.",
    ),
    (
        Why(tile_rules.DOWN, words="503 Service Unavailable", minutes=2), Count(65, 42),
        "{name} did not give every tile: 42 of 65 are here, 23 are missing (503 Service Unavailable). Run this node "
        "again in 2 minutes to ask only for the missing ones.",
    ),
    (
        Why(tile_rules.ASKED, words="429 Too Many Requests", minutes=1), Count(2, 1),
        "{name} did not give every tile: 1 of 2 is here, 1 is missing (429 Too Many Requests). Run this node again in "
        "1 minute to ask only for the missing one.",
    ),
    (
        Why(tile_rules.MISSING, words="no answer"), Count(1_065, 0),
        "{name} did not give every tile: 0 of 1,065 are here, 1,065 are missing (no answer). Run this node again to "
        "ask only for the missing ones.",
    ),
    (
        Why(tile_rules.SILENT), Count(65, 42),
        "{name} did not give every tile: 42 of 65 are here, 23 are missing (no tile came in 2 minutes). Run this node "
        "again to ask only for the missing ones.",
    ),
    (
        Why(tile_rules.DISK, words="No space left on device"), Count(65, 42),
        "Curio could not save a tile (No space left on device), so the run stopped at 42 of 65. The tiles already here "
        "stay. Run this node again once there is room.",
    ),
    (Why(tile_rules.LEFT), Count(65, 42), "Curio could not ask for this photo's tiles now. Run this node again."),
    (Why(tile_rules.ENDED), Count(65, 42), "Curio could not ask for this photo's tiles now. Run this node again."),
])
@pytest.mark.parametrize("name", [county, harbor])
def test_each_reason_the_tiles_stopped_coming_is_said_in_its_words(photos, name, why, count, said):
    assert tile_words.stopped(photos[name], why, count) == said.format(name=photos[name].name)


def test_the_tiles_with_no_picture_are_told_apart_from_the_missing_ones(photos):
    """A run that came to its end, with two tiles there is no picture of and
    three that did not come: only the three are asked for again."""
    assert tile_words.not_every_tile(photos[harbor], Count(total=9, here=4, none=2), "503 Service Unavailable") == (
        "Harbor Photos 1998 did not give every tile: 4 of 9 are here, 2 have no picture, 3 are missing "
        "(503 Service Unavailable). Run this node again to ask only for the missing ones."
    )


def test_a_count_that_stands_still_says_why_and_when_it_goes_on():
    for why, said in (
        (
            Why(tile_rules.FULL, per_minute=1200),
            "It goes on within a minute: Curio asks the photo's service for at most 1,200 tiles a minute.",
        ),
        (
            Why(tile_rules.FULL, per_minute=1),
            "It goes on within a minute: Curio asks the photo's service for at most 1 tile a minute.",
        ),
        (
            Why(tile_rules.AGAIN),
            "Curio asks again within a minute: the photo's service did not give the tiles it was asked for.",
        ),
        (
            Why(tile_rules.ASKED, words="429 Too Many Requests", minutes=1),
            "It goes on within 1 minute: the photo's service asked Curio to wait (429 Too Many Requests).",
        ),
        (
            Why(tile_rules.DOWN, words="no answer in 15 seconds", minutes=2),
            "Curio asks again within 2 minutes: the photo's service does not answer (no answer in 15 seconds).",
        ),
    ):
        assert tile_words.held_back(why) == said


@pytest.mark.parametrize("name", [county, harbor])
def test_a_photo_with_no_picture_for_any_tile_says_so(photos, name):
    tail = "(404 Not Found). Select tiles elsewhere. If they have none either, the service may have moved."

    assert tile_words.no_picture(photos[name], 16) == (
        f"{photos[name].name} has no picture for any of the 16 selected tiles {tail}"
    )
    assert tile_words.no_picture(photos[name], 1) == f"{photos[name].name} has no picture for the selected tile {tail}"


def test_a_photo_deleted_or_let_go_says_what_to_do(photos):
    assert tile_words.deleted(Count(65, 42)) == (
        "This photo was deleted while its tiles were coming, so the run stopped at 42 of 65. Add it again from its "
        "source's page."
    )
    assert tile_words.NOT_THERE == (
        "This photo is not in the Data Catalog any more. Add it again from its source's page."
    )
    assert tile_words.no_longer_offered(photos[harbor].name) == (
        "Harbor Photos 1998 no longer offers this photo. Use another photo."
    )


def test_a_run_nobody_is_known_to_start_says_what_to_do():
    assert tile_words.NOBODY_KNOWN == (
        "Curio could not tell who started this run, so it asked for no tiles. Reload the page, then run this node "
        "again."
    )


# ---- The photo ----


@pytest.mark.parametrize("bounds, covers", [
    ([3.3, 50.73, 7.24, 53.6], "50.7300 to 53.6000 north and 3.3000 to 7.2400 east"),
    ([-43.8146, -23.1067, -43.0884, -22.7282], "23.1067 to 22.7282 south and 43.8146 to 43.0884 west"),
    # Across the line of zero longitude, and across the equator.
    ([-5.15, 41.32, 9.57, 51.1], "41.3200 to 51.1000 north and 5.1500 west to 9.5700 east"),
    ([28.5, -1.5, 35, 4.25], "1.5000 south to 4.2500 north and 28.5000 to 35.0000 east"),
    ([-9, -4, 0, 0], "4.0000 to 0.0000 south and 9.0000 to 0.0000 west"),
])
def test_where_a_photo_lies_is_told_by_its_sides_of_the_equator_and_of_zero(bounds, covers):
    tile = TileSpec(size=256, zoom=12, min_zoom=0, max_zoom=19, bounds=tuple(bounds))

    said = tile_words.none_on_the_photo(Photo("a", "photo", "A photo", tile, 9, "a" * 64), 3)

    assert said == f"None of the 3 selected tiles is on the photo, which covers {covers}. Select tiles on it."


def test_a_photo_of_one_zoom_names_it_alone():
    tile = TileSpec(size=256, zoom=17, min_zoom=17, max_zoom=17, bounds=(0, 0, 1, 1))

    said = tile_words.no_such_zoom(Photo("a", "photo", "A photo", tile, 9, "a" * 64), 19)

    assert said.startswith("A photo has tiles of zoom 17, and this node's code asks for zoom 19. ")


def test_a_source_without_the_photo_has_none(tmp_path):
    folder = tmp_path / f"{COUNTY['id']}@1"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(COUNTY), encoding="utf-8")

    assert Photo.of(load_source_manifest(folder), "another") is None


def test_a_long_text_in_the_code_is_quoted_short(photos):
    said = refused(asked(photos[county], f"curio_load_tiles(input_0, tiles=['{'1' * 5000}'])"))

    assert said.startswith("In curio_load_tiles, '111111111111...1111111111111' is not a map tile's id, ")

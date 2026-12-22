"""The folders map tiles are kept in (``util/map_tile_store.py``): what one
holds, what makes it ready, and what goes when.

- A source's folder is named by a digest of what it was opened from, and no
  other text a request holds names one. It is made whole at once, and the
  record it was made with stays its record.
- A source that needs levels is ready once they are kept. What is kept for a
  source that went meanwhile is kept nowhere.
- Past the budget (``--map-tiles-max-gb``), the tiles, then the levels, of the
  source asked for longest ago go first; its record stays, so its levels are
  made again.
- The sweep takes a source whose files went, one nobody asked for in seven
  days, one kept in another format, and what a stopped server left half made.

No raster is read here: the levels and the tiles are bytes of the tests' own.
What this change adds is imported by each test, so a checkout without it fails
each on its own.
"""
from __future__ import annotations

import io
import json
import os
import random
import stat
import threading
import time

import pytest

DAY = 86400

#: What a block's file holds before its tiles, in bytes.
SIZES = 64


@pytest.fixture
def store(tmp_path):
    from utk_curio.sandbox.util.map_tile_store import MapTileStore

    return MapTileStore(tmp_path / "data" / "map-tiles")


def _key(name):
    from utk_curio.sandbox.util.map_tile_store import key_of

    return key_of("raster", name)


def _tiles(size, empty=()):
    """The tiles of a block, *size* bytes each, those at *empty* with nothing
    in them."""
    return [b"" if place in empty else bytes([place + 1]) * size for place in range(16)]


def _kept(store, name, *, asked_ago=None):
    """The key of a source kept with 1000 bytes of levels and a block of
    1600 bytes of tiles, last asked for *asked_ago* seconds ago."""
    key = _key(name)
    store.keep(key, {"needsLevels": True, "name": name}, {"levels": 0})
    store.keep_levels(key, io.BytesIO(b"L" * 1000), {"levels": 1})
    store.keep_block(key, (3, 0, 0), _tiles(100))
    if asked_ago is not None:
        _asked_at(store, key, time.time() - asked_ago)
    return key


#: What :func:`_kept` keeps of a source, in bytes.
LEVELS, TILES = 1000, SIZES + 1600


def _asked_at(store, key, when):
    os.utime(store.at(key, "used"), (when, when))


def _holds(store, *keys):
    """For each of *keys*, which of its tiles and its levels are there."""
    parts = {"tiles": "tiles", "levels": "overviews.tif"}
    return [" ".join(word for word, name in parts.items() if store.at(key, name).exists()) for key in keys]


def _mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


# -- a source's folder ----------------------------------------------------------

def test_a_key_is_a_digest_of_what_was_opened(monkeypatch):
    """The same facts give the same key, whatever the order of an object's,
    and any other facts another. So does another format of what is kept."""
    from utk_curio.sandbox.util import map_tile_source, map_tile_store

    grid = {"x": 1, "y": 2}
    key = map_tile_store.key_of("raster", "/a.tif", 10, grid)

    assert len(key) == 64 and set(key) <= set("0123456789abcdef")
    assert key == map_tile_store.key_of("raster", "/a.tif", 10, {"y": 2, "x": 1})
    others = [("raster", "/a.tif", 11, grid), ("raster", "/a.tif", 10), ("files", "/a.tif", 10, grid)]
    assert len({key, *(map_tile_store.key_of(*facts) for facts in others)}) == 4
    monkeypatch.setattr(map_tile_source, "FORMAT", map_tile_source.FORMAT + 1)
    assert map_tile_store.key_of("raster", "/a.tif", 10, grid) != key


@pytest.mark.parametrize("text", [
    "", ".", "..", "../../artifacts", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n", "/" + "a" * 63,
    None, 7, ["a" * 64],
], ids=["empty", "dot", "dots", "a-path", "short", "long", "capitals", "no-hex", "a-line", "rooted", "none", "a-number",
        "a-list"])
def test_a_text_that_is_no_key_names_no_folder(store, text):
    """A request's key is taken as data: only a digest is made a path of."""
    store.keep(_key("one"), {"needsLevels": False}, {})

    assert store.record(text) is None
    if isinstance(text, str):
        with pytest.raises(ValueError):
            store.at(text, "record.json")


def test_a_source_is_kept_whole_and_once(store):
    """Its folder appears with its record and its description in it, closed to
    every other account, and a second keep leaves the first one's as it is."""
    key, record = _key("one"), {"needsLevels": False, "credit": "a city"}
    assert not store.folder.exists() and store.record(key) is None

    first = store.keep(key, record, {"width": 1})
    second = store.keep(key, {"needsLevels": True}, {"width": 2})

    assert first == second == store.record(key) == record
    assert store.source(key) == {"width": 1}
    assert os.listdir(store.folder) == [key], "something was left beside it"
    assert (_mode(store.folder), _mode(store.folder / key)) == (0o700, 0o700)
    # A read is handed the description by link, and runs as another account.
    assert _mode(store.at(key, "source.json")) == 0o644


def test_a_source_whose_record_does_not_read_is_kept_anew(store):
    """As a full disk or a stop leaves one. What the broken one held is gone,
    and counts no more."""
    key, other = _kept(store, "one"), _kept(store, "another")
    store.at(key, "record.json").write_text("{", encoding="utf-8")
    assert store.record(key) is None

    assert store.keep(key, {"needsLevels": False}, {"width": 2}) == {"needsLevels": False}

    assert store.source(key) == {"width": 2}
    store.keep_within(LEVELS + TILES, key)
    assert _holds(store, key, other) == ["", "tiles levels"]
    assert sorted(os.listdir(store.folder)) == sorted([key, other])


def test_a_source_that_needs_levels_is_ready_once_they_are_kept(store):
    """They are copied from the file the read made, over what a build a stop
    ended left, with the description that names them."""
    key, record = _key("one"), {"needsLevels": True}
    store.keep(key, record, {"built": []})
    store.at(key, ".overviews.tif").write_bytes(b"half")
    assert not store.is_ready(key, record)

    store.keep_levels(key, io.BytesIO(b"L" * 3_000_000), {"built": [[2, 2]]})

    assert store.is_ready(key, record)
    assert store.source(key) == {"built": [[2, 2]]}
    assert store.at(key, "overviews.tif").read_bytes() == b"L" * 3_000_000
    assert _mode(store.at(key, "overviews.tif")) == 0o644
    assert sorted(os.listdir(store.folder / key)) == ["overviews.tif", "record.json", "source.json", "used"]
    assert store.is_ready(_key("another"), {"needsLevels": False}), "one that needs none was not ready"


# -- its tiles ---------------------------------------------------------------------

def test_a_blocks_tiles_are_given_back_as_they_were_read(store):
    """Those with nothing in them too, so the block is not read again."""
    key, tiles = _key("one"), _tiles(100, empty=(0, 3, 15))
    store.keep(key, {"needsLevels": False}, {})

    store.keep_block(key, (5, 4, 8), tiles)
    store.keep_block(key, (5, 0, 8), [b""] * 16)

    assert store.block(key, (5, 4, 8)) == tiles
    assert store.block(key, (5, 0, 8)) == [b""] * 16
    assert store.block(key, (5, 8, 8)) is None and store.block(_key("another"), (5, 4, 8)) is None


@pytest.mark.parametrize("left", [-1, SIZES + 7, SIZES, SIZES - 1, 0])
def test_a_block_that_was_cut_short_is_not_kept(store, left):
    """It is read again, rather than answered in part."""
    key = _key("one")
    store.keep(key, {"needsLevels": False}, {})
    store.keep_block(key, (5, 4, 8), _tiles(100))
    file = store.at(key, "tiles") / "5-4-8"

    file.write_bytes(file.read_bytes()[:left])

    assert store.block(key, (5, 4, 8)) is None


# -- what cannot be read --------------------------------------------------------------

def test_a_failure_is_answered_until_it_lapses(store):
    """That of a block is not its source's, nor another block's."""
    key = _key("one")
    store.keep(key, {"needsLevels": True}, {})
    assert store.failure(key) is None and store.failure(key, (5, 4, 8)) is None

    store.fail(key, "its cells cannot be read", block=(5, 4, 8))
    assert store.failure(key, (5, 4, 8)) == (422, "its cells cannot be read")
    assert store.failure(key) is None and store.failure(key, (5, 4, 12)) is None

    before = time.time()
    store.fail(key, "it takes too long", status=503, lapses=600)
    until = json.loads((store.at(key, "failed") / "source").read_text(encoding="utf-8"))["until"]
    assert store.failure(key) == (503, "it takes too long")
    assert before + 600 <= until <= time.time() + 600

    store.fail(key, "it took too long", status=503, lapses=-1)
    assert store.failure(key) is None, "a failure whose time is over was answered"
    assert store.failure(key, (5, 4, 8)) == (422, "its cells cannot be read"), "one with no end lapsed"


def test_what_is_kept_for_a_source_that_went_is_kept_nowhere(store):
    """A read that ends after its source went leaves no folder behind."""
    key = _kept(store, "one")
    went = [store.remove(key), store.remove(key)]
    assert went == [True, False]

    store.keep_block(key, (5, 4, 8), _tiles(100))
    store.fail(key, "no")
    store.fail(key, "no", block=(5, 4, 8))
    store.asked_for(key)
    with pytest.raises(FileNotFoundError):
        store.keep_levels(key, io.BytesIO(b"L"), {})

    assert store.record(key) is None and store.last_asked_for(key) == 0
    assert os.listdir(store.folder) == []


# -- the budget --------------------------------------------------------------------------

@pytest.mark.parametrize("said, most", [
    (None, 10), ("", 10), ("2.5", 2.5), ("0", 0), ("-1", 0), ("a lot", 10), ("inf", 10), ("nan", 10),
], ids=["unset", "empty", "a-part", "none", "less", "words", "inf", "nan"])
def test_the_budget_is_the_flags_gigabytes_or_ten(monkeypatch, said, most):
    from utk_curio.sandbox.util import map_tile_store

    monkeypatch.delenv("CURIO_MAP_TILES_MAX_GB", raising=False)
    if said is not None:
        monkeypatch.setenv("CURIO_MAP_TILES_MAX_GB", said)

    assert map_tile_store.most_bytes() == int(most * 1024 ** 3)


def test_past_the_budget_the_source_asked_for_longest_ago_goes_first(store):
    """Its tiles, then its levels, and no more than what is over: then those
    of the next."""
    first, second, last = (_kept(store, name, asked_ago=ago) for name, ago in (("a", 300), ("b", 200), ("c", 100)))
    held = 3 * (LEVELS + TILES)

    store.keep_within(held, last)
    assert _holds(store, first, second, last) == ["tiles levels"] * 3, "something went within the budget"

    store.keep_within(held - 1, last)
    assert _holds(store, first, second, last) == ["levels", "tiles levels", "tiles levels"]

    store.keep_within(held - TILES - 1, last)
    assert _holds(store, first, second, last) == ["", "tiles levels", "tiles levels"]

    store.keep_within(held - TILES - LEVELS - 1, last)
    assert _holds(store, first, second, last) == ["", "levels", "tiles levels"]


def test_a_source_asked_for_since_outlasts_one_that_was_not(store):
    first, second, last = (_kept(store, name, asked_ago=ago) for name, ago in (("a", 300), ("b", 200), ("c", 100)))
    store.asked_for(first)

    store.keep_within(3 * (LEVELS + TILES) - 1, last)

    assert _holds(store, first, second, last) == ["tiles levels", "levels", "tiles levels"]


def test_the_source_in_hand_loses_its_tiles_last_and_never_its_levels(store):
    """A request for its tiles would otherwise have them made at each ask."""
    in_hand, other = _kept(store, "a", asked_ago=300), _kept(store, "b", asked_ago=100)

    store.keep_within(LEVELS + TILES, in_hand)
    assert _holds(store, in_hand, other) == ["tiles levels", ""]

    store.keep_within(0, in_hand)
    assert _holds(store, in_hand, other) == ["levels", ""]


def test_a_source_dropped_for_the_budget_is_made_again_from_its_record(store):
    """Its record and its description stay, so its levels are made again, and
    what it takes counts as it did."""
    dropped, other = _kept(store, "a", asked_ago=300), _kept(store, "b", asked_ago=100)
    store.keep_within(LEVELS + TILES, other)

    record = store.record(dropped)
    assert record == {"needsLevels": True, "name": "a"} and store.source(dropped) is not None
    assert not store.is_ready(dropped, record)
    assert sorted(os.listdir(store.folder)) == sorted([dropped, other]), "what went was left aside"

    store.keep_levels(dropped, io.BytesIO(b"L" * 1000), {"levels": 1})
    assert store.is_ready(dropped, record)
    store.keep_within(2 * LEVELS + TILES, dropped)
    assert _holds(store, dropped, other) == ["levels", "tiles levels"]
    store.keep_within(2 * LEVELS + TILES - 1, dropped)
    assert _holds(store, dropped, other) == ["levels", "levels"]


def test_a_restarted_server_counts_what_the_folders_hold(store):
    """The budget holds what an earlier one kept, and a block kept over
    another counts once."""
    from utk_curio.sandbox.util.map_tile_store import MapTileStore

    first, second = _kept(store, "a", asked_ago=300), _kept(store, "b", asked_ago=100)
    again = MapTileStore(store.folder)

    again.keep_block(second, (3, 0, 0), _tiles(100))
    again.keep_within(2 * (LEVELS + TILES), second)
    assert _holds(again, first, second) == ["tiles levels", "tiles levels"]

    again.keep_within(2 * (LEVELS + TILES) - 1, second)
    assert _holds(again, first, second) == ["levels", "tiles levels"]
    assert again.block(second, (3, 0, 0)) == _tiles(100)


# -- the sweep ------------------------------------------------------------------------------

def test_the_sweep_takes_a_source_nobody_asked_for_in_seven_days(store):
    from utk_curio.sandbox.util import map_tile_store

    assert map_tile_store.UNUSED_DAYS == 7
    old = _kept(store, "a", asked_ago=7 * DAY + 60)
    recent = _kept(store, "b", asked_ago=7 * DAY - 600)

    assert store.sweep(lambda key, record: False) == 1

    assert os.listdir(store.folder) == [recent]
    assert store.record(old) is None and _holds(store, recent) == ["tiles levels"]


def test_the_sweep_takes_a_source_whose_files_are_gone(store):
    """However lately it was asked for, by what its record says."""
    gone, there = _kept(store, "a", asked_ago=0), _kept(store, "b", asked_ago=0)
    asked = {}

    def files_gone(key, record):
        asked[key] = record["name"]
        return record["name"] == "a"

    assert store.sweep(files_gone) == 1

    assert asked == {gone: "a", there: "b"}
    assert os.listdir(store.folder) == [there]


def test_a_source_kept_in_another_format_is_not_there_and_is_swept(store, monkeypatch):
    """However lately it was asked for, and with no look at its files: this
    server does not read its record. The same raster is kept anew beside it."""
    from utk_curio.sandbox.util import map_tile_source

    before = _kept(store, "a", asked_ago=0)
    monkeypatch.setattr(map_tile_source, "FORMAT", map_tile_source.FORMAT + 1)
    after = _kept(store, "a", asked_ago=0)
    looked_at = []

    assert after != before and store.record(before) is None
    swept = store.sweep(lambda key, record: looked_at.append(key))

    assert swept == 1
    assert looked_at == [after] and os.listdir(store.folder) == [after]
    assert store.record(after) == {"needsLevels": True, "name": "a"}


def test_a_source_whose_files_cannot_be_looked_at_now_waits_for_the_next_sweep(store, capfd):
    """The sweep goes on to the others, and its line in the log names no
    source."""
    # The sweep takes them in their order, so the other comes after it.
    stuck = min(_kept(store, "a", asked_ago=0), _kept(store, "b", asked_ago=0))

    def files_gone(key, _record):
        if key == stuck:
            raise OSError(5, "Input/output error")
        return True

    assert store.sweep(files_gone) == 1

    assert os.listdir(store.folder) == [stuck]
    said = capfd.readouterr().err
    assert "a source could not be swept: Input/output error" in said and stuck not in said
    assert store.sweep(lambda key, record: True) == 1 and os.listdir(store.folder) == []


def test_the_sweep_takes_what_a_stopped_server_left_half_made(store):
    """A folder being made or deleted is left for an hour, a source with no
    record goes at once, and an empty store has nothing to sweep."""
    assert store.sweep(lambda key, record: False) == 0
    kept, broken = _kept(store, "a", asked_ago=0), _kept(store, "b", asked_ago=0)
    store.at(broken, "record.json").unlink()
    for name, ago in ((".new-old", 2 * 3600), (".gone-old", 2 * 3600), (".new-now", 60)):
        (store.folder / name).mkdir()
        (store.folder / name / "source.json").write_text("{}", encoding="utf-8")
        os.utime(store.folder / name, (time.time() - ago,) * 2)

    assert store.sweep(lambda key, record: False) == 1

    assert sorted(os.listdir(store.folder)) == sorted([kept, ".new-now"])


# -- the log, and many at once ---------------------------------------------------------------

def test_a_line_of_the_log_names_no_source():
    from utk_curio.sandbox.util.map_tile_store import without_keys

    one, another = _key("one"), _key("another")

    said = without_keys(f"[Errno 28] No space left: '/data/map-tiles/{one}/tiles/5-4-8', then {another}")

    assert said == "[Errno 28] No space left: '/data/map-tiles/<a source>/tiles/5-4-8', then <a source>"


def test_sources_kept_read_and_removed_at_once_stay_whole(store):
    """Requests, builds, the budget and the sweep at once: no error, no block
    of two reads mixed, nothing left that a later sweep does not take, and the
    budget counts what is on the disk."""
    from utk_curio.sandbox.util.map_tile_store import MapTileStore

    keys = [_key(str(number)) for number in range(4)]
    building = {key: threading.Lock() for key in keys}  # one build of a source runs at a time
    wrong = []

    def work(seed):
        chance = random.Random(seed)
        for _turn in range(120):
            key, block = chance.choice(keys), (6, chance.randrange(2) * 4, 0)
            what, size = chance.random(), chance.randrange(300)
            try:
                if what < 0.15:
                    store.keep(key, {"needsLevels": False}, {})
                elif what < 0.18:
                    store.remove(key)
                elif what < 0.22:
                    with building[key]:
                        try:
                            store.keep_levels(key, io.BytesIO(b"L" * size), {})
                        except FileNotFoundError:
                            pass  # it went
                elif what < 0.3:
                    store.keep_within(8_000, key)
                elif what < 0.32:
                    store.sweep(lambda _key, _record: False)
                elif what < 0.65:
                    store.keep_block(key, block, [bytes([size % 251]) * size] * 16)
                else:
                    tiles = store.block(key, block)
                    if tiles is not None and len(set(tiles)) != 1:
                        wrong.append("a block of two reads")
                    store.asked_for(key)
            except Exception as exc:  # noqa: BLE001 - none may be raised
                wrong.append(repr(exc))

    threads = [threading.Thread(target=work, args=(seed,), daemon=True) for seed in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)

    assert not any(thread.is_alive() for thread in threads)
    assert wrong == []
    store.sweep(lambda _key, _record: False, now=time.time() + 2 * 3600)
    assert [name for name in os.listdir(store.folder) if name not in keys] == []

    def sizes(of):
        return {key: size for key, parts in of._held().items() if (size := sum(parts.values()))}

    assert sizes(store) == sizes(MapTileStore(store.folder))

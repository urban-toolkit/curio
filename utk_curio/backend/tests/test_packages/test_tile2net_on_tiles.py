"""Tile2Net on the map tiles a node's code names (the package's ``tiles.py``).

``curio_load_tiles`` gives node code a table of one row per tile, with the file
its picture is in for as long as the node runs. The package's functions take
that table where they take an open GeoTIFF, and read it on a grid of their own,
on which a window of 4 by 4 tiles is one tile of zoom 17.

The tables here are made by the sandbox's own code, and the pictures are drawn
by the tests or recorded from the services of the photos Curio ships
(``_support/tile_pictures.py``). Where tiles are read as a photo is, they are
held against a GeoTIFF of the same pixels. The network is the stand-in of
``_support/tiny_tile2net.py``, so no weights are fetched. The code of the
package's nodes is run in ``test_tile2net_nodes_on_tiles.py``.
"""

from __future__ import annotations

import json
import shutil
import warnings
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.errors import NotGeoreferencedWarning

from utk_curio.backend.tests._support import tiny_tile2net
from utk_curio.backend.tests._support.tile_pictures import (
    PHOTO,
    block,
    file_of,
    geotiff_of,
    ground,
    keep,
    recorded,
    services,
    tiles_in,
)
from utk_curio.backend.tests.test_packages.test_tile2net_package import (  # noqa: F401 - seg and t2n are fixtures
    _part,
    seg,
    t2n,
)

#: The northwest tile of the window that is tile 17/33632/48716.
X, Y = 134528, 194864

LAYERS = ("coverage", "sidewalk_polygons", "crossing_polygons", "pedestrian_network", "pedestrian_network_map")
RASTERS = ("classes", "confidence")

#: What a run prints of any photo here: none says when it was taken.
UNDATED = "Tile2Net imagery note: The orthophoto did not specify an acquisition date.\n"

NO_COVERAGE = "The selected orthophoto contains no usable RGB coverage on the Tile2Net grid."
NO_TILES = (
    "Tile2Net reads an RGB GeoTIFF, or the tiles curio_load_tiles gives, and this table is neither. Pass the input "
    "through curio_load_tiles first, as this node's code does when it is new."
)
OTHER_TILES = (
    "These are not the tiles this extraction read. Name the same tiles in this node's curio_load_tiles as in "
    "Extract Sidewalks. If they are the same, run Extract Sidewalks again."
)

WHITE = np.full((256, 256, 3), 255, dtype=np.uint8)


class Network(tiny_tile2net.FixtureSession):
    """The stand-in network, which keeps each window it is given, in order."""

    def __init__(self):
        super().__init__()
        self.windows = []

    def run(self, outputs, inputs):
        self.windows.append(np.rint(inputs["rgb"][0] * 255).astype(np.uint8))
        return super().run(outputs, inputs)


@pytest.fixture
def network(seg, monkeypatch):
    """The stand-in network in the place of Tile2Net's."""
    session = Network()
    monkeypatch.setattr(seg, "_session", lambda _model: session)
    return session


@pytest.fixture
def opener(t2n):
    return _part(t2n, "tiles")


@pytest.fixture
def words_of_a_stop(seg, monkeypatch, tmp_path):
    """Gives what a function says of a photo it stops at, once it is sure that
    no weights were loaded and no raster was begun."""

    def never(told):
        return lambda *_args: pytest.fail(told)

    def stopped(function, photo, **settings):
        with monkeypatch.context() as patch:
            patch.setattr(seg, "_session", never("the weights were loaded"))
            with pytest.raises(ValueError) as stop:
                function(photo, tmp_path / "tile2net", never("a raster was begun"), **settings)
        return str(stop.value)

    return stopped


def segmented(seg, photo, folder, **settings):
    """What the network's part of a run makes of *photo*: its rows by their
    tiles, its recipe, the windows nothing is drawn in, and the pixels of its
    rasters."""
    folder.mkdir(parents=True, exist_ok=True)
    made = seg.segment(photo, folder / "tile2net", folder.joinpath, **settings)
    with rasterio.open(made.classes_path) as classes, rasterio.open(made.confidence_path) as confidence:
        return SimpleNamespace(
            coverage=made.tiles.set_index("tile_id"), recipe=made.provenance, skipped=made.skipped_contexts,
            classes=classes.read(1), confidence=confidence.read(1),
        )


def run_whole(function, photo, folder, **settings):
    """What *function* returns for *photo*, each raster of it read and closed."""
    folder.mkdir(parents=True, exist_ok=True)
    made = function(photo, folder / "tile2net", folder.joinpath, **settings)
    for name in RASTERS:
        with made[name] as raster:
            made[name] = raster.read(1), raster.transform, raster.crs, raster.nodata
    return made


def recipe_of(made):
    return json.loads(made["provenance"].recipe[0])


def assert_same_layers(ours, theirs):
    for name in LAYERS:
        assert ours[name].equals(theirs[name]), name
        assert ours[name].crs == theirs[name].crs, name


# ---------------------------------------------------------------------------
# Tiles are read as a GeoTIFF of the same pixels is
# ---------------------------------------------------------------------------


def test_sixteen_real_tiles_are_read_as_a_geotiff_of_the_same_pixels_is(t2n, seg, tmp_path, monkeypatch):
    """One window of Cook County's photo, as the service gave its sixteen
    tiles: the network is given the very same window, and each layer and raster
    of the run is the same to the last digit."""
    folder = recorded("cookcounty", tmp_path / "tiles", block(X, Y))
    image = geotiff_of(folder, tmp_path / "photo.tif", tiny_tile2net.grid_transform(seg, X, Y), (X, Y), 4, 4)
    on_tiles, on_geotiff = Network(), Network()

    monkeypatch.setattr(seg, "_session", lambda _model: on_tiles)
    ours = run_whole(t2n.run_tile2net, tiles_in(folder), tmp_path / "ours")
    monkeypatch.setattr(seg, "_session", lambda _model: on_geotiff)
    with rasterio.open(image) as photo:
        theirs = run_whole(t2n.run_tile2net, photo, tmp_path / "theirs")

    [our_window], [their_window] = on_tiles.windows, on_geotiff.windows
    np.testing.assert_array_equal(our_window, their_window)
    assert our_window.std() > 20, "the window shows no photo"
    assert_same_layers(ours, theirs)
    for name in RASTERS:
        np.testing.assert_array_equal(ours[name][0], theirs[name][0], err_msg=name)
        assert ours[name][1:] == theirs[name][1:], name
    assert len(ours["coverage"]) == 16 and (ours["coverage"]["coverage_fraction"] == 1).all()
    assert len(ours["sidewalk_polygons"]) > 50 and len(ours["pedestrian_network"]) > 50
    grid = ("crs", "transform", "width", "height", "bounds", "resolution_m_at_center")
    assert [recipe_of(ours)["imagery"][key] for key in grid] == [recipe_of(theirs)["imagery"][key] for key in grid]


def test_a_picture_of_512_pixels_is_read_by_its_averages(seg, network, tmp_path):
    """A service may give tiles of 512 pixels. Each 2 by 2 pixels of one are
    read as their average, here the pixel of the same photo in tiles of 256."""
    plain = {tile: ground(tile).clip(9, 246) for tile in block(X, Y)}
    # Two of each four pixels are 9 lighter than their average, and two are 9 darker.
    spread = np.tile(np.array([[9, -9], [-9, 9]]), (256, 256))[..., None]
    fine = {
        tile: (picture.repeat(2, axis=0).repeat(2, axis=1) + spread).astype(np.uint8)
        for tile, picture in plain.items()
    }

    segmented(seg, tiles_in(keep(tmp_path / "plain", plain)), tmp_path / "of-plain")
    made = segmented(seg, tiles_in(keep(tmp_path / "fine", fine)), tmp_path / "of-fine")

    of_plain, of_fine = network.windows
    np.testing.assert_array_equal(of_fine, of_plain)
    assert (made.coverage["coverage_fraction"] == 1).all()


# ---------------------------------------------------------------------------
# What is no picture
# ---------------------------------------------------------------------------


def test_what_no_picture_covers_is_no_data_and_never_black_ground(seg, network, tmp_path):
    """One window with a picture that is transparent on its east half, a tile
    the service has no picture of, and one the code did not name. Each is no
    data in both rasters, while ground that a picture shows as black is ground."""
    pictures = {tile: ground(tile) for tile in block(X, Y)}
    dark, half, missing, unnamed = block(X, Y, 4, 1)
    pictures[dark][:100] = 0
    alpha = np.full((256, 256), 255, dtype=np.uint8)
    alpha[:, 128:] = 0
    pictures[half] = np.dstack([pictures[half], alpha])
    del pictures[missing], pictures[unnamed]
    covered = np.ones((1024, 1024), dtype=bool)
    covered[:256, 256 + 128:] = False

    made = segmented(seg, tiles_in(keep(tmp_path / "tiles", pictures), without=[missing]), tmp_path / "run")

    assert (made.classes[~covered] == 255).all() and (made.confidence[~covered] == 0).all()
    assert (made.classes[covered] <= 3).all() and (made.confidence[covered] > 0).all()
    assert (made.classes[:100, :256] == 3).all(), "black ground was read as no picture"
    [window] = network.windows
    assert not window[:, ~covered].any(), "the network was given what a picture hides"
    fractions = made.coverage["coverage_fraction"].to_dict()
    of_half, of_missing = [fractions.pop(f"19/{column}/{row}") for column, row in (half, missing)]
    assert of_half == 0.5
    assert of_missing == 0
    assert f"19/{unnamed[0]}/{unnamed[1]}" not in fractions
    assert list(fractions.values()) == [1] * 13


def _white_where_it_is_seen():
    """White on its west half, with a photo hidden in its transparent east half."""
    picture = np.dstack([ground((X, Y)), np.zeros((256, 256), dtype=np.uint8)])
    picture[:, :128] = 255
    return picture


@pytest.mark.parametrize("ext, picture", [
    ("jpg", WHITE),
    ("jpg", np.full_like(WHITE, 253)),
    ("jpg", np.full_like(WHITE, (64, 120, 200))),
    ("png", np.dstack([ground((X, Y)), np.zeros((256, 256), dtype=np.uint8)])),
    ("png", _white_where_it_is_seen()),
], ids=["white-of-255", "white-of-253", "a-color-that-is-not-white", "transparent-all-over", "one-color-where-seen"])
def test_a_picture_of_one_color_or_with_nothing_to_see_is_no_picture(seg, opener, network, tmp_path, ext, picture):
    """A service may answer for a tile off its photo with a picture all the
    same. That tile counts as one with no picture: no data in both rasters, a
    row that is covered nowhere, and nothing of the raster the run reads."""
    blank, *others = block(X, Y)
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in others})
    keep(folder, {blank: picture}, ext)

    made = segmented(seg, tiles_in(folder), tmp_path / "run")

    assert (made.classes[:256, :256] == 255).all() and (made.confidence[:256, :256] == 0).all()
    assert made.coverage["coverage_fraction"].tolist() == [0] + [1] * 15
    text = opener.Tiles(tiles_in(folder)).raster_text()
    assert file_of(folder, blank, ext).name not in text and file_of(folder, others[0]).name in text


def test_a_picture_of_one_color_but_for_one_pixel_is_a_picture(seg, network, tmp_path):
    picture = WHITE.copy()
    picture[200, 90, 2] = 254

    made = segmented(seg, tiles_in(keep(tmp_path / "tiles", {(X, Y): picture})), tmp_path / "run")

    assert made.coverage["coverage_fraction"].tolist() == [1]
    assert (made.classes[:256, :256] == 0).all(), "white is a sidewalk to the stand-in network"


#: The tiles recorded off each service's photo, by the service. Those of a new
#: service belong here too.
OFF_THE_PHOTO = {
    "cookcounty": [(133620, 195659)],
    "france": [(263600, 195015)],
    "netherlands": [(268551, 175288)],
    "newyorkstate": [(150732, 195600)],
    "riodejaneiro": [(199229, 296720)],
}


@pytest.mark.parametrize("service", services())
def test_what_a_service_answers_off_its_photo_is_no_picture_and_its_photo_is_one(opener, tmp_path, service):
    """Every tile of zoom 19 recorded from the services of the photos Curio
    ships, with what each of them answered for a tile off its photo."""
    pictures = opener.Tiles(tiles_in(recorded(service, tmp_path / "tiles"))).pictures

    assert [tile for tile, picture in pictures.items() if picture is None] == OFF_THE_PHOTO[service]
    assert len(pictures) >= len(OFF_THE_PHOTO[service]) + 4


# ---------------------------------------------------------------------------
# The windows
# ---------------------------------------------------------------------------


def test_a_window_is_a_tile_of_zoom_17_whichever_of_its_tiles_the_code_names(seg, network, tmp_path):
    """Four tiles around the corner where four windows meet are four windows,
    and one tile inside a window is that window, each in its own place there."""
    around, inside = block(X + 3, Y + 3, 2, 2), (X + 6, Y + 5)

    four = segmented(seg, tiles_in(keep(tmp_path / "four", {tile: ground(tile) for tile in around})), tmp_path / "a")
    one = segmented(seg, tiles_in(keep(tmp_path / "one", {inside: ground(inside)})), tmp_path / "b")

    assert four.recipe["grid"]["tile_bounds"] == [X, Y, X + 8, Y + 8]
    assert one.recipe["grid"]["tile_bounds"] == [X + 4, Y + 4, X + 8, Y + 8]
    assert len(network.windows) == 4 + 1
    first, *_others, last = network.windows
    np.testing.assert_array_equal(first[:, 768:, 768:], ground((X + 3, Y + 3)).transpose(2, 0, 1))
    np.testing.assert_array_equal(last[:, 256:512, 512:768], ground(inside).transpose(2, 0, 1))
    assert np.count_nonzero(four.classes != 255) == 4 * 256**2
    assert np.count_nonzero(one.classes != 255) == 256**2


class _Watched:
    """An open raster that notes each window that is read of it."""

    def __init__(self, raster, read):
        self._raster, self._read = raster, read

    def __getattr__(self, name):
        return getattr(self._raster, name)

    def read(self, bands, *, window):
        self._read.append(window.flatten())
        return self._raster.read(bands, window=window)

    def dataset_mask(self, *, window):
        self._read.append(window.flatten())
        return self._raster.dataset_mask(window=window)


def test_two_windows_apart_are_all_that_a_run_runs_counts_and_reads(seg, network, tmp_path, monkeypatch):
    """Two whole windows with two between them, in one of which the code names
    a tile the service has no picture of. They make a run of two windows: the
    two between are not run, nor read for the photo's digest, nothing is drawn
    in them, and only the tile the code named has a row."""
    west, between, east = block(X, Y), (X + 5, Y + 2), block(X + 12, Y)
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in west + east})
    read, provenance_of = [], seg._source_provenance
    monkeypatch.setattr(
        seg, "_source_provenance", lambda raster, bands, tiles: provenance_of(_Watched(raster, read), bands, tiles))

    made = segmented(seg, tiles_in(folder, without=[between]), tmp_path / "run", max_windows=2)

    assert network.calls == 2
    assert made.coverage.index.tolist() == [f"19/{x}/{y}" for x, y in [*west, between, *east]]
    assert made.coverage["coverage_fraction"].tolist() == [1] * 16 + [0] + [1] * 16
    assert set(read) == {(0, 0, 1024, 1024), (3072, 0, 1024, 1024)}
    assert made.skipped == ((1024, 0), (2048, 0))
    assert made.recipe["inference"]["skipped_vector_contexts"] == 0
    assert (made.classes[:, 1024:3072] == 255).all() and (made.confidence[:, 1024:3072] == 0).all()
    assert (made.classes[:, :1024] <= 3).all() and (made.classes[:, 3072:] <= 3).all()


def _one_tile_each(count):
    """A tile in each of *count* windows, seven windows to a row."""
    return [(X + 4 * (number % 7), Y + 4 * (number // 7)) for number in range(count)]


@pytest.mark.parametrize("settings, most", [({}, 48), ({"max_windows": 3}, 3)], ids=["48-windows", "another-number"])
def test_a_run_reads_as_many_windows_as_it_may_and_stops_at_one_more(
        t2n, seg, words_of_a_stop, tmp_path, monkeypatch, settings, most):
    one_more = _one_tile_each(most + 1)
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in one_more})

    assert words_of_a_stop(t2n.run_tile2net, tiles_in(folder), **settings) == (
        f"The selected tiles fall in {most + 1} Tile2Net windows of 4 by 4 tiles, and this run reads at most {most}. "
        "Select tiles closer together, or raise Maximum windows per run."
    )

    network = tiny_tile2net.FixtureSession()
    monkeypatch.setattr(seg, "_session", lambda _model: network)
    file_of(folder, one_more[-1]).unlink()
    segmented(seg, tiles_in(folder), tmp_path / "run", **settings)
    assert network.calls == most


def test_a_window_whose_tiles_have_no_picture_is_not_counted(seg, network, tmp_path):
    """Three windows with a picture are a run of three, though the code names
    tiles in three more. The service has no picture of one, answered one with
    the transparent tile Cook County's gives off its photo, and one with white."""
    first, second, third, missing, clear, white = _one_tile_each(6)
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in (first, second, third)})
    [off_the_photo] = recorded("cookcounty", tmp_path / "recorded", OFF_THE_PHOTO["cookcounty"]).iterdir()
    shutil.copyfile(off_the_photo, file_of(folder, clear))
    keep(folder, {white: WHITE}, "jpg")

    made = segmented(seg, tiles_in(folder, without=[missing]), tmp_path / "run", max_windows=3)

    assert network.calls == 3
    assert made.coverage["coverage_fraction"].tolist() == [1, 1, 1, 0, 0, 0]


# ---------------------------------------------------------------------------
# What stops a run before the weights are loaded and before a raster is begun
# ---------------------------------------------------------------------------


def _of_another_zoom(folder):
    return tiles_in(keep(folder, {(X, Y): ground((X, Y))})).assign(zoom=18)


def _the_photo_itself(_folder):
    """The photo's one row, as a Data Loading node hands it on."""
    return pd.DataFrame([{"file_id": "0" * 16, "ext": "tiles", "kind": "raster", "dataset_id": PHOTO}])


def _gray(folder):
    return tiles_in(keep(folder, {(X, Y): ground((X, Y))[..., 0]}))


def _of_16_bits(folder):
    folder.mkdir()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(
                file_of(folder, (X, Y)), "w", driver="PNG", width=256, height=256, count=3, dtype="uint16") as picture:
            picture.write(ground((X, Y)).transpose(2, 0, 1).astype(np.uint16) * 256)
    return tiles_in(folder)


def _with_no_picture(folder):
    return tiles_in(keep(folder, {(X, Y): WHITE}), without=[(X + 1, Y)])


def _with_no_tile(folder):
    return tiles_in(keep(folder, {(X, Y): ground((X, Y))})).iloc[:0]


def _another_node_named(folder):
    """Tiles whose files went when the run that asked for them ended."""
    photo = tiles_in(keep(folder, {(X, Y): ground((X, Y))}))
    shutil.rmtree(folder)
    return photo


NOT_READ = f"Tile 19/{X}/{Y} is no 8-bit picture with red, green and blue, which Tile2Net reads."


@pytest.mark.parametrize("function", ["run_tile2net", "run_city_tile2net"])
@pytest.mark.parametrize("photo_in, words", [
    (_of_another_zoom,
     "Tile2Net reads tiles of zoom 19, and these are of zoom 18. Write zoom=19 in curio_load_tiles."),
    (_the_photo_itself, NO_TILES),
    (_gray, NOT_READ),
    (_of_16_bits, NOT_READ),
    (_with_no_picture, NO_COVERAGE),
    (_with_no_tile, NO_COVERAGE),
    (_another_node_named,
     "The pictures of these tiles are gone: they are there only while the node that named them runs. Give this node "
     "the photo itself, and name the tiles in its own curio_load_tiles."),
], ids=["another-zoom", "the-photo-itself", "gray", "16-bits", "no-picture", "no-tile", "another-node-named"])
def test_a_run_stops_first_at_what_it_cannot_read(t2n, words_of_a_stop, tmp_path, function, photo_in, words):
    assert words_of_a_stop(getattr(t2n, function), photo_in(tmp_path / "tiles")) == words


@pytest.mark.parametrize("function", ["run_tile2net", "run_city_tile2net"])
@pytest.mark.parametrize("corner, area", [((X, Y), 40), ((199264, 296424), 61)], ids=["chicago", "rio-de-janeiro"])
def test_a_run_stops_first_at_tiles_too_far_apart(t2n, words_of_a_stop, tmp_path, function, corner, area):
    """The rasters are made for a box of 768 windows at most, which covers the
    less ground the farther from the equator it lies."""
    far = (corner[0] + 4 * 31, corner[1] + 4 * 31)
    photo = tiles_in(keep(tmp_path / "tiles", {tile: ground(tile) for tile in (corner, far)}))

    assert words_of_a_stop(getattr(t2n, function), photo) == (
        "The selected tiles lie in a box of 1,024 Tile2Net windows, and this node reads a box of at most 768, about "
        f"{area} km². Select tiles closer together."
    )


# ---------------------------------------------------------------------------
# The note on windows with too few pictures
# ---------------------------------------------------------------------------


def _named(*counts, dark=0, black_pixel=False):
    """Pictures of so many tiles in each of the windows, side by side, the
    first *dark* of the first window black but for a pixel, or its first one
    with a *black_pixel*."""
    pictures = {tile: ground(tile) for number, count in enumerate(counts) for tile in block(X + 4 * number, Y)[:count]}
    for tile in block(X, Y)[:dark]:
        pictures[tile][:] = 0
        pictures[tile][0, 0] = 90
    if black_pixel:
        pictures[X, Y][0, 0] = 0
    return pictures


A_WINDOW = "A window is one tile of zoom 17: name at least 13 of its 16 tiles.\n"
IN_THE_ONE_WINDOW = (
    "Tile2Net note: the one window draws no polygon and no line, because a quarter or more of it has no picture. "
    f"{A_WINDOW}"
)


@pytest.mark.parametrize("counts, black, empty, note", [
    ((11, 12, 16, 11, 12), {}, 2,
     "Tile2Net note: 2 of the 5 windows draw no polygon and no line, because a quarter or more of each has no "
     f"picture. {A_WINDOW}"),
    ((16, 11), {}, 1,
     "Tile2Net note: 1 of the 2 windows draws no polygon and no line, because a quarter or more of it has no "
     f"picture. {A_WINDOW}"),
    ((11,), {}, 1, IN_THE_ONE_WINDOW),
    ((12,), {"black_pixel": True}, 1, IN_THE_ONE_WINDOW),
    ((12,), {}, 0, ""),
    ((13,), {"black_pixel": True}, 0, ""),
    ((16,), {"dark": 5}, 1, ""),
], ids=["11-of-16-in-two-of-five", "in-one-of-two", "in-the-only-one", "12-of-16-and-a-black-pixel", "12-of-16",
        "13-of-16-and-a-black-pixel", "a-photo-that-is-black-there"])
def test_a_run_says_how_many_windows_draw_nothing_for_want_of_pictures(
        seg, network, tmp_path, capsys, counts, black, empty, note):
    """Tile2Net draws nothing in a window that is black on more than a quarter
    of it. Where that is for want of pictures, and there alone, the run says so:
    4 tiles without one are a quarter, and a black pixel makes it more."""
    made = segmented(seg, tiles_in(keep(tmp_path / "tiles", _named(*counts, **black))), tmp_path / "run")

    assert capsys.readouterr().out == UNDATED + note
    assert made.recipe["inference"]["skipped_vector_contexts"] == len(made.skipped) == empty


def test_a_geotiff_with_little_photo_in_a_window_gets_no_note_on_tiles(seg, network, tmp_path, capsys):
    folder = keep(tmp_path / "tiles", _named(11))
    image = geotiff_of(folder, tmp_path / "photo.tif", tiny_tile2net.grid_transform(seg, X, Y), (X, Y), 4, 4)

    with rasterio.open(image) as photo:
        made = segmented(seg, photo, tmp_path / "run")

    assert capsys.readouterr().out == UNDATED
    assert made.skipped == ((0, 0),)


# ---------------------------------------------------------------------------
# The raster of the tiles, which is there only while a function runs
# ---------------------------------------------------------------------------


class _RunsOnce(tiny_tile2net.FixtureSession):
    """A network that fails at its second window, and notes what GDAL is told
    of listing folders while it runs."""

    def __init__(self):
        super().__init__()
        self.listing = []

    def run(self, outputs, inputs):
        options = rasterio.env.getenv() if rasterio.env.hasenv() else {}
        self.listing.append(options.get("GDAL_DISABLE_READDIR_ON_OPEN"))
        if self.calls:
            raise MemoryError("the second window")
        return super().run(outputs, inputs)


def test_a_run_closes_the_raster_of_its_tiles_however_it_ends_and_leaves_a_geotiff_open(seg, tmp_path, monkeypatch):
    """The folder of the pictures goes when the node ends. While it runs, GDAL
    does not list that folder anew for each of the pictures in it."""
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in block(X, Y)})
    image = geotiff_of(folder, tmp_path / "photo.tif", tiny_tile2net.grid_transform(seg, X, Y), (X, Y), 4, 4)
    network, read, bands_of = _RunsOnce(), [], seg._rgb_bands

    def noted(raster):
        read.append(raster)
        return bands_of(raster)

    monkeypatch.setattr(seg, "_session", lambda _model: network)
    monkeypatch.setattr(seg, "_rgb_bands", noted)

    segmented(seg, tiles_in(folder), tmp_path / "run")
    with pytest.raises(MemoryError, match="the second window"):
        segmented(seg, tiles_in(folder), tmp_path / "failed")
    network.calls = 0
    with rasterio.open(image) as photo:
        segmented(seg, photo, tmp_path / "of-geotiff")
        ran, failed, given = read
        assert given is photo and not photo.closed

    assert ran.closed and failed.closed
    assert network.listing == ["EMPTY_DIR", "EMPTY_DIR", None]


def test_a_run_does_not_warn_that_a_tile_says_not_where_it_lies(seg, network, tmp_path, capsys):
    photo = tiles_in(keep(tmp_path / "tiles", {tile: ground(tile) for tile in block(X, Y)}))

    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        segmented(seg, photo, tmp_path / "run")

    assert [str(warning.message) for warning in warned if warning.category is NotGeoreferencedWarning] == []
    assert capsys.readouterr().out == UNDATED


def test_what_a_run_returns_outlives_the_pictures_and_names_none(t2n, network, tmp_path):
    """The run's folder of tiles can be removed as soon as the function
    returns: all it returned still reads, and nothing of it names that folder."""
    folder = keep(tmp_path / "tiles", {tile: ground(tile) for tile in block(X, Y)})
    photo, output = tiles_in(folder), tmp_path / "run"
    output.mkdir()

    made = t2n.run_tile2net(photo, tmp_path / "tile2net", output.joinpath)
    shutil.rmtree(folder)

    for name in RASTERS:
        with made[name] as raster:
            assert raster.driver == "GTiff" and raster.files == [str(output / f"tile2net-{name}.tif")]
            assert raster.read(1).any()
    for name in (*LAYERS, "provenance"):
        assert str(folder) not in made[name].to_csv(), name
    assert set(made) == {*LAYERS, *RASTERS, "provenance"} and len(made["pedestrian_network"]) == 4


# ---------------------------------------------------------------------------
# One photo as two accounts' tiles and as a GeoTIFF: the digest, the screen and
# a city's baseline
# ---------------------------------------------------------------------------

#: The northwest tile of a photo of six windows, 12 by 8 tiles, enough for Screen Tiles.
EAST, SOUTH = 158644, 194024
#: Another account's name for the same photo.
ANOTHER = "user.other.photo"


@pytest.fixture(scope="module")
def six_windows(t2n, tmp_path_factory):
    """A photo as one account's tiles, as another's and as a GeoTIFF of the
    same pixels, each with what Extract Sidewalks' function made of it."""
    seg, root = _part(t2n, "segmentation"), tmp_path_factory.mktemp("photo")
    folder = keep(root / "tiles", {tile: ground(tile) for tile in block(EAST, SOUTH, 12, 8)})
    shutil.copytree(folder, root / "R&D's <tiles>")
    image = geotiff_of(folder, root / "photo.tif", tiny_tile2net.grid_transform(seg, EAST, SOUTH), (EAST, SOUTH), 12, 8)

    def extracted(photo, name):
        run = root / name
        run.mkdir()
        return t2n.run_tile2net(photo, run / "tile2net", run.joinpath)

    with rasterio.open(image) as geotiff:
        photo = SimpleNamespace(
            folder=folder, tiles=tiles_in(folder), geotiff=geotiff,
            # Its rows in another order, which a table's reader may not count on.
            anothers=tiles_in(root / "R&D's <tiles>", photo=ANOTHER).iloc[::-1],
        )
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(seg, "_session", lambda _model: tiny_tile2net.FixtureSession())
            photo.of_tiles = extracted(photo.tiles, "of-tiles")
            photo.of_anothers = extracted(photo.anothers, "of-anothers")
            photo.of_geotiff = extracted(geotiff, "of-geotiff")
        yield photo
        for extraction in (photo.of_tiles, photo.of_anothers, photo.of_geotiff):
            for name in RASTERS:
                extraction[name].close()


def test_the_same_tiles_of_two_accounts_make_the_same_run(six_windows):
    """Each account holds the tiles in a folder of its own and has its own name
    for their photo, and neither is in the digest or in an id. The recipe names
    the photo and says how many tiles it is of, and names no file."""
    ours, anothers = recipe_of(six_windows.of_tiles), recipe_of(six_windows.of_anothers)

    assert ours["imagery"]["sha256"] == anothers["imagery"]["sha256"]
    assert ours["segmentation_id"] == anothers["segmentation_id"]
    run_ids = [made["provenance"].run_id[0] for made in (six_windows.of_tiles, six_windows.of_anothers)]
    assert run_ids[0] == run_ids[1]
    photos = [recipe["imagery"].pop("source") for recipe in (ours, anothers)]
    assert photos == [PHOTO, ANOTHER]
    assert ours == anothers and ours["imagery"]["tiles"] == 96
    assert "each after the id of its zoom-17 tile" in ours["imagery"]["hash_recipe"]
    said = six_windows.of_tiles["provenance"].recipe[0]
    assert str(six_windows.folder.parent) not in said and ".png" not in said and "VRT" not in said
    assert_same_layers(six_windows.of_anothers, six_windows.of_tiles)


@pytest.fixture
def digest_of(seg, opener):
    """Gives the digest of a table of tiles, as a run's recipe holds it."""

    def digest(photo):
        with opener.opened(photo) as (raster, tiles):
            return seg._source_provenance(raster, seg._rgb_bands(raster), tiles)["sha256"]

    return digest


def test_one_pixel_or_one_tile_changes_the_digest_and_a_tile_with_no_picture_does_not(
        digest_of, six_windows, tmp_path):
    folder = tmp_path / "tiles"
    shutil.copytree(six_windows.folder, folder)
    [tile] = block(EAST + 1, SOUTH, 1, 1)
    changed = ground(tile)
    changed[7, 9, 1] += 1
    hidden = np.dstack([ground(tile), np.full((256, 256), 255, dtype=np.uint8)])
    hidden[7, 9, 3] = 0

    whole = digest_of(tiles_in(folder))
    another_pixel = digest_of(tiles_in(keep(folder, {tile: changed})))
    a_transparent_pixel = digest_of(tiles_in(keep(folder, {tile: hidden})))
    file_of(folder, tile).unlink()
    a_tile_fewer = digest_of(tiles_in(folder))

    assert whole == recipe_of(six_windows.of_tiles)["imagery"]["sha256"]
    assert len({whole, another_pixel, a_transparent_pixel, a_tile_fewer}) == 4
    assert digest_of(tiles_in(folder, without=[tile])) == a_tile_fewer


def test_the_digest_holds_where_the_pictures_lie(digest_of, tmp_path):
    """The same two pictures in the same box of tiles, two windows between them
    or one."""
    west, near, far = (X, Y), (X + 8, Y), (X + 12, Y)
    picture = ground(west)
    apart = tiles_in(keep(tmp_path / "apart", {west: picture, far: picture}))
    nearer = tiles_in(keep(tmp_path / "nearer", {west: picture, near: picture}), without=[far])

    assert digest_of(apart) != digest_of(nearer)


def test_the_screen_of_tiles_is_the_screen_of_a_geotiff_of_the_same_pixels(t2n, six_windows, monkeypatch):
    """Screen Tiles' function gives the same tables on 12 by 8 tiles as on the
    GeoTIFF, but for the ids of the runs, and the same whichever account's
    tiles they are. So few tiles name no candidate, so what it sees of the
    photo around each tile's sidewalk is held against the GeoTIFF's too."""
    signals, seen = _part(t2n, "city_signals"), []
    observe = signals.observe

    def noted(*asked):
        seen.append(observe(*asked))
        return seen[-1]

    monkeypatch.setattr(signals, "observe", noted)

    ours = t2n.screen_tiles(six_windows.tiles, six_windows.of_tiles)
    anothers = t2n.screen_tiles(six_windows.anothers, six_windows.of_tiles)
    theirs = t2n.screen_tiles(six_windows.geotiff, six_windows.of_geotiff)

    assert len(ours["tiles"]) == 96 and (ours["tiles"]["sidewalk_pixels"] > 0).all()
    for table in ("tiles", "candidates", "screen"):
        assert anothers[table].equals(ours[table]), table
    for made in (ours, theirs):
        made["screen"] = made["screen"].drop(columns=["run_id", "snapshot"])
    for table in ("tiles", "candidates", "screen"):
        assert ours[table].equals(theirs[table]), table
    assert len(seen) == 3 * 96 and seen[:96] == seen[96:192] == seen[192:]
    green = sum("Green" in tile["relations"] for tile in seen[:96])
    assert 10 < green < 86, "every tile looks the same"


def test_the_screen_refuses_a_photo_the_extraction_did_not_read(t2n, six_windows, tmp_path):
    """Tiles are told to be the same as Extract Sidewalks', and what to do when
    they are, one with a newer picture. A GeoTIFF is told what it is told today,
    and a table with no tiles what Extract Sidewalks tells of it."""
    since = shutil.copytree(six_windows.folder, tmp_path / "tiles")
    keep(since, {(EAST, SOUTH): ground((EAST, SOUTH + 1))})
    refused = [
        (six_windows.tiles.iloc[1:], six_windows.of_tiles, OTHER_TILES),
        (tiles_in(since), six_windows.of_tiles, OTHER_TILES),
        (six_windows.tiles, six_windows.of_geotiff, OTHER_TILES),
        (six_windows.geotiff, six_windows.of_tiles,
         "Check the aerial, class and confidence rasters against this extraction."),
        (_the_photo_itself(None), six_windows.of_tiles, NO_TILES),
    ]
    for photo, extraction, words in refused:
        with pytest.raises(ValueError) as stop:
            t2n.screen_tiles(photo, extraction)
        assert str(stop.value) == words


def test_a_city_of_tiles_runs_in_batches_and_another_account_restores_its_baseline(
        t2n, seg, network, six_windows, tmp_path, monkeypatch, capsys):
    """The tiles lie in seven windows, one of which holds only a tile with no
    picture: three batches of two windows, and a row for each tile. The
    baseline prepared from them is restored for whoever names the same tiles,
    under that account's own name for the photo, and for no other tiles."""
    city_cache = _part(t2n, "city_cache")
    monkeypatch.setattr(seg, "MAX_CONTEXTS", 2)
    beyond, output, weights = (EAST + 12, SOUTH), tmp_path / "run", tmp_path / "tile2net"
    output.mkdir()

    made = t2n.run_city_tile2net(
        tiles_in(six_windows.folder, without=[beyond]), weights, output.joinpath, checkpoints=tmp_path / "windows")

    assert network.calls == 6
    batches = [line for line in capsys.readouterr().out.splitlines() if line.startswith("Tile2Net batch")]
    assert batches == [f"Tile2Net batch {number} (2 windows)" for number in (1, 2, 3)]
    assert (made["coverage"]["coverage_fraction"] == 1).sum() == 96
    assert made["coverage"].loc[made["coverage"]["coverage_fraction"] == 0, "tile_id"].tolist() == [
        f"19/{beyond[0]}/{beyond[1]}"]

    for name in RASTERS:
        made[name].close()
    for name in city_cache.TABLES:
        made[name].to_parquet(output / f"{name}.parquet", index=False)
    recipe, run_id = recipe_of(made), made["provenance"].run_id[0]
    (output / "baseline.json").write_text(json.dumps({"run_id": run_id, "recipe": recipe}))
    city_cache.write_receipt(output)
    shutil.copytree(output, tmp_path / "prepared" / recipe["imagery"]["sha256"])
    monkeypatch.setattr(city_cache, "_verified_model", lambda _model: weights)
    anothers = tiles_in(six_windows.folder, without=[beyond], photo=ANOTHER)

    restored = run_whole(t2n.run_city_tile2net, anothers, tmp_path)

    assert network.calls == 6, "the network was run again"
    assert restored["provenance"].run_id[0] == run_id
    assert recipe_of(restored) == {**recipe, "imagery": {**recipe["imagery"], "source": ANOTHER}}
    for name in LAYERS:
        assert restored[name].geometry.tolist() == made[name].geometry.tolist(), name
    with pytest.raises(ValueError, match="No prepared baseline for this image"):
        t2n.run_city_tile2net(tiles_in(six_windows.folder).iloc[1:], weights, tmp_path.joinpath)

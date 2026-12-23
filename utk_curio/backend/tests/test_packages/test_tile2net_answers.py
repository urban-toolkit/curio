"""Tile2Net's recorded answers (``_support/tile2net_answers/``), on which the e2e
suite runs the package where its model is not.

The package's module runs here with them in its network's place, as it does on
an e2e stack, and on the tiles a run there reads (``PhotoService.of_a_run``).
Every area that has a zip is tested.
"""

from __future__ import annotations

import importlib
import io
import itertools
import shutil
import textwrap
import zipfile

import numpy as np
import pytest
import rasterio
from PIL import Image

from utk_curio.backend.app.execution.code_references import resolve_references
from utk_curio.backend.tests._support import tile2net_answers
from utk_curio.backend.tests._support.tile2net_answers.record import pack
from utk_curio.backend.tests._support.tile2net_answers.session import FARTHEST
from utk_curio.backend.tests._support.tile_pictures import tiles_in
from utk_curio.backend.tests._support.tiny_tile2net import MODULE, SOURCES
from utk_curio.backend.tests.test_frontend.utils.photos import PhotoService
from utk_curio.common.tile_files import file_name
from utk_curio.common.tile_grid import tiles_of_ids

AREAS = tile2net_answers.areas()


@pytest.fixture(scope="module")
def seg(tmp_path_factory):
    """The package's module that runs the network, with the recorded answers in
    the network's place, staged and imported as a run imports it."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    package, run = tmp_path_factory.mktemp("package"), tmp_path_factory.mktemp("run")
    shutil.copytree(SOURCES, package / "sources")
    for path, text in tile2net_answers.sources().items():
        (package / path).write_text(text, encoding="utf-8")
    staged = stage_package_modules([{"root": str(package / "sources"), "names": [MODULE]}], str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module(f"{MODULE}.segmentation")


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    """The folder the package reads its weights from, with the answers in it."""
    folder = tmp_path_factory.mktemp("model")
    for name, data in tile2net_answers.files().items():
        (folder / name).write_bytes(data)
    return folder


def _pixels(answers: zipfile.ZipFile) -> dict[str, np.ndarray]:
    return {name: np.asarray(Image.open(io.BytesIO(answers.read(name)))) for name in answers.namelist()}


def _recording_node(classes, confidence):
    """What the node that records an area returns of Extract Sidewalks' rasters."""
    from utk_curio.sandbox.util.input_layers import curio_layer

    code = (tile2net_answers.HERE / "recording_node.txt").read_text(encoding="utf-8")
    code, problems = resolve_references(code, inputs=[{"slot": 0}])
    assert problems == [], problems
    defined = {"curio_layer": curio_layer}
    exec("def node(input_0):\n" + textwrap.indent(code, "    "), defined)
    return defined["node"]({"classes": classes, "confidence": confidence})


@pytest.mark.parametrize("area", AREAS, ids=lambda path: path.stem)
def test_a_run_on_a_recorded_area_gives_what_the_model_said_of_it(area, seg, model, tmp_path):
    """Every window is known by the tiles a run reads, and recording that run gives
    the area's zip again: the picture of each window, the class of each of its
    pixels, and the confidence in its 16 levels."""
    with zipfile.ZipFile(area) as kept:
        source, answers = kept.comment.decode("utf-8"), _pixels(kept)
    windows = sorted({name.rpartition("/")[0] for name in answers})
    photo, pictures = PhotoService(source), tmp_path / "tiles"
    pictures.mkdir()
    for tile in tiles_of_ids(windows, 19).listed(16 * len(windows)):
        picture, ext = photo.of_a_run(tile)
        (pictures / file_name(tile, ext)).write_bytes(picture)

    run = seg.segment(tiles_in(pictures), model, tmp_path.joinpath, max_windows=len(windows))

    with rasterio.open(run.classes_path) as classes, rasterio.open(run.confidence_path) as confidence:
        _recording_node(classes, confidence).to_csv(tmp_path / "windows.csv", index=False)
    pack(tmp_path / area.name, source, tmp_path / "windows.csv")
    with zipfile.ZipFile(tmp_path / area.name) as again:
        assert again.namelist() == list(answers)
        for name, pixels in _pixels(again).items():
            np.testing.assert_array_equal(pixels, answers[name], err_msg=name)


def test_no_recorded_window_looks_like_another():
    """The pictures of any two are farther apart than two windows taken for the
    same recorded one can be."""
    pictures = {}
    for area in AREAS:
        with zipfile.ZipFile(area) as kept:
            pictures |= {name: pixels / 255 for name, pixels in _pixels(kept).items() if name.endswith("/photo.png")}
    alike = [(one, other) for one, other in itertools.combinations(pictures, 2)
             if np.abs(pictures[one] - pictures[other]).mean() <= 2 * FARTHEST]
    assert len(pictures) > 1 and alike == []


@pytest.mark.parametrize(("window", "picture", "nearest"), [
    ("17/33632/48715", lambda photo, tile: photo.picture(tile)[0], r"17/33633/48718, is 0\.18\d"),
    ("17/33632/48716", lambda photo, tile: photo.enlarged(tile), r"17/33632/48716, is 0\.05\d"),
], ids=["another-window", "another-picture-of-one"])
def test_a_window_that_was_not_recorded_is_refused_by_name(window, picture, nearest, seg, model, tmp_path):
    """The window north of the recorded ones, in the tiles its service sends, is
    none of them. Nor is one of theirs in other tiles than a run reads, those
    enlarged from the photo's tile two zooms out."""
    photo, pictures = PhotoService("source.cookcounty.aerial-imagery-2025@1"), tmp_path / "tiles"
    pictures.mkdir()
    for tile in tiles_of_ids([window], 19).listed(16):
        (pictures / file_name(tile, "jpg")).write_bytes(picture(photo, tile))

    with pytest.raises(ValueError, match=rf"was not recorded: the nearest recorded window, {nearest} away, and 0\.02 "
                                         r"is the farthest\. .*tile2net_answers/record\.py says how"):
        seg.segment(tiles_in(pictures), model, tmp_path.joinpath)

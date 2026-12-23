"""The code of Extract Sidewalks and of Screen Tiles as Curio ships it, each
widget's value written in, run as the sandbox runs a node: on the map tiles the
code names, which come with the run's request, and on a GeoTIFF.

What a run gets from Curio is made here: the package's module is a copy whose
network is the stand-in of ``_support/tiny_tile2net.py``, the model's folder
has an empty file for its weights, and the tiles are drawn, and kept where the
backend keeps those it downloads. What the package makes of tiles, and what it
refuses, is tested in ``test_tile2net_on_tiles.py``.
"""

from __future__ import annotations

import importlib
import json
import shutil
import textwrap
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import rasterio

from utk_curio.backend.app.execution.code_references import resolve_references
from utk_curio.backend.app.execution.tile_calls import Input, calls_in
from utk_curio.backend.tests._support import tiny_tile2net
from utk_curio.backend.tests._support.tile_pictures import PHOTO, block, geotiff_of, ground, keep
from utk_curio.backend.tests._support.tiny_tile2net import MODULE, PACKAGE, SOURCES
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import tile_of_file

#: The digest the photo's tiles are kept under.
STORE = "ab" * 32

#: The northwest tile of a photo of 12 by 8 tiles, enough for Screen Tiles.
X, Y = 158644, 194024
TILES = [f"19/{x}/{y}" for x, y in block(X, Y, 12, 8)]

#: What the copy of the package's module ends with, which gives it its network.
STAND_IN = """

def _session(_model):
    from utk_curio.backend.tests._support.tiny_tile2net import FixtureSession

    return FixtureSession()
"""

#: The code of both nodes from before one could name map tiles, as a dataflow
#: saved then still holds it, their widgets' values written in.
EXTRACT_BEFORE = """from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
return run_tile2net(input_0, model, curio_output_file, max_windows=int(48))
"""
SCREEN_BEFORE = """from tile2net_sidewalks import screen_tiles

return screen_tiles(input_0, input_1, seed=int(709), excluded=[])
"""


def shipped(template_id: str, *, tiles: list[str] | None = None, **values) -> str:
    """The code of one of the package's nodes, with its widgets' values, or
    those of *values*, written in as a run writes them, and with *tiles* where
    a person names them, in the place of its ``None``."""
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    [template] = [each for each in manifest["templates"] if each["id"] == template_id]
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")
    assert source.count("tiles=None") == 1
    if tiles is not None:
        source = source.replace("tiles=None", f"tiles={json.dumps(tiles)}")
    widgets = [
        {**widget, "value": values[widget["name"]]} if widget["name"] in values else widget
        for widget in template["widgets"]
    ]
    code, problems = resolve_references(source, widgets)
    assert problems == [], problems
    return code


@pytest.fixture(scope="module")
def sandbox(tmp_path_factory):
    """A sandbox with a store of its own, where the photo's tiles are kept.
    ``run`` runs a node's code on the outputs stored as *inputs*, one to a
    circle, with the map tiles of its request, and gives what the run answers.
    ``image`` is a GeoTIFF of the pixels of those tiles."""
    from utk_curio.sandbox.app.worker import _worker_init, execute_code
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.db import init_db, release_connection
    from utk_curio.sandbox.util.package_modules import importable

    root = tmp_path_factory.mktemp("curio")
    modules, model = root / "modules", root / "model"
    shutil.copytree(SOURCES / MODULE, modules / MODULE, ignore=shutil.ignore_patterns("__pycache__"))
    with (modules / MODULE / "segmentation.py").open("a", encoding="utf-8") as source:
        source.write(STAND_IN)
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    [weights] = manifest["model"]["fetch"]["files"]
    (model / manifest["model"]["entry"]).mkdir(parents=True)
    (model / manifest["model"]["entry"] / weights["path"]).touch()
    shutil.copyfile(PACKAGE / "manifest.json", model / "manifest.json")

    drawn = keep(root / "drawn", {tile: ground(tile) for tile in block(X, Y, 12, 8)})
    with importable(str(modules), [MODULE]):
        grid = importlib.import_module(f"{MODULE}.segmentation")
        image = geotiff_of(drawn, root / "photo.tif", tiny_tile2net.grid_transform(grid, X, Y), (X, Y), 12, 8)

    def run(code, *inputs, tiles=None):
        circles = [{"path": stored} for stored in inputs]
        return execute_code(
            textwrap.indent(code, "    "), circles if len(circles) > 1 else inputs[0], manifest["id"],
            "outputs" if len(circles) > 1 else "", save_dataset=False, input_slots=list(range(len(circles))),
            models={manifest["id"]: str(model)}, package_modules={"root": str(modules), "names": [MODULE]},
            tiles=tiles,
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CURIO_LAUNCH_CWD", str(root))
        patch.setenv("CURIO_SHARED_DATA", str(root / "data"))
        patch.setenv("CURIO_STATE_DIR", str(root / "state"))
        patch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
        for picture in drawn.iterdir():
            folder = tile_files.store_root() / STORE / tile_files.shard(tile_of_file(picture.stem))
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(picture, folder / picture.name)
            (folder / picture.name).chmod(exec_folders.FIXED_MODE)
        release_connection()
        init_db()
        _worker_init()
        yield SimpleNamespace(run=run, image=image)
        release_connection()


def _stored(answer) -> str:
    """The name the output of a run is stored under, once the run ended well."""
    assert answer["output"]["path"], answer["stderr"]
    return answer["output"]["path"]


def _made(stored: str) -> dict:
    """What a node returned, as the next node reads it from the store."""
    from utk_curio.sandbox.util.parsers import load_artifact

    return load_artifact(stored)


@pytest.fixture(scope="module")
def photo(sandbox):
    """The photo's one row and the GeoTIFF, stored as a Data Loading node's
    output each."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    row = pd.DataFrame([{"file_id": "0" * 16, "ext": "tiles", "kind": "raster", "dataset_id": PHOTO}])
    with rasterio.open(sandbox.image) as image:
        return SimpleNamespace(row=save_to_duckdb(row), image=save_to_duckdb(image))


@pytest.fixture(scope="module")
def ran(sandbox, photo):
    """Both nodes run as Curio ships them, each output by its name in the
    store: on the photo's row, with its tiles named in the code of each, and on
    the GeoTIFF, with nothing written into the code."""

    def on_tiles(code, *inputs):
        [call] = calls_in(textwrap.indent(code, "    "))
        came = {PHOTO: {"store": STORE, "calls": {call.key: [[tile, "png"] for tile in TILES]}}}
        return _stored(sandbox.run(code, *inputs, tiles=came))

    of_tiles = on_tiles(shipped("extract-sidewalks", tiles=TILES), photo.row)
    of_image = _stored(sandbox.run(shipped("extract-sidewalks"), photo.image))
    return SimpleNamespace(
        of_tiles=of_tiles, of_image=of_image,
        screen_of_tiles=on_tiles(shipped("screen-tiles", tiles=TILES), photo.row, of_tiles),
        screen_of_image=_stored(sandbox.run(shipped("screen-tiles"), photo.image, of_image)),
    )


@pytest.mark.parametrize("windows", [48, 3])
def test_extract_sidewalks_asks_for_tiles_of_zoom_19_and_as_many_as_its_windows_hold(windows):
    """What Curio reads in the code before the node runs, with the widget at
    its default and at another number."""
    [call] = calls_in(shipped("extract-sidewalks", tiles=TILES, max_windows=windows))

    assert (call.photo, call.tiles, call.bounds, call.zoom) == (Input(0), tuple(TILES), None, 19)
    assert call.most == 16 * windows and call.unread is None


def test_screen_tiles_asks_for_the_tiles_extract_sidewalks_does():
    [extract], [screen] = (
        calls_in(shipped(template, tiles=TILES)) for template in ("extract-sidewalks", "screen-tiles"))

    assert screen.unread is None and screen.most is None
    assert (screen.photo, screen.tiles, screen.zoom) == (extract.photo, extract.tiles, extract.zoom)


def test_both_nodes_give_on_the_tiles_their_code_names_what_they_give_on_a_geotiff(ran):
    """What each node returned, read from the store once its run and the run's
    folder of tiles are gone: the same as on a GeoTIFF of the same pixels."""
    ours, theirs = _made(ran.of_tiles), _made(ran.of_image)

    for name in ("coverage", "sidewalk_polygons", "crossing_polygons", "pedestrian_network", "pedestrian_network_map"):
        assert ours[name].equals(theirs[name]) and ours[name].crs == theirs[name].crs, name
    for name in ("classes", "confidence"):
        with ours[name] as our_raster, theirs[name] as their_raster:
            np.testing.assert_array_equal(our_raster.read(1), their_raster.read(1), err_msg=name)
    assert sorted(ours["coverage"]["tile_id"]) == sorted(TILES)
    imagery = json.loads(ours["provenance"]["recipe"][0])["imagery"]
    assert (imagery["source"], imagery["tiles"]) == (PHOTO, len(TILES))

    our_screen, their_screen = _made(ran.screen_of_tiles), _made(ran.screen_of_image)
    assert our_screen["tiles"].equals(their_screen["tiles"]) and len(our_screen["tiles"]) == len(TILES)
    assert our_screen["screen"]["run_id"][0] == ours["provenance"]["run_id"][0]
    assert our_screen["screen"]["status"][0] == their_screen["screen"]["status"][0]


def test_a_geotiff_gets_to_the_package_as_it_is_from_the_new_code_and_from_the_old(sandbox, photo, ran):
    """The new line of each node's code gives a GeoTIFF back unchanged, so the
    run is the one the code from before that line makes. A dataflow saved with
    that code goes on running."""
    new, old = _made(ran.of_image), _made(_stored(sandbox.run(EXTRACT_BEFORE, photo.image)))
    screened = _made(_stored(sandbox.run(SCREEN_BEFORE, photo.image, ran.of_image)))

    assert new["provenance"].equals(old["provenance"])
    imagery = json.loads(new["provenance"]["recipe"][0])["imagery"]
    assert "tiles" not in imagery
    assert imagery["hash_recipe"] == "RGB values, dataset mask and source metadata in 512-pixel row-major windows"
    for name in ("tiles", "candidates", "screen"):
        assert screened[name].equals(_made(ran.screen_of_image)[name]), name


def test_the_old_code_on_a_photo_of_tiles_says_which_line_it_lacks(sandbox, photo, ran):
    for answer in (sandbox.run(EXTRACT_BEFORE, photo.row), sandbox.run(SCREEN_BEFORE, photo.row, ran.of_tiles)):
        assert answer["output"]["path"] == ""
        assert answer["stderr"].rstrip().endswith(
            "ValueError: Tile2Net reads an RGB GeoTIFF, or the tiles curio_load_tiles gives, and this table is "
            "neither. Pass the input through curio_load_tiles first, as this node's code does when it is new."
        ), answer["stderr"]

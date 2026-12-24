"""Tile2Net's model package, ``model.curio.tile2net@1``: its Extract Sidewalks
and Screen Tiles nodes, its pedestrian network and the screen of its tiles,
offline.

Luiza Melo's tests of her Tile2Net module, of its topology and of its screen
run on the module as the package ships it, ``tile2net_sidewalks``, staged and
imported as a run of the node imports it. The network is a stand-in
(``tests/_support/tiny_tile2net.py``): a fixture session behind the module's
session seam where a test is about the tiles, the lines and the screen, and a
tiny Tile2Net network, saved as Tile2Net's authors saved theirs, where a test
is about the load. No test reads the trained weights or reaches the network.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import json
import logging
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
import shapely
from rasterio.transform import from_origin
from rasterio.windows import Window
from shapely.geometry import LineString

from utk_curio.backend.tests._support import tiny_tile2net
from utk_curio.backend.tests._support.tiny_tile2net import MODULE, PACKAGE, SOURCES, FixtureSession

#: A z19 tile near New York, where her tests place their photos.
TILE_X, TILE_Y = 158647, 194026


@pytest.fixture(scope="module")
def t2n(tmp_path_factory):
    """The package's module, staged into a run's folder and imported by its
    name, as a run of Extract Sidewalks imports it."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("run")
    staged = stage_package_modules([{"root": str(SOURCES), "names": [MODULE]}], str(run))
    assert staged == {"root": "package_modules", "names": [MODULE]}, staged
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module(MODULE)


def _part(t2n, name):
    return importlib.import_module(f"{t2n.__name__}.{name}")


@pytest.fixture
def seg(t2n):
    return _part(t2n, "segmentation")


@pytest.fixture
def city(t2n):
    return _part(t2n, "city_discovery")


@pytest.fixture
def signals(t2n):
    return _part(t2n, "city_signals")


def _transform(seg, tile_x=TILE_X, tile_y=TILE_Y):
    return tiny_tile2net.grid_transform(seg, tile_x, tile_y)


def _striped(seg, tmp_path, width, height, name="rgb.tif"):
    """A photo on the grid, *width* by *height* pixels, gray but for a red
    stripe across each tile row, which the fixture session reads as a
    sidewalk."""
    rgb = np.full((3, height, width), 50, dtype=np.uint8)
    for top in range(0, height, 256):
        rgb[0, top + 120:top + 136] = 255
    valid = np.full((height, width), 255, dtype=np.uint8)
    return tiny_tile2net.write_imagery(tmp_path / name, _transform(seg), rgb, valid)


def _pin(monkeypatch, seg, path):
    """The module's pinned size and digest made those of the file at *path*."""
    monkeypatch.setattr(seg, "MODEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(seg, "MODEL_BYTES", path.stat().st_size)
    return path.parent


# ---------------------------------------------------------------------------
# Extract Sidewalks: the classes, the tiles and the lines
# ---------------------------------------------------------------------------

def test_sidewalk_stitches_across_tiles_and_keeps_nodata(t2n, seg, tmp_path, monkeypatch):
    monkeypatch.setattr(seg, "_session", lambda _: FixtureSession())
    transform = _transform(seg)
    rgb = np.full((3, 1024, 2048), 50, dtype=np.uint8)
    rgb[0, 110:126, 64:1984] = 255
    valid = np.full((1024, 2048), 255, dtype=np.uint8)
    valid[10:20, 10:20] = 0
    imagery = tiny_tile2net.write_imagery(tmp_path / "rgb.tif", transform, rgb, valid)

    with rasterio.open(imagery) as orthophoto:
        layers = t2n.run_tile2net(orthophoto, tmp_path / "tile2net", tmp_path.joinpath)
    with layers["classes"] as classes, layers["confidence"] as confidence:
        assert classes.transform == confidence.transform
        assert classes.shape == (1024, 2048)
        assert classes.nodata == 255 and confidence.nodata == 0
        assert np.all(classes.read(1)[110:126, 1023:1025] == 0)
        assert np.all(classes.read(1)[10:20, 10:20] == 255)
        assert np.all(confidence.read(1)[10:20, 10:20] == 0)
        assert classes.read(1)[0, 0] == 3
        assert confidence.read(1)[0, 0] > 0
    assert len(layers["coverage"]) == 32
    assert layers["coverage"]["vectorized_context"].all()
    assert len(layers["sidewalk_polygons"]) == 1
    assert layers["crossing_polygons"].empty

    seam_x, north = transform * (1024, 0)
    _, south = transform * (1024, 256)
    seam = LineString([(seam_x, south), (seam_x, north)])
    edges = layers["pedestrian_network"].to_crs("EPSG:3857")
    assert edges.geometry.crosses(seam).any()
    assert not edges.geometry.duplicated().any()
    map_edges = layers["pedestrian_network_map"]
    assert map_edges.crs.to_epsg() == 3395
    assert map_edges.geometry.is_valid.all()
    assert (map_edges.geometry.length >= 0.01).all()
    # Each line and polygon a person may fix has an id of its own, and the
    # map's lines carry their network line's.
    assert layers["pedestrian_network"]["segment_id"].is_unique
    assert set(map_edges["segment_id"]) <= set(layers["pedestrian_network"]["segment_id"])
    assert layers["sidewalk_polygons"]["sidewalk_id"].is_unique
    recipe = json.loads(layers["provenance"].iloc[0]["recipe"])
    assert (recipe["inference"]["runtime"], recipe["inference"]["device"]) == ("torch", "cpu")
    assert recipe["inference"]["weights_sha256"] == seg.MODEL_SHA256
    assert recipe["inference"]["context_pixels"] == 1024
    assert recipe["grid"]["padded_tile_bounds"] == [TILE_X, TILE_Y, TILE_X + 8, TILE_Y + 4]
    assert recipe["topology"]["tile2net_commit"]


def test_partial_window_keeps_masks_but_skips_native_vectors(t2n, seg, tmp_path, monkeypatch):
    monkeypatch.setattr(seg, "_session", lambda _: FixtureSession())
    imagery = tiny_tile2net.write_imagery(
        tmp_path / "rgb.tif", _transform(seg), np.full((3, 256, 512), 255, dtype=np.uint8),
        np.full((256, 512), 255, dtype=np.uint8),
    )

    with rasterio.open(imagery) as orthophoto:
        layers = t2n.run_tile2net(orthophoto, tmp_path / "tile2net", tmp_path.joinpath)
    with layers["classes"] as classes, layers["confidence"]:
        pixels = classes.read(1)
        assert pixels.shape == (1024, 1024)
        assert np.all(pixels[:256, :512] == 0)
        assert np.all(pixels[256:, :] == 255)
        assert np.all(pixels[:, 512:] == 255)
    assert len(layers["coverage"]) == 2
    assert not layers["coverage"]["vectorized_context"].any()
    assert layers["sidewalk_polygons"].empty
    assert layers["pedestrian_network"].empty
    assert layers["pedestrian_network_map"].empty


def test_unreferenced_imagery_is_rejected_before_model_load(t2n, tmp_path):
    imagery = tiny_tile2net.write_imagery(
        tmp_path / "no-crs.tif", from_origin(1, 1, 0.3, 0.3),
        np.zeros((3, 30, 30), dtype=np.uint8), np.full((30, 30), 255, dtype=np.uint8), crs=None,
    )
    with rasterio.open(imagery) as orthophoto, pytest.raises(ValueError, match="defined CRS"):
        t2n.run_tile2net(orthophoto, tmp_path / "missing", tmp_path.joinpath)


def test_missing_weights_have_a_setup_error(seg, tmp_path, monkeypatch):
    """No weights in the folder the node is handed, or weights other than
    the pinned ones, each stop the run before anything is loaded."""
    imagery = tiny_tile2net.write_imagery(
        tmp_path / "rgb.tif", from_origin(-7900000, 5250000, 0.3, 0.3),
        np.zeros((3, 30, 30), dtype=np.uint8), np.full((30, 30), 255, dtype=np.uint8),
    )
    folder = tmp_path / "tile2net"
    folder.mkdir()
    with rasterio.open(imagery) as orthophoto:
        for missing in (tmp_path / "missing", folder):
            with pytest.raises(ValueError, match="Install the pinned Tile2Net weights"):
                seg.segment(orthophoto, missing, tmp_path.joinpath)
        (folder / seg.MODEL_FILE).write_bytes(b"four")
        monkeypatch.setattr(seg, "MODEL_BYTES", 4)
        with pytest.raises(ValueError, match="do not match the pinned checksum"):
            seg.segment(orthophoto, folder, tmp_path.joinpath)


def test_city_batches_preserve_seam_and_restore_local_outputs(t2n, seg, tmp_path, monkeypatch):
    """Splitting inference must not split topology or reinterpret uncovered cells."""
    import shutil

    import geopandas as gpd

    city_cache = _part(t2n, "city_cache")
    model = FixtureSession()
    monkeypatch.setattr(seg, "_session", lambda _: model)
    rgb = np.full((3, 1024, 2048), 50, dtype=np.uint8)
    rgb[0, 110:126, 64:1984] = 255
    valid = np.full(rgb.shape[1:], 255, dtype=np.uint8)
    valid[-256:, -256:] = 0
    image = tiny_tile2net.write_imagery(tmp_path / "source.tif", _transform(seg), rgb, valid)
    output, cache, weights = tmp_path / "run", tmp_path / "cache", tmp_path / "tile2net"
    output.mkdir()
    with rasterio.open(image) as source:
        reference = t2n.run_tile2net(source, weights, tmp_path.joinpath)
        monkeypatch.setattr(seg, "MAX_CONTEXTS", 1)
        with pytest.raises(ValueError, match="up to 1 windows"):
            t2n.run_tile2net(source, weights, tmp_path.joinpath)
        result = t2n.run_city_tile2net(source, weights, output.joinpath, checkpoints=cache)
        assert model.calls == 4
        assert len(result["coverage"]) == 31
        assert result["coverage"].coverage_fraction.min() == 1
        assert result["provenance"].equals(reference["provenance"])
        for name in city_cache.RASTERS:
            with result[name] as actual, reference[name] as expected:
                np.testing.assert_array_equal(actual.read(1), expected.read(1))
        for name in city_cache.TABLES:
            if name != "coverage":
                assert result[name].equals(reference[name])
            result[name].to_parquet(output / f"{name}.parquet", index=False)
        # Both verified checkpoints are reused, including across a new session.
        second = t2n.run_city_tile2net(source, weights, tmp_path.joinpath, checkpoints=cache)
        with second["classes"], second["confidence"]:
            assert model.calls == 4
        row = result["provenance"].iloc[0]
        recipe = json.loads(row.recipe)
        (output / "baseline.json").write_text(json.dumps({"run_id": row.run_id, "recipe": recipe}))
        city_cache.write_receipt(output)
        folder = tmp_path / "prepared" / recipe["imagery"]["sha256"]
        shutil.copytree(output, folder)
        monkeypatch.setattr(city_cache, "_verified_model", lambda _: weights)
        restored = t2n.run_city_tile2net(source, weights, tmp_path.joinpath)
        with restored["classes"], restored["confidence"]:
            assert model.calls == 4
            assert restored["provenance"].equals(result["provenance"])
            assert isinstance(restored["coverage"], gpd.GeoDataFrame)
            assert restored["coverage"].tile_id.tolist() == result["coverage"].tile_id.tolist()
        # A baseline prepared before a line got a corner wherever another ends
        # on it is one of another run, and is still restored.
        before = deepcopy(recipe)
        del before["topology"]["corners"]
        earlier = hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest()
        assert earlier != row.run_id
        (folder / "baseline.json").write_text(json.dumps({"run_id": earlier, "recipe": before}))
        city_cache.write_receipt(folder)
        restored = t2n.run_city_tile2net(source, weights, tmp_path.joinpath)
        with restored["classes"], restored["confidence"]:
            assert restored["provenance"]["run_id"].tolist() == [earlier]
        (folder / "tile2net-confidence.tif").write_bytes(b"wrong")
        with pytest.raises(ValueError, match="changed"):
            t2n.run_city_tile2net(source, weights, tmp_path.joinpath)

    # Same extent but different imagery must not silently restore another run.
    rgb[:, 0, 0] = 0
    tiny_tile2net.write_imagery(image, _transform(seg), rgb, valid)
    with rasterio.open(image) as source, pytest.raises(ValueError, match="No prepared baseline"):
        t2n.run_city_tile2net(source, weights, tmp_path.joinpath)
    with rasterio.open(image) as source:
        result = t2n.run_city_tile2net(source, weights, output.joinpath, checkpoints=cache)
        with result["classes"], result["confidence"]:
            assert model.calls == 5


def test_large_city_is_bounded_and_standard_extraction_remains_capped(seg, monkeypatch):
    monkeypatch.setattr(seg, "MAX_CONTEXTS", 2)
    monkeypatch.setattr(seg, "MAX_CITY_BATCHES", 2)
    raster = SimpleNamespace(crs=seg.GRID_CRS, bounds=(0, 0, 16 * seg.TILE_SPAN, 4 * seg.TILE_SPAN))
    assert seg._tile_plan(raster, city=True) == (262144, 262140, 262160, 262144)
    with pytest.raises(ValueError, match="up to 2 windows"):
        seg._tile_plan(raster)
    # A run's own cap, the node's Maximum windows per run, takes the place of
    # the default.
    assert seg._tile_plan(raster, max_contexts=4) == (262144, 262140, 262160, 262144)
    with pytest.raises(ValueError, match="up to 3 windows"):
        seg._tile_plan(raster, max_contexts=3)
    raster.bounds = (0, 0, 17 * seg.TILE_SPAN, 4 * seg.TILE_SPAN)
    with pytest.raises(ValueError, match="up to 2 batches"):
        seg._tile_plan(raster, city=True)


@pytest.mark.parametrize("max_windows", [0, -3, 2.0, True, "8"])
def test_max_windows_is_a_whole_number_of_windows(t2n, tmp_path, max_windows):
    """The node's widget is a count of windows: anything else stops the run
    before the photo is read."""
    with pytest.raises(ValueError, match="whole number of windows"):
        t2n.run_tile2net(None, tmp_path, tmp_path.joinpath, max_windows=max_windows)


def test_max_windows_caps_the_run_it_is_given_to(t2n, seg, tmp_path, monkeypatch):
    """A photo of two windows needs Maximum windows per run at 2 at least."""
    model = FixtureSession()
    monkeypatch.setattr(seg, "_session", lambda _: model)
    imagery = _striped(seg, tmp_path, 2048, 1024)
    with rasterio.open(imagery) as orthophoto:
        with pytest.raises(ValueError, match="needs 2 Tile2Net inference windows.*up to 1 windows"):
            t2n.run_tile2net(orthophoto, tmp_path, tmp_path.joinpath, max_windows=1)
        assert model.calls == 0
        layers = t2n.run_tile2net(orthophoto, tmp_path, tmp_path.joinpath, max_windows=2)
    layers["classes"].close()
    layers["confidence"].close()
    assert model.calls == 2


# ---------------------------------------------------------------------------
# Ids a Map Editor edits by
# ---------------------------------------------------------------------------

def _geometry():
    """Three lines, two sidewalk polygons and a crossing near the Loop."""
    import geopandas as gpd
    from shapely.geometry import box

    west, south = -87.6500, 41.8800
    lines = [
        LineString([(west, south), (west + 0.0005, south)]),
        LineString([(west, south + 0.0004), (west + 0.0005, south + 0.0004)]),
        LineString([(west, south), (west, south + 0.0004)]),
    ]
    network = gpd.GeoDataFrame(
        {"f_type": ["sidewalk", "sidewalk", "crosswalk"], "length_m": [41.4, 41.4, 44.4]}, geometry=lines, crs=4326,
    )
    sidewalks = gpd.GeoDataFrame(
        {"f_type": ["sidewalk", "sidewalk"]},
        geometry=[box(west, south, west + 0.0005, south + 0.00002), box(west, south + 0.0004, west + 0.0005, south + 0.00042)],
        crs=4326,
    )
    crossings = gpd.GeoDataFrame(
        {"f_type": ["crosswalk"]}, geometry=[box(west, south, west + 0.00002, south + 0.0004)], crs=4326,
    )
    return {"pedestrian_network": network, "sidewalk_polygons": sidewalks, "crossing_polygons": crossings}


def test_every_feature_a_map_editor_may_fix_has_an_id_its_shape_gives_it(t2n):
    """Each line gets a ``segment_id``, each sidewalk polygon a
    ``sidewalk_id`` and each crossing a ``crossing_id``, from its shape and
    its type: another run, its rows in another order, gives each the id it
    had, so a Map Editor's edits find their features again."""
    geometry = _geometry()
    first = t2n._with_ids(geometry)
    for layer, column, prefix in (
        ("pedestrian_network", "segment_id", "seg"),
        ("sidewalk_polygons", "sidewalk_id", "sw"),
        ("crossing_polygons", "crossing_id", "cw"),
    ):
        ids = first[layer][column]
        assert list(first[layer].columns)[0] == column
        assert ids.is_unique and ids.str.fullmatch(rf"{prefix}-[0-9a-f]{{12}}").all(), ids.tolist()
        again = t2n._with_ids({key: frame.iloc[::-1].reset_index(drop=True) for key, frame in geometry.items()})
        assert dict(zip(again[layer].geometry.to_wkb(), again[layer][column])) == dict(
            zip(first[layer].geometry.to_wkb(), ids)
        )
    assert "segment_id" not in geometry["pedestrian_network"].columns


def test_a_repeated_line_and_a_line_in_parts_each_keep_ids_of_their_own(t2n):
    """A shape that repeats takes ``-2`` after its id; a line in several parts
    becomes a row a part, each with its own length and id."""
    import geopandas as gpd
    import pandas as pd
    from pyproj import Geod
    from shapely.geometry import MultiLineString

    geometry = _geometry()
    network = geometry["pedestrian_network"]
    twice = t2n._with_ids({**geometry, "pedestrian_network": pd.concat([network, network.iloc[[0]]], ignore_index=True)})
    ids = twice["pedestrian_network"]["segment_id"].tolist()
    assert ids[3] == f"{ids[0]}-2" and len(set(ids)) == 4

    first, second = network.geometry.iloc[0], network.geometry.iloc[1]
    parts = t2n._with_ids({**geometry, "pedestrian_network": gpd.GeoDataFrame(
        {"f_type": ["sidewalk"], "length_m": [99.0]}, geometry=[MultiLineString([first, second])], crs=4326,
    )})["pedestrian_network"]
    geod = Geod(ellps="WGS84")
    assert parts.geom_type.tolist() == ["LineString", "LineString"]
    assert parts["segment_id"].is_unique
    assert parts["length_m"].tolist() == [geod.geometry_length(first), geod.geometry_length(second)]


def test_a_line_gets_a_corner_at_each_end_on_it_and_keeps_its_id_and_its_place(t2n):
    """A sidewalk with a side over a kilometre long and a bend. Two connections
    end on that side, the farther one first, and each end is a corner of it,
    in its place along it, though in degrees the side passes a centimetre
    beside them. A third ends at the bend, a corner already, and a path that
    crosses the sidewalk ends nowhere on it: neither gives it a corner. Its id
    is the one it has alone, so an edit made before a connection came to end
    on it finds it."""
    import geopandas as gpd

    x, y = -9_759_000, 5_142_000
    drawn = gpd.GeoDataFrame({"f_type": ["sidewalk", *["sidewalk_connection"] * 3, "crosswalk"], "length_m": 1.0}, geometry=[
        LineString([(x, y), (x + 1200, y + 1200), (x + 1260, y + 1200)]),
        LineString([(x + 800, y + 800), (x + 808, y + 800)]),
        LineString([(x + 328, y + 320), (x + 320, y + 320)]),
        LineString([(x + 1200, y + 1208), (x + 1200, y + 1200)]),
        LineString([(x + 495, y + 500), (x + 505, y + 500)]),
    ], crs=3857).to_crs(4326)
    sidewalk, far, near, *_ = drawn.geometry

    network = t2n._with_ids({**_geometry(), "pedestrian_network": drawn})["pedestrian_network"]
    start, bend, stop = sidewalk.coords
    assert list(network.geometry.iloc[0].coords) == [start, near.coords[-1], far.coords[0], bend, stop]
    assert network.geometry.iloc[1:].tolist() == drawn.geometry.iloc[1:].tolist()
    alone = t2n._with_ids({**_geometry(), "pedestrian_network": drawn.iloc[[0]]})["pedestrian_network"]
    assert alone.geometry.tolist() == [sidewalk]
    assert alone["segment_id"].tolist() == network["segment_id"].tolist()[:1]


# ---------------------------------------------------------------------------
# Topology: Tile2Net's PedNet on the stitched contexts
# ---------------------------------------------------------------------------

@pytest.fixture
def topology(t2n, seg):
    return _part(t2n, "topology").build_geometry, _transform(seg, 134469, 194848)


def test_native_pednet_connects_crosswalks_to_sidewalks(topology):
    build_geometry, transform = topology
    classes = np.full((1024, 1024), 3, dtype=np.uint8)
    classes[70:80, 20:480] = 0
    classes[160:170, 20:480] = 0
    classes[91:147, 145:155] = 2
    classes[300:400, 40:140] = 255

    geometry = build_geometry(classes, transform, "EPSG:3857")
    assert len(geometry["sidewalk_polygons"]) == 2
    assert len(geometry["crossing_polygons"]) == 1
    network = geometry["pedestrian_network"]
    assert network.f_type.tolist() == ["crosswalk", "sidewalk_connection", "sidewalk_connection", "sidewalk", "sidewalk"]
    assert network[network.f_type == "sidewalk_connection"].length_m.between(0.1, 12).all()
    assert all(frame.crs.to_epsg() == 4326 for frame in geometry.values())


def _parts(count, pairs):
    """How many parts *count* lines are in, joined two by two as *pairs* says."""
    import networkx as nx

    graph = nx.Graph()
    graph.add_nodes_from(range(count))
    graph.add_edges_from(pairs)
    return nx.number_connected_components(graph)


def _sharing_a_corner(frame):
    """The pairs of lines that hold one point as a corner, to the last digit."""
    holders: dict = {}
    for index, line in enumerate(frame.geometry):
        for corner in line.coords:
            holders.setdefault(corner, []).append(index)
    return [(lines[0], other) for lines in holders.values() for other in lines]


def _ends_on_lines(frame):
    """Each end that lies on a line, within the 5 cm network.check takes for
    *on*: the line it is an end of, its point and the line it lies on."""
    lines = frame.geometry.to_numpy()
    metric = frame.geometry.to_crs(frame.estimate_utm_crs()).to_numpy()
    tree = shapely.STRtree(metric)
    return [
        (one, lines[one].coords[at], other)
        for at in (0, -1)
        for one, other in tree.query(shapely.get_point(metric, at), predicate="dwithin", distance=0.05).T.tolist()
    ]


def test_every_end_on_a_line_of_either_network_is_a_corner_of_it(t2n, topology, tmp_path):
    """Tile2Net ends a connection on a sidewalk and gives the sidewalk no
    corner there, so no route, which turns only at a corner two lines share,
    could pass. In the network a run returns, and in its copy for the map,
    rounded to a centimetre, joining lines that share a corner gives the one
    part that joining lines that touch gives, and network.check finds no line
    that others end on with no corner there."""
    build_geometry, transform = topology
    classes = np.full((1024, 1024), 3, dtype=np.uint8)
    classes[70:80, 20:480] = 0
    classes[160:170, 20:480] = 0
    for left in (145, 300, 466):
        classes[91:147, left:left + 10] = 2
    drawn = build_geometry(classes, transform, "EPSG:3857")["pedestrian_network"]
    # As Tile2Net draws it: each crosswalk with its two connections, and each sidewalk alone.
    assert _parts(len(drawn), _sharing_a_corner(drawn)) == 5

    raster = tmp_path / "classes.tif"
    with rasterio.open(raster, "w", driver="GTiff", width=1024, height=1024, count=1, dtype="uint8",
                       crs="EPSG:3857", transform=transform, nodata=255) as out:
        out.write(classes, 1)
    layers = t2n._assemble(SimpleNamespace(
        classes_path=raster, confidence_path=raster, skipped_contexts=(), provenance={"run_id": "made"}, tiles=None,
    ))
    layers["classes"].close()
    layers["confidence"].close()
    for name in ("pedestrian_network", "pedestrian_network_map"):
        network = layers[name]
        on = _ends_on_lines(network)
        assert [(one, other) for one, end, other in on if end not in network.geometry.iloc[other].coords] == [], name
        assert _parts(len(network), _sharing_a_corner(network)) == _parts(len(network), [(a, b) for a, _, b in on]) == 1

        from utk_curio.sandbox.util import network_check

        found = network_check.problems(network_check.Network(network.geometry.to_numpy(), network.crs), 3)["problems"]
        assert [problem for problem in found if problem["kind"] == "touch"] == [], name
    assert layers["pedestrian_network"]["length_m"].tolist() == drawn["length_m"].tolist()


def test_a_map_draws_every_area_a_run_hands_on(t2n, seg, tmp_path, monkeypatch):
    """An Autark map rounds an area's corners to 1e-7 of a degree, then to a
    centimetre of EPSG:3395, and draws no layer that holds an area with
    nothing left. A sliver Tile2Net cut in Chicago's West Loop, 1.3 cm2, goes,
    and a crossing 4 mm wide at its middle comes in the two parts beside it.
    Every other area lies where it was, to the centimetre, and each has the
    id its shape gave it before."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Polygon, box

    x, y = -9_757_000, 5_117_000
    pinched = shapely.unary_union([
        box(x, y, x + 3, y + 8), box(x + 1, y + 8, x + 1.004, y + 9), box(x, y + 9, x + 3, y + 17),
    ])
    sliver = Polygon([
        (-87.6727250838573, 41.87948479623803), (-87.67272508768747, 41.87948484536176),
        (-87.67272450662476, 41.87948480771653),
    ])
    drawn = _geometry()
    for name, kind, shape, crs in (
        ("sidewalk_polygons", "sidewalk", sliver, 4326), ("crossing_polygons", "crosswalk", pinched, 3395),
    ):
        first = gpd.GeoDataFrame({"f_type": [kind]}, geometry=[shape], crs=crs).to_crs(4326)
        drawn[name] = pd.concat([first, drawn[name]], ignore_index=True)
    expected = t2n._with_ids(drawn)
    expected["sidewalk_polygons"] = expected["sidewalk_polygons"].drop(index=0).reset_index(drop=True)

    monkeypatch.setattr(seg, "_session", lambda _: FixtureSession())
    monkeypatch.setattr(t2n, "build_geometry", lambda *args, **kwargs: drawn)
    with rasterio.open(_striped(seg, tmp_path, 1024, 1024)) as orthophoto:
        layers = t2n.run_tile2net(orthophoto, tmp_path, tmp_path.joinpath)
    layers["classes"].close()
    layers["confidence"].close()
    for name in ("sidewalk_polygons", "crossing_polygons"):
        areas, before = layers[name], expected[name]
        assert areas.drop(columns="geometry").equals(before.drop(columns="geometry")), name
        assert areas.crs == before.crs, name
        moved = areas.geometry.to_crs(3395).bounds - before.geometry.to_crs(3395).bounds
        assert moved.abs().to_numpy().max() < 0.01, name
        on_the_page = areas.geometry.transform(lambda xy: np.round(xy, 7)).to_crs(3395)
        assert on_the_page.transform(lambda xy: np.round(xy, 2)).is_valid.all(), name
    assert layers["crossing_polygons"].geom_type.tolist() == ["MultiPolygon", "Polygon"]


def test_an_area_that_crosses_itself_in_degrees_fails_no_run(t2n):
    """Tile2Net's steps can draw an area that touches itself at a point. It is
    valid in metres and can cross itself in degrees, by a billionth of a square
    metre, and GEOS refuses to round some of those: this one, which those steps
    drew from noise, failed a run as it ended. It comes whole, and a map draws it."""
    import geopandas as gpd
    from shapely.geometry import Polygon

    areas = gpd.GeoDataFrame({"crossing_id": ["cw-1"]}, geometry=[Polygon([
        (-87.644791222, 41.879444105), (-87.644770965, 41.879433332), (-87.644756693, 41.879436874),
        (-87.644776913, 41.879443695), (-87.644724486, 41.879449272), (-87.644755500, 41.879445973),
        (-87.644756973, 41.879426562), (-87.644776172, 41.879428604), (-87.644784322, 41.879418492),
        (-87.644796135, 41.879425088), (-87.644779748, 41.879429155),
    ])], crs=4326)
    assert not areas.is_valid.any()
    drawn = t2n._drawable(areas)
    assert drawn["crossing_id"].tolist() == ["cw-1"]
    plane = drawn.geometry.to_crs(3395)
    assert plane.area.tolist() == pytest.approx(areas.to_crs(3395).area.tolist(), rel=0.01)
    assert drawn.is_valid.all() and plane.set_precision(0.01).is_valid.all()


def test_tiles_are_polygonized_per_context_before_regional_merge(topology):
    build_geometry, transform = topology
    classes = np.full((1024, 2048), 3, dtype=np.uint8)
    # Tile.map_features removes each pixel polygon smaller than 20 px².
    # Each half of this speck is 18 px² on its own side of a context boundary.
    classes[400:406, 1021:1027] = 0
    geometry = build_geometry(classes, transform, "EPSG:3857")
    assert geometry["sidewalk_polygons"].empty
    assert geometry["pedestrian_network"].empty

    # The same shape inside a stitched context is large enough to survive.
    classes[400:406, 1100:1106] = 0
    geometry = build_geometry(classes, transform, "EPSG:3857")
    assert len(geometry["sidewalk_polygons"]) == 1
    assert geometry["pedestrian_network"].empty

    geometry = build_geometry(classes, transform, "EPSG:3857", skipped_contexts=[(1024, 0)])
    assert all(frame.empty for frame in geometry.values())


def test_pednet_uses_native_degree_two_cleanup_for_odd_segments(t2n):
    import geopandas as gpd

    remove_false_nodes = _part(t2n, "pednet.geometry").remove_false_nodes
    # The pinned routine partitions three degree-two candidates into one
    # section, removes the input candidates and merges the section's first pair.
    chain = gpd.GeoDataFrame(
        geometry=[LineString([(x, 0), (x + 1, 0)]) for x in range(3)], crs=3857,
    )
    cleaned = remove_false_nodes(chain)
    assert len(cleaned) == 1
    assert cleaned.geometry.iloc[0].equals(LineString([(0, 0), (1, 0), (2, 0)]))


def test_degenerate_pednet_edge_is_omitted_from_publication(t2n, topology, monkeypatch):
    import geopandas as gpd

    pednet = _part(t2n, "pednet.network").PedNet
    build_geometry, transform = topology
    origin = (-87.65823395402501, 41.88439632671297)
    collapsed = LineString([origin, (np.nextafter(origin[0], -np.inf), origin[1])])
    sidewalk = LineString([origin, (-87.6582, origin[1])])
    network = gpd.GeoDataFrame(geometry=[collapsed, sidewalk], crs=4326)
    monkeypatch.setattr(pednet, "convert_whole_poly2line", lambda _: network)

    classes = np.full((1024, 1024), 3, dtype=np.uint8)
    published = build_geometry(classes, transform, "EPSG:3857")["pedestrian_network"]
    assert published.geometry.tolist() == [sidewalk]


def test_a_failed_sidewalk_cleanup_keeps_the_lines_and_an_interrupt_stops_the_run(t2n, topology, monkeypatch, caplog):
    network = _part(t2n, "pednet.network")
    build_geometry, transform = topology
    classes = np.full((1024, 1024), 3, dtype=np.uint8)
    classes[70:80, 20:480] = 0
    classes[160:170, 20:480] = 0

    def fails(_lines):
        raise RuntimeError("a cleanup that fails")

    monkeypatch.setattr(network, "clean_deadend_dangles", fails)
    with caplog.at_level(logging.WARNING, logger=network.__name__):
        kept = build_geometry(classes, transform, "EPSG:3857")["pedestrian_network"]
    assert kept.f_type.tolist() == ["sidewalk", "sidewalk"]
    assert kept.length_m.between(100, 105).all()
    assert [record.getMessage() for record in caplog.records if record.name == network.__name__] == [
        "PedNet retained unsnapped sidewalks because their cleanup failed: a cleanup that fails",
    ]

    # An interrupt is no failure of the cleanup: it stops the run.
    class Interrupt(BaseException):
        pass

    def interrupted(_lines):
        raise Interrupt()

    monkeypatch.setattr(network, "clean_deadend_dangles", interrupted)
    with pytest.raises(Interrupt):
        build_geometry(classes, transform, "EPSG:3857")


# ---------------------------------------------------------------------------
# The screen of every tile
# ---------------------------------------------------------------------------

def frame(size):
    return {
        (x, y): {
            "tileId": f"{x}_{y}",
            "id": f"T{x}_{y}",
            "sector": str(x // 12),
            "uncertainPixels": x * size + y,
            "point": (45, 80),
            "reason": None,
        }
        for x in range(1, size + 1)
        for y in range(1, size + 1)
    }


def test_frame_excludes_entire_context_and_balances_bands(city):
    rows = frame(78)
    rows[4, 5]["uncertainPixels"] = -1
    plan, checks, explore, stream = city.partition(rows, (1, 1), ["7_8"], 709)
    assert len(checks) == 6 and len(explore) == 108 and len(stream) >= 252
    assert plan["explorationBands"] == {"easy": 36, "medium": 36, "hard": 36}
    assert plan["formalCapacity"]
    assert [
        len(plan["order"][k]) for k in ("development", "audit", "confirmation")
    ] == [36, 96, 36]
    covered = {"7_8", "4_5"}
    for part in plan["order"].values():
        for tile in part:
            x, y = map(int, tile.split("_"))
            context = {f"{i}_{j}" for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1)}
            assert not context & covered
            covered |= context
    # Signal values do not affect the eligibility, block order or check sample.
    for row in rows.values():
        row["signals"] = ["hidden"]
    assert city.partition(dict(reversed(rows.items())), (1, 1), ["7_8"], 709)[0] == plan


def test_capacity_uses_best_lattice_and_keeps_seven_blocks(city):
    rows = frame(10)
    for (x, y), row in rows.items():
        if x % 3 != 0 or y % 3 != 2 or x == 3 and y in (2, 5):
            row["reason"] = "no interior sidewalk mask"
    plan, checks, explore, stream = city.partition(rows, (1, 1), [], 709)
    lattice = plan["lattice"]
    assert lattice["offset"] == [1, 0] and len(lattice["capacity"]) == 9
    assert lattice["capacity"]["1,0"] == plan["frameBlocks"] == 7
    assert len(checks) == 6 and len(explore) == 1 and not stream
    assert not plan["formalCapacity"]
    with pytest.raises(ValueError, match="at least 7 whole blocks of 3 by 3 tiles with sidewalks, and this area has 6"):
        city.partition(rows, (1, 1), ["3_8"], 709)
    with pytest.raises(ValueError, match="array"):
        city.partition(rows, (1, 1), {"7_8": "manual answer"}, 709)
    plan = city.partition(frame(11), (1, 1), [], 709)[0]
    assert len(set(plan["lattice"]["capacity"].values())) == 1
    assert plan["lattice"]["offset"] == [0, 0]


def example(signal, i, exposed=False, flagged=False, pending=False):
    return {
        "id": f"T{i}",
        "tileId": f"100_{i + 1}",
        "sector": "north",
        "quality": "normal",
        "block": str(i),
        "band": "hard",
        "point": (61, 95),
        "signals": None if pending else [signal] if flagged else [],
        "relations": ["Fork"] if exposed else [],
        "reason": "unresolved" if pending else None,
        "uncertainPixels": 1000,
        "sidewalkPixels": 1200,
    }


def passthrough(row):
    return row


def test_seq_reset_and_undisclosed_cases(city, signals):
    signal = signals.SIGNAL
    initial = [example(signal, i, i < 2, i < 2) for i in range(108)]
    stream = [example(signal, 108, pending=True), example(signal, 109), example(signal, 110, True, True)]
    stream += [example(signal, i) for i in range(111, 300)]
    visited = []

    def measure(row):
        visited.append(row["id"])
        return row

    snapshot = city.discover(initial, stream, measure)
    assert len(visited) == 111 + 107
    assert snapshot["stopReason"] == "screening boundary reached"
    assert snapshot["saturation"] == "unestablished"
    a, b = snapshot["attempts"]
    assert (a["boundary"], a["zeros"], a["unresolved"]) == (86, 1, 1)
    assert b["catalogue"] == a["new"] and len(a["new"]) == 1
    assert (b["boundary"], b["zeros"]) == (107, 107)
    assert snapshot["assessed"] == 217
    frozen = deepcopy(snapshot)
    rows = [
        example(signal, 310, True, True),
        example(signal, 311, True),
        example(signal, 312),
        example(signal, 313, True, True, True),
    ]
    report, table, plan = city.project(
        "run", "packet", snapshot, rows, rows[:1], passthrough
    )
    assert report["auditIds"] == ["T310"] and plan["cases"][0]["anchorPixel"] == [
        189,
        223,
    ]
    (candidate,) = report["candidates"]
    assert candidate["comparison"] == {"with": 3, "without": 0, "pairs": 3}
    assert candidate["caseIds"] == ["T310", "T311"]
    assert [r["flaggedCandidateIds"] for r in table["tiles"]] == [
        [candidate["id"]],
        [],
        [],
        [],
    ]
    assert [r["assessable"] for r in table["tiles"]] == [True, True, True, False]
    assert not table["tiles"][-1]["candidateIds"] and snapshot == frozen


def test_reversed_matching_guard_and_budget(city, signals):
    signal = signals.SIGNAL
    assessed = [example(signal, i, i < 3, i < 3 or i >= 6) for i in range(9)]
    assert city.mine(assessed, 3) and not city.proposals(assessed)
    small = city.discover(assessed, [], passthrough)
    assert small["stopReason"] == "insufficient exploration blocks"
    initial = [example(signal, i) for i in range(108)]
    stream = [example(signal, i, pending=True) for i in range(108, 400)]
    result = city.discover(initial, stream, passthrough)
    assert result["stopReason"] == "budget exhausted"
    assert len(result["discovery"]) == 360 and not result["patterns"]
    assert result["attempts"][0]["zeros"] == 0


def test_boundaries_and_risks_match_the_protocol(t2n):
    stats = _part(t2n, "sidewalk_stats")
    attempts = range(1, 6)
    boundaries = [stats.attempt_boundary(j) for j in attempts]
    risks = [stats.attempt_risk(j) for j in attempts]
    assert boundaries == [86, 107, 121, 131, 139]
    assert [round(risk * 100, 3) for risk in risks] == [1.25, 0.417, 0.208, 0.125, 0.083]
    for boundary, risk in zip(boundaries, risks):  # each boundary is the smallest n with (1 - delta)^n <= alpha_j
        assert 0.95 ** boundary <= risk < 0.95 ** (boundary - 1)
    assert sum(stats.attempt_risk(j) for j in range(1, 10_000)) == pytest.approx(0.025, rel=1e-3)


def test_mask_arms_and_line_signal(signals, tmp_path):
    shape = (256, 256)
    codes = np.full(shape, 3, dtype=np.uint8)
    codes[125:132, :] = 0
    rgb = np.full((3, *shape), 128, dtype=np.uint8)
    rgb[1, :125] = 200
    row = dict(tileId="100_200", scale=0.25, point=(128, 128), reason=None)
    spec = dict(
        driver="GTiff",
        dtype="uint8",
        width=256,
        height=256,
        transform=rasterio.transform.from_origin(0, 64, 0.25, 0.25),
    )
    with (
        rasterio.open(tmp_path / "rgb.tif", "w+", count=3, **spec) as image,
        rasterio.open(tmp_path / "codes.tif", "w+", count=1, **spec) as classes,
    ):
        classes.write(codes, 1)
        image.write(rgb)
        lines = shapely.STRtree([shapely.LineString([(0, 32), (64, 32)])])
        close = signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))
        far = signals.observe(
            row, image, classes, [1, 2, 3], shapely.STRtree([]), (100, 200)
        )
        assert "Green" in close["relations"] and close["relations"] == far["relations"]
        assert close["unsupportedPixels"] == 0 and not close["signals"]
        assert far["unsupportedPixels"] == far["stripPixels"] and far["signals"] == [
            signals.SIGNAL
        ]
        codes[:132, 125:132] = 0
        classes.write(codes, 1)
        fork = signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))
        assert "Fork" in fork["relations"]
        codes.fill(3)
        codes[128, 128] = 0
        classes.write(codes, 1)
        assert (
            signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))[
                "signals"
            ]
            is None
        )


def test_the_screen_tables_every_tile_of_an_extraction_in_one_call(t2n, seg, tmp_path, monkeypatch):
    """``screen_tiles`` on what Extract Sidewalks returned: one row per tile
    in EPSG:3395, by ``tile_id``, the run's status, and the same tables each
    time the seed is the same. A photo of 12 by 8 tiles holds eight 3 by 3
    blocks, too few to explore, so no candidate is named."""
    monkeypatch.setattr(seg, "_session", lambda _: FixtureSession())
    imagery = _striped(seg, tmp_path, 3072, 2048)
    output = tmp_path / "run"
    output.mkdir()
    with rasterio.open(imagery) as orthophoto:
        extraction = t2n.run_tile2net(orthophoto, tmp_path / "tile2net", output.joinpath)
        screened = t2n.screen_tiles(orthophoto, extraction)
        again = t2n.screen_tiles(orthophoto, extraction)
    tiles = screened["tiles"]
    assert set(screened) == {"tiles", "candidates", "screen"}
    assert tiles.crs.to_epsg() == 3395
    assert list(tiles.columns) == [
        "tile_id", "case_id", "sidewalk_pixels", "uncertain_pixels", "unresolved", "reason",
        "strip_pixels", "unsupported_pixels", "flagged", "geometry",
    ]
    assert tiles["tile_id"].tolist() == [
        f"19/{x}/{y}" for y in range(TILE_Y, TILE_Y + 8) for x in range(TILE_X, TILE_X + 12)
    ]
    assert (tiles["unresolved"] == 0).all() and (tiles["sidewalk_pixels"] > 0).all()
    assert screened["candidates"].empty
    status = screened["screen"].iloc[0]
    assert "insufficient exploration blocks" in status["status"]
    assert status["audit_ids"] == "A01, A02, A03, A04, A05, A06"
    assert screened["screen"].equals(again["screen"]) and tiles.equals(again["tiles"])

    # Another photo is refused: the screen reads the one the extraction read.
    other = _striped(seg, tmp_path, 3072, 2048, name="other.tif")
    with rasterio.open(other, "r+") as changed:
        changed.write(np.zeros((3, 1, 1), dtype=np.uint8), window=Window(0, 0, 1, 1))
    with rasterio.open(other) as orthophoto, pytest.raises(ValueError, match="against this extraction"):
        t2n.screen_tiles(orthophoto, extraction)
    extraction["classes"].close()
    extraction["confidence"].close()


def test_the_screen_tiles_node_screens_the_photo_on_its_first_circle_and_the_extraction_on_its_second(
        t2n, seg, tmp_path, monkeypatch):
    """The Screen Tiles node's code, its widgets written in as a run writes
    them, run as the sandbox runs a node of two circles: the photo on the
    first, Extract Sidewalks' dict on the second. At its widgets' defaults it
    gives the tables ``screen_tiles`` gives. A tile left out by its
    ``tile_id`` is left out as by ``x_y`` at zoom 19, which changes the
    screen, and an entry that names no tile is refused."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.collections import make_collection_helpers
    from utk_curio.sandbox.util.input_names import call_as_node

    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in manifest["templates"] if t["id"] == "screen-tiles"]
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")

    def node(orthophoto, extraction, **values):
        widgets = [{**w, "value": values[w["name"]]} if w["name"] in values else w for w in template["widgets"]]
        code, problems = resolve_references(source, widgets)
        assert problems == [], problems
        body = "\n".join("    " + line for line in code.splitlines())
        return call_as_node(body, make_collection_helpers(None, {}, None), [orthophoto, extraction], [0, 1])

    monkeypatch.setattr(seg, "_session", lambda _: FixtureSession())
    imagery = _striped(seg, tmp_path, 3072, 2048)
    output = tmp_path / "run"
    output.mkdir()
    with rasterio.open(imagery) as orthophoto:
        extraction = t2n.run_tile2net(orthophoto, tmp_path / "tile2net", output.joinpath)
        screened = node(orthophoto, extraction)
        called = t2n.screen_tiles(orthophoto, extraction)
        # The corner tile, left out with its neighbors.
        by_id = node(orthophoto, extraction, excluded=[f"19/{TILE_X}/{TILE_Y}"])
        by_grid = node(orthophoto, extraction, excluded=[f"{TILE_X}_{TILE_Y}"])
        with pytest.raises(ValueError, match="JSON array of excluded z19 x_y strings"):
            node(orthophoto, extraction, excluded=["19-1-2"])
    assert set(screened) == {"tiles", "candidates", "screen"}
    for key in ("tiles", "candidates", "screen"):
        assert screened[key].equals(called[key]), key
        assert by_id[key].equals(by_grid[key]), key
    assert not by_id["screen"].equals(screened["screen"])
    extraction["classes"].close()
    extraction["confidence"].close()


def test_each_candidate_is_a_column_of_the_tiles_titled_once(city):
    """A candidate's column takes its title, with `` (2)`` and on when another
    candidate or one of the table's own columns has it; a tile that could not
    be measured holds -1 in each."""
    import geopandas as gpd
    from shapely.geometry import box

    coverage = gpd.GeoDataFrame(
        {"tile_id": ["19/1/2", "19/2/2"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=3857,
    )

    def candidate(key, title):
        return {
            "id": key, "title": title, "condition": "Tree canopy", "discrepancy": "Missing or broken", "blocks": 3,
            "caseIds": ["T1"], "comparison": {"with": 3, "without": 0, "pairs": 3},
        }

    def tile(tile_id, assessable, ids):
        return {
            "tileId": tile_id, "caseId": "T1", "assessable": assessable, "sidewalkPixels": 10,
            "uncertainPixels": 2, "unresolved": None if assessable else "incomplete raster", "stripPixels": 5,
            "unsupportedPixels": 1, "candidateIds": ids, "flaggedCandidateIds": ids[:1],
        }

    report = {
        "runId": "run", "snapshot": "snapshot", "status": "Pilot", "auditIds": ["A01"],
        "candidates": [candidate("c1", "Shaded"), candidate("c2", "Shaded"), candidate("c3", "flagged")],
    }
    table = {"tiles": [tile("1_2", True, ["c1", "c3"]), tile("2_2", False, [])], "unresolved": {"incomplete raster": 1}}
    out = city._outputs(report, table, coverage)
    tiles = out["tiles"]
    titles = ["Shaded", "Shaded (2)", "flagged (2)"]
    assert list(tiles.columns)[-4:] == [*titles, "geometry"]
    assert tiles[titles].values.tolist() == [[1, 0, 1], [-1, -1, -1]]
    assert tiles["flagged"].tolist() == [1, 0] and tiles["unresolved"].tolist() == [0, 1]
    assert out["candidates"]["title"].tolist() == titles
    assert out["screen"].iloc[0]["unresolved"] == '{"incomplete raster": 1}'


# ---------------------------------------------------------------------------
# The weights: what the module loads, and how
# ---------------------------------------------------------------------------

def test_the_weights_the_module_checks_are_the_ones_its_manifest_fetches(seg):
    """The file, size and digest the module checks before it loads the
    weights are those the manifest's ``fetch`` downloads. The manifest names
    torch with no version, as SAM 3's does, so the CUDA builds Curio's images
    hold stay (``test_ci_requirements.py``); the module refuses a torch older
    than its load needs before it reads the file."""
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    model = manifest["model"]
    (fetched,) = model["fetch"]["files"]
    assert (fetched["path"], fetched["size"], fetched["sha256"]) == (seg.MODEL_FILE, seg.MODEL_BYTES, seg.MODEL_SHA256)
    assert model["sizeBytes"] == seg.MODEL_BYTES and model["runtime"] == "torch"
    assert model["labels"] == list(seg.CLASSES)
    assert manifest["dependencies"]["python"]["torch"] == ""
    assert seg.MIN_TORCH == (2, 6)


def test_the_network_the_package_builds_holds_the_trained_checkpoints_weights_by_name_and_shape(t2n):
    """The network the package's settings build has the weights the trained
    checkpoint holds, each by its name and shape, which is what lets the
    checkpoint load into it strictly. Built with random weights."""
    network = _part(t2n, "network.ocrnet").HRNet_Mscale(num_classes=4, criterion=None)
    assert tiny_tile2net.state_digest(network.state_dict()) == (
        tiny_tile2net.STATE_DIGEST, tiny_tile2net.STATE_ENTRIES, tiny_tile2net.STATE_NUMBERS,
    )


def _tiny_network(t2n, monkeypatch):
    tiny_tile2net.narrow(monkeypatch, _part(t2n, "network.config").cfg)
    return _part(t2n, "network.ocrnet").HRNet_Mscale(num_classes=4, criterion=None).eval()


def test_a_checkpoint_saved_as_tile2nets_loads_weights_only_and_runs_as_its_network(t2n, seg, tmp_path, monkeypatch):
    """A checkpoint in the shape of Tile2Net's, its float32 score beside its
    weights, loads with ``weights_only=True`` into the package's network,
    every weight as it was saved, and the session's scores for an RGB window
    are that network's."""
    import torch

    network = _tiny_network(t2n, monkeypatch)
    (tmp_path / "tile2net").mkdir()
    folder = _pin(monkeypatch, seg, tiny_tile2net.save_checkpoint(tmp_path / "tile2net" / seg.MODEL_FILE, network))
    session = seg._session(folder)
    loaded = session._network.state_dict()
    assert loaded.keys() == network.state_dict().keys()
    assert all(torch.equal(loaded[name].cpu(), value) for name, value in network.state_dict().items())

    rgb = np.random.default_rng(0).random((1, 3, 1024, 1024), dtype=np.float32)
    (logits,) = session.run(["logits"], {"rgb": rgb})
    assert logits.shape == (1, 4, 1024, 1024) and logits.dtype == np.float32
    cfg = _part(t2n, "network.config").cfg
    mean = torch.tensor(cfg.DATASET.MEAN).view(1, 3, 1, 1)
    std = torch.tensor(cfg.DATASET.STD).view(1, 3, 1, 1)
    with torch.inference_mode():
        expected = network.to(session.device)({"images": ((torch.from_numpy(rgb) - mean) / std).to(session.device)})
    np.testing.assert_allclose(logits, expected["pred"].float().cpu().numpy(), rtol=1e-5, atol=1e-6)
    with pytest.raises(ValueError, match="one 1,024-pixel RGB window"):
        session.run(["logits"], {"rgb": rgb.astype(np.float64)})


class _Planted:
    """An object whose load would call ``print``: what a weights-only load refuses."""

    def __reduce__(self):
        return (print, ("a planted call ran",))


@pytest.mark.parametrize("entry", [
    pytest.param({"note": _Planted()}, id="a-planted-call"),
    pytest.param({"__metric": np.float64(0.5)}, id="a-float64-score"),
    pytest.param({"epoch": np.int64(3)}, id="an-int64-epoch"),
])
def test_a_checkpoint_holding_anything_else_is_refused_and_nothing_in_it_runs(
    t2n, seg, tmp_path, monkeypatch, capfd, entry,
):
    """Beside its weights, a checkpoint may hold its float32 score and plain
    values: a call, or a number of another kind, stops the load before
    anything in the file runs, its digest pinned or not."""
    network = _tiny_network(t2n, monkeypatch)
    (tmp_path / "tile2net").mkdir()
    folder = _pin(monkeypatch, seg, tiny_tile2net.save_checkpoint(
        tmp_path / "tile2net" / seg.MODEL_FILE, network, **entry,
    ))
    with pytest.raises(ValueError, match="holds something other than the network's weights"):
        seg._session(folder)
    assert "a planted call ran" not in capfd.readouterr().out


def test_the_load_allows_only_the_scores_dtype_and_a_reader_of_float32_numbers(seg):
    """What the weights-only load may name besides tensors: the dtype of the
    checkpoint's score, and, under the names numpy pickles a number by, the
    module's own reader, which builds a float32 number and nothing else."""
    entries = seg._checkpoint_globals()
    assert [entry for entry in entries if not isinstance(entry, tuple)] == [np.dtype, np.dtypes.Float32DType]
    assert [entry for entry in entries if isinstance(entry, tuple)] == [
        (seg._float32_number, "numpy.core.multiarray.scalar"),
        (seg._float32_number, "numpy._core.multiarray.scalar"),
    ]
    number = seg._float32_number(np.dtype("float32"), np.float32(0.75).tobytes())
    assert number == np.float32(0.75) and number.dtype == np.float32
    for dtype, data in (
        (np.dtype("float64"), bytes(8)), (np.dtype("int32"), bytes(4)), (np.dtype(object), bytes(8)),
        (np.dtype("float32"), bytes(8)), (np.dtype("float32"), "abcd"), ("float32", bytes(4)),
    ):
        with pytest.raises(ValueError, match="other than a float32 number"):
            seg._float32_number(dtype, data)


def test_a_torch_without_the_scoped_allowlist_is_refused_before_the_file_is_read(seg, tmp_path, monkeypatch):
    import torch

    monkeypatch.setattr(torch, "__version__", "2.5.1")
    with pytest.raises(ValueError, match=r"torch 2\.6 or later; this Curio has torch 2\.5\.1"):
        seg._Session(tmp_path / "never-read.pth")


def _dotted(node):
    """``a.b.c`` for a name or an attribute of one, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


#: Modules that unpickle, which no source of the package imports.
PICKLERS = {"pickle", "_pickle", "cPickle", "dill", "cloudpickle", "joblib", "shelve"}


def _load_problems(where, tree):
    """Each way *tree* could load a pickle other than through a weights-only
    ``torch.load``, and the ``torch.load`` calls it makes."""
    problems, loads = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            problems += [f"{where}: imports {alias.name}" for alias in node.names
                         if alias.name.split(".")[0] in PICKLERS]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in PICKLERS or any(alias.name in PICKLERS for alias in node.names):
                problems.append(f"{where}: imports from {module}")
            if module.split(".")[0] == "torch" and any(alias.name in ("load", "serialization") for alias in node.names):
                problems.append(f"{where}: imports torch's load by name")
        elif isinstance(node, ast.Attribute) and node.attr == "add_safe_globals":
            problems.append(f"{where}:{node.lineno}: add_safe_globals widens every later load of the process")
        elif isinstance(node, ast.keyword) and node.arg in ("weights_only", "allow_pickle"):
            wanted = node.arg == "weights_only"
            if not (isinstance(node.value, ast.Constant) and node.value.value is wanted):
                problems.append(f"{where}:{node.value.lineno}: {node.arg}={ast.unparse(node.value)}")
        elif isinstance(node, ast.Call) and _dotted(node.func) in ("torch.load", "torch.serialization.load"):
            loads.append(node)
            if not any(k.arg == "weights_only" and isinstance(k.value, ast.Constant) and k.value.value is True
                       for k in node.keywords):
                problems.append(f"{where}:{node.lineno}: torch.load without weights_only=True")
    named = sum(_dotted(node) in ("torch.load", "torch.serialization.load") for node in ast.walk(tree))
    if named != len(loads):
        problems.append(f"{where}: torch.load named without being called")
    return problems, loads


def test_no_source_of_the_package_loads_a_pickle_but_its_one_weights_only_load():
    """Every Python file of the package, its vendored Tile2Net code among
    them: no pickle module, no ``weights_only`` but True, no
    ``allow_pickle`` but False, no process-wide allowlist, and one
    ``torch.load``, the module's, with ``weights_only=True`` inside the
    scoped ``torch.serialization.safe_globals`` of its allowlist."""
    problems, loads, read = [], [], 0
    for path in sorted((SOURCES / MODULE).rglob("*.py")):
        where = path.relative_to(SOURCES).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found, calls = _load_problems(where, tree)
        problems += found
        loads += [(where, tree, call) for call in calls]
        read += 1
    assert read >= 20, read
    assert problems == []
    ((where, tree, call),) = loads
    assert where == f"{MODULE}/segmentation.py"
    scoped = [
        node for node in ast.walk(tree) if isinstance(node, ast.With) and any(
            isinstance(item.context_expr, ast.Call)
            and _dotted(item.context_expr.func) == "torch.serialization.safe_globals"
            and [ast.unparse(arg) for arg in item.context_expr.args] == ["_checkpoint_globals()"]
            for item in node.items
        )
    ]
    assert any(call in ast.walk(node) for node in scoped), ast.unparse(call)

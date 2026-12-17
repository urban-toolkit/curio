"""Tile2Net geometry follows the native stitched contexts and PedNet rules."""

from pathlib import Path

import pytest

SOURCES = Path(__file__).resolve().parents[2] / "sources"


@pytest.fixture
def topology(monkeypatch):
    pytest.importorskip("centerline.geometry")
    pytest.importorskip("geopandas")
    from rasterio.transform import from_origin

    monkeypatch.syspath_prepend(str(SOURCES))
    from curio_tile2net_reference.segmentation import PIXEL_SPAN, TILE_SPAN, WORLD_HALF_WIDTH
    from curio_tile2net_reference.topology import build_geometry

    x, y = 134469, 194848
    transform = from_origin(x * TILE_SPAN - WORLD_HALF_WIDTH, WORLD_HALF_WIDTH - y * TILE_SPAN, PIXEL_SPAN, PIXEL_SPAN)
    return build_geometry, transform


def test_native_pednet_connects_crosswalks_to_sidewalks(topology):
    np = pytest.importorskip("numpy")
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


def test_tiles_are_polygonized_per_context_before_regional_merge(topology):
    np = pytest.importorskip("numpy")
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


def test_pednet_uses_native_degree_two_cleanup_for_odd_segments(topology):
    import geopandas as gpd
    from shapely.geometry import LineString

    from curio_tile2net_reference.pednet.geometry import remove_false_nodes

    # The pinned routine partitions three degree-two candidates into one
    # section, removes the input candidates and merges the section's first pair.
    chain = gpd.GeoDataFrame(
        geometry=[LineString([(x, 0), (x + 1, 0)]) for x in range(3)], crs=3857,
    )
    cleaned = remove_false_nodes(chain)
    assert len(cleaned) == 1
    assert cleaned.geometry.iloc[0].equals(LineString([(0, 0), (1, 0), (2, 0)]))


def test_degenerate_pednet_edge_is_omitted_from_publication(topology, monkeypatch):
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import LineString

    from curio_tile2net_reference.pednet.network import PedNet

    build_geometry, transform = topology
    origin = (-87.65823395402501, 41.88439632671297)
    collapsed = LineString([origin, (np.nextafter(origin[0], -np.inf), origin[1])])
    sidewalk = LineString([origin, (-87.6582, origin[1])])
    network = gpd.GeoDataFrame(geometry=[collapsed, sidewalk], crs=4326)
    monkeypatch.setattr(PedNet, "convert_whole_poly2line", lambda _: network)

    classes = np.full((1024, 1024), 3, dtype=np.uint8)
    published = build_geometry(classes, transform, "EPSG:3857")["pedestrian_network"]
    assert published.geometry.tolist() == [sidewalk]

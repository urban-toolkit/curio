import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString


@pytest.fixture
def tile2net(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "sources"))
    import curio_tile2net_reference

    return curio_tile2net_reference


def _write_imagery(path, transform, rgb, valid, crs="EPSG:3857"):
    with rasterio.open(
        path, "w", driver="GTiff", count=3, dtype="uint8", crs=crs,
        transform=transform, width=rgb.shape[2], height=rgb.shape[1],
    ) as dataset:
        dataset.write(rgb)
        dataset.write_mask(valid)


class _FixtureModel:
    def run(self, outputs, inputs):
        rgb = inputs["rgb"]
        assert outputs == ["logits"]
        assert rgb.shape == (1, 3, 1024, 1024)
        assert rgb.dtype == np.float32
        sidewalk = rgb[0, 0] > 0.5
        logits = np.zeros((1, 4, 1024, 1024), dtype=np.float32)
        logits[0, 0, sidewalk] = 10
        logits[0, 3, ~sidewalk] = 10
        return [logits]


def test_sidewalk_stitches_across_tiles_and_keeps_nodata(tile2net, tmp_path, monkeypatch):
    from curio_tile2net_reference import segmentation

    monkeypatch.setattr(segmentation, "_cpu_session", lambda _: _FixtureModel())
    tile_x, tile_y = 158647, 194026
    transform = from_origin(
        tile_x * segmentation.TILE_SPAN - segmentation.WORLD_HALF_WIDTH,
        segmentation.WORLD_HALF_WIDTH - tile_y * segmentation.TILE_SPAN,
        segmentation.PIXEL_SPAN, segmentation.PIXEL_SPAN,
    )
    rgb = np.full((3, 1024, 2048), 50, dtype=np.uint8)
    rgb[0, 110:126, 64:1984] = 255
    valid = np.full((1024, 2048), 255, dtype=np.uint8)
    valid[10:20, 10:20] = 0
    imagery = tmp_path / "rgb.tif"
    _write_imagery(imagery, transform, rgb, valid)

    with rasterio.open(imagery) as orthophoto:
        layers = tile2net.run_tile2net(orthophoto, tmp_path / "model.onnx", tmp_path.joinpath)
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
    recipe = json.loads(layers["provenance"].iloc[0]["recipe"])
    assert recipe["inference"]["provider"] == "CPUExecutionProvider"
    assert recipe["inference"]["context_pixels"] == 1024
    assert recipe["grid"]["padded_tile_bounds"] == [tile_x, tile_y, tile_x + 8, tile_y + 4]
    assert recipe["topology"]["tile2net_commit"]


def test_partial_window_keeps_masks_but_skips_native_vectors(tile2net, tmp_path, monkeypatch):
    from curio_tile2net_reference import segmentation

    monkeypatch.setattr(segmentation, "_cpu_session", lambda _: _FixtureModel())
    transform = from_origin(
        158647 * segmentation.TILE_SPAN - segmentation.WORLD_HALF_WIDTH,
        segmentation.WORLD_HALF_WIDTH - 194026 * segmentation.TILE_SPAN,
        segmentation.PIXEL_SPAN, segmentation.PIXEL_SPAN,
    )
    imagery = tmp_path / "rgb.tif"
    _write_imagery(imagery, transform, np.full((3, 256, 512), 255, dtype=np.uint8),
                   np.full((256, 512), 255, dtype=np.uint8))

    with rasterio.open(imagery) as orthophoto:
        layers = tile2net.run_tile2net(orthophoto, tmp_path / "model.onnx", tmp_path.joinpath)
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


def test_unreferenced_imagery_is_rejected_before_model_load(tile2net, tmp_path):
    imagery = tmp_path / "no-crs.tif"
    _write_imagery(
        imagery, from_origin(1, 1, 0.3, 0.3),
        np.zeros((3, 30, 30), dtype=np.uint8), np.full((30, 30), 255, dtype=np.uint8),
        crs=None,
    )
    with rasterio.open(imagery) as orthophoto, pytest.raises(ValueError, match="defined CRS"):
        tile2net.run_tile2net(orthophoto, tmp_path / "missing.onnx", tmp_path.joinpath)


def test_missing_weights_have_a_setup_error(tile2net, tmp_path):
    from curio_tile2net_reference.segmentation import segment

    imagery = tmp_path / "rgb.tif"
    _write_imagery(
        imagery, from_origin(-7900000, 5250000, 0.3, 0.3),
        np.zeros((3, 30, 30), dtype=np.uint8), np.full((30, 30), 255, dtype=np.uint8),
    )
    with rasterio.open(imagery) as orthophoto, pytest.raises(ValueError, match="Install the pinned"):
        segment(orthophoto, tmp_path / "missing.onnx", tmp_path.joinpath)

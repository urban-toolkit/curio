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


def test_city_batches_preserve_seam_and_restore_local_outputs(tile2net, tmp_path, monkeypatch):
    """Splitting inference must not split topology or reinterpret uncovered cells."""
    import shutil
    import geopandas as gpd
    from curio_tile2net_reference import city_cache, segmentation as s

    class Counter(_FixtureModel):
        calls = 0

        def run(self, outputs, inputs):
            self.calls += 1
            return super().run(outputs, inputs)

    model = Counter()
    monkeypatch.setattr(s, "_cpu_session", lambda _: model)
    x, y = 158647, 194026
    transform = from_origin(x * s.TILE_SPAN - s.WORLD_HALF_WIDTH, s.WORLD_HALF_WIDTH - y * s.TILE_SPAN,
                            s.PIXEL_SPAN, s.PIXEL_SPAN)
    rgb = np.full((3, 1024, 2048), 50, dtype=np.uint8)
    rgb[0, 110:126, 64:1984] = 255
    valid = np.full(rgb.shape[1:], 255, dtype=np.uint8)
    valid[-256:, -256:] = 0
    image = tmp_path / "source.tif"
    _write_imagery(image, transform, rgb, valid)
    output, cache, weights = tmp_path / "run", tmp_path / "cache", tmp_path / "model.onnx"
    output.mkdir()
    with rasterio.open(image) as source:
        reference = tile2net.run_tile2net(source, weights, tmp_path.joinpath)
        monkeypatch.setattr(s, "MAX_CONTEXTS", 1)
        with pytest.raises(ValueError, match="up to 1 windows"):
            tile2net.run_tile2net(source, weights, tmp_path.joinpath)
        result = tile2net.run_city_tile2net(source, weights, output.joinpath, checkpoints=cache)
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
        second = tile2net.run_city_tile2net(source, weights, tmp_path.joinpath, checkpoints=cache)
        with second["classes"], second["confidence"]:
            assert model.calls == 4
        row = result["provenance"].iloc[0]
        recipe = json.loads(row.recipe)
        (output / "baseline.json").write_text(json.dumps({"run_id": row.run_id, "recipe": recipe}))
        city_cache.write_receipt(output)
        folder = tmp_path / "prepared" / recipe["imagery"]["sha256"]
        shutil.copytree(output, folder)
        monkeypatch.setattr(city_cache, "_verified_model", lambda _: weights)
        restored = tile2net.run_city_tile2net(source, weights, tmp_path.joinpath)
        with restored["classes"], restored["confidence"]:
            assert model.calls == 4
            assert restored["provenance"].equals(result["provenance"])
            assert isinstance(restored["coverage"], gpd.GeoDataFrame)
            assert restored["coverage"].tile_id.tolist() == result["coverage"].tile_id.tolist()
        (folder / "tile2net-confidence.tif").write_bytes(b"wrong")
        with pytest.raises(ValueError, match="changed"):
            tile2net.run_city_tile2net(source, weights, tmp_path.joinpath)

    # Same extent but different imagery must not silently restore another run.
    rgb[:, 0, 0] = 0
    _write_imagery(image, transform, rgb, valid)
    with rasterio.open(image) as source, pytest.raises(ValueError, match="No prepared baseline"):
        tile2net.run_city_tile2net(source, weights, tmp_path.joinpath)
    with rasterio.open(image) as source:
        result = tile2net.run_city_tile2net(source, weights, output.joinpath, checkpoints=cache)
        with result["classes"], result["confidence"]:
            assert model.calls == 5


def test_large_city_is_bounded_and_standard_extraction_remains_capped(tile2net, monkeypatch):
    from curio_tile2net_reference import segmentation as s
    from types import SimpleNamespace
    monkeypatch.setattr(s, "MAX_CONTEXTS", 2)
    monkeypatch.setattr(s, "MAX_CITY_BATCHES", 2)
    raster = SimpleNamespace(crs=s.GRID_CRS, bounds=(0, 0, 16 * s.TILE_SPAN, 4 * s.TILE_SPAN))
    assert s._tile_plan(raster, city=True) == (262144, 262140, 262160, 262144)
    with pytest.raises(ValueError, match="up to 2 windows"):
        s._tile_plan(raster)
    raster.bounds = (0, 0, 17 * s.TILE_SPAN, 4 * s.TILE_SPAN)
    with pytest.raises(ValueError, match="up to 2 batches"):
        s._tile_plan(raster, city=True)

"""Model Studio contracts exercised with artificial imagery only."""

import base64
from contextlib import ExitStack
from hashlib import sha256
import importlib.util
import io
from pathlib import Path
import json
import shutil
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
from PIL import Image
import pytest
import rasterio
from shapely.geometry import box, LineString, Polygon


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


studio = _load("studio_contract", "sources/chicago_model_studio/__init__.py")
builder = _load("studio_build", "build_package.py")
TILE = "262144_262143"


def test_polygon_display_repairs_only_conflicts_and_preserves_baseline_ids():
    good = box(1.001, 1.001, 2.004, 2.004)
    bow = Polygon([(3, 0), (4, 1), (3, 1), (4, 0), (3, 0)])
    sliver = box(5, 0, 5.001, 1)
    raw = gpd.GeoDataFrame(
        {"feature_id": ["good", "bow", "sliver"]},
        geometry=[good, bow, sliver],
        crs=3395,
    ).to_crs(4326)
    original = raw.geometry.to_wkb().tolist()
    edited = studio._display_polygons(raw)
    assert edited.feature_id.tolist() == ["good", "bow"]
    assert edited.geometry.iloc[0].wkb == original[0]
    assert edited.to_crs(3395).geometry.set_precision(0.01, mode="pointwise").is_valid.all()
    assert edited.to_crs(3395).geometry.iloc[1].area == pytest.approx(0.5)
    assert raw.geometry.to_wkb().tolist() == original


@pytest.fixture
def sample(tmp_path):
    transform = studio._pilot_grid(TILE)
    paths = []
    for name, count, nodata, value in (
        ("image", 3, None, 127),
        ("classes", 1, 255, 3),
        ("confidence", 1, 0, 230),
    ):
        path = tmp_path / (name + ".tif")
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            width=512,
            height=512,
            count=count,
            crs="EPSG:3857",
            dtype="uint8",
            transform=transform,
            nodata=nodata,
        ) as dst:
            values = np.full((count, 512, 512), value, dtype="uint8")
            if name == "classes":
                values[:, 240:260, 240:250] = 0
            dst.write(values)
        paths.append(path)
    with ExitStack() as stack:
        image, labels, scores = [stack.enter_context(rasterio.open(p)) for p in paths]
        base = dict(classes=labels, confidence=scores)
        for key, geometry in (
            ("sidewalk_polygons", box(25, 30, 32, 42)),
            ("crossing_polygons", box(25, 22, 32, 30)),
            ("pedestrian_network_map", LineString([(27, 25), (27, 39)])),
        ):
            base[key] = gpd.GeoDataFrame(geometry=[geometry], crs="EPSG:3857")
        yield image, base


def test_copy_and_empty_gallery(sample):
    image, base = sample
    layers = studio.editable_layers(image, base)
    assert [x["name"] for x in layers] == [
        "editable_sidewalk_polygons",
        "editable_crosswalk_polygons",
        "editable_pedestrian_network",
        "building_footprint_proposals",
        "sidewalk_stewards_proposals",
    ]
    assert "feature_id" not in base["sidewalk_polygons"]
    assert "feature_id" in layers[0]["geojson"]["features"][0]["properties"]
    assert studio.prediction_rows(layers, image).empty


def test_repair_and_aligned_gallery(sample, monkeypatch):
    pytest.importorskip("onnxruntime")
    image, base = sample

    class Stub:
        def run(self, names, inputs):
            assert names == ["mask"]
            assert inputs["tiles"].shape == (1, 5, 512, 512)
            result = np.zeros((1, 1, 512, 512), dtype=np.float32)
            result[:, :, 240:260, 240:275] = 1
            result[:, :, :45, :45] = 1  # outside selected tile
            return [result]

    monkeypatch.setattr(studio, "_open_model", lambda model, options: Stub())
    layers = studio.predict_stewards(image, base, object(), tile=TILE)
    shapes = layers[-1]["geojson"]["features"]
    assert len(shapes) == 1
    area = gpd.GeoDataFrame.from_features(shapes, crs=4326).to_crs(3857).area.sum()
    assert area == pytest.approx(20 * 25 * image.res[0] ** 2)
    rows = studio.prediction_rows(layers, image)
    assert len(rows) == 1 and rows.tile[0] == TILE
    assert rows.id[0] == shapes[0]["properties"]["proposal_id"]
    frame = gpd.GeoDataFrame.from_features(shapes, crs=4326)
    frame.__dict__["metadata"] = {"name": "sidewalk_stewards_proposals"}
    assert rows.equals(studio.prediction_rows([frame], image))
    overlay = Image.open(
        io.BytesIO(base64.b64decode(rows.overlay_url[0].split(",")[1]))
    )
    assert overlay.size == (128, 128)
    assert overlay.getpixel((64, 64))[3] > 0
    assert overlay.getpixel((0, 0))[3] == 0


def test_bad_input(sample):
    image, base = sample
    with pytest.raises(ValueError):
        studio._pilot_grid("524288_1")
    with pytest.raises(ValueError):
        studio._read_baseline(
            base, studio._pilot_grid(TILE) * studio.Affine.translation(0.4, 0)
        )
    del base["crossing_polygons"]
    with pytest.raises(ValueError):
        studio.editable_layers(image, base)


def test_full_grid_chip_reads_a_small_window(tmp_path):
    from rasterio.windows import Window

    # Sparse city-sized GeoTIFF with one populated 512-pixel context.
    file = tmp_path / "area.tif"
    chip = studio._pilot_grid(TILE)
    transform = rasterio.transform.from_origin(
        chip.c - 12800 * chip.a, chip.f - 11264 * chip.e, chip.a, -chip.e
    )
    with rasterio.open(
        file,
        "w",
        driver="GTiff",
        count=3,
        width=25600,
        height=23552,
        dtype="uint8",
        crs="EPSG:3857",
        transform=transform,
        tiled=True,
        sparse_ok=True,
        compress="deflate",
    ) as target:
        cells = np.full((3, 512, 512), 64, dtype=np.uint8)
        target.write(cells, window=Window(12800, 11264, 512, 512))

    class LocalRead:
        def __getattr__(self, name):
            return getattr(raster, name)

        def read(self, bands, *, window, masked):
            assert bands == (1, 2, 3)
            assert window.width <= 518 and window.height <= 518
            return raster.read(bands, window=window, masked=masked)

        def dataset_mask(self, *, window):
            assert window.width <= 518 and window.height <= 518
            return raster.dataset_mask(window=window)

    with rasterio.open(file) as raster:
        rgb, valid = studio._read_chip(LocalRead(), chip)
    assert rgb.shape == (1, 3, 512, 512) and valid.all()
    assert np.allclose(rgb, 64 / 255)


def test_geoai_model_and_studio_return_the_same_footprints(sample, monkeypatch):
    pytest.importorskip("onnxruntime")
    image, _ = sample

    class Stub:
        def run(self, names, inputs):
            assert inputs["image"].shape == (1, 3, 512, 512)
            mask = np.zeros((1, 1, 512, 512), dtype=np.float32)
            mask[:, :, 220:240, 225:250] = 1
            return np.zeros((1, 4)), np.ones(1), np.array([0.9]), mask

    monkeypatch.setattr(studio.geoai, "_open_model", lambda model, options: Stub())
    settings = dict(model_name=studio.MODEL_LABEL, pilot_window=TILE, minimum_score=0.5)
    direct = studio.geoai.predict_buildings(image, object(), **settings)
    layers = studio.predict_buildings(image, object(), **settings)
    assert len(direct) == 1 and direct.crs.to_epsg() == 4326
    assert direct.equals(layers["building_footprint_proposals"])


@pytest.mark.parametrize("enabled", [False, True])
def test_build(tmp_path, enabled):
    path = tmp_path / "demo.curio.zip"
    builder.build(
        SimpleNamespace(
            geoai=None,
            binding=None,
            curio=None,
            stewards=enabled,
            output=path,
            tile=TILE,
        )
    )
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["kind"] == "node"
        assert manifest["id"] == "curio.sidewalk-model-studio"
        assert "model" not in manifest
        assert "sources/chicago_model_studio/geoai.py" in archive.namelist()
        assert len(manifest["templates"]) == 2
        assert all(
            not p.endswith((".onnx", ".png", "binding.json"))
            for p in archive.namelist()
        )
        assert (
            b"curio_load_model" in archive.read("sources/model-studio.py")
        ) == enabled


@pytest.fixture
def interactive(tmp_path, monkeypatch):
    # Use a miniature export and a stand-in for webpack. No model or JS installation.
    weights = tmp_path / "sample.onnx"
    weights.write_bytes(b"fixture")
    geoai = shutil.copytree(builder.GEOAI_ROOT, tmp_path / "geoai")
    path = geoai / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["model"]["sizeBytes"] = weights.stat().st_size
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(builder, "GEOAI_ROOT", geoai)
    monkeypatch.setattr(builder, "GEOAI_HASH", sha256(weights.read_bytes()).hexdigest())

    def compile_script(args, check):
        script = Path(args[2]) / "scripts/behaviors.js"
        script.parent.mkdir()
        script.write_text("// synthetic test")

    monkeypatch.setattr(builder.subprocess, "run", compile_script)
    return SimpleNamespace(
        geoai=weights,
        binding=builder.ROOT / "binding.example.json",
        curio=tmp_path,
        stewards=False,
        output=tmp_path / "studio.curio.zip",
        tile=TILE,
    )


def test_interactive_catalog_split(interactive):
    builder.build(interactive)
    with ZipFile(interactive.output) as studio_zip:
        node = json.loads(studio_zip.read("manifest.json"))
        assert node["kind"] == "node" and "model" not in node
        assert [t["id"] for t in node["templates"]] == ["model-studio"]
        assert "sources/prediction-rows.py" not in studio_zip.namelist()
        assert node["templates"][0]["behavior"] == f"{node['id']}/recife-studio"
        assert node["behaviorScript"] in studio_zip.namelist()
        assert "sources/studio/binding.json" in studio_zip.namelist()
        assert not any(p.startswith("models/") for p in studio_zip.namelist())
        source = studio_zip.read(node["templates"][0]["source"])
    with ZipFile(interactive.output.with_name("geoai.curio.zip")) as model_zip:
        model = json.loads(model_zip.read("manifest.json"))
        assert model["kind"] == "model" and model["id"] == "model.local.geoai-buildings"
        call = f'curio_load_model("{model["id"]}@1")'.encode()
        assert call in source and call in model_zip.read(
            model["templates"][0]["source"]
        )
        assert model_zip.read(model["model"]["entry"]) == interactive.geoai.read_bytes()
        assert model_zip.read(model["model"]["licenseFile"])
        assert "sources/geoai_buildings.py" in model_zip.namelist()
        assert not any("studio" in p or "binding" in p for p in model_zip.namelist())


@pytest.mark.parametrize("city", ["chicago-west-loop", "dorchester", "recife"])
def test_interactive_city_install(interactive, city):
    interactive.city = city
    builder.build(interactive)
    with ZipFile(interactive.output) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["id"] == "curio.sidewalk-model-studio." + city
        node = manifest["templates"][0]
        assert node["behavior"] == manifest["id"] + "/recife-studio"
        module = "sidewalk_studio_" + city.replace("-", "_")
        assert f"sources/{module}/__init__.py" in archive.namelist()
        assert (
            json.loads(archive.read("sources/studio/binding.json"))["moduleName"]
            == module
        )
        assert (
            archive.read(node["source"]).decode().startswith(f"from {module} import ")
        )


def test_city_binding_outside_coverage(interactive):
    interactive.city = "recife"
    interactive.tile = "211298_273902"
    with pytest.raises(ValueError, match="must be covered"):
        builder.build(interactive)
    assert not interactive.output.exists()


def test_wrong_digest_or_existing_model_leaves_outputs_intact(interactive):
    model_path = interactive.output.with_name("buildings.curio.zip")
    interactive.geoai_output = model_path
    interactive.geoai.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        builder.build(interactive)
    assert not interactive.output.exists() and not model_path.exists()
    model_path.write_bytes(b"existing")
    with pytest.raises(ValueError, match="new"):
        builder.build(interactive)
    assert model_path.read_bytes() == b"existing"
    assert not interactive.output.exists()

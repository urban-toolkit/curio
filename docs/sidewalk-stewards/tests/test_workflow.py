"""User-facing integration checks using invented inputs only."""

import json
import math
from pathlib import Path
from copy import deepcopy
import sys
from unittest.mock import patch

import pytest
import numpy as np
from PIL import Image
import rasterio

ROOT = Path(__file__).resolve().parents[1]
# Keep the walkthrough's unpackaged modules local to this test setup.
with patch.object(sys, "path", sys.path.copy()):
    for path in (
        "",
        "fixture/sources",
        "model-studio/sources",
        "typology-review",
        "discovery",
    ):
        sys.path.insert(0, str(ROOT / path))
    import chicago_model_studio as studio
    import cities
    import city_basemap
    import prepare_city
    import sidewalk_fixture
    import synthetic
    import workflow
    from screen import screen


def test_two_city_workflows(tmp_path):
    directory = tmp_path / "cities"
    cities.write_examples(directory)
    grids = {
        "chicago-west-loop": ([134469, 194848, 134499, 194868], 600),
        "dorchester": ([158598, 193981, 158698, 194073], 9200),
    }
    assert set(cities.CITIES) == set(grids)
    expected = ROOT / "examples/cities"
    assert {f.name for f in directory.iterdir()} == {
        f.name for f in expected.glob("*.trill.json")
    }
    layouts, edges, names, ids, modules, packages = (set() for _ in range(6))
    for file in directory.iterdir():
        city = file.name.split(".")[0]
        assert file.read_bytes() == (expected / file.name).read_bytes()
        flow = json.loads(file.read_text())["dataflow"]
        names.add(flow["name"])
        ids.add(flow["provenance_id"])
        nodes = {n["id"]: n for n in flow["nodes"]}
        assert len(nodes) == len(flow["nodes"]) == 10
        assert len(flow["edges"]) == 16
        layouts.add(
            tuple(
                (
                    n["id"],
                    n["type"].split("/")[-1],
                    n["x"],
                    n["y"],
                    n["width"],
                    n["height"],
                )
                for n in flow["nodes"]
            )
        )
        edges.add(json.dumps(flow["edges"], sort_keys=True))
        for key in (workflow.MODEL, workflow.TYPES):
            package = nodes[key]["type"].split("/")[0] + "@1"
            assert package in flow["packages"]
            packages.add(package)
        assert {
            n["id"] for n in flow["nodes"] if n["type"] == "curio.builtin/edit-features"
        } == {workflow.EDITOR}
        assert nodes[workflow.GALLERY]["type"] == "curio.builtin/vis-simple"
        assert "input_0, [], keys=" in nodes[workflow.EDITOR]["content"]
        widget = nodes[workflow.IMAGE]["metadata"]["widgets"][0]
        assert widget["default"] == "" and "value" not in widget
        assert all("saveOutputDataset" not in n for n in flow["nodes"])
        source = nodes[workflow.BASE]["content"]
        assert "from curio_tile2net_reference import run_city_tile2net" in source
        assert 'curio_load_model("model.vida.tile2net-reference@1")' in source
        assert "return run_city_tile2net(input_0, model, curio_output_file)" in source
        review = json.loads(nodes[workflow.TYPES]["content"])
        assert "packet" not in review and "expectedRunId" not in review
        assert review["requireTileClassification"] is True
        assert (review["localTileBounds"], review["expectedTileCount"]) == grids[city]
        x, y, end_x, end_y = review["localTileBounds"]
        tile = cities.CITIES[city][-1]
        tx, ty = map(int, tile.split("_"))
        assert x < tx < end_x - 1 and y < ty < end_y - 1
        code = nodes[workflow.MODEL]["content"]
        assert f'pilot_window="{tile}"' in code
        modules.add(code.split()[1])
        grammar = json.loads(nodes[workflow.MAP]["content"])["map"]
        assert grammar["basemap"]["source"]["attribution"].strip()
        assert grammar["basemap"]["source"]["urlTemplate"] == (
            f"/sidewalk-imagery/{city}/{{z}}/{{x}}/{{y}}.png"
        )
        assert grammar["layerRefs"] == workflow.map_config()["map"]["layerRefs"]
        assert json.loads(nodes[workflow.PCP]["content"])["plot"]["axis"] == [
            "Sidewalk pixels",
            "Uncertain pixels",
        ]
    assert len(layouts) == len(edges) == 1
    assert len(names) == len(ids) == len(modules) == len(grids)
    assert len(packages) == 2 * len(grids)


def test_city_source_distinguishes_whole_gaps_from_partial_tiles(tmp_path, monkeypatch):
    x, y = 262143, 262143
    monkeypatch.setitem(cities.CITIES, "example", ("Example", x, y, f"{x}_{y}"))
    monkeypatch.setitem(cities.GRIDS, "example", (2, 1, 1))
    step = 2 * math.pi * 6378137 / 2**27
    with rasterio.open(
        tmp_path / "test.tif", "w+", driver="GTiff", width=512, height=256,
        count=3, dtype="uint8", crs="EPSG:3857",
        transform=rasterio.transform.from_origin(-256 * step, 256 * step, step, step),
    ) as src:
        src.write(np.zeros((3, 256, 512), dtype=np.uint8))
        mask = np.zeros((256, 512), dtype=np.uint8)
        mask[:, :256] = 255
        src.write_mask(mask)
        assert prepare_city.validate_source("example", src) == {f"{x}_{y}"}
        with pytest.raises(ValueError, match="aligned z19"):
            prepare_city.validate_source("dorchester", src)
        mask[0, 256] = 255
        src.write_mask(mask)
        with pytest.raises(ValueError, match="fully masked gaps"):
            prepare_city.validate_source("example", src)
        mask[:, :256] = 0
        mask[:, 256:] = 255
        src.write_mask(mask)
        with pytest.raises(ValueError, match="including the initial tile"):
            prepare_city.validate_source("example", src)


def test_city_basemap_respects_grid_and_raster_identity(tmp_path, monkeypatch):
    # A small artificial scene straddling an XYZ parent boundary.
    x, y = 262143, 262143
    bounds = [x, y, x + 2, y + 2]
    monkeypatch.setattr(city_basemap, "tile_bounds", lambda _: bounds)
    monkeypatch.setitem(city_basemap.GRIDS, "example", (2, 2, 3))
    photo = tmp_path / "sample.tif"
    step = 2 * math.pi * 6378137 / 2**27
    with rasterio.open(
        photo,
        "w",
        driver="GTiff",
        width=512,
        height=512,
        count=3,
        dtype="uint8",
        crs="EPSG:3857",
        transform=rasterio.transform.from_origin(-256 * step, 256 * step, step, step),
    ) as src:
        src.write(np.full((3, 512, 512), 42, dtype=np.uint8))
        mask = np.full((512, 512), 255, dtype=np.uint8)
        mask[256:, 256:] = 0
        src.write_mask(mask)
    with rasterio.open(photo) as src:
        imagery = city_basemap._source_provenance(src, (1, 2, 3))
    baseline = {
        "run_id": "a",
        "recipe": {"imagery": imagery, "grid": {"zoom": 19, "tile_bounds": bounds}},
    }
    (tmp_path / "baseline.json").write_text(json.dumps(baseline))
    provenance = tmp_path / "candidate-provenance.json"
    provenance.write_text(json.dumps({"baselineRunId": "b"}))
    page = tmp_path / "page"
    with pytest.raises(ValueError, match="matching city"):
        city_basemap.write_tiles("example", photo, tmp_path, page)
    assert not page.exists()
    provenance.write_text(json.dumps({"baselineRunId": "a"}))
    with monkeypatch.context() as override:
        override.setitem(city_basemap.GRIDS, "example", (2, 2, 4))
        with pytest.raises(ValueError, match="Expected 4 tiles with imagery, found 3"):
            city_basemap.write_tiles("example", photo, tmp_path, page)
        assert not (page / "sidewalk-imagery/example").exists()
    folder = city_basemap.write_tiles("example", photo, tmp_path, page)
    assert len(list((folder / "19").glob("*/*.png"))) == 3
    assert not (folder / "19/262144/262144.png").exists()
    assert not (folder / "18/131072/131072.png").exists()
    with Image.open(folder / "19/262143/262143.png") as tile:
        assert tile.getpixel((0, 0)) == (42, 42, 42, 255)
    with Image.open(folder / "18/131071/131071.png") as parent:
        assert parent.getpixel((0, 0))[-1] == 0
        assert parent.getpixel((255, 255))[-1] == 255
    with pytest.raises(FileExistsError):
        city_basemap.write_tiles("example", photo, tmp_path, page)
    with rasterio.open(photo, "r+") as src:
        src.write(np.zeros((512, 512), dtype=np.uint8), 1)
    with pytest.raises(ValueError, match="original aligned"):
        city_basemap.write_tiles("example", photo, tmp_path, tmp_path / "other")


@pytest.fixture
def packet(tmp_path):
    folder = tmp_path / "packet"
    synthetic.build(folder)
    return folder


def test_fixture_and_editor_copies(tmp_path):
    with sidewalk_fixture.aerial(lambda filename: tmp_path / filename) as src:
        original = sidewalk_fixture.baseline(src)
        layers = studio.editable_layers(src, original)
        assert len(layers) == 5
        assert [x["name"] for x in layers] == [
            x["dataRef"] for x in workflow.map_config()["map"]["layerRefs"][1:]
        ]
        gallery = studio.prediction_rows(layers, src)
        assert len(gallery) == 2 and gallery.id.is_unique
        assert set(gallery.interacted) == {"0"}
        assert gallery.image_url.str.startswith("data:image/png;base64,").all()
        layers[0]["geojson"]["features"].clear()
        assert len(original["sidewalk_polygons"]) == 6


def test_complete_walkthrough(packet):
    f = workflow.build(packet, demo=True)["dataflow"]
    assert (
        f
        == json.loads((ROOT / "examples/synthetic.trill.json").read_text())["dataflow"]
    )
    names = {n["id"]: n for n in f["nodes"]}
    assert len(names) == 10
    assert len({e["id"] for e in f["edges"]}) == len(f["edges"])
    assert all(e["source"] in names and e["target"] in names for e in f["edges"])
    call = names[workflow.EDITOR]["content"]
    assert call.startswith("return curio_edit_features(input_0, [], keys=")
    assert call.count('"feature_id"') == 3 and call.count('"proposal_id"') == 2
    assert (
        json.loads(names[workflow.PCP]["content"])["plot"]["axis"][-1] == "Driveway gap"
    )
    assert not any("curio_load_model" in n["content"] for n in f["nodes"])
    with pytest.raises(ValueError, match="synthetic"):
        workflow.build(packet)


@pytest.mark.parametrize("mode", ["baseline", "stewards", "interactive"])
def test_model_modes(packet, mode):
    for name in (
        "review-config",
        "candidate-provenance",
        "agent-report",
        "morphology-metrics",
    ):
        file = packet / (name + ".json")
        file.write_text(file.read_text().replace(synthetic.DEMO_RUN, "f" * 64))
    f = workflow.build(packet, mode=mode)["dataflow"]
    nodes = {n["id"]: n for n in f["nodes"]}
    studio = json.loads((ROOT / "model-studio/manifest.json").read_text())
    assert studio.get("kind") != "model"
    assert studio["id"] + "@1" in f["packages"]
    assert nodes[workflow.MODEL]["type"] == studio["id"] + "/model-studio"
    assert all("saveOutputDataset" not in n for n in f["nodes"])
    assert [
        n["id"] for n in f["nodes"] if n["type"] == "curio.builtin/edit-features"
    ] == [workflow.EDITOR]
    view = nodes[workflow.GALLERY]
    assert view["type"] == "curio.builtin/vis-simple"
    assert view["title"] == view["metadata"]["packageTemplateLabel"] == "Simple View"
    assert any(
        e["source"] == workflow.ROWS and e["target"] == workflow.GALLERY
        for e in f["edges"]
    )
    assert ("model.local.geoai-buildings@1" in f["packages"]) == (mode == "interactive")
    assert (
        'curio_load_model("model.local.geoai-buildings@1")'
        in nodes[workflow.MODEL]["content"]
    ) == (mode == "interactive")
    assert "Tile2Net" in nodes[workflow.BASE]["goal"]
    assert ("curio_load_model" in nodes[workflow.MODEL]["content"]) == (
        mode != "baseline"
    )
    assert "example.sidewalk-fixture@1" not in f["packages"]
    builtin = json.loads(
        (ROOT.parents[1] / "packages/curio.builtin@1/manifest.json").read_text()
    )
    available = {f"curio.builtin/{item['id']}" for item in builtin["templates"]}
    for node in nodes.values():
        if node["type"].startswith("curio.builtin/"):
            assert node["type"] in available
    assert len([e for e in f["edges"] if e["target"] == workflow.ROWS]) == (
        1 if mode == "interactive" else 2
    )
    assert (
        "sidewalk-learning.prediction-gallery/v1" in nodes[workflow.ROWS]["content"]
    ) == (mode == "interactive")


def evidence():
    rows = []
    values = []
    for i in range(36):
        case = f"S{i:02}"
        tile = f"{262144 + i}_262144"
        signal = i % 2 == 0
        rows.append(
            dict(
                id=case,
                tileId=tile,
                block=str(i),
                sector="west",
                quality="clear",
                relations=["walk-inlet adjacency", "side access"]
                if signal
                else ["side access"],
                signals=["gap"] if signal else [],
            )
        )
        values.append(
            dict(
                caseId=case,
                tileId=tile,
                confidenceValidPixels=65536,
                uncertainPixels=(i // 2 % 3) * 500,
            )
        )
    return dict(
        runId="r", bandCuts=[0, 700], detector="example-v1", observations=rows
    ), dict(
        baselineRunId="r", method={"confidenceMaximumByteExclusive": 200}, cases=values
    )


def run(data, measures):
    return screen(data, measures, seed=123, audit=6, explore=24)


def test_no_peeking_and_one_per_block():
    data, measures = evidence()
    report, snapshot = run(data, measures)
    assert report["candidates"][0]["condition"] == "walk-inlet adjacency"
    assert report["candidates"][0]["comparison"]["without"] == 0
    assert len(report["candidates"][0]["caseIds"]) == 18
    assert set(report["auditIds"]).isdisjoint(r["id"] for r in snapshot["discovery"])
    assert {r["band"] for r in snapshot["discovery"]} == {"easy", "medium", "hard"}
    shuffled = deepcopy(data)
    shuffled["observations"].reverse()
    for row in shuffled["observations"]:
        if row["id"] in report["auditIds"]:
            row["signals"] = ["changed"]
    assert run(shuffled, measures) == (report, snapshot)
    for row in data["observations"]:
        row["block"] = "same"
    with pytest.raises(ValueError, match="Too few"):
        run(data, measures)


def test_screen_rejects_leakage_and_duplicate_cases():
    data, measures = evidence()
    data["observations"][0]["manualType"] = "hidden"
    with pytest.raises(ValueError, match="judgments"):
        run(data, measures)
    data["observations"][0] = data["observations"][1]
    with pytest.raises(ValueError, match="exactly once"):
        run(data, measures)


def test_unresolved_and_equal_risks_do_not_produce_patterns():
    data, measures = evidence()
    for value in [None, [], ["same signal"]]:
        for row in data["observations"]:
            row["signals"] = value
        report, _ = run(data, measures)
        assert not report["candidates"]
        assert len(report["auditIds"]) == 6
        assert "saturation unestablished" in report["status"]


def test_native_map_editor_keeps_input(tmp_path):
    from utk_curio.sandbox.util.feature_edits import edit_features

    with sidewalk_fixture.aerial(lambda name: tmp_path / name) as raster:
        base = sidewalk_fixture.baseline(raster)
        layers = studio.editable_layers(raster, base)
        keys = {
            layer["dataRef"]: layer["selectFields"][0]
            for layer in workflow.map_config()["map"]["layerRefs"][1:]
        }
        edited = edit_features(
            layers,
            [
                {
                    "op": "remove",
                    "ids": ["repair-01"],
                    "layer": "sidewalk_stewards_proposals",
                }
            ],
            keys=keys,
        )
        assert len(edited["data"]) == 5
        assert len(layers[-1]["geojson"]["features"]) == 1
        assert len(base["sidewalk_stewards_proposals"]) == 1
        assert edited["data"][-1]["data"]["features"] == []

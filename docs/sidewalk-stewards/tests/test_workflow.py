"""User-facing integration checks using invented inputs only."""

import json
from pathlib import Path
from copy import deepcopy
import sys
from unittest.mock import patch

import pytest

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
    import sidewalk_fixture
    import synthetic
    import workflow
    from screen import screen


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

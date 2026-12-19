"""Assemble a new Trill flow. Never read a live project, credentials or an edit history."""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TILE2NET = ROOT.parent / "bring-your-own-model/tile2net"
MAP = "inspect-network"
TYPES = "typology-review"
MODEL = "model-studio"
STUDIO_PACKAGE = "curio.sidewalk-model-studio"
REVIEW_PACKAGE = "curio.tile2net-typology-review"
PCP = "west-loop-typology-pcp"
EDITOR = "building-proposal-map-editor"
STREET = "west-loop-street-vision"
ROWS = "west-loop-prediction-rows"
GALLERY = "west-loop-prediction-review"
IMAGE = "load-orthophoto"
BASE = "tile2net-extraction"
DEMO = "0123456789abcdef" * 4


def baseline_plot():
    """PCP before optional morphology measurements and candidate columns."""
    return {
        "dataRef": "west_loop_typology_metrics",
        "mark": "parallel-coordinates",
        "axis": ["Sidewalk pixels", "Uncertain pixels"],
        "title": "Tile2Net counts · Candidate membership (0/1)",
        "width": 800,
        "events": ["brushY"],
        "selectFields": ["case_id"],
        "margins": {"left": 96, "right": 96, "top": 75, "bottom": 36},
    }


def layer(name, title, color, key, **style):
    return dict(
        dataRef=name, title=title, color=color, isPick=True, selectFields=[key], **style
    )


def map_config():
    return {
        "map": {
            "style": "light",
            "layerRefs": [
                layer(
                    "coverage",
                    "Tile coverage",
                    "#e2e8f0",
                    "tile_id",
                    stroke="#a1afbd",
                    opacity=0.13,
                ),
                layer(
                    "editable_sidewalk_polygons",
                    "Sidewalks",
                    "#2b927e",
                    "feature_id",
                    stroke=False,
                    opacity=0.56,
                ),
                layer(
                    "editable_crosswalk_polygons",
                    "Crosswalks",
                    "#e8a25c",
                    "feature_id",
                    stroke=False,
                ),
                layer(
                    "editable_pedestrian_network",
                    "Pedestrian network",
                    "#ff983d",
                    "feature_id",
                    width=2,
                ),
                layer(
                    "building_footprint_proposals",
                    "GeoAI proposals",
                    "#a77df1",
                    "proposal_id",
                    opacity=0.33,
                    stroke="#c8aaff",
                ),
                layer(
                    "sidewalk_stewards_proposals",
                    "Sidewalk Stewards proposals",
                    "#e654a8",
                    "proposal_id",
                    opacity=0.68,
                    stroke="#973465",
                ),
            ],
        }
    }


def build(packet, *, demo=False, mode="baseline", tile=None):
    """Generate a workflow bound to one packet and its matching model build."""

    def read(name):
        return json.loads((packet / name).read_text())

    config = read("review-config.json")
    run = config["expectedRunId"]
    provenance = read("candidate-provenance.json")
    if (run == DEMO) != demo or provenance["baselineRunId"] != run:
        raise ValueError(
            "Keep live and synthetic packets separate and use one baseline."
        )
    cases = config["packet"]["cases"]
    if (
        config["packet"]["packet"] != provenance["packet"]
        or not cases
        or (
            {row["id"]: row["tileId"] for row in cases}
            != {k: v["tileId"] for k, v in provenance["cases"].items()}
        )
    ):
        raise ValueError("The packet and evidence must name the same cases and tiles.")
    if demo and mode != "baseline":
        raise ValueError(
            "The synthetic walkthrough uses the model-free Studio package."
        )
    if mode not in {"baseline", "stewards", "interactive"}:
        raise ValueError("Unknown Studio profile.")
    tile = tile or cases[0]["tileId"]
    if not re.fullmatch(r"[0-9]{1,6}_[0-9]{1,6}", tile) or any(
        int(p) >= 2**19 for p in tile.split("_")
    ):
        raise ValueError("Use a valid z19 x_y tile.")
    config.update(
        mapNodeId=MAP, pcpNodeId=PCP, mapLayer="coverage", selectionField="tile_id"
    )
    plot = read("pcp.json")["plot"]
    if (
        plot["mark"] != "parallel-coordinates"
        or plot["dataRef"] != "west_loop_typology_metrics"
    ):
        raise ValueError("Use the Typology Studio parallel coordinates plot.")
    if not demo and (packet / "morphology-metrics.json").exists():
        plot["axis"] = [
            "Plaza",
            "Walkway",
            "Meander",
            "Fragmented",
            "Roadway",
            "Vegetation",
            "Road mark",
            "Uncertain pixels",
        ]
        plot["title"] = (
            "Aerial cover (%) · Low confidence (pixels) · Candidate membership (0/1)"
        )
    if (packet / "agent-report.json").exists():
        report = read("agent-report.json")
        if report["runId"] != run:
            raise ValueError("This report belongs to a different baseline.")
        for pattern in report["candidates"]:
            label = pattern["title"]
            if label in plot["axis"]:
                raise ValueError("Use distinct candidate and measurement names.")
            plot["axis"].append(label)
    plot["width"] = max(
        plot.get("width", 0),
        len(plot["axis"]) * (max(map(len, plot["axis"])) * 11 + 20),
    )
    return assemble(config, plot, tile, mode=mode, demo=demo)


def assemble(config, plot, tile, *, mode, demo=False, city=None):
    """Use one node graph for frozen packets and input-free city examples."""
    base = json.loads((TILE2NET / "examples/tile2net.trill.json").read_text())[
        "dataflow"
    ]
    nodes, edges = [], []
    scope = f".{city}" if city else ""
    studio_package = STUDIO_PACKAGE + scope
    review_package = REVIEW_PACKAGE + scope
    packages = [
        f"{studio_package}@1",
        f"{review_package}@1",
        "curio.streetvision@1",
    ]

    def add(ident, kind, title, x, y, width, height, content, goal):
        nodes.append(
            {
                "id": ident,
                "type": kind,
                "title": title,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "goal": goal,
                "content": content
                if isinstance(content, str)
                else json.dumps(content, indent=2),
                "in": "DEFAULT",
                "out": "DEFAULT",
                "metadata": {"keywords": [], "packageTemplateLabel": title},
            }
        )

    if demo:
        packages.append("example.sidewalk-fixture@1")
        for i, (ident, file, name) in enumerate(
            [
                (IMAGE, "streets", "Example streets"),
                (BASE, "baseline", "Example baseline"),
            ]
        ):
            add(
                ident,
                "example.sidewalk-fixture/" + file,
                name,
                0,
                i * 420,
                435,
                355,
                (ROOT / f"fixture/sources/{file}.py").read_text(),
                "Synthetic drawing and test features only. No inference.",
            )
    else:
        packages.extend(base["packages"])
        for i, node in enumerate(base["nodes"][:2]):
            # The standalone extraction example saves its output. In this
            # workflow all nodes follow the user's Curio save preferences.
            node.pop("saveOutputDataset", None)
            nodes.append(dict(node, x=0, y=i * 420, width=435, height=355))
    suffix = {"baseline": "", "stewards": "-stewards", "interactive": "-combined"}[mode]
    if suffix:
        packages.append("model.sidewalk.stewards-dorchester@1")
    if mode == "interactive":
        packages.append("model.local.geoai-buildings@1")
    source = (ROOT / f"model-studio/sources/model-studio{suffix}.py").read_text()
    if city:
        source = source.replace(
            "chicago_model_studio", "sidewalk_studio_" + city.replace("-", "_")
        )
    add(
        MODEL,
        f"{studio_package}/model-studio",
        "Model Studio",
        535,
        0,
        555,
        540,
        source.replace('"262144_262143"', json.dumps(tile)),
        "Prepare separate editable layers and model proposals.",
    )
    keys = {
        item["dataRef"]: item["selectFields"][0]
        for item in map_config()["map"]["layerRefs"][1:]
    }
    add(
        EDITOR,
        "curio.builtin/edit-features",
        "Map Editor",
        535,
        620,
        555,
        365,
        f"return curio_edit_features(input_0, [], keys={json.dumps(keys)})\n",
        "Record edits on copies. Keep the original baseline upstream.",
    )
    add(
        MAP,
        "curio.builtin/autk-grammar",
        "Autark",
        1180,
        0,
        895,
        760,
        map_config(),
        "Compare proposals and edited features on one map.",
    )
    add(
        TYPES,
        f"{review_package}/review",
        "Typology Studio",
        2150,
        0,
        570,
        595,
        config,
        "Inspect recurring configurations and audit the sampled cases on Autark.",
    )
    add(
        PCP,
        "curio.builtin/autk-grammar",
        "Sidewalk Typology PCP",
        1180,
        845,
        1540,
        485,
        {"plot": plot},
        "Brush measured cases or select a candidate heading to locate its tiles.",
    )
    add(
        STREET,
        "curio.streetvision/street-view-panorama",
        "Street View Panorama",
        2150,
        1420,
        570,
        525,
        {"mapNodeId": MAP, "mapMarkerStyle": "stewards"},
        "Optional street-level context. Leave unconfigured for local-only work.",
    )
    adapter_type = f"{studio_package}/prediction-rows"
    adapter_code = (ROOT / "model-studio/sources/prediction-rows.py").read_text()
    if mode == "interactive":
        # The companion verifies the exact adapter code before accepting gallery events.
        adapter_type = "curio.builtin/python-computation"
        source = (
            ROOT / "model-studio/sources/studio/recife/nativePredictionReview.tsx"
        ).read_text()
        adapter_code = source.split("export const NATIVE_PREDICTION_ROWS_CODE = `", 1)[
            1
        ].split("`;", 1)[0]
    add(
        ROWS,
        adapter_type,
        "Prediction previews",
        535,
        1070,
        555,
        370,
        adapter_code,
        "Pair each proposal with the aerial image at its location.",
    )
    add(
        GALLERY,
        "curio.builtin/vis-simple",
        "Simple View",
        1180,
        1420,
        895,
        525,
        "",
        "Display Model Studio predictions over their aerial crops.",
    )

    def connect(a, b, port="in"):
        link = port == "in/out"
        edge = {
            "id": a + "-to-" + b,
            "source": a,
            "target": b,
            "sourceHandle": "in/out" if link else "out",
            "targetHandle": port,
        }
        if link:
            edge["type"] = "Interaction"
        edges.append(edge)

    for a, b in [
        (IMAGE, BASE),
        (BASE, MAP),
        (BASE, TYPES),
        (IMAGE, MODEL),
        (MODEL, EDITOR),
        (TYPES, PCP),
        (MODEL, ROWS),
        (ROWS, GALLERY),
    ]:
        connect(a, b)
    for a, b in [(BASE, MODEL), (EDITOR, MAP)]:
        connect(a, b, "in_1")
    if mode != "interactive":
        connect(IMAGE, ROWS, "in_1")
    for a, b in [(TYPES, MAP), (EDITOR, MAP), (PCP, TYPES), (MAP, STREET)]:
        connect(a, b, "in/out")
        edges[-1]["id"] += "-selection"
    if mode == "interactive":
        connect(MODEL, MAP, "in/out")
        connect(GALLERY, MODEL, "in/out")
    return {
        "dataflow": {
            "name": "Sidewalk Stewards"
            + (" · Synthetic walkthrough" if demo else " · Tile2Net integration"),
            "description": "Inspect a baseline, test proposals, review candidate patterns and edit separate copies.",
            "task": "Run Example streets and Example baseline first."
            if demo
            else "Choose the RGB GeoTIFF used by this evidence packet.",
            "timestamp": 0,
            "provenance_id": "sidewalk-stewards-" + ("demo" if demo else mode),
            "packages": packages,
            "nodes": nodes,
            "edges": edges,
        }
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument(
        "--mode", choices=("baseline", "stewards", "interactive"), default="baseline"
    )
    parser.add_argument("--tile")
    args = parser.parse_args()
    flow = build(args.packet, demo=args.demo, mode=args.mode, tile=args.tile)
    with args.output.open("x") as dest:
        dest.write(json.dumps(flow, indent=2, ensure_ascii=False) + "\n")

"""Build a reproducible four-case fixture with schematic streets and no research imagery."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixture" / "sources"))
from sidewalk_fixture import scene

DEMO_RUN = "0123456789abcdef" * 4
PACKET = "synthetic-sidewalk-v1"
AXES = [
    "Plaza",
    "Walkway",
    "Meander",
    "Fragmented",
    "Roadway",
    "Vegetation",
    "Road mark",
    "Uncertain pixels",
]
KEYS = [
    "plaza",
    "walkway",
    "meander",
    "fragmented",
    "roadway",
    "vegetation",
    "roadMark",
]


def write_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def bounds(x, y):
    def lon(i):
        return i / 2**19 * 360 - 180

    def lat(j):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * j / 2**19))))

    return [lon(x - 0.5), lat(y + 1.5), lon(x + 1.5), lat(y - 0.5)]


def build(output):
    output.mkdir(parents=True, exist_ok=False)
    layers = scene()
    cases, measures = {}, []
    for i in range(4):
        row, col = divmod(i, 2)
        x, y = 262144 + col, 262143 + row
        case, tile = f"W{i + 1:02}", f"{x}_{y}"
        hashes = {}
        for kind, image in layers.items():
            target = output / f"{case}-{kind}.jpg"
            image.crop((col * 256, row * 256, col * 256 + 512, row * 256 + 512)).save(
                target, quality=92
            )
            hashes[kind] = hashlib.sha256(target.read_bytes()).hexdigest()
        cases[case] = {
            "tileId": tile,
            "anchorPixel": [174, 256],
            "cropBoundsLonLat": bounds(x, y),
            "networkFeaturesInCrop": 3,
            "sha256": hashes,
        }
        parent = y // 2
        # Deliberately fabricated test values, shared by cases in the same z18 context.
        fractions = [
            (0.04, 0.10, 0.005, 0.08, 0.36, 0.22, 0.01),
            (0.12, 0.07, 0.01, 0.03, 0.29, 0.30, 0.02),
        ][row]
        measures.append(
            {
                "caseId": case,
                "tileId": tile,
                "contextId": f"18/{x // 2}/{parent}",
                **dict(zip(KEYS, fractions)),
                "uncertainPixels": [2400, 1800, 500, 650][i],
                "confidenceValidPixels": 65536,
            }
        )
    items = [{"id": name, "tileId": case["tileId"]} for name, case in cases.items()]
    info = {"packet": PACKET, "baselineRunId": DEMO_RUN}
    write_json(output / "candidate-provenance.json", {**info, "cases": cases})
    write_json(
        output / "morphology-metrics.json",
        {
            **info,
            "method": {"confidenceMaximumByteExclusive": 200, "synthetic": True},
            "cases": measures,
        },
    )
    write_json(
        output / "candidate-cards.json",
        {
            "cases": items,
            "cards": [
                {
                    "id": "demo-gap",
                    "title": "Synthetic driveway gaps",
                    "definition": "The drawn sidewalk spans a driveway but both simulated outputs stop at its edges.",
                    "condition": "A visible driveway intersects the sidewalk.",
                    "errorTest": "Check whether the saved path continues through the driveway.",
                    "include": "Driveway across a continuous walking surface.",
                    "exclude": "No driveway in the marked stretch.",
                    "examples": [
                        {"caseId": i, "reason": "Schematic gap"} for i in ("W01", "W02")
                    ],
                    "counterexamples": [
                        {"caseId": i, "reason": "Schematic continuous path"}
                        for i in ("W03", "W04")
                    ],
                    "limits": "Fabricated demonstration. Cases overlap and do not support statistical inference.",
                }
            ],
        },
    )
    write_json(
        output / "agent-report.json",
        {
            "runId": DEMO_RUN,
            "auditIds": ["W02", "W03"],
            "status": "Synthetic example · Provisional results only",
            "candidates": [
                {
                    "id": "demo-gap",
                    "title": "Driveway gap",
                    "condition": "Sidewalk through a driveway",
                    "discrepancy": "Missing segment",
                    "caseIds": ["W01", "W02"],
                    "blocks": 1,
                }
            ],
        },
    )
    write_json(output / "baseline.json", {"provenance": {"run_id": DEMO_RUN}})
    write_json(
        output / "review-config.json",
        {
            "mapNodeId": "inspect-network",
            "pcpNodeId": "west-loop-typology-pcp",
            "mapLayer": "coverage",
            "selectionField": "tile_id",
            "expectedRunId": DEMO_RUN,
            "packet": {"packet": PACKET, "cases": items},
        },
    )
    write_json(
        output / "pcp.json",
        {
            "plot": {
                "dataRef": "west_loop_typology_metrics",
                "mark": "parallel-coordinates",
                "axis": AXES,
                "title": "Synthetic cover (%) · Low-confidence pixels",
                "width": 1480,
                "events": ["brushY"],
                "selectFields": ["case_id"],
                "margins": {"left": 88, "right": 96, "top": 75, "bottom": 36},
            }
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)

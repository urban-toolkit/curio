#!/usr/bin/env python3
"""Write example 40, where the Loop's tallest buildings stand: SCOUT's Chicago
Loop buildings shown two ways, linked, and pinned to a dashboard.

- A Python Computation node loads the buildings and their heights from the
  Data Catalog (``data.scout.loop-buildings``), as example 24's loader does,
  and keeps those at least as tall as its Minimum height widget, a slider, the
  tallest first. It marks the frame as buildings, so an Autark map extrudes
  each footprint to its height.
- A Vega-Lite bar chart of their heights and an Autark map of the buildings,
  both fed by that node, so the server holds their data.
- An interaction edge links the chart and the map. Both select by the
  buildings' id: the chart's point selection names ``building_id`` in its
  ``fields``, and the map's layer names it in ``selectFields``.
- The Python node, the chart and the map are pinned to the dashboard: the
  Python node's tile shows its slider in place of its code, beside the chart
  and the map.

    python scripts/build_example_loop_tallest_buildings.py

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file. It keeps the layout saved on the canvas (``keep_canvas``).
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "40-loop-tallest-buildings-linked-views.json"
NAME = "Linked views: the Loop's tallest buildings"
BUILDINGS = "data.scout.loop-buildings"
STAMP = "2026-12-19T00:00:00Z"

#: The node ids, which the tests and the walkthrough name.
TALL = "tall-buildings"
CHART = "height-chart"
MAP = "building-map"
#: The column that keys both views' selections.
KEY = "building_id"
#: Picked and lit, on the chart and on the map alike.
PICKED = "#e45756"

TALL_CODE = (
    "# SCOUT's Chicago Loop buildings, with their heights in meters.\n"
    f'buildings = curio_load_data("{BUILDINGS}")\n'
    "\n"
    "# The buildings at least as tall as the minimum height, the tallest first.\n"
    'tall = buildings[buildings["height"] >= [!! min_height !!]]\n'
    f'tall = tall.sort_values(["height", "{KEY}"], ascending=[False, True], ignore_index=True)\n'
    "\n"
    "# Mark the frame as buildings, so an Autark map extrudes each footprint\n"
    "# to its height.\n"
    'tall.metadata = {"layerType": "buildings"}\n'
    "return tall\n"
)
#: The Minimum height control: 100 m keeps 37 of the 123 buildings, and 230 m,
#: its most, the four tallest.
MIN_HEIGHT = {
    "name": "min_height",
    "type": "slider",
    "label": "Minimum height",
    "default": 100,
    "options": {"min": 0, "max": 230, "step": 10, "units": "m"},
}

CHART_SPEC = {
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "description": "Each building's height, the tallest first. A click on a bar picks its building.",
    "params": [{"name": "pick", "select": {"type": "point", "fields": [KEY]}}],
    "mark": {"type": "bar", "cursor": "pointer"},
    "encoding": {
        "x": {"field": KEY, "type": "nominal", "sort": "-y", "title": "Building"},
        "y": {"field": "height", "type": "quantitative", "title": "Height (m)"},
        "color": {
            # Its own pick, and a pick on the map, which marks the rows it
            # names as interacted.
            "condition": [
                {"param": "pick", "empty": False, "value": PICKED},
                {"test": "datum.interacted === '1'", "value": PICKED},
            ],
            "value": "#4c78a8",
        },
        "tooltip": [
            {"field": KEY, "type": "nominal", "title": "Building"},
            {"field": "height", "type": "quantitative", "title": "Height (m)"},
        ],
    },
}

MAP_SPEC = {
    "map": {
        "highlightColor": PICKED,
        "layerRefs": [
            {
                "dataRef": "[!! input_0 !!]",
                "isPick": True,
                "selectFields": [KEY],
                "getFnv": "height",
                "getFnvType": "quantitative",
                "colorMapInterpolator": "interpolateViridis",
                # Fixed, so a building keeps its color whatever the minimum.
                "colorMapRange": [0, 240],
                "title": "Building height (m)",
            }
        ],
    }
}

#: id, type, title, goal, content, x, y, widgets
NODES = [
    (TALL, "curio.builtin/python-computation", "Tall buildings",
     "Load SCOUT's 123 Chicago Loop buildings and their heights from the Data Catalog, and keep those at least "
     "as tall as the minimum height, the tallest first.",
     TALL_CODE, 0, 215, [MIN_HEIGHT]),
    (CHART, "curio.builtin/vis-vega", "Building heights",
     "Chart the buildings' heights, the tallest first; a click on a bar picks its building on the map.",
     json.dumps(CHART_SPEC, indent=2), 645, 0, []),
    (MAP, "curio.builtin/autk-grammar", "Building map",
     "Draw the buildings in 3D, colored by height; a pick on a building picks its bar in the chart.",
     json.dumps(MAP_SPEC, indent=2), 645, 430, []),
]
#: The dashboard: the Python node's tile, its slider in place of its code, in
#: a column at the left, then the chart and the map, across 1280 px.
LAYOUT = {
    TALL: {"dashboardX": 0, "dashboardY": 0, "dashboardWidth": 280, "dashboardHeight": 460},
    CHART: {"dashboardX": 290, "dashboardY": 0, "dashboardWidth": 490, "dashboardHeight": 460},
    MAP: {"dashboardX": 790, "dashboardY": 0, "dashboardWidth": 490, "dashboardHeight": 460},
}
assert set(LAYOUT) <= {node[0] for node in NODES}, "A key that names no node would silently leave its tile off."
#: source, target: the Python node feeds both views on data edges.
EDGES = [(TALL, CHART), (TALL, MAP)]
#: The interaction edge, both ways: the chart and the map.
LINKS = [(CHART, MAP)]


def build() -> dict:
    nodes = []
    for node_id, typ, title, goal, content, x, y, widgets in NODES:
        metadata = {"keywords": []}
        if widgets:
            metadata["widgets"] = widgets
        nodes.append({
            "id": node_id, "type": typ, "x": x, "y": y, "content": content, "out": "DEFAULT", "in": "DEFAULT",
            "goal": goal, "metadata": metadata, "title": title, "dashboardPinned": True, **LAYOUT[node_id],
        })
    edges = [{"id": f"reactflow__edge-{s}out-{t}in", "source": s, "sourceHandle": "out", "target": t,
              "targetHandle": "in"} for s, t in EDGES]
    edges += [{"id": f"reactflow__edge-{s}in/out-{t}in/out", "source": s, "sourceHandle": "in/out", "target": t,
               "targetHandle": "in/out", "type": "Interaction"} for s, t in LINKS]
    return {"dataflow": {
        "categories": {"city": ["Chicago"], "topic": ["Building and energy"], "complexity": ["Beginner"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "SCOUT's 123 Chicago Loop buildings from the Data Catalog, kept by a Python step at a minimum height, "
            "the tallest first, and shown two ways: a Vega-Lite chart of their heights and an Autark map of the "
            "buildings in 3D, colored by height. The two are linked by the buildings' id, so a click on a bar "
            "lights its building on the map and a pick on a building lights its bar. The step's Minimum height "
            "slider, the chart and the map are pinned to the dashboard."
        ),
        "task": "Find where the Loop's tallest buildings stand.",
        "timestamp": 0,
        "provenance_id": "loop-tallest-buildings-linked-views",
        "packages": [],
        "datasets": [{"datasetId": BUILDINGS, "dirName": f"{BUILDINGS}@1", "origin": "imported",
                      "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP}],
    }}


#: What a save on the canvas sets on a node: kept from the shipped file.
CANVAS_KEYS = ("x", "y", "width", "height")


def keep_canvas(flow: dict) -> dict:
    """Keep the layout arranged on the canvas and saved into the shipped file
    (each node's place and size). A node the file does not have keeps its own
    place."""
    if not OUT.exists():
        return flow
    old = {n["id"]: n for n in json.loads(OUT.read_text(encoding="utf-8"))["dataflow"].get("nodes") or []}
    for n in flow["dataflow"]["nodes"]:
        if n["id"] not in old:
            continue
        for key in CANVAS_KEYS:
            if key in old[n["id"]]:
                n[key] = old[n["id"]][key]
            else:
                n.pop(key, None)
    return flow


def main() -> None:
    OUT.write_text(json.dumps(keep_canvas(build()), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()

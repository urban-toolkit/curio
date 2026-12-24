#!/usr/bin/env python3
"""Write example 42, a review of the sidewalk map that Tile2Net draws of
Chicago's West Loop from Cook County's aerial photo: which places a person
looks at first, what they find there, and how the map is put right.

- A Data Loading node reads the photo, an endpoint of the Discovery Catalog.
- Extract Sidewalks and Screen Tiles are the package's own nodes, their code
  and widgets read from ``packages/model.curio.tile2net@1``. Only the tiles
  their line names change: the box ``BOX``, which holds the 960 tiles of zoom
  19 of 60 whole windows, and the most windows one run reads.
- The review is the one the package's skill writes: a Map Editor holds the
  network, the screened tiles and a new layer, ``findings``, with four findings
  in it, an Autark map draws them, and a parallel coordinates plot of the tiles
  is linked to the map by ``tile_id``. This example adds the photo, the areas
  and the file, and gives the plot a node of its own: a plot in the map's own
  document is linked to one of its layers, whose lit squares hide the photo,
  while a plot beside it lights the photo's tiles, which stay clear.
- The Map Editor's output is saved to the Data Catalog at each run, for other
  dataflows to load.

    python scripts/build_example_west_loop_sidewalk_review.py [--photo <dataset id>] [--out <file>]

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file. It keeps the layout saved on the canvas (``keep_canvas``).
``--photo`` names another dataset of the same photo, such as the one an add
from the Discovery Catalog makes, for a copy to try on a Curio that lacks the
shipped one; write that copy elsewhere, with ``--out``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "42-west-loop-sidewalk-review.json"
PACKAGE = REPO / "packages" / "model.curio.tile2net@1"
NAME = "Tile2Net: a review of the West Loop's sidewalk map"
PHOTO = "data.cookcounty.aerial-photo-2025"
STAMP = "2026-12-23T00:00:00Z"

#: The node ids, which the tests and the walkthrough name.
LOADER = "west-loop-photo"
SIDEWALKS = "west-loop-sidewalks"
SCREEN = "tile-screen"
DRAWN = "drawn-network"
TILES = "screened-tiles"
AREAS = "drawn-areas"
EDITOR = "fixed-network"
PLOT = "tile-plot"
REVIEW = "tile-review"
LINES = "fixed-lines"
EXPORT = "network-file"

#: The area, west, south, east and north in degrees: the 960 photo tiles of
#: zoom 19 of 60 windows of zoom 17 (columns 33614 to 33625, rows 48711 to
#: 48715), from Damen Avenue to the Kennedy Expressway. They come with Curio
#: (``TILE_PLAN`` in ``scripts/record_discovery_fixtures.py``).
BOX = "(-87.676, 41.8778, -87.644, 41.8879)"
WINDOWS = 60
#: The whole area, left of the map's middle, so that its legend covers none of it.
CAMERA = {"center": [-87.655989, 41.882854], "zoom": 15.2}

#: One color for each kind of area or line, as in example 41.
KINDS = {"sidewalk": "#1b9e77", "crosswalk": "#d95f02", "sidewalk_connection": "#7570b3"}

LOADER_CODE = """\
collection = curio_load_collection("{photo}")

return collection
"""


def template(name: str) -> tuple[dict, str]:
    """A node of the Tile2Net package: its template and its code, with the tiles of ``BOX``."""
    held = next(t for t in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"] if t["id"] == name)
    code = (PACKAGE / held["source"]).read_text(encoding="utf-8")
    assert code.count("tiles=None") == 1, f"{name} names its tiles another way now."
    return held, code.replace("tiles=None", f"bounds={BOX}")


EXTRACT, SIDEWALKS_CODE = template("extract-sidewalks")
SIDEWALKS_WIDGETS = [{**w, "value": WINDOWS} if w["name"] == "max_windows" else w for w in EXTRACT["widgets"]]
SCREENING, SCREEN_CODE = template("screen-tiles")

#: The review's Map Editor call, the skill's, with four findings drawn on the
#: map of the finished example by mouse: the edits are those the node wrote,
#: their corners to the centimeter.
EDITOR_CODE = """\
return curio_edit_features([input_0, input_1], [
    {"op": "add", "layer": "findings", "id": "new-1", "geometry": {"type": "Polygon", "coordinates": [[[-9756764.14, 5115375.69], [-9756683.11, 5115391.29], [-9756679.76, 5115381.26], [-9756760.79, 5115365.66], [-9756764.14, 5115375.69]]]}, "crs": "EPSG:3395", "values": {"verdict": "Mapping issue", "discrepancy": "Extra mapping", "condition": "Other", "observation": "This is a sign bridge over the Kennedy Expressway, drawn as a crosswalk. Nobody walks here.", "tile_id": "19/134500/194847"}},
    {"op": "add", "layer": "findings", "id": "new-2", "geometry": {"type": "Polygon", "coordinates": [[[-9757655.12, 5114370.84], [-9757567.39, 5114371.95], [-9757567.39, 5114360.81], [-9757655.12, 5114359.14], [-9757655.12, 5114370.84]]]}, "crs": "EPSG:3395", "values": {"verdict": "Mapping issue", "discrepancy": "Missing or broken", "condition": "Tree canopy", "observation": "The north sidewalk has no line for about 60 m from the corner, where street trees cover it.", "tile_id": "19/134488/194861"}},
    {"op": "add", "layer": "findings", "id": "new-3", "geometry": {"type": "Polygon", "coordinates": [[[-9760054.73, 5114177.31], [-9760041.87, 5114214.63], [-9759979.84, 5114214.63], [-9759979.84, 5114191.23], [-9760015.05, 5114181.76], [-9760054.73, 5114177.31]]]}, "crs": "EPSG:3395", "values": {"verdict": "Unclear", "condition": "Open paving", "observation": "Lines zigzag across a paved courtyard between two buildings. From above I cannot tell where people walk.", "tile_id": "19/134457/194863"}},
    {"op": "add", "layer": "findings", "id": "new-4", "geometry": {"type": "Polygon", "coordinates": [[[-9759878.68, 5114503.34], [-9759807.76, 5114504.6], [-9759807.76, 5114494.56], [-9759824.93, 5114488.09], [-9759857.78, 5114487.57], [-9759878.68, 5114493.3], [-9759878.68, 5114503.34]]]}, "crs": "EPSG:3395", "values": {"verdict": "Looks right", "condition": "Open paving", "observation": "A wide paved walk runs along the arena's south side, and one line follows it from end to end. Nothing to mend.", "tile_id": "19/134459/194859"}},
], key="segment_id", layer="input_0", keys={"input_1": "tile_id"}, new_layers=[{"name": "findings", "geometry": "Polygon", "properties": [{"name": "verdict", "type": "choice", "required": True, "choices": ["Looks right", "Unclear", "Mapping issue"]}, {"name": "discrepancy", "type": "choice", "choices": ["Missing or broken", "Extra mapping", "Misaligned", "Wrong connection", "Other issue"]}, {"name": "condition", "type": "choice", "choices": ["Driveway apron", "Open paving", "Tree canopy", "Shadows", "Raised curb", "Crossing", "Unpaved edge", "Other", "Condition unclear"]}, {"name": "observation", "type": "text"}, {"name": "tile_id", "type": "text"}]}], crs="EPSG:3395", by_input=True)
"""

#: The areas the model found, for the map. Autark keeps a map's shapes on a grid
#: of a centimeter and draws none of a table when one of them would touch itself
#: there, as one of the sidewalks' areas does.
AREAS_CODE = """\
import pandas as pd

# The areas Tile2Net found, in the map's coordinates, on the centimeter grid the map keeps them on.
areas = pd.concat([[!! input_0:sidewalk_polygons !!], [!! input_0:crossing_polygons !!]], ignore_index=True).to_crs(3395)
areas = areas.set_geometry(areas.geometry.set_precision(0.01))
return areas.loc[~areas.is_empty, ["f_type", "geometry"]]
"""

#: What is picked or lit, on the map and in the plot alike.
LIT = "#2962ff"
#: The network's lines, which stand out on dark roofs and on light streets.
LINE = "#ffe600"
FINDING = "#e7298a"
#: A brush in the plot lights the photo's own tiles, which stay clear, and not
#: the layer of tiles, whose squares Autark draws solid when they are lit.
REVIEW_SPEC = {
    "map": {
        "basemap": {"source": {"urlTemplate": "[!! input_1 !!]", "attribution": ""}, "isPick": True, "pickZoom": 19},
        "camera": CAMERA,
        "highlightColor": LIT,
        "layerRefs": [
            {"dataRef": "[!! input_0:input_1 !!]", "title": "Tiles", "opacity": 0.1},
            {"dataRef": "[!! input_2 !!]", "title": "Areas", "getFnv": "f_type", "colorMapDomain": ["sidewalk", "crosswalk"],
             "colorMapCategoryColors": [KINDS["sidewalk"], KINDS["crosswalk"]], "opacity": 0.6, "stroke": False, "legend": True},
            {"dataRef": "[!! input_0:findings !!]", "title": "Findings", "color": FINDING, "opacity": 0.5},
            {"dataRef": "[!! input_0:input_0 !!]", "title": "Network", "selectFields": ["segment_id"], "color": LINE, "width": 2},
        ],
    },
}

#: A plot that people brush takes its colors from Autark's own list, in the
#: order of ``colorMapDomain``. The first is a blue too near ``LIT``, so a word no
#: tile holds takes it; a flagged tile's line takes the second, amber, and the
#: other tiles' lines stay gray. The tiles the screen could not measure are left
#: out: they have no value on the last measures' axes, where a brush would light
#: them all the same.
PLOT_SPEC = {
    "plot": {
        "mark": "parallel-coordinates",
        "title": "Pixels of each map tile",
        "dataRef": "[!! input_0 !!]",
        "filter": [{"attribute": "unresolved", "op": "==", "value": 0}],
        "axis": ["sidewalk_pixels", "uncertain_pixels", "strip_pixels", "unsupported_pixels", "flagged"],
        "axisLabels": ["Sidewalk", "Uncertain", "Strip", "Unsupported", "Flagged"],
        "color": "flagged",
        "colorMapDomain": ["unused", "1"],
        "events": ["brushY"],
        "selectFields": ["tile_id"],
        "highlightColor": LIT,
        "margins": {"left": 50, "right": 30, "top": 64, "bottom": 12},
    },
}

LINES_CODE = """\
return [!! input_0:input_0 !!].to_crs(4326)
"""
EXPORT_CODE = (REPO / "packages" / "curio.builtin@1" / "sources" / "data-export.py").read_text(encoding="utf-8")
EXPORT_WIDGETS = [
    {"name": "file_name", "type": "text", "label": "File name", "default": "west-loop-network"},
    {"name": "part", "type": "text", "label": "Part", "default": ""},
]


def grammar(document: dict) -> str:
    return json.dumps(document, indent=2)


AUTARK = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
#: id, type, title, goal, content, x, y, width, height, and what its metadata
#: holds.
NODES = [
    (LOADER, "curio.builtin/data-loading", "County's photo",
     "Read Cook County's aerial photo of 2025, an endpoint of the Discovery Catalog, whose service streams it to the map.",
     LOADER_CODE, 0, 366, 570, 350, {}),
    (SIDEWALKS, "model.curio.tile2net/extract-sidewalks", "Sidewalks",
     "Find the sidewalks, crosswalks and roads of the West Loop with Tile2Net, and draw the network from them.",
     SIDEWALKS_CODE, 690, 430, 570, 350, {"widgets": SIDEWALKS_WIDGETS}),
    (SCREEN, "model.curio.tile2net/screen-tiles", "Screen the tiles",
     "Name the map tiles where the model's mask and its lines disagree, for a person to look at.",
     SCREEN_CODE, 1380, 0, 570, 350, {"widgets": SCREENING["widgets"]}),
    (DRAWN, PYTHON, "Network", "Take the network's lines, in the map's own coordinates.",
     "return [!! input_0:pedestrian_network_map !!]\n", 1402, 430, None, None, {}),
    (TILES, PYTHON, "Tiles", "Take the screened tiles, a row for each.", "return [!! input_0:tiles !!]\n", 2070, 720, None, None, {}),
    (AREAS, PYTHON, "Areas", "Take the areas of the sidewalks and crosswalks, in the map's own coordinates.",
     AREAS_CODE, 1402, 860, None, None, {}),
    (EDITOR, "curio.builtin/edit-features", "Sidewalk network, fixed",
     "Add a person's findings on the tiles, each with a verdict and an observation, in a layer of their own. More "
     "findings, and fixes of the network's lines, can be made here before Commit edits.",
     EDITOR_CODE, 2775, 325, 680, 560, {}),
    (REVIEW, AUTARK, "Review the tiles",
     "Draw the tiles, the areas, the findings and the network on the photo.",
     grammar(REVIEW_SPEC), 3635, 622, 1275, 440, {}),
    (PLOT, AUTARK, "The tiles' measures",
     "Plot the measures of each tile the screen could measure, and light the brushed ones on the map.",
     grammar(PLOT_SPEC), 2715, 965, 800, 440, {}),
    (LINES, PYTHON, "Fixed lines", "Take the network as fixed, in longitude and latitude.", LINES_CODE, 4010, 192, None, None, {}),
    (EXPORT, "curio.builtin/data-export", "Export", "Hand on the fixed network as a GeoJSON file.", EXPORT_CODE, 5030, 192, None, None,
     {"widgets": EXPORT_WIDGETS}),
]
#: source, target, in the order of the target's inputs: the first is input_0.
EDGES = [
    (LOADER, SIDEWALKS), (LOADER, SCREEN), (SIDEWALKS, SCREEN),
    (SIDEWALKS, DRAWN), (SCREEN, TILES), (SIDEWALKS, AREAS),
    (DRAWN, EDITOR), (TILES, EDITOR),
    (EDITOR, REVIEW), (LOADER, REVIEW), (AREAS, REVIEW),
    (TILES, PLOT),
    (EDITOR, LINES), (LINES, EXPORT),
]
#: The Map Editor and the plot, each linked both ways with the map.
LINKED = [(EDITOR, REVIEW), (PLOT, REVIEW)]
LAYOUT = {
    REVIEW: {"dashboardX": 0, "dashboardY": 0, "dashboardWidth": 1280, "dashboardHeight": 440},
    PLOT: {"dashboardX": 0, "dashboardY": 450, "dashboardWidth": 1280, "dashboardHeight": 290},
}


def build(photo: str = PHOTO) -> dict:
    nodes = []
    for node_id, typ, title, goal, content, x, y, width, height, held in NODES:
        size = {"width": width, "height": height} if width else {}
        pinned = {"dashboardPinned": True, **LAYOUT[node_id]} if node_id in LAYOUT else {}
        saved = {"saveOutputDataset": True} if node_id == EDITOR else {}
        nodes.append({
            "id": node_id, "type": typ, "x": x, "y": y, **size,
            "content": content.replace("{photo}", photo) if node_id == LOADER else content,
            "out": "DEFAULT", "in": "DEFAULT", "goal": goal, "metadata": {"keywords": [], **held}, "title": title, **pinned, **saved,
        })
    edges, inputs = [], {}
    for source, target in EDGES:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out",
                      "target": target, "targetHandle": circle})
    for source, target in LINKED:
        edges.append({"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source,
                      "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"})
    return {"dataflow": {
        "categories": {"city": ["Chicago"], "topic": ["Mobility and streets"], "complexity": ["Advanced"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "Tile2Net draws the sidewalks and crosswalks of Chicago's West Loop from Cook County's aerial photo of 2025, "
            "which the map streams from the county's service, and a person reviews what it drew. A screen names the map "
            "tiles where the model's mask and its lines disagree. A parallel coordinates plot shows the tiles' "
            "measures, and a brush in it lights its tiles on the photo. A Map Editor keeps a judgment of each place, "
            "four of them written already, and the fixes of the network's lines, saves its output to the Data Catalog at "
            "each run, and hands the fixed network on to a GeoJSON file. The map and the plot are pinned to the "
            "dashboard."
        ),
        "task": "Review the sidewalk map a model draws of Chicago's West Loop, and put it right.",
        "timestamp": 0,
        "provenance_id": "west-loop-sidewalk-review",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": photo, "dirName": f"{photo}@1", "origin": "imported", "producerNodeId": None,
                      "consumerNodeIds": [], "installedAt": STAMP}],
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
    parser = argparse.ArgumentParser(description="Write example 42.")
    parser.add_argument("--photo", default=PHOTO, help="another dataset of the same photo, for a copy to try elsewhere")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    args = parser.parse_args()
    if args.photo != PHOTO and args.out.resolve() == OUT:
        parser.error("a copy with another photo is not the shipped file: name another one with --out")
    args.out.write_text(json.dumps(keep_canvas(build(args.photo)), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()

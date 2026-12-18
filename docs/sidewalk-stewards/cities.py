"""Build two independent Curio workflows without opening any private projects."""

import argparse
import json
from pathlib import Path

import workflow

# Northwest z19 tile, then the initial Model Studio tile.
CITIES = {
    "chicago-west-loop": ("Chicago West Loop", 134469, 194848, "134481_194857"),
    "dorchester": ("Dorchester, Boston", 158598, 193981, "158648_194027"),
}

# Grid width, height and available tile count.
GRIDS = {
    "chicago-west-loop": (30, 20, 600),
    "dorchester": (100, 92, 9200),
}

# Preserve the West Loop canvas arrangement, with the chart above the map.
PLACEMENT = {
    workflow.MODEL: (540, 23),
    workflow.TYPES: (529, -717),
    workflow.PCP: (1171, -717),
    workflow.STREET: (2168, -6),
    workflow.GALLERY: (1204, 926),
}


def tile_bounds(city):
    """Return the selected half-open z19 grid, with y increasing southward."""
    _, x, y, _ = CITIES[city]
    width, height, _ = GRIDS[city]
    return [x, y, x + width, y + height]


def build(city):
    """Make one importable graph. The local review package supplies the cases."""
    title, _, _, tile = CITIES[city]
    config = {
        "mapNodeId": workflow.MAP,
        "pcpNodeId": workflow.PCP,
        "mapLayer": "coverage",
        "selectionField": "tile_id",
        "localTileBounds": tile_bounds(city),
        "requireTileClassification": True,
        "expectedTileCount": GRIDS[city][2],
    }
    plot = workflow.baseline_plot()
    plot.update(title="Tile measurements · Candidate matches", width=1480)
    spec = workflow.assemble(config, plot, tile, mode="interactive", city=city)
    flow = spec["dataflow"]
    flow.update(
        name=f"{title} · Sidewalk Stewards",
        description=(
            f"Explore candidate patterns across {GRIDS[city][2]:,} available tiles "
            f"in {title}. Check a small sample and edit a copy of the baseline."
        ),
        provenance_id=f"sidewalk-stewards-{city}",
        task=f"Choose the local {title} z19 RGB GeoTIFF and run Tile2Net.",
    )
    nodes = {node["id"]: node for node in flow["nodes"]}
    for key, (left, top) in PLACEMENT.items():
        nodes[key].update(x=left, y=top)
    nodes[workflow.TYPES].update(width=566, height=484)
    nodes[workflow.IMAGE]["metadata"]["widgets"][0]["label"] = f"{title} orthophoto"
    nodes[workflow.BASE]["content"] = nodes[workflow.BASE]["content"].replace(
        "run_tile2net", "run_city_tile2net"
    )
    nodes[workflow.BASE]["goal"] = (
        "Process the full imagery grid in batches and build a single Tile2Net baseline."
    )
    grammar = workflow.map_config()
    grammar["map"]["basemap"] = {
        "title": f"{title} orthophoto",
        "opacity": 1,
        "source": {
            "urlTemplate": f"/sidewalk-imagery/{city}/{{z}}/{{x}}/{{y}}.png",
            "attribution": f"Local orthophoto · {title}",
            "tileSize": 256,
            "minZoom": 12,
            "maxZoom": 19,
        },
    }
    nodes[workflow.MAP]["content"] = json.dumps(grammar, indent=2, ensure_ascii=False)
    return spec


def write_examples(directory):
    directory.mkdir(parents=True, exist_ok=False)
    for city in CITIES:
        with (directory / f"{city}.trill.json").open("x", encoding="utf-8") as output:
            json.dump(build(city), output, indent=2, ensure_ascii=False)
            output.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A new output folder")
    write_examples(parser.parse_args().directory)

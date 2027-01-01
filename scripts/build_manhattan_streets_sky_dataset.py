#!/usr/bin/env python3
"""Build ``data.nyc.manhattan-streets-sky``, the streets of example 46: every
piece of street in Manhattan with the share of sky seen from it.

The dataflow ``docs/examples/dataflows/streets-and-their-sky.json`` measures it
on a graphics card, once, so that example 46 does not have to. Its last node,
**Sky**, hands on the layer ``street_sky``. Connect a Data Export node to it,
with ``street_sky`` as its part, and give this script the GeoJSON file it
saves::

    python scripts/build_manhattan_streets_sky_dataset.py street_sky.geojson

A row is a piece of street of about 125 m: ``piece_id``, ``name``, ``length``
in meters, ``sky``, from 0 to 1, and its line in longitude and latitude, to a
centimeter. AUTHORING-ONLY.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ID = "data.nyc.manhattan-streets-sky"
#: Before the date the catalogs' tests stand on (``CATALOG_CALENDAR``).
STAMP = "2026-11-16T00:00:00Z"


def manifest(pieces: int, extract: str) -> dict:
    return {
        "id": ID,
        "name": "Manhattan's streets and the sky over them",
        "version": "1.0.0",
        "format": "parquet",
        "description": (
            f"{pieces:,} pieces of Manhattan's streets, of about 125 m each, with the share of the sky seen from the middle of each, 1.5 m above the ground, looking straight up "
            "through a lens of 90 degrees: 1 is open sky and 0 none. Each has its name, where it has one, and its length in meters. Alleys, the paths of parks and the streets "
            "where only people walk are among them. Measured by the dataflow A city's streets and the sky over them on the buildings and streets of OpenStreetMap as of "
            f"{extract}."
        ),
        "publisher": "OpenStreetMap contributors",
        "license": "ODbL-1.0",
        "tags": ["new-york", "manhattan", "streets", "sky-exposure"],
        "dataFile": "data/streets.parquet",
        "compatibility": {"major": 1},
        "sourceLabel": "OpenStreetMap",
        "rowCount": pieces, "featureCount": pieces, "schema": None,
        "createdAt": STAMP, "updatedAt": STAMP, "sourceUpdatedAt": None, "sourceEncoding": None,
        "groupId": None, "layerName": None, "producerNodeId": None, "producerNodeType": None,
        "producerDataflowId": None, "producerDataflowName": None, "upstreamInputs": None,
    }


def extract_date() -> str:
    """The day of the OpenStreetMap data in the extract that the dataflow reads."""
    import osmium

    header = osmium.io.Reader(str(REPO / "docs" / "examples" / "data" / "manhattan.osm.pbf")).header()
    return header.get("osmosis_replication_timestamp")[:10]


def main() -> None:
    import geopandas as gpd
    import shapely

    given = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    streets = gpd.GeoDataFrame.from_features(given["features"], crs=given["crs"]["properties"]["name"]).to_crs(4326)
    streets = streets[["piece_id", "name", "length", "sky", "geometry"]].sort_values("piece_id").reset_index(drop=True)
    assert streets["piece_id"].is_unique and streets["sky"].between(0, 1).all()
    streets["geometry"] = shapely.set_precision(streets.geometry.values, 1e-7, mode="pointwise")
    out = REPO / "datasets" / f"{ID}@1"
    shutil.rmtree(out, ignore_errors=True)
    (out / "data").mkdir(parents=True)
    path = out / "data" / "streets.parquet"
    streets.astype({"piece_id": "int32", "length": "float32", "sky": "float32"}).to_parquet(path, index=False, compression="zstd", compression_level=19)
    (out / "manifest.json").write_text(json.dumps(manifest(len(streets), extract_date()), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{ID}: {len(streets):,} pieces, {streets['length'].sum() / 1000:,.0f} km, sky {streets['sky'].mean():.3f} on average, {path.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()

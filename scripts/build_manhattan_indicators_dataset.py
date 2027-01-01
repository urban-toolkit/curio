#!/usr/bin/env python3
"""Build ``data.nyc.manhattan-indicators``, the dataset of example 46: where
things are in Manhattan, and the neighborhoods they are counted in.

A bundle of three tables, which loads as a dict:

==================  ========  =================================================
part                key       a row is
==================  ========  =================================================
areas.geojson       areas     A neighborhood: ``area_id``, ``name`` and its
                              outline. Parks, islands and the United Nations,
                              where nobody lives, are left out
points.parquet      points    One thing at one place: its ``kind``, and
                              ``value``, a number for the kinds that have one
measures.csv        measures  A kind of point: its ``label``, with the time it
                              covers; its ``unit``; ``how`` its points make one
                              number, ``count`` or ``mean``; and which way is
                              ``better``, ``more`` or ``less``, or nothing for a
                              kind that is shown and not scored
==================  ========  =================================================

They are the seven sets of points of Autark's page of Urbane
(``usecases/src/urbane`` of urban-toolkit/autark at 12fb678011d), built again
from the publishers' own files, since the page's leave some out: it counts two
arrests at one place on one day once, knows one type of noise complaint of
many, and has the high schools alone. The lots, which the page has not, are the
paper's: how much of the floor area that the zoning allows is built, and when.

This script alone knows New York. It is AUTHORING-ONLY tooling that needs
network access. The city's lists change every day, so a later run gives other
counts. What it downloads stays in ``.curio/build-manhattan-indicators``::

    conda run -n curio python scripts/build_manhattan_indicators_dataset.py
"""
from __future__ import annotations

import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
KEPT = REPO / ".curio" / "build-manhattan-indicators"
ID = "data.nyc.manhattan-indicators"
#: Before the date the catalogs' tests stand on (``CATALOG_CALENDAR``).
STAMP = "2026-11-16T00:00:00Z"
CITY, STATE = "data.cityofnewyork.us", "data.ny.gov"
#: A page of the portals' answers.
PAGE = 50_000

#: Each kind of point, by a name short enough to title an axis: what its points are, where its rows are, which of them, and the two columns of its place. ``group`` makes one row of
#: several: a restaurant has one for each inspection, and a building one for each permit.
PLACED = "latitude is not null and longitude is not null"
KINDS = {
    "Arrests": dict(says="arrests", host=CITY, id="8h9b-rp9u", where="arrest_boro='M' and arrest_date between '2024-01-01' and '2024-12-31T23:59:59'", select="latitude,longitude", order="arrest_key"),
    "Noise": dict(says="noise complaints", host=CITY, id="erm2-nwe9", select="latitude,longitude", order="unique_key",
                             where="borough='MANHATTAN' and starts_with(complaint_type,'Noise') and created_date between '2025-03-01' and '2025-04-01'"),
    "Restaurants": dict(says="restaurants", host=CITY, id="43nn-pn8j", where="boro='Manhattan'", select="camis,max(latitude) as latitude,max(longitude) as longitude", group="camis", order="camis"),
    "Schools": dict(says="public schools", host=CITY, id="wg9x-4ke6", where="starts_with(location_code,'M') and status_descriptions='Open'", select="latitude,longitude", order="location_code"),
    "Subway": dict(says="subway stations", host=STATE, id="39hk-dx4f", where="borough='M'", select="gtfs_latitude as latitude,gtfs_longitude as longitude", order="gtfs_stop_id"),
    "Trees": dict(says="street trees", host=CITY, id="uvpi-gqnh", where="boroname='Manhattan'", select="latitude,longitude", order="tree_id"),
    "New buildings": dict(says="new buildings", host=CITY, id="ipu4-2q9a", where="borough='MANHATTAN' and job_type='NB' and permit_type='NB' and gis_latitude is not null",
                          select="gis_latitude as latitude,gis_longitude as longitude", group="gis_latitude,gis_longitude", order="gis_latitude,gis_longitude"),
}
LOTS = dict(host=CITY, id="64uk-42ks", where="borough='MN'", select="latitude,longitude,builtfar,residfar,commfar,facilfar,yearbuilt", order="bbl")
AREAS = dict(host=CITY, id="9nt8-h7nd", where="boroname='Manhattan' and ntatype='0'", select="nta2020,ntaname,the_geom", order="nta2020")

#: What each kind says of itself, in full, in the order that views show them.
MEASURES = [
    ("Arrests", "Arrests, 2024", "arrests", "count", "less"),
    ("Noise", "Noise complaints, March 2025", "complaints", "count", "less"),
    ("Restaurants", "Restaurants, 2026", "restaurants", "count", "more"),
    ("Schools", "Public schools, 2019 to 2020", "schools", "count", "more"),
    ("Subway", "Subway stations, 2026", "stations", "count", "more"),
    ("Trees", "Street trees, 2015", "trees", "count", "more"),
    ("New buildings", "New buildings, since 1992", "places", "count", "more"),
    ("Built", "Floor area built, of that allowed", "%", "mean", None),
    ("Year", "Year of the building", "year", "mean", None),
]


def asked(says: str, host: str, id: str, **query) -> list[dict]:
    """The rows of one layer, page by page, kept in a file of its own."""
    kept = KEPT / f"{says.lower().replace(' ', '-')}.json"
    if kept.exists():
        return json.loads(kept.read_text(encoding="utf-8"))
    rows: list[dict] = []
    while True:
        words = urllib.parse.urlencode({f"${key}": value for key, value in {**query, "limit": PAGE, "offset": len(rows)}.items()})
        request = urllib.request.Request(f"https://{host}/resource/{id}.json?{words}", headers={"Accept": "application/json", "User-Agent": "curio-dataset-builder"})
        with urllib.request.urlopen(request, timeout=180) as answer:
            page = json.load(answer)
        rows += page
        if len(page) < PAGE:
            break
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def placed(rows: list[dict]):
    """*rows* as a table whose latitude and longitude are numbers, those with no place left out: empty, or 0."""
    import pandas as pd

    table = pd.DataFrame(rows)
    for column in table.columns:
        table[column] = pd.to_numeric(table[column], errors="coerce")
    return table[(table["latitude"] > 40) & (table["longitude"] < -73)].reset_index(drop=True)


def points():
    """Every point of every kind, those of one kind together, from south to north."""
    import geopandas as gpd
    import pandas as pd

    parts = []
    for kind, source in KINDS.items():
        table = placed(asked(**source))
        parts.append(pd.DataFrame({"kind": kind, "value": float("nan"), "latitude": table["latitude"], "longitude": table["longitude"]}))
    lots = placed(asked("Lots", **LOTS))
    # What the zoning allows is the largest of its three limits. A lot with none, such as a park, has no share, and a year of
    # 0 is a year nobody knows.
    allowed = lots[["residfar", "commfar", "facilfar"]].max(axis=1)
    values = {"Built": (100 * lots["builtfar"] / allowed).where(allowed > 0).round(1), "Year": lots["yearbuilt"].where(lots["yearbuilt"] > 1600)}
    for kind, value in values.items():
        parts.append(pd.DataFrame({"kind": kind, "value": value, "latitude": lots["latitude"], "longitude": lots["longitude"]}).dropna(subset="value"))
    table = pd.concat([part.sort_values(["latitude", "longitude"]) for part in parts], ignore_index=True)
    # Six decimals are 10 cm.
    places = gpd.points_from_xy(table["longitude"].round(6), table["latitude"].round(6))
    return gpd.GeoDataFrame({"kind": table["kind"].astype("category"), "value": table["value"].astype("float32")}, geometry=places, crs=4326)


def areas():
    import geopandas as gpd
    from shapely.geometry import shape

    rows = asked("Areas", **AREAS)
    return gpd.GeoDataFrame({"area_id": [row["nta2020"] for row in rows], "name": [row["ntaname"] for row in rows]}, geometry=[shape(row["the_geom"]) for row in rows], crs=4326)


def manifest(counts: dict, areas_held: int) -> dict:
    listed = ", ".join(f"{counts[kind]:,} {source['says']}" for kind, source in KINDS.items())
    return {
        "id": ID,
        "name": "Manhattan's neighborhoods and what is in them",
        "version": "1.0.0",
        "format": "bundle",
        "description": (
            f"Where things are in Manhattan: {listed}, each a point, and {counts['Built']:,} lots with the share of the floor area allowed there that is built, and "
            f"{counts['Year']:,} with the year of their building. Loads as a dict: areas, the {areas_held} neighborhoods where people live, each with its name and its outline; points, each with its kind "
            "and, for the lots, its value; and measures, what each kind counts, over what time, in what unit, and whether more of it is better or less. "
            "From NYC Open Data and the MTA's open data: Neighborhood Tabulation Areas 2020 (9nt8-h7nd) and PLUTO (64uk-42ks) of the Department of City Planning, NYPD arrests of 2024 (8h9b-rp9u), "
            "noise complaints to 311 of March 2025 (erm2-nwe9), the Health Department's restaurants (43nn-pn8j), the schools of 2019 to 2020 (wg9x-4ke6), the subway stations (39hk-dx4f of data.ny.gov), "
            "the street tree census of 2015 (uvpi-gqnh), and the places with a permit for a new building since 1992 (ipu4-2q9a)."
        ),
        "publisher": "City of New York",
        "license": "NYC Open Data Terms of Use",
        "tags": ["new-york", "manhattan", "neighborhoods", "indicators", "points", "bundle"],
        "dataFile": "data/bundle.json",
        "compatibility": {"major": 1},
        "sourceLabel": "NYC Open Data and data.ny.gov",
        "rowCount": None, "featureCount": None, "schema": None,
        "createdAt": STAMP, "updatedAt": STAMP, "sourceUpdatedAt": None, "sourceEncoding": None,
        "groupId": None, "layerName": None, "producerNodeId": None, "producerNodeType": None,
        "producerDataflowId": None, "producerDataflowName": None, "upstreamInputs": None,
    }


def main() -> None:
    import pandas as pd

    held, places = areas(), points()
    counts = places["kind"].value_counts().to_dict()
    out = REPO / "datasets" / f"{ID}@1"
    shutil.rmtree(out, ignore_errors=True)
    (out / "data").mkdir(parents=True)
    held.to_file(out / "data" / "areas.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
    places.to_parquet(out / "data" / "points.parquet", index=False, compression="zstd", compression_level=19)
    pd.DataFrame(MEASURES, columns=["kind", "label", "unit", "how", "better"]).to_csv(out / "data" / "measures.csv", index=False)
    parts = [
        {"index": 0, "key": "areas", "label": "Manhattan's neighborhoods", "kind": "geodataframe", "format": "geojson", "file": "data/areas.geojson"},
        {"index": 1, "key": "points", "label": "Things at places in Manhattan, by kind", "kind": "geodataframe", "format": "parquet", "file": "data/points.parquet"},
        {"index": 2, "key": "measures", "label": "What each kind of point measures", "kind": "dataframe", "format": "csv", "file": "data/measures.csv"},
    ]
    (out / "data" / "bundle.json").write_text(json.dumps({"version": 1, "container": "dict", "parts": parts}, indent=2) + "\n", encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(manifest(counts, len(held)), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{ID}: {len(held)} areas, {len(places):,} points", counts, {path.name: path.stat().st_size for path in sorted((out / "data").iterdir())})


if __name__ == "__main__":
    main()

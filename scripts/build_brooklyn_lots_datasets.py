#!/usr/bin/env python3
"""Build the two Data Catalog datasets of example 52, New York's lots year by year.

``data.nyc.downtown-brooklyn-lots``
    A row for each tax lot and year of two neighborhoods of Brooklyn, 2011 to
    2025, with the lot's shape in that year, its use, its floor areas and its
    assessed values.
``data.nyc.neighborhood-land-use``
    A row for each of the city's 195 neighborhoods and each of the same years,
    with the totals of all its lots and its outline.

Both come from MapPLUTO, the New York City Department of City Planning's map
of tax lots, one release a year, as Autark's Urban Chronicles holds it
(``usecases/public/data/chronicles`` of urban-toolkit/autark at ``COMMIT``).
Autark's ``usecases/scripts/urban_chronicles/prepare.py`` made those files from
the 3.7 GB of releases: it dropped lots with no shape, mended broken outlines,
blanked values below zero, gave each block to the neighborhood of 2010 that
covers most of it, and added up each neighborhood's lots.

This script alone knows New York. It turns the city's columns, codes and feet
into general ones, so the dataflow's other nodes read any city's lots:

- names: ``bbl`` is ``lot``, ``landuse`` is ``use``, and so on;
- codes into words: the land use (``USES``, the nine groups of the Urban
  Chronicles paper), the class of the main building (``BUILDING_KINDS``, by
  its first letter) and the special planning area (``SPECIAL_AREAS``), as
  PLUTO's data dictionary and Appendix B of the zoning resolution name them;
- square feet into square metres, unrounded, so a sum turned back into square
  feet is the city's own;
- an unknown value is empty: a code with no meaning, and a lot area of 0.

A lot keeps the shape Autark's files have for it, in longitude and latitude.
Those files keep one shape for a lot as long as it does not change, under an
id of its own, which this script leaves out: the dataflow finds it.

This is AUTHORING-ONLY tooling, run once by hand from the repository root. It
downloads Autark's files, 1.8 MB, or reads them from a folder that holds them::

    python scripts/build_brooklyn_lots_datasets.py [<folder>]
"""
from __future__ import annotations

import gzip
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CATALOG = REPO / "datasets"

#: Autark's files, at the commit the port was made from.
COMMIT = "12fb678011d9ac8c99afa9388b521122c8b72f75"
FOLDER = f"https://raw.githubusercontent.com/urban-toolkit/autark/{COMMIT}/usecases/public/data/chronicles"
#: The neighborhoods whose lots are kept, by the city's code, with the number
#: of files that hold their shapes.
REGIONS = {"BK09": 2, "BK38": 5}
LOTS_ID = "data.nyc.downtown-brooklyn-lots"
PLACES_ID = "data.nyc.neighborhood-land-use"
#: The date both records carry: before the one the catalogs' test pictures are
#: taken on (``test_frontend/utils/catalog_clock.py``).
STAMP = "2026-11-15T00:00:00Z"
SQUARE_FOOT = 0.3048 ** 2
CURRENCY = "US dollars"

#: PLUTO's LandUse, in the nine groups of the paper.
USES = {
    "01": "homes", "02": "homes", "03": "homes",
    "04": "homes and shops",
    "05": "offices and shops",
    "06": "industry",
    "07": "transport",
    "08": "public",
    "09": "open space",
    "10": "parking",
    "11": "vacant",
}
#: PLUTO's BldgClass, by its first letter.
BUILDING_KINDS = {
    "A": "one-family house", "B": "two-family house", "C": "walk-up apartments", "D": "elevator apartments",
    "E": "warehouse", "F": "factory", "G": "garage", "H": "hotel", "I": "hospital or health", "J": "theater",
    "K": "stores", "L": "loft", "M": "place of worship", "N": "asylum or home", "O": "offices",
    "P": "assembly or culture", "Q": "outdoor recreation", "R": "condominium", "S": "homes over shops",
    "T": "transport", "U": "utility", "V": "vacant land", "W": "school", "Y": "government", "Z": "other",
}
#: PLUTO's SPDist1, for the codes these neighborhoods have.
SPECIAL_AREAS = {
    "DB": "Special Downtown Brooklyn District",
    "MX-2": "Special Mixed Use District in DUMBO",
    "EC-1": "Special Enhanced Commercial District on Fourth Avenue",
    "G": "Special Gowanus Mixed Use District",
    "SV-1": "Special Scenic View District in Brooklyn Heights",
}
#: The measures of both datasets: each one's column in Autark's files, and
#: what one unit of it there is here.
MEASURES = {
    "land_area": ("lotarea", SQUARE_FOOT),
    "office_area": ("officearea", SQUARE_FOOT),
    "home_area": ("resarea", SQUARE_FOOT),
    "buildings": ("numbldgs", 1),
    "land_value": ("assessland", 1),
    "total_value": ("assesstot", 1),
}


def fetch(folder: Path) -> None:
    """Autark's files, downloaded into *folder* under their own paths."""
    names = ["manifest.json", "neighborhoods.json.gz"]
    for region, shards in REGIONS.items():
        names += [f"{region}/lots.parquet", *(f"{region}/shapes-{shard}.json.gz" for shard in range(shards))]
    for name in names:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{FOLDER}/{name}", timeout=60) as response:
            target.write_bytes(response.read())


def _features(path: Path) -> dict:
    """A file's shapes, by the id each one has there."""
    from shapely.geometry import shape

    collection = json.loads(gzip.decompress(path.read_bytes()))
    return {feature["properties"]["id"]: shape(feature["geometry"]) for feature in collection["features"]}


def _measures(rows) -> dict:
    return {name: rows[column] * unit if unit != 1 else rows[column] for name, (column, unit) in MEASURES.items()}


def lots(source: Path, names: dict):
    """The lots of ``REGIONS``, a row for each lot and year."""
    import geopandas as gpd
    import pandas as pd

    parts = []
    for region, shards in REGIONS.items():
        rows = pd.read_parquet(source / region / "lots.parquet")
        shapes = {}
        for shard in range(shards):
            shapes |= _features(source / region / f"shapes-{shard}.json.gz")
        for column, words in (("landuse", USES), ("bldgclass", BUILDING_KINDS), ("spdist1", SPECIAL_AREAS)):
            codes = rows[column].str[:1] if column == "bldgclass" else rows[column]
            unnamed = set(codes.dropna()) - set(words)
            if unnamed:
                raise SystemExit(f"{region}: {column} has codes with no name here: {sorted(unnamed)}")
            rows[column] = codes.map(words)
        rows["lotarea"] = rows["lotarea"].where(rows["lotarea"] > 0)
        rows = rows.sort_values(["block", "bbl", "year"], kind="stable")
        parts.append(gpd.GeoDataFrame({
            "lot": rows["bbl"].astype(str),
            "year": rows["year"].astype("int64"),
            "block": rows["block"].astype(str),
            "area": names[region]["name"],
            "use": rows["landuse"],
            "building_kind": rows["bldgclass"],
            "special_area": rows["spdist1"],
            **_measures(rows),
            "currency": CURRENCY,
        }, geometry=[shapes[held] for held in rows["geometry_id"]], crs=4326))
    return pd.concat(parts, ignore_index=True)


def neighborhoods(source: Path, manifest: dict):
    """The city's neighborhoods, a row for each one and year."""
    import geopandas as gpd
    import pandas as pd

    outlines = _features(source / "neighborhoods.json.gz")
    places = {region["id"]: region for region in manifest["regions"]}
    boroughs = {borough["id"]: borough["name"] for borough in manifest["boroughs"]}
    rows = pd.DataFrame(manifest["history"])
    # Autark also adds up the blocks no neighborhood covers, which have no outline.
    rows = rows[rows["region"].isin(outlines)].sort_values(["region", "year"], kind="stable")
    rows["group"] = rows["region"].map(lambda region: boroughs[places[region]["borough"]])
    rows["area"] = rows["region"].map(lambda region: places[region]["name"])
    if rows.duplicated(["area", "year"]).any():
        raise SystemExit("two neighborhoods share a name, which is what tells them apart here")
    return gpd.GeoDataFrame({
        "area": rows["area"],
        "group": rows["group"],
        "year": rows["year"].astype("int64"),
        "lots": rows["lots"].astype("int64"),
        **{name: values if MEASURES[name][1] != 1 else values.astype("int64")
           for name, values in _measures(rows).items()},
        "currency": CURRENCY,
    }, geometry=[outlines[region] for region in rows["region"]], crs=4326).reset_index(drop=True)


def write(table, dataset_id: str, filename: str, **about) -> Path:
    """*table* as the shipped dataset *dataset_id*, and its folder."""
    sys.path.insert(0, str(REPO))
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, build_manifest_dict

    folder = CATALOG / f"{dataset_id}@1"
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "data").mkdir(parents=True)
    # The rows of one place follow each other, so its outline is stored once.
    table.to_parquet(folder / "data" / filename, index=False, compression="zstd", compression_level=19)
    manifest = DatasetManifest(
        id=dataset_id, version="1.0.0", format="parquet", major=1, data_file=f"data/{filename}",
        publisher="NYC Department of City Planning", license="NYC Open Data Terms of Use",
        source_label="MapPLUTO, NYC Department of City Planning", row_count=len(table),
        created_at=STAMP, updated_at=STAMP, **about,
    )
    (folder / "manifest.json").write_text(json.dumps(build_manifest_dict(manifest), indent=2) + "\n", encoding="utf-8")
    return folder


def build(source: Path) -> None:
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    names = {region["id"]: region for region in manifest["regions"]}
    made = (f"Made by scripts/build_brooklyn_lots_datasets.py from the files of Autark's Urban Chronicles "
            f"(urban-toolkit/autark at {COMMIT[:11]}, usecases/public/data/chronicles).")
    parcels = lots(source, names)
    places = neighborhoods(source, manifest)
    first, last = int(parcels["year"].min()), int(parcels["year"].max())
    folders = [
        write(
            parcels, LOTS_ID, "lots.parquet", name=f"Lots of Downtown Brooklyn, {first} to {last}",
            tags=["new-york", "brooklyn", "tax-lots", "parcels", "land-use", "mappluto", "parquet"],
            description=(
                f"The tax lots of Downtown Brooklyn with DUMBO, Vinegar Hill and Boerum Hill, and of Brooklyn Heights "
                f"with Cobble Hill beside it, as New York City's MapPLUTO had them in each year from {first} to {last}: "
                f"a row for each lot and year ({len(parcels):,} rows, {parcels['lot'].nunique():,} lots), with the shape "
                "it had then. use is what the land is used for, one of nine words; building_kind and special_area are "
                "the kind of the main building and the special planning area. land_area, office_area and home_area are "
                "the lot and the floors of offices and of homes in square metres, and land_value and total_value the "
                "assessed values in the US dollars of that year. area is the city's neighborhood of 2010 that covers "
                f"most of the lot's block. An unknown value is empty. {made}"
            ),
        ),
        write(
            places, PLACES_ID, "neighborhoods.parquet", name=f"New York neighborhoods' land use, {first} to {last}",
            tags=["new-york", "neighborhoods", "land-use", "mappluto", "parquet"],
            description=(
                f"New York City's {places['area'].nunique()} neighborhoods of 2010 in each year from {first} to {last}, "
                "with the totals of all their tax lots in the city's MapPLUTO: how many lots and buildings, the land "
                "and the floors of offices and of homes in square metres, and the assessed values in the US dollars of "
                "that year. group is the borough. The outlines are simplified by up to 6 m. "
                f"{made}"
            ),
        ),
    ]
    for folder, table in zip(folders, (parcels, places)):
        size = sum(path.stat().st_size for path in (folder / "data").iterdir())
        print(f"{folder.name}: {len(table):,} rows, {size:,} bytes")


def main(arguments: list[str]) -> None:
    if len(arguments) > 1:
        sys.exit(__doc__)
    if arguments:
        build(Path(arguments[0]))
        return
    with tempfile.TemporaryDirectory(prefix="curio-brooklyn-lots-") as folder:
        fetch(Path(folder))
        build(Path(folder))


if __name__ == "__main__":
    main(sys.argv[1:])

#!/usr/bin/env python3
"""Write the taxi trips and the neighborhoods of Autark's TaxiVis into the Data Catalog.

``data.nyc.yellow-taxi-trips-2013-01``
    144,897 trips of New York's yellow taxis in January 2013, a random 1% of
    them, a row for each trip.
``data.taxivis.new-york-neighborhoods``
    The 132 neighborhoods that came with TaxiVis, each with its outline.

Both are the files Autark's TaxiVis reads (``usecases/public/data/taxivis`` of
urban-toolkit/autark at ``COMMIT``). The trips come from the records of New
York City's Taxi and Limousine Commission, the outlines from TaxiVis's own
``data/neighborhoods.txt``. The scripts of ctsilva/taxivis-autark at a5c6cf9
made the two files: they left out trips that cannot be, drew the sample, and
mended the 11 outlines that crossed themselves.

The trips keep the file's own column names, codes and units, since putting them
right is the work of the node that loads them. Two columns stay out, ``pu_nbhd``
and ``do_nbhd``, the neighborhood of each end: a dataflow finds it from the
coordinates. The outlines are Autark's file, byte for byte. Their order counts:
some overlap a little, and an end that lies in two belongs to the first.

The manifest of the trips names their file in ``downloadOnFirstUse``, so the
pip package leaves it out.

This is authoring-only tooling, run once by hand from the repository root. It
downloads Autark's files, 17 MB, or reads them from a folder that holds them::

    python scripts/build_taxivis_datasets.py [<folder>]
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "datasets"
#: Autark's files, at the commit the port was made from.
COMMIT = "12fb678011d9ac8c99afa9388b521122c8b72f75"
FOLDER = f"https://raw.githubusercontent.com/urban-toolkit/autark/{COMMIT}/usecases/public/data/taxivis"
SOURCE = f"urban-toolkit/autark at {COMMIT[:11]}, usecases/public/data/taxivis"
TRIPS, PLACES = "trips-2013-01-1pct.csv", "neighborhoods.geojson"
TRIPS_ID, PLACES_ID = "data.nyc.yellow-taxi-trips-2013-01", "data.taxivis.new-york-neighborhoods"
#: The neighborhood that Autark found for each end of a trip.
LEFT_OUT = ["pu_nbhd", "do_nbhd"]
#: The date both records carry: before the one the catalogs' test pictures are
#: taken on (``test_frontend/utils/catalog_clock.py``).
STAMP = "2026-11-16T00:00:00Z"


def fetch(folder: Path) -> None:
    """Autark's two files, downloaded into *folder*."""
    for name in (TRIPS, PLACES):
        with urllib.request.urlopen(f"{FOLDER}/{name}", timeout=120) as response:
            (folder / name).write_bytes(response.read())


def write_dataset(slug: str, name: str, fmt: str, data_file: str, description: str, tags: list[str], *, publisher: str,
                  label: str, left_out: bool = False, rows: int | None = None, features: int | None = None) -> Path:
    """Write a dataset's manifest, and return where its data file goes."""
    folder = CATALOG / f"{slug}@1"
    shutil.rmtree(folder, ignore_errors=True)
    (folder / data_file).parent.mkdir(parents=True)
    manifest = {
        "id": slug, "name": name, "version": "1.0.0", "format": fmt, "description": description,
        "publisher": publisher, "license": "", "tags": tags, "dataFile": data_file,
        **({"downloadOnFirstUse": [data_file]} if left_out else {}),
        "compatibility": {"major": 1}, "sourceLabel": label, "createdAt": STAMP, "updatedAt": STAMP,
        "rowCount": rows, "featureCount": features, "schema": None,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return folder / data_file


def write_trips(source: Path) -> Path:
    import pandas as pd

    raw = pd.read_csv(source, parse_dates=["pickup_t", "dropoff_t"])
    trips = raw.drop(columns=LEFT_OUT)
    if raw.isna().any().any() or not trips["id"].is_unique:
        raise SystemExit("a trip lacks a value, or two trips have one id")
    path = write_dataset(
        TRIPS_ID, "New York yellow taxi trips, January 2013 (1% sample)", "parquet", "data/trips.parquet",
        f"{len(trips):,} trips of New York's yellow taxis in January 2013, a random 1% of them, so each stands for 100: "
        "a row for each trip. id is its number. pickup_t and dropoff_t are when it started and ended, on the city's "
        "clock; px and py the longitude and latitude it started at, dx and dy those it ended at. duration is in seconds "
        "and distance in miles; fare and tip are in the US dollars of that year, and a tip paid in cash is not on "
        "record, so it reads 0. passengers is how many people rode, dow the weekday it started on, 0 for Sunday, and "
        "hour the hour. Trips that cannot be were left out: far outside the city, over 100 miles, over 500 dollars or "
        "over 4 hours. From the trip records of the city's Taxi and Limousine Commission, as Autark's TaxiVis holds "
        f"them ({SOURCE}). Made by scripts/build_taxivis_datasets.py.",
        ["new-york", "taxi", "trips", "mobility", "2013", "taxivis", "parquet"], left_out=True, rows=len(trips),
        publisher="NYC Taxi and Limousine Commission", label="TLC trip records, by way of Autark's TaxiVis",
    )
    trips.to_parquet(path, index=False, compression="zstd", compression_level=19)
    if not pd.read_parquet(path).equals(trips):
        raise SystemExit("the trips do not read back as Autark's file has them")
    return path


def write_places(source: Path) -> Path:
    import geopandas as gpd

    places = gpd.read_file(source)
    if not (places.is_valid.all() and places["name"].is_unique and places["id"].tolist() == list(range(1, len(places) + 1))):
        raise SystemExit("an outline crosses itself, two neighborhoods share a name, or their ids are not their order")
    path = write_dataset(
        PLACES_ID, "New York neighborhoods of TaxiVis", "geojson", "data/neighborhoods.geojson",
        f"The {len(places)} neighborhoods of New York City that came with TaxiVis, the system of Ferreira et al. for "
        "exploring taxi trips (IEEE TVCG, 2013, https://doi.org/10.1109/TVCG.2013.226): each one's id, name and outline, "
        "in longitude and latitude. The names are as the file spells them, such as LGA, JFK and EWR for the airports, "
        "Fort Green, Kings Bridge, Nkew Gardens and Saintalbans. The outlines are TaxiVis's own, not the city's, and "
        f"some overlap a little: what lies in two of them belongs to the first. From {SOURCE}, whose authors mended the "
        "11 outlines that crossed themselves. Written by scripts/build_taxivis_datasets.py.",
        ["new-york", "neighborhoods", "borders", "taxivis", "geojson"], features=len(places),
        publisher="TaxiVis (VIDA-NYU/TaxiVis)", label="TaxiVis, by way of Autark",
    )
    shutil.copyfile(source, path)
    return path


def build(folder: Path) -> None:
    for path in (write_trips(folder / TRIPS), write_places(folder / PLACES)):
        print(f"{path.relative_to(CATALOG)}: {path.stat().st_size:,} bytes")


def main(arguments: list[str]) -> None:
    if len(arguments) > 1:
        sys.exit(__doc__)
    if arguments:
        build(Path(arguments[0]))
        return
    with tempfile.TemporaryDirectory(prefix="curio-taxivis-") as folder:
        fetch(Path(folder))
        build(Path(folder))


if __name__ == "__main__":
    main(sys.argv[1:])

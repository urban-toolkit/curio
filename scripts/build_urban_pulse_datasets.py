#!/usr/bin/env python3
"""Build the Data Catalog's two datasets of photos from Urban Pulse
(Miranda and others, IEEE TVCG, 2017, https://doi.org/10.1109/TVCG.2016.2598585).

Each is a city as a bundle, which loads as a dict:

==================  =======  ===================================================
part                key      what it holds
==================  =======  ===================================================
events.parquet      events   A point for each photo on Flickr, and ``time``, when
                             it was taken, on the clock of its camera
area.geojson        area     The box the paper studies, with its ``name`` and a
                             ``short`` name
places.geojson      places   Places people know, each a point and its ``name``
==================  =======  ===================================================

The photos are the files that the paper's first code published
(VIDA-NYU/urban-pulse), cut to the study's box, as Autark keeps them. They are
written in the order of time, which packs best, with nothing else changed. Their times
say UTC and are local: both cities are quietest at 4:00 and 5:00, and they lie
three hours apart.

The places are typed here, each near a place the photos crowd, and were set
beside OpenStreetMap's feature of that name on 2026-12-26.

This is AUTHORING-ONLY tooling. It needs network access::

    conda run -n curio python scripts/build_urban_pulse_datasets.py
"""
from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
AUTARK = "https://raw.githubusercontent.com/urban-toolkit/autark/12fb678011d/usecases/public/data/pulse"
#: Before the date the catalogs' tests stand on (``CATALOG_CALENDAR``).
STAMP = "2026-11-14T00:00:00Z"
#: West, south, east and north of each study, and its places: latitude and longitude.
CITIES = {
    "new-york": {
        "name": "New York", "short": "nyc", "box": (-74.0492, 40.6746, -73.8769, 40.8941),
        "covers": "Manhattan with parts of Brooklyn, Queens, the Bronx and New Jersey",
        "places": {
            "9/11 Memorial": (40.7115, -74.0134), "Bethesda Fountain": (40.7740, -73.9709), "Botanical Garden": (40.8637, -73.8817),
            "Bryant Park": (40.7536, -73.9832), "Charging Bull": (40.7056, -74.0134), "City Hall": (40.7127, -74.0060),
            "Dumbo": (40.7033, -73.9903), "Empire State Building": (40.7484, -73.9857), "Flatiron Building": (40.7411, -73.9897),
            "Governors Island": (40.6888, -74.0170), "Grand Central Terminal": (40.7527, -73.9772), "Intrepid Museum": (40.7645, -74.0000),
            "Javits Center": (40.7576, -74.0020), "Madison Square Garden": (40.7505, -73.9934), "Metropolitan Museum of Art": (40.7794, -73.9632),
            "Museum of Modern Art": (40.7614, -73.9776), "Natural History Museum": (40.7813, -73.9740), "Rockefeller Center": (40.7587, -73.9787),
            "Statue of Liberty": (40.6892, -74.0445), "The Cloisters": (40.8649, -73.9319), "Times Square": (40.7580, -73.9855),
            "Union Square": (40.7359, -73.9911), "Washington Square Park": (40.7308, -73.9973), "Yankee Stadium": (40.8296, -73.9262),
            "Zuccotti Park": (40.7093, -74.0113),
        },
    },
    "san-francisco": {
        "name": "San Francisco", "short": "sf", "box": (-122.534, 37.6542, -122.344, 37.8361),
        "covers": "the city with Alcatraz and Treasure Island, Daly City south of it and the tip of Marin County north of it",
        "places": {
            "Academy of Sciences": (37.7699, -122.4661), "Alcatraz": (37.8267, -122.4230), "Castro Theatre": (37.7620, -122.4350),
            "City Hall": (37.7793, -122.4193), "City Lights Bookstore": (37.7976, -122.4065), "Clarion Alley": (37.7630, -122.4210),
            "Cliff House": (37.7785, -122.5139), "Coit Tower": (37.8024, -122.4058), "Conservatory of Flowers": (37.7726, -122.4603),
            "DNA Lounge": (37.7710, -122.4127), "Dolores Park": (37.7596, -122.4269), "Ferry Building": (37.7955, -122.3937),
            "Golden Gate Bridge": (37.8172, -122.4782), "Great American Music Hall": (37.7850, -122.4188), "Japan Center": (37.7851, -122.4297),
            "Moscone Center": (37.7842, -122.4016), "Oracle Park": (37.7786, -122.3893), "Palace of Fine Arts": (37.8029, -122.4484),
            "Pier 39": (37.8098, -122.4104), "San Francisco Zoo": (37.7331, -122.5030), "Treasure Island": (37.8219, -122.3745),
            "Twin Peaks": (37.7544, -122.4477), "Union Square": (37.7880, -122.4075), "de Young Museum": (37.7715, -122.4687),
        },
    },
}
#: Each part's file, key and format, in the bundle's order.
PARTS = (("events.parquet", "events", "parquet"), ("area.geojson", "area", "geojson"), ("places.geojson", "places", "geojson"))


def photos(short: str):
    """A city's photos as points in the order of time."""
    import geopandas as gpd
    import pandas as pd

    path = REPO / ".curio" / "build-urban-pulse" / f"{short}-events.csv"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{AUTARK}/{short}-events.csv", timeout=300) as answer:
            path.write_bytes(answer.read())
    table = pd.read_csv(path)
    # "2012-05-28T00:23:30Z": the clock the camera showed, and no time zone.
    table["time"] = pd.to_datetime(table["timestamp"].str.removesuffix("Z")).astype("datetime64[ms]")
    table = table.sort_values(["time", "latitude", "longitude"], ignore_index=True)
    return gpd.GeoDataFrame(table[["time"]], geometry=gpd.points_from_xy(table["longitude"], table["latitude"]), crs=4326)


def manifest(slug: str, city: dict, count: int) -> dict:
    west, south, east, north = city["box"]
    return {
        "id": f"data.urban-pulse.{slug}-photos",
        "name": f"Photos on Flickr, {city['name']}",
        "version": "1.0.0",
        "format": "bundle",
        "description": (
            f"The place and time of {count:,} photos on Flickr, taken from January 2010 to April 2014 but for one of December 2014, "
            f"in the box that Urban Pulse (Miranda and others, IEEE TVCG, 2017) studies in {city['name']}: {south} to {north} north and "
            f"{-east} to {-west} west, which is {city['covers']}. Loads as a dict: events, a point for each photo with its time on the "
            "clock of its camera, which is local; area, the box, with its name and a short name; and places, "
            f"{len(city['places'])} places people know, each with its name."
        ),
        "publisher": "Urban Pulse",
        "license": "No license stated",
        "tags": [slug, "photos", "flickr", "events", "points", "bundle"],
        "dataFile": "data/bundle.json",
        "compatibility": {"major": 1},
        "sourceLabel": "Urban Pulse (VIDA-NYU), from Flickr",
        "rowCount": None, "featureCount": None, "schema": None,
        "createdAt": STAMP, "updatedAt": STAMP, "sourceUpdatedAt": None, "sourceEncoding": None,
        "groupId": None, "layerName": None, "producerNodeId": None, "producerNodeType": None,
        "producerDataflowId": None, "producerDataflowName": None, "upstreamInputs": None,
    }


def main() -> None:
    import geopandas as gpd
    from shapely.geometry import box

    for slug, city in CITIES.items():
        events = photos(city["short"])
        area = gpd.GeoDataFrame({"name": [city["name"]], "short": [city["short"]]}, geometry=[box(*city["box"])], crs=4326)
        latitudes, longitudes = zip(*city["places"].values())
        places = gpd.GeoDataFrame({"name": list(city["places"])}, geometry=gpd.points_from_xy(longitudes, latitudes), crs=4326)
        labels = (f"Photos on Flickr in {city['name']}, with the time each was taken", f"The box studied in {city['name']}", f"Known places in {city['name']}")

        record = manifest(slug, city, len(events))
        out = REPO / "datasets" / f"{record['id']}@1"
        shutil.rmtree(out, ignore_errors=True)
        (out / "data").mkdir(parents=True)
        events.to_parquet(out / "data" / "events.parquet", index=False, compression="zstd", compression_level=19)
        area.to_file(out / "data" / "area.geojson", driver="GeoJSON", COORDINATE_PRECISION=4)
        places.to_file(out / "data" / "places.geojson", driver="GeoJSON", COORDINATE_PRECISION=4)
        bundle = {"version": 1, "container": "dict", "parts": [
            {"index": index, "key": key, "label": label, "kind": "geodataframe", "format": form, "file": f"data/{name}"}
            for index, ((name, key, form), label) in enumerate(zip(PARTS, labels))]}
        (out / "data" / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        (out / "manifest.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{record['id']}: {len(events):,} photos, {len(places)} places,", {path.name: path.stat().st_size for path in sorted((out / "data").iterdir())})


if __name__ == "__main__":
    main()

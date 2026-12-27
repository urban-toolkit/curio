"""Make the fixtures that hold what Autark's Urban Chronicles gives for the lots
of ``data.nyc.downtown-brooklyn-lots``, which the Parcel History package and
example 52 are tests of.

It runs Autark's own code, unchanged and outside a browser, at commit
12fb678011d of urban-toolkit/autark:

- ``links.parquet``: the links ``queryParcelLinks`` finds, its SQL text cut out
  of ``data.ts`` and run in DuckDB, block by block as the page runs it;
- ``lots.parquet``: for each lot and year, the id of its shape in Autark's
  files (``register_geometry`` of ``prepare.py`` gave it), its parent
  (``parentLots``) and its lineage (``parcelLineages``);
- ``periods.parquet``: the shapes of each lineage period by period
  (``parcelHistory``), the years with no lot of it left out;
- ``blocks.parquet``: the yearly totals of each block, as Autark's files have
  them;
- ``shapes.json``: what ``register_geometry`` makes of 11 lots made up here,
  each a rule of it on its own. Autark's files hold shapes that are matched
  already, so only such lots test the matching.

Run it by hand with Curio's Python, and a Node that reads TypeScript as it is
(22.18 or later) on the path or in ``NODE``. ``prepare.py`` needs pyogrio::

    git -C <autark> archive 12fb678011d usecases/src/chronicles usecases/scripts/urban_chronicles \\
        usecases/public/data/chronicles/BK09 usecases/public/data/chronicles/BK38 | tar -x -C <folder>
    python make_parcel_history_fixtures.py <folder>
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGIONS = ("BK09", "BK38")
YEARS = list(range(2011, 2026))


def recorded_links(chronicles: Path, region: Path) -> dict:
    """Each block's lots, and the links Autark's query finds between them."""
    import duckdb

    text = (chronicles / "data.ts").read_text(encoding="utf-8")
    sql = re.search(r"query: `(WITH geometries AS \(.*?)`,\n    output", text, re.S).group(1)
    assert "${geometries.join(',')}" in sql and "${observations.join(',')}" in sql
    shapes = {}
    for shard in sorted(region.glob("shapes-*.json.gz")):
        for feature in json.loads(gzip.decompress(shard.read_bytes()))["features"]:
            shapes[feature["properties"]["id"]] = json.dumps(feature["geometry"], separators=(",", ":"))
    rows = duckdb.connect().execute(
        "SELECT block, bbl::VARCHAR, year, geometry_id FROM read_parquet(?) ORDER BY block, bbl, year",
        [str(region / "lots.parquet")],
    ).fetchall()
    blocks: dict = {}
    for block, lot, year, shape in rows:
        blocks.setdefault(str(block), []).append((f"{year}/{lot}", year, shape))

    db = duckdb.connect(config={"threads": 2})
    db.execute("INSTALL spatial; LOAD spatial")
    found = {}
    for block, footprints in blocks.items():
        held = dict.fromkeys(shape for _, _, shape in footprints)
        geometries = ",".join(f"('{shape}', '{shapes[shape]}')" for shape in held)
        observations = ",".join(f"('{key}', {YEARS.index(year)}, '{shape}')" for key, year, shape in footprints)
        query = sql.replace("${geometries.join(',')}", geometries).replace("${observations.join(',')}", observations)
        found[block] = {
            "footprints": [{"key": key, "year": year, "lot": key.split("/")[1], "shape": shape} for key, year, shape in footprints],
            "links": [{"from": a, "to": b, "overlap": overlap} for a, b, overlap in db.execute(query).fetchall()],
        }
    return found


def recorded_lineages(chronicles: Path, blocks: dict) -> dict:
    """Autark's ``parentLots``, ``parcelLineages`` and ``parcelHistory`` on
    those links, in Node."""
    done = subprocess.run(
        [os.environ.get("NODE", "node"), str(HERE / "run_autark_lineages.mjs"), str(chronicles / "parcel-history.ts")],
        input=json.dumps({"years": YEARS, "blocks": blocks}), capture_output=True, text=True, check=True,
    )
    return json.loads(done.stdout)


def made_up_shapes(scripts: Path) -> dict:
    """What ``register_geometry`` makes of lots made up here, a lot a case over
    two or three years, in the feet ``prepare.py`` takes."""
    import numpy as np
    import shapely
    from shapely.affinity import translate
    from shapely.geometry import MultiPolygon, Polygon, box

    spec = importlib.util.spec_from_file_location("prepare", scripts / "prepare.py")
    prepare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prepare)
    metre = 3937 / 1200
    centimetre = metre / 100
    home = box(0, 0, 10 * metre, 30 * metre)
    corners = list(home.exterior.coords)
    halfway = tuple((a + b) / 2 for a, b in zip(corners[0], corners[1]))
    strip = box(0, 0, metre, 100 * metre)
    cases = {
        "the same shape every year": [home, home, home],
        "every corner moves by half a centimetre": [home, translate(home, 0.5 * centimetre)],
        "every corner moves by 2 centimetres": [home, translate(home, 2 * centimetre)],
        "a corner more on a straight side": [home, Polygon([corners[0], halfway, *corners[1:]])],
        "the outline starts at another corner and runs the other way": [home, Polygon((corners[2:-1] + corners[:3])[::-1])],
        "a courtyard of 1 square metre is cut out":
            [home, Polygon(corners, [box(4 * metre, 4 * metre, 5 * metre, 5 * metre).exterior.coords])],
        "a strip 1 m wide grows by 0.9 cm on both sides: within the centimetre, and 1.8% more area":
            [strip, box(-0.9 * centimetre, 0, metre + 0.9 * centimetre, 100 * metre)],
        "it is missing for a year and comes back the same": [home, None, home],
        "one of its two parts goes": [MultiPolygon([home, translate(home, 5000 * centimetre)]), home],
        "it drifts by 0.6 cm a year: compared with the shape it kept, not with last year's":
            [home, translate(home, 0.6 * centimetre), translate(home, 1.2 * centimetre)],
        "half of it is sold, and it keeps its number": [home, box(0, 0, 10 * metre, 15 * metre)],
    }
    previous, versions, latest = {}, {}, {}
    kept = {name: [] for name in cases}
    for step in range(max(map(len, cases.values()))):
        present = [name for name in cases if step < len(cases[name])]
        numbers = np.array([list(cases).index(name) + 1 for name in present])
        previous, ids = prepare.register_geometry(
            2011 + step, numbers, np.array([cases[name][step] for name in present], dtype=object), previous, versions, latest)
        for name, shape_id in zip(present, ids.to_pylist()):
            kept[name].append(shape_id and int(shape_id.split("-")[1]))
    return {
        "crs": "EPSG:2263",
        "cases": [{
            "case": name, "years": [2011 + step for step in range(len(shapes))],
            "shapes": [None if shape is None else shapely.to_wkt(shape, rounding_precision=-1) for shape in shapes],
            "kept_from": kept[name],
        } for name, shapes in cases.items()],
    }


def main(autark: Path) -> None:
    import duckdb
    import pandas as pd

    usecases = autark / "usecases"
    chronicles, files = usecases / "src/chronicles", usecases / "public/data/chronicles"
    links, lots, periods, totals = [], [], [], []
    for region in REGIONS:
        blocks = recorded_links(chronicles, files / region)
        lineages = recorded_lineages(chronicles, blocks)
        for block, held in blocks.items():
            links += [(int(link["from"][:4]), link["from"][5:], link["to"][5:]) for link in held["links"]]
            of_block = lineages[block]
            lots += [(footprint["year"], footprint["lot"], footprint["shape"], of_block["parents"].get(footprint["key"]),
                      of_block["lineages"].get(footprint["key"])) for footprint in held["footprints"]]
            periods += [(lineage, period["start"], period["end"], *lot) for lineage, history in of_block["histories"].items()
                        for period in history for lot in period["lots"]]
        totals += json.loads((files / region / "index.json").read_text(encoding="utf-8"))["history"]
    tables = {
        "links": pd.DataFrame(links, columns=["year", "lot", "next_lot"]).sort_values(["lot", "next_lot", "year"]),
        "lots": pd.DataFrame(lots, columns=["year", "lot", "shape_id", "came_from", "lineage"]).sort_values(["lot", "year"]),
        "periods": pd.DataFrame(periods, columns=["lineage", "start", "end", "lot", "shape_id", "came_from"])
            .sort_values(["lineage", "start", "lot"]),
        "blocks": pd.DataFrame(totals).astype("int64").astype({"block": str}).sort_values(["block", "year"]),
    }
    for name, table in tables.items():
        table.to_parquet(HERE / f"{name}.parquet", index=False, compression="zstd", compression_level=19)
        print(f"{name}.parquet: {len(table):,} rows, {(HERE / f'{name}.parquet').stat().st_size:,} bytes")
    shapes = made_up_shapes(usecases / "scripts/urban_chronicles")
    (HERE / "shapes.json").write_text(json.dumps(shapes, indent=1) + "\n", encoding="utf-8")
    print("shapes.json:", len(shapes["cases"]), "cases,", [case["kept_from"] for case in shapes["cases"]])
    node = subprocess.run([os.environ.get("NODE", "node"), "--version"], capture_output=True, text=True, check=True).stdout.strip()
    print("made with DuckDB", duckdb.__version__, "and Node", node)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))

"""Record what Autark's TaxiVis answers, for the tests of the Trips package.

It runs Autark's own code, unchanged and outside a browser, at commit
12fb678011d of urban-toolkit/autark, on the trips and neighborhoods the page
opens with, and writes:

- ``answers.json``: for each query of ``cases.json`` in each time window, how
  many trips it takes, a digest of their ids and how many of them start and end
  in each neighborhood; and for each query, its trips in each hour of the
  month, or the mean fare a mile in the case that asks for it;
- ``neighborhoods.parquet``: the neighborhood that Autark's file gives each end
  of each trip, 0 for none, in the order of the trips.

``run_taxivis.mjs`` beside this file makes the queries as a person does and
asks for them with the page's own engine. This script stands in for the
database that the page starts in the browser, with DuckDB.

Run it by hand with Curio's Python and Node 22 or later, on the path or in
``NODE``. ``<libraries>`` is a folder whose ``node_modules`` has what Autark
uses: esbuild, d3, proj4 and constrainautor::

    python make_taxivis_fixtures.py <autark repository> <libraries>
"""
from __future__ import annotations

import datetime
import decimal
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMIT = "12fb678011d9ac8c99afa9388b521122c8b72f75"
SAMPLE = "usecases/public/data/taxivis"
FILES = ["autk-core/src", "autk-db/src", "autk-ui/src", "usecases/src/taxivis", "usecases/src/shared",
         f"{SAMPLE}/trips-2013-01-1pct.csv", f"{SAMPLE}/trips-2013-01-1pct.meta.json", f"{SAMPLE}/neighborhoods.geojson"]


def plain(value):
    """A value of the database as JSON holds it."""
    if isinstance(value, decimal.Decimal):
        return float(value)
    return value.isoformat() if isinstance(value, (datetime.date, datetime.datetime)) else value


def asked(folder: Path, libraries: str) -> dict:
    """What run_taxivis.mjs answers, each of its SQL texts run in DuckDB."""
    import duckdb

    # Its extension, 57 MB, is downloaded into the folder and goes with it.
    db = duckdb.connect(config={"extension_directory": str(folder / "duckdb")})
    db.execute("INSTALL spatial; LOAD spatial")
    # As the page loads them, by DuckDB's own reader.
    db.execute(f"CREATE TABLE trips AS SELECT * FROM read_csv_auto('{folder / SAMPLE / 'trips-2013-01-1pct.csv'}')")
    page = subprocess.Popen([os.environ.get("NODE", "node"), str(HERE / "run_taxivis.mjs"), str(folder), libraries],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    for line in page.stdout:
        question = json.loads(line)
        if "answers" in question:
            page.wait()
            return question
        rows = []
        if question["table"]:
            db.execute(f'CREATE TABLE "{question["table"]}" AS {question["sql"]}')
        else:
            found = db.execute(question["sql"])
            names = [column[0] for column in found.description]
            rows = [dict(zip(names, map(plain, row))) for row in found.fetchall()]
        page.stdin.write(json.dumps(rows) + "\n")
        page.stdin.flush()
    raise SystemExit("run_taxivis.mjs ended with no answer")


def main(autark: str, libraries: str) -> None:
    import duckdb
    import pandas as pd

    with tempfile.TemporaryDirectory(prefix="taxivis-") as work:
        folder = Path(work)
        archive = subprocess.run(["git", "-C", autark, "archive", COMMIT, *FILES], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(folder, filter="data")
        told = asked(folder, libraries)
        ends = pd.read_csv(folder / SAMPLE / "trips-2013-01-1pct.csv", usecols=["pu_nbhd", "do_nbhd"], dtype="int16")
    # A line for each answer.
    held = ",\n".join(f'"{key}": [\n' + ",\n".join(json.dumps(one, separators=(",", ":")) for one in rows) + "\n]" for key, rows in told.items())
    (HERE / "answers.json").write_text(f'{{\n"commit": "{COMMIT}",\n{held}\n}}\n', encoding="utf-8")
    ends.to_parquet(HERE / "neighborhoods.parquet", index=False, compression="zstd", compression_level=19)
    node = subprocess.run([os.environ.get("NODE", "node"), "--version"], capture_output=True, text=True, check=True).stdout.strip()
    print(f"{len(told['answers'])} answers and {len(told['hours'])} series, with DuckDB {duckdb.__version__} and Node {node}:",
          ", ".join(f"{name} {(HERE / name).stat().st_size:,} bytes" for name in ("answers.json", "neighborhoods.parquet")))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])

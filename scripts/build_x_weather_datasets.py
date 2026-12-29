#!/usr/bin/env python3
"""Write the weather runs x-weather publishes, and the borders they are read by, into the Data Catalog.

x-weather (https://github.com/carolvfs/x-weather) is the system of Souza et al.,
"Visualizing simulation ensembles of extreme weather events", Computers &
Graphics 104, 2022, https://doi.org/10.1016/j.cag.2022.01.007. Its branch
gh-pages, read here at commit 7da40d5bf440e41aa5d241597fcdcee5467eeb5c, publishes
160 runs of the WRF model over the mountains north of Rio de Janeiro: 25 times
three hours apart from 10 January 2011 00:00 GMT, on 57 by 96 cells of about
1 km, each run with another mix of five physics schemes. This script writes:

- a GeoTIFF for each variable of ``SHIPPED``: a band for each run and time,
  tagged ``run``, 1 to 160 as x-weather's folders R001 to R160 number them, and
  ``time``, on the local clock with its distance from GMT;
- the table of the runs, with the scheme each one has of the five processes;
- the table of those variables: unit, meaning, lowest value, limits, intervals
  and the range x-weather draws their lines in;
- the 92 municipalities of Rio de Janeiro state, from IBGE, Brazil's statistics
  office.

A GeoTIFF holds whole numbers with a scale: a stored number times the band's
scale is the value in the variable's unit. The step is a quarter of the one
x-weather rounds to, for the first of two faults of its files mended here:

1. A value that rounds to exactly a limit may have been just under it.
   x-weather also publishes, for each limit, one bit a value that says whether
   its original reaches it. Where that bit says no, the value moves a quarter
   of a step down. So it stays within half a step of the original, and every
   share at those limits is the original's.
2. A missing value is stored as 0. The gaps are told from real zeros, and hold
   the file's no-data value:

   - humidity and the K-index at 850 hPa: every 0. That level lies under the
     ground there. The lowest value that is not 0 is 17.0% and 11.6 degrees,
     and both have their zeros in the same places;
   - divergence at 300 hPa: the border of the grid, where a difference between
     neighbors has no neighbor;
   - convergence at 850 hPa: the border, and each cell with a neighbor to the
     north, south, east or west that is under the ground.

   Every other 0 is a value: no rain, or a divergence of the other sign, which
   x-weather cuts to 0.

The grid is the model's, whose rows are even in Mercator. In EPSG:4326 its
cells' centers lie at most 26 m, 0.03 of a cell, from where the file says.

``--check`` reads each GeoTIFF back and compares every value with x-weather's
bits. The manifests of the GeoTIFFs name them in ``downloadOnFirstUse``, so the
pip package leaves them out. This is authoring-only tooling, run once by hand.

    git clone --depth 1 --branch gh-pages https://github.com/carolvfs/x-weather <folder>
    python scripts/build_x_weather_datasets.py <folder> --check
"""
from __future__ import annotations

import argparse
import gzip
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

CATALOG = Path(__file__).resolve().parents[1] / "datasets"
COMMIT = "7da40d5bf440e41aa5d241597fcdcee5467eeb5c"
SOURCE = f"x-weather (https://github.com/carolvfs/x-weather, branch gh-pages at {COMMIT[:11]}, folder data)"
PAPER = (
    "Souza et al., Visualizing simulation ensembles of extreme weather events, Computers & Graphics 104, 2022, "
    "https://doi.org/10.1016/j.cag.2022.01.007"
)
#: Every date the datasets record: days before the one the catalogs' frames are
#: taken on (``test_frontend/utils/catalog_clock.py``).
PINNED = "2026-11-17T00:00:00Z"

START, STEP, CLOCK = "2011-01-10T00:00:00Z", "3h", "America/Sao_Paulo"
#: What stands for no value in a file.
GAP = 65535
#: How many numbers of a file one of x-weather's steps holds.
QUARTERS = 4

#: x-weather's names of the five processes, in the words of the paper.
PROCESSES = {
    "microphysics": "Cloud Microphysics", "cumulus": "Cumulus Convection", "surfaceLayer": "Surface Layer",
    "landSurface": "Land Surface", "pbl": "Planetary Boundary Layer",
}


@dataclass(frozen=True)
class Variable:
    """One of x-weather's variables: its dataset, and what the table of the
    variables says of it. The limits, the intervals and the range are those of
    x-weather's own menus and charts."""

    slug: str
    name: str
    unit: str
    means: str
    lowest: float | None
    limits: tuple[float, ...]
    intervals: tuple[float, ...]
    range: tuple[float, float]
    gaps: str


AT_THE_TIME = "value at the time shown"
#: By x-weather's name of each.
VARIABLES = {
    "rain": Variable("rain", "Rain", "mm", "total of the 3 hours that end at the time shown", 0,
                     (5, 10, 20, 30), (5, 10, 15, 20, 25, 30), (0, 10), "none"),
    "temp": Variable("temperature", "Temperature at 2 m", "°C", AT_THE_TIME, None,
                     (10, 15, 20, 25, 30, 35), (10, 15, 20, 25, 30), (0, 50), "none"),
    "moist": Variable("humidity", "Relative humidity at 850 hPa", "%", AT_THE_TIME, 0,
                      (60, 70, 80, 90), (50, 60, 70, 80, 90), (40, 100), "where 850 hPa lies under the ground"),
    "hdiv300": Variable("divergence", "Divergence at 300 hPa", "10^-5/s", AT_THE_TIME, 0,
                        (10, 20, 30, 40, 50), (10, 20, 30, 40, 50, 60), (0, 40), "on the border of the grid"),
    "hdiv850": Variable("convergence", "Convergence at 850 hPa", "10^-5/s", AT_THE_TIME, 0,
                        (10, 20, 30, 40, 50, 100, 200, 300), (20, 40, 60, 80, 100, 200), (0, 40),
                        "on the border of the grid, and where 850 hPa lies under the ground or beside such a cell"),
    "kIndex": Variable("k-index", "K-index", "°C", AT_THE_TIME, None,
                       (20, 25, 30, 35, 40), (20, 25, 30, 35, 40), (0, 60), "where 850 hPa lies under the ground"),
}
#: The variables that ship. Another one is another name here.
SHIPPED = ("rain", "kIndex")

IBGE = "https://servicodados.ibge.gov.br/api"
#: 33 is Rio de Janeiro state: the shapes with a code, and the names by code.
IBGE_SHAPES = (f"{IBGE}/v3/malhas/estados/33?formato=application/vnd.geo%2Bjson&qualidade=intermediaria"
               "&intrarregiao=municipio")
IBGE_NAMES = f"{IBGE}/v1/localidades/estados/33/municipios"


# ---- x-weather's files --------------------------------------------------------------------------------------------

def unpacked(data: Path, meta: dict, name: str) -> np.ndarray:
    """A variable in x-weather's steps, ``[run, time, row, column]``, as its
    ``tools/pack.js`` packs it: gzip, the low bytes and then the high bytes,
    zigzag, and a running sum along rows and columns."""
    raw = np.frombuffer(gzip.decompress((data / f"{name}.bin").read_bytes()), dtype=np.uint8)
    half = raw.size // 2
    zigzag = raw[:half].astype(np.int32) | (raw[half:].astype(np.int32) << 8)
    steps = np.where(zigzag & 1, -(zigzag + 1) // 2, zigzag // 2)
    steps = steps.reshape(meta["ns"], meta["nt"], meta["nr"], meta["nc"])
    return steps.cumsum(axis=2, dtype=np.int32).cumsum(axis=3, dtype=np.int32)


def limits_of(data: Path, name: str, shape: tuple) -> dict[float, np.ndarray]:
    """For each limit x-weather publishes bits of, whether its original reaches it."""
    return {
        float(path.stem.rsplit("_", 1)[1]):
            np.unpackbits(np.frombuffer(gzip.decompress(path.read_bytes()), np.uint8), bitorder="little")
            .reshape(shape).astype(bool)
        for path in sorted(data.glob(f"{name}_*.bin"))
    }


def beside(under: np.ndarray) -> np.ndarray:
    """The cells with a neighbor to the north, south, east or west that is under the ground."""
    out = np.zeros_like(under)
    out[:, :, 1:] |= under[:, :, :-1]
    out[:, :, :-1] |= under[:, :, 1:]
    out[..., 1:] |= under[..., :-1]
    out[..., :-1] |= under[..., 1:]
    return out


def mended(data: Path, meta: dict, name: str) -> tuple[np.ndarray, float]:
    """The numbers a variable's file holds, ``GAP`` for a gap, and their scale."""
    steps = unpacked(data, meta, name)
    per_unit = round(1 / meta["steps"][name])
    numbers = steps * QUARTERS
    for limit, reached in limits_of(data, name, steps.shape).items():
        at = round(limit * per_unit)
        if ((steps >= at) != reached)[steps != at].any():
            raise SystemExit(f"{name}: the bits of {limit:g} disagree away from that limit")
        numbers[(steps == at) & ~reached] -= 1
    gap = np.zeros(steps.shape, bool)
    if name in ("moist", "kIndex"):
        gap = steps == 0
    elif name in ("hdiv300", "hdiv850"):
        gap[:, :, [0, -1], :] = gap[..., [0, -1]] = True
        if name == "hdiv850":
            gap |= beside(unpacked(data, meta, "moist") == 0)
        if steps[gap].any():
            raise SystemExit(f"{name}: a gap holds a value")
    numbers[gap] = GAP
    return numbers.astype(np.uint16), 1 / (QUARTERS * per_unit)


def transform_of(meta: dict):
    """The grid, from the centers of its cells: row 0 in the north."""
    from rasterio.transform import from_bounds

    west, east = meta["lon"][0][0], meta["lon"][0][-1]
    north, south = meta["lat"][0][0], meta["lat"][-1][0]
    across, down = (east - west) / (meta["nc"] - 1) / 2, (north - south) / (meta["nr"] - 1) / 2
    return from_bounds(west - across, south - down, east + across, north + down, meta["nc"], meta["nr"])


def times_of(meta: dict) -> list[str]:
    """Each time on the local clock, with its distance from GMT."""
    return [at.isoformat() for at in pd.date_range(START, periods=meta["nt"], freq=STEP).tz_convert(CLOCK)]


# ---- the datasets -------------------------------------------------------------------------------------------------

def write_dataset(slug: str, name: str, fmt: str, data_file: str, description: str, tags: list[str], *,
                  publisher: str, label: str, left_out: bool = False, rows: int | None = None,
                  features: int | None = None) -> Path:
    """Write a dataset's manifest, and return where its data file goes."""
    folder = CATALOG / f"{slug}@1"
    (folder / "data").mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": slug, "name": name, "version": "1.0.0", "format": fmt, "description": description,
        "publisher": publisher, "license": "", "tags": tags, "dataFile": data_file,
        **({"downloadOnFirstUse": [data_file]} if left_out else {}),
        "compatibility": {"major": 1}, "sourceLabel": label, "createdAt": PINNED, "updatedAt": PINNED,
        "rowCount": rows, "featureCount": features, "schema": None,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return folder / data_file


X_WEATHER = {"publisher": "x-weather (carolvfs/x-weather)", "label": "x-weather"}
TAGS = ["weather", "simulation", "ensemble", "wrf", "rio de janeiro", "2011", "x-weather"]


def write_variable(data: Path, meta: dict, name: str) -> Path:
    import rasterio

    variable, (numbers, scale), transform = VARIABLES[name], mended(data, meta, name), transform_of(meta)
    slug = f"{variable.slug}-2011"
    times = times_of(meta)
    path = write_dataset(
        f"data.x-weather.{slug}", f"{variable.name} in 160 weather runs, January 2011", "geotiff", f"data/{slug}.tif",
        f"{variable.name} ({variable.unit}, {variable.means}) in 160 runs of the WRF weather model over the mountains "
        "north of Rio de Janeiro, for the storm of the night of 11 January 2011. One band for each run and time, 4,000 "
        "in all: each band's tags say its run, 1 to 160, and its time, 25 of them three hours apart, on the local clock "
        f"with its distance from GMT. {meta['nr']} by {meta['nc']} cells of about 1 km in EPSG:4326. The file holds "
        f"scaled whole numbers: a stored number times the band's scale, {scale:g}, is the value in {variable.unit}. "
        f"Ensemble Map and Ensemble Over Time apply that scale; other code multiplies by it, and a map wired straight "
        f"to the file shows the stored numbers. Gaps, stored as {GAP}: {variable.gaps}. The runs' schemes are in "
        f"data.x-weather.runs-2011, the variable's limits and intervals in data.x-weather.variables-2011. From {SOURCE}, "
        f"with two faults of the published files mended (scripts/build_x_weather_datasets.py). Paper: {PAPER}.",
        [*TAGS, variable.slug, "raster", "geotiff"], left_out=True, **X_WEATHER,
    )
    bands = numbers.reshape(-1, meta["nr"], meta["nc"])
    with rasterio.open(
        path, "w", driver="GTiff", width=meta["nc"], height=meta["nr"], count=len(bands), dtype="uint16",
        crs="EPSG:4326", transform=transform, nodata=GAP, compress="deflate", predictor=2, zlevel=9,
        interleave="band", blockysize=meta["nr"],
    ) as target:
        target.write(bands)
        target.scales = [scale] * len(bands)
        for at in range(len(bands)):
            run, time = divmod(at, meta["nt"])
            target.update_tags(at + 1, run=run + 1, time=times[time])
    return path


def write_runs(meta: dict) -> Path:
    schemes = {
        words: {run + 1: scheme for scheme, runs in meta["schemes"][process].items() for run in runs}
        for process, words in PROCESSES.items()
    }
    table = pd.DataFrame({"run": range(1, meta["ns"] + 1)})
    for words, of_run in schemes.items():
        table[words] = table["run"].map(of_run)
    if table.isna().any().any() or table.drop(columns="run").duplicated().any():
        raise SystemExit("a run lacks a scheme, or two runs have the same five")
    path = write_dataset(
        "data.x-weather.runs-2011", "The 160 weather runs of January 2011", "csv", "data/runs-2011.csv",
        "The 160 runs of the WRF weather model whose rain and K-index are in data.x-weather.rain-2011 and "
        "data.x-weather.k-index-2011: one row for each run, its number and the scheme it uses for each of five "
        "processes, cloud microphysics, cumulus convection, surface layer, land surface and planetary boundary layer. "
        f"Every mix of the 15 schemes is there once. From {SOURCE}. Paper: {PAPER}.",
        TAGS, rows=len(table), **X_WEATHER,
    )
    table.to_csv(path, index=False, lineterminator="\n")
    return path


def write_variables() -> Path:
    rows = [VARIABLES[name] for name in SHIPPED]
    table = pd.DataFrame({
        "variable": [row.name for row in rows], "unit": [row.unit for row in rows], "means": [row.means for row in rows],
        "lowest": pd.array([row.lowest for row in rows], dtype="Float64"),
        **{column: [[float(number) for number in getattr(row, column)] for row in rows]
           for column in ("limits", "intervals", "range")},
    })
    path = write_dataset(
        "data.x-weather.variables-2011", "Variables of the weather runs of January 2011", "parquet",
        "data/variables-2011.parquet",
        "What to know of each variable of x-weather's 160 weather runs that ships with Curio, one row each: its name, "
        "its unit, what a value means, the lowest value it can have (empty when it has none), the limits worth asking "
        "about, where its intervals part, and the range its lines are drawn in, each a list. The limits, the intervals "
        f"and the ranges are those of x-weather's own menus and charts. From {SOURCE[:-len(', folder data)')]}, and its "
        f"branch main at 990d2f9c56f). Paper: {PAPER}.",
        TAGS, rows=len(table), **X_WEATHER,
    )
    table.to_parquet(path, index=False)
    return path


def write_municipalities() -> Path:
    def read(address: str):
        with urllib.request.urlopen(address, timeout=60) as answer:
            body = answer.read()
        return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)

    names = {str(row["id"]): row["nome"] for row in read(IBGE_NAMES)}
    shapes = {feature["properties"]["codarea"]: feature["geometry"] for feature in read(IBGE_SHAPES)["features"]}
    if names.keys() != shapes.keys():
        raise SystemExit(f"IBGE's shapes and names differ: {sorted(names.keys() ^ shapes.keys())}")
    path = write_dataset(
        "data.ibge.rio-de-janeiro-municipalities", "Municipalities of Rio de Janeiro state", "geojson",
        "data/municipalities.geojson",
        f"The {len(names)} municipalities of the state of Rio de Janeiro, Brazil: each one's outline, its name and "
        "IBGE's code of it. From IBGE, Brazil's statistics office: the shapes of its API of maps, at its intermediate "
        f"quality ({IBGE_SHAPES}), with the names of its API of places ({IBGE_NAMES}).",
        ["brazil", "rio de janeiro", "municipalities", "borders", "ibge"],
        publisher="IBGE", label="IBGE", features=len(names),
    )
    layer = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": names[code], "code": code}, "geometry": shapes[code]}
        for code in sorted(names)
    ]}
    path.write_text(json.dumps(layer, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return path


# ---- the check ----------------------------------------------------------------------------------------------------

def check(data: Path, meta: dict, name: str) -> None:
    """Every value of a written file, its scale applied, against x-weather's
    bits and within half a step of its published value."""
    import rasterio

    published, step = unpacked(data, meta, name), meta["steps"][name]
    slug = f"{VARIABLES[name].slug}-2011"
    with rasterio.open(CATALOG / f"data.x-weather.{slug}@1" / "data" / f"{slug}.tif") as source:
        stored = source.read().reshape(published.shape)
        values = stored * np.float64(source.scales[0])
        tags = [source.tags(band) for band in (1, meta["nt"] + 1, source.count)]
    held = stored != GAP
    off = np.abs(values - published * step)[held].max()
    wrong = {limit: int(((values.astype(np.float32) >= np.float32(limit)) != reached)[held].sum())
             for limit, reached in limits_of(data, name, published.shape).items()}
    if off > step / 2 or any(wrong.values()) or published[~held].any():
        raise SystemExit(f"{name}: off by up to {off:g}, values on the wrong side of a limit {wrong}")
    print(f"{name}: within {off:g} of the published values, every limit's side the original's, "
          f"{(~held).mean():.2%} gaps, bands tagged {tags}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("x_weather", type=Path, help="a clone of x-weather's branch gh-pages")
    parser.add_argument("--check", action="store_true", help="read each GeoTIFF back and compare it with x-weather's bits")
    args = parser.parse_args()
    data = args.x_weather / "data"
    meta = json.loads((data / "meta.json").read_text(encoding="utf-8"))
    written = [write_variable(data, meta, name) for name in SHIPPED]
    written += [write_runs(meta), write_variables(), write_municipalities()]
    for path in written:
        print(f"{path.relative_to(CATALOG)}: {path.stat().st_size:,} bytes")
    if args.check:
        for name in SHIPPED:
            check(data, meta, name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

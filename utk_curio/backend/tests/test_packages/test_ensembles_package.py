"""``curio.ensembles@1``: Ensemble Map and Ensemble Over Time, statistics over the runs of a simulation.

Both nodes hold their settings and one call of the package's module,
``ensembles``. These hold it to:

- what the code of the two papers it comes from returned on the same input, a
  small part of which is in ``fixtures/ensembles`` (its ``ATTRIBUTION.md`` says
  how it was made);
- the rules the package's README lists, by three made-up runs of four cells,
  small enough to work out by hand;
- the same runs in another place: another grid, coordinate system, clock and
  unit, held another way;
- what each stop says;
- the templates' own code, run as the sandbox runs it: the README's and the
  skill's examples, and a dataflow whose runs a Simple View or a Data Pool
  gathers.
"""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, MultiPoint, Point, box

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.ensembles@1"
THEIRS = Path(__file__).parent / "fixtures" / "ensembles"
NAN = float("nan")

#: Two times, three hours apart, on a clock half an hour off the whole hours of GMT.
FIRST, LATER = "2001-01-01T00:00:00+05:30", "2001-01-01T03:00:00+05:30"
#: Three runs at those times, on two rows of two cells: the top row, then the
#: bottom one. The last cell of c has no value at the first time.
RUNS = {
    "a": [[0, 4, 8, 12], [1, 1, 1, 1]],
    "b": [[2, 6, 10, 14], [2, 2, 2, 2]],
    "c": [[4, 8, 12, NAN], [6, 6, 6, 6]],
}
#: Where they are: 1 km cells from this corner, in UTM zone 33 north.
UTM = {"crs": "EPSG:32633", "corner": (500_000, 5_000_000), "cell": (1000, 1000)}


def table() -> pd.DataFrame:
    """What the three runs differ in."""
    return pd.DataFrame({"run": ["a", "b", "c"], "ice": ["thin", "thick", "thin"], "soil": ["wet", "wet", "dry"]})


def layer(*shapes, crs="EPSG:32633") -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(geometry=list(shapes), crs=crs)


@pytest.fixture()
def ensembles(tmp_path):
    """The package's module, staged and imported by its name as the sandbox does it."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run-ensembles"
    run.mkdir()
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": ["ensembles"]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        import ensembles

        yield ensembles


@pytest.fixture()
def output_file(tmp_path):
    """A stand-in for ``curio_output_file``: a new file at each call."""
    made = itertools.count()
    return lambda name: str(tmp_path / f"{next(made)}-{name}")


@pytest.fixture()
def write(output_file):
    """Writes a raster, ``[band, row, column]``, its bands tagged with *tags*, and opens it."""
    def write(bands, tags, *, crs, corner, cell, dtype="float64", scale=1.0, nodata=None):
        bands = np.asarray(bands)
        bands = (bands if np.dtype(dtype).kind == "f" else np.rint(bands)).astype(dtype)
        path = output_file("runs.tif")
        with rasterio.open(path, "w", driver="GTiff", count=len(bands), height=bands.shape[1], width=bands.shape[2],
                           dtype=dtype, crs=crs, transform=from_origin(*corner, *cell), nodata=nodata) as target:
            target.write(bands)
            target.scales = (scale,) * len(bands)
            for band, held in enumerate(tags, start=1):
                target.update_tags(band, **held)
        return rasterio.open(path)
    return write


@pytest.fixture()
def raster(write):
    """A raster of runs, ``{run: [its four cells at each time]}``."""
    def raster(runs=RUNS, times=(FIRST, LATER), *, tagged=True, **place):
        bands = [np.reshape(cells, (2, 2)) for held in runs.values() for cells in held]
        tags = [{**({"run": run} if tagged else {}), **({"time": time} if time else {})}
                for run, held in runs.items() for time, _ in zip(times, held)]
        return write(bands, tags, **{**UTM, **place})
    return raster


@pytest.fixture()
def map_of(ensembles, output_file):
    """``ensemble_map``, with somewhere to write."""
    return lambda *given, **settings: ensembles.ensemble_map(*given, output_file=output_file, **settings)


def cells(made, band=1) -> list[float]:
    """The cells of one band of a map, row by row."""
    return made.read(band).ravel().tolist()


def at(rows: pd.DataFrame, time="2001-01-01 00:00", **where) -> pd.Series:
    """The one row of a table at *time*, on the bands' clock, that holds what *where* names."""
    rows = rows[rows["time"] == pd.Timestamp(time)]
    for column, value in where.items():
        rows = rows[rows[column] == value]
    assert len(rows) == 1, rows
    return rows.iloc[0]


# ---------------------------------------------------------------------------
# What the two papers' own code returned
# ---------------------------------------------------------------------------

def _dataset(name: str) -> Path:
    """The file of a dataset of the Data Catalog, as it ships."""
    folder = REPO / "datasets" / f"{name}@1"
    return folder / json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["dataFile"]


@pytest.fixture()
def storm():
    """x-weather's runs as the Data Catalog holds them, and the region of its paper's Figure 5."""
    with rasterio.open(_dataset("data.x-weather.rain-2011")) as rain, \
            rasterio.open(_dataset("data.x-weather.k-index-2011")) as k_index:
        left, top = rain.transform * (34, 15)
        right, bottom = rain.transform * (74, 43)
        yield SimpleNamespace(
            rain=rain, k_index=k_index, region=layer(box(left, bottom, right, top), crs=rain.crs),
            runs=pd.read_csv(_dataset("data.x-weather.runs-2011")),
            variables=pd.read_parquet(_dataset("data.x-weather.variables-2011")),
        )


#: 1 am on January 12, 2011, in Rio de Janeiro: the time of x-weather's maps, and of its runs' part.
NIGHT = "2011-01-12T01:00:00-02:00"
#: x-weather's numbers were kept with six decimals.
SIX_DECIMALS = {"rtol": 0, "atol": 6e-7}


@pytest.mark.parametrize("name, settings", [
    ("avg", {"measure": "mean"}),
    ("qtl90", {"measure": "quantile", "quantile": 90}),
    ("share10", {"measure": "share", "limit": 10}),
])
def test_over_time_gives_what_x_weathers_own_code_gives(ensembles, storm, name, settings):
    """160 runs, by run, by scheme and by interval, over 1,120 cells: the
    measure, the spread around it, which for a quantile is no standard
    deviation, and the band, which stops at 0 for rain."""
    theirs = json.loads((THEIRS / "x-weather.json").read_text(encoding="utf-8"))
    made = ensembles.ensemble_over_time(
        storm.rain, storm.runs, storm.region, group_by="Cloud Microphysics", variables=storm.variables, variable="Rain",
        **settings)
    assert {name: len(rows) for name, rows in made.items()} == {"runs": 160 * 25, "groups": 5 * 25, "intervals": 4 * 25 * 7}
    assert (made["runs"]["cells"] == 28 * 40).all() and list(made["groups"]["group"].unique()) == [
        "WSM6", "Kessler", "Goddard", "Eta (Ferrier)", "All"]
    night = made["runs"][made["runs"]["time"] == pd.Timestamp("2011-01-12 01:00")]
    for part, column in ((name, "value"), (f"{name}, spread", "spread")):
        for scheme, held in theirs["runs"].get(part, {}).items():
            np.testing.assert_allclose(night.loc[night["group"] == scheme, column], held, **SIX_DECIMALS)
    for scheme, held in theirs["groups"].get(name, {}).items():
        rows = made["groups"][made["groups"]["group"] == ("All" if scheme == "all" else scheme)]
        np.testing.assert_allclose(rows[["value", "low", "high"]], held, **SIX_DECIMALS)
    for scheme, held in theirs["intervals"].items():
        shares = made["intervals"].loc[made["intervals"]["group"] == scheme, "share"].to_numpy().reshape(25, 7)
        np.testing.assert_allclose(shares, held, rtol=0, atol=0.05 + 1e-9)  # x-weather writes them with one decimal


def test_a_map_gives_what_x_weathers_own_code_gives(map_of, storm, write):
    """The 40 runs of one scheme: a quantile, the spread around it, a share,
    and that share among the runs whose K-index reaches 35. Where there is no
    such run, x-weather gives 0, and the map has no value."""
    theirs = json.loads((THEIRS / "x-weather.json").read_text(encoding="utf-8"))["maps"]
    bands = [band for band in storm.k_index.indexes if storm.k_index.tags(band)["time"] == NIGHT]
    stored = storm.k_index.read(bands)
    stored[stored == storm.k_index.nodata] = 0  # as x-weather holds what is missing
    grid = storm.k_index.transform
    zeros = write(stored, [storm.k_index.tags(band) for band in bands], crs=storm.k_index.crs, corner=(grid.c, grid.f),
                  cell=(grid.a, -grid.e), dtype="uint16", scale=storm.k_index.scales[0])
    kessler = {"group_by": "Cloud Microphysics", "group": "Kessler", "time": NIGHT, "variables": storm.variables,
               "variable": "Rain"}
    quantile, share = {"measure": "quantile", "quantile": 90}, {"measure": "share", "limit": 10}
    for part, given, settings in (
        ("qtl90", (), quantile),
        ("qtl90, spread", (), {**quantile, "spread": True}),
        ("share10", (), share),
        ("share10 where the K-index reaches 35", (None, zeros), {**share, "condition_limit": 35}),
    ):
        with map_of(storm.rain, storm.runs, *given, **kessler, **settings) as made:
            value, count = made.read()[:, 23:29, 81:89]
        if not given:
            assert (count == 40).all()
        else:
            assert (count == 0).sum() == 5 and count.max() == 40
            assert (np.isnan(value) == (count == 0)).all()
        np.testing.assert_allclose(np.nan_to_num(value), theirs[part], **SIX_DECIMALS)


def test_both_give_what_prowis_own_code_gives(ensembles, map_of, write):
    """Five runs, each a dict of rasters by variable that names itself under
    ``about``: matrices by run, over the grid and in one cell, limits by
    variable, maps, the map of one run, and maps of a total, which has no time."""
    theirs = np.load(THEIRS / "prowis.npz")
    grid = {"crs": "EPSG:3857", "corner": (9_000_000, 3_000_000), "cell": (2000, 2000)}
    times = [(pd.Timestamp("2001-01-01", tz="Asia/Kolkata") + pd.Timedelta(hours=int(hour))).isoformat()
             for hour in theirs["hours"]]
    runs = [{**{name: write(theirs[name][run], [{"time": time} for time in times], **grid) for name in ("kidx", "omg")},
             "about": {"run": run + 1}} for run in range(5)]
    row, column = 3, 4
    cell = layer(Point(9_000_000 + 2000 * column + 600, 3_000_000 - 2000 * row - 1200), crs="EPSG:3857")

    def by_run(name, value="value", **settings):
        rows = ensembles.ensemble_over_time(runs, **settings)["runs"]
        return rows[rows["variable"] == name].pivot(index="run", columns="time", values=value).to_numpy(float)

    exact = {"rtol": 0, "atol": 1e-12}
    np.testing.assert_allclose(by_run("kidx"), theirs["by_run_avg"], **exact)
    np.testing.assert_allclose(by_run("kidx", measure="maximum"), theirs["by_run_max"], **exact)
    np.testing.assert_allclose(by_run("kidx", area=cell), theirs["by_run_grid_pt"], **exact)
    limit = {"kidx": 27, "omg": 5}
    for name in limit:
        np.testing.assert_array_equal(by_run(name, "reached", limit=limit), theirs[f"by_run_{name}_{limit[name]}"])

    np.testing.assert_allclose(map_of(runs, time=times[0])["kidx"].read(1), theirs["map_avg"], **exact)
    np.testing.assert_allclose(map_of(runs, time=times[0], measure="maximum")["kidx"].read(1), theirs["map_max"], **exact)
    share = map_of(runs, time=times[0], measure="share", limit=limit)["kidx"].read(1)
    np.testing.assert_allclose(share / 100, theirs["map_kidx_27"], **exact)
    first = map_of(runs, time=times[0], group_by="run", group=1)["kidx"].read()
    np.testing.assert_allclose(first[0], theirs["map_run_1"], **exact)
    assert (first[1] == 1).all()
    totals = [{"rain": write([theirs["rain"][run]], [{}], **grid), "about": {"run": run + 1}} for run in range(5)]
    np.testing.assert_allclose(map_of(totals)["rain"].read(1), theirs["map_rain_avg"], **exact)
    np.testing.assert_allclose(map_of(totals, measure="maximum")["rain"].read(1), theirs["map_rain_max"], **exact)


# ---------------------------------------------------------------------------
# The rules, by hand
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("held", [
    {}, {"dtype": "float32", "nodata": -9999}, {"dtype": "uint16", "scale": 0.5, "nodata": 65535},
], ids=["as NaN", "as a number of its own", "as a number of its own, scaled"])
def test_a_missing_value_is_left_out_of_everything(ensembles, map_of, raster, held):
    """The last cell has 12, 14 and nothing. No measure takes the nothing for a 0."""
    stands_for = held.get("nodata", NAN)
    runs = raster({run: [[stands_for if np.isnan(value) else value / held.get("scale", 1) for value in values]
                         for values in at_each] for run, at_each in RUNS.items()}, **held)
    assert cells(map_of(runs, time=FIRST)) == [2, 6, 10, 13]
    assert cells(map_of(runs, time=FIRST), 2) == [3, 3, 3, 2]
    assert cells(map_of(runs, time=FIRST, measure="quantile", quantile=50)) == [2, 6, 10, 13]
    assert cells(map_of(runs, time=FIRST, measure="maximum")) == [4, 8, 12, 14]
    assert cells(map_of(runs, time=FIRST, spread=True)) == pytest.approx([np.sqrt(8 / 3)] * 3 + [1])
    assert cells(map_of(runs, time=FIRST, measure="share", limit=12)) == pytest.approx([0, 0, 100 / 3, 100])
    made = ensembles.ensemble_over_time(runs, limit=13)
    c, every = at(made["runs"], run="c"), at(made["groups"], group="All")
    assert (c["value"], c["cells"], c["reached"]) == (8, 3, False)
    assert (every["value"], every["cells"], every["runs"], every["runs_reached"]) == (80 / 11, 11, 3, 1)


def test_where_nothing_is_left_to_count_there_is_no_value_and_no_0(ensembles, map_of, raster):
    nothing = raster({"a": [[NAN, 1, 2, 3]], "b": [[NAN, 3, 4, NAN]]})
    for settings in ({}, {"measure": "maximum"}, {"measure": "quantile"}, {"spread": True}, {"measure": "share", "limit": 2}):
        made = map_of(nothing, **settings)
        assert np.isnan(cells(made)).tolist() == [True, False, False, False], settings
        assert cells(made, 2) == [0, 2, 2, 1]
    made = ensembles.ensemble_over_time(nothing, area=layer(Point(500_500, 4_999_500)), measure="share", limit=2, intervals=[2])
    run, group = made["runs"].iloc[0], made["groups"].iloc[0]
    assert np.isnan(run["value"]) and run["reached"] is pd.NA and run["cells"] == 0
    assert np.isnan(group["value"]) and (group["runs"], group["cells"], group["runs_reached"]) == (0, 0, 0)
    assert made["intervals"]["share"].isna().all()


@pytest.mark.parametrize("area, counted", [
    # The left cells' centers are 500 m from the edge, and the polygon reaches 600 m.
    (layer(box(500_000, 4_998_000, 500_600, 5_000_000)), [0, 2]),
    (layer(box(500_000, 4_998_000, 500_600, 5_000_000)).to_crs("EPSG:4326"), [0, 2]),
    (layer(box(500_000, 4_999_100, 500_600, 5_000_000), box(501_400, 4_998_000, 502_000, 4_998_600)), [0, 3]),
    # A point stands for the cell that holds it, wherever in the cell it is.
    (layer(Point(500_999, 4_999_001)), [0]),
    (layer(Point(500_999, 4_999_001)).to_crs("EPSG:4326"), [0]),
    (layer(Point(502_000, 4_998_000)), [3]),
    (layer(MultiPoint([(500_100, 4_998_100), (501_900, 4_999_900)])), [1, 2]),
    (layer(box(500_000, 4_999_000, 500_600, 5_000_000), Point(501_900, 4_998_100)), [0, 3]),
    # Nothing drawn, or nothing left of it, is the whole grid.
    (layer(), [0, 1, 2, 3]),
    (layer(None), [0, 1, 2, 3]),
    (None, [0, 1, 2, 3]),
], ids=["a polygon", "a polygon in degrees", "two polygons", "a point", "a point in degrees", "a point on the grid's corner",
        "two points", "a polygon and a point", "an empty layer", "a shape that was deleted", "no area"])
def test_an_area_counts_the_cells_whose_center_lies_in_it(ensembles, map_of, raster, area, counted):
    runs = raster()
    made = ensembles.ensemble_over_time(runs, area=area, measure="maximum")["runs"]
    assert at(made, run="b")["cells"] == len(counted)
    assert at(made, run="b")["value"] == max(RUNS["b"][0][cell] for cell in counted)
    drawn = map_of(runs, area=area, time=LATER)
    assert [cell for cell in range(4) if not np.isnan(cells(drawn)[cell])] == counted
    assert [cells(drawn, 2)[cell] for cell in counted] == [3] * len(counted)


def test_to_reach_a_limit_is_to_be_equal_to_it_or_above_it(ensembles, map_of, raster):
    runs = raster()
    assert cells(map_of(runs, time=FIRST, measure="share", limit=8)) == pytest.approx([0, 100 / 3, 100, 100])
    made = ensembles.ensemble_over_time(runs, measure="share", limit=12)
    assert [at(made["runs"], run=run)["value"] for run in "abc"] == pytest.approx([25, 25, 100 / 3])
    assert made["runs"].loc[made["runs"]["time"] == pd.Timestamp("2001-01-01 00:00"), "reached"].tolist() == [True] * 3
    assert at(made["groups"], group="All")["runs_reached"] == 3
    assert at(made["groups"], "2001-01-01 03:00", group="All")["runs_reached"] == 0


def test_a_quantile_is_interpolated_between_the_two_nearest_values(map_of, raster):
    """90% of the way from the first to the last of 0, 2 and 4 is 3.6."""
    assert cells(map_of(raster(), time=FIRST, measure="quantile", quantile=90))[:3] == pytest.approx([3.6, 7.6, 11.6])


def test_a_group_pools_every_cell_of_every_run(ensembles, raster):
    """a has 0, 4, 8, 12 and b 2, 6, 10, 14: together 0, 2, ... 14, whose 90%
    quantile is 12.6. Those of the two runs are 10.8 and 12.8, 11.8 on average."""
    made = ensembles.ensemble_over_time(raster(), table(), group_by="soil", measure="quantile", quantile=90)
    assert [at(made["runs"], run=run)["value"] for run in "ab"] == pytest.approx([10.8, 12.8])
    wet = at(made["groups"], group="wet")
    assert (wet["value"], wet["runs"], wet["cells"]) == (pytest.approx(12.6), 2, 8)


def test_the_spread_is_the_distance_to_the_measure_shown(ensembles, map_of, raster):
    """0, 2 and 4 lie 4, 2 and 0 from 4, their maximum. Around their mean the
    spread is the standard deviation, over the three of them."""
    runs = raster()
    assert cells(map_of(runs, time=FIRST, measure="maximum", spread=True))[0] == pytest.approx(np.sqrt((16 + 4 + 0) / 3))
    assert cells(map_of(runs, time=FIRST, spread=True))[0] == pytest.approx(np.std([0, 2, 4]))
    row = at(ensembles.ensemble_over_time(runs)["runs"], run="a")
    assert row["spread"] == pytest.approx(np.std([0, 4, 8, 12]))


def test_a_share_has_no_spread(ensembles, map_of, raster):
    runs, share = raster(), {"measure": "share", "limit": 8}
    made = ensembles.ensemble_over_time(runs, **share)
    assert made["runs"]["spread"].isna().all() and made["groups"][["spread", "low", "high"]].isna().all(axis=None)
    # A map asked for it gives the share.
    assert cells(map_of(runs, time=FIRST, spread=True, **share)) == cells(map_of(runs, time=FIRST, **share))


def test_an_interval_holds_its_lower_end_and_the_shares_add_up_to_100(ensembles, raster):
    """Of 0, 2, 4, 6, 8, 10, 12 and 14, two are under 4, two from 4 to 8 and four are 8 or more."""
    made = ensembles.ensemble_over_time(raster(), table(), group_by="soil", intervals=[8, 4])["intervals"]
    wet = made[(made["group"] == "wet") & (made["time"] == pd.Timestamp("2001-01-01 00:00"))]
    assert wet[["interval", "share"]].to_numpy().tolist() == [["under 4", 25], ["4 to 8", 25], ["8 or more", 50]]
    assert wet["from"].fillna(-1).tolist() == [-1, 4, 8] and wet["to"].fillna(-1).tolist() == [4, 8, -1]
    assert made.groupby(["group", "time"])["share"].sum().tolist() == pytest.approx([100] * 4)
    # The groups alone have them, and all the runs when there are no groups.
    assert list(made["group"].unique()) == ["wet", "dry"]
    alone = ensembles.ensemble_over_time(raster(), intervals=[4])["intervals"]
    assert list(alone["group"].unique()) == ["All"] and alone["share"].iloc[:2].tolist() == pytest.approx([200 / 11, 900 / 11])


@pytest.mark.parametrize("stored, limit, how", [
    (1200, 0.6, {"dtype": "uint16", "scale": 0.0005}),
    (3, 0.9, {"dtype": "int16", "scale": 0.3}),  # which a computer makes 0.8999999999999999
    (3, 0.3, {"dtype": "int16", "scale": 0.1}),  # 0.30000000000000004
    (0.7, 0.7, {"dtype": "float32"}),  # 0.699999988
], ids=["0.6 as 1200 steps of 0.0005", "0.9 as 3 steps of 0.3", "0.3 as 3 steps of 0.1", "0.7 as a float32"])
def test_a_limit_is_compared_as_finely_as_the_file_holds_its_values(ensembles, map_of, raster, stored, limit, how):
    """The first cell holds the limit, and the next one step less."""
    less = stored - 1 if how["dtype"] != "float32" else np.nextafter(np.float32(stored), np.float32(0))
    runs = raster({"a": [[stored, less, stored, stored]]}, **how)
    assert cells(map_of(runs, measure="share", limit=limit)) == [100, 0, 100, 100]
    made = ensembles.ensemble_over_time(runs, measure="share", limit=limit, intervals=[limit])
    assert made["groups"]["value"].tolist() == [75] and made["intervals"]["share"].tolist() == [25, 75]


# ---------------------------------------------------------------------------
# The runs, their table, their times and their variables
# ---------------------------------------------------------------------------

def test_the_runs_come_as_one_raster_as_a_dict_or_as_a_list(ensembles, map_of, raster):
    """Each form gives the same numbers. A run's own row names it, whatever its band says, and its rows are the table."""
    rows = table().to_dict("records")
    alone = {run: raster({run: values}) for run, values in RUNS.items()}
    nameless = {run: raster({run: values}, tagged=False) for run, values in RUNS.items()}
    forms = {
        "one raster": (raster(), table()),
        "a list of rasters": (list(alone.values()), table()),
        "a dict by variable": ({"rain": raster()}, table()),
        "a list of dicts": ([{"rain": one} for one in alone.values()], table()),
        "runs that name themselves": ([{"rain": nameless[row["run"]], "about": row} for row in rows], None),
        "runs with a table of one row": (
            [{"rain": nameless[row["run"]], "about": pd.DataFrame([row])} for row in rows], None),
        "part of the table in each place": (
            [{"rain": nameless[row["run"]], "about": {"run": row["run"], "ice": row["ice"]}} for row in rows],
            table().drop(columns="ice")),
    }
    for form, (runs, rows_of) in forms.items():
        made = ensembles.ensemble_over_time(runs, rows_of, group_by="ice", measure="maximum")
        assert at(made["groups"], group="thin")["value"] == 12 and at(made["groups"], group="thick")["value"] == 14, form
        assert set(at(made["runs"], run="b")["about"].split(", ")) == {"ice: thick", "soil: wet"}, form
        drawn = map_of(runs, rows_of, group_by="ice", group="thin", time=FIRST)
        drawn = drawn["rain"] if isinstance(drawn, dict) else drawn
        assert (cells(drawn), cells(drawn, 2)) == ([2, 6, 10, 12], [2, 2, 2, 1]), form


def test_one_run_alone_and_a_run_that_lacks_a_variable(ensembles, map_of, raster):
    """What gathers one run hands it on itself, and not a list of one. A
    variable that a run lacks is left out for that run alone."""
    a = {"rain": raster({"a": RUNS["a"]}), "heat": raster({"a": [[30, 31, 32, 33]]}), "about": {"run": "a", "ice": "thin"}}
    alone = ensembles.ensemble_over_time(a, group_by="ice")
    assert set(alone["runs"]["run"]) == {"a"} and list(alone["groups"]["group"].unique()) == ["thin", "All"]
    both = [a, {"rain": raster({"b": RUNS["b"]}), "about": {"run": "b", "ice": "thick"}}]
    made = map_of(both, time=FIRST)
    assert cells(made["rain"], 2) == [2] * 4 and (cells(made["heat"]), cells(made["heat"], 2)) == ([30, 31, 32, 33], [1] * 4)


def test_the_name_of_a_run_after_it_was_copied_is_the_one_its_row_gives(ensembles, raster):
    """A copied scenario's node makes a raster tagged as the one it was copied from."""
    copies = [{"rain": raster({"a": RUNS["a"]}), "about": {"run": name}} for name in ("as it is", "warmer")]
    assert list(ensembles.ensemble_over_time(copies)["runs"]["run"].unique()) == ["as it is", "warmer"]


def test_only_the_runs_in_the_table_count(ensembles, map_of, raster):
    some = pd.concat([table()[1:], pd.DataFrame({"run": ["z"], "ice": ["none"]})])
    assert cells(map_of(raster(), some, time=FIRST)) == [3, 7, 11, 14]
    made = ensembles.ensemble_over_time(raster(), some)
    assert list(made["runs"]["run"].unique()) == ["b", "c"] and set(made["groups"]["runs"]) == {2}


def test_groups_keep_the_tables_order_and_a_run_with_no_group_counts_in_all_alone(ensembles, raster):
    rows = table().assign(ice=["thin", None, "thick"])[::-1]
    made = ensembles.ensemble_over_time(raster(), rows, group_by="ice", intervals=[5, 10])
    assert list(made["groups"]["group"].unique()) == ["thick", "thin", "All"]
    # A chart is picked from by an id: each row has one of its own, made from what it is about.
    for name, one in made.items():
        assert len(one) and one["id"].is_unique and (one["id"] != "").all(), name
    assert list(made["runs"]["run"].unique()) == ["c", "b", "a"]
    assert pd.isna(at(made["runs"], run="b")["group"]) and at(made["runs"], run="b")["about"] == "soil: wet"
    assert [at(made["groups"], group=group)["runs"] for group in ("thin", "All")] == [1, 3]


def test_an_hour_a_clock_shows_twice_has_an_id_for_each_time(ensembles, raster):
    twice = ("2001-02-18T23:00:00-02:00", "2001-02-18T23:00:00-03:00")
    made = ensembles.ensemble_over_time(raster(times=twice), table(), group_by="ice", intervals=[5], variable="Rain")
    for name, one in made.items():
        assert one["time"].nunique() == 1 and one["id"].is_unique, name
    assert made["runs"]["id"].tolist()[:2] == [
        "Rain, a, 2001-02-18 23:00:00-02:00", "Rain, a, 2001-02-18 23:00:00-03:00"]


def test_a_setting_may_be_the_column_of_a_table_of_one_row(ensembles, map_of, raster):
    """A node of settings hands on a table, since a chart reads it too."""
    given = {"limit": 5, "group_by": "ice", "measure": "mean", "variable": "Rain", "unit": "mm", "lowest": 0}
    settings = pd.DataFrame([given]).assign(intervals=[[5, 10]])
    plain = ensembles.ensemble_over_time(raster(), table(), intervals=[5, 10], **given)
    from_a_table = ensembles.ensemble_over_time(raster(), table(), **{name: settings[name] for name in settings})
    for name, one in plain.items():
        pd.testing.assert_frame_equal(from_a_table[name], one)
    assert plain["groups"]["runs_reached"].notna().all()
    given = {"time": FIRST, "group_by": "ice", "group": "thick", "spread": True}
    row = pd.DataFrame([given])
    assert cells(map_of(raster(), table(), **{name: row[name] for name in row})) == cells(
        map_of(raster(), table(), **given)) == [0, 0, 0, 0]


@pytest.mark.parametrize("name, wrong", [
    ("limit", {"Rian": 10}), ("unit", {"Rian": "mm"}), ("lowest", {"Rian": 0}), ("intervals", {"Rian": [5]}),
])
def test_a_setting_by_variable_that_names_none_of_them_stops(ensembles, raster, name, wrong):
    with pytest.raises(ValueError, match=f"{name} is given for Rian, and the runs hold Rain"):
        ensembles.ensemble_over_time(raster(), table(), variable="Rain", **{name: wrong})


def test_a_setting_for_two_variables_with_one_name_wrong_stops_and_one_for_more_than_they_are_does_not(ensembles, raster):
    runs = {"Rain": raster(), "K-index": raster()}
    with pytest.raises(ValueError, match="limit is given for K index, and the runs hold Rain, K-index"):
        ensembles.ensemble_over_time(runs, table(), limit={"Rain": 10, "K index": 35})
    made = ensembles.ensemble_over_time(runs, table(), limit={"Rain": 10, "K-index": 5, "Wind": 3})
    assert made["groups"]["runs_reached"].notna().all()


def test_numbered_runs_are_the_same_by_number_and_by_text(ensembles, map_of, raster):
    """A GeoTIFF keeps a tag as text. The table's numbers stay numbers in what comes out."""
    runs = raster({number: values for number, values in zip((3, 1, 2), RUNS.values())})
    rows = pd.DataFrame({"run": [1.0, 2.0, 3.0], "ice": ["thick", "thin", "thin"]})
    made = ensembles.ensemble_over_time(runs, rows)["runs"]
    assert pd.api.types.is_numeric_dtype(made["run"]) and made["run"].unique().tolist() == [1, 2, 3]
    assert ensembles.ensemble_over_time(runs)["runs"]["run"].unique().tolist() == [3, 1, 2]
    for name in (1, "1"):
        assert cells(map_of(runs, rows, group_by="run", group=name, time=FIRST)) == [2, 6, 10, 14]


def test_times_are_told_by_the_bands_clock(ensembles, map_of, raster):
    """``time`` is the hour the bands name, and ``hour`` counts from the first.
    A time is asked for by that clock, or as the same instant by another."""
    runs = raster()
    made = ensembles.ensemble_over_time(runs)["groups"]
    assert made["time"].tolist() == [pd.Timestamp("2001-01-01 00:00"), pd.Timestamp("2001-01-01 03:00")]
    assert made["time"].dt.tz is None and made["hour"].tolist() == [0, 3]
    for asked in (LATER, "2001-01-01T03:00", "2001-01-01 03:00", "2000-12-31T21:30:00+00:00",
                  pd.Timestamp("2001-01-01 03:00"), pd.Timestamp(LATER)):
        assert cells(map_of(runs, time=asked)) == [3, 3, 3, 3], asked
    plain = raster(times=("2001-01-01T00:00", "2001-01-01T03:00"))
    assert cells(map_of(plain, time=LATER)) == [3, 3, 3, 3]
    assert ensembles.ensemble_over_time(plain)["groups"]["hour"].tolist() == [0, 3]


def test_runs_of_different_lengths_count_where_they_have_a_band(ensembles, map_of, raster):
    runs = [raster({"a": RUNS["a"]}), raster({"b": RUNS["b"][:1]})]
    made = ensembles.ensemble_over_time(runs)
    assert made["runs"]["run"].tolist() == ["a", "a", "b"] and made["groups"]["runs"].tolist() == [2, 1]
    assert cells(map_of(runs, time=LATER), 2) == [1, 1, 1, 1]


@pytest.mark.parametrize("waits", [
    {"about": {"run": "c", "ice": "thick"}},
    {"rain": None, "about": pd.DataFrame([{"run": "c", "ice": "thick"}])},
], ids=["a row alone", "a table of one row, and no raster under the variable"])
def test_a_run_with_a_row_and_no_raster_yet_is_left_out(ensembles, map_of, raster, waits):
    """A list may hold runs that are done, that still grow and that have not
    begun. One of the last counts nowhere, and neither does its group."""
    done, grows = (
        {"rain": raster({run: held}), "about": {"run": run, "ice": "thin"}}
        for run, held in (("a", RUNS["a"]), ("b", RUNS["b"][:1]))
    )
    for runs in ([done, grows, waits], [waits, done, grows]):
        made = ensembles.ensemble_over_time(runs, group_by="ice")
        assert made["runs"]["run"].tolist() == ["a", "a", "b"]
        assert made["groups"]["group"].tolist() == ["thin", "thin", "All", "All"]
        assert made["groups"]["runs"].tolist() == [2, 1, 2, 1]
        assert cells(map_of(runs, time=FIRST)["rain"], 2) == [2] * 4


def test_a_band_with_no_time_needs_none(ensembles, map_of, raster):
    """A total has no time: a map of it asks for none, and it is one row over time."""
    totals = raster({run: values[:1] for run, values in RUNS.items()}, times=(None,))
    assert cells(map_of(totals)) == [2, 6, 10, 13]
    made = ensembles.ensemble_over_time(totals)["groups"]
    assert len(made) == 1 and made[["time", "hour"]].isna().all(axis=None) and made["value"].iloc[0] == 80 / 11


def test_a_condition_counts_only_the_runs_in_which_the_other_variable_reaches_its_limit(map_of, raster):
    """In each cell apart: a and b in the first, a and c in the next, no run in
    the third, and in the last b, since c has no value there and a's heat is missing."""
    heat = raster({"a": [[35, 40, 10, NAN]], "b": [[36, 10, 34, 35]], "c": [[10, 35, 10, 35]]})
    made = map_of(raster(), None, None, heat, time=FIRST, condition_limit=35, unit="mm", variable="Rain")
    assert cells(made)[:2] == [1, 6] and np.isnan(cells(made)[2]) and cells(made)[3] == 14
    assert cells(made, 2) == [2, 2, 0, 1]
    assert made.descriptions[0] == "Rain: mean, of the runs whose condition reaches 35, 2001-01-01 00:00"


def test_several_variables_give_as_many_maps_and_all_their_rows(ensembles, map_of, raster):
    """What each is comes in a table of the variables, or in a dict by
    variable. A limit is of one variable, in its own unit."""
    known = pd.DataFrame({"variable": ["rain", "heat"], "unit": ["mm", "K"], "lowest": [0, None], "intervals": [[4, 8], [300]]})
    runs = {"rain": raster(), "heat": raster({"a": [[299, 300, 301, 302]]}), "variables": known}
    drawn = map_of(runs, time=FIRST, measure="share", limit={"rain": 8, "heat": 301})
    assert list(drawn) == ["rain", "heat"]
    assert cells(drawn["rain"])[1] == pytest.approx(100 / 3) and cells(drawn["heat"]) == [0, 0, 100, 100]
    assert drawn["heat"].descriptions == ("heat: share that reaches 301 K, 2001-01-01 00:00", "runs counted")
    assert drawn["heat"].units == ("%", "runs")
    made = ensembles.ensemble_over_time(runs, limit={"rain": 8})
    assert made["groups"].groupby("variable", sort=False)["unit"].first().to_dict() == {"rain": "mm", "heat": "K"}
    assert made["runs"].groupby("variable")["reached"].count().to_dict() == {"heat": 0, "rain": 6}
    assert made["intervals"].groupby("variable")["interval"].nunique().to_dict() == {"heat": 2, "rain": 3}
    own = ensembles.ensemble_over_time(runs, unit={"rain": "inches"}, intervals={"rain": [5]})
    assert set(own["groups"]["unit"]) == {"inches", "K"}  # a setting wins over the table
    assert own["intervals"].groupby("variable")["interval"].nunique().to_dict() == {"heat": 2, "rain": 2}


def test_a_band_stops_at_the_lowest_value_a_variable_can_have(ensembles, raster):
    """a's cells are 6 on average with a spread of 4.47, so twice it goes below 0."""
    runs = raster({"a": RUNS["a"]})
    free = ensembles.ensemble_over_time(runs)["groups"].iloc[0]
    assert (free["low"], free["high"]) == pytest.approx((6 - 2 * np.sqrt(20), 6 + 2 * np.sqrt(20)))
    held = ensembles.ensemble_over_time(runs, lowest=0)["groups"].iloc[0]
    assert (held["low"], held["high"]) == pytest.approx((0, free["high"]))


def test_a_map_lies_on_the_grid_of_the_runs_and_says_what_it_shows(map_of, raster):
    runs = raster()
    made = map_of(runs, table(), time=LATER, group_by="ice", group="thin", measure="quantile", quantile=25, unit="mm",
                  variable="Rain")
    assert (made.crs, made.transform, made.shape, made.count) == (runs.crs, runs.transform, runs.shape, 2)
    assert made.dtypes == ("float64", "float64") and np.isnan(made.nodata)
    assert made.descriptions == ("Rain: 25% quantile, ice: thin, 2001-01-01 03:00", "runs counted")
    assert made.units == ("mm", "runs")
    around = map_of(runs, time=LATER, spread=True)
    assert around.descriptions == ("spread around the mean, 2001-01-01 03:00", "runs counted")


def test_a_map_of_many_values_is_made_in_pieces_and_is_the_same(ensembles, map_of, raster, monkeypatch):
    heat = raster({"a": [[35, 0, 35, 35]], "b": [[35, 0, 0, 35]], "c": [[0, 0, 35, 35]]})
    every = {"time": FIRST, "area": layer(box(500_000, 4_998_000, 501_400, 5_000_000), Point(501_500, 4_998_500)),
             "condition": heat, "condition_limit": 35}
    settings = ({}, {"measure": "quantile", "quantile": 90}, {"measure": "share", "limit": 8}, {"spread": True})
    whole = [map_of(raster(), **every, **how).read() for how in settings]
    monkeypatch.setattr(ensembles, "VALUES_AT_ONCE", 1)
    for how, made in zip(settings, whole):
        assert np.isnan(made[0]).ravel().tolist() == [False, True, False, False]
        np.testing.assert_array_equal(map_of(raster(), **every, **how).read(), made)


# ---------------------------------------------------------------------------
# In another place
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("place", [
    # South and west, in degrees, with cells that are not square.
    {"crs": "EPSG:4326", "corner": (-70.5, -33.25), "cell": (0.5, 0.25), "dtype": "float32", "nodata": -1},
    # East, in metres, held in tenths, by a clock three quarters of an hour off.
    {"crs": "EPSG:32645", "corner": (300_000, 3_100_000), "cell": (250, 250), "dtype": "uint16", "scale": 0.1,
     "nodata": 60_000},
], ids=["in the Andes", "in the Himalayas"])
def test_the_same_runs_in_another_place_give_the_same_numbers(ensembles, map_of, raster, place):
    """The nodes know no place: the numbers are those of the runs, whatever
    their grid, coordinate system, clock, names and unit, and only the names,
    the times and the unit in what they return change."""
    here, there = raster(), raster(
        {f"run {run}": [[place["nodata"] if np.isnan(value) else value / place.get("scale", 1) for value in values]
                        for values in held] for run, held in RUNS.items()},
        times=("1999-07-01T12:15:00+05:45", "1999-07-01T15:15:00+05:45"), **place)
    ours, theirs = table(), pd.DataFrame({"run": ["run a", "run b", "run c"], "Schéma": ["é", "ü", "é"]})
    left, top = place["corner"]
    wide, high = place["cell"]
    half = layer(box(left, top - 2 * high, left + 0.6 * wide, top), crs=place["crs"]).to_crs("EPSG:3857")
    half_here = layer(box(500_000, 4_998_000, 500_600, 5_000_000))
    for settings in (
        {"measure": "quantile", "quantile": 90, "limit": 8, "intervals": [4, 8]}, {"measure": "share", "limit": 8},
    ):
        one = ensembles.ensemble_over_time(here, ours, half_here, group_by="ice", **settings)
        other = ensembles.ensemble_over_time(there, theirs, half, group_by="Schéma", unit="µg/m³", **settings)
        for name in one:
            numbers = one[name].select_dtypes("number").columns.union(one[name].columns.intersection(["reached"]))
            pd.testing.assert_frame_equal(one[name][numbers], other[name][numbers], check_exact=False, rtol=1e-6)
    assert other["groups"]["time"].iloc[0] == pd.Timestamp("1999-07-01 12:15")
    assert list(other["groups"]["group"].unique()) == ["é", "ü", "All"] and other["runs"]["run"].iloc[0] == "run a"
    for settings in ({}, {"measure": "maximum", "spread": True}, {"measure": "share", "limit": 8}):
        one = map_of(here, ours, half_here, group_by="ice", group="thin", time=FIRST, **settings)
        other = map_of(there, theirs, half, group_by="Schéma", group="é", time="1999-07-01T12:15", **settings)
        np.testing.assert_allclose(other.read(), one.read(), rtol=1e-6)
        assert (other.crs, other.transform) == (there.crs, there.transform)


# ---------------------------------------------------------------------------
# What each stop says
# ---------------------------------------------------------------------------

@pytest.fixture()
def given(ensembles, map_of, raster, write):
    """What the stops below are made of."""
    taken_out = [raster({"a": RUNS["a"]}) for _ in range(2)]
    for one, key in zip(taken_out, ("rain", "heat")):
        one.metadata = {"name": key}  # as Curio keeps the key of a raster it took out of a dict
    zeros = np.zeros((1, 2, 2))
    return SimpleNamespace(
        module=ensembles, over_time=ensembles.ensemble_over_time, map_of=map_of,
        map_at=lambda *given, **settings: map_of(*given, **{"time": FIRST, **settings}),
        runs=raster(), taken_out=taken_out, one=lambda name, **tags: write(zeros, [{"run": name, **tags}], **UTM),
        untagged=write(zeros, [{"time": FIRST}], **UTM),
        larger=write(np.zeros((1, 3, 2)), [{"run": "d", "time": FIRST}], **UTM),
        nowhere=write(zeros, [{"run": "a", "time": FIRST}], **{**UTM, "crs": None}),
        known=pd.DataFrame({"variable": ["Rain", "Heat"]}),
    )


STOPS = {
    # The runs.
    "nothing": (lambda g: g.over_time(None),
                "The runs are a raster, a dict of rasters by variable, or a list of runs, and nothing came."),
    "an empty list": (lambda g: g.over_time([]), "and an empty list came."),
    "a number": (lambda g: g.over_time(3), "and an int came."),
    "a dict with no raster": (lambda g: g.over_time({"runs": table(), "event": 3}),
                              "a dict with no raster in it. Its keys: runs, event."),
    "a list with something else": (lambda g: g.over_time([{"rain": g.runs}, table()]),
                                   "part 2 of it is a DataFrame, which holds no run"),
    "a row and something else": (lambda g: g.over_time({"about": {"run": "a"}, "rain": table()}),
                                 "a dict with no raster in it. Its keys: about, rain."),
    "runs that have not begun": (lambda g: g.over_time([{"about": {"run": "a"}}, {"about": {"run": "b"}}]),
                                 "The runs have no raster yet: what came is a row about each and nothing else."),
    "one run that has not begun": (lambda g: g.map_at({"about": {"run": "a"}}), "The runs have no raster yet"),
    "two forms": (lambda g: g.over_time([{"rain": g.runs}, g.one("z", time=FIRST)]), "came in two forms"),
    "a band of no run": (lambda g: g.over_time(g.untagged), "Band 1 of the runs does not say which run it holds."),
    "a band of no run, by variable": (lambda g: g.over_time({"rain": g.untagged}), "Band 1 of rain does not say which run"),
    "a time that is none": (lambda g: g.over_time(g.one("a", time="noon")), "The time of band 1 of run a is 'noon'"),
    "two kinds of clock": (lambda g: g.over_time([g.one("a", time=FIRST), g.one("b", time="2001-01-01T03:00")]),
                           "Some bands give their time with its distance from GMT and some without it."),
    "a run twice": (lambda g: g.over_time([g.one("a", time=FIRST), g.one("a", time=FIRST)]),
                    "Two bands hold run a at 2001-01-01 00:00. Give each run a name of its own."),
    "a run twice, by variable": (lambda g: g.over_time([{"rain": g.one("a")}, {"rain": g.one("a")}]),
                                 "Two bands of rain hold run a."),
    "two grids": (lambda g: g.over_time([g.runs, g.larger]),
                  "These runs are on another grid than run a: d. Run a has 2 by 2 cells of 1000 by 1000 from (500000, 5000000) "
                  "in EPSG:32633; run d has 2 by 3 cells"),
    "a row that names no run": (lambda g: g.over_time([{"rain": g.runs, "about": {"ice": "thin"}}]),
                                "The row about a run has no run, and its rasters hold a, b, c."),
    "a row that is none": (lambda g: g.over_time([{"rain": g.runs, "about": 3}]),
                           "What a run's dict holds under about is a table, or one row of it as a dict, and not an int."),
    # The table of the runs, and their groups.
    "a table with no run": (lambda g: g.over_time(g.runs, table().drop(columns="run")),
                            "The table of the runs has no column run, which names each run. Its columns: ice, soil."),
    "an area in the table's place": (lambda g: g.over_time(g.runs, layer(Point(0, 0))),
                                     "It is a layer of shapes. If it is the area, this node's code gives it as area"),
    "a table that is none": (lambda g: g.over_time(g.runs, {"runs": table()}),
                             "The table of the runs is a table with a column run, and not a dict."),
    "a run twice in the table": (lambda g: g.over_time(g.runs, pd.concat([table(), table()])), "names run a twice"),
    "other runs in the table": (lambda g: g.over_time(g.runs, table().assign(run=[1, 2, 3])),
                                "has none of the runs of the rasters. It has 1, 2, 3; the rasters have a, b, c."),
    "no such column": (lambda g: g.over_time(g.runs, table(), group_by="wind"),
                       "The table of the runs has no column wind. It has ice, soil."),
    "a column and no table": (lambda g: g.over_time(g.runs, group_by="ice"), "It says nothing of the runs but their names"),
    "a group named All": (lambda g: g.over_time(g.runs, table().assign(ice="All"), group_by="ice"),
                          "ice has a group named All"),
    "no such group": (lambda g: g.map_at(g.runs, table(), group_by="ice", group="melted"),
                      "ice has no group melted. It has thin, thick."),
    "which group": (lambda g: g.map_at(g.runs, table(), group_by="ice"), "Which group of ice? It has thin, thick."),
    "a group of which column": (lambda g: g.map_at(g.runs, table(), group="thin"),
                                "Which column has the group thin? Name it in group_by, one of run, ice, soil."),
    # The time.
    "which time": (lambda g: g.map_of(g.runs), "Which of the runs' times? They have 2001-01-01 00:00, 2001-01-01 03:00."),
    "no such time": (lambda g: g.map_at(g.runs, time="2001-01-02T00:00"),
                     "No run has a band at 2001-01-02 00:00. They have 2001-01-01 00:00, 2001-01-01 03:00."),
    "a time in words": (lambda g: g.map_at(g.runs, time="noon"), "The time asked for is 'noon', which is no date and time."),
    # The measure.
    "no such measure": (lambda g: g.map_at(g.runs, measure="median"),
                        "There is no measure 'median'. The measures are mean, quantile, maximum, share."),
    "a quantile of 101": (lambda g: g.map_at(g.runs, measure="quantile", quantile=101), "and 101 was asked for."),
    "a share of what": (lambda g: g.map_at(g.runs, measure="share"), "A share needs a limit"),
    "a share of one of what": (lambda g: g.map_at({"rain": g.runs, "heat": g.runs}, measure="share", limit={"rain": 1}),
                               "A share of heat needs a limit"),
    "a limit in words": (lambda g: g.map_at(g.runs, measure="share", limit="ten"),
                         "limit is a number, such as 10, and not 'ten'."),
    "no file to write": (lambda g: g.module.ensemble_map(g.runs, time=FIRST), "give it output_file=curio_output_file."),
    # The condition.
    "a condition with no limit": (lambda g: g.map_at(g.runs, condition=g.runs), "A condition needs its limit"),
    "a limit with no condition": (lambda g: g.map_at(g.runs, condition_limit=3), "condition_limit needs a condition"),
    "a condition of two variables": (lambda g: g.map_at(g.runs, condition={"rain": g.runs, "heat": g.runs}, condition_limit=3),
                                     "The condition is the runs of one variable, and rain, heat came."),
    "a condition on another grid": (lambda g: g.map_at(g.runs, condition=g.larger, condition_limit=3),
                                    "The condition's runs are on another grid than run a: d."),
    "a condition of other runs": (lambda g: g.map_at(g.runs, condition=g.one("z", time=FIRST), condition_limit=3),
                                  "The condition has none of these runs at this time: a, b, c."),
    # The area.
    "an area that is a table": (lambda g: g.over_time(g.runs, area=table()),
                                "The area is a layer of polygons or points, and a DataFrame came."),
    "an area that is a dict": (lambda g: g.over_time(g.runs, area={"area": layer(), "borders": layer()}),
                               "a dict of area, borders came: pick one of them."),
    "an area of lines": (lambda g: g.over_time(g.runs, area=layer(LineString([(0, 0), (1, 1)]))), "this one holds LineString."),
    "an area that is nowhere": (lambda g: g.over_time(g.runs, area=layer(Point(500_500, 4_999_500), crs=None)),
                                "The area has no coordinate system"),
    "a grid that is nowhere": (lambda g: g.over_time(g.nowhere, area=layer(Point(500_500, 4_999_500))),
                               "The grid of the runs has no coordinate system"),
    "an area smaller than a cell": (lambda g: g.over_time(g.runs, area=layer(box(500_000, 4_999_900, 500_100, 5_000_000))),
                                    "The area holds the center of no cell. The grid of the runs has 2 by 2 cells of 1000"),
    "a point beside the grid": (lambda g: g.over_time(g.runs, area=layer(Point(499_999, 4_999_500))),
                                "The point at (499999, 4999500) lies outside the grid of the runs"),
    # The table of the variables.
    "a table of no variable": (lambda g: g.over_time(g.runs, variables=table()),
                               "The table of the variables has no column variable, which names each one. Its columns: run, "
                               "ice, soil."),
    "no such variable": (lambda g: g.over_time(g.runs, variable="Wind", variables=g.known),
                         "The table of the variables has no row for Wind. The table has Rain, Heat."),
    "which variable": (lambda g: g.over_time(g.runs, variables=g.known),
                       "Which of the variables do the runs hold? Name it in variable. The table has Rain, Heat."),
}


@pytest.mark.parametrize("stop", STOPS)
def test_what_cannot_be_done_stops_and_names_what_there_is(ensembles, given, stop):
    call, said = STOPS[stop]
    with pytest.raises(ValueError) as stopped:
        call(given)
    assert said in str(stopped.value), str(stopped.value)


@pytest.mark.parametrize("parts", [
    lambda rain, heat: [rain, {"run": "a"}, rain, {"run": "b"}],
    lambda rain, heat: [rain, heat, rain, heat],
    lambda rain, heat: [rain, rain, rain, rain],
], ids=["rasters and rows", "rasters of two variables", "rasters of one variable"])
def test_runs_that_were_taken_apart_stop_and_name_the_simple_view(given, parts):
    """What a Data Pool can still hand on of several runs that are dicts, in a
    few rare cases: which parts belong together is lost, so nothing puts them
    together again."""
    for call in (given.over_time, given.map_at):
        with pytest.raises(ValueError) as stopped:
            call(parts(*given.taken_out))
        said = str(stopped.value)
        assert "one flat list of 4 parts" in said and "A Data Pool can hand several runs on like that" in said, said
        assert "Gather them with a Simple View in its place" in said, said


# ---------------------------------------------------------------------------
# The nodes' own code
# ---------------------------------------------------------------------------

def _template(name: str) -> dict:
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [template for template in manifest["templates"] if template["id"] == name]
    return template


def _widgets(name: str, **values) -> list[dict]:
    """The widgets of a new node of the template *name*, those in *values* set to them, as a person sets them."""
    widgets = _template(name)["widgets"]
    unknown = set(values) - {widget["name"] for widget in widgets}
    assert not unknown, unknown
    return [{**widget, **({"value": values[widget["name"]]} if widget["name"] in values else {})} for widget in widgets]


def run_node(name: str, value, slots, output_file, *, code=None, **values):
    """The output of a node of the template *name* for *value* on the circles
    *slots*: its own code, or *code*, its references written and run as the
    sandbox does it, with its widgets at *values*, else at their defaults."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    code, problems = resolve_references(
        code or (PACKAGE / _template(name)["source"]).read_text(encoding="utf-8"), _widgets(name, **values), "python",
        inputs=[{"slot": slot} for slot in slots])
    assert problems == [], problems
    body = "\n".join("    " + line for line in code.splitlines())
    return call_as_node(body, {"curio_output_file": output_file}, value, slots)


def test_a_new_node_runs_on_the_runs_alone(ensembles, raster, output_file):
    """With its widgets as they come: the mean, over every run and the whole grid."""
    assert cells(run_node("ensemble-map", raster({"a": RUNS["a"][:1], "b": RUNS["b"][:1]}), [0], output_file)) == [1, 5, 9, 13]
    made = run_node("ensemble-over-time", raster(), [0], output_file)
    assert made["groups"][["group", "value", "runs"]].to_numpy().tolist() == [["All", 80 / 11, 3], ["All", 3, 3]]
    assert made["groups"]["runs_reached"].isna().all() and made["intervals"].empty


def test_each_widget_is_a_setting_and_each_circle_an_input(ensembles, raster, output_file):
    """The settings a person may leave empty are text, so a limit comes as text."""
    left, heat = layer(box(500_000, 4_998_000, 500_600, 5_000_000)), raster({run: [[35, 0, 0, 0]] for run in RUNS})
    made = run_node(
        "ensemble-map", [raster(), table(), left, heat], [0, 1, 2, 3], output_file, group_by="ice", group="thin", time=FIRST,
        measure="share", limit="4", condition_limit="35", variable="Rain", unit="mm")
    assert cells(made)[0] == 50 and np.isnan(cells(made)[1:]).all() and np.nan_to_num(cells(made, 2)).tolist() == [2, 0, 0, 0]
    assert made.descriptions[0] == (
        "Rain: share that reaches 4 mm, of the runs whose condition reaches 35, ice: thin, 2001-01-01 00:00")
    around = run_node("ensemble-map", raster(), [0], output_file, time=LATER, measure="quantile", quantile=100, spread=True)
    assert cells(around)[0] == pytest.approx(np.sqrt((25 + 16 + 0) / 3))
    rows = run_node(
        "ensemble-over-time", [raster(), table(), left], [0, 1, 2], output_file, group_by="ice", measure="quantile",
        quantile=0, limit="8", intervals=[4, 8], lowest="0", variable="Rain", unit="mm")
    thin = at(rows["groups"], group="thin")
    assert (thin["value"], thin["cells"], thin["runs_reached"], thin["low"]) == (0, 4, 2, 0)
    assert (thin["variable"], thin["measure"], thin["unit"]) == ("Rain", "0% quantile", "mm")
    assert rows["intervals"]["interval"].unique().tolist() == ["under 4", "4 to 8", "8 or more"]


def _python_blocks(page: Path) -> list[str]:
    return re.findall(r"```python\n(.*?)```", page.read_text(encoding="utf-8"), re.S)


def test_the_readmes_example_runs(ensembles, output_file):
    """Its Data Loading node reads three datasets of the Data Catalog, and its
    Ensemble Map, at the settings it names, gives the share x-weather's own code gives."""
    from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
    from utk_curio.sandbox.util.input_names import call_as_node

    loading, call = _python_blocks(PACKAGE / "README.md")
    names = re.findall(r'curio_load_data\("([^"]+)"\)', loading)
    named = {widget["label"]: widget["name"] for widget in _template("ensemble-map")["widgets"]}
    settings = {named[label]: value for label, value in re.findall(
        r"\*\*([^*]+)\*\*\s+at\s+`([^`]+)`", (PACKAGE / "README.md").read_text(encoding="utf-8"))}
    assert len(names) == 3 and set(settings) == {"group_by", "group", "time", "measure", "limit", "variable"}
    formats = {name: {"format": json.loads(
        (REPO / "datasets" / f"{name}@1" / "manifest.json").read_text(encoding="utf-8"))["format"]} for name in names}
    helpers: dict = {}
    install_catalog_helpers(helpers, data_path=lambda name: str(_dataset(name)), formats=formats, collections=None,
                            media_dir=None, models=None)
    loaded = call_as_node("\n".join("    " + line for line in loading.splitlines()), helpers)
    with run_node("ensemble-map", loaded, [0], output_file, code=call, **settings) as made:
        theirs = json.loads((THEIRS / "x-weather.json").read_text(encoding="utf-8"))["maps"]["share10"]
        np.testing.assert_allclose(made.read(1)[23:29, 81:89], theirs, **SIX_DECIMALS)


def test_the_skills_example_runs(ensembles, raster, output_file):
    """A loading node's dict on the first circle, and an area on the second."""
    (call,) = _python_blocks(PACKAGE / "skills" / "ensembles" / "SKILL.md")
    known = pd.DataFrame({"variable": ["Rain"], "unit": ["mm"]})
    given = [{"rain": raster(), "runs": table(), "variables": known}, layer(Point(500_500, 4_998_500))]
    made = run_node("ensemble-map", given, [0, 1], output_file, code=call, group_by="ice", group="thin", time=FIRST,
                    variable="Rain")
    others = np.delete(cells(made), 2)
    assert cells(made)[2] == 10 and cells(made, 2)[2] == 2 and np.isnan(others).all()
    assert made.units == ("mm", "runs")


# ---------------------------------------------------------------------------
# In a dataflow
# ---------------------------------------------------------------------------

#: A node that makes one run: a raster of its own, and the row about it.
A_RUN = """
import numpy as np
import rasterio

path = curio_output_file("run.tif")
with rasterio.open(path, "w", driver="GTiff", width=2, height=2, count=2, dtype="float32", crs="EPSG:32633",
                   transform=rasterio.transform.from_origin(500000, 5000000, 1000, 1000)) as target:
    for band, time in enumerate(("{first}", "{later}"), start=1):
        target.write(np.full((2, 2), {value} * band, "float32"), band)
        target.update_tags(band, time=time)
return {{"rain": rasterio.open(path), "about": {{"run": "{name}", "ice": "{ice}"}}}}
"""


@pytest.mark.parametrize("limit, reached", [("6", [1, 1, 0, 0, 1, 1]), ("", [None] * 6)], ids=["with a limit", "with none"])
@pytest.mark.parametrize("gathers", ["curio.builtin/vis-simple", "curio.builtin/data-pool"], ids=["a Simple View", "a Data Pool"])
def test_a_simple_view_or_a_data_pool_gathers_runs_and_every_output_reads_back(
    tmp_curio, monkeypatch, gathers, limit, reached,
):
    """Three nodes make a run each, a Simple View or a Data Pool gathers them,
    and both nodes take the list, the same either way, in a run on the server.
    (What a page sends a node below a pool is ``test_data_pool_hand_on.py``'s.)
    What each returns is kept and read by the node below: a dict of rasters,
    and a dict of three tables, whose columns that only a limit fills come back
    empty without one."""
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.sandbox.app.worker import _worker_init, execute_code
    from utk_curio.sandbox.util.db import init_db, release_connection
    from utk_curio.sandbox.util.package_modules import shape
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    python = "curio.builtin/python-computation"
    nodes = [{"id": name, "type": python,
              "content": A_RUN.format(first=FIRST, later=LATER, value=value, name=name, ice=ice)}
             for name, value, ice in (("a", 1, "thin"), ("b", 2, "thick"), ("c", 6, "thin"))]
    nodes += [{"id": "gathered", "type": gathers, "content": ""}]
    for name, values in (
        ("ensemble-map", {"group_by": "ice", "group": "thin", "time": LATER, "measure": "share", "limit": "12"}),
        ("ensemble-over-time", {"group_by": "ice", "limit": limit, "intervals": [2], "unit": "mm"}),
    ):
        nodes.append({"id": name, "type": f"curio.ensembles/{name}", "metadata": {"widgets": _widgets(name, **values)},
                      "content": (PACKAGE / _template(name)["source"]).read_text(encoding="utf-8")})
    nodes += [
        {"id": "of the map", "type": python, "content": (
            "made = input_0['rain']\nreturn {'cells': made.read().ravel().tolist(), 'says': list(made.descriptions)}")},
        {"id": "of the tables", "type": python, "content": (
            "return {name: [len(table), table['time'].dtype.kind] for name, table in input_0.items()}")},
        {"id": "groups", "type": python, "content": "return [!! input_0:groups !!]"},
    ]
    wires = [("a", "gathered", "in"), ("b", "gathered", "in_1"), ("c", "gathered", "in_2"), ("gathered", "ensemble-map", "in"),
             ("gathered", "ensemble-over-time", "in"), ("ensemble-map", "of the map", "in"),
             ("ensemble-over-time", "of the tables", "in"), ("ensemble-over-time", "groups", "in")]
    spec = {"dataflow": {"nodes": nodes, "edges": [
        {"id": f"e{index}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": handle}
        for index, (source, target, handle) in enumerate(wires)]}}
    roster = {node["type"]: {"executable": node["type"] != gathers, "engine": "python", "hasWidgets": True} for node in nodes}

    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
    release_connection()
    init_db()
    try:
        for name in ("curio.builtin@1", "curio.ensembles@1"):
            install_package_from_directory("guest", REPO / "packages" / name)
        _worker_init()

        def exec_fn(endpoint, payload):
            assert endpoint == "/exec"
            return execute_code(
                payload["code"], payload["file_path"], payload["nodeType"], payload["dataType"], save_dataset=False,
                package_modules=shape(payload.get("package_modules")), input_slots=payload.get("input_slots"))

        def output_of(node):
            report = runner.run_through_node("guest", "p-ensembles", spec, node, exec_fn=exec_fn, templates=roster)
            assert report["ok"] is True, report["nodes"]
            return load_from_duckdb(report["nodes"][node]["output"]["path"])

        # At the later time a has 2, b 4 and c 12: of the thin ice, one run of two reaches 12.
        assert output_of("of the map") == {
            "cells": [50.0] * 4 + [2.0] * 4,
            "says": ["rain: share that reaches 12, ice: thin, 2001-01-01 03:00", "runs counted"]}
        assert output_of("of the tables") == {"runs": [6, "M"], "groups": [6, "M"], "intervals": [8, "M"]}
        groups = output_of("groups")
        assert groups["group"].tolist() == ["thin", "thin", "thick", "thick", "All", "All"]
        assert groups["value"].tolist() == [3.5, 7, 2, 4, 3, 6]
        assert [None if pd.isna(count) else count for count in groups["runs_reached"]] == reached
        assert groups["time"].iloc[1] == pd.Timestamp("2001-01-01 03:00")
    finally:
        release_connection()

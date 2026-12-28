"""Statistics over the runs of a simulation: for each cell of their grid over a
group of runs (:func:`ensemble_map`), and for an area by run, by group and by
interval (:func:`ensemble_over_time`).

**The runs** are rasters whose bands say what they hold in their tags: ``run``,
the run's name or number, and ``time``, such as ``2001-01-01T03:00:00+05:30``, on
the clock the data is to be read by. They come in one of three forms:

- a raster, of any number of runs and times;
- a dict of rasters, one for each variable;
- a list of runs, each a raster or a dict of rasters, as a Simple View gathers
  them. A run's dict may also hold ``about``, a row about the run (a dict, or a
  table of one row), whose ``run`` then names it. A run with that row and no
  raster yet, such as one that has not begun, is left out.

**All they know of the data comes with it.** The file gives the scale of its
numbers, its value for a gap, its grid and its coordinate system. A variable's
name, its unit, its lowest value and where its intervals part are settings, or
come in a table of the variables, with the columns ``variable``, ``unit``,
``lowest`` and ``intervals``: one a node is given, or one a run's dict holds
under ``variables``.

**The rules both follow:**

1. A cell with no value is left out of everything: of the mean, the quantile,
   the maximum and the spread, and of both sides of a share. Where nothing is
   left to count, the result has no value, and never 0.
2. An area counts the cells whose center lies in it, and for a point the cell
   that holds it. With no area, or a layer with no shape, the whole grid counts.
3. To reach a limit is to be equal to it or above it. A condition leaves a run
   out, in a cell and at a time, when its other variable does not reach the
   condition's limit there or has no value.
4. A quantile is interpolated in a straight line between the two nearest values.
5. A group over an area pools every cell of every run.
6. The spread is the root of the mean squared distance to the measure chosen,
   divided by the number of values. Around the mean it is the standard deviation.
7. A share has no spread.
8. An interval holds its lower end and not its upper one. The first has no lower
   end and the last no upper end, so a group's shares at one time add up to 100.
9. Values are compared in the variable's unit, the file's scale applied, and as
   finely as the file holds them: a 0.6 stored as 1,200 steps reaches 0.6.
10. What cannot be done is said in words that name what there is.

The method is that of a paper the package's README cites, which also says where
this differs from the paper's own code.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from rasterio.windows import Window

#: What node code calls.
__all__ = ["ensemble_map", "ensemble_over_time"]

MEASURES = ("mean", "quantile", "maximum", "share")
#: What all the runs together are called, after the groups.
ALL = "All"
#: The most values a map reads at once: 160 MB of them.
VALUES_AT_ONCE = 20_000_000


class EnsembleError(ValueError):
    """What cannot be done with the runs, in words that name what there is."""


# ---------------------------------------------------------------------------
# Words and settings
# ---------------------------------------------------------------------------

def _listed(names, most: int = 12) -> str:
    names = [str(name) for name in names]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _missing(value) -> bool:
    return bool(pd.api.types.is_scalar(value) and (pd.isna(value) or value == ""))


def _cell(setting):
    """A setting, or the one cell of a table's column that holds it, as a node of settings hands it on."""
    alone = isinstance(setting, pd.Series) and len(setting) == 1 and not isinstance(setting.index[0], str)
    return setting.iloc[0] if alone else setting


def _text(value) -> str:
    """The name of a run or a group as text: ``7`` for 7, 7.0 and ``"7"``."""
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        value = int(value)
    return str(value).strip()


def _kind(value) -> str:
    """What *value* is, with its article: ``a DataFrame``, ``an int``."""
    name = type(value).__name__
    return f"{'an' if name[0].lower() in 'aeiou' else 'a'} {name}"


def _number(value, name: str) -> float | None:
    value = _cell(value)
    if _missing(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise EnsembleError(f"{name} is a number, such as 10, and not {value!r}.") from None


def _rows(given, what: str) -> pd.DataFrame:
    """A table, or a row given as a dict, as a table."""
    if isinstance(given, (dict, pd.Series)):
        return pd.DataFrame([dict(given)])
    if isinstance(given, (pd.DataFrame, list)):
        return pd.DataFrame(given).reset_index(drop=True)
    raise EnsembleError(f"{what} is a table, or one row of it as a dict, and not {_kind(given)}.")


# ---------------------------------------------------------------------------
# The runs
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Band:
    """One band of a raster: one run at one time."""

    raster: object
    index: int
    run: str
    #: The instant, in GMT when the tag gives its distance from it. None for a band of no time.
    time: pd.Timestamp | None
    #: The same on the tag's own clock.
    clock: pd.Timestamp | None
    scale: float
    offset: float
    dtype: str

    def held(self, number: float) -> float:
        """*number*, in the variable's unit, as finely as the band holds it: what
        the stored number that stands for it reads as, if there is one."""
        stored = (number - self.offset) / self.scale
        if np.dtype(self.dtype).kind == "f":
            step = float(np.dtype(self.dtype).type(stored))
        else:
            step = round(stored)
            if not np.isclose(stored, step, rtol=1e-12, atol=1e-6):
                return number
        return step * self.scale + self.offset


@dataclass(frozen=True)
class _Runs:
    """The runs a node was given, whatever form they came in."""

    #: The bands of each variable. The one of rasters that came in no dict has no name: None.
    bands: dict
    #: The runs' own rows, by the run's name; None when they brought none.
    about: pd.DataFrame | None
    #: The table of the variables they brought.
    variables: pd.DataFrame | None

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(band.run for bands in self.bands.values() for band in bands))

    @property
    def timed(self) -> list[_Band]:
        return [band for bands in self.bands.values() for band in bands if band.time is not None]


def _is_raster(value) -> bool:
    return isinstance(value, rasterio.io.DatasetReader)


def _is_run(value) -> bool:
    return _is_raster(value) or (isinstance(value, dict) and any(map(_is_raster, value.values())))


def _waits(value) -> bool:
    """Whether *value* is a run with a row about it and no raster yet, such as one that has not begun."""
    return isinstance(value, dict) and value.get("about") is not None and all(
        held is None for name, held in value.items() if name not in ("about", "variables"))


def _was_taken_out(raster) -> bool:
    """Whether *raster* was taken out of a dict: Curio then keeps its key as its name."""
    held = getattr(raster, "metadata", None)
    return isinstance(held, dict) and bool(held.get("name"))


def _parts(given, what: str) -> list:
    """The runs given, each a raster or a dict of rasters, but those that have no raster yet."""
    if _is_run(given):
        return [given]
    if _waits(given):
        given = [given]
    if isinstance(given, dict):
        raise EnsembleError(f"{what} came as a dict with no raster in it. Its keys: {_listed(given)}.")
    if not isinstance(given, (list, tuple)) or not given:
        came = "nothing" if given is None else "an empty list" if isinstance(given, (list, tuple)) else _kind(given)
        raise EnsembleError(f"{what} are a raster, a dict of rasters by variable, or a list of runs, and {came} came.")
    alone = [part for part in given if _is_raster(part)]
    other = [(at, part) for at, part in enumerate(given, start=1) if not _is_run(part) and not _waits(part)]
    if isinstance(given, list) and alone and (other or any(map(_was_taken_out, alone))):
        raise EnsembleError(
            f"{what} came as one flat list of {len(given)} parts, and not as a list of runs: each run was taken apart, "
            "and which parts belong together is lost. A Data Pool of several runs hands them on like that. Gather the "
            "runs with a Simple View in its place, which hands each one on whole."
        )
    if other:
        at, part = other[0]
        raise EnsembleError(
            f"{what} came as a list, and part {at} of it is {_kind(part)}, which holds no run: each part is a raster or "
            "a dict of rasters by variable."
        )
    begun = [part for part in given if _is_run(part)]
    if not begun:
        raise EnsembleError(f"{what} have no raster yet: what came is a row about each and nothing else.")
    if alone and len(alone) < len(begun):
        raise EnsembleError(
            f"{what} came in two forms, some as one raster and some as a dict of rasters by variable. Give all of them "
            "the same way."
        )
    return begun


def _stamp(text, what: str) -> pd.Timestamp | None:
    """A time as the data or a person writes it."""
    if _missing(text):
        return None
    try:
        return pd.Timestamp(datetime.fromisoformat(text) if isinstance(text, str) else text)
    except (TypeError, ValueError):
        raise EnsembleError(
            f"{what} is {text!r}, which is no date and time. Write it as 2001-01-01T03:00:00+05:30, or without the "
            "distance from GMT."
        ) from None


def _bands_of(raster, run, what: str) -> list[_Band]:
    """The bands of *raster*, all of *run* when it is named, else each of the run its tag names."""
    scales, offsets, dtypes, bands = raster.scales, raster.offsets, raster.dtypes, []
    for at, index in enumerate(raster.indexes):
        tags = raster.tags(index)
        name = tags.get("run") if _missing(run) else run
        if _missing(name):
            raise EnsembleError(
                f"Band {index} of {what} does not say which run it holds. Tag each band with its run, or give each run "
                "a row under about, with its name in run."
            )
        stamp = _stamp(tags.get("time"), f"The time of band {index} of run {_text(name)}")
        zoned = stamp is not None and stamp.tzinfo is not None
        bands.append(_Band(
            raster, index, _text(name), stamp.tz_convert("UTC") if zoned else stamp,
            stamp.tz_localize(None) if zoned else stamp, scales[at], offsets[at], dtypes[at],
        ))
    return bands


def _runs_of(given, what: str) -> _Runs:
    """The runs, read alike whatever form they came in."""
    by_variable, abouts, tables = {}, [], []
    for part in _parts(given, what):
        held = part if isinstance(part, dict) else {None: part}
        about = None if held.get("about") is None else _rows(held["about"], "What a run's dict holds under about")
        run = about["run"].iloc[0] if about is not None and "run" in about and len(about) == 1 else None
        own = []
        for name, raster in held.items():
            if _is_raster(raster):
                own += (found := _bands_of(raster, run, "the runs" if name is None else str(name)))
                by_variable.setdefault(name, []).extend(found)
        if about is not None:
            if _missing(run) and len(about) == 1:
                names = list(dict.fromkeys(band.run for band in own))
                if len(names) > 1:
                    raise EnsembleError(
                        f"The row about a run has no run, and its rasters hold {_listed(names)}. Name the run in run."
                    )
                about = about.assign(run=names)
            abouts.append(about)
        if held.get("variables") is not None:
            tables.append(_rows(held["variables"], "The table of the variables"))
    for name, bands in by_variable.items():
        of = "" if name is None else f" of {name}"
        _on_one_grid(bands[0], bands, f"These runs{of} are")
        seen = set()
        for band in bands:
            if (band.run, band.time) in seen:
                when = "" if band.clock is None else f" at {_at(band.clock)}"
                raise EnsembleError(f"Two bands{of} hold run {band.run}{when}. Give each run a name of its own.")
            seen.add((band.run, band.time))
    about = _by_run(pd.concat(abouts, ignore_index=True)) if abouts else None
    found = _Runs(by_variable, about, pd.concat(tables, ignore_index=True) if tables else None)
    if len({band.time.tzinfo is None for band in found.timed}) > 1:
        raise EnsembleError(
            "Some bands give their time with its distance from GMT and some without it. Write all of them the same way."
        )
    return found


def _grid_words(raster) -> str:
    code = raster.crs.to_string() if raster.crs else ""
    known = code if len(code) < 40 else "a coordinate system of its own"
    where = f"in {known}" if code else "with no coordinate system"
    across, down = map(abs, raster.res)
    left, top = raster.transform.c, raster.transform.f
    return f"{raster.width} by {raster.height} cells of {across:g} by {down:g} from ({left:.10g}, {top:.10g}) {where}"


def _same_grid(one, other) -> bool:
    if (one.width, one.height) != (other.width, other.height) or one.crs != other.crs:
        return False
    corners = [(0, 0), (one.width, 0), (0, one.height)]
    apart = np.subtract(*([raster.transform * corner for corner in corners] for raster in (one, other)))
    # Two files of one grid can round its corners apart: by less than a hundredth of a cell.
    return bool(np.abs(apart).max() <= min(map(abs, one.res)) / 100)


def _on_one_grid(first: _Band, bands: list[_Band], what: str) -> None:
    rasters = {id(band.raster): band.raster for band in bands}
    apart = {at for at, raster in rasters.items() if not _same_grid(first.raster, raster)}
    if apart:
        others = [band for band in bands if id(band.raster) in apart]
        raise EnsembleError(
            f"{what} on another grid than run {first.run}: {_listed(dict.fromkeys(band.run for band in others))}. Run "
            f"{first.run} has {_grid_words(first.raster)}; run {others[0].run} has {_grid_words(others[0].raster)}. "
            "Put them on one grid first."
        )


# ---------------------------------------------------------------------------
# The table of the runs, and their groups
# ---------------------------------------------------------------------------

def _by_run(rows: pd.DataFrame) -> pd.DataFrame:
    """A table of runs, by the text of each one's name."""
    if "run" not in rows:
        raise EnsembleError(
            f"The table of the runs has no column run, which names each run. Its columns: {_listed(rows.columns)}."
            + (" It is a layer of shapes. If it is the area, this node's code gives it as area, and leaves table out."
               if isinstance(rows, gpd.GeoDataFrame) else "")
        )
    rows = rows.set_axis([_text(run) for run in rows["run"]], axis=0)
    if rows.index.has_duplicates:
        twice = rows.index[rows.index.duplicated()][0]
        raise EnsembleError(f"The table of the runs names run {twice} twice. Give each run a name of its own.")
    return rows


def _table_of(table, runs: _Runs) -> pd.DataFrame:
    """A row for each run that counts: those of *table* that the rasters hold, in
    its order, with what the runs' own rows add; with no table, every run."""
    names = runs.names
    if table is None:
        if runs.about is not None:
            return runs.about
        numbers = all(name.isdecimal() for name in names)
        return _by_run(pd.DataFrame({"run": [int(name) for name in names] if numbers else names}))
    if not isinstance(table, pd.DataFrame):
        raise EnsembleError(f"The table of the runs is a table with a column run, and not {_kind(table)}.")
    rows = _by_run(table)
    kept = rows[rows.index.isin(names)]
    if kept.empty:
        raise EnsembleError(
            f"The table of the runs has none of the runs of the rasters. It has {_listed(rows.index) or 'no run'}; the "
            f"rasters have {_listed(names)}."
        )
    if runs.about is not None:
        kept = kept.join(runs.about[[column for column in runs.about if column not in kept]])
    return kept


def _groups(table: pd.DataFrame, group_by) -> dict[str, list[str]]:
    """The runs of each group, in the order in which the table first names it."""
    if _missing(group_by):
        return {}
    if group_by not in table:
        columns = [column for column in table if column != "run"]
        raise EnsembleError(f"The table of the runs has no column {group_by}. " + (
            f"It has {_listed(columns)}." if columns else
            "It says nothing of the runs but their names: give a table with a column for each thing they differ in, or "
            "each run a row under about."
        ))
    groups = {}
    for run, value in table[group_by].items():
        if not _missing(value):
            groups.setdefault(_text(value), []).append(run)
    if ALL in groups:
        raise EnsembleError(
            f"{group_by} has a group named {ALL}, which is what the runs of every group together are called. Give it "
            "another name."
        )
    return groups


def _group(table: pd.DataFrame, group_by, group) -> list[str]:
    """The runs of one group, or every run when none is asked for."""
    if _missing(group_by):
        if not _missing(group):
            raise EnsembleError(
                f"Which column has the group {group}? Name it in group_by, one of {_listed(table.columns)}.")
        return list(table.index)
    groups = _groups(table, group_by)
    if _missing(group) or _text(group) not in groups:
        asked = f"Which group of {group_by}?" if _missing(group) else f"{group_by} has no group {group}."
        raise EnsembleError(f"{asked} It has {_listed(groups)}.")
    return groups[_text(group)]


# ---------------------------------------------------------------------------
# Times
# ---------------------------------------------------------------------------

def _at(clock: pd.Timestamp) -> str:
    return f"{clock:%Y-%m-%d %H:%M}"


def _written(instant: pd.Timestamp | None, clock: pd.Timestamp | None) -> str | None:
    """A time in full, with its distance from GMT when it has one: a clock put back shows an hour twice."""
    if instant is None or instant.tzinfo is None:
        return None if clock is None else str(clock)
    return clock.tz_localize(timezone(clock - instant.tz_localize(None))).isoformat(sep=" ")


def _clocks(bands: list[_Band]) -> dict:
    """What the bands' own clock says at each of their times, in order."""
    clocks = {}
    for band in bands:
        clocks.setdefault(band.time, band.clock)
    return clocks if None in clocks else dict(sorted(clocks.items()))


def _instant(time, bands: list[_Band]) -> pd.Timestamp:
    """The one of the bands' times that *time* names, or their only one."""
    clocks = _clocks(bands)
    written = [_at(clock) for clock in clocks.values()]
    span = _listed(written) if len(written) <= 12 else f"{len(written)}, from {written[0]} to {written[-1]}"
    there = f"They have {span}."
    asked = _stamp(time, "The time asked for")
    if asked is None:
        if len(clocks) > 1:
            raise EnsembleError(f"Which of the runs' times? {there}")
        return next(iter(clocks))
    if asked.tzinfo is not None and bands[0].time.tzinfo is not None:
        found = [instant for instant in clocks if instant == asked]
    else:
        found = [instant for instant, clock in clocks.items() if clock == asked.tz_localize(None)]
    if not found:
        raise EnsembleError(f"No run has a band at {_at(asked)}. {there}")
    return found[0]


# ---------------------------------------------------------------------------
# The area
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Cells:
    """The cells that count: a window of the grid, and which of its cells."""

    window: Window
    mask: np.ndarray

    def pieces(self, depth: int):
        """The window in rows of cells few enough to read *depth* bands of them at once."""
        most = max(1, VALUES_AT_ONCE // max(1, depth * self.window.width))
        for top in range(0, self.window.height, most):
            mask = self.mask[top:top + most]
            yield _Cells(Window(self.window.col_off, self.window.row_off + top, self.window.width, len(mask)), mask)


def _cells_of(area, raster) -> _Cells:
    """The cells of *raster* whose center lies in a polygon of *area*, and those that hold its points."""
    whole = _Cells(Window(0, 0, raster.width, raster.height), np.ones(raster.shape, bool))
    if area is None or (isinstance(area, pd.DataFrame) and area.empty):
        return whole
    if not isinstance(area, gpd.GeoDataFrame):
        came = f"a dict of {_listed(area)} came: pick one of them" if isinstance(area, dict) else f"{_kind(area)} came"
        raise EnsembleError(f"The area is a layer of polygons or points, and {came}.")
    shapes = area.geometry[~(area.geometry.isna() | area.geometry.is_empty)]
    if shapes.empty:
        return whole
    points = shapes.geom_type.isin(["Point", "MultiPoint"])
    if not (points | shapes.geom_type.isin(["Polygon", "MultiPolygon"])).all():
        kinds = _listed(sorted(set(shapes.geom_type)))
        raise EnsembleError(f"The area is a layer of polygons or points, and this one holds {kinds}.")
    if shapes.crs is None:
        raise EnsembleError("The area has no coordinate system, so it cannot be laid on the grid of the runs.")
    if raster.crs is None:
        raise EnsembleError("The grid of the runs has no coordinate system, so no area can be laid on it.")
    mask = np.zeros(raster.width * raster.height, bool)
    if not points.all():
        # The centers go into the area's coordinate system, where its edges are straight, as they were drawn.
        across, down = rasterio.transform.xy(raster.transform, *map(np.ravel, np.indices(raster.shape)))
        centers = gpd.points_from_xy(across, down, crs=raster.crs).to_crs(shapes.crs)
        mask[shapely.STRtree(centers).query(shapes[~points].to_numpy(), predicate="intersects")[1]] = True
    mask = mask.reshape(raster.shape)
    for point in shapes[points].to_crs(raster.crs).explode():
        column, row = ~raster.transform * (point.x, point.y)
        if not (0 <= row <= raster.height and 0 <= column <= raster.width):
            raise EnsembleError(
                f"The point at ({point.x:.10g}, {point.y:.10g}) lies outside the grid of the runs, which has "
                f"{_grid_words(raster)}."
            )
        mask[min(int(row), raster.height - 1), min(int(column), raster.width - 1)] = True
    if not mask.any():
        raise EnsembleError(
            f"The area holds the center of no cell. The grid of the runs has {_grid_words(raster)}. Take a larger area "
            "on it, or a point, which stands for the cell that holds it."
        )
    rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    window = Window(int(columns[0]), int(rows[0]), int(columns[-1] - columns[0] + 1), int(rows[-1] - rows[0] + 1))
    return _Cells(window, mask[window.toslices()])


# ---------------------------------------------------------------------------
# Values, and what is measured of them
# ---------------------------------------------------------------------------

def _values(bands: list[_Band], cells: _Cells) -> np.ndarray:
    """The values of *bands* in the variable's unit, ``[band, cell]``, NaN where there is none."""
    out = np.full((len(bands), int(cells.mask.sum())), np.nan)
    places = {}
    for at, band in enumerate(bands):
        places.setdefault(id(band.raster), []).append(at)
    for held in places.values():
        own = [bands[at] for at in held]
        stored = own[0].raster.read([band.index for band in own], window=cells.window, masked=True)
        values = np.ma.filled(stored.astype("float64"), np.nan)[:, cells.mask]
        out[held] = values * np.array([[band.scale] for band in own]) + np.array([[band.offset] for band in own])
    out[~np.isfinite(out)] = np.nan
    return out


def _reached(values: np.ndarray, bands: list[_Band], limit: float) -> np.ndarray:
    """Where the values, ``[band, cell]``, are equal to *limit* or above it."""
    return values >= np.array([band.held(limit) for band in bands]).reshape(-1, 1)


@dataclass(frozen=True)
class _Measure:
    """What is measured of a set of values."""

    name: str
    quantile: float | None

    def of(self, values: np.ndarray, reached: np.ndarray | None):
        """For each row of *values*: the measure, the spread around it, and how many values it stands on."""
        held = ~np.isnan(values)
        count = held.sum(axis=1)
        some = count > 0
        measure, spread = np.full((2, len(values)), np.nan)
        rows = values[some]
        if not some.any():
            return measure, spread, count
        if self.name == "share":
            measure[some] = 100 * reached[some].sum(axis=1) / count[some]
            return measure, spread, count
        if self.name == "mean":
            measure[some] = np.nanmean(rows, axis=1)
        elif self.name == "maximum":
            measure[some] = np.nanmax(rows, axis=1)
        else:
            # Where no value is missing, np.quantile gives the same and is far faster.
            full, found = held[some].all(axis=1), np.empty(len(rows))
            for own, quantile in ((full, np.quantile), (~full, np.nanquantile)):
                if own.any():
                    found[own] = quantile(rows[own], self.quantile / 100, axis=1)
            measure[some] = found
        spread[some] = np.sqrt(np.nanmean((rows - measure[some, None]) ** 2, axis=1))
        return measure, spread, count

    def words(self, limit: float | None, unit: str) -> str:
        if self.name == "share":
            return f"share that reaches {limit:g} {unit}".strip()
        return f"{self.quantile:g}% quantile" if self.name == "quantile" else self.name


def _measure(measure, quantile) -> _Measure:
    if measure not in MEASURES:
        raise EnsembleError(f"There is no measure {measure!r}. The measures are {_listed(MEASURES)}.")
    share = _number(quantile, "quantile")
    if measure == "quantile" and (share is None or not 0 <= share <= 100):
        raise EnsembleError(f"A quantile goes from 0 to 100, such as 90, and {quantile!r} was asked for.")
    return _Measure(measure, share)


@dataclass(frozen=True)
class _Variable:
    """One variable: its bands, and what the settings and the table of the variables say of it."""

    bands: list
    name: str
    unit: str
    limit: float | None
    lowest: float | None
    intervals: list


def _said(setting, name: str, in_the_table=None):
    """What a setting says of the variable *name*, else what the table says of
    it. A setting is of the one variable there is, or a dict by variable."""
    own = setting.get(name) if isinstance(setting, (dict, pd.Series)) else setting
    if _missing(own) or (isinstance(own, (list, tuple)) and not own):
        own = in_the_table
    return None if _missing(own) else own


def _variables(runs: _Runs, how: _Measure, *, variable, variables, unit, limit, lowest=None, intervals=None) -> dict:
    """Each variable, by its key among the runs, with what the settings and the table say of it."""
    table = runs.variables if variables is None else _rows(variables, "The table of the variables")
    if table is not None and "variable" not in table:
        raise EnsembleError(
            f"The table of the variables has no column variable, which names each one. Its columns: {_listed(table)}."
        )
    variable, unit, limit, lowest, intervals = map(_cell, (variable, unit, limit, lowest, intervals))
    names = {key: str(_said(variable, "") or "") if key is None else str(key) for key in runs.bands}
    for what, setting in (("unit", unit), ("limit", limit), ("lowest", lowest), ("intervals", intervals)):
        by_name = list(setting.keys()) if isinstance(setting, (dict, pd.Series)) else []
        unknown = [name for name in by_name if name not in names.values()]
        # A dict may be of more variables than these runs hold, as long as each of theirs is in it.
        if unknown and not set(names.values()) <= set(by_name):
            held = _listed(name for name in names.values() if name) or "one with no name: name it in variable"
            raise EnsembleError(f"{what} is given for {_listed(unknown)}, and the runs hold {held}.")
    found = {}
    for key, bands in runs.bands.items():
        name = names[key]
        rows = [] if table is None else table[table["variable"] == name].to_dict("records")
        if key is None and variables is not None and not rows:
            asked = f"The table of the variables has no row for {name}." if name else (
                "Which of the variables do the runs hold? Name it in variable.")
            raise EnsembleError(f"{asked} The table has {_listed(table['variable'])}.")
        row = rows[0] if rows else {}
        most = _number(_said(limit, name), "limit")
        if most is None and how.name == "share":
            raise EnsembleError(
                f"A share{f' of {name}' if name else ''} needs a limit: the share that reaches what? Give limit a "
                "number in the variable's unit, or a dict of them by variable."
            )
        ends = _said(intervals, name, row.get("intervals"))
        found[key] = _Variable(
            bands, name, unit=str(_said(unit, name, row.get("unit")) or ""), limit=most,
            lowest=_number(_said(lowest, name, row.get("lowest")), "lowest"),
            intervals=[] if ends is None else sorted({_number(end, "Each end of an interval") for end in ends}),
        )
    return found


# ---------------------------------------------------------------------------
# What the two nodes do
# ---------------------------------------------------------------------------

def ensemble_map(runs, table=None, area=None, condition=None, *, group_by=None, group=None, time=None, measure="mean",
                 quantile=50, limit=None, spread=False, condition_limit=None, variable=None, unit=None, variables=None,
                 output_file=None):
    """For each cell of the grid at one time, a measure over a group of runs:
    their mean, a quantile, their maximum, or the share of them that reaches a
    limit.

    *runs* are the runs: a raster whose bands are tagged ``run`` and ``time``, a
    dict of such rasters by variable, or a list of runs, as a Simple View
    gathers them. *table* has a row for each run that counts, its name in
    ``run``, and a column for each thing the runs differ in; without it, the
    runs' own ``about`` rows are the table. *area* is a layer of polygons or
    points, in any coordinate system, and a cell outside it gets no value.
    *condition* are the runs of another variable, on the same grid: a run counts
    in the cells where that variable reaches *condition_limit* at that time.

    *group_by* names a column of the table and *group* one of its values;
    without them every run counts. *time* is one of the times the bands name,
    and is not needed when they name one or none. *measure* is ``mean``,
    ``quantile`` (with *quantile* from 0 to 100), ``maximum`` or ``share`` (with
    *limit*, a number in the variable's unit, or a dict of them by variable).
    With *spread*, the raster gives how far the runs lie from that measure, the
    root of the mean squared distance to it, in its place; a share has none.
    *variable* and *unit* say what the values are, or *variables*, a table with
    ``variable`` and ``unit``, does. *output_file* is ``curio_output_file``.

    Returns a raster of two bands on the runs' grid: the measure, in the
    variable's unit or in % for a share, and how many runs it stands on. A cell
    where no run is left to count has no value. A dict of rasters by variable
    gives a dict of rasters under the same keys.
    """
    if output_file is None:
        raise EnsembleError("ensemble_map writes the raster it returns: give it output_file=curio_output_file.")
    group_by, group, time, measure, spread = map(_cell, (group_by, group, time, measure, spread))
    given, how = _runs_of(runs, "The runs"), _measure(measure, quantile)
    counted = _group(_table_of(table, given), group_by, group)
    known = _variables(given, how, variable=variable, variables=variables, limit=limit, unit=unit)
    instant = _instant(time, given.timed) if given.timed else None
    least = _number(condition_limit, "condition_limit")
    others, around = _condition(condition, least), bool(spread) and how.name != "share"
    made = {}
    for at, (key, one) in enumerate(known.items(), start=1):
        by_run = {band.run: band for band in one.bands if band.time is None or band.time == instant}
        bands, like = [by_run[run] for run in counted if run in by_run], one.bands[0].raster
        if others:
            _on_one_grid(one.bands[0], list(others.values()), "The condition's runs are")
            left_out = [band.run for band in bands if (band.run, band.time) not in others]
            if bands and len(left_out) == len(bands):
                when = "" if instant is None else " at this time"
                raise EnsembleError(f"The condition has none of these runs{when}: {_listed(left_out)}.")
            bands = [band for band in bands if (band.run, band.time) in others]
        words = [f"{'spread around the ' if around else ''}{how.words(one.limit, one.unit)}"]
        if others:
            words.append(f"of the runs whose condition reaches {least:g}")
        if not _missing(group_by):
            words.append(f"{group_by}: {group}")
        if one.bands[0].time is not None:
            words.append(_at(_clocks(given.timed)[instant]))
        own = [others[band.run, band.time] for band in bands] if others else None
        made_of = _mapped(one, bands, own, _cells_of(area, like), how, around, least)
        path = output_file("ensemble-map.tif" if key is None else f"ensemble-map-{at}.tif")
        with rasterio.open(
            path, "w", driver="GTiff", width=like.width, height=like.height, count=2, dtype="float64", crs=like.crs,
            transform=like.transform, nodata=float("nan"), compress="deflate",
        ) as target:
            target.write(made_of)
            target.descriptions = (f"{one.name}: {', '.join(words)}" if one.name else ", ".join(words), "runs counted")
            target.units = ("%" if how.name == "share" else one.unit, "runs")
        made[key] = rasterio.open(path)
    return made[None] if None in made else made


def _mapped(one: _Variable, bands: list, others: list | None, cells: _Cells, how: _Measure, around: bool, least):
    """The two bands of a map: the measure of *bands*, or the spread *around* it, and how many runs it stands on."""
    like = one.bands[0].raster
    out = np.full((2, like.height, like.width), np.nan)
    for piece in cells.pieces(len(bands)):
        values = _values(bands, piece)
        if others is not None:
            values[~_reached(_values(others, piece), others, least)] = np.nan
        reached = _reached(values, bands, one.limit).T if how.name == "share" else None
        measure, spread, count = how.of(values.T, reached)
        rows, columns = piece.window.toslices()
        out[0, rows, columns][piece.mask] = spread if around else measure
        out[1, rows, columns][piece.mask] = count
    return out


def _condition(condition, least: float | None) -> dict:
    """The condition's bands, by their run and time."""
    if condition is None:
        if least is not None:
            raise EnsembleError(
                "condition_limit needs a condition: the runs of the other variable, in the form of the runs.")
        return {}
    if least is None:
        raise EnsembleError(
            "A condition needs its limit: give condition_limit a number in the unit of the other variable.")
    held = _runs_of(condition, "The runs of the condition").bands
    if len(held) > 1:
        raise EnsembleError(f"The condition is the runs of one variable, and {_listed(held)} came. Give one of them.")
    return {(band.run, band.time): band for band in next(iter(held.values()))}


def ensemble_over_time(runs, table=None, area=None, *, group_by=None, measure="mean", quantile=50, limit=None,
                       variable=None, unit=None, intervals=None, lowest=None, variables=None):
    """For an area at each time, a measure over its cells: by run, by group of
    runs, and as the share of the cells in each interval of values.

    *runs*, *table* and *area* are those of ``ensemble_map``. *group_by* names a
    column of the table, whose values are the groups; without it the runs are
    one group, ``All``. *measure* is ``mean``, ``quantile`` (with *quantile*
    from 0 to 100), ``maximum`` or ``share``, the share of the cells that reach
    *limit*. *intervals* are the numbers that part one interval from the next,
    and *lowest* is what the variable cannot go under, so that a band stops
    there. Each of these, and *unit*, is a setting of the one variable there is,
    named by *variable*, or a dict by variable, or comes in *variables*, a table
    with ``variable``, ``unit``, ``lowest`` and ``intervals``.

    Returns a dict of three tables. ``runs`` has a row for each run and time:
    ``run``, ``group``, ``about`` (the run's row of the table in words),
    ``time`` on the clock of the bands, ``hour`` since the first time,
    ``value``, ``spread``, ``cells`` counted, and ``reached``, whether any cell
    reaches the limit. ``groups`` has a row for each group and time, and for all
    the runs together as ``All``: ``value``, ``spread``, ``low`` and ``high``
    (the value less and plus twice the spread), ``runs`` and ``cells`` counted,
    and ``runs_reached``. ``intervals`` has a row for each group, time and
    interval, with the ``share`` of the group's cells in it. All three also have
    ``variable``, ``measure`` and ``unit``, and an ``id`` that no other row of
    the table has.
    """
    group_by, measure = _cell(group_by), _cell(measure)
    given, how = _runs_of(runs, "The runs"), _measure(measure, quantile)
    rows = _table_of(table, given)
    groups = _groups(rows, group_by)
    known = _variables(given, how, variable=variable, variables=variables, limit=limit, unit=unit, lowest=lowest,
                       intervals=intervals)
    first = min((band.time for band in given.timed), default=None)
    parts = [_over_time(one, rows, groups, _cells_of(area, one.bands[0].raster), how, first) for one in known.values()]
    made = {name: pd.concat([part[name] for part in parts], ignore_index=True) for name in parts[0]}
    # The runs keep the names the table gives them, numbers as numbers, when all are of one kind.
    names = made["runs"]["run"].map(dict(zip(rows.index, rows["run"])))
    if len(set(map(type, names))) == 1:
        made["runs"]["run"] = names
    return made


def _over_time(one: _Variable, rows: pd.DataFrame, groups: dict, cells: _Cells, how: _Measure, first) -> dict:
    """The three tables of :func:`ensemble_over_time`, for one variable."""
    said = {"variable": one.name, "measure": how.words(one.limit, one.unit),
            "unit": "%" if how.name == "share" else one.unit}
    group_of = {run: group for group, members in groups.items() for run in members}
    about = {
        run: ", ".join(f"{column}: {_text(value)}" for column, value in row.items()
                       if column != "run" and not _missing(value))
        for run, row in rows.iterrows()
    }
    parts, ends = {**groups, ALL: list(rows.index)}, one.intervals
    of_runs, of_groups, of_intervals = [], [], []
    clocks = _clocks(one.bands)
    at_time = {instant: {} for instant in clocks}
    for band in one.bands:
        at_time[band.time][band.run] = band
    for instant, clock in clocks.items():
        hour = None if instant is None else (instant - first) / pd.Timedelta(hours=1)
        when = {"time": clock, "hour": hour, "at": _written(instant, clock)}
        bands = [at_time[instant][run] for run in rows.index if run in at_time[instant]]
        values = _values(bands, cells)
        reached = None if one.limit is None else _reached(values, bands, one.limit)
        found, around, count = how.of(values, reached)
        for at, band in enumerate(bands):
            of_runs.append({
                "run": band.run, "group": group_of.get(band.run) if groups else ALL, "about": about[band.run], **when,
                "value": found[at], "spread": around[at], "cells": count[at],
                "reached": bool(reached[at].any()) if reached is not None and count[at] else None,
            })
        within = _interval_of(values, bands, ends)
        for group, members in parts.items():
            own = np.isin([band.run for band in bands], members)
            pooled = None if reached is None else reached[own].reshape(1, -1)
            [value], [distance], [total] = how.of(values[own].reshape(1, -1), pooled)
            low = value - 2 * distance
            if one.lowest is not None and low < one.lowest:
                low = one.lowest
            of_groups.append({
                "group": group, **when, "value": value, "spread": distance, "low": low, "high": value + 2 * distance,
                "runs": np.count_nonzero(count[own]), "cells": total,
                "runs_reached": None if reached is None else np.count_nonzero(reached[own].any(axis=1)),
            })
            if ends and (group != ALL or not groups):
                held = np.bincount(within[own][~np.isnan(values[own])], minlength=len(ends) + 1)
                for number, start, end in zip(held, [None, *ends], [*ends, None]):
                    of_intervals.append({
                        "group": group, **when, "interval": _interval_words(start, end), "from": start, "to": end,
                        "share": 100 * number / total if total else None,
                    })
    # In the order of the table, and within a run or a group in that of the times.
    run_at = {run: at for at, run in enumerate(rows.index)}
    group_at = {group: at for at, group in enumerate(parts)}
    of_runs.sort(key=lambda row: run_at[row["run"]])
    of_groups.sort(key=lambda row: group_at[row["group"]])
    of_intervals.sort(key=lambda row: group_at[row["group"]])
    return {
        "runs": _framed(of_runs, "run group about time hour value spread cells reached", said, "run at"),
        "groups": _framed(of_groups, "group time hour value spread low high runs cells runs_reached", said, "group at"),
        "intervals": _framed(of_intervals, "group time hour interval from to share", said, "group at interval"),
    }


def _interval_words(start: float | None, end: float | None) -> str:
    if start is None:
        return f"under {end:g}"
    return f"{start:g} or more" if end is None else f"{start:g} to {end:g}"


def _interval_of(values: np.ndarray, bands: list[_Band], ends: list[float]) -> np.ndarray:
    """Which interval each value lies in, counted from 0."""
    out, alike = np.zeros(values.shape, int), {}
    for at, band in enumerate(bands):
        alike.setdefault(tuple(band.held(end) for end in ends), []).append(at)
    for held, places in alike.items():
        out[places] = np.digitize(values[places], held)
    return out


def _framed(rows: list[dict], columns: str, said: dict, named_by: str) -> pd.DataFrame:
    """The rows as a table, and what is *said* of all of them. Each column is of one kind, however many of its cells
    are empty. A row's ``id`` is the variable and what its fields *named_by* hold, which no other row has."""
    for row in rows:
        names = [said["variable"], *map(row.get, named_by.split())]
        row["id"] = ", ".join(str(name) for name in names if not _missing(name))
    kinds = {
        "time": "datetime64[us]", "reached": "boolean", "runs_reached": "Int64", "runs": "int64", "cells": "int64",
        **dict.fromkeys(("hour", "value", "spread", "low", "high", "from", "to", "share"), "float64"),
    }
    frame = pd.DataFrame(rows, columns=["id", *columns.split()])
    return frame.astype({column: kind for column, kind in kinds.items() if column in frame}).assign(**said)

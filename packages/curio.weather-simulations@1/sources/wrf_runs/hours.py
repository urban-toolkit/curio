"""The finished hours of a run as a raster for each variable, out of a file for each hour.

A file holds every variable of one hour, a band each, which its description
names, with its unit in a tag. Its map is that of web maps, whose rows and
columns run along the degrees, and a cell with no value is NaN. What comes out is
the other way round: a file for each variable, a band for each hour. It reads and
writes band by band, so a run can be long and its domain large.
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import Window

__all__: list[str] = []

#: The step that values are kept in, in their unit, and that of a variable whose values are small.
STEP, FINER = 0.01, {"upward_wind_500": 0.001}
#: How many steps a value can be, and the number that stands for no value.
MOST_STEPS, NO_VALUE = 32767, -32768
#: The bytes that GDAL keeps of what it reads and writes, where its own limit goes by the memory of the whole machine. An hour
#: with every variable fits in them, so it is unpacked once.
KEPT = 256_000_000


def by_variable(hours: dict[datetime, Path], run: str, clock: timezone, outline, output_file) -> dict[str, rasterio.DatasetReader]:
    """A raster for each variable of the files *hours*, with a band for each of them, tagged with the *run* and its time on
    *clock*. With an *outline*, west, south, east and north in degrees, it has the cells in it alone."""
    paths, made, steps = {}, {}, {}
    with rasterio.Env(GDAL_CACHEMAX=KEPT), contextlib.ExitStack() as files:
        for band, path in enumerate(hours.values(), start=1):
            # Opened as what it is to be: a file of another kind under this name could hand on what it points at.
            with rasterio.open(path, driver="GTiff") as hour:
                cells = _cells(hour, outline)
                for index, name in enumerate(hour.descriptions, start=1):
                    if name not in made:
                        paths[name] = output_file(f"{run}-{name}.tif")
                        made[name] = files.enter_context(rasterio.open(
                            paths[name], "w", driver="GTiff", dtype="int16", count=len(hours), width=cells.width, height=cells.height,
                            crs=hour.crs, transform=hour.window_transform(cells), nodata=NO_VALUE, compress="deflate", predictor=2,
                            interleave="band"))
                        made[name].units = [hour.tags(index).get("unit", "")] * len(hours)
                        for at, time in enumerate(hours, start=1):
                            made[name].update_tags(at, run=run, time=time.astimezone(clock).isoformat())
                        steps[name] = [STEP] * len(hours)
                    stored, steps[name][band - 1] = _stored(hour.read(index, window=cells), FINER.get(name, STEP))
                    made[name].write(stored, band)
        for name, raster in made.items():
            raster.scales = steps[name]
    return {name: rasterio.open(path) for name, path in paths.items()}


def _cells(hour: rasterio.DatasetReader, outline) -> Window:
    """The cells of *hour* whose middle lies in *outline*, or all of them without one."""
    if outline is None:
        return Window(0, 0, hour.width, hour.height)
    west, south, east, north = outline
    across, down = np.arange(hour.width), np.arange(hour.height)
    lon = np.array(transform(hour.crs, "EPSG:4326", *hour.xy(np.zeros_like(across), across))[0])
    lat = np.array(transform(hour.crs, "EPSG:4326", *hour.xy(down, np.zeros_like(down)))[1])
    # A box goes on past the line of 180 degrees, where the degrees of a map begin anew.
    columns, rows = np.flatnonzero((lon - west) % 360 <= east - west), np.flatnonzero((south <= lat) & (lat <= north))
    return Window(int(columns[0]), int(rows[0]), len(columns), len(rows))


def _stored(values: np.ndarray, step: float) -> tuple[np.ndarray, float]:
    """*values* as whole numbers of steps, and that step: *step*, or as many times ten as the largest of them asks for."""
    known = np.isfinite(values)
    while np.abs(values[known]).max(initial=0) > MOST_STEPS * step:
        step *= 10
    out = np.full(values.shape, NO_VALUE, "int16")
    out[known] = np.round(values[known] / step)
    return out, step

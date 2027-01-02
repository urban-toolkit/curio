"""Files as WRF writes them, a few cells and levels large, of an atmosphere whose values are known beforehand.

In each column the temperature, the winds and the humidity are straight lines in pressure, so that their values at a level
of pressure can be told without the code under test. The western column of cells is a mountain: its ground is at 800 hPa.

    model_output.py <folder> <a run's run.json>    writes every file that the model leaves for that run
"""
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import netCDF4
import numpy as np

KAPPA = 2 / 7
GROUND, MOUNTAIN, TOP = 101000.0, 80000.0, 5000.0


def temperature(p):
    """In K: 288 at 1,000 hPa, 0.09 less for each hPa up."""
    return 288.0 - 0.09 * (1000.0 - p / 100)


def humidity(p):
    """In %: 90 at 1,000 hPa, 0.08 less for each hPa up."""
    return 90.0 - 0.08 * (1000.0 - p / 100)


def wind(p):
    """East and north in m/s."""
    return 2.0 + 0.03 * (1000.0 - p / 100), -1.0 - 0.01 * (1000.0 - p / 100)


def rise(p):
    return 0.0004 * (1000.0 - p / 100)


def rain(hour, rows, columns):
    """What has fallen up to *hour*, in mm: more in the east, and nothing in the first hour."""
    return hour * np.linspace(0, 3, columns)[None, :] * np.ones((rows, 1))


def vapor(p):
    """The mixing ratio that gives :func:`humidity`, by Bolton's formula for saturated air."""
    t = temperature(p)
    saturated = 611.2 * np.exp(17.67 * (t - 273.15) / (t - 29.65))
    ratio = 0.622 * saturated / (p - saturated)
    return humidity(p) / 100 * ratio / (1 + ratio)


def write(path, *, time, hour, west, south, cell, rows, columns, levels=12, true_at=-22.0, missing=()):
    """One file of output. *west* and *south* are the corner of the domain in degrees, and *cell* is in m."""
    radius = 6_370_000.0
    step = cell / (radius * math.cos(math.radians(true_at)))
    up = math.log(math.tan(math.pi / 4 + math.radians(south) / 2))
    lon = np.degrees(math.radians(west) + step * (np.arange(columns) + 0.5))
    lat = np.degrees(2 * np.arctan(np.exp(up + step * (np.arange(rows) + 0.5))) - math.pi / 2)
    lon = (lon + 180) % 360 - 180

    ground = np.full((rows, columns), GROUND)
    ground[:, 0] = MOUNTAIN
    part = (np.arange(levels) + 0.5) / levels
    p = ground[None] - part[:, None, None] * (ground[None] - TOP)
    base = np.round(p * 0.98)
    east, north = wind(p)
    edges = ground[None] - (np.arange(levels + 1) / levels)[:, None, None] * (ground[None] - TOP)
    fallen = rain(hour, rows, columns)

    def sides(values, axis):
        """Values on the sides of the cells whose mean on both sides of a cell is the cell's own."""
        first = np.take(values, [0], axis)
        out = [first]
        for index in range(values.shape[axis]):
            out.append(2 * np.take(values, [index], axis) - out[-1])
        return np.concatenate(out, axis)

    fields = {
        "P": (("bottom_top", "south_north", "west_east"), p - base, "Pa", ""),
        "PB": (("bottom_top", "south_north", "west_east"), base, "Pa", ""),
        "T": (("bottom_top", "south_north", "west_east"), temperature(p) * (1e5 / p) ** KAPPA - 300, "K", ""),
        "QVAPOR": (("bottom_top", "south_north", "west_east"), vapor(p), "kg kg-1", ""),
        "U": (("bottom_top", "south_north", "west_east_stag"), sides(east, 2), "m s-1", "X"),
        "V": (("bottom_top", "south_north_stag", "west_east"), sides(north, 1), "m s-1", "Y"),
        "W": (("bottom_top_stag", "south_north", "west_east"), rise(edges), "m s-1", "Z"),
        "T2": (("south_north", "west_east"), temperature(ground), "K", ""),
        "RAINC": (("south_north", "west_east"), fallen * 0.25, "mm", ""),
        "RAINNC": (("south_north", "west_east"), fallen * 0.75, "mm", ""),
        "XLAT": (("south_north", "west_east"), np.broadcast_to(lat[:, None], (rows, columns)), "degree_north", ""),
        "XLONG": (("south_north", "west_east"), np.broadcast_to(lon[None], (rows, columns)), "degree_east", ""),
    }
    with netCDF4.Dataset(path, "w", format="NETCDF3_64BIT_OFFSET") as file:
        file.setncatts({
            "TITLE": " OUTPUT FROM WRF V4.8.1 MODEL", "MAP_PROJ": np.int32(3), "MAP_PROJ_CHAR": "Mercator", "DX": np.float32(cell),
            "DY": np.float32(cell), "CEN_LAT": np.float32(lat.mean()), "CEN_LON": np.float32(lon[columns // 2]), "TRUELAT1": np.float32(true_at),
            "TRUELAT2": np.float32(0), "MOAD_CEN_LAT": np.float32(true_at), "STAND_LON": np.float32(lon[columns // 2]),
            "HYBRID_OPT": np.int32(2), "BUCKET_MM": np.float32(-1)})
        sizes = {"Time": None, "DateStrLen": 19, "bottom_top": levels, "bottom_top_stag": levels + 1, "south_north": rows,
                 "south_north_stag": rows + 1, "west_east": columns, "west_east_stag": columns + 1}
        for name, size in sizes.items():
            file.createDimension(name, size)
        file.createVariable("Times", "S1", ("Time", "DateStrLen"))[0] = np.frombuffer(f"{time:%Y-%m-%d_%H:%M:%S}".encode(), "S1")
        for name, (dims, values, unit, stagger) in fields.items():
            if name in missing:
                continue
            variable = file.createVariable(name, "f4", ("Time", *dims))
            variable.setncatts({"FieldType": np.int32(104), "MemoryOrder": "XYZ" if len(dims) == 3 else "XY ", "units": unit, "stagger": stagger})
            if name not in ("XLAT", "XLONG"):
                variable.coordinates = "XLONG XLAT"
            variable[0] = values


def write_run(folder, run, outputs=None):
    """The files that the model leaves for *run*, which is its run.json: one for each output and domain. *outputs* are the
    numbers of those to write, from 0 on, or None for all."""
    start = datetime.strptime(run["start"], "%Y-%m-%dT%H:%MZ")
    for hour in [run["everyHours"] * number for number in (range(run["hours"] // run["everyHours"] + 1) if outputs is None else outputs)]:
        time = start + timedelta(hours=hour)
        for number, (e_we, e_sn) in enumerate(run["domains"], start=1):
            write(Path(folder) / f"{run['run']}_d{number:02d}_{time:%Y-%m-%d_%H:%M:%S}.nc", time=time, hour=hour, west=-45.0 + number,
                  south=-24.0 + number / 2, cell=18000 / 3 ** (number - 1), rows=e_sn - 1, columns=e_we - 1)


if __name__ == "__main__":
    write_run(sys.argv[1], json.loads(Path(sys.argv[2]).read_text()))

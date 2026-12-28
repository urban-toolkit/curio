"""How much goes on around each place, at each hour, weekday and month.

The first step of Urban Pulse (Miranda and others, IEEE TVCG, 2017,
https://doi.org/10.1109/TVCG.2016.2598585): the density of events on a grid,
once for all of them, once for each hour of the day, each day of the week and
each month of the year. An event weighs 1 at its own place and less the
farther a cell lies from it, by a Gaussian of its distance.

The arithmetic is the paper's first code's (VIDA-NYU/urban-pulse,
``ScalarFunction.cpp``), as a product of two sparse matrices. ``SOURCE.json``,
beside this file, says what differs from it.
"""
from __future__ import annotations

import hashlib
import math

__all__ = ["activity_grids"]

#: Half the width of EPSG:3857, in its own metres.
HALF_WIDTH = math.pi * 6378137
#: Each resolution's time steps, in order.
STEPS = {
    "hour": [f"{hour:02d}" for hour in range(24)],
    "weekday": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "month": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}
#: What each condition keeps (the paper's Table 1): the resolution it splits,
#: and which of its steps. A season's months are those north of the equator.
CONDITIONS = {
    "Weekdays": ("weekday", range(5)), "Weekend": ("weekday", (5, 6)),
    "Spring": ("month", (2, 3, 4)), "Summer": ("month", (5, 6, 7)), "Fall": ("month", (8, 9, 10)), "Winter": ("month", (11, 0, 1)),
    "Morning": ("hour", range(6, 12)), "Afternoon": ("hour", range(12, 18)), "Evening": ("hour", range(18, 24)), "Night": ("hour", range(6)),
}
#: An event reaches this many times the reach, where its weight is 1e-11.
FAR = 5
#: The most cells of one grid, and how many events are spread at a time, which bounds the memory.
MOST_CELLS, AT_A_TIME = 1_000_000, 60_000


def _mercator(lon, lat):
    import numpy as np

    return np.asarray(lon) / 180 * HALF_WIDTH, np.arctanh(np.sin(np.radians(lat))) / math.pi * HALF_WIDTH


def _events_and_area(given):
    """The events with a time that lie in the area, and the area's box, name and short name."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    events, area = (given.get("events"), given.get("area")) if isinstance(given, dict) else (given, None)
    if not isinstance(events, gpd.GeoDataFrame) or "time" not in events:
        raise ValueError("Activity Grids reads a layer of points with a column named time that holds dates and times. "
                         "Name it so in the node that loads the events.")
    if not pd.api.types.is_datetime64_any_dtype(events["time"]):
        raise ValueError("The column time holds no dates and times yet, such as when a file gives them as text. "
                         "Turn it into them in the node that loads the events, for example with pd.to_datetime.")
    if str(events["time"].dt.tz) == "UTC":
        print("The times are in UTC, and each event counts at its hour there. If the place keeps another time, put them on its clock "
              "in the node that loads the events, as the package's README shows.")
    if events.crs is None:
        raise ValueError("The events name no coordinate system. Set it in the node that loads them, for example with set_crs(4326).")
    events = events[["time", events.geometry.name]].dropna().to_crs(4326)
    if not (events.geom_type == "Point").all():
        raise ValueError("Activity Grids counts events at points, and some of these have another shape. Take one point of each in the node that loads them.")
    if area is None:
        box, inside = tuple(events.total_bounds), events.geometry.x.notna()
    else:
        shape = area.to_crs(4326).make_valid().union_all()
        shapely.prepare(shape)
        box, inside = shape.bounds, shapely.intersects_xy(shape, events.geometry.x, events.geometry.y)
    if not inside.any():
        raise ValueError("No event with a time lies in the area. Check that the node above loads both for one place.")
    if not inside.all():
        print(f"{int((~inside).sum()):,} events lie outside the area and are left out.")
    named = {} if area is None else {key: area[key].iloc[0] for key in ("name", "short") if key in area}
    return events[inside], box, {key: str(name) for key, name in named.items() if pd.notna(name)}


def _kept(steps, only, south):
    """Which events meet the condition, and the resolution it splits, which then says nothing."""
    import numpy as np

    if only == "All":
        return np.ones(len(steps["hour"]), bool), None
    if only not in CONDITIONS:
        raise ValueError(f"{only} is no condition. Choose All, {', '.join(CONDITIONS)}.")
    splits, kept = CONDITIONS[only]
    if splits == "month" and south:
        kept = [(month + 6) % 12 for month in kept]
    return np.isin(steps[splits], list(kept)), splits


def activity_grids(events, *, cell=50.0, reach=100.0, only="All", output_file):
    """A raster with a band for each time step: how many events lie around each cell.

    *events* is what a loading node hands on: ``{"events": points with a column
    time, on the local clock, "area": the shape to cover, with its name and a
    short name}``, or the points alone, whose own box is then the area. *cell*
    is the size of a cell and *reach* how far from its place an event weighs
    1/e, both in metres. *only* keeps the events of one part of the week,
    season or part of the day, and leaves out the bands of the resolution it
    splits. *output_file(name)* gives where the raster is written.

    Each band is described by its resolution and its step, such as ``hour 14``,
    and tells in its tag ``events`` how many events it counts. The raster's own
    tags name the area.
    """
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from scipy.sparse import csr_matrix

    if cell <= 0 or reach <= 0:
        raise ValueError("The size of a cell and the reach of an event are more than 0 m.")
    events, (west, south, east, north), names = _events_and_area(events)
    when = events["time"].dt
    steps = {"hour": when.hour.to_numpy(), "weekday": when.weekday.to_numpy(), "month": when.month.to_numpy() - 1}
    kept, splits = _kept(steps, only, south + north < 0)
    if not kept.any():
        raise ValueError(f"No event falls in {only}. Choose another part of the year, week or day.")
    steps = {name: at[kept] for name, at in steps.items() if name != splits}

    # A metre on the ground, at the middle of the area, in EPSG:3857's own.
    stretch = 1 / math.cos(math.radians((south + north) / 2))
    (x0, x1), (y0, y1) = _mercator([west, east], [south, north])
    size = cell * stretch
    width, height = max(1, math.ceil((x1 - x0) / size)), max(1, math.ceil((y1 - y0) / size))
    if width * height > MOST_CELLS:
        raise ValueError(f"Cells of {cell:g} m make a grid of {width:,} by {height:,}. Choose a larger cell, so that it has at most {MOST_CELLS:,}.")
    around = np.arange(-math.ceil(FAR * reach / cell), math.ceil(FAR * reach / cell) + 1)
    x, y = _mercator(events.geometry.x.to_numpy()[kept], events.geometry.y.to_numpy()[kept])

    def weights(at, many):
        """Each event's weight along one axis of the grid, a row for each event."""
        cells = np.minimum((at / size).astype(np.int64), many - 1)[:, None] + around
        near = np.exp(-(((at[:, None] - size * (cells + 0.5)) / (reach * stretch)) ** 2))
        inside = (cells >= 0) & (cells < many)
        return csr_matrix((near[inside], (np.repeat(np.arange(len(at)), inside.sum(1)), cells[inside])), shape=(len(at), many))

    bands = {(name, step): np.zeros((height, width)) for name in steps for step in range(len(STEPS[name]))}
    counts = dict.fromkeys(bands, 0)
    for start in range(0, len(x), AT_A_TIME):
        part = slice(start, start + AT_A_TIME)
        # The Gaussian of a distance is the product of one for each axis. Rows run from the north, as a raster's do.
        across, down = weights(x[part] - x0, width), weights(y1 - y[part], height)
        for name, step in bands:
            rows = np.flatnonzero(steps[name][part] == step)
            if len(rows):
                bands[name, step] += (down[rows].T @ across[rows]).toarray()
                counts[name, step] += len(rows)
    first = next(iter(steps))
    grids = [("all", sum(grid for (name, _), grid in bands.items() if name == first), len(x))]
    grids += [(f"{name} {STEPS[name][step]}", grid, counts[name, step]) for (name, step), grid in bands.items()]

    digest = hashlib.sha256(repr((west, south, east, north, cell, reach, only, sorted(names.items()))).encode("utf-8"))
    for label, grid, _ in grids:
        digest.update(label.encode("utf-8") + grid.astype("float32").tobytes())
    path = output_file(f"activity-{digest.hexdigest()[:24]}.tif")
    with rasterio.open(path, "w", driver="GTiff", count=len(grids), height=height, width=width, dtype="float32", crs="EPSG:3857",
                       transform=from_origin(x0, y1, size, size), nodata=0, compress="deflate", predictor=3, tiled=True) as raster:
        raster.update_tags(**names, only=only, reach_in_cells=math.ceil(reach / cell))
        for band, (label, grid, many) in enumerate(grids, 1):
            raster.write(grid.astype("float32"), band)
            raster.set_band_description(band, label)
            raster.update_tags(band, events=many)
    print(f"{len(x):,} events on {width} by {height} cells of {cell:g} m, in {len(grids)} grids.")
    return rasterio.open(path)

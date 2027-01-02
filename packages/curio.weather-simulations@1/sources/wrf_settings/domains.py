"""The domains that WRF runs on, from boxes on a map: up to three, each inside the one before, three times finer, and on its points.

A box is west, south, east and north, in degrees. The model's map is Mercator,
true at the middle of the first box, and each box is measured there: it takes
the nearest whole number of cells, and a nested one begins and ends on points of
the one around it. For boxes that are on its points already, as ProWis leaves
them on its own map, these are ProWis's whole numbers (``SOURCE.json`` names its
file).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import geopandas as gpd
import pandas as pd
from shapely import get_coordinates, get_parts, segmentize
from shapely.geometry import box as rectangle

__all__: list[str] = []

#: How many times finer a domain's cells are than those around it.
RATIO = 3
#: The most boxes of an ensemble.
MOST = 3
#: The fewest cells each way that WRF works on, and how many cells of its parent it reads beyond a nest
#: (``share/module_check_a_mundo.F``, and ``shw`` in its registry).
FEWEST_CELLS = 10
READ_AROUND = 2
#: The smallest cell of the first box, in m, and the most cells each way. A cell given in km is past one or the other.
FINEST = 10
MOST_CELLS = 5000
#: The radius of the model's sphere, in m.
RADIUS = 6_370_000.0
#: How far north or south a Mercator map goes, in degrees.
FARTHEST = 85
#: The parts that a side of an area is followed in, and the most degrees that an area of a layer is wide. In degrees alone, one
#: that crosses the line of 180 reads as one around the rest of the world.
SIDE_STEPS = 64
WIDEST = 180


@dataclass(frozen=True)
class Domain:
    """One domain, by the names WRF has for its numbers."""

    number: int
    parent: int
    #: The size of a cell, in m.
    resolution: float
    #: Its points west to east and south to north: one more than its cells.
    e_we: int
    e_sn: int
    #: Where it begins, in points of its parent.
    i_parent_start: int
    j_parent_start: int
    #: Where the model puts it: west, south, east, north.
    outline: tuple[float, float, float, float]

    @property
    def cells(self) -> tuple[int, int]:
        return self.e_we - 1, self.e_sn - 1


def _half_up(number: float) -> int:
    return math.floor(number + 0.5)


def _up(latitude: float) -> float:
    """How far up a Mercator map of radius 1 a latitude is."""
    return math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2))


def _latitude(up: float) -> float:
    return math.degrees(2 * math.atan(math.exp(up)) - math.pi / 2)


def middle(box) -> tuple[float, float]:
    """The longitude and the latitude in the middle of *box* on the model's map, as its settings files have them."""
    west, south, east, north = box
    return round((west + east) / 2, 4), round(_latitude((_up(south) + _up(north)) / 2), 4)


def placed(boxes: list[list[float]], cell: float) -> list[Domain]:
    """The domains of *boxes*, the coarsest first, whose cell is *cell* m. They end with one that is too small to hold another."""
    lon, lat = middle(boxes[0])
    scale = RADIUS * math.cos(math.radians(lat))  # m on the model's map for each radian of longitude
    west, south, east, north = boxes[0]
    e_we = _half_up(math.radians(east - west) * scale / cell) + 1
    e_sn = _half_up((_up(north) - _up(south)) * scale / cell) + 1
    step = cell / scale
    x, y = math.radians(lon) - step * (e_we - 1) / 2, _up(lat) - step * (e_sn - 1) / 2
    domains = [Domain(1, 1, cell, e_we, e_sn, 1, 1, _outline(x, y, e_we - 1, e_sn - 1, step))]
    for west, south, east, north in boxes[1:]:
        parent = domains[-1]
        if min(parent.cells) < FEWEST_CELLS:
            break
        i, i_end = (_half_up(1 + (math.radians(lon) - x) / step) for lon in (west, east))
        j, j_end = (_half_up(1 + (_up(lat) - y) / step) for lat in (south, north))
        x, y, step = x + (i - 1) * step, y + (j - 1) * step, step / RATIO
        e_we, e_sn = (i_end - i) * RATIO + 1, (j_end - j) * RATIO + 1
        domains.append(Domain(parent.number + 1, parent.number, parent.resolution / RATIO, e_we, e_sn, i, j,
                              _outline(x, y, e_we - 1, e_sn - 1, step)))
    return domains


def _outline(x: float, y: float, east: int, north: int, step: float) -> tuple[float, float, float, float]:
    """The box of *east* by *north* cells of *step* whose corner is at *x* and *y* on the model's map."""
    return math.degrees(x), _latitude(y), math.degrees(x + east * step), _latitude(y + north * step)


def _around(area, crs) -> list[float]:
    """West, south, east and north of *area* in degrees: along its sides, which are curves there, and on past the line of
    180 degrees where it crosses it, in one piece or cut in two."""
    west, south, east, north = area.bounds
    step, parts = max(east - west, north - south) / SIDE_STEPS or 1, []
    for side in gpd.GeoSeries([segmentize(part.exterior, step) for part in get_parts(area)], crs=crs).to_crs(4326):
        points = get_coordinates(side)
        lon, lat = pd.Series(points[:, 0]), points[:, 1]
        leap = lon.diff()
        lon += 360 * ((leap < -180).cumsum() - (leap > 180).cumsum())
        parts.append([lon.min(), lat.min(), lon.max(), lat.max()])
    west, south, east, north = zip(*(_turned(part, parts[0]) for part in parts))
    return [min(west), min(south), max(east), max(north)]


def _turned(box, to) -> list[float]:
    """*box* as many whole turns around the world as bring its middle nearest to that of *to*."""
    off = (to[0] + to[2] - box[0] - box[2]) / 720
    turns = 360 * round(off) if math.isfinite(off) else 0
    return [float(box[0] + turns), float(box[1]), float(box[2] + turns), float(box[3])]


def boxes_of(layer) -> tuple[list[list[float]] | None, float | None, list[str]]:
    """The boxes around the areas of *layer*, the largest first, the cell its column ``resolution`` gives the largest, and
    why it cannot be used."""
    if not isinstance(layer, gpd.GeoDataFrame):
        return None, None, [f"it takes a list of boxes, or a layer of areas, and not {_article(type(layer).__name__)}"]
    if layer.crs is None:
        return None, None, ["the layer does not say which coordinate system it is in"]
    areas = layer[~(layer.geometry.isna() | layer.geometry.is_empty)]
    if not areas.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        return None, None, ["the layer has points or lines. Each box is an area"]
    if not 1 <= len(areas) <= MOST:
        return None, None, [f"the layer has {len(areas) or 'no'} areas. It takes up to {MOST}, each inside the one before"]
    cells = pd.to_numeric(areas["resolution"], errors="coerce") if "resolution" in areas else [None] * len(areas)
    found = sorted(zip([_around(area, areas.crs) for area in areas.geometry], cells),
                   key=lambda one: (one[0][0] - one[0][2]) * (one[0][3] - one[0][1]))
    largest, cell = found[0]
    boxes = [_turned(box, largest) for box, _cell in found]
    if not all(math.isfinite(end) for box in boxes for end in box):
        return None, None, ["the layer has an area that is outside of the map of its coordinate system"]
    widest = max(east - west for west, _south, east, _north in boxes)
    if widest > WIDEST:
        return None, None, [f"an area of the layer is {widest:.0f} degrees wide, and the most is {WIDEST}. One that crosses the line of "
                            "180 degrees goes on past it, as from 174 to 186, or is cut there in two"]
    return boxes, None if cell is None or pd.isna(cell) else float(cell), []


def problems_of_boxes(boxes: list[list[float]]) -> list[str]:
    """Why no domains can be made of *boxes*."""
    found = []
    for number, (west, south, east, north) in enumerate(boxes, start=1):
        if not (west < east and south < north):
            found.append(f"box {number} is the wrong way round. A box is its west, south, east and north, in this order")
        elif not (-FARTHEST <= south and north <= FARTHEST):
            found.append(f"box {number} goes beyond {FARTHEST} degrees north or south, where the model's map ends")
    for number, (outer, inner) in enumerate(zip(boxes, boxes[1:]), start=2):
        if not (outer[0] < inner[0] and outer[1] < inner[1] and inner[2] < outer[2] and inner[3] < outer[3]):
            found.append(f"box {number} leaves box {number - 1}, which has to hold it")
    return found


def problems_of_domains(domains: list[Domain]) -> list[str]:
    """Why WRF would not run on *domains*."""
    found = []
    for d in domains:
        east, north = d.cells
        if min(d.cells) < FEWEST_CELLS:
            found.append(f"box {d.number} holds {east} by {north} cells of {d.resolution / 1000:g} km, and WRF needs "
                         f"{FEWEST_CELLS} each way: draw it larger, or take smaller cells")
        elif max(d.cells) > MOST_CELLS:
            found.append(f"box {d.number} holds {east:,} by {north:,} cells of {d.resolution:g} m, and the most here are "
                         f"{MOST_CELLS:,} each way: take larger cells")
    for parent, d in zip(domains, domains[1:]):
        i_end, j_end = d.i_parent_start + d.cells[0] // RATIO, d.j_parent_start + d.cells[1] // RATIO
        beside = min(d.i_parent_start - 1, d.j_parent_start - 1, parent.e_we - i_end, parent.e_sn - j_end)
        if beside < READ_AROUND:
            found.append(f"box {d.number} comes too near the side of box {parent.number}: WRF reads {READ_AROUND} cells of "
                         f"{parent.resolution / 1000:g} km around it. Draw it farther inside")
    return found


def layer_of(domains: list[Domain]) -> gpd.GeoDataFrame:
    """A row and an outline for each of *domains*, where the model puts it."""
    return gpd.GeoDataFrame([
        {
            "domain": d.number, "parent": d.parent, "resolution": d.resolution, "cells_east": d.cells[0], "cells_north": d.cells[1],
            "i_parent_start": d.i_parent_start, "j_parent_start": d.j_parent_start,
            **dict(zip(("west", "south", "east", "north"), d.outline)),
        }
        for d in domains
    ], geometry=[rectangle(*d.outline) for d in domains], crs=4326)


def _article(name: str) -> str:
    return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name}"

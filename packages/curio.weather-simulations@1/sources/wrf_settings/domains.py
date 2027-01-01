"""The domains that WRF runs on, from boxes on a map: up to three, each inside the one before, three times finer, and on its points.

A box is west, south, east and north, in degrees. The model's map is Mercator,
true at the middle of the first domain. Each box moves to the model's points as
in ProWis, whose whole numbers this gives (``SOURCE.json`` names its file).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import geopandas as gpd
import pandas as pd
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
#: The radius of the model's sphere, in m.
RADIUS = 6_370_000.0
#: How far north or south a Mercator map goes, in degrees.
FARTHEST = 85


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
    #: Its middle.
    ref_lon: float
    ref_lat: float
    #: Its box as ProWis draws it, by which the next one moves to its points: west, south, east, north.
    drawn: tuple[float, float, float, float]
    #: Its box where the model puts it.
    outline: tuple[float, float, float, float]


def _half_up(number: float) -> int:
    return math.floor(number + 0.5)


def _north(latitude: float) -> float:
    """How far up a Mercator map of radius 1 a latitude is."""
    return math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2))


def _latitude(north: float) -> float:
    return math.degrees(2 * math.atan(math.exp(north)) - math.pi / 2)


def _rounded(*numbers: float) -> tuple[float, ...]:
    return tuple(round(number, 4) for number in numbers)


def placed(boxes: list[list[float]], cell: float) -> list[Domain]:
    """The domains of *boxes*, the coarsest first, whose cell is *cell* m."""
    domains = [_first(boxes[0], cell)]
    for box in boxes[1:]:
        domains.append(_nested(box, domains[-1], domains[0]))
    return domains


def _first(box: list[float], cell: float) -> Domain:
    west, south, east, north = box
    angle = cell / RADIUS
    across = 2 * math.asin(math.cos(math.radians(south)) * math.sin(math.radians(east - west) / 2))
    e_we, e_sn = _half_up(across / angle) + 1, _half_up(math.radians(north - south) / angle) + 1
    lon, lat = _rounded((west + east) / 2, _latitude((_north(south) + _north(north)) / 2))
    wide, tall = math.degrees(angle * (e_we - 1) / 2) / math.cos(math.radians(lat)), math.degrees(angle * (e_sn - 1) / 2)
    drawn = lon - wide, lat - tall, lon + wide, lat + tall
    ref_lon, ref_lat = _middle(drawn)
    # The model's own: as many cells to each side of the middle, on the map that is true there.
    true = RADIUS * math.cos(math.radians(ref_lat))
    half_wide, half_tall = math.degrees(cell * (e_we - 1) / 2 / true), cell * (e_sn - 1) / 2 / true
    outline = (ref_lon - half_wide, _latitude(_north(ref_lat) - half_tall), ref_lon + half_wide, _latitude(_north(ref_lat) + half_tall))
    return Domain(1, 1, cell, e_we, e_sn, 1, 1, ref_lon, ref_lat, _rounded(*drawn), outline)


def _nested(box: list[float], parent: Domain, first: Domain) -> Domain:
    west, south, east, north = parent.drawn
    low, high = _north(south), _north(north)

    def column(lon: float) -> int:
        return _half_up(1 + (lon - west) / (east - west) * (parent.e_we - 1))

    def row(lat: float) -> int:
        return _half_up(1 + (_north(lat) - low) / (high - low) * (parent.e_sn - 1))

    i, j, i_end, j_end = column(box[0]), row(box[1]), column(box[2]), row(box[3])
    drawn = (
        west + (i - 1) / (parent.e_we - 1) * (east - west), _latitude(low + (j - 1) / (parent.e_sn - 1) * (high - low)),
        west + (i_end - 1) / (parent.e_we - 1) * (east - west), _latitude(low + (j_end - 1) / (parent.e_sn - 1) * (high - low)))
    step = parent.resolution / (RADIUS * math.cos(math.radians(first.ref_lat)))  # a cell of the parent, on the model's map
    west, south = parent.outline[0], _north(parent.outline[1])
    outline = (west + math.degrees(step * (i - 1)), _latitude(south + step * (j - 1)),
               west + math.degrees(step * (i_end - 1)), _latitude(south + step * (j_end - 1)))
    return Domain(parent.number + 1, parent.number, parent.resolution / RATIO, (i_end - i) * RATIO + 1, (j_end - j) * RATIO + 1,
                  i, j, *_middle(drawn), _rounded(*drawn), outline)


def _middle(box: tuple[float, ...]) -> tuple[float, ...]:
    west, south, east, north = box
    return _rounded((west + east) / 2, _latitude((_north(south) + _north(north)) / 2))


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
    found = areas.to_crs(4326).reset_index(drop=True)
    around = found.geometry.bounds
    order = ((around.maxx - around.minx) * (around.maxy - around.miny)).sort_values(ascending=False, kind="stable").index
    cells = pd.to_numeric(found["resolution"], errors="coerce") if "resolution" in found else pd.Series(dtype=float)
    cells = cells.reindex(order).dropna()
    return around.loc[order].to_numpy().tolist(), float(cells.iloc[0]) if len(cells) else None, []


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
        if min(d.e_we, d.e_sn) - 1 < FEWEST_CELLS:
            found.append(f"box {d.number} holds {d.e_we - 1} by {d.e_sn - 1} cells of {d.resolution / 1000:g} km, and WRF needs "
                         f"{FEWEST_CELLS} each way: draw it larger, or take smaller cells")
    for parent, d in zip(domains, domains[1:]):
        i_end, j_end = d.i_parent_start + (d.e_we - 1) // RATIO, d.j_parent_start + (d.e_sn - 1) // RATIO
        beside = min(d.i_parent_start - 1, d.j_parent_start - 1, parent.e_we - i_end, parent.e_sn - j_end)
        if beside < READ_AROUND:
            found.append(f"box {d.number} comes too near the side of box {parent.number}: WRF reads {READ_AROUND} cells of "
                         f"{parent.resolution / 1000:g} km around it. Draw it farther inside")
    return found


def layer_of(domains: list[Domain]) -> gpd.GeoDataFrame:
    """A row and an outline for each of *domains*, where the model puts it."""
    return gpd.GeoDataFrame([
        {
            "domain": d.number, "parent": d.parent, "resolution": d.resolution, "cells_east": d.e_we - 1, "cells_north": d.e_sn - 1,
            "i_parent_start": d.i_parent_start, "j_parent_start": d.j_parent_start,
            **dict(zip(("west", "south", "east", "north"), d.outline)),
        }
        for d in domains
    ], geometry=[rectangle(*d.outline) for d in domains], crs=4326)


def _article(name: str) -> str:
    return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name}"

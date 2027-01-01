"""Where to look from: places all over an area, windows on its walls, and the street.

The first step of the neural view field (Cobeli and others, IEEE TVCG, 2026, https://doi.org/10.1109/tvcg.2025.3635528), after
``getValidPoints`` and ``filterScreenshotPositions`` of its code. What is seen from each place is measured next, by a render
pass of an Autark node, and learned after that.
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.stats import qmc

__all__ = ["sample_views"]

#: What an Autark map draws a building with no height as, in metres.
NO_HEIGHT = 6.0
#: A piece that starts this high can be walked under.
WALK_UNDER = 5.0
#: The most places in the open, and how often random ones are drawn anew before there is no room for them.
MOST_PLACES, TRIES = 100_000, 50
#: How far up or down a look goes, in degrees: a person looks about level.
TILT = 5.0


def sample_views(buildings, *, spacing=30.0, distance=2.0, lowest=1.7, heights=10, looks=2, walls=10_000, street=10_000, seed=1):
    """Choose places and directions to look from, all over the area of some *buildings*.

    There are three kinds, each looking up to 5 degrees up or down. In the open: places at least *spacing* metres apart and
    *distance* from any building, each with *looks* random directions at each of *heights* heights, from *lowest* up to the
    tallest roof. Out of *walls* random points on the walls that face the open: half straight out, half up to 45 degrees
    aside. And *street* places more at the *lowest* height, a person's, anywhere outside the buildings, over water too.

    *buildings* has a row for each piece of a building, with its ``height`` and ``min_height`` above the ground in metres.
    Returns points whose third coordinate is the eye's height, in the buildings' own coordinate system when it measures in
    metres, or else in the area's zone of UTM, with ``view_id``; ``place_id``, which the looks from one place share;
    ``bearing``, in degrees clockwise from north; and ``pitch``, in degrees above the horizon.
    """
    if not isinstance(buildings, gpd.GeoDataFrame):
        raise ValueError("The buildings have no shapes. Sample Views needs their outlines, with their height and min_height.")
    if buildings.crs is None:
        raise ValueError("The buildings have no coordinate system. Set it in the node that loads them.")
    buildings = buildings[buildings.geom_type.isin(["Polygon", "MultiPolygon"]) & ~buildings.geometry.is_empty]
    if not len(buildings):
        raise ValueError("There are no buildings here to look around.")
    buildings = _in_metres(buildings)
    rng = np.random.default_rng(seed)
    west, south, east, north = buildings.total_bounds
    side = max(east - west, north - south)
    if (side / spacing) ** 2 > MOST_PLACES:
        raise ValueError(f"The area is {side / 1000:.1f} km wide, too much for places {spacing:g} m apart. "
                         f"Set Between places to {np.ceil(side / MOST_PLACES**0.5):.0f} m or more, or load a smaller area.")
    low, high = foot_and_roof(buildings)
    standing = shapely.STRtree(buildings.geometry[low < WALK_UNDER].to_numpy())

    def clear(spots):
        near = standing.query_nearest(shapely.points(spots), max_distance=max(distance, 1e-6), all_matches=False)[0]
        return np.delete(spots, near, axis=0)

    spots = qmc.PoissonDisk(d=2, radius=spacing / side, rng=rng).fill_space() * side + (west, south)
    spots = clear(spots[(spots[:, 0] < east) & (spots[:, 1] < north)])
    each = heights * looks
    in_the_open = pd.DataFrame({
        "place_id": np.repeat([f"p{i}" for i in range(len(spots))], each),
        "x": np.repeat(spots[:, 0], each), "y": np.repeat(spots[:, 1], each),
        "z": np.tile(np.repeat(np.geomspace(lowest, high.max(), heights), looks), len(spots)),
        "bearing": rng.uniform(0, 360, each * len(spots)), "pitch": rng.uniform(-TILT, TILT, each * len(spots)),
    })
    out_of_walls = _out_of_walls(buildings.geometry.to_numpy(), low, high, walls, rng)
    x, y = _until(street, lambda: clear(rng.uniform((west, south), (east, north), (2 * street, 2))), 2,
                  f"Hardly any ground here is {distance:g} m from a building. Set From a building to less, or More looks from the lowest height to 0.").T
    from_the_street = pd.DataFrame({"place_id": [f"s{i}" for i in range(street)], "x": x, "y": y, "z": lowest,
                                    "bearing": rng.uniform(0, 360, street), "pitch": rng.uniform(-TILT, TILT, street)})
    every = pd.concat([in_the_open, out_of_walls, from_the_street], ignore_index=True).round(2)
    if every.empty:
        raise ValueError("These settings choose no place to look from.")
    print(f"{len(every):,} looks: {len(in_the_open):,} from {len(spots):,} places in the open, {walls:,} out of walls, {street:,} more at {lowest:g} m.")
    return gpd.GeoDataFrame({"view_id": [f"v{i}" for i in range(len(every))], **every[["place_id", "bearing", "pitch"]]},
                            geometry=gpd.points_from_xy(every["x"], every["y"], every["z"]), crs=buildings.crs)


def foot_and_roof(buildings):
    """How high above the ground each piece starts and ends, in metres. What a table does not say is what a map draws."""
    low, high = (pd.to_numeric(buildings[name], errors="coerce").to_numpy(float) if name in buildings else np.full(len(buildings), np.nan)
                 for name in ("min_height", "height"))
    low = np.nan_to_num(low, nan=0.0)
    return low, np.maximum(np.nan_to_num(high, nan=NO_HEIGHT), low)


def in_a_piece(at, outlines, low, high):
    """Which of the points *at*, by x, y and height, lie in a piece: within one of the *outlines*, a tree, from its foot to its
    roof."""
    point, piece = outlines.query(shapely.points(at[:, :2]), predicate="within")
    inside = np.zeros(len(at), bool)
    inside[point[(low[piece] <= at[point, 2]) & (at[point, 2] <= high[piece])]] = True
    return inside


def _in_metres(buildings):
    """The *buildings* as they are when their system measures the ground in metres, within a hundredth, or else in the area's
    zone of UTM."""
    zone = buildings.to_crs(buildings.estimate_utm_crs())
    if not buildings.crs.is_geographic and abs(buildings.area.sum() / zone.area.sum() - 1) < 0.02:
        return buildings
    return zone


def _until(count, draw, width, none):
    """The first *count* rows of what *draw* gives, called as often as it takes, or an error that says *none*."""
    found = [np.empty((0, width))]
    while sum(map(len, found)) < count:
        if len(found) > TRIES:
            raise ValueError(none)
        found.append(draw())
    return np.concatenate(found)[:count]


def _out_of_walls(shapes, low, high, count, rng):
    """Random looks out of walls that face the open, the larger the wall the more. A wall against another building has no
    window: a metre in front of it, the next one stands. The walls count in one order wherever an outline starts."""
    shapes, sides = shapely.orient_polygons(shapely.normalize(shapes)), [np.empty((0, 7))]
    for shape, foot, roof in zip(shapes, low, high):
        for polygon in shapely.get_parts(shape):
            for ring in (polygon.exterior, *polygon.interiors):
                at = shapely.get_coordinates(ring)
                step = np.diff(at, axis=0)
                sides.append(np.c_[at[:-1], step, np.hypot(*step.T), np.full(len(step), foot), np.full(len(step), roof)])
    sides = np.concatenate(sides)
    sides = sides[(sides[:, 4] > 0.5) & (sides[:, 6] - sides[:, 5] >= 3)]
    if count and not len(sides):
        raise ValueError("No building here has a wall 3 m high. Set Looks out of walls to 0.")
    size, tree = sides[:, 4] * (sides[:, 6] - sides[:, 5]), shapely.STRtree(shapes)

    def draw():
        x, y, dx, dy, long, foot, roof = sides[rng.choice(len(sides), count, p=size / size.sum())].T
        along, z = rng.uniform(0.02, 0.98, count), foot + rng.uniform(0, 1, count) * (roof - foot)
        x, y = x + along * dx, y + along * dy
        blind = in_a_piece(np.c_[x + dy / long, y - dx / long, z], tree, low, high)
        return np.c_[x, y, z, np.degrees(np.arctan2(dy, -dx))][~blind]

    x, y, z, out = _until(count, draw, 4, "Hardly any wall here faces the open. Set Looks out of walls to 0.").T
    aside = np.where(rng.random(count) < 0.5, 0.0, rng.uniform(-45, 45, count))
    return pd.DataFrame({"place_id": [f"w{i}" for i in range(count)], "x": x, "y": y, "z": z, "bearing": (out + aside) % 360,
                         "pitch": rng.uniform(-TILT, TILT, count)})

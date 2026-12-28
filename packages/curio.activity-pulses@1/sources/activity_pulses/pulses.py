"""The places that stand out from what lies around them, and their beats.

Urban Pulse's sections 4.1 to 4.3 (Miranda and others, IEEE TVCG, 2017,
https://doi.org/10.1109/TVCG.2016.2598585). A peak of a time step's grid counts
as significant when it stands out: when its persistence is high. Significant
peaks at neighboring cells, at whatever time, are one place, a pulse. Its beats
say, for each time step, whether it is a significant maximum, whether it is a
maximum at all, and how high the grid is there.

GUDHI (https://gudhi.inria.fr) finds the peaks and their persistence, on the
mesh of the paper: a grid whose cells are cut into two triangles each, so a
cell has six neighbors. scipy joins the peaks. ``SOURCE.json``, beside this
file, says what differs from the paper's first code.
"""
from __future__ import annotations

__all__ = ["find_pulses"]


def _peaks(grid):
    """Each peak's cell, and how far it stands out before it runs into a higher one.

    The highest peak runs into none, so it is set against the lowest value, as
    the paper does (extended persistence).
    """
    import gudhi
    import numpy as np

    values, cells = grid.ravel(), np.arange(grid.size).reshape(grid.shape)
    # One order of all cells, by value and then by number, so that no two tie.
    order = np.empty(grid.size)
    order[np.lexsort((np.arange(grid.size), values))] = np.arange(grid.size)
    edges = np.hstack([np.stack([one.ravel(), other.ravel()]) for one, other in (
        (cells[:, :-1], cells[:, 1:]), (cells[:-1], cells[1:]), (cells[:-1, :-1], cells[1:, 1:]))])
    mesh = gudhi.SimplexTree()
    mesh.insert_batch(cells.reshape(1, -1), -order)
    mesh.insert_batch(edges, -order[edges].min(0))
    mesh.compute_persistence()
    pairs, essential = mesh.lower_star_persistence_generators()
    starts, ends = pairs[0].T if pairs else (np.empty(0, int), np.empty(0, int))
    highest = essential[0][0]
    return np.append(starts, highest), np.append(values[starts] - values[ends], values[highest] - values.min())


def _bands(raster):
    """The grids from south to north, and the bands and step names of each resolution."""
    import numpy as np

    grids = raster.read()
    if raster.nodata is not None and raster.nodata != 0:
        grids = np.where(grids == raster.nodata, 0, grids)
    grids = np.nan_to_num(grids, nan=0.0).astype(np.float32)
    if grids.min() < 0:
        raise ValueError("Find Pulses reads a measure of 0 or more, such as Activity Grids gives. This raster has values below 0.")
    names = [str(text or f"step {band}") for band, text in enumerate(raster.descriptions, 1)]
    if len(set(names)) < len(names):
        raise ValueError(f"More than one band is named {max(names, key=names.count)}. Give each time step a name of its own.")
    named = [name.partition(" ") for name in names]
    resolutions = {}
    for band, (name, _, step) in enumerate(named):
        resolutions.setdefault(name, []).append((band, step or name))
    # The original numbers its cells from the south, and the mesh's diagonals and its ties follow that order.
    return grids[:, ::-1], {name: ([band for band, _ in steps], [step for _, step in steps]) for name, steps in resolutions.items()}


def find_pulses(activity, *, most=10, least=0.01):
    """The pulses of a raster with a band for each time step, and their beats.

    *most* is how many peaks of a time step count as significant, those that
    stand out most, and 0 sets no limit. *least* is how far such a peak has to
    stand out, as a share of its resolution's greatest value. The paper's text
    says 0.2 with no limit; its first code and its figures, 0.01 and ten.

    Returns ``pulses``, a row for each pulse with the middles of its cells as
    its shape, its number in the order of rank, its ranks and its area, and
    ``beats``, a row for each pulse and time step. The rank is the length of
    the vector the paper makes of the beats, over all resolutions (``rank``) or
    one (``rank_hour``).
    """
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    from rasterio.transform import xy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    from shapely import MultiPoint

    if not 0 <= least < 1 or most < 0:
        raise ValueError("Persistence is a share between 0 and 1, and the number of peaks is 0 or more.")
    grids, resolutions = _bands(activity)
    share = grids.copy()
    for bands, _ in resolutions.values():
        share[bands] /= share[bands].max() or 1
    height, width = share.shape[1:]

    significant, maxima = {}, {}
    for step, grid in enumerate(share):
        if grid.max() == grid.min():  # nothing goes on, or the same everywhere: no peak
            continue
        cells, persistence = _peaks(grid)
        for cell in cells[grid.ravel()[cells] > grid.min()]:
            maxima.setdefault(int(cell), set()).add(step)
        enough = np.flatnonzero((persistence >= np.float32(least)) & (persistence > 0))
        for peak in enough[np.argsort(-persistence[enough], kind="stable")][:int(most) or None]:
            significant.setdefault(int(cells[peak]), set()).add(step)
    if not maxima:
        raise ValueError("No place stands out: at every time step the values are the same everywhere. Give more events, or a larger area.")
    if not significant:
        raise ValueError("No peak stands out that far. Lower the persistence a peak has to have.")

    # Peaks are one place when they lie within the reach of an event from west to east, and one cell from south to north.
    cells, reach = np.array(sorted(significant)), int(activity.tags().get("reach_in_cells", 2))
    near = cKDTree(np.stack([cells % width, cells // width * reach], 1)).query_pairs(reach, p=np.inf, output_type="ndarray")
    joined = connected_components(coo_matrix((np.ones(len(near)), near.T), shape=(len(cells),) * 2), directed=False)[1]
    steps = range(len(share))
    pulses = []
    for one in range(joined.max() + 1):
        group = cells[joined == one].tolist()
        beats = {name: np.array([any(step in where.get(cell, ()) for cell in group) for step in steps]) for name, where in (("significant", significant), ("maximum", maxima))}
        beats["maximum"] |= beats["significant"]
        beats["share"] = share.reshape(len(share), -1)[:, group].max(1).astype(float)
        beats["activity"] = grids.reshape(len(grids), -1)[:, group].max(1).astype(float)
        squares = {name: beats["maximum"][bands].mean() ** 2 + beats["significant"][bands].mean() ** 2 + beats["share"][bands].max() ** 2 for name, (bands, _) in resolutions.items()}
        pulses.append((-np.sqrt(sum(squares.values())), group, {name: np.sqrt(square) for name, square in squares.items()}, beats))
    pulses.sort(key=lambda pulse: pulse[:2])

    # One area under two conditions, such as its weekends, has pulses of its own under each.
    tags = activity.tags()
    area, short, only = tags.get("name", ""), tags.get("short", "pulse"), tags.get("only", "All")
    if only != "All":
        area, short = f"{area}, {only.lower()}" if area else only.lower(), f"{short}-{only.lower()}"
    counts = [int(activity.tags(band).get("events", 0)) for band in range(1, len(share) + 1)]
    places, rows = [], []
    for number, (rank, group, ranks, beats) in enumerate(pulses):
        who = {"pulse_id": f"{short}-{group[0]}", "pulse": f"{short}-{number}"}
        middles = np.transpose(xy(activity.transform, [height - 1 - cell // width for cell in group], [cell % width for cell in group]))
        places.append({**who, "number": number, "area": area, "cells": len(group), "rank": -rank, **{f"rank_{name}": value for name, value in ranks.items()}, "geometry": MultiPoint(middles)})
        for name, (bands, labels) in resolutions.items():
            rows += [{**who, "resolution": name, "step": k, "label": label, "events": counts[band], **{beat: values[band] for beat, values in beats.items()}}
                     for k, (band, label) in enumerate(zip(bands, labels))]
    print(f"{len(pulses)} pulses, of {len(cells)} peaks that stand out.")
    return {"pulses": gpd.GeoDataFrame(places, geometry="geometry", crs=activity.crs).to_crs(4326), "beats": pd.DataFrame(rows)}

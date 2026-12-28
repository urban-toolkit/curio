"""How alike the rhythms of two places are, in one area or in two.

Urban Pulse's pulse similarity and its search from a drawn region (Miranda and
others, IEEE TVCG, 2017, https://doi.org/10.1109/TVCG.2016.2598585, sections
4.3 and 6.2). Two pulses are as far apart as the vectors of their beats: 0 is
the same rhythm. The pulses inside a drawn region are the references, and each
other pulse goes to the reference nearest to it.
"""
from __future__ import annotations

__all__ = ["similar_pulses"]

#: Where a reference's matches come from. The paper looks in the other maps.
LOOK_IN = ("Other areas", "The same area", "All areas")
BEATS = ["significant", "maximum", "share"]


def _vectors(beats, ids, resolutions):
    """Each pulse's beats of some resolutions as one row, in the order of *ids*."""
    beats = beats[beats["resolution"].isin(resolutions)]
    return beats.pivot(index="pulse_id", columns=["resolution", "step"], values=BEATS).loc[ids].to_numpy(dtype=float)


def _in_a_region(area):
    """Which pulses have a cell in a region: a shape of any layer of areas beside them."""
    import geopandas as gpd
    import pandas as pd

    pulses, inside = area["pulses"], pd.Series(False, index=area["pulses"].index)
    for name, layer in area.items():
        if name != "pulses" and isinstance(layer, gpd.GeoDataFrame):
            shapes = layer.geometry[layer.geom_type.isin(["Polygon", "MultiPolygon"])]
            if len(shapes):
                inside |= pulses.intersects(shapes.to_crs(pulses.crs).union_all())
    return inside


def _names(pulses):
    """What each pulse is called, as text: the name the dataflow gives it, which can be a number, such as a station's, or its own label."""
    if "name" not in pulses:
        return pulses["pulse"]
    return pulses["name"].convert_dtypes().astype("string").fillna(pulses["pulse"]).astype(object)


def similar_pulses(areas, *, look_in="Other areas", compare_by=("all", "hour", "weekday", "month")):
    """Each pulse with the reference nearest to it, and how far apart their beats are.

    *areas* holds one dict for each area, or for each condition of one: its
    ``pulses`` and ``beats``, as Find Pulses gives them, and any layers of
    areas beside them, which are its regions, such as those drawn in a Map
    Editor. The pulses with a cell in a region are the references. *look_in*
    says where their matches come from: the other areas, the same one, or all.
    *compare_by* names the resolutions whose beats count, and two pulses are
    compared over those that both have.

    Returns two tables, ``(pulses, beats)``, so that a chart reads the first:
    the pulses of every area, with ``is_reference``, the ``reference`` nearest
    to each, its ``distance`` and its place in that reference's order
    (``nearness``, from 1), and the beats of them all.
    """
    import numpy as np
    import pandas as pd
    from scipy.spatial.distance import cdist

    if look_in not in LOOK_IN:
        raise ValueError(f"{look_in} is no place to look in. Choose one of {', '.join(LOOK_IN)}.")
    if not compare_by:
        raise ValueError("Choose at least one resolution to compare the beats by.")
    areas = [area for area in areas if area is not None]
    if not areas or not all(isinstance(area, dict) and {"pulses", "beats"} <= area.keys() for area in areas):
        raise ValueError("Similar Pulses reads the pulses and beats that Find Pulses gives for each area, with any regions beside them.")
    every = pd.concat([area["pulses"].to_crs(4326).assign(of=of, is_reference=_in_a_region(area), name=_names(area["pulses"])) for of, area in enumerate(areas)], ignore_index=True)
    if every["pulse_id"].duplicated().any():
        raise ValueError("Two inputs hold the same pulses. Give each area a short name of its own in the node that loads it, or each copy its own condition.")

    # The row of the reference nearest to each pulse, its own for a reference, and how far apart they are.
    nearest = np.where(every["is_reference"], every.index, -1)
    distance = np.where(every["is_reference"], 0.0, np.nan)
    for one, asking in enumerate(areas):
        references = every.index[(every["of"] == one) & every["is_reference"]]
        for two, asked in enumerate(areas):
            if (look_in == "Other areas" and one == two) or (look_in == "The same area" and one != two):
                continue
            others = every.index[(every["of"] == two) & ~every["is_reference"]]
            both = set(asking["beats"]["resolution"]) & set(asked["beats"]["resolution"]) & set(compare_by)
            if not (len(references) and len(others) and both):
                continue
            apart = cdist(_vectors(asking["beats"], every.loc[references, "pulse_id"], both), _vectors(asked["beats"], every.loc[others, "pulse_id"], both))
            closer = ~(distance[others] <= apart.min(0))
            nearest[others[closer]], distance[others[closer]] = references[apart.argmin(0)[closer]], apart.min(0)[closer]
    every["reference_id"] = every["pulse_id"].reindex(nearest).to_numpy()
    every["reference"] = every["name"].reindex(nearest).to_numpy()
    every["distance"] = distance
    every["nearness"] = every["distance"].where(~every["is_reference"]).groupby(every["reference_id"]).rank(method="first")

    if not every["is_reference"].any():
        print("No pulse lies in a region, so none is compared. Draw a region around a pulse, and commit it.")
    for match in every[every["nearness"] == 1].itertuples():
        print(f"{match.name} is most like {match.reference}, at a distance of {match.distance:.2f}.")
    return every.drop(columns="of"), pd.concat([area["beats"] for area in areas], ignore_index=True)

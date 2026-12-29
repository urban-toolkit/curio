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


def _steps(beats, compare_by):
    """The time steps that some beats have, of the kinds to compare by: each its kind and its name."""
    return set(beats.loc[beats["resolution"].isin(compare_by), ["resolution", "label"]].itertuples(index=False, name=None))


def _vectors(beats, ids, steps):
    """Each pulse's beats at some time steps as one row, in the order of *ids*."""
    beats = beats.pivot(index="pulse_id", columns=["resolution", "label"], values=BEATS)
    return beats.loc[ids, [(beat, *step) for beat in BEATS for step in steps]].to_numpy(dtype=float)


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
    *compare_by* names the resolutions whose beats count. The time steps that
    count are those that every area has, by their names, so all distances add
    up over the same ones.

    Returns two tables, ``(pulses, beats)``, so that a chart reads the first:
    the pulses of every area, with ``area_number``, the place of their area
    among the inputs, from 1, ``is_reference``, the ``reference`` nearest to
    each, its ``distance`` and its place in that reference's order
    (``nearness``, from 1), and the beats of them all.
    """
    import numpy as np
    import pandas as pd
    from scipy.spatial.distance import cdist

    if look_in not in LOOK_IN:
        raise ValueError(f"{look_in} is no place to look in. Choose one of {', '.join(LOOK_IN)}.")
    if not compare_by:
        raise ValueError("Choose at least one resolution to compare the beats by.")
    areas = {number: area for number, area in enumerate(areas, 1) if area is not None}
    if not areas or not all(isinstance(area, dict) and {"pulses", "beats"} <= area.keys() for area in areas.values()):
        raise ValueError("Similar Pulses reads the pulses and beats that Find Pulses gives for each area, with any regions beside them.")
    every = pd.concat([area["pulses"].to_crs(4326).assign(area_number=number, is_reference=_in_a_region(area), name=_names(area["pulses"]))
                       for number, area in areas.items()], ignore_index=True)
    if every["pulse"].duplicated().any():
        raise ValueError("Two inputs hold the same pulses. Give each area a short name of its own in the node that loads it, or each copy its own condition.")

    # The row of the reference nearest to each pulse, its own for a reference, and how far apart they are.
    nearest = np.where(every["is_reference"], every.index, -1)
    distance = np.where(every["is_reference"], 0.0, np.nan)
    own = {number: _steps(area["beats"], compare_by) for number, area in areas.items()}
    shared = set.intersection(*own.values())
    counted = own if look_in == "The same area" else dict.fromkeys(own, shared)
    for one, asking in areas.items():
        references = every.index[(every["area_number"] == one) & every["is_reference"]]
        steps = sorted(counted[one])
        for two, asked in areas.items():
            if (look_in == "Other areas" and one == two) or (look_in == "The same area" and one != two):
                continue
            others = every.index[(every["area_number"] == two) & ~every["is_reference"]]
            if not (len(references) and len(others) and steps):
                continue
            apart = cdist(_vectors(asking["beats"], every.loc[references, "pulse_id"], steps), _vectors(asked["beats"], every.loc[others, "pulse_id"], steps))
            closer = ~(distance[others] <= apart.min(0))
            nearest[others[closer]], distance[others[closer]] = references[apart.argmin(0)[closer]], apart.min(0)[closer]
    every["reference_id"] = every["pulse_id"].reindex(nearest).to_numpy()
    every["reference"] = every["name"].reindex(nearest).to_numpy()
    every["distance"] = distance
    every["nearness"] = every["distance"].where(~every["is_reference"]).groupby(every["reference_id"]).rank(method="first")

    left_out = [kind for kind in compare_by if kind not in {kind for steps in counted.values() for kind, _ in steps}]
    if not every["is_reference"].any():
        print("No pulse lies in a region, so none is compared. Draw a region around a pulse, and commit it.")
    elif every["nearness"].isna().all():
        why = ("there is no other area. Connect one, or set Look in to The same area" if look_in == "Other areas" and len(areas) == 1
               else "none of the kinds of time to compare by is one that every area has" if not any(counted.values())
               else "every pulse to look among is a reference itself. Draw a smaller region")
        print(f"No rhythm is compared: {why}.")
    elif left_out:
        print(f"Not every area has beats by {', '.join(left_out)}, so those do not count.")
    for match in every[every["nearness"] == 1].itertuples():
        print(f"{match.name} is most like {match.reference}, at a distance of {match.distance:.2f}.")
    return every, pd.concat([area["beats"] for area in areas.values()], ignore_index=True)

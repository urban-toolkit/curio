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
    import numpy as np

    wide = beats[beats["resolution"].isin(resolutions)].pivot(index="pulse_id", columns=["resolution", "step"], values=BEATS)
    return wide.loc[ids].to_numpy(dtype=float) if len(ids) else np.empty((0, wide.shape[1]))


def _inside(pulses, regions):
    """The ids of the pulses with a cell in a drawn region."""
    import geopandas as gpd

    if regions is None or not len(regions):
        return set()
    drawn = regions[[regions.geometry.name]].to_crs(pulses.crs)
    return set(gpd.sjoin(pulses, drawn, predicate="intersects")["pulse_id"])


def similar_pulses(areas, *, look_in="Other areas", compare_by=("all", "hour", "weekday", "month")):
    """Each pulse with the reference nearest to it, and how far apart their beats are.

    *areas* holds one item for each area, or for each condition of one: its
    ``pulses`` and ``beats``, as Find Pulses gives them, and the ``regions``
    drawn on its map, if any. *look_in* says where matches come from: the other
    areas, the same one, or all. *compare_by* names the resolutions whose beats
    count. Two pulses are compared over those that both have.

    Returns ``pulses``, a row for each pulse of every area, with
    ``is_reference``, the ``reference`` nearest to it, its ``distance`` and its
    place in that reference's order (``nearness``, from 1), and ``beats``, the
    beats of them all.
    """
    import numpy as np
    import pandas as pd
    from scipy.spatial.distance import cdist

    if look_in not in LOOK_IN:
        raise ValueError(f"{look_in} is no place to look in. Choose one of {', '.join(LOOK_IN)}.")
    if not compare_by:
        raise ValueError("Choose at least one resolution to compare the beats by.")
    sets = []
    for area in areas:
        points = area["pulses"]
        inside = _inside(points, area.get("regions"))
        pulses = pd.DataFrame(points.drop(columns=points.geometry.name)).drop_duplicates("pulse_id", ignore_index=True)
        pulses["is_reference"] = pulses["pulse_id"].isin(inside)
        sets.append((pulses, area["beats"], set(area["beats"]["resolution"]) & set(compare_by)))
    every = pd.concat([pulses for pulses, _, _ in sets], ignore_index=True)
    if every["pulse_id"].duplicated().any():
        raise ValueError("Two inputs hold the same pulses. Give each area a short name of its own in the node that loads it, or each copy its own condition.")

    label = every["name"].where(every["name"].notna(), every["pulse"]) if "name" in every else every["pulse"]
    every["name"] = label
    called = dict(zip(every["pulse_id"], label))
    every["reference_id"], every["distance"] = pd.Series(None, index=every.index, dtype=object), np.nan
    row = dict(zip(every["pulse_id"], every.index))
    for one, (pulses, beats, has) in enumerate(sets):
        references = pulses.loc[pulses["is_reference"], "pulse_id"].tolist()
        for two, (others, other_beats, other_has) in enumerate(sets):
            both = sorted(has & other_has)
            if not references or not both or (look_in == "Other areas" and one == two) or (look_in == "The same area" and one != two):
                continue
            candidates = others.loc[~others["is_reference"], "pulse_id"].tolist()
            apart = cdist(_vectors(beats, references, both), _vectors(other_beats, candidates, both))
            for at, candidate in enumerate(candidates):
                best = int(apart[:, at].argmin())
                if not every.at[row[candidate], "distance"] <= apart[best, at]:
                    every.loc[row[candidate], ["reference_id", "distance"]] = references[best], float(apart[best, at])
    mine = every["is_reference"]
    every.loc[mine, "reference_id"], every.loc[mine, "distance"] = every.loc[mine, "pulse_id"], 0.0
    every["reference"] = every["reference_id"].map(called)
    every["nearness"] = every["distance"].where(~mine).groupby(every["reference_id"]).rank(method="first")

    if not mine.any():
        print("No pulse lies in a drawn region, so none is compared. Draw a region around a pulse, and commit it.")
    else:
        found = every[every["nearness"] == 1]
        for reference, name, apart in zip(found["reference"], found["name"], found["distance"]):
            print(f"{name} is most like {reference}, at a distance of {apart:.2f}.")
    return {"pulses": every, "beats": pd.concat([beats for _, beats, _ in sets], ignore_index=True)}

"""Training the neural view field on one area, and saying how far off it is there.

After Cobeli and others (IEEE TVCG, 2026, https://doi.org/10.1109/tvcg.2025.3635528, sections 4.2.1 and 6.2.1) and
``train_location_encoder.py`` of their code. That code holds single views out, whose neighbours from the same place it
learned. Here whole places are held out, and the error is set beside that of the simplest answer: the nearest views.
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import torch
from scipy.spatial import cKDTree

from .estimates import SHARE, ask, eyes_of, opened, packed, scaled
from .learning import learn

__all__ = ["train_view_field"]

#: The part of the places held out.
HELD_OUT = 0.1
#: The yardstick is the mean of this many nearest views, where this many metres count as much as a turn of one radian.
NEAREST, METERS_A_RADIAN = 10, 50.0


def train_view_field(views, *, passes=20, seed=0):
    """Learn what can be seen from anywhere in an area, from *views* of it, with a tenth of the places held out.

    *views* are points whose third coordinate is the eye's height, with ``view_id``; ``place_id``, which the views from one
    place share; ``bearing``, in degrees clockwise from north; ``pitch``, above the horizon; and a column ``share_<class>``
    for each class. Those of a view add up to 1. The classes are whatever these columns name. Views in degrees are moved to
    the area's zone of UTM. Each pass goes once over all the views learned.

    Returns tables under their names. ``views`` are those held out, with ``latent_1`` and ``latent_2``, their place on a map
    where views that look alike lie near each other, and ``sample``, which numbers them in a random order. ``errors`` says
    how far off a share is, for each class and for all: the ``field``'s, beside that of the mean of the ten ``nearest``
    views. ``loss`` is the error after each pass. ``classes`` lists the classes, for a menu. ``weights`` and ``settings`` are
    the field itself, which Estimate Views and Find Views read.
    """
    shares = _shares_of(views)
    whole = views.geometry.notna() & views[["place_id", "bearing", "pitch", *shares]].notna().all(axis=1)
    if not whole.all():
        print(f"{(~whole).sum():,} views with no place, direction or share are left out.")
        views = views[whole]
    total = views[shares].sum(axis=1)
    if (off := (total - 1).abs() > 0.02).any():
        raise ValueError(f"The shares of a view add up to 1, and those of {off.sum():,} of {len(views):,} views do not: the first of them add up to {total[off].iloc[0]:.2f}. "
                         f"Give what is missing a column of its own, such as {SHARE}other.")
    if views.crs is not None and views.crs.is_geographic:
        views = views.to_crs(views.estimate_utm_crs())  # metres, as the heights are
    truth, eyes, places = views[shares].to_numpy(float), eyes_of(views), views["place_id"].to_numpy()
    named = pd.unique(places)
    if len(named) < 10:
        raise ValueError(f"The views come from {len(named)} places. The field needs 10 or more, and many hundred to be of use.")
    held_out = np.isin(places, np.random.default_rng(seed).permutation(named)[:round(HELD_OUT * len(named))])
    settings = {"classes": [name.removeprefix(SHARE) for name in shares], "center": eyes[:, :3].mean(0).tolist(),
                "size": float(np.ptp(eyes[:, :3], axis=0).max()), "crs": views.crs.to_string() if views.crs else None,
                "box": [eyes[:, :3].min(0).tolist(), eyes[:, :3].max(0).tolist()], "tilt": [eyes[:, 3].min(), eyes[:, 3].max()]}
    net, loss, device = learn(scaled(eyes, settings), truth, held_out, passes, seed)
    settings |= _plane_of(net, scaled(eyes[~held_out], settings)) | {"passes": passes, "seed": seed, "device": device}

    field = packed(net, settings)
    said, plane = ask(*opened(field), eyes[held_out])
    if not np.isfinite(said).all():
        raise ValueError("The training came to nothing: its field sees none of the classes in some views. Try another seed, or give it more views.")
    nearest = _nearest(eyes[~held_out], truth[~held_out], eyes[held_out])
    errors = pd.DataFrame([{"class": name, "field": _error(said[:, i], truth[held_out][:, i]), "nearest": _error(nearest[:, i], truth[held_out][:, i])}
                           for i, name in enumerate(settings["classes"])]
                          + [{"class": "all", "field": _error(said, truth[held_out]), "nearest": _error(nearest, truth[held_out])}])
    asked = views[held_out].reset_index(drop=True).assign(
        **dict(zip(shares, truth[held_out].round(4).T)), latent_1=plane[:, 0].round(4), latent_2=plane[:, 1].round(4),
        sample=np.random.default_rng(seed).permutation(int(held_out.sum())))
    print(f"Learned {(~held_out).sum():,} views in {passes} passes on {device}. On {held_out.sum():,} views at places held out, a share is off by "
          f"{errors['field'].iloc[-1]:.3f}, and by {errors['nearest'].iloc[-1]:.3f} when the {NEAREST} nearest views say it.")
    return {"views": asked, "errors": errors, "loss": pd.DataFrame(loss), "classes": settings["classes"], **field}


def _shares_of(views):
    """The columns of the shares, once the table has all that the training reads."""
    shares = [name for name in views.columns if name.startswith(SHARE)]
    lacking = [name for name in ("view_id", "place_id", "bearing", "pitch") if name not in views]
    if lacking or len(shares) < 2:
        raise ValueError(f"The views lack {', '.join(lacking) or 'their shares'}. Train View Field reads view_id, place_id, bearing, pitch and "
                         f"a column {SHARE}<class> for each class of what is seen, such as {SHARE}sky.")
    if not isinstance(views, gpd.GeoDataFrame):
        raise ValueError("The views have no places. They need points with the eye's height, in metres, as their third coordinate.")
    if views[shares].max().max() > 1.001 or views[shares].min().min() < -0.001:
        raise ValueError(f"A share goes from 0 to 1, and here they go from {views[shares].min().min():g} to {views[shares].max().max():g}.")
    return shares


def _plane_of(net, numbers):
    """The plane through the network's last layer on which the views learned spread the most (PCA)."""
    with torch.no_grad():
        hidden = torch.cat([net.latent(net.waves(some)) for some in torch.as_tensor(numbers).split(8192)])
        middle = hidden.mean(0)
        _, spread, across = torch.linalg.svd(hidden - middle, full_matrices=False)
    # A direction may come out either way round: its largest part counts as positive.
    across = across[:2] * torch.sign(across[:2].gather(1, across[:2].abs().argmax(1, keepdim=True)))
    return {"middle": middle.tolist(), "across": across.tolist(), "explained": (spread[:2] ** 2 / (spread**2).sum()).tolist()}


def _nearest(known, shares, asked):
    """What the nearest of the views *known* say: each counts by its place and its direction."""
    def reach(eyes):
        pitch, bearing = np.radians(eyes[:, 3]), np.radians(eyes[:, 4])
        return np.c_[eyes[:, :3] / METERS_A_RADIAN, np.cos(pitch) * np.sin(bearing), np.cos(pitch) * np.cos(bearing), np.sin(pitch)]
    near = cKDTree(reach(known)).query(reach(asked), k=min(NEAREST, len(known)))[1]
    return shares[near.reshape(len(asked), -1)].mean(1)


def _error(said, true):
    """The root of the mean square of what an answer is off by."""
    return float(np.sqrt(np.mean((said - true) ** 2)))

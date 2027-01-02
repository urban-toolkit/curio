"""Asking the neural view field what is seen from a place, or out of a window.

The direct query of Cobeli and others (IEEE TVCG, 2026, https://doi.org/10.1109/tvcg.2025.3635528, section 5.1), and what
the package's other modules share: how a view becomes the network's six numbers, and how a field is written and read.
"""
from __future__ import annotations

import base64
import json

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
import torch

from .looks import foot_and_roof, in_a_piece
from .network import ViewField

__all__ = ["estimate_views"]

#: What marks the columns that say how much of a view a class fills, from 0 to 1.
SHARE = "share_"
#: What a window is known by, as an Autark node's windows pass gives it.
WINDOW = {"normal", "width", "height"}
#: How far past the views it learned a field still says something: in metres past the box around them, and in degrees of tilt.
PAST, TILTED = 10.0, 1.0


def estimate_views(field, places, buildings=None, *, points=10, seed=0):
    """Ask a trained *field* what is seen from each row of *places*, as a share of the view for each class.

    *field* is what Train View Field gives. *places* are points whose third coordinate is the eye's height, in any coordinate
    system. Each looks to its ``bearing``, in degrees clockwise from north, and up by its ``pitch``, or level without one. Or
    they are windows, as an Autark node's windows pass gives them, with ``normal``, ``width`` and ``height``: each counts as
    the mean of *points* random points on it, looking straight out.

    A field knows nothing past the area, the heights and the tilts of the views it learned, nor inside one of *buildings*, a
    row for each piece. A place there is left out. A window there, or one with a building less than a metre in front of it,
    keeps its row and has no shares, since a map draws a roof only over walls whose windows it has.

    Returns *places*, in the field's own coordinate system, with a column ``share_<class>`` for each class. Those of a view
    add up to 1. They are estimates: Train View Field says how far off its field is.
    """
    net, settings = opened(field)
    at = _points(places)
    if settings["crs"] and places.crs is not None:
        places = places.to_crs(settings["crs"])
        at = _points(places)
    if windows := WINDOW <= set(places.columns):
        out = np.array([json.loads(way) if isinstance(way, str) else way for way in places["normal"]], float).reshape(-1, 3)
        known = _known(at, np.zeros(len(at)), np.c_[at[:, :2] + out[:, :2], at[:, 2]], buildings, settings, windows)
        wide, high = places[["width", "height"]].to_numpy(float).T
        aside, up = np.random.default_rng(seed).uniform(-0.5, 0.5, (2, points, len(places)))
        on_it = np.stack([at[:, 0] - out[:, 1] * aside * wide, at[:, 1] + out[:, 0] * aside * wide, at[:, 2] + up * high], -1)
        bearing = np.broadcast_to(np.degrees(np.arctan2(out[:, 0], out[:, 1])), on_it.shape[:2])
        eyes = np.concatenate([on_it, np.zeros((*on_it.shape[:2], 1)), bearing[..., None]], -1)[:, known].reshape(-1, 5)
        shares = np.full((len(places), len(settings["classes"])), np.nan)
        shares[known] = ask(net, settings, eyes)[0].reshape(points, known.sum(), shares.shape[1]).mean(0)
        # To a centimetre: a dashboard carries every digit of its thousands of windows.
        places = places.assign(normal=out.round(4).tolist(), width=wide.round(2), height=high.round(2))
        places = places.set_geometry(shapely.points(at.round(2)), crs=places.crs)
    elif "bearing" in places:
        eyes = eyes_of(places)
        known = _known(at, eyes[:, 3], at, buildings, settings, windows)
        places, shares = places[known], ask(net, settings, eyes[known])[0]
    else:
        raise ValueError("The places say nothing of where they look. They need a bearing, in degrees clockwise from north, "
                         "or the normal, width and height of windows.")
    return places.assign(**{f"{SHARE}{name}": shares[:, i].round(4) for i, name in enumerate(settings["classes"])})


def _known(at, tilt, front, buildings, settings, windows):
    """Which of the places *at* the field can speak of, with a line for those it cannot, or an error when it can of none. What
    may lie in a building is the place itself, or what a window has in *front* of it."""
    low, high = np.asarray(settings["box"])
    lowest, steepest = settings.get("tilt", (-90.0, 90.0))
    kind, (wide, deep, _) = "window" if windows else "place", (high - low) / 1000
    # Each reason: the places it holds for, in words for some of them, and in words for all.
    reasons = [(
        ((at < low - PAST) | (at > high + PAST)).any(axis=1), "lie outside the area or the heights that the field learned",
        f"what is seen in an area {wide:.1f} by {deep:.1f} km, up to {high[2]:.0f} m above the ground, and every {kind} asked about lies outside it",
    ), (
        (tilt < lowest - TILTED) | (tilt > steepest + TILTED), "look up or down more than the views that the field learned",
        f"looks from {lowest:.0f} to {steepest:.0f} degrees up, and every {kind} asked about looks up or down more",
    )]
    if buildings is not None and len(buildings):
        if buildings.crs is not None and settings["crs"]:
            buildings = buildings.to_crs(settings["crs"])
        reasons.append((
            in_a_piece(front, shapely.STRtree(buildings.geometry.to_numpy()), *foot_and_roof(buildings)),
            "face a building less than a metre away" if windows else "lie in a building",
            f"what is seen from outside the buildings, and every {kind} asked about {'faces one less than a metre away' if windows else 'lies in one'}",
        ))
    known = ~np.logical_or.reduce([which for which, _, _ in reasons])
    said = [f"{which.sum():,} of {len(at):,} {kind}s {some}" for which, some, _ in reasons if which.any()]
    if len(at) and not known.any():
        why = [f"It learned {every}" for which, _, every in reasons if which.all()] or [", and ".join(said)]
        raise ValueError(f"The field knows nothing here. {why[0]}.")
    for each in said:
        print(f"{each}, and {'have no shares' if windows else 'are left out'}.")
    return known


def eyes_of(table):
    """x, y, the eye's height, the pitch and the bearing of each row of a table of views."""
    pitch = table["pitch"].to_numpy(float) if "pitch" in table else np.zeros(len(table))
    way = np.c_[pitch, table["bearing"].to_numpy(float)]
    if np.isnan(way).any():
        raise ValueError(f"{np.isnan(way).any(axis=1).sum():,} places say nothing of where they look. Give each a bearing and a pitch, in degrees.")
    return np.c_[_points(table), way]


def _points(table):
    if not isinstance(table, gpd.GeoDataFrame):
        raise ValueError("This table has no places. It needs points with the eye's height, in metres, as their third coordinate.")
    at = shapely.get_coordinates(table.geometry.to_numpy(), include_z=True)
    if len(at) != len(table) or np.isnan(at).any():
        raise ValueError("Each place has to be a point with the eye's height, in metres, as its third coordinate.")
    return at


def scaled(eyes, settings):
    """The six numbers the network reads: the place over the area's size, then pitch, bearing and roll over 360 degrees."""
    at = (eyes[:, :3] - settings["center"]) / settings["size"]
    return np.c_[at, eyes[:, 3] / 360, ((eyes[:, 4] + 180) % 360 - 180) / 360, np.zeros(len(eyes))]


def ask(net, settings, eyes):
    """The shares of each view, which add up to 1, and its place on the plane that the settings lay through the last layer."""
    with torch.no_grad():
        hidden = torch.cat([net.latent(net.waves(some)) for some in torch.as_tensor(scaled(eyes, settings)).split(8192)])
        shares = ((torch.tanh(net.fc_out(hidden)) + 1) / 2).numpy()
    return shares / shares.sum(1, keepdims=True), (hidden.numpy() - settings["middle"]) @ np.asarray(settings["across"]).T


def packed(net, settings):
    """A network and its settings as two small tables, which travel between nodes: a row for each layer, its numbers in 32
    bits and in base64."""
    layers = [(name, json.dumps(list(part.shape)), base64.b64encode(part.numpy().astype("<f4").tobytes()).decode()) for name, part in net.state_dict().items()]
    return {"weights": pd.DataFrame(layers, columns=["layer", "shape", "weights"]), "settings": pd.DataFrame({"settings": [json.dumps(settings)]})}


def opened(field):
    """The network and its settings, out of the two tables that :func:`packed` made."""
    if not (isinstance(field, dict) and {"weights", "settings"} <= field.keys()):
        raise ValueError("The first input has to be the field: connect Train View Field to it.")
    settings = json.loads(field["settings"]["settings"].iloc[0])
    net = ViewField(len(settings["classes"])).double().requires_grad_(False)
    net.load_state_dict({name: torch.as_tensor(np.frombuffer(base64.b64decode(text), "<f4").reshape(json.loads(shape)).astype(float))
                         for name, shape, text in field["weights"][["layer", "shape", "weights"]].itertuples(index=False)})
    return net, settings

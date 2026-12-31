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

from .network import ViewField

__all__ = ["estimate_views"]

#: What marks the columns that say how much of a view a class fills, from 0 to 1.
SHARE = "share_"
#: What a window is known by, as an Autark node's windows pass gives it.
WINDOW = {"normal", "width", "height"}
#: How far past the box around the views it learned a field still says something, in metres.
PAST = 10.0


def estimate_views(field, places, *, points=10, seed=0):
    """Ask a trained *field* what is seen from each row of *places*, as a share of the view for each class.

    *field* is what Train View Field gives. *places* are points whose third coordinate is the eye's height, in any coordinate
    system. Each looks to its ``bearing``, in degrees clockwise from north, and up by its ``pitch``, or level without one. Or
    they are windows, as an Autark node's windows pass gives them, with ``normal``, ``width`` and ``height``: each counts as
    the mean of *points* random points on it, looking straight out. A field knows nothing past the area and the heights of
    the views it learned, so a place there is left out.

    Returns *places*, in the field's own coordinate system, with a column ``share_<class>`` for each class. Those of a view
    add up to 1. They are estimates: Train View Field says how far off its field is.
    """
    net, settings = opened(field)
    at = _points(places)
    if settings["crs"] and places.crs is not None:
        places = places.to_crs(settings["crs"])
        at = _points(places)
    known = _within_reach(at, settings)
    if len(places) and not known.any():
        (west, south, _), (east, north, top) = settings["box"]
        raise ValueError(f"The field knows nothing here. It learned what is seen in an area {(east - west) / 1000:.1f} by {(north - south) / 1000:.1f} km, "
                         f"up to {top:.0f} m above the ground, and every place asked about lies outside it.")
    if not known.all():
        print(f"{(~known).sum():,} of {len(places):,} places lie outside the area or the heights that the field learned, and are left out.")
        places = places[known]
    if WINDOW <= set(places.columns):
        out = np.array([json.loads(way) if isinstance(way, str) else way for way in places["normal"]], float).reshape(-1, 3)
        middle, (width, height) = _points(places), places[["width", "height"]].to_numpy(float).T
        aside, up = np.random.default_rng(seed).uniform(-0.5, 0.5, (2, points, len(places)))
        at = np.stack([middle[:, 0] - out[:, 1] * aside * width, middle[:, 1] + out[:, 0] * aside * width, middle[:, 2] + up * height], -1)
        bearing = np.broadcast_to(np.degrees(np.arctan2(out[:, 0], out[:, 1])), at.shape[:2])
        eyes = np.concatenate([at, np.zeros((*at.shape[:2], 1)), bearing[..., None]], -1).reshape(-1, 5)
        shares = ask(net, settings, eyes)[0].reshape(points, len(places), -1).mean(0)
        # To a centimetre: a dashboard carries every digit of its thousands of windows.
        places = places.assign(normal=out.round(4).tolist(), width=width.round(2), height=height.round(2))
        places = places.set_geometry(shapely.points(middle.round(2)), crs=places.crs)
    elif "bearing" in places:
        shares = ask(net, settings, eyes_of(places))[0]
    else:
        raise ValueError("The places say nothing of where they look. They need a bearing, in degrees clockwise from north, "
                         "or the normal, width and height of windows.")
    return places.assign(**{f"{SHARE}{name}": shares[:, i].round(4) for i, name in enumerate(settings["classes"])})


def eyes_of(table):
    """x, y, the eye's height, the pitch and the bearing of each row of a table of views."""
    pitch = table["pitch"].to_numpy(float) if "pitch" in table else np.zeros(len(table))
    way = np.c_[pitch, table["bearing"].to_numpy(float)]
    if np.isnan(way).any():
        raise ValueError(f"{np.isnan(way).any(axis=1).sum():,} places say nothing of where they look. Give each a bearing and a pitch, in degrees.")
    return np.c_[_points(table), way]


def _within_reach(at, settings):
    """Which places lie in the box around the views that the field learned, or nearly."""
    low, high = np.asarray(settings["box"])
    return ((at >= low - PAST) & (at <= high + PAST)).all(axis=1)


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

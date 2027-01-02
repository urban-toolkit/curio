"""Asking the neural view field backwards: from where can such a view be had?

The inverse query of Cobeli and others (IEEE TVCG, 2026, https://doi.org/10.1109/tvcg.2025.3635528, sections 4.2.2 and 5.2),
after ``gradient_walk_utils.py`` of their code. A search starts from random places and walks each one down the slope of what
its view misses. Here it stays on the area it is handed and moves the direction with the place, and a class nobody asked for
is left free.
"""
from __future__ import annotations

import ast
import json
import operator
import re

import geopandas as gpd
import numpy as np
import shapely
import torch
from scipy.spatial import cKDTree

from .estimates import SHARE, ask, opened, scaled
from .looks import foot_and_roof

__all__ = ["find_views"]

#: How many starts for each place asked for, how many steps each may take, and how far a step goes on the network's scale.
STARTS, STEPS, RATE = 10, 75, 0.01
#: The smallest range that a walk is sent to: none ends on one number.
NARROWEST = 0.02


def find_views(field, area, buildings=None, *, look_for=None, share=(0, 100), conditions=(), brushed=(), heights=(1.7, 1.7),
               tilt=0.0, count=100, apart=10.0, margin=10.0, seed=1):
    """Find places in an *area*, and directions, from which a trained *field* says that such a view can be had.

    What is wanted: that the class *look_for* fills a *share* of the view, from and to in percent. Or, once views of the
    field were *brushed* on a plot, by their ``view_id``, the ranges of the axes that the brush is on. With either, each of
    *conditions* holds too, written with the names of the classes and shares from 0 to 1: ``"tree >= 0.1"`` or
    ``"tree / (road + sidewalk) > 1"``.

    Ten times as many starts as asked for walk down the slope of what their view misses, until they are *margin* points
    inside each range, since the field is an estimate. They stay in *area*, areas or lines in any coordinate system, with the
    eye between the two *heights* in metres, and look level, or up to *tilt* degrees up or down. None ends within a metre of
    one of *buildings*. Those that fit come back, at most *count* and at least *apart* metres from each other.

    Returns points whose third coordinate is the eye's height, the deepest inside the ranges first, with ``view_id``,
    ``bearing``, ``pitch``, ``eye``, the height again, a column ``share_<class>`` for each class, the ``steps`` each took,
    ``latent_1`` and ``latent_2``, its place on the map of the field's own views, and ``wanted``, the ranges as JSON.
    """
    net, settings = opened(field)
    classes, crs = settings["classes"], field["views"].crs
    wanted = _wanted(field["views"], classes, look_for, share, conditions, brushed)
    formulas = {text: _formula(text, classes) for text in wanted}
    (west, south, _), (east, north, top) = settings["box"]
    lowest, highest = sorted(heights)
    if lowest > top:
        raise ValueError(f"The field learned what is seen up to {top:.0f} m above the ground. Choose a lower height of the eye.")
    area, highest = _within(area, shapely.box(west, south, east, north), crs), min(highest, top)
    rng, many = np.random.default_rng(seed), int(count) * STARTS
    starts = np.c_[_spots_in(area, many, rng), rng.uniform(lowest, highest, many), rng.uniform(-1, 1, many) * tilt, rng.uniform(-180, 180, many)]
    size, center = settings["size"], np.asarray(settings["center"])
    aims = {text: _inside(*ends, margin / 100, text in classes) for text, ends in wanted.items()}

    def miss(said):
        said = (said + 1) / 2
        shares, off = dict(zip(classes, (said / said.sum(1, keepdim=True)).T)), 0
        for text, (low, high) in aims.items():
            got = formulas[text](shares)
            off = off + (0 if low is None else torch.relu(low - got) ** 2) + (0 if high is None else torch.relu(got - high) ** 2)
        return off

    def hold(at):
        """Back into the area, between the heights and within the tilt."""
        xy = at[:, :2].numpy() * size + center[:2]
        left = ~shapely.contains_xy(area, *xy.T)
        if left.any():
            xy[left] = shapely.get_coordinates(shapely.shortest_line(shapely.points(xy[left]), area))[1::2]
        at[:, :2] = torch.as_tensor((xy - center[:2]) / size)
        at[:, 2].clamp_((lowest - center[2]) / size, (highest - center[2]) / size)
        at[:, 3].clamp_(-tilt / 360, tilt / 360)

    end, done = walk(net, torch.as_tensor(scaled(starts, settings)), miss, [0, 1, 2, 3, 4], STEPS, RATE, hold)
    end = end.numpy()
    eyes = np.c_[end[:, :3] * size + center, end[:, 3] * 360, (end[:, 4] * 360) % 360]
    shares, plane = ask(net, settings, eyes)
    named = {name: shares[:, i] for i, name in enumerate(classes)}
    # How deep inside its ranges each view lies, by the nearest of their ends. One outside is off by as much.
    deep = np.min([depth for text, (low, high) in wanted.items() for got in (np.asarray(formulas[text](named)),)
                   for depth in (() if low is None else (got - low,)) + (() if high is None else (high - got,))], axis=0)
    free = _outside(buildings, eyes, crs)
    best = np.argsort(-deep, kind="stable")
    best = best[free[best]]
    if not len(best) or deep[best[0]] < 0:
        near = f" The nearest is off by {-100 * deep[best[0]]:.0f} points." if len(best) else ""
        raise ValueError(f"No place here has such a view, as far as the field knows.{near} Ask for less, or search a larger area.")
    best = _spread(eyes[:, :3], best[deep[best] >= 0], int(count), apart)
    print(f"Looked for {' and '.join(_said(text, *ends) for text, ends in wanted.items())}. Of {many:,} starts, {(deep >= 0).sum():,} found such a view, "
          f"{(done >= 0).sum():,} of them with the margin, and {(~free).sum():,} ended in a building. {len(best):,} places, {apart:g} m apart.")
    return gpd.GeoDataFrame({
        "view_id": [f"f{i}" for i in range(len(best))], "bearing": eyes[best, 4].round(2), "pitch": eyes[best, 3].round(2), "eye": eyes[best, 2].round(1),
        **{f"{SHARE}{name}": got[best].round(4) for name, got in named.items()},
        "steps": np.where(done < 0, STEPS, done)[best], "latent_1": plane[best, 0].round(4), "latent_2": plane[best, 1].round(4), "wanted": json.dumps(wanted),
    }, geometry=shapely.points(eyes[best, :3].round(2)), crs=crs)


def walk(net, start, miss, moving, steps, rate, hold=None):
    """Adam down the slope of what the view of each row of *start* misses, by the numbers in the columns *moving*.

    Returns where each row stood when it first missed nothing, or after all *steps*, and that step, -1 for one that never got
    there. *hold* puts them back in bounds after each step.
    """
    at = start.clone().requires_grad_()
    climb = torch.optim.Adam([at], lr=rate)
    still = [column for column in range(at.shape[1]) if column not in moving]
    done, kept = np.full(len(at), -1), start.clone()
    for step in range(steps + 1):
        off = miss(net(net.waves(at)))
        there = (off.detach().numpy() == 0) & (done < 0)
        done[there], kept[there] = step, at.detach()[there]
        if step == steps or (done >= 0).all():
            break
        climb.zero_grad()
        off.sum().backward()
        at.grad[:, still] = 0
        climb.step()
        if hold:
            with torch.no_grad():
                hold(at)
    kept[done < 0] = at.detach()[done < 0]
    return kept, done


# What is wanted ------------------------------------------------------------------------------------------------------------

def _wanted(views, classes, look_for, share, conditions, brushed):
    """The range asked for of each class or formula, as its lowest and highest share. None is an open end."""
    wanted = _ranges_brushed(views, brushed) if len(brushed) else {look_for: (share[0] / 100, share[1] / 100)}
    wanted = {text: (low if low > 0 else None, high if high < 1 else None) for text, (low, high) in wanted.items() if text}
    for text, low, high in (_condition(one, classes) for one in conditions):
        least, most = wanted.get(text, (None, None))
        wanted[text] = (low if least is None else least if low is None else max(low, least), high if most is None else most if high is None else min(high, most))
    wanted = {text: ends for text, ends in wanted.items() if ends != (None, None)}
    if not wanted:
        raise ValueError("Nothing is asked for: any view fills 0 to 100% with each class. Choose a class and a smaller range, or brush the views.")
    for text, (low, high) in wanted.items():
        if low is not None and high is not None and low > high:
            raise ValueError(f"No view can have {text} at {low:g} or more and at {high:g} or less.")
        if low is not None and high is not None and high - low < NARROWEST:
            wanted[text] = ((low + high - NARROWEST) / 2, (low + high + NARROWEST) / 2)
    return wanted


def _ranges_brushed(views, brushed):
    """The ranges that a brush on a plot of *views* means, by the ``view_id`` of those it picked: of the fewest classes whose
    ranges alone pick the same views, which are the axes brushed. The plot draws the views of the lowest ``sample``, so one
    past the last of those picked may not have been there to pick."""
    picked, many = views["view_id"].isin(brushed).to_numpy(), len(set(brushed))
    if picked.sum() < many:
        raise ValueError(f"{many - picked.sum():,} of the {many:,} views brushed are not among those held out now. Brush again, or clear the brush.")
    there = views["sample"].to_numpy() <= views.loc[picked, "sample"].max()
    ranges = {name.removeprefix(SHARE): (float(views.loc[picked, name].min()), float(views.loc[picked, name].max())) for name in views if name.startswith(SHARE)}
    inside = {name: views[f"{SHARE}{name}"].between(*ends).to_numpy() for name, ends in ranges.items()}
    kept = sorted(ranges, key=lambda name: inside[name][there].sum())  # the narrowest first, so that the widest goes first
    for name in reversed(tuple(kept)):
        rest = [other for other in kept if other != name]
        if rest and np.array_equal(np.logical_and.reduce([inside[other] for other in rest])[there], picked[there]):
            kept = rest
    return {name: ranges[name] for name in kept}


def _condition(text, classes):
    """``"tree / (road + sidewalk) <= 1"`` as the text on its left, its lowest and its highest value."""
    parts = re.fullmatch(r"\s*([^<>=]+?)\s*([<>])=?\s*([^<>=]+?)\s*", text)
    if not parts:
        raise ValueError(f"{text!r} is no condition. Write one such as: tree >= 0.1")
    left, sign, right = parts.groups()
    try:
        end = float(right)
    except ValueError:
        raise ValueError(f"{text!r} needs a number on its right.") from None
    if left in classes and not 0 <= end <= 1:
        raise ValueError(f"{text!r} asks for a share that no view has. In a condition a share goes from 0 to 1, so 10% is 0.1.")
    if left not in classes:
        left = ast.unparse(_parsed(left, classes))  # two ways to space a formula are one
    return (left, end, None) if sign == ">" else (left, None, end)


_SIGNS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: lambda one, other: one / (other + 1e-9)}


def _parsed(text, classes):
    """A formula as Python reads it, or an error that says what one may hold."""
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError:
        tree = None
    if tree is None or not any(isinstance(part, ast.Name) for part in ast.walk(tree)):
        raise ValueError(f"{text!r} is no formula of these classes: {', '.join(classes)}.")
    return tree


def _formula(text, classes):
    """A class, by its name whatever that is, or a sum, difference, product or quotient of classes and numbers, as a function
    of their shares. No other code runs."""
    if text in classes:
        return lambda shares: shares[text]

    def read(part):
        if isinstance(part, ast.Name) and part.id in classes:
            return lambda shares: shares[part.id]
        if isinstance(part, ast.Constant) and type(part.value) in (int, float):
            return lambda shares: part.value
        if isinstance(part, ast.BinOp) and type(part.op) in _SIGNS:
            sign, left, right = _SIGNS[type(part.op)], read(part.left), read(part.right)
            return lambda shares: sign(left(shares), right(shares))
        raise ValueError(f"{text!r} may hold numbers, + - * / and these classes: {', '.join(classes)}.")
    return read(_parsed(text, classes))


def _inside(low, high, margin, share):
    """A range less *margin* at each end that is not open. A point of it is left at least, or the whole of a smaller one. An
    open end of a *share* is 0 or 1, past which no view goes. A formula has none."""
    least, most = 0.0 if share and low is None else low, 1.0 if share and high is None else high
    step = margin if least is None or most is None else min(margin, max(0.0, (most - least) / 2 - 0.005))
    return None if low is None else low + step, None if high is None else high - step


def _said(text, low, high):
    return f"{text} of {high:g} or less" if low is None else f"{text} of {low:g} or more" if high is None else f"{text} from {low:g} to {high:g}"


# Where to look -------------------------------------------------------------------------------------------------------------

def _within(area, known, crs):
    """One shape to look in: the part of *area* in the box *known* to the field, in its coordinate system *crs*, its corners in
    one order wherever its outline starts. A line counts a metre wide."""
    shape = (area.to_crs(crs) if area.crs is not None and crs is not None else area).geometry.union_all()
    if shape.is_empty:
        raise ValueError("The area to look in is empty. Draw one over ground that one can stand on.")
    shape = shape.intersection(known)
    if not shape.area:
        shape = shape.buffer(0.5)
    if shape.is_empty:
        raise ValueError("The area to look in lies outside the views that the field learned.")
    shape = shapely.normalize(shape)
    shapely.prepare(shape)
    return shape


def _spots_in(area, count, rng):
    """Random points in *area*, by the triangles it is made of, in one order however they come."""
    triangles = shapely.normalize(shapely.get_parts(shapely.constrained_delaunay_triangles(area)))
    triangles = triangles[np.lexsort(shapely.get_coordinates(triangles).reshape(-1, 8).T)]
    size = shapely.area(triangles)
    corner = shapely.get_coordinates(triangles).reshape(-1, 4, 2)[rng.choice(len(triangles), count, p=size / size.sum())]
    one, two = rng.random((2, count, 1))
    one, two = np.where(one + two > 1, 1 - one, one), np.where(one + two > 1, 1 - two, two)
    return corner[:, 0] + one * (corner[:, 1] - corner[:, 0]) + two * (corner[:, 2] - corner[:, 0])


def _outside(buildings, eyes, crs):
    """Which eyes are a metre or more from every building."""
    free = np.ones(len(eyes), bool)
    if buildings is not None and len(buildings):
        if buildings.crs is not None and crs is not None:
            buildings = buildings.to_crs(crs)
        low, high = foot_and_roof(buildings)
        who, what = shapely.STRtree(buildings.geometry.to_numpy()).query(shapely.points(eyes[:, :2]), predicate="dwithin", distance=1.0)
        free[who[(eyes[who, 2] < high[what] + 1) & (eyes[who, 2] > low[what] - 1)]] = False
    return free


def _spread(places, order, count, apart):
    """The first *count* of *order* that stand at least *apart* from every one taken before."""
    tree, taken, left = cKDTree(places), [], np.ones(len(places), bool)
    for one in order:
        if left[one]:
            taken.append(one)
            left[tree.query_ball_point(places[one], apart)] = False
            if len(taken) == count:
                break
    return np.array(taken, int)

"""The Map Editor's tools for a network of lines, in Python: the twin of
``utils/editFeatures/networkTools.ts``, with the id and the values an added
line takes (``nextId`` and ``carriedValues`` in ``layerModel.ts``).

A fix of a network (``network_fix.py``) works out its edits with these, so an
agent writes what a person's mouse writes: an end on a corner's own point,
both parts of a cut line through one point, the next id. The cases both sides
run are in ``utils/editFeatures/networkTools.cases.json``.

A geometry is GeoJSON, a point a list of its x and y, then a height where the
line has them. Each function measures in the coordinates it is given: the
page's own argument for where its map shows them is the pointer's alone.
"""
from __future__ import annotations

import math
import re
from typing import NamedTuple, Optional

from utk_curio.sandbox.util import js_values
from utk_curio.sandbox.util.area_check import _js_round
from utk_curio.sandbox.util.feature_edits import _VIEW_COLUMNS

#: The largest whole number the Map Editor's code holds.
LARGEST_NUMBER = 2 ** 53 - 1
#: The columns Autark and a stored table add (``isProperty`` in ``layerModel.ts``).
_ADDED_COLUMN = re.compile(r"__autk_layer|__index_level_[0-9]+__")


class Place(NamedTuple):
    """A place on a line: its *piece*, its *segment*, how far along that
    segment, *t* from 0 to 1, and its *distance* from where it was looked
    for."""

    piece: int
    segment: int
    t: float
    distance: float = 0.0


def corner_key(xy) -> tuple:
    """A point as lines meet at it: its x and y, each rounded to 1e-8, a half
    up; its height does not count."""
    return _js_round(xy[0] * 1e8), _js_round(xy[1] * 1e8)


def pieces_of(geometry) -> list:
    """The pieces of a line, each its points: a LineString's one, a
    MultiLineString's each, and none of another shape."""
    kind = geometry.get("type") if isinstance(geometry, dict) else None
    if kind == "LineString":
        return [geometry["coordinates"]]
    return list(geometry["coordinates"]) if kind == "MultiLineString" else []


def corners_of(geometries) -> list:
    """Every corner of the lines *geometries*, each point once, in their
    order."""
    found: dict = {}
    for geometry in geometries:
        for piece in pieces_of(geometry):
            for point in piece:
                found.setdefault(corner_key(point), point)
    return list(found.values())


def corner_near(corners, p, reach):
    """The corner of *corners* nearest *p* and no farther than *reach*, the
    last of those equally near; None when none is."""
    best, nearest = None, reach
    for corner in corners:
        distance = math.hypot(corner[0] - p[0], corner[1] - p[1])
        if distance <= nearest:
            best, nearest = corner, distance
    return best


def snap_ends(placed) -> list:
    """The points of a line through *placed*, each ``(at, corner)``: where the
    point is and the corner it snapped to, or None. The first and the last go
    on their corner's x and y; a point that leaves on the point before it is
    dropped."""
    ends = (0, len(placed) - 1)
    points = [list(corner[:2]) if corner is not None and i in ends else at for i, (at, corner) in enumerate(placed)]
    if not placed or (placed[0][1] is None and placed[-1][1] is None):
        return points
    return [point for i, point in enumerate(points) if i == 0 or corner_key(point) != corner_key(points[i - 1])]


def nearest_place(geometry, p) -> Optional[Place]:
    """The place on the line *geometry* nearest *p*, the first of those
    equally near; None for a shape with no segment."""
    best = None
    for k, piece in enumerate(pieces_of(geometry)):
        for i, (a, b) in enumerate(zip(piece, piece[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = dx * dx + dy * dy
            t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
            distance = math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])
            if best is None or distance < best.distance:
                best = Place(k, i, t, distance)
    return best


def split_place(geometry, p, reach) -> Optional[Place]:
    """Where a click at *p* splits the line *geometry*: the place nearest it,
    or within *reach* of an end of the line, the click or that place, that
    end, where a line does not split. None for a shape with no segment."""
    place = nearest_place(geometry, p)
    if place is None:
        return None
    at, piece = point_at(geometry, place), pieces_of(geometry)[place.piece]
    first, last = (min(math.hypot(end[0] - x, end[1] - y) for x, y, *_ in (p, at)) for end in (piece[0], piece[-1]))
    if min(first, last) > reach:
        return place
    return place._replace(segment=0, t=0.0) if first <= last else place._replace(segment=len(piece) - 2, t=1.0)


def point_at(geometry, place) -> Optional[list]:
    """The point at *place* on the line *geometry*, with every coordinate both
    ends of its segment have, a height among them; None where there is no such
    segment."""
    pieces = pieces_of(geometry)
    piece = pieces[place.piece] if place.piece < len(pieces) else []
    if place.segment + 1 >= len(piece):
        return None
    a, b = piece[place.segment], piece[place.segment + 1]
    return [v + (w - v) * place.t for v, w in zip(a, b)]


def split_line(geometry, place, at=None) -> Optional[tuple]:
    """``(before, after)``: the line *geometry*, of one piece, up to *place*
    and the rest from it, both through the point there, or through *at*, the
    point another line is cut at too. At a corner of the line each part keeps
    that corner once. None at either end of the line, where one part would
    have no length, and for a line of several pieces."""
    pieces = pieces_of(geometry)
    at = point_at(geometry, place) if at is None else at
    if len(pieces) != 1 or place.piece != 0 or at is None:
        return None
    points, i = pieces[0], place.segment
    if corner_key(at) == corner_key(points[i]):
        before, after = points[:i + 1], points[i:]
    elif corner_key(at) == corner_key(points[i + 1]):
        before, after = points[:i + 2], points[i + 1:]
    else:
        before, after = [*points[:i + 1], at], [at, *points[i + 1:]]
    if not has_length(before) or not has_length(after):
        return None
    several = geometry["type"] == "MultiLineString"
    return tuple({"type": geometry["type"], "coordinates": [part] if several else part} for part in (before, after))


def has_length(points) -> bool:
    """Whether a line through *points* has a length: they are not one corner."""
    return any(corner_key(point) != corner_key(points[0]) for point in points)


def split_edits(line, place, new_id) -> Optional[list]:
    """The two edits Split writes for *line*, its ``id``, ``geometry`` and
    ``values``: the line redrawn up to *place*, and the rest added as
    *new_id* with its values. None where it does not split there."""
    parts = split_line(line["geometry"], place)
    if parts is None:
        return None
    label = f"Split {js_values.string(line['id'])}"
    values = {"values": line["values"]} if line.get("values") else {}
    return [
        {"op": "geometry", "ids": [line["id"]], "geometry": parts[0], "label": label},
        {"op": "add", "id": new_id, "geometry": parts[1], **values, "label": label},
    ]


def carried_values(properties, key) -> tuple:
    """``(values, left)``: the *properties* of a line that a part of it, added
    as a line, keeps (``carriedValues`` in ``layerModel.ts``): each but its id
    in the column *key*, those a view, Autark or a stored table adds, and the
    empty ones. *left* names those an edit cannot hold: a list, an object, or
    a number too large for the node's code, which the page's rule keeps."""
    values, left = {}, []
    for column, value in (properties or {}).items():
        if value is None or column == key or column in _VIEW_COLUMNS or _ADDED_COLUMN.fullmatch(column) or (
                isinstance(value, float) and not math.isfinite(value)):
            continue
        if isinstance(value, (list, dict)) or (isinstance(value, (int, float)) and abs(value) > LARGEST_NUMBER):
            left.append(column)
        else:
            values[column] = value
    return values, left


def next_id(ids, edits, layer=None, own_layer=None):
    """The id the next line added to *layer* takes: one more than the largest
    of *ids*, those its features hold in the node's input, when each is a
    number, else the first of ``new-1``, ``new-2``, ... that is none of them.
    The adds *edits* holds on that layer count too, one switched off among
    them: *edits* is the node's whole list, whose edits that name no layer are
    on its own, *own_layer*. An id that is None is none."""
    added = [edit.get("id") for edit in edits if edit.get("op") == "add"
             and (own_layer if edit.get("layer") is None else edit["layer"]) == layer]
    taken = [value for value in [*ids, *added] if value is not None]
    if taken and all(js_values.is_number(value) and math.isfinite(value) for value in taken):
        most = max(taken) + 1
        return int(most) if float(most).is_integer() else most
    used, count = {value for value in taken if isinstance(value, str)}, 1
    while f"new-{count}" in used:
        count += 1
    return f"new-{count}"

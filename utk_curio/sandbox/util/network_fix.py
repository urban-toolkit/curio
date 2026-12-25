"""Mending a network of lines: what each fix of a call changes, for ``fix`` in
``reads/networks.py``, worked out on the lines as the fixes before it leave
them.

A fix names lines, never a place. Where two lines meet is found in metres, as
the check finds it (``network_check.py``), and written in the layer's own
coordinates by the rules of the Map Editor's mouse tools
(``network_tools.py``), so the two lines a fix joins hold one corner to the
last digit, and every corner it does not touch keeps its digits.

- ``snap``: each open end of ``line`` within the tolerance moves onto ``to``:
  onto its nearest corner within the tolerance, as the mouse snaps an end, else
  onto the place nearest it, which becomes a corner. Where ``to`` passes the end
  twice, it is the nearer pass. An end that lies on ``to`` already stays, and
  ``to`` gets a corner at the end's own point; so it does at every end on it when
  the fix names ``to`` alone.
- ``split``: both lines are cut wherever they cross, through one point.
- ``join``: the end of ``line`` nearest ``to`` gets one more corner, on ``to``.
- ``remove``: a line drawn twice with ``to`` goes, and the ends that met it move
  onto ``to``, but for one at which a third line passes; or, shorter than
  ``shorterThan``, the whole part cut off from the rest that ``line`` is in, or
  ``line`` alone when it is a dead end.

Two lines on different levels meet only as the check says (``Network.away``): an
end lands on the other's own end, and where one only passes the other no fix fits.

Where a line is cut or gets a corner, the height there is its own. An end that
moves onto another line takes that one's height, or keeps its own when the
other has none.

A fix that does not fit changes nothing and says why (:class:`Misfit`), and the
next is worked out without it.
"""
from __future__ import annotations

import math
from itertools import takewhile
from typing import NamedTuple

import numpy as np

from utk_curio.sandbox.util import js_values, network_check, network_tools
from utk_curio.sandbox.util.feature_edits import _id_key
from utk_curio.sandbox.util.network_check import ON_A_LINE
from utk_curio.sandbox.util.network_tools import corner_key

#: How far a ``join`` reaches: so many times the tolerance, at most so many
#: metres.
JOIN_TIMES = 5
JOIN_MOST = 25.0
#: The longest part or dead end a ``remove`` takes, in metres: the long side of
#: a Chicago block.
REMOVE_MOST = 200.0


class Misfit(Exception):
    """Why a fix does not fit the network: *why*, a code, and what it names."""

    def __init__(self, why, **meta):
        super().__init__(why)
        self.told = {"why": why, **meta}


class _Done(Exception):
    """A fix before this one in the call did it already."""


class Line(NamedTuple):
    """A line as the fixes so far leave it: its *id*, its *shape* in the
    layer's own coordinates, and the place in the layer of the line it is, or
    is a part of (*of*)."""

    id: object
    shape: object
    of: int


class _End(NamedTuple):
    """An end of a line: the *line*, by its place, and its *piece*; whether it
    is the piece's *last* point or its first; where it is, in metres (*xy*) and
    in the layer's own coordinates (*own*); and its place among the network's
    ends (*at*)."""

    line: int
    piece: int
    last: bool
    xy: list
    own: list
    at: int


# ── what lies where ──────────────────────────────────────────────────────────

def _nearest(network, end, lines, seen=False) -> tuple:
    """``(line, metres)``: which of *lines* the end *end* is nearest where it
    would meet it (``Network.away``), or, with *seen*, as seen from above."""
    import shapely

    lines = np.array(lines)
    apart = shapely.distance(shapely.Point(end.xy), network.metres[lines]) if seen else network.away(
        np.full(len(lines), end.at), lines)
    return int(lines[np.argmin(apart)]), float(apart.min())


def _on_one_level(network, a, b) -> bool:
    return bool(network.on_one_level(np.array([a]), np.array([b]))[0])


def _touching(network, lines) -> list:
    """The other lines of *network* that one of *lines* meets, as the check
    tells: lies on, when they are on one level."""
    a, b = network.tree.query(network.metres[lines], predicate="dwithin", distance=ON_A_LINE)
    a = np.array(lines)[a]
    meet = network_check._meet(network, a, b, network.metres[a], network.metres[b])
    return sorted({*b[meet].tolist()} - {*lines})


def _ends(network, line) -> list:
    """The ends of the line *line* of *network*."""
    import shapely

    first, own = int(network.start[line]), shapely.get_coordinates(network.own[line])
    counts = shapely.get_num_coordinates(shapely.get_parts(network.own[line]))
    starts, ends = first + np.cumsum(counts) - counts, []
    for at in network.ends_of(line):
        corner = int(network.ends[at])
        piece = int(np.searchsorted(starts, corner, side="right")) - 1
        ends.append(_End(
            line, piece, bool(corner != starts[piece]), network.xy[corner].tolist(), own[corner - first].tolist(), at))
    return ends


def _share_a_corner(network, a, b) -> bool:
    """Whether the lines *a* and *b* hold one point as a corner."""
    corners = network.corner[network.corners_of(a)]
    return bool(network.holds(np.full(len(corners), b), corners).any())


def _drawn_twice(network, a, b, tolerance) -> bool:
    """Whether the lines *a* and *b* are one drawn twice, as the check finds."""
    short, long = sorted((a, b), key=lambda line: (round(float(network.lengths[line]), 3), -line))
    return _on_one_level(network, a, b) and network_check._runs_beside(
        network, short, long, network_check.beside_within(tolerance)) is not None


def _bare_ends_on(network, line, tolerance) -> list:
    """The ends of other lines that lie on the line *line* where it holds no
    corner at their very points, as the check finds a ``touch``: none of a line
    drawn twice with it."""
    found = []
    for other in _touching(network, [line]):
        ends = [end for end in _ends(network, other) if _nearest(network, end, [line])[1] <= ON_A_LINE
                and not network.share_a_corner_at(line, other, end.xy)]
        if ends and not _drawn_twice(network, line, other, tolerance):
            found += ends
    return found


# ── a line a fix changes ─────────────────────────────────────────────────────

class _Draft:
    """A line while a fix changes it: its *pieces*, each corner its own
    coordinates and where it is in metres. *change* says what was done to it:
    ``corner``, it got a corner, or ``end``, an end of it went elsewhere;
    *cuts* holds the corners it is cut at, by ``corner_key``."""

    def __init__(self, shape, xy):
        import shapely

        heights = bool(shapely.has_z(shape)) and bool(np.isfinite(shapely.get_coordinates(shape, include_z=True)).all())
        places = iter(xy)
        self.pieces = [
            [(own, next(places)) for own in shapely.get_coordinates(piece, include_z=heights).tolist()]
            for piece in shapely.get_parts(shape)
        ]
        self.kind = shape.geom_type
        self.change = None
        self.cuts: set = set()

    def place(self, xy):
        """``(place, own, at)``: the place on the line nearest *xy*
        (``nearest_place``), in its own coordinates and in metres."""
        own, metres = (
            {"type": "MultiLineString", "coordinates": [[corner[side] for corner in piece] for piece in self.pieces]}
            for side in (0, 1)
        )
        place = network_tools.nearest_place(metres, xy)
        return place, network_tools.point_at(own, place), network_tools.point_at(metres, place)

    def corner_near(self, xy, reach):
        """``(own, at)`` of the corner nearest *xy* within *reach*, the one the
        mouse would snap to, or None."""
        corners = [(*at, (own, at)) for piece in self.pieces for own, at in piece]
        near = network_tools.corner_near(corners, xy, reach)
        return near and near[2]

    def nearest(self, xy):
        """``(own, at)`` of the place on the line nearest *xy*, or of the
        corner that place lies on."""
        _place, own, at = self.place(xy)
        return self.corner_near(at, ON_A_LINE) or (own, at)

    def closing(self, end, reach) -> tuple:
        """``(there, short, flat)`` of the piece *end* is an end of: the
        ``corner_key`` of its other end, whether it goes nowhere beyond *reach*
        of *end*, and whether it would lie on itself with both its ends there."""
        piece = self.pieces[end.piece]
        left = [corner_key(own) for own, _at in (piece[:-1] if end.last else piece[:0:-1])]
        return left[0], all(math.dist(at, end.xy) <= reach for _own, at in piece), len(set(left)) < 3

    def landing(self, xy, reach, but=frozenset()):
        """``(own, at)`` of where an end at *xy* lands: the corner nearest it
        within *reach*, by its ``corner_key`` none of *but*, or else the place
        nearest it. Of a line that passes *xy* twice, only the nearer pass's
        corners count: those it leads to from that place without going out of
        *reach*."""
        place = self.place(xy)[0]
        piece, middle = self.pieces[place.piece], place.segment + 1
        passing = [
            corner for way in (reversed(piece[:middle]), piece[middle:])
            for corner in takewhile(lambda corner: math.dist(corner[1], xy) <= reach, way)
            if corner_key(corner[0]) not in but
        ]
        near = network_tools.corner_near([(*corner[1], corner) for corner in passing], xy, reach)
        return near[2] if near else self.nearest(xy)

    def hold(self, own, at) -> tuple:
        """Give the line a corner at *own*, *at* in metres, a place that lies
        on it, unless it has one there: ``(own, at)`` of the corner, whose
        height is the line's own."""
        for held in (corner for piece in self.pieces for corner in piece):
            if corner_key(held[0]) == corner_key(own):
                return held
        place, here, _at = self.place(at)
        piece = self.pieces[place.piece]
        before = place.segment + 1
        if corner_key(piece[0][0]) != corner_key(piece[-1][0]):
            # Beside an end of the line, the corner is its new end.
            if place.segment == 0 and place.t == 0:
                before = 0
            elif place.segment == len(piece) - 2 and place.t == 1:
                before = len(piece)
        piece.insert(before, ([*own[:2], *here[2:]], at))
        self.change = self.change or "corner"
        return piece[before]

    def cut(self, own, at) -> None:
        """Cut the line at the corner *own*, which it gets when it has none."""
        self.hold(own, at)
        self.cuts.add(corner_key(own))

    def end_at(self, end, own, at, keep=False) -> None:
        """Move the end *end* to *own*, *at* in metres, a point of another
        line, whose height it takes on a line with heights, or keeps its own
        when that one has none. With *keep* the point it leaves stays a corner."""
        piece, last = self.pieces[end.piece], end.last
        held = piece[-1 if last else 0][0]
        moved = ([*own[:2], *(own[2:3] or held[2:3])[:len(held) - 2]], at)
        if keep:
            piece.insert(len(piece) if last else 0, moved)
        else:
            piece[-1 if last else 0] = moved
            if len(piece) > 2 and corner_key(piece[-2 if last else 1][0]) == corner_key(own):
                del piece[-2 if last else 1]
        self.change = "end"

    def parts(self) -> list:
        """The line's shape as GeoJSON; of a line of one piece that is cut, its
        parts' in their order, both through the corner between them. A cut that
        would leave a part with no length is none."""
        pieces = [[own for own, _at in piece] for piece in self.pieces]
        if len(pieces) > 1:
            return [{"type": self.kind, "coordinates": pieces}]
        points, parts = pieces[0], [pieces[0][:1]]
        for at, point in enumerate(points[1:], start=1):
            parts[-1].append(point)
            if corner_key(point) in self.cuts and all(map(network_tools.has_length, (parts[-1], points[at:]))):
                parts.append([point])
        return [{"type": self.kind, "coordinates": part if self.kind == "LineString" else [part]} for part in parts]


# ── the fixes ────────────────────────────────────────────────────────────────

class Mending:
    """The lines of a layer while the fixes of a call mend them, one after the
    other (:meth:`take`): the *network* they are and its *groups*
    (``network_check.problems``), the *ids* and the *shapes* of its lines, how
    many rows of the layer hold each id (*held*, by ``_id_key``), the
    *tolerance* in metres, and *new_ids*, an iterator of the ids lines take
    that a fix adds."""

    def __init__(self, network, groups, ids, shapes, held, tolerance, new_ids):
        self.first = self.network = network
        self.lines = [Line(line_id, shape, of) for of, (line_id, shape) in enumerate(zip(ids, shapes))]
        self.tolerance = tolerance
        #: What each fix changed, in the call's order; the fixes that one
        #: before them did already; and why each of the others does not fit.
        self.fixes: list = []
        self.left_out: list = []
        self.misfits: list = []
        #: The place in the layer of the line each added line is a part of, by
        #: the added line's id; and how many lines the fixes remove, and their
        #: length in metres.
        self.part_of: dict = {}
        self.gone, self.gone_metres = 0, 0.0
        self._groups, self._ids, self._held, self._new_ids = groups, ids, held, new_ids
        self._places: dict = {}
        for of, line_id in enumerate(ids):
            for name in (_id_key(line_id), ("text", js_values.string(line_id))):
                self._places.setdefault(name, []).append(of)
        self._pairs: set = set()
        self._gone_by: dict = {}
        self._begin()

    def _begin(self) -> None:
        """What one fix does: the lines it changes (*drafts*) and removes
        (*gone*), those it ends a line on or cuts one at (*on*), those whose
        ends stay where one gets a corner (*ending*), all by their places, and
        how far it moves an end (*moved*, in metres)."""
        self._drafts: dict = {}
        self._gone: list = []
        self._on: list = []
        self._ending: list = []
        self._moved = 0.0

    def take(self, number, asked) -> None:
        """Work out the fix *asked*, the call's *number*-th: ``fix`` and what
        it names, ``line``, ``to`` and ``shorterThan``. It changes the lines,
        is left out, or does not fit."""
        told = {"n": number, **asked}
        self._begin()
        try:
            found = {name: self._find(asked, name) for name in ("line", "to") if name in asked}
            told.update({name: self._ids[self.lines[at[0]].of] for name, at in found.items()})
            one, other = found.get("line"), found.get("to")
            pair = frozenset(self.lines[at[0]].of for at in found.values())
            if len(pair) < len(found):
                raise Misfit("same-line")
            if asked["fix"] == "snap":
                kind = self._snap(one, other) if one else self._corners(other)
            elif asked["fix"] == "split":
                kind = self._split(one, other)
            elif asked["fix"] == "join":
                kind = self._join(one, other)
            else:
                kind = self._remove_twin(one, other) if other else self._remove_loose(one, asked["shorterThan"])
            self._settle(told, kind)
            self._pairs.add(pair)
        except _Done:
            self.left_out.append(told)
        except Misfit as misfit:
            self.misfits.append({**told, **misfit.told})

    def _find(self, asked, name) -> list:
        """The line *asked* names as its *name*, by its id, or by its id's text
        when none has that very id: the places of the parts it is in now, one
        while no fix cut it."""
        wanted = asked[name]
        places, count = self._named(wanted)
        if not places:
            raise Misfit("no-line", id=wanted)
        if count > 1:
            raise Misfit("shared-id", id=wanted, count=count)
        now = [at for at, line in enumerate(self.lines) if line.of == places[0]]
        if not now and name == "line" and asked["fix"] == "remove":
            raise _Done
        if not now:
            raise Misfit("gone", id=wanted, by=self._gone_by[places[0]])
        return now

    def _named(self, wanted) -> tuple:
        """``(places, count)``: the lines the id *wanted* names, by that very id
        or by its text when none has it, as their places in the layer, and how
        many of its rows hold the id."""
        places = self._places.get(_id_key(wanted)) or self._places.get(("text", js_values.string(wanted))) or []
        return places, max(len(places), self._held[_id_key(self._ids[places[0]])]) if places else 0

    def _draft(self, at) -> _Draft:
        if at not in self._drafts:
            self._drafts[at] = _Draft(self.lines[at].shape, self.network.xy[self.network.corners_of(at)].tolist())
        return self._drafts[at]

    def _ends_of(self, found, cut=False) -> list:
        """The ends of the line *found*, but for those a fix cut it at, where
        two of its parts meet; with *cut* those alone."""
        return [
            end for at in found for end in _ends(self.network, at)
            if cut == any(self.network.share_a_corner_at(at, part, end.xy) for part in found if part != at)
        ]

    def _lying_on(self, end) -> list:
        """The other lines the end *end* lies on (``Network.away``)."""
        import shapely

        on = self.network.tree.query(shapely.Point(end.xy), predicate="dwithin", distance=ON_A_LINE)
        on = on[on != end.line]
        return on[self.network.away(np.full(len(on), end.at), on) <= ON_A_LINE].tolist()

    def _is_open(self, end) -> bool:
        """Whether *end* lies on no other line but one drawn twice with its own."""
        return all(_drawn_twice(self.network, end.line, at, self.tolerance) for at in self._lying_on(end))

    def _ends_at(self, end) -> list:
        """The ends of other lines that lie on *end*."""
        ends = [its for at in self._lying_on(end) for its in _ends(self.network, at)]
        return [its for its in ends if math.dist(its.xy, end.xy) <= ON_A_LINE]

    def _can_move(self, end, but=()) -> bool:
        """Whether every other line *end* lies on ends there too, and so moves
        with it, one drawn twice with its own and those in *but* left out."""
        ending = {its.line for its in self._ends_at(end)}
        return all(at in ending or at in but or _drawn_twice(self.network, end.line, at, self.tolerance)
                   for at in self._lying_on(end))

    def _comes_from(self, end, on) -> bool:
        """Whether the line of *end* meets the line *on* within the tolerance
        of that end, does not only go past it there, and is joined to it near
        by, as the check tells: a line that comes back beside its own start is
        not."""
        import shapely

        network, line, its = self.network, np.array([end.line]), np.array([on])
        around = shapely.intersection(network.metres[line], shapely.buffer(shapely.Point(end.xy), self.tolerance))
        if not network_check._meet(network, line, its, around, network.metres[its])[0] or any(
                math.dist(place[2], end.xy) <= self.tolerance
                for place in network_check.crossings_of(network, line, its)):
            return False
        return bool(network_check._joined_within(network, np.array([end.at]), its, 2 * self.tolerance)[0])

    def _meet(self, one, other) -> bool:
        """Whether the lines *one* and *other* meet anywhere (:func:`_touching`)."""
        return any(other_one in _touching(self.network, [at]) for at in one for other_one in other)

    def _tip(self, end, on, reach, but=()):
        """``(own, at)`` of where the end *end* meets the line *on* when that
        is on another level: its end nearest *end* within *reach*, by its
        ``corner_key`` none of *but*. None on one level, or with no such end."""
        if _on_one_level(self.network, end.line, on):
            return None
        tips = ((math.dist(tip.xy, end.xy), tip.own, tip.xy) for tip in _ends(self.network, on) if corner_key(tip.own) not in but)
        near, *place = min(tips, default=(math.inf,))
        return place if near <= reach else None

    def _unless_over(self, one, other, reach, why) -> Misfit:
        """*why*, or that the lines *one* and *other* are on different levels
        when they are, and within *reach* metres of each other from above."""
        import shapely

        over = not _on_one_level(self.network, one[0], other[0]) and shapely.distance(
            self.network.metres[one][:, None], self.network.metres[other]).min() <= reach
        return Misfit("other-level") if over else why

    def _nothing_to_do(self, one, other, why):
        """Raise why a fix of the lines *one* and *other* changes nothing: it is
        left out when a fix before it was of the two or joined them; else the
        one ends on the other (:meth:`_turned`), the two were joined already,
        or it is *why*."""
        lines = [self.lines[found[0]].of for found in (one, other)]
        joined = any(_share_a_corner(self.network, a, b) for a in one for b in other)
        if frozenset(lines) in self._pairs or (joined and not _share_a_corner(self.first, *lines)):
            raise _Done
        raise self._turned(other, one) or self._turned(one, other) or (Misfit("already") if joined else why)

    def _turned(self, ending, ons=None) -> Misfit | None:
        """Why a fix that has nothing to do was asked the wrong way round: the
        line *ending* has an end on another, one of *ons* or any with None,
        which holds no corner there. A snap that names that other line alone
        gives it one. None when there is no such end, or when the id of the
        line it is on names another too, so that no fix takes it."""
        for at in ending:
            for on in _touching(self.network, [at]) if ons is None else ons:
                of = self.lines[on].of
                if self._named(js_values.string(self._ids[of])) == ([of], 1) and any(
                        end.line == at for end in _bare_ends_on(self.network, on, self.tolerance)):
                    return Misfit("ends-on", ends=self._ids[self.lines[at].of], id=self._ids[of])
        return None

    def _corner_at(self, end, on) -> None:
        """Give the line *on* a corner at *end*, which lies on it, unless the
        two share one there."""
        if not self.network.share_a_corner_at(on, end.line, end.xy):
            self._draft(on).hold(end.own, end.xy)
            self._on.append(on)
            self._ending.append(end.line)

    def _land(self, end, on) -> None:
        """Move *end*, with the ends that lie on it, onto the line *on*: onto
        the end of one on another level (:meth:`_tip`), else onto its nearest
        corner within the tolerance, else onto the place nearest it
        (:meth:`_Draft.landing`). A piece that has its other end there closes
        on it, but for a short one, which is joined there already and keeps its
        length, and one that would lie on itself, there and back, which lands
        beside that corner."""
        its, near = self._draft(on), 2 * self.tolerance
        ends = [moving for moving in (end, *self._ends_at(end)) if moving.line != on]
        closings = [self._draft(moving.line).closing(moving, near) for moving in ends]
        but = {there for there, short, flat in closings if flat and not short}
        corner = self._tip(end, on, self.tolerance, but) or its.landing(end.xy, self.tolerance, but)
        for moving in ends:
            mine = self._draft(moving.line)
            there, short, flat = mine.closing(moving, near)
            if corner_key(corner[0]) == there and (short or flat):
                continue
            corner = its.hold(*corner)
            # A line that ends on the side that moves stays on it, at a corner.
            for held in _bare_ends_on(self.network, moving.line, self.tolerance):
                place = mine.place(held.xy)[0]
                side = len(mine.pieces[moving.piece]) - 2 if moving.last else 0
                if (place.piece, place.segment) == (moving.piece, side) and math.dist(held.xy, moving.xy) > ON_A_LINE:
                    mine.hold(held.own, held.xy)
            mine.end_at(moving, *corner)
            self._moved = max(self._moved, math.dist(moving.xy, corner[1]))
            self._on.append(on)

    def _snap(self, one, other) -> str:
        moves, gaps = [], []
        for end in self._ends_of(one):
            on, apart = _nearest(self.network, end, other)
            if apart <= ON_A_LINE:
                self._corner_at(end, on)
            elif self._can_move(end):
                gaps.append(_nearest(self.network, end, other, seen=True)[1])
                if apart <= self.tolerance and not self._comes_from(end, on):
                    moves.append((apart, end, on))
        # An end other lines end at goes only when no open one does. Of two
        # that would land on one place, the nearer one moves.
        moves = [move for move in moves if self._is_open(move[1])] or moves
        for _metres, end, on in sorted(moves, key=lambda move: move[0]):
            self._land(end, on)
        if not any(draft.change for draft in self._drafts.values()):
            self._nothing_to_do(one, other, Misfit("meets") if self._meet(one, other) else self._unless_over(
                one, other, self.tolerance, _too_far(min(gaps), self.tolerance) if gaps else Misfit("no-open-end")))
        return "snap-end" if self._moved else "corner"

    def _corners(self, other) -> str:
        for at in other:
            for end in _bare_ends_on(self.network, at, self.tolerance):
                self._corner_at(end, at)
        if not self._drafts and _bare_ends_on(self.first, self.lines[other[0]].of, self.tolerance):
            raise _Done
        if not self._drafts:
            raise self._turned(other) or Misfit("no-end-on-it")
        return "corner"

    def _split(self, one, other) -> str:
        network = self.network
        for a in one:
            for b in other:
                for _a, _b, xy, own in network_check.crossings_of(network, [a], [b]):
                    mine, its = self._draft(a), self._draft(b)
                    # A corner of either within 5 cm is the point both are cut at.
                    corner = mine.corner_near(xy, ON_A_LINE) or its.corner_near(xy, ON_A_LINE) or (own.tolist(), xy.tolist())
                    mine.cut(*corner)
                    its.cut(*corner)
        # Where a fix before cut the one on the other, the other is cut too.
        for parts, others in ((one, other), (other, one)):
            for end in self._ends_of(parts, cut=True):
                for at in others:
                    if _nearest(network, end, [at])[1] <= ON_A_LINE and not network.share_a_corner_at(at, end.line, end.xy):
                        self._draft(at).cut(end.own, end.xy)
                        self._on.append(end.line)
        for at, draft in self._drafts.items():
            if len(draft.pieces) > 1:
                raise Misfit("several-pieces", id=self.lines[at].id, pieces=len(draft.pieces))
        if not self._drafts:
            if network_check.crossings_of(self.first, *([self.lines[found[0]].of] for found in (one, other))):
                raise _Done
            self._nothing_to_do(one, other, self._unless_over(one, other, ON_A_LINE, Misfit("do-not-cross")))
        return "split"

    def _join(self, one, other) -> str:
        ends = [(end, *_nearest(self.network, end, other)) for end in self._ends_of(one)]
        if not ends:
            raise Misfit("no-open-end")
        end, on, apart = min(ends, key=lambda near: near[2])
        if apart <= ON_A_LINE:
            self._corner_at(end, on)
            if not self._drafts:
                self._nothing_to_do(one, other, Misfit("already"))
            return "corner"
        if self._meet(one, other):
            self._nothing_to_do(one, other, Misfit("meets"))
        reach = min(JOIN_TIMES * self.tolerance, JOIN_MOST)
        if apart > reach:
            seen = min(_nearest(self.network, end, other, seen=True)[1] for end, *_on in ends)
            raise self._unless_over(one, other, reach, _too_far(seen, reach))
        corner = self._draft(on).hold(*(self._tip(end, on, reach) or self._draft(on).nearest(end.xy)))
        self._draft(end.line).end_at(end, *corner, keep=True)
        self._moved = apart
        self._on.append(on)
        return "join"

    def _remove_twin(self, one, other) -> str:
        within, lines = network_check.beside_within(self.tolerance), [self.lines[found[0]].of for found in (one, other)]
        if network_check._runs_beside(self.first, *lines, within) is None:
            raise Misfit("not-a-duplicate", within=within)
        if not _on_one_level(self.first, *lines):
            raise Misfit("other-level")
        for at in _touching(self.network, one):
            for end in _ends(self.network, at) if at not in other else ():
                if _nearest(self.network, end, one)[1] > ON_A_LINE:
                    continue
                # On whatever level, what ends on the line that goes ends on its twin.
                on, apart = _nearest(self.network, end, other, seen=True)
                if apart <= ON_A_LINE:
                    self._corner_at(end, on)
                elif self._can_move(end, but=one):
                    self._land(end, on)
        self._gone = one
        return "near-duplicate"

    def _remove_loose(self, one, shorter_than) -> str:
        if self._groups is None:
            self._groups = network_check.problems_and_groups(self.network, self.tolerance)[1]
        groups, lengths, ways = np.asarray(self._groups), self.network.lengths, []
        if groups[one[0]] != np.argmax(np.bincount(groups, weights=lengths)):
            ways.append(("cut-off-part", np.flatnonzero(groups == groups[one[0]]).tolist()))
        loose = [at for at in one if self._is_dead_end(at)]
        if loose:
            ways.append(("dead-end", [min(loose, key=lambda at: lengths[at])]))
        if not ways:
            raise Misfit("not-loose")
        for kind, going in ways:
            if lengths[going].sum() < shorter_than:
                self._gone = going
                return kind
        kind, going = ways[0]
        raise Misfit("too-long", kind=kind, metres=_up(lengths[going].sum()), lines=len(going))

    def _is_dead_end(self, at) -> bool:
        """Whether the line *at* has an open end, and meets the others at one
        place alone."""
        import shapely

        network, others = self.network, np.array(_touching(self.network, [at]), dtype=np.int64)
        near = shapely.buffer(shapely.union_all(network.metres[others]), ON_A_LINE)
        pieces = shapely.get_parts(shapely.intersection(network.metres[at], near))
        # Where one on another level only passes over or under is no place they meet at.
        piece, other = np.indices((len(pieces), len(others))).reshape(2, -1)
        meet = network_check._meet(
            network, np.full(len(other), at), others[other], pieces[piece], network.metres[others[other]])
        return len(set(piece[meet])) == 1 and any(map(self._is_open, _ends(network, at)))

    def _settle(self, told, kind) -> None:
        """Make what the fix *told*, of the kind *kind*, worked out the
        network's, and keep what it changed, by the lines' ids: those it ended
        a line on (``on``), those that end where one got a corner (``lines``),
        those with another shape (``redrew``) or only a corner more
        (``cornered``), those it ``added``, each with the line it was a part
        of, and those it ``removed``. It does not fit when a line it changes
        shares its id."""
        from shapely.geometry import shape

        parts = {at: draft.parts() for at, draft in self._drafts.items() if at not in self._gone}
        parts = {at: shapes for at, shapes in parts.items() if len(shapes) > 1 or self._drafts[at].change}
        for at in (*self._gone, *parts):
            self._can_write(self.lines[at].id)
        edits, added, now = [], [], {at: [] for at in self._gone}
        for at, shapes in parts.items():
            line = self.lines[at]
            edits.append({"op": "geometry", "ids": [line.id], "geometry": shapes[0]})
            now[at] = [line._replace(shape=shape(shapes[0]))]
            for part in shapes[1:]:
                new = next(self._new_ids)
                self._can_write(new)
                edits.append({"op": "add", "id": new, "geometry": part})
                added.append({"id": new, "of": line.id})
                now[at].append(Line(new, shape(part), line.of))
                self.part_of[new] = line.of
        if self._gone:
            edits.append({"op": "remove", "ids": [self.lines[at].id for at in self._gone]})
        redrew = [at for at, shapes in parts.items() if len(shapes) > 1 or self._drafts[at].change == "end"]
        metres = float(self.network.lengths[self._gone].sum()) if self._gone else self._moved
        self.fixes.append({
            **told, "kind": kind, "edits": edits, **({"metres": max(0.1, round(metres, 1))} if metres else {}),
            "on": [self.lines[at].id for at in dict.fromkeys(self._on)],
            "lines": [self.lines[at].id for at in dict.fromkeys(self._ending)],
            "redrew": [self.lines[at].id for at in redrew],
            "cornered": [self.lines[at].id for at in parts if at not in redrew],
            "added": added, "removed": [self.lines[at].id for at in self._gone],
        })
        for at in self._gone:
            self._gone_by.setdefault(self.lines[at].of, told["n"])
            self.gone += 1
            self.gone_metres += float(self.network.lengths[at])
        # Lines that go join no others, so what was cut off still is; any other
        # change may join two parts.
        self._groups = None if parts or self._groups is None else [
            group for at, group in enumerate(self._groups) if at not in now]
        self.lines = [line for at, before in enumerate(self.lines) for line in now.get(at, (before,))]
        self.network = self.first.with_lines([line.shape for line in self.lines], [line.of for line in self.lines])

    def _can_write(self, line_id) -> None:
        """An edit reaches every row of its id, and the node's code holds no
        whole number past ``network_tools.LARGEST_NUMBER``."""
        count = self._held[_id_key(line_id)]
        if count > 1:
            raise Misfit("shared-id", id=line_id, count=count)
        if isinstance(line_id, int) and abs(line_id) > network_tools.LARGEST_NUMBER:
            raise Misfit("id-too-large", id=line_id)


def _up(metres) -> float:
    """*metres* to 0.1, rounded up: a length too great never reads as one that is not."""
    return math.ceil(round(float(metres), 6) * 10) / 10


def _too_far(apart, reach) -> Misfit:
    return Misfit("too-far", metres=_up(apart), reach=reach)

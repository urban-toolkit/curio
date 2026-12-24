"""Where the lines of a network fail to join: the geometry of ``network.check``
(``reads/networks.py``), over the lines of one layer by their place in it.

A router joins two lines only at a point both hold as a corner, so a sound
network is one whose lines share a corner wherever they meet. The problems, in
the order they are numbered:

- ``end``: an end on no other line, within the tolerance of one, and not joined
  to that one by the lines within twice the tolerance that lie on each other: a
  short path is joined to the line it comes from, and a line drawn past its
  junction to those that meet there. Two ends that face each other count once.
- ``crossing``: two lines cross inside both, and share no corner there.
- ``touch``: another line's end lies on the line, which holds no corner at that
  very point: one for the line, however many end on it. Ends that lie on each
  other and are not one point count once, on the first of their lines.
- ``duplicate``: a line that lies within :data:`BESIDE` of a longer one all
  along, or half the tolerance when that is less, and runs beside it for
  :data:`BESIDE_SHARE` of its length. Found first: the shorter of the two is
  named in no other problem but a part, and nothing is said of how the two meet.
- ``part``: lines joined to each other and not to the longest group, once every
  end, crossing and duplicate above is mended.

An end that lies on a line, corner or not, joins it: what is missing there is
the corner, a ``touch``. *On* a line means within :data:`ON_A_LINE`.

Lines are measured in the UTM zone of the area, as Spatial Join measures, for a
degree is no length and a map's own metres stretch away from the equator. Two
corners are one as the Map Editor's mouse tools tell it (``cornerKey`` in
``utils/editFeatures/networkTools.ts``): by the layer's own coordinates, each
rounded to 1e-8.
"""
from __future__ import annotations

import functools

import numpy as np

#: How near a line a point is that lies on it, in metres: Tile2Net rounds the
#: network its map draws to 1 cm.
ON_A_LINE = 0.05
#: How near two lines run all along that are one drawn twice, in metres.
BESIDE = 1.5
#: The share of the shorter one's length it runs along the other for.
BESIDE_SHARE = 0.8
#: The kinds of problem, in the order they are numbered.
KINDS = ("end", "crossing", "touch", "duplicate", "part")
#: The most pairs of lines near each other a check compares, 100 for each line
#: of the largest network it takes. Lines given in the wrong coordinate system,
#: degrees read as metres, all lie within a metre.
MOST_PAIRS = 1_000_000
#: The most steps a check takes along the lines that run together, to tell
#: which are one drawn twice (:func:`_steps`): under a minute's worth, as those
#: of 260 recordings of one walk of 1 km are.
MOST_STEPS = 3_000_000_000

#: How finely a corner's coordinates are compared (``cornerKey``).
_CORNER = 1e8
#: A side longer than this, in metres or, when True, in degrees, is measured in
#: pieces of it: straight on the map, it is bent in the UTM zone, by 2 cm in 1 km.
_LONG_SIDE = {False: 500.0, True: 0.004}
#: How many lines are looked up at a time (:func:`_pairs`).
_AT_A_TIME = 500
#: How many ends' surroundings are held at a time (:func:`_joined_within`).
_ENDS_AT_A_TIME = 100


class TooDense(Exception):
    """More pairs of lines lie near each other than a check compares, or run
    together than it measures."""


class Misplaced(Exception):
    """The lines' coordinates are no place in the system they are said to be
    in: outside every UTM zone, or all within a metre, as degrees read as
    metres are."""


def _pairs(tree, shapes, predicate, **how):
    """The pairs ``(of shapes, of tree)`` *predicate* holds for, looked up a
    few at a time so that little more than :data:`MOST_PAIRS` are ever held."""
    found, count = [np.empty((2, 0), dtype=np.int64)], 0
    for start in range(0, len(shapes), _AT_A_TIME):
        pairs = tree.query(shapes[start:start + _AT_A_TIME], predicate=predicate, **how)
        count += pairs.shape[1]
        if count > MOST_PAIRS:
            raise TooDense
        found.append(pairs + [[start], [0]])
    return np.concatenate(found, axis=1)


def _apart(a, b):
    """How far each place of *a* is from *b*, in metres."""
    return np.hypot(*(np.asarray(a) - b).T)


class _Groups:
    """Lines joined to each other, by union-find."""

    def __init__(self, count: int):
        self.parent = list(range(count))

    def of(self, line: int) -> int:
        """The group *line* is in, by its first line."""
        root = line
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[line] != root:
            self.parent[line], line = root, self.parent[line]
        return root

    def join(self, a: int, b: int) -> None:
        a, b = self.of(a), self.of(b)
        self.parent[max(a, b)] = min(a, b)

    def of_each(self) -> list:
        """The group of each line, in the lines' order."""
        return [self.of(line) for line in range(len(self.parent))]


class Network:
    """The lines of one layer, *own*: an array of ``LineString`` and
    ``MultiLineString`` shapes in the coordinate system *crs*, each with a
    length and finite coordinates, with their shapes in metres, their corners
    and their ends. *zone* is the UTM zone they are measured in, their area's
    when it is None. Raises :class:`Misplaced`."""

    def __init__(self, own, crs, zone=None):
        import geopandas as gpd
        import shapely

        from utk_curio.sandbox.reads import geo_open

        self.own = shapely.force_2d(np.asarray(own, dtype=object))
        series = gpd.GeoSeries(self.own, crs=crs)
        self._crs = series.crs
        try:
            self._utm = zone or series.estimate_utm_crs()
        except RuntimeError as exc:
            raise Misplaced from exc
        self.metres = geo_open.in_crs(series, self._utm).to_numpy().copy()
        # Every corner of every line, line after line: the line that holds it,
        # the point it is by its number, and where it is, in metres and on the
        # globe.
        corners, self.line_of = shapely.get_coordinates(self.own, return_index=True)
        points, corner = np.unique(np.floor(corners * _CORNER + 0.5), axis=0, return_inverse=True)
        self.corner = corner.reshape(-1)
        self.xy = shapely.get_coordinates(self.metres)
        self.lonlat = shapely.get_coordinates(geo_open.in_crs(series, "EPSG:4326").to_numpy())
        if not (np.isfinite(self.xy).all() and np.isfinite(self.lonlat).all()) or (
                zone is None and np.ptp(self.xy, axis=0).max() < 1):
            raise Misplaced

        parts, line = shapely.get_parts(self.own, return_index=True)
        longest = _LONG_SIDE[bool(series.crs.is_geographic)]
        bent = shapely.length(self.own) > longest
        bent[line[shapely.length(parts) == 0]] = False
        if bent.any():
            in_pieces = gpd.GeoSeries(shapely.segmentize(self.own[bent], longest), crs=series.crs)
            self.metres[bent] = geo_open.in_crs(in_pieces, self._utm).to_numpy()
        self.lengths = shapely.length(self.metres)
        #: Where each line's corners start, and after the last line, their count.
        self.start = np.searchsorted(self.line_of, np.arange(len(self.own) + 1))
        #: A line and a point as one number, and each such pair there is, sorted.
        self._points = len(points)
        pairs = self.line_of * self._points + self.corner
        self._held, place = np.unique(pairs, return_inverse=True)
        place = place.reshape(-1)

        # The two ends of each piece of each line, by their places among the
        # corners. A closed piece has none, and an end on another corner of its
        # own line is joined to it. A corner written twice in a row counts once.
        pieces = shapely.get_num_coordinates(parts)
        last = np.cumsum(pieces) - 1
        first = last - pieces + 1
        is_open = self.corner[first] != self.corner[last]
        ends = np.sort(np.concatenate([first[is_open], last[is_open]]))
        counted = np.append(True, pairs[1:] != pairs[:-1])
        counted[first] = True
        self.ends = ends[np.bincount(place, counted)[place[ends]] == 1]

    def __len__(self) -> int:
        return len(self.own)

    def with_lines(self, own, of) -> "Network":
        """The network of the lines *own*, in this one's coordinate system and
        measured in its zone, however few they are. *of* holds the place here
        of the line each of them is, or is a part of; None for lines only their
        lengths are asked of."""
        return Network(own, self._crs, self._utm)

    @functools.cached_property
    def tree(self):
        """Its lines in metres, to look up those near a place."""
        import shapely

        return shapely.STRtree(self.metres)

    def corners_of(self, line: int) -> slice:
        """Where the corners of *line* are."""
        return slice(int(self.start[line]), int(self.start[line + 1]))

    def ends_of(self, line: int) -> range:
        """The ends of *line*, by their places in ``ends``."""
        return range(*np.searchsorted(self.ends, self.start[[line, line + 1]]).tolist())

    def holds(self, lines, corners):
        """Whether each of *lines* holds as a corner the point beside it in *corners*."""
        wanted = np.asarray(lines) * self._points + corners
        at = np.minimum(np.searchsorted(self._held, wanted), len(self._held) - 1)
        return self._held[at] == wanted

    def share_a_corner_at(self, a: int, b: int, xy) -> bool:
        """Whether the lines *a* and *b* hold one point as a corner within
        :data:`ON_A_LINE` of the place *xy*, in metres."""
        of_a = self.corners_of(a)
        near = self.corner[of_a][_apart(self.xy[of_a], xy) <= ON_A_LINE]
        return bool(len(near)) and bool(self.holds(np.full(len(near), b), near).any())

    def in_metres(self, points):
        """*points*, in the layer's own coordinates, in metres."""
        return self._moved(points, self._crs, self._utm)

    def on_the_globe(self, points):
        """*points*, in metres, as longitude and latitude."""
        return self._moved(points, self._utm, "EPSG:4326")

    @staticmethod
    def _moved(points, source, target):
        import geopandas as gpd
        import shapely

        from utk_curio.sandbox.reads import geo_open

        if len(points) == 0:
            return np.empty((0, 2))
        placed = gpd.GeoSeries(shapely.points(np.asarray(points)), crs=source)
        return shapely.get_coordinates(geo_open.in_crs(placed, target).to_numpy())

    def at_the_edge(self, within: float):
        """Whether each corner lies within *within* metres of the edge of the
        network's bounds, where an area was cut along meridians and
        parallels."""
        west, south = self.lonlat.min(axis=0)
        east, north = self.lonlat.max(axis=0)
        lon, lat = self.lonlat.T
        across = np.minimum(lon - west, east - lon) * 111_320 * np.cos(np.radians(lat))
        along = np.minimum(lat - south, north - lat) * 110_574
        return np.minimum(across, along) <= within


def problems(network: Network, tolerance: float) -> dict:
    """``{"problems", "openEnds", "lines"}``: the problems of *network* at
    *tolerance* metres, in the order they are numbered; how many ends are near
    no line but those they are joined to, those at the edge of its bounds left
    out; and how many lines the problems name, but for the line a part is
    nearest to. A problem names its lines by their place: ``line``, ``to`` and
    ``lines``; a ``touch``, which is one line that others end on, also names
    the ``ends`` that lie on it, by theirs. Raises :class:`TooDense`."""
    return problems_and_groups(network, tolerance)[0]


def problems_and_groups(network: Network, tolerance: float) -> tuple:
    """``(found, groups)``: what :func:`problems` answers, and the group each
    line is in, by number, as the parts are told."""
    import shapely

    tree = network.tree
    twins, goes = _duplicates(network, tree, tolerance)
    groups = _sharing_corners(network)
    for pair in twins:
        groups.join(*pair)

    going = np.zeros(len(network), dtype=bool)
    going[list(goes)] = True
    edge = network.at_the_edge(tolerance)
    ends, touches, open_ends = _ends(network, tree, tolerance, twins, going, edge, groups)
    crossings = _crossings(network, going, groups)
    duplicates = [
        {"kind": "duplicate", "line": line, "to": to, "metres": apart, "xy": shapely.get_coordinates(
            shapely.line_interpolate_point(network.metres[line], 0.5, normalized=True))[0]}
        for line, (to, apart) in sorted(goes.items())
    ]
    found = [*ends, *crossings, *touches, *duplicates, *_parts(network, groups, edge)]
    places = network.on_the_globe([problem.pop("xy") for problem in found])
    for problem, (lon, lat) in zip(found, places.tolist()):
        problem["at"] = [round(lon, 6), round(lat, 6)]
    return {"problems": found, "openEnds": open_ends, "lines": len(lines_in(found))}, groups.of_each()


def lines_in(found) -> set:
    """The lines the problems *found* name, but for the one a part is nearest
    to, which is in none of its trouble."""
    named: set = set()
    for problem in found:
        named.update([problem["line"], *problem.get("lines", ())])
        if problem["kind"] != "part" and "to" in problem:
            named.add(problem["to"])
    return named


def _sharing_corners(network: Network) -> _Groups:
    """The lines of *network*, those that share a corner joined."""
    groups = _Groups(len(network))
    order = np.argsort(network.corner, kind="stable")
    same = np.flatnonzero(np.diff(network.corner[order]) == 0)
    for a, b in zip(network.line_of[order[same]].tolist(), network.line_of[order[same + 1]].tolist()):
        groups.join(a, b)
    return groups


def joined(network: Network) -> list:
    """The group each line of *network* is in, by number, where only a corner
    two lines share joins them, or an end of one that lies on the other: not a
    crossing, a gap or a line drawn twice, which a check takes for mended as it
    tells the parts (:func:`problems_and_groups`)."""
    import shapely

    groups = _sharing_corners(network)
    end, line = _pairs(network.tree, shapely.points(network.xy[network.ends]), "dwithin", distance=ON_A_LINE)
    for a, b in zip(network.line_of[network.ends[end]].tolist(), line.tolist()):
        groups.join(a, b)
    return groups.of_each()


# ── one line drawn twice ─────────────────────────────────────────────────────

def beside_within(tolerance: float) -> float:
    """How near two lines run all along that are one drawn twice, in metres,
    in a check at *tolerance*."""
    return min(BESIDE, tolerance / 2)


def _duplicates(network: Network, tree, tolerance: float):
    """``(twins, goes)``: each pair of lines that are one drawn twice, the
    shorter first, and the line of each that goes, ``{line: (the one that
    stays, how far apart they run)}``. Of several alike the longest stays."""
    import shapely

    reach = beside_within(tolerance)
    a, b = _pairs(tree, network.metres, "dwithin", distance=reach)
    a, b = a[a < b], b[a < b]
    # Of two of one length, to the millimetre, the later is the shorter.
    size = np.round(network.lengths, 3)
    first_is_shorter = size[a] < size[b]
    short, long = np.where(first_is_shorter, a, b), np.where(first_is_shorter, b, a)
    # Few pairs that meet run side by side: five places along the shorter tell.
    beside = network.lengths[short] > 0
    for share in (0, 0.25, 0.5, 0.75, 1):
        at = np.flatnonzero(beside)
        points = shapely.line_interpolate_point(network.metres[short[at]], share, normalized=True)
        beside[at] = shapely.distance(points, network.metres[long[at]]) <= reach
    short, long = short[beside], long[beside]
    if _steps(network, short, long) > MOST_STEPS:
        raise TooDense
    twins: dict = {}
    longer: dict = {}
    for line, to in zip(short.tolist(), long.tolist()):
        apart = _runs_beside(network, line, to, reach)
        if apart is not None:
            twins[line, to] = apart
            longer.setdefault(line, []).append(to)
    goes: dict = {}
    for line in sorted(longer, key=lambda line: (-size[line], line)):
        stays = [to for to in longer[line] if to not in goes]
        if stays:
            to = min(stays, key=lambda to: (-size[to], to))
            goes[line] = (to, twins[line, to])
    return twins, goes


def _places(length):
    """How many places a line of *length* metres is measured at past its start:
    one a metre, from 10 to 2,000."""
    return np.clip(np.ceil(length), 10, 2000).astype(int)


def _steps(network: Network, lines, others) -> int:
    """The steps :func:`_runs_beside` takes in all, for each of *lines* and the
    line beside it in *others*: one for each place and corner of the first
    against each corner of the two, and 50 more for each place by itself."""
    corners = np.diff(network.start)
    here, there = corners[lines], corners[others]
    return int(((_places(network.lengths[lines]) + here) * (here + there + 50)).sum())


def _runs_beside(network: Network, line: int, to: int, reach: float):
    """How far *line* lies from *to* at most, in metres, when it is within
    *reach* all along and runs along it for :data:`BESIDE_SHARE` of its
    length; None when not. A line that only meets *to* comes no further along
    it, whatever the angle."""
    import shapely

    length = float(network.lengths[line])
    count = int(_places(length))
    points = shapely.line_interpolate_point(network.metres[line], np.linspace(0, length, count + 1))
    corners = shapely.points(network.xy[network.corners_of(line)])
    apart = max(shapely.distance(points, network.metres[to]).max(), shapely.distance(corners, network.metres[to]).max())
    if apart > reach:
        return None
    along = np.abs(np.diff(shapely.line_locate_point(network.metres[to], points)))
    # No step counts for more than the line's own, as where a closed line ends and starts.
    return float(apart) if np.minimum(along, length / count).sum() >= BESIDE_SHARE * length else None


# ── ends ─────────────────────────────────────────────────────────────────────

def _ends(network: Network, tree, tolerance: float, twins: dict, going, edge, groups: _Groups):
    """The ``end`` and the ``touch`` problems, and how many ends are near no
    line. Joins the line of each end to the one it lies on or is short of."""
    import shapely

    points = shapely.points(network.xy[network.ends])
    whose = network.line_of[network.ends]
    end, line = _pairs(tree, points, "dwithin", distance=tolerance)
    others = line != whose[end]
    end, line = end[others], line[others]
    own, apart = whose[end], shapely.distance(points[end], network.metres[line])
    # Nothing is said of how a line and its double meet.
    one_way = np.array([a * len(network) + b for a, b in twins], dtype=np.int64)
    double = np.isin(own * len(network) + line, one_way) | np.isin(line * len(network) + own, one_way)
    on = (apart <= ON_A_LINE) & ~double
    for a, b in zip(own[on].tolist(), line[on].tolist()):
        groups.join(a, b)
    on_one = np.zeros(len(points), dtype=bool)
    on_one[end[on]] = True
    short = ~double & ~on_one[end] & ~going[own]
    near_none = np.ones(len(points), dtype=bool)
    near_none[end[apart <= ON_A_LINE]] = False

    # An end joined near by to a line is not short of it, nor counted as near it.
    asked = np.flatnonzero(short | near_none[end])
    joined = np.zeros(len(end), dtype=bool)
    joined[asked] = _joined_within(network, tree, points, end[asked], line[asked], 2 * tolerance)
    short &= ~joined
    near_none[end[~joined]] = False
    open_ends = int((near_none & ~edge[network.ends]).sum())

    # The nearest line of each end that lies on none, one that stays first.
    nearest: dict = {}
    for at in np.lexsort((line, apart, going[line], end)).tolist():
        if short[at]:
            nearest.setdefault(int(end[at]), (int(line[at]), float(apart[at])))
    ends = []
    for index, (to, metres) in nearest.items():
        mine = int(network.line_of[network.ends[index]])
        groups.join(mine, to)
        if not _faces_an_earlier_end(network, nearest, index, mine):
            ends.append({"kind": "end", "line": mine, "to": to, "metres": metres, "xy": network.xy[network.ends[index]]})
    ends.sort(key=lambda problem: (problem["line"], problem["to"], problem["metres"]))

    lying = on & ~going[own] & ~going[line]
    end, line = end[lying], line[lying]
    bare = ~network.holds(line, network.corner[network.ends[end]])
    return ends, _touches(network, end.tolist(), line.tolist(), bare.tolist()), open_ends


def _joined_within(network: Network, tree, points, end, line, within: float):
    """Whether each of the ends *end* is joined to the line beside it in *line*
    within *within* metres of that end: of the pieces the lines have in that
    circle, those that lie on each other lead from the one that holds the end
    to the one of that line nearest it. A line that leaves the circle and
    comes back has two pieces there."""
    import shapely

    ends, joined = np.unique(end), [np.empty(0, dtype=np.int64)]
    for start in range(0, len(ends), _ENDS_AT_A_TIME):
        some = ends[start:start + _ENDS_AT_A_TIME]
        circles = shapely.buffer(points[some], within)
        shapely.prepare(circles)
        at, near = tree.query(circles, predicate="intersects")
        # Only a line that goes past the circle is cut to it.
        lines = network.metres[near]
        past = ~shapely.contains_properly(circles[at], lines)
        lines[past] = shapely.intersection(lines[past], circles[at[past]])
        pieces, of = shapely.get_parts(lines, return_index=True)
        # Of a line that only touches the circle a point is left.
        kept = shapely.get_dimensions(pieces) == 1
        pieces, at, near = pieces[kept], at[of[kept]], near[of[kept]]
        apart = shapely.distance(pieces, points[some[at]])
        reached = apart <= ON_A_LINE
        last = np.flatnonzero(reached)
        while len(last):
            rest = np.flatnonzero(~reached)
            of_each = shapely.multilinestrings(pieces[last], indices=at[last], out=np.full(len(some), None))
            shapely.prepare(of_each)
            last = rest[shapely.dwithin(of_each[at[rest]], pieces[rest], ON_A_LINE)]
            reached[last] = True
        # The piece of each line nearest the end.
        pair, order = some[at] * len(network) + near, np.argsort(apart, kind="stable")
        nearest = order[np.unique(pair[order], return_index=True)[1]]
        joined.append(pair[nearest[reached[nearest]]])
    return np.isin(end * len(network) + line, np.concatenate(joined))


def _faces_an_earlier_end(network: Network, nearest: dict, index: int, mine: int) -> bool:
    """Whether the end *index* of the line *mine* and an end of an earlier
    line are each other's nearest, which that line's problem says."""
    to, metres = nearest[index]
    if to > mine:
        return False
    here = network.xy[network.ends[index]]
    for other in network.ends_of(to):
        if nearest.get(other, (None, None))[0] == mine:
            gap = float(np.hypot(*(network.xy[network.ends[other]] - here)))
            if gap <= min(metres, nearest[other][1]) + ON_A_LINE:
                return True
    return False


def _touches(network: Network, end: list, line: list, bare: list) -> list:
    """The ``touch`` problems. Each end in *end* lies on the line beside it in
    *line*, which holds no corner at its point where *bare* says so. Two lines
    that share a corner just beside it are joined all the same."""
    places = network.xy[network.ends]

    def facing(index: int, to: int) -> list:
        """The ends of the line *to* that lie on the end *index*."""
        at = network.ends_of(to)
        return [at[k] for k in np.flatnonzero(_apart(places[at], places[index]) <= ON_A_LINE)] if len(at) else []

    lines_at: dict = {}
    for index, to in zip(end, line):
        lines_at.setdefault(index, set()).add(to)
    held: dict = {}
    for index, to, no_corner in zip(end, line, bare):
        mine = int(network.line_of[network.ends[index]])
        if not no_corner or network.share_a_corner_at(to, mine, places[index]):
            continue
        opposite = facing(index, to)
        if opposite:
            # Ends that lie on each other: the first of their lines says it.
            first = min(mine, to)
            if mine < to or any(k < first and facing(index, k) and facing(opposite[0], k) for k in lines_at[index]):
                continue
        held.setdefault(to, []).append((mine, index))
    return [
        {"kind": "touch", "line": to, "lines": sorted({mine for mine, _index in lying}),
         "ends": [index for _mine, index in lying], "xy": places[lying[0][1]]}
        for to, lying in sorted(held.items())
    ]


# ── crossings ────────────────────────────────────────────────────────────────

def _crossings(network: Network, going, groups: _Groups) -> list:
    """The ``crossing`` problems. Joins the lines that cross."""
    import shapely

    a, b = _pairs(shapely.STRtree(network.own), network.own, "intersects")
    kept = (a < b) & ~going[a] & ~going[b]
    found = []
    for one, other, xy, _own in crossings_of(network, a[kept], b[kept]):
        groups.join(one, other)
        found.append({"kind": "crossing", "line": one, "to": other, "xy": xy})
    found.sort(key=lambda problem: (problem["line"], problem["to"], *problem["xy"]))
    return found


def crossings_of(network: Network, a, b) -> list:
    """``(line of a, line of b, xy, own)`` for each place a line of *a* and the
    one beside it in *b* cross inside both and share no corner: the place in
    metres, and in the layer's own coordinates, in which it is found, for a
    side two lines share is one side in them."""
    import shapely

    met, of = shapely.get_parts(shapely.intersection(network.own[a], network.own[b]), return_index=True)
    met, inner = shapely.get_parts(met, return_index=True)
    some = ~shapely.is_empty(met)
    met, of = met[some], of[inner][some]
    # A place the two meet at, or the first and the last of a stretch they share.
    stretch = shapely.get_type_id(met) == 1
    first, last = met.copy(), met.copy()
    first[stretch], last[stretch] = shapely.get_point(met[stretch], 0), shapely.get_point(met[stretch], -1)
    own = [shapely.get_coordinates(points) for points in (first, last)]
    first, last = (network.in_metres(points) for points in own)

    found = []
    for at, pair in enumerate(of.tolist()):
        one, other = int(a[pair]), int(b[pair])
        spots = [first[at], last[at]] if stretch[at] else [first[at]]
        if any(network.share_a_corner_at(one, other, xy) for xy in spots):
            continue
        # A place at an end of either is an end that lies on a line.
        ends = network.xy[network.ends[[*network.ends_of(one), *network.ends_of(other)]]]
        inside = [n for n, xy in enumerate(spots) if not (_apart(ends, xy) <= ON_A_LINE).any()]
        if inside:
            found.append((one, other, spots[inside[0]], own[inside[0]][at]))
    return found


# ── parts ────────────────────────────────────────────────────────────────────

def _parts(network: Network, groups: _Groups, edge) -> list:
    """The ``part`` problems, the longest first: the lines of each group but
    the longest, how far it is from that one, and between which two lines."""
    import shapely

    names, group = np.unique(groups.of_each(), return_inverse=True)
    if len(names) < 2:
        return []
    lengths = np.bincount(group, weights=network.lengths)
    main = int(np.argmax(lengths))
    cut_off, joined = np.flatnonzero(group != main), np.flatnonzero(group == main)
    (asked, near), gaps = shapely.STRtree(network.metres[joined]).query_nearest(
        network.metres[cut_off], return_distance=True, all_matches=False,
    )
    at_the_edge = np.zeros(len(network), dtype=bool)
    at_the_edge[network.line_of[edge]] = True
    nearest: dict = {}
    for at in np.lexsort((cut_off[asked], gaps)).tolist():
        line = int(cut_off[asked[at]])
        nearest.setdefault(int(group[line]), (line, int(joined[near[at]]), float(gaps[at])))
    parts = []
    for part, (line, to, gap) in nearest.items():
        lines = np.flatnonzero(group == part)
        way = shapely.shortest_line(network.metres[line], network.metres[to])
        parts.append({
            "kind": "part", "line": line, "lines": lines.tolist(), "length": float(lengths[part]), "to": to, "gap": gap,
            "atEdge": bool(at_the_edge[lines].any()), "xy": shapely.get_coordinates(way)[0],
        })
    parts.sort(key=lambda problem: (-round(problem["length"], 3), problem["line"]))
    return parts

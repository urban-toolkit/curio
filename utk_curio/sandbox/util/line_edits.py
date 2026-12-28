"""The edits a call adds to the list of the Map Editor that holds a layer of lines.

A fix of a network (``fix`` in ``reads/networks.py``) and a change of a
package's tool (``util/tool_calls.py``) each come out as edits that redraw, add
or remove lines by their ids, which go after those the node's code holds
(``feature_edits_code.settings_with``). :class:`LineEdits` is what both ask of
that node: which column its edits name the lines by, the ids new lines take,
the values a part of a line keeps, the characters edits take in its code, the
lines without what an agent took out before, and whether its own function
makes of the edits the lines they were worked out as. :func:`worked_out` makes
of the edits a package's tool gives those the node's code takes.
"""
from __future__ import annotations

import contextlib
import functools
import itertools
from collections import Counter

from utk_curio.sandbox.util.map_layers import (
    _LINES,
    _column,
    _lines_in,
    _refused,
    _with_a_length,
    answered_as,
    layer_of_lines,
)

#: How many ids the lines a call adds leave free, for those a person's split
#: made on the code before it takes.
IDS_LEFT = 10


def new_ids(taken):
    """The ids the lines a call adds take where *taken* are: those the mouse's
    tools would give one after the other (``network_tools.next_id``), but for
    the first :data:`IDS_LEFT`."""
    from utk_curio.sandbox.util import network_tools

    first, used = network_tools.next_id(taken, []), {value for value in taken if isinstance(value, str)}
    free = itertools.count(first) if not isinstance(first, str) else (
        name for name in map("new-{}".format, itertools.count(1)) if name not in used)
    return itertools.islice(free, IDS_LEFT, None)


class LineEdits:
    """The Map Editor that holds *lines*, a layer of lines
    (``map_layers.LayerOfLines``) of *layers*, as a call adds edits of those
    lines to its list. Refused for a layer no Map Editor holds, and for one
    whose lines the edits there name by another column."""

    def __init__(self, layers, lines):
        held = lines.layer.held
        if held is None:
            raise _refused(400, "bad-read", "no Map Editor holds this layer")
        self._layers, self._lines, self._held = layers, lines, held
        #: The edits of this layer the node's code holds.
        self.there = layers.edits_on(held)
        if self.there and lines.layer.key not in (None, lines.key):
            raise _refused(400, "other-key", "the Map Editor's edits of this layer name its lines by another column",
                           key=lines.key, editorKey=lines.layer.key)
        #: What the node calls the layer (``feature_edits_code.settings_with``).
        self.editor = {"layer": held.name, "key": lines.key, "crs": lines.crs, "made": held.made}

    @functools.cached_property
    def rows(self) -> Counter:
        """How many rows of the layer hold each id (``feature_edits._id_key``),
        those that are no line among them: an edit reaches them all."""
        from utk_curio.sandbox.util.feature_edits import _id_key

        return Counter(map(_id_key, _column(self._lines.table, self._lines.key).tolist()))

    @functools.cached_property
    def taken(self) -> list:
        """The ids no new line takes: those of the lines, those what feeds the
        node brings, and those of the lines the edits there add."""
        return [*self._lines.ids, *self._layers.ids_brought(self._held, self._lines.key),
                *(edit["id"] for edit in self.there if edit["op"] == "add")]

    def values_of(self, places) -> tuple:
        """``(values, left)``: what a part of each line in *places*, added as a
        line, keeps of its properties, by its place, as the page reads them
        (``network_tools.carried_values``), and the columns an edit cannot
        hold."""
        import numpy as np

        from utk_curio.sandbox.util import network_tools, parsers

        if not places:
            return {}, []
        lines = self._lines
        rows = np.flatnonzero(lines.kept)[places].tolist()
        features = [lines.layer.fc["features"][row] for row in rows] if lines.layer.fc is not None else (
            parsers.parseOutput(lines.table.iloc[rows])["data"]["features"])
        carried = [network_tools.carried_values(feature.get("properties"), lines.key) for feature in features]
        return {place: values for place, (values, _left) in zip(places, carried)}, list(
            dict.fromkeys(column for _values, left in carried for column in left))

    def give_values(self, edits, part_of) -> list:
        """Give each line *edits* add the values of the line it is a part of,
        whose place in the layer *part_of* has by the added line's id. The
        columns an edit cannot hold."""
        values, left = self.values_of(sorted(set(part_of.values())))
        for edit in edits:
            carried = values.get(part_of.get(edit["id"])) if edit["op"] == "add" else None
            if carried:
                edit["values"] = carried
        return left

    def completed(self, edits, place_of) -> tuple:
        """``(edits, left)``: *edits*, as a package's tool gives them, as the
        node's list takes them. A line that is a part of another, ``from``,
        has that one's values, whose place in the layer ``place_of`` gives by
        its id, None for no line's. *left* are the columns an edit cannot
        hold."""
        part_of = {edit["id"]: place for edit in edits if edit.get("from") is not None
                   and (place := place_of(edit["from"])) is not None}
        edits = [{name: value for name, value in edit.items() if name != "from"} for edit in edits]
        return edits, self.give_values(edits, part_of)

    # ── the node's code ──────────────────────────────────────────────────────

    @functools.cached_property
    def written(self) -> int:
        """The characters the node's code takes, its comment lines left out,
        with what its call says once it holds new edits."""
        from utk_curio.sandbox.util.feature_edits_code import edit_features_code, py_literal

        written = len(py_literal(self.editor))
        with contextlib.suppress(ValueError):  # Code the node would not read back is refused when it is written.
            written += len(edit_features_code(self._layers.settings, len(self._layers._circles), []))
        return written

    def characters(self, edits) -> int:
        """The characters *edits* take in the node's code, a line of its call
        each."""
        from utk_curio.sandbox.util.feature_edits_code import py_literal, settings_with

        bare = {**self._layers.settings, "edits": []}
        return sum(len(f"\n    {py_literal(edit)},") for edit in settings_with(bare, edits, **self.editor)["edits"])

    # ── what the node makes of its edits ─────────────────────────────────────

    def before_removals_of(self, by):
        """The layer as it would be had the agent *by* taken out none of its
        lines, whose edits begin their label with its name; None when it took
        out none. An edit that is switched off takes out nothing."""
        its = [edit for edit in self.there if edit["op"] == "remove" and edit.get("enabled") is not False
               and str(edit.get("label") or "").startswith(f"{by}, ")]
        if not its:
            return None
        others = [edit for edit in self._layers.settings["edits"] if not any(edit is one for one in its)]
        table, _skipped = self._layers.edited_by({**self._layers.settings, "edits": others}, self._held)
        return table

    def check(self, edits, leaves) -> None:
        """Refuse *edits* unless the node's own function skips none of them and
        makes of them the lines *leaves*, each ``(id, shape)``."""
        from utk_curio.sandbox.util import feature_edits_code

        layers = self._layers
        settings = feature_edits_code.normalize_edit_features(
            feature_edits_code.settings_with(layers.settings, edits, **self.editor))
        table, skipped = layers.edited_by(settings, self._held)
        kept, shapes = _lines_in(table)
        if skipped > layers.unmatched or _same_lines(_column(table, self._lines.key)[kept].tolist(), shapes) != _same_lines(
                [line_id for line_id, _shape in leaves], [shape for _line_id, shape in leaves]):
            raise _refused(422, "not-applied", "the node's own function does not make of the edits the lines they leave",
                           skipped=max(0, skipped - layers.unmatched))


def _same_lines(ids, shapes) -> Counter:
    """The lines *ids* and *shapes* give, to compare: each its id as an edit
    names it, and its corners to the last digit."""
    import shapely

    from utk_curio.sandbox.util.feature_edits import _id_key

    return Counter(zip(map(_id_key, ids), shapely.to_wkb(list(shapes)).tolist()))


# ── the edits a package's tool gives ─────────────────────────────────────────

def worked_out(layers, ask) -> dict:
    """The answer of the ask ``edits`` of ``map.network``
    (``reads/networks.py``): the edits a package's tool gave of the lines its
    call means by ``layer`` and ``key``, as the node's code takes them
    (:meth:`LineEdits.completed`). ``changes`` holds those of each change, in
    their order, and each edit is of the lines as those before it leave them.
    ``names`` holds the ids of the lines each change says besides that its
    Undo goes by, which are there once its edits are made.

    ``editor`` is what the node calls the layer, and ``columnsLeft`` names the
    columns a part of a line loses. An edit of anything but a line of the
    layer refuses the call, ``outside``, with ``why``: an ``id`` that no line
    has by then (``no-line``) or that several rows hold (``shared-id``), a new
    line's that another has (``taken``), and a shape that is no line with a
    length (``no-shape``)."""
    from utk_curio.sandbox.util.feature_edits import _id_key

    lines, changes = layer_of_lines(layers, ask.get("layer"), ask.get("key")), ask.get("changes")
    if not isinstance(changes, list) or not all(isinstance(its, list) for its in changes):
        raise _refused(400, "bad-read", "changes gives the edits of each change, a list each")
    names = ask.get("names") or [[]] * len(changes)
    into = LineEdits(layers, lines)
    each = list(zip(lines.ids, lines.shapes))
    # The lines an edit can name, by their ids: their places, and as the edits so far leave them.
    places = {_id_key(line_id): at for at, (line_id, _shape) in enumerate(each) if into.rows[_id_key(line_id)] == 1}
    there, taken = {key: each[at] for key, at in places.items()}, {*map(_id_key, into.taken), *into.rows}

    def named(line_id, among):
        """The key of the line *line_id* names *among* those of an id each."""
        key = _id_key(line_id)
        if into.rows[key] > 1:
            raise _outside("shared-id", line_id, count=into.rows[key])
        if key not in among:
            raise _outside("no-line", line_id)
        return key

    for its, named_beside in zip(changes, names, strict=True):
        for edit in its:
            if edit["op"] == "remove":
                for line_id in edit["ids"]:
                    del there[named(line_id, there)]
            elif edit["op"] == "geometry":
                [line_id] = edit["ids"]
                there[named(line_id, there)] = line_id, _line_of(edit["geometry"], line_id)
            else:
                key = _id_key(edit["id"])
                if key in taken:
                    raise _outside("taken", edit["id"])
                taken.add(key)
                there[key] = edit["id"], _line_of(edit["geometry"], edit["id"])
        for line_id in named_beside:
            if _id_key(line_id) not in there and into.rows[_id_key(line_id)] < 2:
                raise _outside("no-line", line_id)
    edits, left = into.completed(
        [edit for its in changes for edit in its], lambda line_id: places[named(line_id, places)])
    into.check(edits, [*there.values(), *(one for one in each if into.rows[_id_key(one[0])] > 1)])
    done = iter(edits)
    return {**answered_as(lines.name, lines.layer), "key": lines.key, "editor": into.editor,
            "edits": [[next(done) for _edit in its] for its in changes], "columnsLeft": left}


def _outside(why, line_id, **meta):
    return _refused(422, "outside", "an edit is of something else than a line of the layer", why=why, id=line_id, **meta)


def _line_of(geometry, line_id):
    """The line the GeoJSON *geometry* an edit gives the line *line_id* draws."""
    import numpy as np
    from shapely.errors import ShapelyError
    from shapely.geometry import shape

    try:
        drawn = shape(geometry)
        if drawn.geom_type in _LINES and _with_a_length(np.array([drawn], dtype=object))[0]:
            return drawn
    except (ShapelyError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        pass  # What it holds is no shape: refused below as one that is no line.
    raise _outside("no-shape", line_id)

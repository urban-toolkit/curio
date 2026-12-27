"""The read ``map.network``: the layers an Autark map draws from one node's
stored input, and one ask of them (:func:`answered`).

The input is a Map Editor's, with the edits its code holds now, as the map it
feeds draws them before any run (``drawnInput`` in
``utils/editFeatures/mapEditsPreview.ts``), or the map's own, for a map no Map
Editor feeds. The four asks:

- ``check`` (:func:`check`): the places where the lines of one layer do not
  join (``util/network_check.py``), each line named by its id in the layer's
  key column, with what the line's own values say in words, such as a note.
  The tool ``network.check`` asks it.
- ``problems`` (:func:`in_problems`): the lines in the problems of some kinds,
  or of all, as such a check finds them, by the values the map selects them by.
  ``view.select`` asks it.
- ``fix`` (:func:`fix`): the edits that mend such a layer as an agent asks, by
  its lines' ids or by the kinds of problem (``util/network_fix.py``), for the
  code of the Map Editor that holds it. ``network.fix`` asks it, and writes
  them.
- ``match`` (:func:`match`): the key values of the features of one layer a
  selection names, as ``output.match`` finds a stored table's
  (``matches.matched``). ``view.select`` asks it.

It runs no node code, and what the edits say as they apply, ids among it, is
counted and never printed. A refusal's words here are for a log: the backend
words each for the agent by its code (``application/networks.py``).
"""
from __future__ import annotations

import contextlib
import functools
import itertools
import json
import math
import re
from collections import Counter
from typing import NamedTuple, Optional

#: The largest network a check or a fix takes. A match takes a layer of any size.
MOST_LINES = 10_000
MOST_CORNERS = 185_000
#: How far an end may be from a line it is short of, in metres.
TOLERANCE = 3.0
LEAST_TOLERANCE = 0.5
MOST_TOLERANCE = 10.0
#: The most problems one answer lists, and the most characters of JSON they
#: take: the backend cuts a tool's result at 32,000, and adds its summary and
#: words on each part that reaches the edge of the data.
MOST_PROBLEMS = 100
MOST_CHARS = 28_000
#: The most characters the lines of one problem take, beside their count.
MOST_LINES_CHARS = 4_000
#: The columns whose every value is a note, in any case; the most values a note
#: of one line holds, each of so many characters at most; and of how many of a
#: problem's ``lines`` a check gives the notes.
NOTE_COLUMNS = frozenset({
    "note", "notes", "comment", "comments", "description", "remark", "remarks", "fixme"})
MOST_NOTES = 3
MOST_NOTE_CHARS = 120
LINES_NOTED = 5
#: The most characters an id holds, as an agent's selection keeps one
#: (``shared_selections.MAX_VALUE_CHARS``).
MAX_ID_CHARS = 256
#: The share of the lines that may share an id with another.
MOST_SHARED = 0.05
#: How many columns that would do as the key a refusal names, and of how many
#: parts the answer tells the lines beside the problems it lists.
COLUMNS_NAMED = 12
PARTS_TOLD = 8
#: The most fixes one call makes, and what each kind names of the lines.
MOST_FIXES = 50
FIXES = {
    "snap": ({"line", "to"}, {"to"}), "split": ({"line", "to"},), "join": ({"line", "to"},),
    "remove": ({"line", "to"}, {"line", "shorterThan"}),
}
#: The kinds of problem a call may name in place of fixes, in the order a round
#: takes their places, each with the fix that mends one (:func:`_fix_of`); the
#: most fixes and rounds of such a call; and how many of the places it could
#: not mend its answer names.
MENDED_BY = {"end": "snap", "touch": "snap", "crossing": "split", "duplicate": "remove"}
MOST_BY_KINDS = 250
MOST_ROUNDS = 10
NOT_MENDED_NAMED = 8
#: The most of a network all the removals of one agent take: a share of its
#: length, or so many lines where that allows more.
MOST_REMOVED = 0.1
MOST_LINES_REMOVED = 3
#: How many ids the lines a call adds leave free, for those a person's split
#: made on the code before it takes.
IDS_LEFT = 10
#: How many of the lines a call would cut off a refusal names.
CUT_OFF_NAMED = 8


def _refused(status, code, words, **meta):
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(status, code, words, meta or None)


# ── the layers the map draws ─────────────────────────────────────────────────

class _InEditor(NamedTuple):
    """How a Map Editor knows a layer it hands on: its place among them (*at*),
    the *name* the node gives it, as its edits do, all the *names* that mean it
    there, and whether the node *made* it."""

    at: int
    name: str
    names: frozenset
    made: bool


class _Drawn:
    """A layer a map reads from an input: the name of its own a tab gives it,
    the one a table gives itself, which no tab shows (*own*), what a Map
    Editor says of it (*note*, ``codec.MAP_EDITOR``), and its workspace; its
    features (*fc*, GeoJSON) or its table (*frame*), neither for a raster; its
    place, *index* among what came with it and
    *circle*, the input ``input_<circle>`` names, and whether it came in a
    *bundle*; and, for one a Map Editor hands on, the column the node knows
    its features by (*key*) and how it knows the layer (*held*)."""

    held: Optional[_InEditor] = None

    def __init__(self, name, workspace, fc=None, frame=None, index=0, circle=0, bundle=False, key=None, own=None, note=None):
        self.name = name
        self.own = own
        self.note = note or {}
        self.workspace = workspace
        self.fc = fc
        self.frame = frame
        self.index = index
        self.circle = circle
        self.bundle = bundle
        self.key = key

    def on_circle(self, place):
        """This layer, on the circle *place* of a map of several, each of
        which brings its layers under its own place; *place* None for a map
        of one circle."""
        if place is not None:
            self.index, self.circle, self.bundle = place, place, True
        return self

    def table(self):
        """Its features as a table: GeoJSON ones in no coordinate system, and
        row labels that have a name in a column, as a map reads them."""
        from utk_curio.sandbox.util import codec

        if self.frame is None:
            return codec.frame_of_features(self.fc["features"])
        return codec.named_levels_as_columns(self.frame)[0]


class _Shown(NamedTuple):
    """A layer a map shows of its input: the *table* a tab reads it by, the
    *title* its document gives it, the field it *selects* by, the *layer*
    itself, and all the *names* a call may ask for it by."""

    table: str
    title: Optional[str]
    selects: Optional[str]
    layer: _Drawn
    names: frozenset

    @property
    def workspace(self) -> Optional[str]:
        return self.layer.workspace


def _brought(value, one_table) -> list:
    """The layers the input *value* brings a map, as a tab reads them
    (``framesFromPayload`` in ``utils/grammarInput.ts``) and a Map Editor's run
    does (``feature_edits._layers_of``): *one_table* says it is stored as one
    table, which a tab gives no name of its own. What the map gives no place is
    left out, and counts in the places of the others."""
    import pandas as pd

    from utk_curio.sandbox.util import codec, feature_edits, input_layers

    if one_table:
        if not isinstance(value, pd.DataFrame):
            return []
        return [_Drawn(None, input_layers._workspace_of(value), None, value, note=codec.map_editor_note(vars(value)))]
    try:
        layers, _single_table = feature_edits._layers_of(value)
    except ValueError:
        return []  # it holds no layer
    return [
        # The layer records an Autark data node hands on are all of its one input.
        _Drawn(layer.shown, layer.workspace, layer.fc, layer.frame, index,
               0 if input_layers._is_record(layer.item) else index, len(layers) > 1, own=layer.own, note=layer.note)
        for index, layer in enumerate(layers) if layer.placed
    ]


class MapLayers:
    """The layers a map draws from the input *value*, by the tables a tab
    reads them by, as *options* says: ``slots`` and ``dataType``, how the value
    splits over the node's circles (``input_names.split_inputs``);
    ``oneTable``, for each of those circles, whether its input is stored as
    one table; ``editor``, the ``settings`` a Map Editor's code holds and the
    ``circles`` it reads, for its input, with the ``place`` of the map's circle
    it feeds and whether the map has ``several``; and ``layers``, those of the
    map's document (:meth:`table_of`), None for a Map Editor no map shows."""

    def __init__(self, value, options):
        from utk_curio.sandbox.util import input_names

        slots = sorted({int(slot) for slot in options.get("slots") or [0]})
        inputs = input_names.split_inputs(value, options.get("slots"), options.get("dataType") or "")
        if all(held is None for held in inputs.values()):
            raise _refused(422, "no-input", "this node's input holds nothing")
        one_table = dict(zip(slots, options.get("oneTable") or []))
        #: How many edits are applied, and how many of them a run skips, whole
        #: or in part.
        self.edits = self.unmatched = 0
        #: Whether what feeds the map's circle is one table, and whether it is a
        #: Map Editor's one table, new layers beside it or not (:meth:`table_of`).
        self.one_table = self.from_one_table = False
        layers = []
        if options.get("editor"):
            place = int(options.get("place") or 0) if options.get("several") else None
            for layer in self._edited(inputs, one_table, options["editor"]):
                layers.append(layer.on_circle(place))
        else:
            for place, slot in enumerate(slots):
                for layer in _brought(inputs.get(input_names.input_name(slot)), bool(one_table.get(slot))):
                    layers.append(layer.on_circle(place if len(slots) > 1 else None))
        self._documents = options.get("layers")
        self._tables, self._own = _by_table(layers)

    def _edited(self, inputs, one_table, editor) -> list:
        """The layers a Map Editor hands on once its edits are applied, by the
        node's own function (:meth:`run`), *one_table* saying of each of its
        circles whether its input is stored as one table."""
        from utk_curio.sandbox.util import feature_edits, input_names

        self.settings = editor.get("settings") or {}
        edits, keys = self.settings.get("edits") or [], self.settings.get("keys") or {}
        count = max(1, int(editor.get("circles") or 1))
        self._circles = [inputs.get(input_names.input_name(circle)) for circle in range(count)]
        first_is_one = count == 1 and bool(one_table.get(0))
        if count == 1 and not edits and not self.settings.get("newLayers"):
            drawn = _brought(self._circles[0], first_is_one)
            self.one_table = first_is_one
            called = {id(one): name for name, one in _by_table(drawn)[1]}
            for one in drawn:
                name = called.get(id(one), one.name)
                one.held = _InEditor(one.index, name, frozenset({name, one.own}), False)
        else:
            self.edits = sum(1 for edit in edits if not (isinstance(edit, dict) and edit.get("enabled") is False))
            done, self.unmatched = self.run(self.settings)
            self.one_table, self.from_one_table = done.one_table, done.single_table
            layers, drawn = [*done.layers, *done.made], []
            for at, layer in enumerate(layers):
                if not layer.placed:
                    continue
                # A node that reads several circles names each layer as its own map does, one place after the other.
                name, index = layer.shown or layer.place, at if count == 1 else len(drawn)
                one = _Drawn(name if count > 1 else layer.shown, layer.workspace, layer.fc, layer.frame, index, index,
                             len(layers) > 1, own=layer.own, note=layer.note)
                # The names it goes on under mean it too, but another's of the map's (``feature_edits._pick_layer``).
                others = {called for each in layers if each.placed and each is not layer for called in each.names}
                names = {name, *layer.names, *{layer.name, layer.turn} - others}
                one.held = _InEditor(at, name, frozenset(names), at >= len(done.layers))
                drawn.append(one)
        for one in drawn:
            one.key = feature_edits.NEW_LAYER_KEY if one.held.made else keys.get(one.held.name) or self.settings.get("key")
        return drawn

    def run(self, settings) -> tuple:
        """``(done, skipped)``: the layers the Map Editor hands on with
        *settings* in its code (``feature_edits.edited_layers``), and how many
        of its edits the run skips, whole or in part."""
        from utk_curio.sandbox.util import feature_edits

        said, several = [], len(self._circles) > 1
        try:
            done = feature_edits.edited_layers(
                self._circles if several else self._circles[0], settings.get("edits") or [], key=settings.get("key"),
                layer=settings.get("layer"), keys=settings.get("keys") or {}, new_layers=settings.get("newLayers") or [],
                crs=settings.get("crs"), by_input=several, say=lambda _line, skipped=False: said.append(skipped),
            )
        except ValueError as exc:
            raise _refused(422, "edits-failed", "the Map Editor's edits do not apply", why=str(exc)) from None
        return done, sum(said)

    def edits_on(self, held) -> list:
        """The edits the Map Editor's code holds on its layer *held*, those
        switched off among them."""
        own = self.settings.get("layer")
        named = [(edit.get("layer") or own, edit) for edit in self.settings.get("edits") or []]
        return [edit for name, edit in named if (name in held.names if name else not held.made)]

    def edited_by(self, settings, held) -> tuple:
        """``(table, skipped)``: the layer *held* as the Map Editor hands it on
        with *settings* in its code (:meth:`run`), as a table."""
        done, skipped = self.run(settings)
        layer = [*done.layers, *done.made][held.at]
        return _Drawn(None, None, layer.fc, layer.frame).table(), skipped

    def ids_brought(self, held, key) -> list:
        """What the column *key* of the layer *held* holds before the edits of
        the node's code, as the Map Editor itself reads it."""
        table, _skipped = self.edited_by({**self.settings, "edits": []}, held)
        return _ids(_column(table, key).dropna().tolist())[0] if key in map(str, table.columns) else []

    def table_of(self, ref):
        """``(name, layer)``: the table a tab reads the layer *ref* of the
        map's document by, and the layer it draws for it, None when this input
        brings no such table. The document names a table (``table``), in the
        map's ``workspace``, or holds a chip, which a run replaces with the
        layer's name, or with its input's, ``oneTable``, when that input is
        one table (``code_references._resolved_text``), as a Map Editor's of
        one table is until a run makes the new layers it holds. *ref* also
        holds the layer's ``title``, the field it ``selects`` by and the other
        ``names`` a call may ask for it by."""
        workspace, name = ref.get("workspace"), ref.get("table")
        if ref.get("oneTable") and (self.one_table or (self.from_one_table and (workspace, name) not in self._tables)):
            name = ref["oneTable"]
        return name, self._tables.get((workspace, name))

    def shown(self) -> list:
        """The layers of the map's document this input brings, each table once,
        in its order (:class:`_Shown`), its title and the field it selects by
        those of the first entry of the table that gives one. Every layer,
        when no map shows them."""
        if self._documents is None:
            return [_Shown(name, None, None, layer, frozenset({name, layer.name, layer.own})) for name, layer in self._own]
        found: dict = {}
        for ref in self._documents:
            table, layer = self.table_of(ref)
            if layer is None:
                continue
            key = (ref.get("workspace"), table)
            before = found.get(key) or _Shown(table, None, None, layer, frozenset({table, layer.name, layer.own}))
            found[key] = _Shown(table, before.title or ref.get("title"), before.selects or ref.get("selects"), layer,
                                before.names | {ref.get("title"), *(ref.get("names") or [])})
        return list(found.values())


def _by_table(layers):
    """``(tables, own)``: the layers a map reads by ``(workspace, table)``, and
    each with its first name, in order. A layer is a table of its own name,
    else of the input it came on, ``input_<k>``, then ``input_<k>_<n>``; one
    whose name an earlier layer took is none. ``input_<k>`` also names the one
    named layer an input brings (``autkSourcesFrom`` in ``utils/autkInput.ts``),
    and a table answers to the name a Map Editor's map shows it by, then to the
    one it gives itself, when no other the map draws has it."""
    from utk_curio.sandbox.util import feature_edits, input_names

    def is_drawn(layer):
        return (layer.fc is None and layer.frame is None) or feature_edits._has_shapes(layer)

    def answers(layer, name):
        held = tables.setdefault((layer.workspace, name), layer)
        if not is_drawn(held) and is_drawn(layer):
            tables[layer.workspace, name] = layer

    tables: dict = {}
    circles: dict = {}
    for layer in layers:
        circles.setdefault(layer.circle, []).append(layer)
        name = layer.name or input_names.input_name(layer.index if layer.bundle else 0)
        if (layer.workspace, name) in tables:
            if layer.name:
                continue
            count = 1
            while (layer.workspace, f"{name}_{count}") in tables:
                count += 1
            name = f"{name}_{count}"
        tables[layer.workspace, name] = layer
    own = [(name, layer) for (_workspace, name), layer in tables.items()]
    for circle, brought in circles.items():
        only = feature_edits.all_it_brings(brought)
        if only and only.name:
            answers(only, input_names.input_name(circle))
    for name, layer in [*((one.note.get("name"), one) for one in layers), *((one.own, one) for one in layers)]:
        if name:
            answers(layer, name)
    return tables, own


# ── the network of lines ─────────────────────────────────────────────────────

_LINES = ("LineString", "MultiLineString")


def _all_lines(layer) -> bool:
    """Whether *layer* holds shapes, and each is a line."""
    if layer.fc is not None:
        kinds = {
            (feature.get("geometry") or {}).get("type") for feature in layer.fc["features"] if isinstance(feature, dict)
        }
    elif layer.frame is not None:
        from utk_curio.sandbox.util.codec import is_geospatial_frame

        shapes = layer.frame.geometry if is_geospatial_frame(layer.frame) else None
        kinds = set(shapes[~shapes.is_empty].geom_type.tolist()) if shapes is not None else set()
    else:
        return False
    kinds = {kind for kind in kinds if isinstance(kind, str)}
    return bool(kinds) and kinds <= set(_LINES)


def layers_meant(layers, wanted, table) -> tuple:
    """``(meant, names)``: those of *layers* a call may mean by the name
    *wanted*, the ones whose very *table* it is, else all that have it among
    their ``names``; and what a refusal calls them, or all of *layers* when it
    is none's, each table of a workspace once: by its title when that means it
    alone, else by its table."""
    def fit(name):
        return [one for one in layers if table(one) == name] or [
            one for one in layers if name is not None and name in one.names]

    meant, names = fit(wanted), {}
    for one in meant or layers:
        its = one.workspace, table(one)
        if {table(other) for other in fit(one.title)} == {table(one)}:
            names[its] = one.title
        names.setdefault(its, table(one))
    return meant, list(dict.fromkeys(names.values()))


def _asked_layer(shown, wanted):
    """The layer of lines a check is of (:class:`_Shown`): the only one the
    name *wanted* may mean, or with None the only one there is."""
    lines = [one for one in shown if _all_lines(one.layer)]
    if wanted is None and not lines:
        raise _refused(422, "no-lines", "the map draws no layer whose shapes are all lines")
    meant, names = layers_meant(lines, wanted, lambda one: one.table)
    if wanted is not None and not meant:
        raise _refused(400, "no-layer", "the map draws no layer of lines of that name", layer=wanted, layers=names)
    if len(meant or lines) > 1:
        raise _refused(400, "which-layer", "the call may mean more than one layer of lines", layers=names)
    return (meant or lines)[0]


def _placed(layer):
    """``(table, crs)``: *layer* as a table, and the code of the coordinate
    system the map draws its lines in: a table's own, any authority's, or for
    GeoJSON the one the map reads it in."""
    from utk_curio.sandbox.util import area_check, codec, input_layers

    table = layer.table()
    if layer.fc is not None:
        return table, area_check.detect_coordinate_format(layer.fc)
    crs = input_layers.system_code(codec.frame_crs_name(table))
    if crs is None:
        raise _refused(422, "no-coordinate-system", "the layer names no coordinate system by a code")
    return table, crs


def _with_a_length(shapes):
    """Which of *shapes* are lines to check: there, with a length, and with
    coordinates that are numbers."""
    import numpy as np
    import shapely

    kept = shapely.length(shapes) > 0
    corners, line = shapely.get_coordinates(shapes, return_index=True)
    kept[line[~np.isfinite(corners).all(axis=1)]] = False
    return kept


def _ids(values):
    """``(ids, problem)``: the id each line holds, as JSON writes it, a whole
    number as one, and why they do not tell the lines apart, ``(code, meta)``,
    None when they do."""
    import numpy as np

    ids, empty, long = [], 0, 0
    for value in values:
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, (int, float, str)) or value == "" or (
                isinstance(value, float) and not math.isfinite(value)):
            empty += 1
        elif isinstance(value, str) and len(value) > MAX_ID_CHARS:
            long += 1
        ids.append(value)
    if empty:
        return ids, ("key-empty", {"count": empty})
    if long:
        return ids, ("key-too-long", {"count": long, "most": MAX_ID_CHARS})
    shared = _sharing(ids)
    if shared > MOST_SHARED * len(ids):
        return ids, ("key-shared", {"count": shared, "lines": len(ids)})
    return ids, None


def _sharing(ids) -> int:
    """How many of *ids* another one equals."""
    return sum(count for count in Counter(ids).values() if count > 1)


def _column(table, name):
    """The column of *table* a call names *name*."""
    return table.iloc[:, [str(label) for label in table.columns].index(name)]


def _columns(table, kept) -> list:
    """``(name, ids, problem)`` of each column of *table* over the rows *kept*
    names, its geometry and a name two columns share left out."""
    names = Counter(str(label) for label in table.columns)
    return [
        (str(label), *_ids(table.iloc[:, at][kept].tolist())) for at, label in enumerate(table.columns)
        if names[str(label)] == 1 and getattr(table.dtypes.iloc[at], "name", "") != "geometry"
    ]


def _key_of(table, kept, wanted, candidates):
    """``(key, ids)``: the column the lines are told apart by, the one the
    call names, else the first of *candidates* the table has. A refusal names
    the columns that would do: whole numbers or texts, each line with one."""
    columns = [str(label) for label in table.columns]
    if wanted is not None:
        key = wanted if columns.count(wanted) == 1 else None
    else:
        key = next((name for name in candidates if name and columns.count(name) == 1), None)
    found, problem = None, ("no-key-column" if wanted is not None else "no-key", {})
    if key is not None:
        found, problem = _ids(_column(table, key)[kept].tolist())
    if problem is None:
        return key, found
    code, meta = problem
    would_do = [
        name for name, ids, why in _columns(table, kept)
        if why is None and not any(isinstance(value, float) for value in ids)
    ]
    raise _refused(400, code, "the lines have no column of their own ids", key=wanted if key is None else key,
                   columns=would_do[:COLUMNS_NAMED], more=max(0, len(would_do) - COLUMNS_NAMED), **meta)


class _Lines(NamedTuple):
    """The network a check or a fix is of: the *layer* a tab reads by the name
    *name* and whose document *selects* by a field, as a *table*; which of its
    rows are its lines (*kept*), their *shapes* in the coordinate system *crs*,
    and their *ids* in the column *key*; how far an end may be from a line it
    is short of (*tolerance*, in metres); and the tags that say which level each
    line is on (*level_tags*, :func:`_levels`)."""

    name: str
    selects: Optional[str]
    layer: _Drawn
    table: object
    kept: object
    shapes: object
    crs: str
    key: str
    ids: list
    tolerance: float
    level_tags: list

    def named(self) -> dict:
        """What an answer names the layer by: its *name*, and its ``workspace``
        when it is of one, since a map may draw a layer of that name of each of
        several."""
        return {"layer": self.name, **({"workspace": self.layer.workspace} if self.layer.workspace else {})}

    def found(self, network) -> dict:
        """What a check finds in *network*, these lines or what fixes leave of
        them (``network_check.problems``), with the group each line is in,
        ``groups``."""
        from utk_curio.sandbox.util import network_check

        try:
            found, groups = network_check.problems_and_groups(network, self.tolerance)
        except network_check.TooDense:
            raise _refused(422, "too-dense", "too many lines lie on each other") from None
        return {**found, "groups": groups}

    def counted(self, found, lines) -> dict:
        """The numbers an answer gives of what a check *found* in a network of
        so many *lines*."""
        from utk_curio.sandbox.util import network_check

        counts = Counter(problem["kind"] for problem in found["problems"])
        return {"lines": lines, "linesInProblems": found["lines"],
                "counts": {each: counts[each] for each in network_check.KINDS}, "openEnds": found["openEnds"]}

    def notes(self, line) -> dict:
        """What the line at the place *line* of the network says of itself in
        words, by column: each text of :data:`NOTE_COLUMNS`, then each other
        one that holds white space, the first :data:`MOST_NOTES` of them all
        (:func:`_noted`), its key and blank ones left out."""
        import numpy as np

        row = self.table.iloc[int(np.flatnonzero(self.kept)[line])].tolist()
        texts = [(name, _whole(value).strip()) for name, value in zip(map(str, self.table.columns), row)
                 if isinstance(value, str) and name != self.key]
        told: dict = {}
        for name, text in sorted(texts, key=lambda each: each[0].casefold() not in NOTE_COLUMNS):
            if len(told) < MOST_NOTES and (name.casefold() in NOTE_COLUMNS or re.search(r"\s", text)):
                note = _noted(text)
                if note:
                    told.setdefault(name, note)
        return told


def _whole(text) -> str:
    """*text* with half a character, which JavaScript leaves where it cuts an
    emoji in two, as the mark of one that cannot be read: an answer is written
    as UTF-8, which holds no half."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _noted(text) -> str:
    """*text* as a note holds it, at most :data:`MOST_NOTE_CHARS` characters.
    The backend takes the asker's saved keys out of it only after this, so a
    longer one is cut where white space stands, which cuts no key in two but
    one that holds white space itself, and a space ends its last word, which
    the mark of the cut would not. Empty for one with no white space so far
    in."""
    from utk_curio.common import redaction

    if len(text) <= MOST_NOTE_CHARS:
        return text
    cut = redaction.cut_at_space(text, MOST_NOTE_CHARS - 2)
    return cut and f"{cut} …"


def _lines_in(table) -> tuple:
    """``(kept, shapes)``: which rows of *table* are lines with a length, and
    their shapes."""
    import numpy as np

    shapes = np.asarray(table.geometry.to_numpy(), dtype=object)
    kept = _with_a_length(shapes)
    return kept, shapes[kept]


#: A tag in GDAL's text of those a layer has no column for, ``"bridge"=>"yes"``.
_OTHER_TAG = r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"'


def _levels(table, kept) -> tuple:
    """``(levels, tags)``: the level each of the lines *kept* names is on
    (``network_check.Level``), and the tags that do not tell the same of them
    all. A tag is a column of *table*, or else read out of its column
    ``other_tags``; ``layer`` and ``level`` count only beside a column
    ``osm_id``."""
    from utk_curio.sandbox.util import network_check

    columns, nothing = [str(label) for label in table.columns], [""] * int(kept.sum())

    def texts(name) -> list:
        """What each line holds in the column *name*, empty for nothing."""
        if name not in columns:
            return nothing
        held = _column(table, name)[kept]
        return ["" if none else str(value) for value, none in zip(held.tolist(), held.isna().tolist())]

    others = [dict(re.findall(_OTHER_TAG, text)) for text in texts("other_tags")]
    told = {
        tag: nothing if tag in ("layer", "level") and "osm_id" not in columns
        else texts(tag) if tag in columns else [held.get(tag, "") for held in others]
        for tag in network_check.LEVEL_TAGS
    }
    lines = list(zip(*told.values()))
    levels = {tags: network_check.Level.of(*tags) for tags in set(lines)}
    return [levels[tags] for tags in lines], [tag for tag, says in zip(told, zip(*levels.values())) if len(set(says)) > 1]


def _network(layers: MapLayers, ask) -> tuple:
    """``(lines, network)``: the network *ask*'s ``layer``, ``key`` and
    ``tolerance`` name, each optional (:class:`_Lines`), and its geometry
    (``network_check.Network``)."""
    import shapely

    from utk_curio.sandbox.util import network_check

    tolerance = ask.get("tolerance", TOLERANCE)
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not (
            LEAST_TOLERANCE <= tolerance <= MOST_TOLERANCE):
        raise _refused(400, "bad-read", f"tolerance is a number from {LEAST_TOLERANCE} to {MOST_TOLERANCE}")
    name, _title, selects, layer, _names = _asked_layer(layers.shown(), ask.get("layer"))
    table, crs = _placed(layer)
    kept, shapes = _lines_in(table)
    corners = int(shapely.get_num_coordinates(shapes).sum())
    if len(shapes) == 0:
        raise _refused(422, "no-lines", "the layer holds no line with a length")
    if len(shapes) > MOST_LINES or corners > MOST_CORNERS:
        raise _refused(422, "too-large", "the network is larger than a check takes",
                       lines=len(shapes), corners=corners, mostLines=MOST_LINES, mostCorners=MOST_CORNERS)
    key, ids = _key_of(table, kept, ask.get("key"), (layer.key, selects))
    levels, tags = _levels(table, kept)
    try:
        network = network_check.Network(shapes, crs, levels=levels)
    except network_check.Misplaced:
        raise _refused(422, "misplaced", "the coordinates are no place in the system the layer names") from None
    tolerance = int(tolerance) if float(tolerance).is_integer() else tolerance
    return _Lines(name, selects, layer, table, kept, shapes, crs, key, ids, tolerance, tags), network


def check(layers: MapLayers, ask) -> dict:
    """The answer of ``network.check`` (``tools.md``) but for the nodes and the
    results it names: *ask*'s ``layer``, ``key``, ``tolerance``, ``kind`` and
    ``from``, each optional. Every number counts the whole network, whatever
    ``kind`` and ``from`` ask; ``endsOnLines`` is how many ends lie on the lines
    ``counts`` has under ``touch``, where several may end on one, and
    ``partsAtEdge`` how many of those it has under ``part`` reach the edge of
    the data. A problem has ``notes`` when its lines say something in words
    (:func:`_notes_of`), which the size of the answer counts (:func:`_page`).
    ``card`` holds what the chat's card says beside them: how near two lines
    run that are one drawn twice (``beside``, in metres) and how many lines
    each of the first :data:`PARTS_TOLD` parts cut off from the rest has
    (``parts``); ``workspace``, the layer's when it is of one, finds it in the
    map's document. ``aside``, only where the levels of the lines leave
    something out, is how much (``network_check.problems``), with the ``tags``
    that tell those levels."""
    from utk_curio.sandbox.util import network_check

    kind, first = ask.get("kind"), ask.get("from", 1)
    if kind is not None and kind not in network_check.KINDS:
        raise _refused(400, "bad-read", f"kind is one of {', '.join(network_check.KINDS)}")
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise _refused(400, "bad-read", "from is a whole number from 1")
    lines, network = _network(layers, ask)
    found = lines.found(network)
    problems = found["problems"]
    listed, further = _page(problems, lines, kind, first)
    return {
        **lines.named(), "key": lines.key, "selects": lines.selects,
        "edits": layers.edits, "editsUnmatched": layers.unmatched, "tolerance": lines.tolerance,
        **lines.counted(found, len(lines.ids)), "endsOnLines": len({end for one in problems for end in one.get("ends", ())}),
        "partsAtEdge": sum(problem["kind"] == "part" and problem["atEdge"] for problem in problems),
        "sharedIds": _sharing(lines.ids), "next": further, "problems": listed,
        **({"aside": {**found["aside"], "tags": lines.level_tags}} if "aside" in found else {}),
        "card": {
            "beside": network_check.beside_within(lines.tolerance),
            "parts": [len(problem["lines"]) for problem in problems if problem["kind"] == "part"][:PARTS_TOLD],
        },
    }


def _page(problems, lines: _Lines, kind, first):
    """``(listed, next)``: the problems an answer lists, those of *kind*, or of
    every kind, from the number *first*, and the number the next answer goes
    on from, None after the last."""
    listed, chars = [], 0
    for number, problem in enumerate(problems, start=1):
        if number < first or (kind is not None and problem["kind"] != kind):
            continue
        told = _told(number, problem, lines)
        size = len(json.dumps(told, ensure_ascii=False)) + 2
        if listed and (len(listed) == MOST_PROBLEMS or chars + size > MOST_CHARS):
            return listed, number
        listed.append(told)
        chars += size
    return listed, None


def in_problems(layers: MapLayers, ask) -> dict:
    """What a selection of the lines in problems takes, for ``view.select``:
    those a check of *ask*'s ``layer``, ``key`` and ``tolerance`` names
    (:func:`check`), in the problems of its ``kinds``, or of every kind. The
    ``values`` are what the lines hold in the field the map selects them by,
    None for a layer that takes no selection, and ``picked`` is how many lines
    there are. Every other number is the check's, of the whole network."""
    import numpy as np

    from utk_curio.sandbox.reads import matches
    from utk_curio.sandbox.util import network_check

    kinds = ask.get("kinds", list(network_check.KINDS))
    if not isinstance(kinds, list) or not kinds or any(kind not in network_check.KINDS for kind in kinds):
        raise _refused(400, "bad-read", f"kinds is a list of {', '.join(network_check.KINDS)}")
    lines, network = _network(layers, ask)
    found = lines.found(network)
    picked = sorted(network_check.lines_in(one for one in found["problems"] if one["kind"] in kinds))
    values = None if lines.selects is None else matches.values_at(
        lines.table, lines.selects, np.flatnonzero(lines.kept)[picked])
    return {**lines.named(), "tolerance": lines.tolerance, **lines.counted(found, len(lines.ids)),
            "picked": len(picked), "values": values}


def _metres(value) -> float:
    """A gap in metres to 0.1, never 0: a gap is what makes it a problem."""
    return max(0.1, round(value, 1))


def _told(number, problem, lines: _Lines) -> dict:
    """*problem* as an answer lists it, those of the network's *lines* it names
    by their ids, with their ``notes`` (:func:`_notes_of`) when they have
    any."""
    kind, ids = problem["kind"], lines.ids
    told = {"n": number, "kind": kind, "line": ids[problem["line"]]}
    if "lines" in problem:
        named, chars = [], 0
        for line in problem["lines"]:
            chars += len(json.dumps(ids[line], ensure_ascii=False)) + 2
            if named and chars > MOST_LINES_CHARS:
                break
            named.append(ids[line])
        told.update(lines=named, count=len(problem["lines"]))
    if kind == "part":
        told.update(length=round(problem["length"]), to=ids[problem["to"]], metres=_metres(problem["gap"]),
                    atEdge=problem["atEdge"])
    elif "to" in problem:
        told["to"] = ids[problem["to"]]
        if kind == "end":
            told["metres"] = _metres(problem["metres"])
        elif kind == "duplicate":
            told["metres"] = round(problem["metres"], 1)
    told["at"] = problem["at"]
    notes = _notes_of(problem, lines)
    return {**told, "notes": notes} if notes else told


def _notes_of(problem, lines: _Lines) -> dict:
    """What the network's *lines* that *problem* names say in words
    (:meth:`_Lines.notes`), by line id, as JSON writes one as a key: its
    ``line``, its ``to`` and the first :data:`LINES_NOTED` of its ``lines``. Of
    two that share an id, the first one's in each column."""
    named = problem["line"], problem.get("to", problem["line"]), *problem.get("lines", [])[:LINES_NOTED]
    notes: dict = {}
    for line in dict.fromkeys(named):
        said = lines.notes(line)
        if said:
            notes[str(lines.ids[line])] = {**said, **notes.get(str(lines.ids[line]), {})}
    return notes


# ── mending the network ──────────────────────────────────────────────────────

def fix(layers: MapLayers, ask) -> dict:
    """The answer of ``network.fix`` (``tools.md``) but for its words: *ask*'s
    ``fixes``, each made on the lines as those before it leave them
    (``network_fix.Mending``), or a refusal that names every one that does not
    fit; or, for its ``kinds``, a fix of every place of those kinds, what does
    not fit left as it is (:class:`_ByKinds`), with the numbers of the places
    (``byKinds``). ``layer``, ``key`` and ``tolerance`` are a check's, and
    ``by`` is the agent's name, which begins the label of each edit it wrote.

    ``edits`` holds each fix's own, which the node's code takes after its
    others (``feature_edits_code.settings_with``, with what ``editor`` holds).
    A line one adds carries the values of the line it was cut from, so none of
    them is for an agent to read. The edits go through the node's own function
    first: the layer must come out with the lines the fixes leave."""
    from utk_curio.sandbox.util import feature_edits, feature_edits_code, network_check, network_fix

    by_kinds, by = "kinds" in ask, ask.get("by")
    asked = _kinds_of(ask) if by_kinds else _fixes_of(ask)
    if not isinstance(by, str) or not by:
        raise _refused(400, "bad-read", "a fix says which agent makes it")
    lines, network = _network(layers, ask)
    held = lines.layer.held
    if held is None:
        raise _refused(400, "bad-read", "no Map Editor holds this layer")
    there = layers.edits_on(held)
    if there and lines.layer.key not in (None, lines.key):
        raise _refused(400, "other-key", "the Map Editor's edits of this layer name its lines by another column",
                       key=lines.key, editorKey=lines.layer.key)

    before = lines.found(network)
    rows = Counter(map(feature_edits._id_key, _column(lines.table, lines.key).tolist()))
    taken = [*lines.ids, *layers.ids_brought(held, lines.key), *(edit["id"] for edit in there if edit["op"] == "add")]
    mending_of = functools.partial(network_fix.Mending, held=rows, tolerance=lines.tolerance, new_ids=_new_ids(taken))
    removed = functools.cache(lambda: _removed_before(layers, lines, network, [
        edit for edit in there if edit["op"] == "remove" and edit.get("enabled") is not False
        and str(edit.get("label") or "").startswith(f"{by}, ")]))
    editor = {"layer": held.name, "key": lines.key, "crs": lines.crs, "made": held.made}
    if by_kinds:
        mending = _ByKinds(layers, ask, lines, network, before, mending_of, removed, editor)
        mending.mend()
    else:
        mending = mending_of(network, before["groups"], lines.ids, lines.shapes)
        for number, one in enumerate(asked, start=1):
            mending.take(number, one)
        if mending.misfits:
            raise _refused(422, "misfit", "not every fix fits the network", fixes=mending.misfits)

    values, left = _values_of(lines, sorted(set(mending.part_of.values())))
    edits = [edit for made in mending.fixes for edit in made["edits"]]
    for edit in edits:
        carried = values[mending.part_of[edit["id"]]] if edit["op"] == "add" else None
        if carried:
            edit["values"] = carried
    settings = feature_edits_code.normalize_edit_features(
        feature_edits_code.settings_with(layers.settings, edits, **editor))
    table, skipped = layers.edited_by(settings, held)
    kept, shapes = _lines_in(table)
    if skipped > layers.unmatched or _same_lines(_column(table, lines.key)[kept].tolist(), shapes) != _same_lines(
            *zip(*((line.id, line.shape) for line in mending.lines))):
        raise _refused(422, "not-applied", "the node's own function does not make of the edits what the fixes leave",
                       skipped=max(0, skipped - layers.unmatched))

    after = mending.found if by_kinds else lines.found(mending.network)
    for groups, now in ((before["groups"], after["groups"]),
                        (network_check.joined(network), network_check.joined(mending.network))):
        cut_off = _cut_off(groups, now, mending.lines, mending.network)
        if cut_off:
            raise _refused(422, "cuts-off", "the fixes would cut lines off", **cut_off)
    past = mending.gone and removed().past_the_most(mending.gone, mending.gone_metres)
    if past:
        raise _refused(422, "removes-too-much", "the fixes would remove too much of the network", **past)
    return {
        "layer": lines.name, "key": lines.key, "tolerance": lines.tolerance,
        "fixes": [{name: value for name, value in made.items() if name != "edits"} for made in mending.fixes],
        "leftOut": mending.left_out, "columnsLeft": left,
        "before": lines.counted(before, len(lines.ids)), "after": lines.counted(after, len(mending.lines)),
        "editor": editor, "edits": [made["edits"] for made in mending.fixes],
        **({"byKinds": mending.told()} if by_kinds else {}),
    }


def _fixes_of(ask) -> list:
    """The fixes a call asks, each of a kind and with what that kind names
    (:data:`FIXES`): lines by their ids, and a length in metres."""
    from utk_curio.sandbox.util.network_fix import REMOVE_MOST

    def fits(name, value) -> bool:
        if isinstance(value, str):
            return name != "shorterThan" and 0 < len(value) <= MAX_ID_CHARS
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return False
        return name != "shorterThan" or 0 < value <= REMOVE_MOST

    fixes = ask.get("fixes")
    if not isinstance(fixes, list) or not 1 <= len(fixes) <= MOST_FIXES:
        raise _refused(400, "bad-read", f"a call makes 1 to {MOST_FIXES} fixes")
    for number, one in enumerate(fixes, start=1):
        names = {*one} - {"fix"} if isinstance(one, dict) else None
        if names is None or names not in FIXES.get(str(one.get("fix")), ()) or not all(
                fits(name, one[name]) for name in names):
            raise _refused(400, "bad-read", f"fix {number} is none a network takes")
    return fixes


def _new_ids(taken):
    """The ids the lines a call adds take where *taken* are: those the mouse's
    tools would give one after the other (``network_tools.next_id``), but for
    the first :data:`IDS_LEFT`."""
    from utk_curio.sandbox.util import network_tools

    first, used = network_tools.next_id(taken, []), {value for value in taken if isinstance(value, str)}
    free = itertools.count(first) if not isinstance(first, str) else (
        name for name in map("new-{}".format, itertools.count(1)) if name not in used)
    return itertools.islice(free, IDS_LEFT, None)


def _values_of(lines: _Lines, places) -> tuple:
    """``(values, left)``: what a part of each line in *places*, added as a
    line, keeps of its properties, by its place, as the page reads them
    (``network_tools.carried_values``), and the columns an edit cannot hold."""
    import numpy as np

    from utk_curio.sandbox.util import network_tools, parsers

    if not places:
        return {}, []
    rows = np.flatnonzero(lines.kept)[places].tolist()
    features = [lines.layer.fc["features"][row] for row in rows] if lines.layer.fc is not None else (
        parsers.parseOutput(lines.table.iloc[rows])["data"]["features"])
    carried = [network_tools.carried_values(feature.get("properties"), lines.key) for feature in features]
    return {place: values for place, (values, _left) in zip(places, carried)}, list(
        dict.fromkeys(column for _values, left in carried for column in left))


def _same_lines(ids, shapes) -> Counter:
    """The lines *ids* and *shapes* give, to compare: each its id as an edit
    names it, and its corners to the last digit."""
    import shapely

    from utk_curio.sandbox.util.feature_edits import _id_key

    return Counter(zip(map(_id_key, ids), shapely.to_wkb(list(shapes)).tolist()))


def _cut_off(before, after, own, network) -> Optional[dict]:
    """The lines fixes cut off, the first :data:`CUT_OFF_NAMED` by their ids,
    and how many they are; None when there is none. The lines of one group
    *before* the fixes, the group of each line there was, must all be in one
    group *after*, that of each of the lines *own* they leave, which *network*
    is. By a check's groups they leave no more parts, and by those of the lines
    that are joined (``network_check.joined``) they take no two apart that only
    cross or come near each other then."""
    import numpy as np

    lengths, stays = np.bincount(after, weights=network.lengths), {}
    came_from = [before[line.of] for line in own]
    for part, now in zip(came_from, after):
        stays[part] = max(stays.get(part, now), now, key=lambda group: lengths[group])
    cut_off = [line.id for line, part, now in zip(own, came_from, after) if stays[part] != now]
    return {"lines": cut_off[:CUT_OFF_NAMED], "count": len(cut_off)} if cut_off else None


class _Removed(NamedTuple):
    """What the earlier edits of one agent removed of a network: how many lines
    (*count*) and *metres*, and the length of the network without those edits
    (*whole*)."""

    count: int
    metres: float
    whole: float

    def past_the_most(self, count, metres) -> Optional[dict]:
        """What tells that so many more lines, of so many *metres*, are past
        the most one agent removes of a network (:data:`MOST_REMOVED`,
        :data:`MOST_LINES_REMOVED`); None when they are not."""
        count, metres = self.count + count, self.metres + metres
        if count <= MOST_LINES_REMOVED or metres <= MOST_REMOVED * self.whole:
            return None
        return {"percent": math.ceil(100 * metres / self.whole), "most": round(100 * MOST_REMOVED),
                "lines": count, "mostLines": MOST_LINES_REMOVED}


def _removed_before(layers: MapLayers, lines: _Lines, network, earlier) -> _Removed:
    """What the edits *earlier* of the node's code, those one agent removed
    lines with, took of the *network* (:class:`_Removed`)."""
    now = float(network.lengths.sum())
    if not earlier:
        return _Removed(0, 0.0, now)
    edits = [edit for edit in layers.settings["edits"] if not any(edit is one for one in earlier)]
    table, _skipped = layers.edited_by({**layers.settings, "edits": edits}, lines.layer.held)
    without = network.with_lines(_lines_in(table)[1], None)
    whole = float(without.lengths.sum())
    return _Removed(max(0, len(without) - len(network)), max(0.0, whole - now), whole)


# ── every place of some kinds of problem ─────────────────────────────────────

def _kinds_of(ask) -> list:
    """The kinds of problem a call names, some of :data:`MENDED_BY`, each once
    and with no fixes beside them."""
    kinds = ask["kinds"]
    if "fixes" in ask or not isinstance(kinds, list) or not kinds or len(kinds) != sum(kind in kinds for kind in MENDED_BY):
        raise _refused(400, "bad-read", f"kinds is a list of some of {', '.join(MENDED_BY)}, each once, with no fixes")
    return kinds


def _fix_of(problem, ids) -> dict:
    """The fix that mends *problem*, as one of a call's ``fixes`` asks it, its
    lines by their *ids*."""
    line = ids[problem["line"]]
    if problem["kind"] == "touch":
        return {"fix": "snap", "to": line}
    return {"fix": MENDED_BY[problem["kind"]], "line": line, "to": ids[problem["to"]]}


class _ByKinds:
    """The lines of a network as a call by ``kinds`` mends them: every place of
    those kinds a check finds but those its ``left`` names, in rounds, each a
    ``network_fix.Mending`` of the lines as the one before left them. It holds
    what :func:`fix` reads of a ``Mending``, each line with its place in the
    layer, and what a check finds in the lines then (*found*).

    A place is one an earlier check found when both are of one kind and of the
    same lines of the layer, those its ``line`` and ``to`` are, or are parts of
    (its *key*). One that is left is the same place whatever its kind is by
    then, and one of an end or of a line drawn twice whatever is beside it
    (:meth:`_look`). The node's code takes edits up to the call's ``most``
    characters, its comment lines left out, each under the label its ``labels``
    give the kind of the fix."""

    def __init__(self, layers: MapLayers, ask, lines: _Lines, network, found, mending_of, removed, editor):
        from utk_curio.sandbox.util import network_check
        from utk_curio.sandbox.util.feature_edits_code import edit_features_code, py_literal

        self._ask, self._layer, self._mending_of, self._removed = ask, lines, mending_of, removed
        self._bare, self._editor = {**layers.settings, "edits": []}, editor
        first = mending_of(network, found["groups"], lines.ids, lines.shapes)
        self.lines, self.network, self.found, self._joined = first.lines, network, found, network_check.joined(network)
        self.fixes, self.left_out, self.part_of, self.gone, self.gone_metres = [], [], {}, 0, 0.0
        #: Why each place the last round looked at is not mended, by its key,
        #: and why each whose fix would cut lines off is not tried again.
        self._why, self._aside = {}, {}
        #: The characters of the node's code, with what its call says once it
        #: holds new edits; and whether the next fix has no room there.
        self._written, self._full = len(py_literal(editor)), False
        with contextlib.suppress(ValueError):  # Code the node would not read back is refused when it is written.
            self._written += len(edit_features_code(layers.settings, len(layers._circles), []))
        #: The lines each entry of ``left`` names, by their places in the
        #: layer; and the entries that named a place other than a part.
        self._left = [[{*first._named(line_id)[0]} for line_id in entry] for entry in ask.get("left") or []]
        self._no_part: set = set()
        #: The lines no removal takes, both of each pair an entry names that the
        #: first check found drawn twice, each with those entries; of each line
        #: that would go at a place that is left, the key of that place; and of
        #: each end that is left, by its line and where it is, the key of its
        #: place and the entries that name it.
        self._safe, self._goes_at, self._ends = {}, {}, {}
        self._look()
        self._safe = {line: by for _key, lines, kind, by in self._left_now if kind == "duplicate" for line in lines}
        self._first, self._came_up = len(self._places), 0
        #: The places left of those the first check found, each the lines in its
        #: key and all its lines.
        self._first_left = [(key[1], self._lines_of(problem)) for key, problem, left in self._places if left]

    def mend(self) -> None:
        """Mend the places in rounds, until one changes nothing, the node's
        code is full, or the call made the most fixes or rounds it makes."""
        for _number in range(MOST_ROUNDS):
            if not self._round() or self._full or len(self.fixes) == MOST_BY_KINDS:
                break

    def _look(self) -> None:
        """Keep the places the check finds now, of the kinds asked (*_places*):
        each its key, its problem and whether it is left, in the order a round
        takes them. An entry of ``left`` names a problem when each of its lines
        is one of the problem's, not only the line a part is nearest to; and a
        part only when it named no other place.

        Neither line of a pair that an entry names as drawn twice goes in this
        call, nor any part of it (*_safe*). The check names the line that would
        go beside the longest one it runs along, and an end beside the nearest,
        which can be another once lines were cut: what is left there stays left,
        by the same entry and as the same place. *_stay* has the ids of the
        lines of each place left, by the entry, and *_left_now* its key, its
        lines, its kind and its entries, but for a part's."""
        from utk_curio.sandbox.util import network_check

        self._places, self._stay, self._left_now, order = [], {}, [], [*MENDED_BY]
        for problem in self.found["problems"]:
            kind, goes = problem["kind"], self.lines[problem["line"]].of
            pair = frozenset(self.lines[problem[name]].of for name in ("line", "to") if name in problem)
            own = {self.lines[line].of for line in network_check.lines_in([problem])}
            by = [at for at, entry in enumerate(self._left)
                  if any(map(own.intersection, entry)) and all(map((own | pair).intersection, entry))]
            if kind == "duplicate" and (goes in self._goes_at or kind in self._ask["kinds"]):
                by = by or self._safe.get(goes, [])
            key = ("left", pair | own & set().union(*self._left[by[0]])) if by else (kind, pair)
            if kind == "duplicate" and by:
                key = self._goes_at.setdefault(goes, key)
            elif kind == "end" and (by or (goes, *problem["at"]) in self._ends):
                key, by = self._ends.setdefault((goes, *problem["at"]), (key, by))
            if kind == "part":
                by = [at for at in by if at not in self._no_part]
            elif by:
                self._no_part.update(by)
                self._left_now.append((key, own, kind, by))
            for at in by:
                self._stay.setdefault(at, {})[self._ids_now(at, problem)] = None
            if kind in self._ask["kinds"]:
                self._places.append((key, problem, bool(by)))
        self._places.sort(key=lambda place: order.index(place[1]["kind"]))

    def _lines_of(self, problem) -> list:
        """The lines *problem* names, each once, as they are now."""
        named = problem["line"], *problem.get("lines", ()), problem.get("to", problem["line"])
        return [self.lines[line] for line in dict.fromkeys(named)]

    def _ids_now(self, at, problem) -> tuple:
        """The ids the lines of the entry *at* of ``left`` have in *problem*, a
        place left by it, in the entry's order: each the one it gives while a
        line there has it, else that of the part of that line there. Those of
        the place itself, where the entry has a line that is not there."""
        there = self._lines_of(problem)
        now = [[line.id for line in there if line.of in places] for places in self._left[at]]
        if not all(now):
            return tuple(line.id for line in there)
        return tuple(given if given in ids else ids[0] for given, ids in zip(self._ask["left"][at], now))

    def _round(self) -> bool:
        """Mend each place there is but those left and those set aside, up to
        the most fixes of a call and as many as the node's code has room for,
        then keep the first of the fixes, those that cut no line off. The place
        of the next fix, when that one does, is set aside. Whether the round
        kept a fix or set a place aside."""
        ids, of = [line.id for line in self.lines], [line.of for line in self.lines]
        mending = self._mending_of(self.network, self.found["groups"], ids, [line.shape for line in self.lines])
        # After each fix: the lines, how many went, their metres, and the characters the edits take.
        after, looked, full = [(mending.lines, 0, 0.0, self._written)], [], False
        for key, problem, left in self._places:
            if left or key in self._aside:
                continue
            if len(self.fixes) + len(mending.fixes) == MOST_BY_KINDS:
                break
            why, misfits = self._past_the_most(mending, problem), len(mending.misfits)
            if not why:
                mending.take(len(self.fixes) + len(after), _fix_of(problem, ids))
                why = mending.misfits[-1] if len(mending.misfits) > misfits else None
            if len(mending.fixes) == len(after):
                written = after[-1][-1] + self._size(mending)
                full = written > self._ask.get("most", math.inf)
                if full:
                    break
                after.append((self._in_order(mending), mending.gone, mending.gone_metres, written))
            looked.append((len(mending.fixes), key, why))

        kept, cut_off = self._hold_together([lines for lines, *_ in after])
        self._full = full and not cut_off
        if cut_off:
            culprit = next(key for made, key, why in looked if made == kept + 1 and not why)
            self._aside[culprit] = {"why": "cuts-off", **cut_off}
        settled = Counter(key for made, key, why in looked if made <= kept and not why)
        self._why = {key: why for made, key, why in looked if made <= kept and why and key not in settled}
        there = Counter(key for key, *_ in self._places) - settled

        fixes, (own, gone, metres, self._written) = mending.fixes[:kept], after[kept]
        self.fixes += fixes
        self.part_of.update({one["id"]: of[mending.part_of[one["id"]]] for fix in fixes for one in fix["added"]})
        self.lines = [line._replace(of=of[line.of]) for line in own]
        self.gone, self.gone_metres = self.gone + gone, self.gone_metres + metres
        self._look()
        self._came_up += sum((Counter(key for key, *_ in self._places) - there).values())
        return kept > 0 or bool(cut_off)

    def _in_order(self, mending) -> list:
        """The lines of *mending*, in a call that leaves places as the node
        hands them on, the parts of cut lines last. Of two lines as near, or of
        one length, a check names the first, and the next call has to find a
        place that is left by the lines this one names."""
        if not self._left:
            return mending.lines
        last = {line_id: at for at, line_id in enumerate(mending.part_of)}
        return sorted(mending.lines, key=lambda line: last.get(line.id, -1))

    def _past_the_most(self, mending, problem) -> Optional[dict]:
        """Why a line drawn twice stays: with it, the agent's removals would be
        past the most (:meth:`_Removed.past_the_most`); None when it may go."""
        if problem["kind"] != "duplicate":
            return None
        going = [at for at, line in enumerate(mending.lines) if line.of == problem["line"]]
        past = self._removed().past_the_most(
            self.gone + mending.gone + len(going),
            self.gone_metres + mending.gone_metres + float(mending.network.lengths[going].sum()))
        return past and {"why": "removes-too-much", **past}

    def _size(self, mending) -> int:
        """The characters the edits of the last fix of *mending* take in the
        node's code, a line of its call each."""
        from utk_curio.sandbox.util.feature_edits_code import py_literal, settings_with

        made = mending.fixes[-1]
        of = {one["id"]: self.lines[mending.part_of[one["id"]]].of for one in made["added"]}
        values, _left = _values_of(self._layer, sorted({*of.values()}))
        edits = [{**edit, "label": (self._ask.get("labels") or {}).get(made["kind"], ""),
                  **({"values": values[of[edit["id"]]]} if edit["op"] == "add" else {})} for edit in made["edits"]]
        return sum(len(f"\n    {py_literal(edit)},") for edit in settings_with(self._bare, edits, **self._editor)["edits"])

    def _hold_together(self, after) -> tuple:
        """``(kept, cut_off)``: how many of a round's first fixes cut no line
        off (:func:`_cut_off`), found by halves over *after*, the lines before
        them and after each, and what the next one cuts off, None when all of
        them hold. The network and what the check finds in it become those
        after the ones *kept*."""
        from utk_curio.sandbox.util import network_check

        kept, past, at, cut_off = 0, len(after), len(after) - 1, None
        now = self.network, self.found, self._joined
        while past - kept > 1:
            own, found = after[at], None
            network = self.network.with_lines([line.shape for line in own], [line.of for line in own])
            joined = network_check.joined(network)
            cut = _cut_off(self._joined, joined, own, network)
            if not cut:
                found = self._layer.found(network)
                cut = _cut_off(self.found["groups"], found["groups"], own, network)
            if cut:
                past, cut_off = at, cut
            else:
                kept, now = at, (network, found, joined)
            at = (kept + past) // 2
        self.network, self.found, self._joined = now
        return kept, cut_off

    def told(self) -> dict:
        """The numbers of the places of the kinds asked: those the first check
        ``found`` and those that ``cameUp`` since; of them all, how many are
        ``mended``, ``left`` as asked, ``notMended``, the first with ``why``
        each, by the fix it takes now, and ``waiting``, the node's code being
        ``full`` or not. ``leftMended`` has, for each place among those mended
        that was left and that another's fix took away, the ids its lines had
        before the call; and ``setAside`` is how many of those not mended took
        a round of the call each, since their fix would cut lines off. Of the
        entries of ``left``, by their places in it, ``stay`` has those of the
        places left that are there now, for the next call: each by the ids its
        lines have by then, once for each different set of them. ``unfit`` are
        those that name no such place, nor one of ``leftMended``."""
        ids, whys = [line.id for line in self.lines], {**self._why, **self._aside}
        left = sum(left for *_, left in self._places)
        why = [{**whys[key], **_fix_of(problem, ids)} for key, problem, left in self._places if not left and key in whys]
        gone, count, by_key = [], Counter(), Counter(key[1] for key, *_ in self._left_now)
        for lines, there in self._first_left:
            its, count[lines] = {line.of for line in there}, count[lines] + 1
            # Still there while as many of those left now have its key, or two of its lines, the key's among them.
            if count[lines] > by_key[lines] and count[lines] > sum(
                    key[1] == lines or lines <= own and len(its & own) > 1 for key, own, *_ in self._left_now):
                gone.append((lines, [line.id for line in there if len(lines) == 1 or line.of in lines]))
        return {
            "found": self._first, "cameUp": self._came_up, "mended": self._first + self._came_up - len(self._places),
            "left": left, "notMended": len(why), "why": why[:NOT_MENDED_NAMED],
            "waiting": len(self._places) - left - len(why), "full": self._full,
            "setAside": sum(one["why"] == "cuts-off" for one in why),
            "leftMended": [named for _lines, named in gone],
            "unfit": [at for at, entry in enumerate(self._left) if at not in self._stay and not any(
                all(map(lines.intersection, entry)) for lines, _named in gone)],
            "stay": [[at, [*now]] for at in sorted(self._stay) for now in self._stay[at]],
        }


# ── a selection's features ───────────────────────────────────────────────────

def match(layers: MapLayers, ask, folder) -> dict:
    """The key values of the features a selection names in the first layer of
    the map's document this input brings, as ``matches.matched`` answers them,
    *ask* its ``field`` and one of ``where``, ``top`` and ``values``, with the
    table a tab reads that layer by (``layer``)."""
    from utk_curio.sandbox.reads import matches

    shown = next((one for one in layers.shown() if one.layer.fc is not None or one.layer.frame is not None), None)
    if shown is None:
        raise _refused(404, "layer-not-here", "this input brings no such layer")
    return {**matches.matched(shown.layer.table(), ask, folder), "layer": shown.table}


def answered(value, options, folder) -> dict:
    """The answer of the read ``map.network`` of a node's input *value*:
    *options* says which layers a map draws from it (:class:`MapLayers`) and
    holds one ask, ``check``, ``problems``, ``fix`` or ``match``. DuckDB spills
    in *folder*."""
    asks = [name for name in ("check", "problems", "fix", "match") if isinstance(options.get(name), dict)]
    if len(asks) != 1:
        raise _refused(400, "bad-read", "a read of a network names a check, its problems, a fix or a match")
    layers, ask = MapLayers(value, options), options[asks[0]]
    if asks == ["match"]:
        return match(layers, ask, folder)
    return {"check": check, "problems": in_problems, "fix": fix}[asks[0]](layers, ask)

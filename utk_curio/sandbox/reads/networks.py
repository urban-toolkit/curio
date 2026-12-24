"""The read ``map.network``: the layers an Autark map draws from one node's
stored input, and one ask of them (:func:`answered`).

The input is a Map Editor's, with the edits its code holds now, as the map it
feeds draws them before any run (``drawnInput`` in
``utils/editFeatures/mapEditsPreview.ts``), or the map's own, for a map no Map
Editor feeds. The four asks:

- ``check`` (:func:`check`): the places where the lines of one layer do not
  join (``util/network_check.py``), each line named by its id in the layer's
  key column. The tool ``network.check`` asks it.
- ``problems`` (:func:`in_problems`): the lines in the problems of some kinds,
  or of all, as such a check finds them, by the values the map selects them by.
  ``view.select`` asks it.
- ``fix`` (:func:`fix`): the edits that mend such a layer as an agent asks, by
  its lines' ids (``util/network_fix.py``), for the code of the Map Editor that
  holds it. ``network.fix`` asks it, and writes them.
- ``match`` (:func:`match`): the key values of the features of one layer a
  selection names, as ``output.match`` finds a stored table's
  (``matches.matched``). ``view.select`` asks it.

It runs no node code, and what the edits say as they apply, ids among it, is
counted and never printed. A refusal's words here are for a log: the backend
words each for the agent by its code (``application/networks.py``).
"""
from __future__ import annotations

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
    """``(levels, tags)``: the level each line *kept* names of *table* is on
    (``network_check.Level``), None when no tag says, and the tags that do, of
    ``network_check.LEVEL_TAGS``. Each is read from its column, or, where there
    is none, out of the column ``other_tags``, and ``layer`` and ``level`` only
    from lines with a column ``osm_id``."""
    from utk_curio.sandbox.util import network_check

    columns = [str(label) for label in table.columns]

    def texts(name) -> list:
        """What each line holds in the column *name*, None for nothing."""
        held = _column(table, name)[kept]
        return [None if empty else str(value) for value, empty in zip(held.tolist(), held.isna().tolist())]

    others = [dict(re.findall(_OTHER_TAG, text or "")) for text in texts("other_tags")] if "other_tags" in columns else []
    told = {}
    for tag in network_check.LEVEL_TAGS:
        if tag in ("bridge", "tunnel") or "osm_id" in columns:
            values = texts(tag) if tag in columns else [held.get(tag) for held in others]
            if any(value is not None for value in values):
                told[tag] = values
    if not told:
        return None, []
    nothing = [None] * int(kept.sum())
    of_each = list(zip(*(told.get(tag, nothing) for tag in network_check.LEVEL_TAGS)))
    levels = {tags: network_check.Level.of(*tags) for tags in set(of_each)}
    return [levels[tags] for tags in of_each], list(told)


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
    the data. ``card`` holds what the chat's card says beside them: how near
    two lines run that are one drawn twice (``beside``, in metres) and how many
    lines each of the first :data:`PARTS_TOLD` parts cut off from the rest has
    (``parts``); ``workspace``, the layer's when it is of one, finds it in the
    map's document. ``aside``, for the summary alone, is there only where the
    levels of the lines leave something out: how many of each
    (``network_check.problems``), and the tags that tell those levels
    (``tags``)."""
    from utk_curio.sandbox.util import network_check

    kind, first = ask.get("kind"), ask.get("from", 1)
    if kind is not None and kind not in network_check.KINDS:
        raise _refused(400, "bad-read", f"kind is one of {', '.join(network_check.KINDS)}")
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise _refused(400, "bad-read", "from is a whole number from 1")
    lines, network = _network(layers, ask)
    found = lines.found(network)
    problems = found["problems"]
    listed, further = _page(problems, lines.ids, kind, first)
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


def _page(problems, ids, kind, first):
    """``(listed, next)``: the problems an answer lists, those of *kind*, or of
    every kind, from the number *first*, and the number the next answer goes
    on from, None after the last."""
    listed, chars = [], 0
    for number, problem in enumerate(problems, start=1):
        if number < first or (kind is not None and problem["kind"] != kind):
            continue
        told = _told(number, problem, ids)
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


def _told(number, problem, ids) -> dict:
    """*problem* as an answer lists it, its lines by their *ids*."""
    kind = problem["kind"]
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
    return told


# ── mending the network ──────────────────────────────────────────────────────

def fix(layers: MapLayers, ask) -> dict:
    """The answer of ``network.fix`` (``tools.md``) but for its words: *ask*'s
    ``fixes``, each made on the lines as those before it leave them
    (``network_fix.Mending``), or a refusal that names every one that does not
    fit. ``layer``, ``key`` and ``tolerance`` are a check's, and ``by`` is the
    agent's name, which begins the label of each edit it wrote.

    ``edits`` holds each fix's own, which the node's code takes after its
    others (``feature_edits_code.settings_with``, with what ``editor`` holds).
    A line one adds carries the values of the line it was cut from, so none of
    them is for an agent to read. The edits go through the node's own function
    first: the layer must come out with the lines the fixes leave."""
    from utk_curio.sandbox.util import feature_edits, feature_edits_code, network_check, network_fix

    fixes, by = _fixes_of(ask), ask.get("by")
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
    mending = network_fix.Mending(
        network, before["groups"], lines.ids, lines.shapes, rows, lines.tolerance, _new_ids(taken))
    for number, asked in enumerate(fixes, start=1):
        mending.take(number, asked)
    if mending.misfits:
        raise _refused(422, "misfit", "not every fix fits the network", fixes=mending.misfits)

    values, left = _values_of(lines, sorted(set(mending.part_of.values())))
    edits = [edit for made in mending.fixes for edit in made["edits"]]
    for edit in edits:
        carried = values[mending.part_of[edit["id"]]] if edit["op"] == "add" else None
        if carried:
            edit["values"] = carried
    editor = {"layer": held.name, "key": lines.key, "crs": lines.crs, "made": held.made}
    settings = feature_edits_code.normalize_edit_features(
        feature_edits_code.settings_with(layers.settings, edits, **editor))
    table, skipped = layers.edited_by(settings, held)
    kept, shapes = _lines_in(table)
    if skipped > layers.unmatched or _same_lines(_column(table, lines.key)[kept].tolist(), shapes) != _same_lines(
            *zip(*((line.id, line.shape) for line in mending.lines))):
        raise _refused(422, "not-applied", "the node's own function does not make of the edits what the fixes leave",
                       skipped=max(0, skipped - layers.unmatched))

    after = lines.found(mending.network)
    _hold_together(before["groups"], after["groups"], mending)
    _hold_together(network_check.joined(network), network_check.joined(mending.network), mending)
    _hold_to_the_most(layers, lines, network, mending, [
        edit for edit in there if edit["op"] == "remove" and edit.get("enabled") is not False
        and str(edit.get("label") or "").startswith(f"{by}, ")])
    return {
        "layer": lines.name, "key": lines.key, "tolerance": lines.tolerance,
        "fixes": [{name: value for name, value in made.items() if name != "edits"} for made in mending.fixes],
        "leftOut": mending.left_out, "columnsLeft": left,
        "before": lines.counted(before, len(lines.ids)), "after": lines.counted(after, len(mending.lines)),
        "editor": editor, "edits": [made["edits"] for made in mending.fixes],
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


def _hold_together(before, after, mending) -> None:
    """Refuse fixes that cut lines off: the lines of one group *before* them,
    the group of each line of the network, must all be in one group *after*,
    that of each line they leave. By a check's groups they leave no more parts,
    and by those of the lines that are joined (``network_check.joined``) they
    take no two apart that only cross or come near each other then."""
    import numpy as np

    lengths, stays = np.bincount(after, weights=mending.network.lengths), {}
    came_from = [before[line.of] for line in mending.lines]
    for part, now in zip(came_from, after):
        stays[part] = max(stays.get(part, now), now, key=lambda group: lengths[group])
    cut_off = [line.id for line, part, now in zip(mending.lines, came_from, after) if stays[part] != now]
    if cut_off:
        raise _refused(422, "cuts-off", "the fixes would cut lines off", lines=cut_off[:CUT_OFF_NAMED], count=len(cut_off))


def _hold_to_the_most(layers: MapLayers, lines: _Lines, network, mending, earlier) -> None:
    """Refuse removals past the most one agent makes in a network
    (:data:`MOST_REMOVED`, :data:`MOST_LINES_REMOVED`): those of *mending*,
    with those of its *earlier* edits, over the network as it is without
    them."""
    count, metres, whole = mending.gone, mending.gone_metres, float(network.lengths.sum())
    if count and earlier:
        edits = [edit for edit in layers.settings["edits"] if not any(edit is one for one in earlier)]
        table, _skipped = layers.edited_by({**layers.settings, "edits": edits}, lines.layer.held)
        without = network.with_lines(_lines_in(table)[1], None)
        now, whole = whole, float(without.lengths.sum())
        count, metres = count + max(0, len(without) - len(network)), metres + max(0.0, whole - now)
    if count > MOST_LINES_REMOVED and metres > MOST_REMOVED * whole:
        raise _refused(422, "removes-too-much", "the fixes would remove too much of the network",
                       percent=math.ceil(100 * metres / whole), most=round(100 * MOST_REMOVED),
                       lines=count, mostLines=MOST_LINES_REMOVED)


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

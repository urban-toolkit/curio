"""The layers an Autark map draws from one node's stored input, and the layer of lines a call names among them.

The input is a Map Editor's, with the edits its code holds now, as the map it
feeds draws them before any run (``drawnInput`` in
``utils/editFeatures/mapEditsPreview.ts``), or the map's own, for a map no Map
Editor feeds: :class:`MapLayers` reads it as a tab does. :func:`layer_of_lines`
picks the layer of lines a call means (:func:`_asked_layer`), its lines
(:func:`_lines_in`) and the column that names each (:func:`_key_of`). The read
``map.network`` (``reads/networks.py``) works on them, and so does a package's
tool that takes ``lines`` (``util/tool_calls.py``).

It runs no node code, and what the edits say as they apply, ids among it, is
counted and never printed. A refusal's words here are for a log: the backend
words each for the agent by its code (``application/networks.py``).
"""
from __future__ import annotations

import math
from collections import Counter
from typing import NamedTuple, Optional

#: The largest layer of lines a call works on.
MOST_LINES = 10_000
MOST_CORNERS = 185_000
#: The most characters an id holds, as an agent's selection keeps one
#: (``shared_selections.MAX_VALUE_CHARS``).
MAX_ID_CHARS = 256
#: The share of the lines that may share an id with another.
MOST_SHARED = 0.05
#: How many columns that would do as the key a refusal names.
COLUMNS_NAMED = 12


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
    #: The names it came with, where they say another of the map's circles
    #: (:func:`_by_their_circles`).
    came: tuple = ()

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


def _brought(value, one_table, several=False) -> list:
    """The layers the input *value* brings a map, as a tab reads them
    (``framesFromPayload`` in ``utils/grammarInput.ts``) and a Map Editor's run
    does (``feature_edits._layers_of``): *one_table* says it is stored as one
    table, which a tab gives no name of its own. What the map gives no place is
    left out, and counts in the places of the others. The layers an input of
    those a view gathered brings have that input's place
    (``feature_edits.by_its_inputs``), or, where the map has *several*
    circles, all the view brings its circle's, a table without shapes among them."""
    import pandas as pd

    from utk_curio.sandbox.util import codec, feature_edits, input_layers, stored_inputs

    if one_table:
        if not isinstance(value, pd.DataFrame):
            return []
        return [_Drawn(None, input_layers._workspace_of(value), None, value, note=codec.map_editor_note(vars(value)))]
    if feature_edits.by_its_inputs(value) or several and stored_inputs.was_gathered(value):
        return [
            _Drawn(layer.shown, layer.workspace, layer.fc, layer.frame, own=layer.own, note=layer.note).on_circle(place)
            for place, layers in feature_edits.layers_by_place(value).items() for layer in layers if layer.placed
        ]
    try:
        layers, _single_table = feature_edits._layers_of(value)
    except ValueError:
        return []  # it holds no layer
    return [
        # The layer records an Autark data node hands on are all of its one input, but for a pool's tab.
        _Drawn(layer.shown, layer.workspace, layer.fc, layer.frame, index,
               0 if input_layers._is_record(layer.item) and layer.way is None else index, len(layers) > 1,
               own=layer.own, note=layer.note)
        for index, layer in enumerate(layers) if layer.placed
    ]


class MapLayers:
    """The layers a map draws from the input *value*, by the tables a tab
    reads them by, as *options* says: ``slots`` and ``dataType``, how the value
    splits over the node's circles (``input_names.split_inputs``);
    ``oneTable``, for each of those circles, whether its input is stored as
    one table; ``editor``, the ``settings`` a Map Editor's code holds and the
    ``circles`` it reads, for its input, with the ``place`` of the map's circle
    it feeds, whether the map has ``several`` and how many (``among``); and
    ``layers``, those of the map's document (:meth:`table_of`), None for a Map
    Editor no map shows."""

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
                for layer in _brought(inputs.get(input_names.input_name(slot)), bool(one_table.get(slot)), len(slots) > 1):
                    layers.append(layer.on_circle(place if len(slots) > 1 else None))
        self._documents = options.get("layers")
        among = int(options.get("among") or 1) if options.get("editor") else len(slots)
        self._tables, self._own = _by_table(_by_their_circles(layers, among))

    def _edited(self, inputs, one_table, editor) -> list:
        """The layers a Map Editor hands on once its edits are applied, by the
        node's own function (:meth:`run`), *one_table* saying of each of its
        circles whether its input is stored as one table."""
        from utk_curio.sandbox.util import feature_edits, input_names

        self.settings = editor.get("settings") or {}
        edits, keys = self.settings.get("edits") or [], self.settings.get("keys") or {}
        count = max(1, int(editor.get("circles") or 1))
        self._circles = [inputs.get(input_names.input_name(circle)) for circle in range(count)]
        self._by_input = count > 1 or feature_edits.by_its_inputs(self._circles[0])
        first_is_one = count == 1 and bool(one_table.get(0))
        if not self._by_input and not edits and not self.settings.get("newLayers"):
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
                # A node that reads several inputs names each layer as its own map does, one place after the other.
                name, index = layer.shown or layer.place, len(drawn) if self._by_input else at
                one = _Drawn(name if self._by_input else layer.shown, layer.workspace, layer.fc, layer.frame, index, index,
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
                crs=settings.get("crs"), by_input=self._by_input, say=lambda _line, skipped=False: said.append(skipped),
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


def _by_their_circles(layers, circles: int) -> list:
    """*layers*, those of a map of *circles* wired circles, with each number left
    to its circle (``byTheirCircles`` in ``utils/autkInput.ts``): one that came
    called by another circle's goes by its own one's, as a layer with no name
    does, or, among several of its circle, by both
    (``input_names.name_on_circle``)."""
    from utk_curio.sandbox.util import feature_edits, input_names

    called = [layer.name and circles > 1 and input_names.name_on_circle(layer.name, layer.circle, circles) for layer in layers]
    alone = [feature_edits.all_it_brings([other for other in layers if other.circle == layer.circle]) is layer for layer in layers]
    for layer, name, is_alone in zip(layers, called, alone):
        if name and name != layer.name:
            layer.came = (name, layer.name) if is_alone else (layer.name,)
            layer.name = None if is_alone else name
    return layers


def _by_table(layers):
    """``(tables, own)``: the layers a map reads by ``(workspace, table)``, and
    each with its first name, in order. A layer is a table of its own name,
    else of the input it came on, ``input_<k>``, then ``input_<k>_<n>``; one
    whose name an earlier layer took is none. ``input_<k>`` also names the one
    named layer an input brings (``autkSourcesFrom`` in ``utils/autkInput.ts``),
    and a table answers to the name a Map Editor's map shows it by, then to the
    one it gives itself, when no other the map draws has it, and last to those
    it came with (:func:`_by_their_circles`), when no other has them."""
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
    for layer in layers:
        for name in layer.came:
            tables.setdefault((layer.workspace, name), layer)
    return tables, own


# ── the layer of lines a call names ───────────────────────────────────────────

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


def _lines_in(table) -> tuple:
    """``(kept, shapes)``: which rows of *table* are lines with a length, and
    their shapes."""
    import numpy as np

    shapes = np.asarray(table.geometry.to_numpy(), dtype=object)
    kept = _with_a_length(shapes)
    return kept, shapes[kept]


class LayerOfLines(NamedTuple):
    """The layer of lines a call is of: the *layer* a tab reads by the name
    *name* and whose document *selects* by a field, as a *table*; which of its
    rows are its lines (*kept*), their *shapes* in the coordinate system *crs*,
    and their *ids* in the column *key*."""

    name: str
    selects: Optional[str]
    layer: _Drawn
    table: object
    kept: object
    shapes: object
    crs: str
    key: str
    ids: list


def layer_of_lines(layers: MapLayers, wanted, key, most_lines=MOST_LINES, most_corners=MOST_CORNERS) -> LayerOfLines:
    """The layer of lines a call means by the name *wanted* and tells apart by
    the column *key*, each None when the call leaves it out, of at most so many
    lines and corners (:class:`LayerOfLines`)."""
    import shapely

    name, _title, selects, layer, _names = _asked_layer(layers.shown(), wanted)
    table, crs = _placed(layer)
    kept, shapes = _lines_in(table)
    corners = int(shapely.get_num_coordinates(shapes).sum())
    if len(shapes) == 0:
        raise _refused(422, "no-lines", "the layer holds no line with a length")
    if len(shapes) > most_lines or corners > most_corners:
        raise _refused(422, "too-large", "the network is larger than a check takes",
                       lines=len(shapes), corners=corners, mostLines=most_lines, mostCorners=most_corners)
    key, ids = _key_of(table, kept, key, (layer.key, selects))
    return LayerOfLines(name, selects, layer, table, kept, shapes, crs, key, ids)


def answered_as(name, layer: _Drawn) -> dict:
    """What an answer names the *layer* a tab reads by *name* by: that name,
    and its ``workspace`` when it is of one, since a map may draw a layer of
    that name of each of several."""
    return {"layer": name, **({"workspace": layer.workspace} if layer.workspace else {})}


class PlacesById:
    """Where the lines of each of *ids* are among them, as an agent's call
    names a line: by its very id, compared as the edits of a Map Editor compare
    one (``feature_edits._id_key``), or by the id's text when none has it."""

    def __init__(self, ids):
        from utk_curio.sandbox.util import js_values
        from utk_curio.sandbox.util.feature_edits import _id_key

        self._places: dict = {}
        for place, one in enumerate(ids):
            for name in (_id_key(one), ("text", js_values.string(one))):
                self._places.setdefault(name, []).append(place)

    def of(self, wanted) -> list:
        """The places of the lines the id *wanted* names, none for no line's."""
        from utk_curio.sandbox.util import js_values
        from utk_curio.sandbox.util.feature_edits import _id_key

        return self._places.get(_id_key(wanted)) or self._places.get(("text", js_values.string(wanted))) or []

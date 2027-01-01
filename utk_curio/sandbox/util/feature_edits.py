"""The Map Editor node's step (#662; its type is still
``curio.builtin/edit-features``).

The node keeps a log of edits, each made on features picked on the map it
feeds or by a condition, and writes its code from that log: one call of
``curio_edit_features`` with the node's input, the edits in the order they
were made, the column that identifies a feature (``key``) and, for an input
that carries several layers, the layer they apply to. The output is a new
artifact; the input is never changed.

An edit is a dict with an ``op``, the features it applies to and, for the ops
that write, a ``column`` and a ``value``:

- ``remove`` drops the features;
- ``restore`` puts them back as the input has them, undoing the edits before
  it;
- ``set`` writes ``value`` into ``column``;
- ``scale`` multiplies the number in ``column`` by ``value``, and ``offset``
  adds ``value`` to it. A number written as text (``"30"``), as a table read
  from a file may hold one, is read as that number and written back as text
  (``"45"``); a feature whose ``column`` holds no number, or text that writes
  none (``"30 m"``), is left as it is. An Autark node hands on OpenStreetMap's
  numeric tags as numbers;
- ``expr`` writes into ``column`` what the expression ``value`` makes of the
  feature, such as ``levels * 3.2`` (``edit_expr``);
- ``add`` adds a feature drawn on the map: its ``geometry`` (GeoJSON, in the
  coordinates of the layer it was drawn on, which its own ``crs`` names, else
  the node's ``crs``; it is moved into its layer's where that is in another
  system now), its ``values`` and its ``id``, written into the ``key`` column;
  it names no features;
- ``geometry`` gives the features it names a new ``geometry``, a shape redrawn
  on the map, in its own ``crs`` as an add's is;
- ``add_column`` adds ``column`` to every feature with ``value`` as its value,
  leaving a feature that already holds one as it is; it names no features.

In a table, a level of the row labels that has a name, as ``street`` after
``dissolve(by="street")``, is a column to every edit and to ``key``, as the node
shows it (``codec.named_levels_as_columns``), and the rows' labels again at the
end (``_with_added_labels``). A value of another kind than the labels is left
out, which a line says. An added row is labelled as the others are; a whole number
its ``add`` brings gives way to the next when another row has it. A table
handed on as one layer of several, which has no row labels, keeps them as
properties.

In a table, what an ``add``, a ``set`` or an ``add_column`` writes into a
column of dates, times, periods or durations is read as that column holds it,
from what the node shows of one: its text, a duration's count of the column's
unit, and ``"NaT"`` for a missing one. A text that reads as none is written as
it is, and a fraction of a duration's unit is cut, which a line says.

An ``add`` or a ``geometry`` that would give a feature an area autk-db refuses,
and with it the whole layer, is skipped and reported, and the run goes on: a
ring whose sides cross or touch, a ring with no area, a hole that crosses or
leaves its outline, or two parts that overlap (``area_check``), as the node's
map tools refuse such a gesture. A feature whose own shape has such a problem
already still takes a redraw, as the tools let it.

An edit may name the ``layer`` it applies to; one that names none applies to
*layer*. *keys* names the column that identifies the features of each layer,
for the layers whose column is not *key*. *new_layers* are layers the node
makes, each ``{"name", "geometry", "properties"}``: ``geometry`` is ``Point``,
``LineString`` or ``Polygon``, and ``properties`` the ones its features carry
(``{"name", "type", "required", "choices", "default"}``). A new layer starts
empty, its features the ``add`` edits that name it, identified by ``id``; it is
handed on after the input's layers.

The features are those whose ``key`` is one of ``ids`` or, in place of
``ids``, those the expression ``where`` holds for, read as the edits before
have left them (``height > 100 and levels >= 30``); a restore reads them as
the input has them. An edit with ``"enabled": False`` stays in the log and is
skipped; ``label`` names an edit for people and changes nothing.

Features are matched by the value of ``key``, never by their position. Every
feature that holds an id is edited: Autark's buildings repeat ``building_id``
on every part of a building, so an edit by ``building_id`` edits the whole
building. The node's map tools change one part at a time: their edit names
the part by ``where``, its ``building_id`` and its own ``osm_id``
(``building_id == 29623484 and osm_id == 236608503``). An id no feature holds
is reported, and the run goes on. With no edits, the input is handed on as it
came.

What the input may be, and what the step hands on:

- the layers an Autark node hands on (its ``outputs`` envelope of
  ``{dataType, data, layerName, layerType}`` layers, one such layer, or the
  ``[{name, type, geojson}]`` records its data section loads), or GeoJSON: the
  features are edited as GeoJSON, every other feature, property and layer is
  handed on as it came, and the result is the envelope
  ``persistLayersToBackend`` stores for an Autark node
  (``adapters/node/autkLayerMaterialize.ts``);
- a table (a DataFrame or a GeoDataFrame): the edited table;
- several tables: the same envelope, one layer per table, named by its
  ``metadata``, as the Autark node that handed it on names it or as the table
  names itself. A map shows no name a table gives itself: an edit may call
  such a table by its place too, as the map does (``input_<k>``), and is then
  handed on without that name, so the map the node feeds reads it as before;
- a dict of tables, which may hold rasters and values too: a dict, each item
  under its key and the new layers after them;
- a raster by its file (a rasterio dataset), alone or in a list or a tuple
  with the layers, or a value in one of those: a dict too when the map shows a
  name of each item, else a list, every item in its place and the new layers
  after them as records (a tuple stays one with no new layer);
- with ``by_input``, the node's inputs, one per circle (``[input_0, input_1,
  ...]``), each any of the above, or what a view gathered there, whose layers
  all count on that circle: a layer with no name of its own is named
  after its circle, ``input_<k>``, then ``input_<k>_<n>`` for the n-th more of
  that name, as an Autark map names the layers it reads. The result is
  the envelope, every layer under its name, edited or not, so the map
  the node feeds reads each layer by the name its document and the log use;
  or a dict by those names with a raster by its file or a value among them;
- the inputs a view or a Data Pool gathered on the node's one circle: as
  several tables, until one of them brings its layers in a tuple, a list or a
  dict. An edit then calls a layer as the map below the view does, after its
  input (:func:`by_its_inputs`), or as the one below the pool does, by its tab
  (``pool_tabs``), and the inputs go on in the shape they came, a tuple in
  their list as a tuple, with the edits made in it.

No edit changes a raster or a value: each is handed on as it came.
"""
from __future__ import annotations

import itertools
import math
import re
from typing import NamedTuple

from utk_curio.sandbox.util import area_check, edit_expr, input_layers, js_values, pool_tabs, rasters, stored_inputs

REMOVE = "remove"
SET = "set"
RESTORE = "restore"
SCALE = "scale"
OFFSET = "offset"
EXPR = "expr"
ADD = "add"
GEOMETRY = "geometry"
ADD_COLUMN = "add_column"
#: In the order of ``EDIT_OPS`` in ``utils/editFeatures/editFeatures.ts``.
OPS =(REMOVE, SET, RESTORE, SCALE, OFFSET, EXPR, ADD, GEOMETRY, ADD_COLUMN)
#: The ops that write a column.
WRITES = (SET, SCALE, OFFSET, EXPR)
#: The ops that name no features: they add one, or a column to all of them.
UNNAMED = (ADD, ADD_COLUMN)
#: The geometry a new layer's features take, and the Autark layer type it is drawn as.
NEW_LAYER_TYPES = {"Point": "points", "LineString": "polylines", "Polygon": "polygons"}
#: The column that identifies a new layer's features.
NEW_LAYER_KEY = "id"
_GEOMETRY_TYPES = ("Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon")

#: Columns a view adds to its own rows, which identify nothing upstream. A row's
#: position is not an id either: it changes when rows are removed upstream.
#: Kept in sync with ``VIEW_COLUMNS`` in ``utils/references/selectionTags.ts``.
_VIEW_COLUMNS = frozenset({"__row_index__", "__input__", "_vgsid_", "interacted", "linked"})

_NAME = "Map Editor"
#: What the node's map calls an unnamed layer: input_<circle>, then
#: input_<circle>_<n> for the n-th more on that circle.
_INPUT_PLACE = re.compile(r"input_(\d+)(?:_(\d+))?")
#: What an edit calls a layer of an input whose connection was deleted, as the
#: canvas writes it (``editsWithoutInputs`` in ``utils/editFeatures/editFeatures.ts``).
_INPUT_GONE = "input_?"


class _Layer:
    """One layer of the input: its name and type, its GeoJSON or its table, and
    the workspace it is in when an Autark node handed it on from another than
    autk-db's default one. Or a raster or a value beside the layers, which no
    edit changes."""

    #: What came, and whether no Autark envelope can hold it: a raster by its
    #: file, or a value.
    item, loose = None, False
    #: Where it is among the inputs gathered on the node's one circle, None for
    #: a layer of any other input (``pool_tabs.at``).
    way = None
    #: Whether the map the node feeds gives it a place and a name, and whether
    #: that map draws it as a table (``_call_by_place``).
    placed, drawn = True, False

    def __init__(self, name=None, layer_type=None, fc=None, frame=None, envelope=None, workspace=None):
        self.name = name
        #: The name a map shows it by, and one its table gives itself, which no
        #: map shows (``_layer_of_frame``).
        self.shown, self.own = name, None
        self.layer_type = layer_type
        self.fc = fc
        self.frame = frame
        #: The envelope it came in, handed on as it is when it is not edited.
        self.envelope = envelope
        # None for autk-db's default workspace, `autk`, named or not.
        self.workspace = workspace if isinstance(workspace, str) and workspace and workspace != "autk" else None
        #: What the map the node feeds calls it when it shows no name of it, and
        #: the input it is the only layer of (``_call_by_place``).
        self.place = self.alone_on = None
        #: Its place among all that its circle brings (``_layers_by_input``).
        self.turn = None

    @property
    def names(self) -> tuple:
        """What an edit may call it, first as the map the node feeds does."""
        return self.shown or self.place, self.alone_on, self.own

    @property
    def note(self) -> dict:
        """What a Map Editor before the node says of it, or the node of a new
        layer (``codec.MAP_EDITOR``)."""
        from utk_curio.sandbox.util.codec import map_editor_note

        return map_editor_note((self.fc or {}).get("metadata") if self.frame is None else vars(self.frame))

    @property
    def label(self) -> str:
        name = self.name or (None if self.alone_on else self.place)
        return f"layer {name}" if name else "the input"


def _is_frame(value) -> bool:
    import pandas as pd

    return isinstance(value, pd.DataFrame)


def _fc_of(value):
    """The FeatureCollection *value* is, else None. One of a layer an Autark
    node's load found empty has no list of features."""
    if not isinstance(value, dict) or value.get("type") != "FeatureCollection":
        return None
    if value.get("features") is None:
        return {**value, "features": []}
    return value if isinstance(value["features"], list) else None


def _sort_of(item, within=None):
    """What a map reads *item* as, *within* a ``list`` or a ``tuple``, or the
    whole input: a ``table``; a ``raster`` by its file; but in a tuple, an
    Autark node's ``envelope``, or ``geojson``, an Autark node's record of it
    or by itself. None for a value, which a map passes by."""
    if _is_frame(item):
        return "table"
    if not isinstance(item, dict):
        return "raster" if rasters.is_dataset(item) else None
    if within is tuple:
        return None
    return "envelope" if item.get("dataType") else "geojson" if _fc_of(item.get("geojson")) or _fc_of(item) else None


def _frame_name(frame):
    meta = getattr(frame, "metadata", None)
    if isinstance(meta, dict):
        return meta.get("name"), meta.get("layerType")
    return None, None


def _frame_workspace(frame):
    """The workspace a frame's ``metadata`` names, or None."""
    meta = getattr(frame, "metadata", None)
    return meta.get("workspace") if isinstance(meta, dict) else None


def _layer_of_frame(frame):
    """A table as a layer, under the name in its ``metadata``: that of the
    layer an Autark node handed on, or one the table gives itself."""
    name, layer_type = _frame_name(frame)
    layer = _Layer(name=name, layer_type=layer_type, frame=frame, workspace=_frame_workspace(frame))
    layer.shown = stored_inputs.shown_name(frame)
    layer.own = None if name == layer.shown else name
    return layer


def _layer_of_envelope(item):
    """The layer an Autark envelope holds, with nothing to edit in one that
    holds no GeoJSON: a raster, rows, or the name of another output."""
    held = item if isinstance(item, dict) else {}
    kind, name = held.get("dataType"), held.get("layerName")
    layer = _Layer(name=name if isinstance(name, str) and name else None, layer_type=held.get("layerType"),
                   fc=_fc_of(held.get("data")) if kind == "geodataframe" else None, envelope=item,
                   workspace=held.get("workspace"))
    layer.item, layer.placed = item, kind in ("geodataframe", "dataframe", "raster") and "data" in held
    return layer


def _layer_of(item, within=None):
    """An *item* of the input as a layer, *within* a ``list`` or a ``tuple``,
    or the whole input. In a list a map gives a table without shapes no place,
    but one a wrapper held, and it reads no name of a record or of GeoJSON that
    is the whole input."""
    from utk_curio.sandbox.util.codec import is_geospatial_frame

    sort = _sort_of(item, within)
    if sort == "table":
        layer = _layer_of_frame(item)
        layer.placed = within is not list or is_geospatial_frame(item) or stored_inputs.of_a_wrapper(item)
    elif sort == "envelope":
        layer = _layer_of_envelope(item)
    elif sort == "geojson":
        held = _fc_of(item.get("geojson"))
        layer = _Layer(name=(within and item.get("name")) or None, layer_type=item.get("type") if held else None,
                       fc=held or _fc_of(item), workspace=item.get("workspace") if held else None)
    else:
        layer = _Layer(name=stored_inputs.shown_name(item), workspace=_frame_workspace(item))
        layer.loose, layer.placed = True, sort == "raster"
    layer.item = item
    return layer


def _layers_of(value):
    """``(layers, single_table)``: what *value* holds, in the order a map
    counts it, and whether it is one table, which is handed on as a table. A
    dict of frames holds each under its key, whatever a table calls itself. A
    Data Pool's tabs are the layers of its inputs, each as it came in them, one
    with no rows too."""
    if isinstance(value, stored_inputs.PoolTabs):
        return [_layer_at(value.came, way) for way in value.places], False
    if _is_frame(value):
        return [_layer_of_frame(value)], True
    if isinstance(value, dict) and value.get("dataType") == "outputs" and isinstance(value.get("data"), list):
        return [_layer_of_envelope(item) for item in value["data"]], False
    if input_layers._keyed_layers(value) is not None:
        keys = rasters.page_order(value)
        layers = [_layer_of(value[key], tuple) for key in keys]
        for key, layer in zip(keys, layers):
            layer.name, layer.shown, layer.own = str(key), str(key), None
        return layers, False
    items, within = [value], None
    if isinstance(value, (list, tuple)):
        # In a tuple a map reads tables and rasters alone. One of an Autark node's layers is taken as their list.
        listed = isinstance(value, list) or all(isinstance(item, dict) for item in value)
        items, within = value, list if listed else tuple
    if any(_sort_of(item, within) for item in items):
        return [_layer_of(item, within) for item in items], False
    if value is None:
        raise ValueError(
            f"{_NAME} has no input. Run the node that feeds it, and check that its code returns its result."
        )
    raise ValueError(
        f"{_NAME} edits a layer or a table, and its input is a {type(value).__name__}. "
        "Connect a node that hands on layers or a table."
    )


def _layer_at(came, way) -> _Layer:
    """The tab a Data Pool makes of what its inputs *came* hold at *way*, as a
    layer: a dict's under its key. Each has a place on the map but a value."""
    item, within = pool_tabs.at(came, way), pool_tabs.at(came, way[:-1])
    keyed = isinstance(within, dict) and not stored_inputs.is_outputs_wrapper(within)
    layer = _layer_of(item, tuple if keyed or isinstance(within, tuple) else list)
    layer.way, layer.placed = way, layer.placed or not layer.loose
    if keyed:
        layer.name, layer.shown, layer.own = str(way[-1]), str(way[-1]), None
    return layer


def _layers_in(item) -> list:
    """The layers *item*, an input a view gathered, brings; none for a value."""
    try:
        return _layers_on(item)
    except ValueError:
        return []


def by_its_inputs(value) -> bool:
    """Whether a map counts the layers of *value* by the inputs it holds, as it
    counts those of its circles: what a view gathered
    (``stored_inputs.was_gathered``), once one of its inputs brings its layers
    in a tuple, a list or a dict, which the map all calls after that input's
    place (``readGrammarInput`` in ``utils/grammarInput.ts``). Where the view
    feeds one circle of several, the map calls them all after that circle
    (:func:`_layers_on`)."""
    return stored_inputs.was_gathered(value) and any(_sort_of(item, list) is None and _layers_in(item) for item in value)


def layers_by_place(values) -> dict:
    """The layers each of the inputs a view gathered, *values*, brings, by its
    place among them, a value as the one it is."""
    by_place = {}
    for place, value in enumerate(values):
        if value is None:
            continue
        layers, held = _layers_in(value), pool_tabs.held_in(value)
        if isinstance(value, stored_inputs.PoolTabs):
            ways = value.places
        elif stored_inputs.was_gathered(value):
            ways = [layer.way for layer in layers]
        else:
            ways = [(key,) for key, _item in held] if layers and held is not None else [()]
        by_place[place] = layers or [_layer_of(value, list)]
        for layer, way in zip(by_place[place], ways):
            layer.way = (place, *way)
    return by_place


def _layers_on(value) -> list:
    """The layers *value* brings one of several circles, or one input of a view:
    of what a view gathered there, those of each of its inputs, one after another."""
    if stored_inputs.was_gathered(value):
        return list(itertools.chain(*layers_by_place(value).values()))
    return _layers_of(value)[0]


def _layers_by_input(values):
    """The layers of the node's inputs, one value per circle, each layer with
    no name of its own named after its circle (see the module's docstring)."""
    if not isinstance(values, (list, tuple)) or all(value is None for value in values):
        raise ValueError(
            f"{_NAME} has no input. Run the nodes that feed it, and check that their code returns their result."
        )
    if stored_inputs.was_gathered(values):
        inputs = layers_by_place(values)
    else:
        inputs = {circle: _layers_on(value) for circle, value in enumerate(values) if value is not None}
    layers = list(itertools.chain(*inputs.values()))
    alike = all(_alike(value) for value in values if value is not None)
    if alike:
        _call_by_place(inputs, by_input=True, every=True)
        for layer in layers:
            layer.turn = layer.place
            layer.name = layer.name or layer.place
    _call_by_place(inputs, by_input=True)
    if not alike:
        layers.sort(key=lambda layer: not layer.placed)
        for layer in layers:
            layer.name = layer.names[0]
    return layers


def _alike(value) -> bool:
    """Whether *value* holds tables alone, or an Autark node's layers alone,
    which are always handed on each under the name it gives itself, else its
    place among all of them."""
    items = value if isinstance(value, (list, tuple)) else [value]
    sorts = {_sort_of(item) for item in items}
    return sorts == {"table"} or sorts <= {"envelope", "geojson"}


def _call_by_place(inputs, by_input=False, every=False) -> None:
    """Lets an edit call the layers of *inputs*, those each circle brings, as
    the map the node feeds does (``autkSourcesFrom``): one it shows no name of
    by its place, ``input_<k>`` for the k-th of the one input or *by_input*
    for any of circle k, then ``_1``, ``_2`` after a name an earlier one has;
    and the only layer of an input by that input's name too. What the map gives
    no place is called after the others, or with *every* in its turn. Says of
    each whether the map draws it."""
    taken = set()
    for circle, layers in inputs.items():
        counted = sorted(enumerate(layers), key=lambda one: not (every or one[1].placed))
        for k, layer in counted:
            if not layer.shown:
                first = f"input_{circle if by_input else k}"
                places = itertools.chain([first], (f"{first}_{n}" for n in itertools.count(1)))
                layer.place = next(place for place in places if (layer.workspace, place) not in taken)
            called = (layer.workspace, layer.names[0])
            layer.drawn = layer.placed and called not in taken and _has_shapes(layer)
            if every or layer.placed or not layer.shown:
                taken.add(called)
        only = all_it_brings([layer for layer in layers if layer.placed] or layers)
        if only and (only.shown or len(layers) == 1):
            only.alone_on = f"input_{circle}"


def all_it_brings(layers):
    """The one of *layers*, those an input brings, that is all it brings: the
    only one, or the only one but for those a Map Editor drew there
    (``isAllItsInputBrings`` in ``utils/autkInput.ts``). None when it brings
    more."""
    came = layers if len(layers) == 1 else [layer for layer in layers if not layer.note.get("made")]
    return came[0] if len(came) == 1 else None


def _has_shapes(layer: _Layer) -> bool:
    """Whether a map draws *layer* as a table (``featuresOf`` in
    ``utils/autkInput.ts``): GeoJSON or a geo table with no rows or with a
    shape, or a table whose first row holds shapes in one column."""
    from utk_curio.sandbox.util.codec import is_geospatial_frame

    if layer.fc is not None:
        features = layer.fc["features"]
        return not features or any(isinstance(one, dict) and one.get("geometry") is not None for one in features)
    if layer.frame is None:
        return False
    if is_geospatial_frame(layer.frame):
        shapes = getattr(layer.frame, "geometry", ())
        return not len(shapes) or any(not getattr(shape, "is_empty", True) for shape in shapes)
    cells = layer.frame.iloc[:1].to_numpy().ravel().tolist()
    return 1 == sum(
        _is_geometry(cell.get("geometry") if isinstance(cell, dict) and cell.get("type") == "Feature" else cell)
        for cell in cells
    )


def _editable(layer: _Layer) -> bool:
    return layer.fc is not None or layer.frame is not None


def _has_rows(layer: _Layer) -> bool:
    return len(layer.frame if layer.fc is None else layer.fc["features"]) > 0


def _pick_layer(layers, layer_name):
    """The layer the edits apply to: of those called *layer_name*, the first
    the node's map draws, else the first; or the only one there is. A name the
    map has for none is read as the one the node hands a layer on under, then
    as its place among all that its circle brings."""
    editable = [layer for layer in layers if _editable(layer)]
    drawn = [layer for layer in editable if layer.drawn]
    named = [layer.names[0] for layer in editable if layer.shown or layer.own]
    if layer_name not in (None, ""):
        first = [*drawn, *editable]
        for names in zip(*((layer.placed and layer.names[0], *layer.names[1:], layer.name, layer.turn) for layer in first)):
            if layer_name in names:
                return first[names.index(layer_name)]
        if layer_name == _INPUT_GONE:
            raise ValueError(
                f"{_NAME}: {layer_name}: the edge for this input was deleted. "
                "Delete the edits on it, or switch them off."
            )
        place = _INPUT_PLACE.fullmatch(layer_name)
        if (len(editable) == 1 and not editable[0].name and not place
                and not any(layer_name in layer.names for layer in layers)):
            # One layer that lost its name on the way (a table saved without
            # it): the one the node's map showed. A layer named after its
            # input had none to lose: its input is not there.
            return editable[0]
        # An unnamed layer, such as a table an Autark map hands on as its
        # input gave it: the node's map calls it by its place, input_<k>
        # for the k-th, or input_0_<n> for the n-th more of one input
        # (``autkSourcesFrom``).
        if place:
            index = int(place.group(2)) if place.group(2) is not None else int(place.group(1))
            if index < len(layers) and _editable(layers[index]) and not layers[index].name:
                return layers[index]
        listed = ", ".join(named) if named else "none with a name"
        raise ValueError(f"{_NAME}: the input has no layer {layer_name}. Its layers are {listed}.")
    only = drawn if len(drawn) == 1 else editable
    if len(only) == 1:
        return only[0]
    if not editable:
        raise ValueError(f"{_NAME}: the input carries no layer it can edit.")
    if len(named) < len(editable):
        raise ValueError(
            f"{_NAME}: the input carries {len(editable)} layers, and not all of them have a name. "
            "Connect the node that loads them, or a node that hands on one layer."
        )
    raise ValueError(
        f"{_NAME}: the input carries {len(editable)} layers ({', '.join(named)}). "
        "Pick the one to edit in the node's Layer menu."
    )


def _id_key(value):
    """What an id is compared as: a number by its value (12 and 12.0 are one
    id), a text as it is. None for a missing value."""
    try:
        import numpy as np

        if isinstance(value, np.generic):
            value = value.item()
    except ImportError:  # pragma: no cover  (numpy ships with the sandbox)
        pass
    if value is None:
        return None
    if isinstance(value, bool):
        return ("b", value)
    if isinstance(value, int):
        return ("n", value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return ("n", int(value)) if value.is_integer() else ("n", value)
    if isinstance(value, str):
        return ("s", value)
    return ("s", str(value))


def _shown(ids) -> str:
    return ", ".join(str(i) for i in ids)


def _is_geometry(value) -> bool:
    return isinstance(value, dict) and value.get("type") in _GEOMETRY_TYPES and isinstance(value.get("coordinates"), list)


def _added_feature(edit, key):
    """The feature an ``add`` edit makes: its geometry, its values, its id in *key*."""
    properties = {k: v for k, v in (edit.get("values") or {}).items() if k != key}
    properties[key] = edit["id"]
    return {"type": "Feature", "geometry": edit["geometry"], "properties": properties}


def _checked_edits(edits, key):
    if key in (None, ""):
        raise ValueError(
            f"{_NAME} names no column that identifies a feature. Pick one in the node, such as osm_id or building_id."
        )
    if key in _VIEW_COLUMNS:
        raise ValueError(
            f"{_NAME}: {key} is a row's place in a view, which changes when rows change. "
            "Pick a column that identifies a feature, such as osm_id or building_id."
        )
    checked = []
    for position, edit in enumerate(edits or []):
        if not isinstance(edit, dict) or edit.get("op") not in OPS:
            raise ValueError(
                f"{_NAME}: edit {position} is not a remove, set, restore, scale, offset, expr, add, "
                "geometry or add_column. "
                "The node writes its code from its edit log; edit the log in the node."
            )
        if edit.get("enabled") is False:
            continue
        op = edit["op"]
        if op in (ADD, GEOMETRY) and not _is_geometry(edit.get("geometry")):
            raise ValueError(
                f"{_NAME}: edit {position} {'adds a feature' if op == ADD else 'redraws features'} "
                "with no geometry it can read (GeoJSON: a type and its coordinates)."
            )
        if op == ADD:
            if _id_key(edit.get("id")) is None:
                raise ValueError(f"{_NAME}: edit {position} adds a feature with no id.")
            if edit.get("values") is not None and not isinstance(edit.get("values"), dict):
                raise ValueError(f"{_NAME}: edit {position} adds a feature whose values are not a column-to-value map.")
            checked.append(dict(edit))
            continue
        if op == ADD_COLUMN:
            if not isinstance(edit.get("column"), str) or not edit["column"]:
                raise ValueError(f"{_NAME}: edit {position} adds a column but names none.")
            checked.append(dict(edit))
            continue
        ids, where = edit.get("ids"), edit.get("where")
        by_ids = isinstance(ids, list) and len(ids) > 0
        by_where = isinstance(where, str) and where.strip() != ""
        if by_ids and by_where:
            raise ValueError(f"{_NAME}: edit {position} names its features both by ids and by a condition; it takes one.")
        if not (by_ids or by_where):
            raise ValueError(f"{_NAME}: edit {position} names no features: it needs their ids or a where condition.")
        if op in WRITES and (not isinstance(edit.get("column"), str) or not edit["column"]):
            raise ValueError(f"{_NAME}: edit {position} writes a value but names no column.")
        if op in (SCALE, OFFSET) and edit_expr.number(edit.get("value")) is None:
            verb = "scales" if op == SCALE else "offsets"
            raise ValueError(
                f"{_NAME}: edit {position} {verb} {edit['column']} by {edit.get('value')!r}, which is not a number."
            )
        if op == EXPR and not isinstance(edit.get("value"), str):
            raise ValueError(
                f"{_NAME}: edit {position} computes {edit['column']} from {edit.get('value')!r}, which is not an expression."
            )
        parsed = dict(edit)
        try:
            if by_where:
                parsed["_where"] = edit_expr.parse(where)
            if op == EXPR:
                parsed["_expr"] = edit_expr.parse(edit["value"])
        except edit_expr.ExprError as exc:
            what = f"the condition {where!r}" if by_where and "_where" not in parsed else f"the expression {edit['value']!r}"
            raise ValueError(f"{_NAME}: edit {position}: {what} is not one: {exc}.") from None
        checked.append(parsed)
    return checked


#: A number written as text ("30", "12.5"), as a table read from a file may
#: hold one: the expression language's own number, signed, with nothing around
#: it once trimmed. ``NUMBER_TEXT`` in ``applyEdits.ts`` is the same, and so is
#: the plain number an Autark node reads an OpenStreetMap tag's text as
#: (``withOsmNumbers`` in ``autkDataCompile.ts``).
_NUMBER_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _amount(value):
    """*value* as a scale or an offset reads it: a number, or a text that
    writes one; None for anything else. A text is trimmed of the spaces
    JavaScript's ``trim`` takes off, as the browser trims it."""
    if not isinstance(value, str):
        return edit_expr.number(value)
    text = js_values.trim(value)
    return edit_expr.number(float(text)) if _NUMBER_TEXT.fullmatch(text) else None


def _written(edit, properties):
    """``(True, value)``: what a writing *edit* puts into its column of a
    feature whose properties are *properties*, or ``(False, None)`` when it
    leaves the feature alone (a number edit on a column with no number). A
    scale or an offset of a number written as text writes its result back as
    text, as JavaScript writes the number, so the node's table and a run agree."""
    op = edit["op"]
    if op == SET:
        return True, edit.get("value")
    if op == EXPR:
        return True, edit_expr.evaluate(edit["_expr"], properties)
    current = properties.get(edit["column"])
    amount = _amount(current)
    if amount is None:
        return False, None
    by = edit_expr.number(edit["value"])
    value = edit_expr.result(amount * by if op == SCALE else amount + by)
    if isinstance(current, str) and value is not None:
        return True, js_values.number(value)
    return True, value


def _where_holds(edit, properties) -> bool:
    return edit_expr.truthy(edit_expr.evaluate(edit["_where"], properties))


#: The line ``_report_unknown`` prints for ids no feature has. An agent that
#: writes a Map Editor node's code is held to it: a run that prints one names
#: features the data does not hold.
UNKNOWN_IDS_LINE = re.compile(rf"{_NAME}: .+ has no feature with .+; the \w+ skips (?:it|them)\.")


def _say(line, skipped=False):
    """What the node's run says of its edits: *line*, in the run's output.
    *skipped* marks a line that says an edit was skipped, for a caller of
    ``edited_layers`` that hands it a say of its own."""
    print(line)


def _report_unknown(label, key, op, ids, known, say):
    unknown = [i for i in ids if _id_key(i) not in known]
    if unknown:
        noun = "feature" if len(unknown) == 1 else "features"
        say(f"{_NAME}: {label} has no feature with {key} {_shown(unknown)}; "
            f"the {op} skips {'it' if len(unknown) == 1 else 'them'}.", skipped=True)
        return len(unknown), noun
    return 0, None


#: What an edit's area would do to the features it names, each of which it
#: skips (the map tip's words in ``utils/editFeatures/areaCheck.ts``).
_WOULD = {
    area_check.CROSSES: "make the outline of {what} cross itself",
    area_check.FLAT: "leave the outline of {what} with no area",
    area_check.HOLE: "make a hole of {what} cross or leave its outline",
    area_check.OVERLAP: "make two parts of {what} overlap",
}

#: The line ``_report_refused`` prints for an add or a redraw whose area the
#: map cannot draw. An agent that writes a Map Editor node's code is held to it,
#: as to ``UNKNOWN_IDS_LINE``: a run that prints one skipped an edit.
REFUSED_AREA_LINE = re.compile(
    rf"{_NAME}: .+: the \w+ would .+, an area the map cannot draw; the \w+ skips (?:it|them)\."
)


def _report_refused(label, key, op, ids, problem, say):
    """Say that the *op* skips the features *ids* names, for the *problem* its
    area would bring them."""
    shown, seen = [], set()
    for value in ids:
        if _id_key(value) not in seen:
            seen.add(_id_key(value))
            shown.append(value)
    would = _WOULD[problem].format(what=f"{key} {_shown(shown)}")
    say(
        f"{_NAME}: {label}: the {op} would {would}, an area the map cannot draw; "
        f"the {op} skips {'it' if len(shown) == 1 else 'them'}.",
        skipped=True,
    )


def _properties(feature) -> dict:
    return (feature.get("properties") or {}) if isinstance(feature, dict) else {}


def _code_of(crs):
    """The code of *crs*, as an edit or the call names it (``EPSG:4326``, 4326,
    a pyproj CRS), or None when it has none."""
    if not isinstance(crs, str):
        crs = ((_geojson_crs(crs) or {}).get("properties") or {}).get("name")
    return input_layers.system_code(crs)


def _placed(fc, edits, crs):
    """*edits* of the layer *fc*, each shape in the system the map reads the
    layer in (``area_check.layer_format``; one with no features yet is read by
    the first shape it gets): a shape drawn in another (:func:`_drawn_in`) is
    moved there. A layer in a system with a name and no code takes its shapes
    as they are, since no map draws it. ``placedEdits`` in
    ``utils/editFeatures/layerCoordinates.ts`` is the page's twin."""
    from utk_curio.sandbox.reads import geo_open

    first = next((edit["geometry"] for edit in edits if edit.get("geometry")), None)
    if first is None:
        return edits
    into = area_check.layer_format(fc, first)
    own = fc["crs"].get("properties") if isinstance(fc.get("crs"), dict) else None
    own = own if isinstance(own, dict) else {}
    if own.get("name") and not input_layers.system_code(own["name"]) and (own.get("projected") or into == "EPSG:3395"):
        return edits
    placed = []
    for edit in edits:
        drawn_in = _code_of(_drawn_in(edit, crs)) if edit.get("geometry") else None
        if drawn_in and drawn_in != into:
            geometry = geo_open.geometry_in_crs(edit["geometry"], drawn_in, into)
            if geometry is None:
                raise ValueError(
                    f"{_NAME}: a shape drawn in {drawn_in} has no place in {into}, its layer's coordinate system. "
                    "Check its coordinates, and the crs that its edit or the call names."
                )
            edit = {**edit, "geometry": geometry}
        placed.append(edit)
    return placed


def _edit_fc(layer: _Layer, edits, key, say, crs=None):
    """The layer's FeatureCollection with *edits* applied, and what changed."""
    edits = _placed(layer.fc, edits, crs)
    # The input's features, then one None per feature an add makes: a restore
    # of an added feature puts back what the input has, which is nothing.
    features = list(layer.fc["features"])
    ids = [_id_key((feature or {}).get("properties", {}).get(key) if isinstance(feature, dict) else None) for feature in features]
    known = {i for i in ids if i is not None}
    if not known and features:
        raise ValueError(f"{_NAME}: {layer.label} has no column {key}. Pick a column its features have.")
    state = list(features)
    counts = {REMOVE: set(), SET: set(), RESTORE: set(), ADD: set(), GEOMETRY: set(), ADD_COLUMN: 0}
    for edit in edits:
        op = edit["op"]
        if op == ADD:
            feature_id = _id_key(edit["id"])
            if feature_id in known:
                say(f"{_NAME}: {layer.label} already has a feature with {key} {edit['id']}; the add skips it.", skipped=True)
                continue
            problem = area_check.made_problem(layer.fc, None, edit["geometry"])
            if problem:
                _report_refused(layer.label, key, op, [edit["id"]], problem, say)
                continue
            features.append(None)
            state.append(_added_feature(edit, key))
            ids.append(feature_id)
            known.add(feature_id)
            counts[ADD].add(len(state) - 1)
            continue
        if op == ADD_COLUMN:
            column = edit["column"]
            for index, current in enumerate(state):
                if current is None or _properties(current).get(column) is not None:
                    continue
                state[index] = {**current, "properties": {**_properties(current), column: edit.get("value")}}
                counts[ADD_COLUMN] += 1
            continue
        if "_where" in edit:
            # A condition reads the features as the edits before left them; a
            # restore reads them as the input has them, removed ones included.
            source = features if op == RESTORE else state
            targets = [i for i, feature in enumerate(source) if feature is not None and _where_holds(edit, _properties(feature))]
        else:
            wanted = {_id_key(i) for i in edit["ids"]}
            _report_unknown(layer.label, key, op, edit["ids"], known, say)
            targets = [i for i, feature_id in enumerate(ids) if feature_id in wanted]
        # The problem a redraw's area would bring a feature whose own shape has
        # none, and the features it is skipped for.
        redraw = area_check.made_problem(layer.fc, None, edit["geometry"]) if op == GEOMETRY else None
        refused = []
        for index in targets:
            if op == REMOVE:
                if state[index] is not None:
                    state[index] = None
                    counts[REMOVE].add(index)
            elif op == RESTORE:
                if state[index] is not features[index]:
                    state[index] = features[index]
                    counts[RESTORE].add(index)
                    counts[REMOVE].discard(index)
                    counts[SET].discard(index)
                    counts[GEOMETRY].discard(index)
                    counts[ADD].discard(index)
            elif op == GEOMETRY:
                current = state[index]
                if current is None:
                    continue
                if redraw and area_check.made_problem(layer.fc, current.get("geometry"), edit["geometry"]):
                    refused.append(_properties(current).get(key))
                    continue
                state[index] = {**current, "geometry": edit["geometry"]}
                counts[GEOMETRY].add(index)
            else:
                current = state[index]
                if current is None:
                    continue
                writes, value = _written(edit, _properties(current))
                if not writes:
                    continue
                properties = dict(current.get("properties") or {})
                properties[edit["column"]] = value
                state[index] = {**current, "properties": properties}
                counts[SET].add(index)
        if refused:
            _report_refused(layer.label, key, op, refused, redraw, say)
    fc = {**layer.fc, "features": [feature for feature in state if feature is not None]}
    return fc, {op: rows if isinstance(rows, int) else len(rows) for op, rows in counts.items()}


def _records(table, geometry):
    """One dict per row of *table*, every column but its geometry, for a
    condition or an expression to read."""
    columns = [column for column in table.columns if column != geometry]
    return table[columns].to_dict("records")


def _write_column(out, column, positions, values):
    """*values* written into *column* of *out* at the row *positions*; the
    column is made when *out* lacks it. A column of floats stays one."""
    import pandas as pd

    present = column in out.columns
    if present and pd.api.types.is_float_dtype(out[column]):
        values = [float(v) if isinstance(v, int) and not isinstance(v, bool) else v for v in values]
    current = out[column].tolist() if present else [None] * len(out)
    for position, value in zip(positions, values):
        current[position] = value
    out[column] = pd.Series(current, index=out.index)


def _drawn_in(edit, crs):
    """The CRS *edit*'s shape is drawn in: its own ``crs``, the layer's it was
    drawn on, else the node's *crs*, for code written before edits named one."""
    return edit.get("crs") or crs


def _shape(geometry, frame, crs):
    """A GeoJSON *geometry*, drawn in *crs*, as a shape in *frame*'s CRS."""
    import geopandas as gpd
    from shapely.geometry import shape

    from utk_curio.sandbox.reads import geo_open

    drawn = gpd.GeoSeries([shape(geometry)], crs=crs or frame.crs)
    if frame.crs is not None and drawn.crs is not None and drawn.crs != frame.crs:
        drawn = geo_open.in_crs(drawn, frame.crs)
    return drawn.iloc[0]


def _crs_layer(crs):
    """A layer with no features in *crs*: a shape of it is read in that CRS, or
    by its own coordinates when no authority names *crs* (``area_check``)."""
    named = _geojson_crs(crs)
    return {"type": "FeatureCollection", "features": [], **({"crs": named} if named is not None else {})}


def _drawn_problem(edit, crs, frame):
    """Why the map would refuse the area *edit* gives a feature of the table
    *frame*, read as it was drawn: in its own CRS (``_drawn_in``, else the
    table's), as the map's preview reads it. None when it would load, or is
    not an area."""
    return area_check.made_problem(_crs_layer(_drawn_in(edit, crs) or getattr(frame, "crs", None)), None, edit["geometry"])


def _frame_problem(value, frame):
    """Why the map would refuse *value*, a shape of the table *frame*, in the
    table's own CRS; None when it would load, is not an area, or is missing."""
    if value is None or getattr(value, "is_empty", True):
        return None
    from shapely.geometry import mapping

    shape = mapping(value)
    return area_check.area_problem(shape, area_check.layer_format(_crs_layer(getattr(frame, "crs", None)), shape))


#: A text that names a year, as the node shows every date (``2024-05-01``).
#: pandas reads one that names none, such as ``10:30`` or ``today``, by the day
#: of the run, so each run would hand on another value.
_NAMES_A_YEAR = re.compile(r"^\d{4}|(?<![\d.:+])[12]\d{3}")


def _names_a_year(text):
    """Whether *text* names a year, one of two digits (``5/3/24``) included:
    read on days of two years, it gives one year."""
    import datetime

    from dateutil import parser

    if _NAMES_A_YEAR.search(text):
        return True
    try:
        read = [parser.parse(text, default=datetime.datetime(year, 1, 1)).year for year in (2000, 2004)]
    except (ValueError, ArithmeticError):
        return False  # no date, or a number too long for dateutil
    return read[0] == read[1]


#: The units a column counts its durations in, by numpy's names.
_DURATION_UNITS = {"s": "seconds", "ms": "milliseconds", "us": "microseconds", "ns": "nanoseconds"}


def _time_type(column):
    """The dtype of *column* when it holds dates, times, periods or durations:
    ``object`` for a column of dates, as a stored one reads back. None for any
    other column."""
    import pandas as pd

    dtype = column.dtype
    if dtype.kind in "mM" or isinstance(dtype, pd.PeriodDtype):
        return dtype
    if dtype == object and pd.api.types.infer_dtype(column, skipna=True) == "date":
        return dtype
    return None


def _time_columns(frame):
    """The columns of *frame* that hold dates, times, periods or durations, by
    their label: each one's dtype (``_time_type``)."""
    return {
        label: dtype
        for position, label in enumerate(frame.columns)
        if (dtype := _time_type(frame.iloc[:, position])) is not None
    }


def _time_cell(value, dtype, label, say):
    """*value*, as an edit gives it, as a column of the type *dtype* holds it
    (``_time_type``), in a one-cell column at *label*: a date, a time or a
    period read from its text, in the column's time zone and unit, and a
    duration from its count of the column's unit, a fraction of it cut with a
    line that says so; one read before as it is. None for a value that is none
    of these."""
    import datetime

    import numpy as np
    import pandas as pd

    if value is None or value == "" or (isinstance(value, str) and value.lower() in ("nat", "nan")):
        return pd.Series([None], index=[label], dtype=dtype)
    is_text = isinstance(value, str)
    try:
        if isinstance(value, (datetime.date, pd.Period, pd.Timedelta)):
            cell = value  # read before, as a label comes back from its column
        elif dtype.kind == "m":
            if is_text or isinstance(value, bool):
                return None
            unit = np.datetime_data(getattr(dtype, "numpy_dtype", dtype))[0]
            cell = np.timedelta64(int(value), unit)
            if value % 1:
                say(f"{_NAME}: {value} is written as {int(value)} in a column of durations, which counts whole {_DURATION_UNITS[unit]}.")
        elif not is_text or not _names_a_year(value):
            return None
        elif isinstance(dtype, pd.PeriodDtype):
            cell = pd.Period(value, freq=dtype.freq)
        else:
            cell = pd.Timestamp(value)
            zone = getattr(getattr(dtype, "pyarrow_dtype", dtype), "tz", None)
            if dtype == object or dtype.type is datetime.date:
                cell = cell.date()
            elif zone is None:
                cell = cell.tz_localize(None)
            elif cell.tzinfo is None:
                # Of a wall time the clocks go back over, the first; for one they skip, the first after it.
                # Placed by a column: from 2100 on, a summer time pandas places alone joins one an hour off.
                placed = pd.Series([cell], index=[label]).dt.tz_localize(zone, ambiguous=True, nonexistent="shift_forward")
                if cell.year < 1678 and placed.dt.tz_localize(None).iloc[0] != cell:
                    return None  # pandas before 3.1 moves a time this old in most zones
                return placed.astype(dtype)
        return pd.Series([cell], index=[label]).astype(dtype)
    except (TypeError, ValueError, OverflowError):
        return None


def _with_value(column, rows, value, say):
    """*column* with *value* in each row the mask *rows* names. In a column of
    dates or times the value goes as the column holds it (``_time_cell``), and
    the column keeps its type. A text that does not read as one is written as
    it is: pandas would read ``10:30`` or ``today`` by the day of the run."""
    dtype = _time_type(column) if rows.any() else None
    if dtype is not None:
        cell = _time_cell(value, dtype, 0, say)
        if cell is not None:
            value = cell.iloc[0]
        elif isinstance(value, str) and dtype.kind != "m":
            column = column.astype(object)
    return column.where(~rows, value)


def _added_row(row, label, frame, geometry, times, say):
    """*row*, a value for each column, as a table of one row at *label* to join
    to the rows of *frame*, whose geometry column is *geometry*. A value for
    one of its columns of dates or times (*times*, ``_time_columns``) goes as
    the column holds it, a missing one included, and the column keeps its
    type: with one text in it, every other date would be stored as text. A
    value that does not read as one joins as it is."""
    if geometry:
        import geopandas as gpd

        made = gpd.GeoDataFrame([row], index=[label], geometry=geometry, crs=frame.crs)
    else:
        import pandas as pd

        made = pd.DataFrame([row], index=[label])
    for column, dtype in times.items():
        cell = _time_cell(row.get(column), dtype, label, say)
        if cell is not None:
            made[column] = cell
    return made


def _edit_frame(layer: _Layer, edits, key, say, crs=None):
    """The layer's table with *edits* applied, and what changed. A level of the
    row labels that has a name is a column to every edit, and the labels at the
    end (``codec.named_levels_as_columns``)."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import (
        MAP_EDITOR,
        active_geometry_name,
        is_geospatial_frame,
        named_levels_as_columns,
    )

    frame, levels = named_levels_as_columns(layer.frame)
    if key not in frame.columns:
        listed = ", ".join(str(c) for c in list(frame.columns)[:8])
        raise ValueError(f"{_NAME}: {layer.label} has no column {key}. Its columns are {listed}.")

    geometry = active_geometry_name(frame) if is_geospatial_frame(frame) else None
    # The input's rows, then an empty row per added one: restoring an added row
    # puts back what the input has there, which is nothing. Each row is known
    # by its place, as two may have one label and an added one may have none;
    # the labels go back on the rows at the end.
    base = frame.reset_index(drop=True)
    out = base.copy()
    ids = base[key].map(_id_key)
    known = {i for i in ids if i is not None}
    kept = pd.Series(True, index=base.index)
    changed = pd.Series(False, index=base.index)
    removed = pd.Series(False, index=base.index)
    restored = pd.Series(False, index=base.index)
    added = pd.Series(False, index=base.index)
    counts_extra = {ADD: 0, GEOMETRY: 0, ADD_COLUMN: 0}
    times = _time_columns(frame) if any(edit["op"] == ADD for edit in edits) else {}
    adds = []

    def grow(label):
        nonlocal base
        base = pd.concat([base, _added_row({column: None for column in base.columns}, label, frame, geometry, times, say)])
        for name in ("kept", "changed", "removed", "restored", "added"):
            series = locals_series[name]
            locals_series[name] = pd.concat([series, pd.Series([name in ("kept", "added")], index=[label])])

    locals_series = {"kept": kept, "changed": changed, "removed": removed, "restored": restored, "added": added}
    for edit in edits:
        op = edit["op"]
        kept, changed, removed, restored, added = (locals_series[n] for n in ("kept", "changed", "removed", "restored", "added"))
        if op == ADD:
            feature_id = _id_key(edit["id"])
            if feature_id in known:
                say(f"{_NAME}: {layer.label} already has a feature with {key} {edit['id']}; the add skips it.", skipped=True)
                continue
            problem = _drawn_problem(edit, crs, frame) if geometry else None
            if problem:
                _report_refused(layer.label, key, op, [edit["id"]], problem, say)
                continue
            adds.append(edit)
            place = len(out)
            row = {column: None for column in out.columns}
            row.update(edit.get("values") or {})
            row[key] = edit["id"]
            if geometry:
                row[geometry] = _shape(edit["geometry"], frame, _drawn_in(edit, crs))
            out = pd.concat([out, _added_row(row, place, frame, geometry, times, say)])
            grow(place)
            ids = pd.concat([ids, pd.Series([feature_id], index=[place])])
            known.add(feature_id)
            counts_extra[ADD] += 1
            continue
        if op == ADD_COLUMN:
            column = edit["column"]
            if column not in out.columns:
                out[column] = pd.Series([edit.get("value")] * len(out), index=out.index, dtype=object)
                counts_extra[ADD_COLUMN] += int(kept.sum())
            else:
                held = out[column]
                empty = held.isna() & kept
                if _time_type(held) is None:
                    held = held.astype(object)
                out[column] = _with_value(held, empty, edit.get("value"), say)
                counts_extra[ADD_COLUMN] += int(empty.sum())
            continue
        if "_where" in edit:
            # Read as the edits before left the rows; a restore reads the input's.
            rows = _records(base if op == RESTORE else out, geometry)
            holds = [_where_holds(edit, row) for row in rows]
            mask = pd.Series(holds, index=base.index, dtype=bool)
            if op != RESTORE:
                mask &= kept
        else:
            wanted = {_id_key(i) for i in edit["ids"]}
            _report_unknown(layer.label, key, op, edit["ids"], known, say)
            mask = ids.isin(wanted)
        if op in WRITES and edit["column"] == geometry:
            raise ValueError(f"{_NAME}: {geometry} is the geometry of {layer.label}; a value cannot be set on it.")
        if op == GEOMETRY:
            if not geometry:
                raise ValueError(f"{_NAME}: {layer.label} is a table with no geometry; a shape cannot be redrawn in it.")
            target = mask & kept
            problem = _drawn_problem(edit, crs, frame) if target.any() else None
            if problem:
                # Skipped for each row whose own shape has no problem, which
                # the area would bring it.
                flags = target.to_numpy().copy()
                refused = []
                for position in flags.nonzero()[0]:
                    if _frame_problem(out[geometry].iloc[position], frame) is None:
                        flags[position] = False
                        refused.append(out[key].iloc[position])
                if refused:
                    _report_refused(layer.label, key, op, refused, problem, say)
                target = pd.Series(flags, index=target.index)
            if target.any():
                drawn = _shape(edit["geometry"], frame, _drawn_in(edit, crs))
                out[geometry] = out[geometry].where(~target, drawn)
                counts_extra[GEOMETRY] += int(target.sum())
            continue
        if op == REMOVE:
            removed |= mask & kept
            kept &= ~mask
        elif op == SET:
            column = edit["column"]
            target = mask & kept
            if column not in out.columns:
                out[column] = pd.Series([None] * len(out), index=out.index, dtype=object)
            out[column] = _with_value(out[column], target, edit.get("value"), say)
            changed |= target
        elif op in (SCALE, OFFSET, EXPR):
            target = (mask & kept).to_numpy()
            rows = _records(out, geometry)
            positions, values = [], []
            for position in target.nonzero()[0]:
                writes, value = _written(edit, rows[position])
                if writes:
                    positions.append(int(position))
                    values.append(value)
            if positions:
                _write_column(out, edit["column"], positions, values)
                wrote = pd.Series(False, index=out.index)
                wrote.iloc[positions] = True
                changed |= wrote
        else:
            back = mask & (~kept | changed)
            for column in out.columns:
                if column == geometry:
                    continue
                source = base[column] if column in base.columns else pd.Series([None] * len(base), index=base.index, dtype=object)
                out[column] = out[column].where(~mask, source)
            restored |= back & ~added
            removed &= ~mask
            changed &= ~mask
            kept |= mask
            # An added row restored is as the input has it: not there.
            kept &= ~(mask & added)
        locals_series.update(kept=kept, changed=changed, removed=removed, restored=restored, added=added)
    kept, changed, removed, restored = (locals_series[n] for n in ("kept", "changed", "removed", "restored"))
    out.index = _with_added_labels(frame.index, out[levels], adds, layer.label, say)
    result = out.drop(columns=levels)[kept.to_numpy()]
    meta = getattr(frame, "metadata", None)
    if isinstance(meta, dict):
        result.__dict__["metadata"] = dict(meta)
    # And what says the name the node's map shows it by (``_noted``).
    for told in (stored_inputs._SHOWN_NAME, MAP_EDITOR):
        if told in vars(layer.frame):
            result.__dict__[told] = vars(layer.frame)[told]
    return result, {REMOVE: int(removed.sum()), SET: int(changed.sum()), RESTORE: int(restored.sum()), **counts_extra}


_NUMBER_LABELS = ("integer", "floating", "mixed-integer-float")
#: The labels a value joins, by its type, as ``infer_dtype`` names their kind.
#: Labels of two kinds in one level stop the save of a geo table.
_LABELS_IT_JOINS = {str: ("string",), bool: ("boolean",), int: _NUMBER_LABELS, float: _NUMBER_LABELS}


def _plain(level):
    """*level* of a table's row labels, a category's as the values they are."""
    import pandas as pd

    return pd.Index(level.tolist()) if isinstance(level.dtype, pd.CategoricalDtype) else level


def _label_type(level, given):
    """What a value is read as a label of *level* by (``_label_cell``): the
    type of its labels when they are times (``_time_type``), and their kind,
    that of the values *given* when no row has one."""
    import pandas as pd

    kind = pd.api.types.infer_dtype(level, skipna=True)
    return _time_type(pd.Series(level)), pd.api.types.infer_dtype(given, skipna=True) if kind == "empty" else kind


def _label_cell(value, times, kind, say):
    """*value* as a label (``_label_type``), in a one-cell column; None when it
    is missing or none of the kind."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import _is_missing_value

    if _is_missing_value(value):
        return None
    if times is not None:
        return _time_cell(value, times, 0, say)
    return pd.Series([value]) if kind in _LABELS_IT_JOINS.get(type(value), ()) else None


def _with_cells(level, cells):
    """*level* with the labels *cells* holds, each in a one-cell column, by its
    place in the level or after its end: None for a row with no label."""
    import pandas as pd

    grown = level.append([pd.Index(cell) for cell in cells.values() if cell is not None])
    places = iter(range(len(level), len(grown)))
    # The place -1 is no label's: pandas fills it as the level's type holds a missing one.
    at = {place: -1 if cell is None else next(places) for place, cell in cells.items()}
    if all(place == held for place, held in at.items()):
        return grown
    rows = max(len(level), max(at) + 1)
    return pd.Index(pd.Series(grown).reindex([at.get(place, place) for place in range(rows)]))


def _with_written_labels(level, column, layer_label, say):
    """*level* of a table's row labels as the edits wrote it: *column* is the
    one the node shows it as, as they left it. A row keeps its label where the
    value is none of the level's kind; a line says so."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import _is_missing_value

    column = column.iloc[: len(level)]
    if column.equals(pd.Series(level, index=column.index)):
        return level
    pairs = enumerate(zip(column.tolist(), level))
    written = {place: value for place, (value, label) in pairs if _id_key(value) != _id_key(label)}
    if not written:
        return level
    times, kind = _label_type(level, [*written.values()])
    cells = {place: _label_cell(value, times, kind, say) for place, value in written.items()}
    unread = [place for place, cell in cells.items() if cell is None and not _is_missing_value(written[place])]
    for place in unread:
        del cells[place]
    if unread:
        say(
            f"{_NAME}: {layer_label} labels its rows by {column.name}, and {written[unread[0]]} does not read as one; "
            f"{'1 row keeps its label' if len(unread) == 1 else f'{len(unread)} rows keep their labels'}."
        )
    return _with_cells(level, cells)


def _with_added_labels(index, columns, adds, layer_label, say):
    """*index*, the row labels a table came with, as the edits leave them.
    *columns* are the ones the node shows its levels as, as the edits left
    them: the rows it came with first (``_with_written_labels``), then the ones
    the edits *adds* added, each value read as the level holds it. An added row
    given none takes the next number in a table labelled by whole numbers, and
    its id as text in one labelled by texts, with a number after it when a row
    has that label. Any other label would say what no one said, so the row has
    none: among dates, or in each of several levels. A value that is no label
    of the level's kind is left out, and a whole number an add brings gives way
    to the next when another row has it; a line says either."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import _is_missing_value

    if not adds and columns.empty:
        return index
    levels, same = [], not adds
    for position, name in enumerate(index.names):
        own = index.get_level_values(position)
        level = plain = _plain(own)
        given = [None] * len(adds)
        if name in columns:
            level = _with_written_labels(plain, columns[name], layer_label, say)
            given = columns[name].iloc[len(own):].tolist()
        same = same and level is plain
        times, kind = _label_type(level, given)
        held = level.dropna()
        numbered = kind in ("integer", "empty") or (kind == "floating" and bool((held % 1 == 0).all()))
        # What a label made for a row is not: a text the table has, or a number up to its largest.
        taken = None
        if index.nlevels == 1 and numbered:
            taken = {held.max()} if len(held) else set()
        elif index.nlevels == 1 and kind == "string":
            taken = set(held)
        cells = {}
        for add, value in zip(adds, given):
            feature_id, cell = add["id"], _label_cell(value, times, kind, say)
            if cell is None and not _is_missing_value(value):
                say(
                    f"{_NAME}: {layer_label} labels its rows by {name}, and {value} does not read as one; "
                    f"the add of {feature_id} leaves it out."
                )
            if taken is not None:
                # The rest of a line Split cuts brings the line's number, which the first part keeps.
                # One an edit wrote after the add stays.
                brought = cell is not None and value == (add.get("values") or {}).get(name)
                repeated = numbered and brought and (value in level or value in taken)
                if cell is None or repeated:
                    label, count = math.floor(max(taken, default=len(level) - 1)) + 1 if numbered else str(feature_id), 1
                    while label in taken:
                        count += 1
                        label = f"{feature_id}-{count}"
                    cell = pd.Series([label])
                if repeated:
                    say(
                        f"{_NAME}: {layer_label} labels its rows by {name}, and a row has {value} already; "
                        f"the add of {feature_id} takes {label}."
                    )
                taken.update(cell)
            cells[len(level) + len(cells)] = cell
        level = _with_cells(level, cells)
        if isinstance(own.dtype, pd.CategoricalDtype) and level.dropna().isin(own.dtype.categories).all():
            level = level.astype(own.dtype)
        levels.append(level)
    if same:
        return index
    if isinstance(index, pd.MultiIndex):
        return pd.MultiIndex.from_arrays(levels, names=index.names)
    return levels[0].rename(index.name)


def _no_rows(layer: _Layer, layers) -> str:
    """What the run says of edits on a *layer* of *layers* that has no rows, as
    a filter before the node can leave it: an edit saved when the page counted
    only the layers with rows may mean one of those."""
    with_rows = [one.names[0] or one.name for one in layers if _editable(one) and _has_rows(one)]
    named = f" The layers with rows are {', '.join(filter(None, with_rows))}." if any(with_rows) else ""
    return f"{_NAME}: {layer.label} has no rows, so its edits change nothing.{named}"


def _summary(layer: _Layer, key, counts) -> str:
    parts = []
    if counts.get(ADD):
        parts.append(f"{counts[ADD]} added")
    if counts[REMOVE]:
        parts.append(f"{counts[REMOVE]} removed")
    if counts[SET]:
        parts.append(f"{counts[SET]} changed")
    if counts.get(GEOMETRY):
        parts.append(f"{counts[GEOMETRY]} redrawn")
    if counts[RESTORE]:
        parts.append(f"{counts[RESTORE]} restored")
    if counts.get(ADD_COLUMN):
        parts.append(f"a new column on {counts[ADD_COLUMN]}")
    what = ", ".join(parts) if parts else "none changed"
    return f"{_NAME}: {layer.label}, features matched on {key}: {what}."


def _geojson_crs(crs):
    """*crs* (``EPSG:4326``, 4326, a pyproj CRS or a GeoJSON ``crs``) as the
    GeoJSON ``crs`` a layer names, or None when no authority names it."""
    if crs is None or crs == "":
        return None
    if isinstance(crs, dict):
        return crs
    from utk_curio.sandbox.reads import geo_open

    try:
        named = geo_open.geojson_crs(crs)
    except Exception:
        return None
    return named if named and not named["properties"].get("projected") else None


def _drawn_crs(layers, crs):
    """The GeoJSON ``crs`` a new layer's features are in: *crs*, the one the
    node's map drew the layers in and so a drawn shape is in, else the CRS of
    the input's first layer that names one, a table's included."""
    named = _geojson_crs(crs)
    if named is not None:
        return named
    for item in layers:
        if item.fc is not None and item.fc.get("crs") is not None:
            return item.fc["crs"]
        if item.frame is not None:
            named = _geojson_crs(getattr(item.frame, "crs", None))
            if named is not None:
                return named
    return None


def _shared_workspace(layers):
    """The workspace every layer of the input is in, when they share one other
    than autk-db's default; else None."""
    workspaces = {layer.workspace for layer in layers}
    return workspaces.pop() if len(workspaces) == 1 else None


def _new_layers(defs, crs_of, workspace=None):
    """The empty layers *defs* name (``new_layers``), each an Autark layer of
    its geometry, in the CRS its drawn features are in (*crs_of*), and in the
    *workspace* the input's layers share, so the map that reads it draws them,
    and marked as made by a Map Editor (``codec.MAP_EDITOR``)."""
    from utk_curio.sandbox.util.codec import MAP_EDITOR

    made = []
    for position, spec in enumerate(defs or []):
        if not isinstance(spec, dict) or not isinstance(spec.get("name"), str) or not spec["name"].strip():
            raise ValueError(f"{_NAME}: new layer {position} has no name.")
        if spec.get("geometry") not in NEW_LAYER_TYPES:
            raise ValueError(
                f"{_NAME}: new layer {spec['name']} has geometry {spec.get('geometry')!r}; "
                "it takes Point, LineString or Polygon."
            )
        fc = {"type": "FeatureCollection", "features": [], "metadata": {MAP_EDITOR: {"made": True}}}
        if crs_of is not None:
            fc["crs"] = crs_of
        made.append(_Layer(name=spec["name"], layer_type=NEW_LAYER_TYPES[spec["geometry"]], fc=fc, workspace=workspace))
    return made


def _noted(value, shown, said=None, note=None):
    """*value*, which the node hands on as *said*, a geo table with the name
    *shown* its map shows it by in its ``metadata`` (``codec.MAP_EDITOR``),
    when that is another name: a map after the node reads the table by it too.
    With no such name, the one a Map Editor before it said (*note*, else what
    the table came with), whose mark of a layer drawn there stays as well. A
    copy, which shares its rows. Any other value as it is."""
    from utk_curio.sandbox.util.codec import MAP_EDITOR, is_geospatial_frame, map_editor_note

    if not is_geospatial_frame(value):
        return value
    note = {**(map_editor_note(vars(value)) if note is None else note), **({"name": shown} if shown else {})}
    if note.get("name") == said:
        note.pop("name", None)
    if not note:
        return value
    noted, own = value.copy(deep=False), vars(value).get("metadata")
    noted.__dict__["metadata"] = {**(own if isinstance(own, dict) else {}), MAP_EDITOR: note}
    return noted


def _envelope(layer: _Layer, edited: bool, shown=None, note=None):
    """A layer as the envelope an Autark node hands it on in: the one it came
    in when it was not edited. *shown* is the name the node's map shows it by,
    and *note* what else the run says of a table (:func:`_noted`)."""
    envelope = layer.envelope
    if (
        layer.name
        and isinstance(envelope, dict)
        and envelope.get("dataType") in ("geodataframe", "dataframe", "raster")
        and not envelope.get("layerName")
    ):
        # A layer named after its circle (``by_input``) carries that name on.
        envelope = {**envelope, "layerName": layer.name}
    if not edited and envelope is not None:
        return envelope
    if layer.fc is not None:
        if envelope is not None:
            return {**envelope, "data": layer.fc}
        out = {"dataType": "geodataframe", "data": layer.fc}
        if layer.name:
            out["layerName"] = layer.name
        if layer.layer_type:
            out["layerType"] = layer.layer_type
        if layer.workspace:
            out["workspace"] = layer.workspace
        return out
    if layer.frame is not None:
        from utk_curio.sandbox.util.codec import is_geospatial_frame, named_levels_as_columns
        from utk_curio.sandbox.util.parsers import parseOutput

        frame = _noted(layer.frame, shown, layer.name, note)
        if is_geospatial_frame(frame):
            # GeoJSON keeps no row labels but by the names the node shows them by.
            frame, _ = named_levels_as_columns(frame)
        out = parseOutput(frame)
        out.pop("schema", None)
        if layer.name:
            out["layerName"] = layer.name
        if layer.layer_type:
            out["layerType"] = layer.layer_type
        if layer.workspace:
            out["workspace"] = layer.workspace
        return out
    return envelope


def _record(layer: _Layer) -> dict:
    """A layer of GeoJSON as the record an Autark data node hands it on in."""
    record = {"name": layer.name, "type": layer.layer_type, "geojson": layer.fc, "workspace": layer.workspace}
    return {key: held for key, held in record.items() if held}


def _as_it_came(value):
    """*value*, the node's input, as any other node reads it: a Data Pool's
    inputs, not its tabs, those of one a view gathered too."""
    if isinstance(value, stored_inputs.PoolTabs):
        return value.came
    return [_as_it_came(one) for one in value] if stored_inputs.was_gathered(value) else value


def _in_its_place(layer: _Layer):
    """An edited layer in the form it came in, for the list it came in."""
    if layer.frame is not None:
        return layer.frame
    if layer.envelope is not None:
        return {**layer.envelope, "data": layer.fc}
    return {**layer.item, "geojson": layer.fc} if "geojson" in layer.item else layer.fc


class EditedLayers(NamedTuple):
    """What the node's edits make of its input (:func:`edited_layers`): the
    input's *layers*, the edits in them, the new layers the node *made*, which
    of either an edit applied to (*edited*, by ``id``), and whether the input
    is one table (*single_table*)."""

    layers: list
    made: list
    edited: set
    single_table: bool

    @property
    def one_table(self) -> bool:
        """Whether the node hands on one table, no layers by their names."""
        return self.single_table and not self.made


def edited_layers(
    value, edits, key=None, layer=None, keys=None, new_layers=None, crs=None, by_input=False, say=_say,
) -> EditedLayers:
    """The layers of *value*, the node's input, with *edits* applied, and the
    *new_layers* the node makes, all as :func:`edit_features` takes them. What
    the edits did, and each one skipped, is said through *say*, called with a
    line and ``skipped`` (:func:`_say`): a read that keeps the lines out of
    its log counts them instead (``map_layers.py``)."""
    by_input = by_input or by_its_inputs(value)
    layers, single_table = (_layers_by_input(value), False) if by_input else _layers_of(value)
    if not by_input:
        _call_by_place({0: layers})
    drawn = [item for item in layers if item.drawn]
    made = _new_layers(new_layers, _drawn_crs(drawn, crs), _shared_workspace(drawn))
    made_names = {item.name for item in made}
    # A table is handed on under the name it gives itself, but where a new layer has that name, and where the edits
    # call the layers of the one input as only the map does, which then goes on reading them so.
    tables = [item for item in layers if item.own]
    called = {layer, *(edit.get("layer") for edit in edits or [] if isinstance(edit, dict))}
    on_the_map = not by_input and any(item.names[0] in called and item.names[0] != item.name for item in layers)
    for item in tables:
        if item.own in made_names or on_the_map and not any(table.own in called for table in tables):
            item.name = item.shown or (item.turn or item.place if by_input else None)
    taken = {item.name for item in layers if item.name}
    clash = sorted(made_names & taken)
    if clash:
        raise ValueError(f"{_NAME}: the input already has a layer {clash[0]}; give the new layer another name.")
    keys = dict(keys or {})
    # The edits of each layer, in the order they were made; the layer an edit
    # names, else the node's.
    groups: dict = {}
    for edit in edits or []:
        target_name = edit.get("layer") if isinstance(edit, dict) and edit.get("layer") else layer
        groups.setdefault(target_name, []).append(edit)
    edited = set()
    for target_name, group in groups.items():
        is_new = target_name in made_names
        target_key = NEW_LAYER_KEY if is_new else keys.get(target_name) or key
        checked = _checked_edits(group, target_key)
        if not checked:
            continue
        target = next(item for item in made if item.name == target_name) if is_new else _pick_layer(layers, target_name)
        if not is_new and len(layers) > 1 and not _has_rows(target) and any(edit["op"] != ADD for edit in checked):
            say(_no_rows(target, layers))
        if target.fc is not None:
            target.fc, counts = _edit_fc(target, checked, target_key, say, crs=crs)
        else:
            target.frame, counts = _edit_frame(target, checked, target_key, say, crs=crs)
        edited.add(id(target))
        say(_summary(target, target_key, counts))
    for item in made:
        if id(item) not in edited:
            say(f"{_NAME}: new layer {item.name} has no features yet.")
    return EditedLayers(layers, made, edited, single_table)


def _handed_on(value, done: EditedLayers, by_input):
    """What the node hands on: its one table, or its layers in the envelope an
    Autark node hands on. A dict of frames, and an input with an item no
    envelope holds (``loose``), is handed on as Python code returns it: a dict,
    each item under the name the map shows it by, when each has one, else a
    list, each item in its place and the new layers after them, as records.
    Inputs a view or a Data Pool gathered, one of which holds its layers in a
    tuple, a list or a dict, go on in the shape they came, a tuple in the list
    as a tuple, with each edited layer in its place and the new ones after them
    all."""
    layers, made, edited, _single_table = done
    if done.one_table:
        return layers[0].frame
    if isinstance(value, stored_inputs.PoolTabs) or by_its_inputs(value):
        came = _as_it_came(value)
        for layer in layers:
            if id(layer) in edited:
                came = pool_tabs.with_at(came, layer.way, _in_its_place(layer))
        return [*came, *map(_record, made)] if made else came
    keyed = not by_input and input_layers._keyed_layers(value) is not None
    if not keyed and not any(layer.loose for layer in layers):
        # A single table goes on under a name only here, beside new layers: a
        # map after the node, told so, keeps it in the place it has alone.
        note = {**layers[0].note, "single": True} if done.single_table and layers[0].name else None
        envelopes = [
            _envelope(layer, id(layer) in edited or layer in made, layer.names[0] if by_input else layer.shown, note)
            for layer in [*layers, *made]
        ]
        return envelopes[0] if len(envelopes) == 1 and (edited or made) else {"dataType": "outputs", "data": envelopes}
    if keyed or by_input or all(layer.shown for layer in layers):
        named: dict = {}
        for layer in [*layers, *made]:
            again = (f"{layer.names[0]}_{n}" for n in itertools.count(1))
            name = next(each for each in itertools.chain(layer.names[:2], again) if each and each not in named)
            if layer.fc is not None:
                named[name] = _noted(input_layers._read(_record(layer), layer.name), layer.shown, name, layer.note)
            else:
                named[name] = layer.item if layer.frame is None else layer.frame
        return named
    items = [_in_its_place(layer) if id(layer) in edited else layer.item for layer in layers]
    return (tuple if isinstance(value, tuple) and not made else list)([*items, *map(_record, made)])


def _as_shown(value):
    """*value*, what the node hands on, with the name the node's map shows each
    of its tables by beside the table, where it goes on under none or another
    (:func:`_noted`)."""
    if isinstance(value, dict) and input_layers._keyed_layers(value) is not None:
        return {key: _noted(one, stored_inputs.shown_name(one), str(key)) for key, one in value.items()}
    if not isinstance(value, (list, tuple)):
        return _noted(value, stored_inputs.shown_name(value))
    noted = [_noted(one, stored_inputs.shown_name(one)) for one in value]
    return value if all(one is came for one, came in zip(noted, value)) else type(value)(noted)


def edit_features(value, edits, key=None, layer=None, keys=None, new_layers=None, crs=None, by_input=False):
    """The input with *edits* applied to the features of the layer each edit
    names (else *layer*), by that layer's id column (*keys*, else *key*; ``id``
    for a new layer) or by a condition, and the *new_layers* the node makes.
    *crs* is the CRS the node's map drew the layers in, the one a drawn
    geometry is in. With *by_input*, *value* is the node's inputs, one per
    circle. See the module's docstring."""
    if not by_input and value is None:
        raise ValueError(
            f"{_NAME} has no input. Run the node that feeds it, and check that its code returns its result."
        )
    by_input = by_input or by_its_inputs(value)
    asked = bool(edits or new_layers)
    if asked or by_input:
        # An input with no value is refused before a line is printed.
        done = edited_layers(
            value, edits, key=key, layer=layer, keys=keys, new_layers=new_layers, crs=crs, by_input=by_input)
        if done.edited or done.made:
            return _as_shown(_handed_on(value, done, by_input))
    print(f"{_NAME}: {'every edit is switched off' if asked else 'no edits yet'}; the input is handed on as it came.")
    return _as_shown(_handed_on(value, done, True) if by_input else _as_it_came(value))

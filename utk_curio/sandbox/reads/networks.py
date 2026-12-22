"""The read ``map.network``: the layers an Autark map draws from one node's
stored input, and one ask of them (:func:`answered`).

The input is a Map Editor's, with the edits its code holds now, as the map it
feeds draws them before any run (``drawnInput`` in
``utils/editFeatures/mapEditsPreview.ts``), or the map's own, for a map no Map
Editor feeds. The two asks:

- ``check`` (:func:`check`): the places where the lines of one layer do not
  join (``util/network_check.py``), each line named by its id in the layer's
  key column. The tool ``network.check`` asks it.
- ``match`` (:func:`match`): the key values of the features of one layer a
  selection names, as ``output.match`` finds a stored table's
  (``matches.matched``). ``view.select`` asks it.

It runs no node code, and what the edits say as they apply, ids among it, is
counted and never printed. A refusal's words here are for a log: the backend
words each for the agent by its code (``application/networks.py``).
"""
from __future__ import annotations

import json
import math
from collections import Counter
from typing import NamedTuple, Optional

#: The largest network a check takes. A match takes a layer of any size.
MOST_LINES = 10_000
MOST_CORNERS = 185_000
#: How far an end may be from a line it is short of, in metres.
TOLERANCE = 3.0
LEAST_TOLERANCE = 0.5
MOST_TOLERANCE = 10.0
#: The most problems one answer lists, and the most characters of JSON they
#: take: the backend cuts a tool's result at 32,000.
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


def _refused(status, code, words, **meta):
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(status, code, words, meta or None)


# ── the layers the map draws ─────────────────────────────────────────────────

class _Drawn:
    """A layer a map reads from an input: the name of its own a tab gives it,
    and its workspace; its features (*fc*, GeoJSON) or its table (*frame*),
    neither for a raster; its place, *index* among what came with it and
    *circle*, the input ``input_<circle>`` names, and whether it came in a
    *bundle*; and the column a Map Editor knows its features by (*key*)."""

    def __init__(self, name, workspace, fc=None, frame=None, index=0, circle=0, bundle=False, key=None):
        self.name = name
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


def _brought(value, one_table) -> list:
    """The layers the input *value* brings a map, as a tab reads them
    (``framesFromPayload`` in ``utils/grammarInput.ts``): *one_table* says it
    is stored as one table, which a tab gives no name of its own. What is no
    layer and no raster takes a place and is left out."""
    import pandas as pd

    from utk_curio.sandbox.util import feature_edits, input_layers
    from utk_curio.sandbox.util.rasters import is_dataset

    def layer(item, index, circle, bundle, name=None):
        frame = item if isinstance(item, pd.DataFrame) else None
        fc = None
        if isinstance(item, dict):
            held = item["geojson"] if input_layers._is_record(item) else item.get("data") if "dataType" in item else item
            fc = held if feature_edits._is_fc(held) else None
        if frame is None and fc is None and not is_dataset(item) and not (
                isinstance(item, dict) and item.get("dataType") == "raster"):
            return []
        return [_Drawn(name or input_layers._name_of(item), input_layers._workspace_of(item), fc, frame, index, circle, bundle)]

    if one_table:
        return [_Drawn(None, input_layers._workspace_of(value), None, value)] if isinstance(value, pd.DataFrame) else []
    keyed = input_layers._keyed_layers(value)
    if keyed is not None:
        return [one for index, (name, item) in enumerate(keyed) for one in layer(item, index, index, True, name)]
    several = isinstance(value, (list, tuple)) or (isinstance(value, dict) and value.get("dataType") == "outputs")
    if not several:
        return layer(value, 0, 0, False)
    # The layer records an Autark data node hands on are all of its one input.
    return [
        one for index, item in enumerate(input_layers._items(value))
        for one in layer(item, index, 0 if input_layers._is_record(item) else index, True)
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
            for layer in self._edited(inputs, bool(one_table.get(0)), options["editor"]):
                layers.append(layer.on_circle(place))
        else:
            for place, slot in enumerate(slots):
                for layer in _brought(inputs.get(input_names.input_name(slot)), bool(one_table.get(slot))):
                    layers.append(layer.on_circle(place if len(slots) > 1 else None))
        self._documents = options.get("layers")
        self._tables, self._own = _by_table(layers)

    def _edited(self, inputs, one_table, editor) -> list:
        """The layers a Map Editor hands on once its edits are applied, by the
        node's own function (``feature_edits.edited_layers``)."""
        from utk_curio.sandbox.util import feature_edits, input_layers, input_names

        settings = editor.get("settings") or {}
        edits, made = settings.get("edits") or [], settings.get("newLayers") or []
        count = max(1, int(editor.get("circles") or 1))
        held = inputs.get(input_names.input_name(0))
        keys, key = settings.get("keys") or {}, settings.get("key")
        if count == 1 and not edits and not made:
            drawn = _brought(held, one_table)
            for one in drawn:
                one.key = keys.get(one.name or input_names.input_name(one.index)) or key
            self.one_table = one_table
            return drawn
        self.edits = sum(1 for edit in edits if not (isinstance(edit, dict) and edit.get("enabled") is False))

        def say(_line, skipped=False):
            self.unmatched += skipped

        value = held if count == 1 else [inputs.get(input_names.input_name(circle)) for circle in range(count)]
        try:
            done = feature_edits.edited_layers(
                value, edits, key=key, layer=settings.get("layer"), keys=keys, new_layers=made,
                crs=settings.get("crs"), by_input=count > 1, say=say,
            )
        except ValueError as exc:
            raise _refused(422, "edits-failed", "the Map Editor's edits do not apply", why=str(exc)) from None
        self.one_table, self.from_one_table = done.one_table, done.single_table
        layers = [*done.layers, *done.made]
        drawn = []
        for index, layer in enumerate(layers):
            name = layer.name or (input_layers._name_of(layer.envelope) if layer.envelope is not None else None)
            known_by = keys.get(name or input_names.input_name(index)) or key
            drawn.append(_Drawn(
                None if one_table and count == 1 and index == 0 else name, layer.workspace, layer.fc, layer.frame,
                index, index, len(layers) > 1, feature_edits.NEW_LAYER_KEY if index >= len(done.layers) else known_by,
            ))
        return drawn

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
            return [_Shown(name, None, None, layer, frozenset({name, layer.name})) for name, layer in self._own]
        found: dict = {}
        for ref in self._documents:
            table, layer = self.table_of(ref)
            if layer is None:
                continue
            key = (ref.get("workspace"), table)
            before = found.get(key) or _Shown(table, None, None, layer, frozenset({table, layer.name}))
            found[key] = _Shown(table, before.title or ref.get("title"), before.selects or ref.get("selects"), layer,
                                before.names | {ref.get("title"), *(ref.get("names") or [])})
        return list(found.values())


def _by_table(layers):
    """``(tables, own)``: the layers a map reads by ``(workspace, table)``, and
    each with its first name, in order. A layer is a table of its own name,
    else of the input it came on, ``input_<k>``, then ``input_<k>_<n>``; one
    whose name an earlier layer took is none. ``input_<k>`` also names the one
    named layer of an input (``autkSourcesFrom`` in ``utils/autkInput.ts``)."""
    from utk_curio.sandbox.util import input_names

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
        if len(brought) == 1 and brought[0].name:
            tables.setdefault((brought[0].workspace, input_names.input_name(circle)), brought[0])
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
    is none's, each once: by its title when that means it alone, else by its
    table."""
    def fit(name):
        return [one for one in layers if table(one) == name] or [
            one for one in layers if name is not None and name in one.names]

    meant, names = fit(wanted), {}
    for one in meant or layers:
        if {table(other) for other in fit(one.title)} == {table(one)}:
            names[table(one)] = one.title
        names.setdefault(table(one), table(one))
    return meant, list(names.values())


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
        found, problem = _ids(table.iloc[:, columns.index(key)][kept].tolist())
    if problem is None:
        return key, found
    code, meta = problem
    would_do = [
        name for name, ids, why in _columns(table, kept)
        if why is None and not any(isinstance(value, float) for value in ids)
    ]
    raise _refused(400, code, "the lines have no column of their own ids", key=wanted if key is None else key,
                   columns=would_do[:COLUMNS_NAMED], more=max(0, len(would_do) - COLUMNS_NAMED), **meta)


def check(layers: MapLayers, ask) -> dict:
    """The answer of ``network.check`` (``tools.md``) but for the nodes and the
    results it names: *ask*'s ``layer``, ``key``, ``tolerance``, ``kind`` and
    ``from``, each optional. Every number counts the whole network, whatever
    ``kind`` and ``from`` ask. ``card`` holds what the chat's card says beside
    them: how near two lines run that are one drawn twice (``beside``, in
    metres) and how many lines each of the first :data:`PARTS_TOLD` parts cut
    off from the rest has (``parts``)."""
    import numpy as np
    import shapely

    from utk_curio.sandbox.util import network_check

    tolerance, kind, first = ask.get("tolerance", TOLERANCE), ask.get("kind"), ask.get("from", 1)
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not (
            LEAST_TOLERANCE <= tolerance <= MOST_TOLERANCE):
        raise _refused(400, "bad-read", f"tolerance is a number from {LEAST_TOLERANCE} to {MOST_TOLERANCE}")
    if kind is not None and kind not in network_check.KINDS:
        raise _refused(400, "bad-read", f"kind is one of {', '.join(network_check.KINDS)}")
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise _refused(400, "bad-read", "from is a whole number from 1")

    name, _title, selects, layer, _names = _asked_layer(layers.shown(), ask.get("layer"))
    table, crs = _placed(layer)
    shapes = np.asarray(table.geometry.to_numpy(), dtype=object)
    kept = _with_a_length(shapes)
    shapes = shapes[kept]
    corners = int(shapely.get_num_coordinates(shapes).sum())
    if len(shapes) == 0:
        raise _refused(422, "no-lines", "the layer holds no line with a length")
    if len(shapes) > MOST_LINES or corners > MOST_CORNERS:
        raise _refused(422, "too-large", "the network is larger than a check takes",
                       lines=len(shapes), corners=corners, mostLines=MOST_LINES, mostCorners=MOST_CORNERS)
    key, ids = _key_of(table, kept, ask.get("key"), (layer.key, selects))
    try:
        found = network_check.problems(network_check.Network(shapes, crs), tolerance)
    except network_check.Misplaced:
        raise _refused(422, "misplaced", "the coordinates are no place in the system the layer names") from None
    except network_check.TooDense:
        raise _refused(422, "too-dense", "too many lines lie on each other") from None
    problems = found["problems"]
    listed, further = _page(problems, ids, kind, first)
    counts = Counter(problem["kind"] for problem in problems)
    return {
        "layer": name, "key": key, "selects": selects, "edits": layers.edits, "editsUnmatched": layers.unmatched,
        "tolerance": int(tolerance) if float(tolerance).is_integer() else tolerance,
        "lines": len(shapes), "linesInProblems": found["lines"], "sharedIds": _sharing(ids),
        "counts": {each: counts[each] for each in network_check.KINDS}, "openEnds": found["openEnds"],
        "next": further, "problems": listed,
        "card": {
            "beside": network_check.beside_within(tolerance),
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
        told.update(length=round(problem["length"]), to=ids[problem["to"]], gap=_metres(problem["gap"]),
                    atEdge=problem["atEdge"])
    elif "to" in problem:
        told["to"] = ids[problem["to"]]
        if kind == "end":
            told["metres"] = _metres(problem["metres"])
        elif kind == "duplicate":
            told["metres"] = round(problem["metres"], 1)
    told["at"] = problem["at"]
    return told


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
    holds one ask, ``check`` or ``match``. DuckDB spills in *folder*."""
    asks = [name for name in ("check", "match") if isinstance(options.get(name), dict)]
    if len(asks) != 1:
        raise _refused(400, "bad-read", "a read of a network names a check or a match")
    layers = MapLayers(value, options)
    return check(layers, options["check"]) if asks == ["check"] else match(layers, options["match"], folder)

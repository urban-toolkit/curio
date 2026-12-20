"""A dataflow's Trill and its Yjs doc, each made from the other.

The layout is ``frontend/urban-workflows/src/contracts/dataflowDoc.json``, the
table the canvas's own mapping reads too, so the server and every tab build the
same doc from the same Trill, and the same Trill from the same doc. Each field
``TrillGenerator.generateTrill`` writes has a row in it.

**Keys and values.** A map's keys, and the items of the order arrays
(``nodeOrder``, ``edgeOrder``, ``scenarioOrder``, a node's ``widgetOrder``), are
plain strings: node and edge ids, scenario ids, widget names. Every other value
that is not a shared type is the JSON text of its value, plain strings
included. So a number keeps the form it was written in (``5`` stays an int and
``5.0`` a float, which a Yjs number does not keep), and an object keeps the
order of its keys, which a Yjs map does not keep either.

**Layout 1:**

* ``meta`` (map): the doc's own ``id``, the ``layout`` it was built with, and
  ``scenariosListed`` and ``scenarioSetsListed`` when the Trill lists its
  scenarios, or its scenario sets, even none.
* ``dataflow`` (map): each field of the Trill's ``dataflow`` but its three
  lists and the sections kept outside the doc (``outsideTheDoc``), each under
  its own name.
* ``nodes`` (map by id, each a map) and ``nodeOrder`` (array of ids). A node's
  ``place`` {x, y}, ``size`` {width, height}, ``chip`` {width, height} and ``pin`` {pinned, x, y, width,
  height} are one value each, holding the members the Trill gives; its
  ``content`` is a ``Text``; ``metadata`` is a map with each setting as its own
  key; ``widgets`` (map by name, each a map of ``definition``, the widget but
  its name and value, and ``value``) and ``widgetOrder`` hold
  ``metadata.widgets``; ``sharedSelections`` (map by view, each an agent's
  selection whole as one value) holds ``metadata.sharedSelections``; every
  other field is its own key.
* ``edges`` (map by id, each edge whole as one value) and ``edgeOrder``.
* ``scenarios`` (map by id, each a map with each field as its own key) and
  ``scenarioOrder``; ``scenarioSets`` and ``scenarioSetOrder`` the same for the
  scenario sets, so two tabs that change different sets both land.

A list whose entries cannot each be keyed (an entry that is not an object, or a
missing or repeated id or name) is kept whole, as one value under its Trill
name in the map that would hold its entries. A node's ``metadata``, ``widgets``,
``widgetOrder`` and ``sharedSelections`` are made with the node, so two tabs
never each make one; an empty ``metadata``, ``metadata.widgets`` or
``metadata.sharedSelections`` is written as none, as ``generateTrill`` writes
none of them.

An agent's selection is read from its node's ``sharedSelections`` map alone:
a node, a list of nodes or a metadata held whole reads without any, and a
``metadata.sharedSelections`` that is no object is left out of the doc. The
doc's door puts back what a tab adds to that map or changes in it
(``dataflow_docs``).

Trill comes out in the table's order, then the fields the table does not name,
sorted: a Yjs map has no order of its own, so the same doc always gives the
same text.
"""
from __future__ import annotations

import json
import logging
import math
from typing import Any, Iterable, Optional

from pycrdt import Array, Doc, Map, Text

from utk_curio.common import shared_constants

logger = logging.getLogger(__name__)

#: The doc's layout, shared with the canvas.
LAYOUT = shared_constants.read("dataflowDoc")
#: The Socket.IO event the doc's messages travel in.
EVENT: str = LAYOUT["event"]
#: The event that answers a tab's updates the server queued, once applied.
KEPT_EVENT: str = LAYOUT["keptEvent"]
#: The event that tells a tab of a doc the server built anew since the tab
#: synced it to reload at once.
RELOAD_EVENT: str = LAYOUT["reloadEvent"]
#: The ``dataflow`` sections the server keeps beside the doc, never in it: the
#: dataflow's agents, which a watcher, who receives the doc, does not read.
OUTSIDE_THE_DOC = frozenset(LAYOUT["outsideTheDoc"])

#: The origin of the transaction that builds a doc from Trill.
TRILL_ORIGIN = "trill"

KEY = "@key"
TEXT = "@text"
METADATA = "@metadata"
WIDGETS = "@widgets"
NODES = "@nodes"
EDGES = "@edges"
SCENARIOS = "@scenarios"
SCENARIO_SETS = "@scenarioSets"
SHARED_SELECTIONS = "@sharedSelections"
WHOLE = "@whole"

#: A node's keys for its widgets.
WIDGETS_KEY = "widgets"
WIDGET_ORDER_KEY = "widgetOrder"
#: A node's key for its agents' selections, a map by view.
SHARED_SELECTIONS_KEY = "sharedSelections"
#: A widget's keys.
DEFINITION_KEY = "definition"
VALUE_KEY = "value"

_DATAFLOW: dict = LAYOUT["dataflow"]
_NODE: dict = LAYOUT["node"]
_METADATA: dict = LAYOUT["metadata"]
_WIDGET: dict = LAYOUT["widget"]
_SCENARIO: dict = LAYOUT["scenario"]
_SCENARIO_SET: dict = LAYOUT["scenarioSet"]


def _field_of(table: dict, target: str) -> str:
    """The one field of *table* whose place in the doc is *target*."""
    (name,) = [name for name, place in table.items() if place == target]
    return name


#: The Trill fields that name an entry: a node's and an edge's id, a scenario's
#: and a scenario set's id, a widget's name.
_NODE_ID = _field_of(_NODE, KEY)
_EDGE_ID = _field_of(LAYOUT["edge"], KEY)
_SCENARIO_ID = _field_of(_SCENARIO, KEY)
_SCENARIO_SET_ID = _field_of(_SCENARIO_SET, KEY)
_WIDGET_NAME = _field_of(_WIDGET, KEY)
#: The node fields that hold its code and its settings.
_CONTENT = _field_of(_NODE, TEXT)
#: The node field, and the key of a node's map, that holds its code.
CONTENT = _CONTENT
_NODE_METADATA = _field_of(_NODE, METADATA)
_METADATA_WIDGETS = _field_of(_METADATA, WIDGETS)
_WIDGET_VALUE = _field_of(_WIDGET, VALUE_KEY)
#: The metadata setting that holds a node's agents' selections, by view.
SELECTIONS_FIELD = _field_of(_METADATA, SHARED_SELECTIONS)

#: A node's grouped values: group -> {member: Trill field}.
_GROUPS: dict[str, dict[str, str]] = {}
for _name, _place in _NODE.items():
    if "." in _place:
        _group, _member = _place.split(".", 1)
        _GROUPS.setdefault(_group, {})[_member] = _name

#: Every key the layout gives a node's map. A Trill node field the table does
#: not name takes its own key, which must not be one of these.
NODE_DOC_KEYS = frozenset(
    {place for place in _NODE.values() if not place.startswith("@") and "." not in place}
    | set(_GROUPS) | {_CONTENT, _NODE_METADATA, WIDGETS_KEY, WIDGET_ORDER_KEY, SHARED_SELECTIONS_KEY}
)

#: The Trill ``dataflow`` lists the doc holds entry by entry, and the field
#: that names each entry.
KEYED_LISTS = {
    name: {NODES: _NODE_ID, EDGES: _EDGE_ID, SCENARIOS: _SCENARIO_ID, SCENARIO_SETS: _SCENARIO_SET_ID}[place]
    for name, place in _DATAFLOW.items() if place in (NODES, EDGES, SCENARIOS, SCENARIO_SETS)
}

#: The lists whose entries are each a map with each field as its own key, in
#: a map of their own beside an array that orders them, and the flag of
#: ``meta`` set when the Trill lists them, even none: the scenarios and the
#: scenario sets.
_ENTRY_LISTS = {
    SCENARIOS: {"map": "scenarios", "order": "scenarioOrder", "listed": "scenariosListed",
                "table": _SCENARIO, "key": _SCENARIO_ID},
    SCENARIO_SETS: {"map": "scenarioSets", "order": "scenarioSetOrder", "listed": "scenarioSetsListed",
                    "table": _SCENARIO_SET, "key": _SCENARIO_SET_ID},
}


class DocMappingError(ValueError):
    """A Trill the layout has no place for."""


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------

def encode(value: Any) -> str:
    """*value* as the JSON text the doc holds: what ``JSON.stringify`` writes,
    a number that is not finite as ``null``."""
    try:
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except ValueError:
        return json.dumps(_finite(value), separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    return value


_warned: set[str] = set()


def _warn_once(kind: str, value: Any) -> None:
    if kind not in _warned:
        _warned.add(kind)
        logger.warning("a dataflow doc holds %s, read as it is: %.120r", kind, value)


#: The deepest a value read from the doc nests, arrays and objects or the
#: doc's maps and arrays within one another: what lies deeper, which no
#: writer of Curio's puts there, reads as ``None``, so the dataflow read
#: writes as JSON.
PLAIN_DEPTH = 100


def decode(value: Any) -> Any:
    """The value a doc holds as JSON text. Never raises: a text that is not
    JSON, or that nests too deep to read, is kept as it is, and a value some
    writer put in the doc without its JSON text is read as ``JSON.stringify``
    would write it, the doc's maps and arrays in it read with no recursion,
    however deep they nest (:func:`_plain`)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            _warn_once("a value that is not JSON text", value)
            return value
    if isinstance(value, Text):
        return str(value)
    _warn_once("a value without its JSON text", type(value).__name__ if isinstance(value, (Map, Array)) else value)
    return _plain(value)


def _plain(value: Any) -> Any:
    """*value* as ``JSON.stringify`` would write it, with no recursion: the
    doc's maps and arrays as dicts and lists, a text as its string, each
    whole float as an int, and what nests deeper than :data:`PLAIN_DEPTH`
    as ``None``."""
    out: list = [None]
    stack: list = [(value, out, 0, 0)]
    while stack:
        item, into, place, depth = stack.pop()
        if isinstance(item, Text):
            into[place] = str(item)
        elif isinstance(item, (Map, dict, Array, list, tuple)):
            if depth >= PLAIN_DEPTH:
                into[place] = None
            elif isinstance(item, (Map, dict)):
                keys = list(item.keys())
                held = into[place] = dict.fromkeys(keys)
                stack.extend((item[key], held, key, depth + 1) for key in keys)
            else:
                items = list(item)
                held = into[place] = [None] * len(items)
                stack.extend((element, held, index, depth + 1) for index, element in enumerate(items))
        elif isinstance(item, float) and item.is_integer() and abs(item) < 1e21:
            into[place] = int(item)
        else:
            into[place] = item
    return out[0]


# ---------------------------------------------------------------------------
# Trill to doc
# ---------------------------------------------------------------------------

def new_doc(client_id: Optional[int] = None) -> Doc:
    """An empty doc that any thread may use, one at a time (each open
    dataflow's lock, ``dataflow_docs.py``); its client id *client_id*, when
    given, else a random one."""
    if client_id is None:
        return Doc(allow_multithreading=True)
    return Doc(client_id=client_id, allow_multithreading=True)


def owned(dataflow: dict) -> dict:
    """The part of a Trill ``dataflow`` the doc holds."""
    return {name: value for name, value in dataflow.items() if name not in OUTSIDE_THE_DOC}


def mappable(dataflow: Any) -> bool:
    """Whether the layout has a place for each field of the Trill *dataflow*'s
    nodes: a node field the table does not name, called as a key the layout
    gives a node for something else, has none (:class:`DocMappingError`)."""
    nodes = dataflow.get(_field_of(_DATAFLOW, NODES)) if isinstance(dataflow, dict) else None
    keyed = _keyed(nodes, _NODE_ID)
    if keyed is None:
        return isinstance(dataflow, dict)  # a list that cannot be keyed is held whole
    return not any(
        name not in _NODE and name in NODE_DOC_KEYS for _node_id, node in keyed for name in node
    )


def _keyed(entries: Any, key: str) -> Optional[list[tuple[str, dict]]]:
    """*entries* by their *key*, or ``None`` when they cannot each be keyed."""
    if not isinstance(entries, list):
        return None
    keyed: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        name = entry.get(key)
        if not isinstance(name, str) or name in seen:
            return None
        seen.add(name)
        keyed.append((name, entry))
    return keyed


#: What a write to the file alone puts before the name of a node field the
#: layout gives a node for something else, and of one that starts with it,
#: so a doc of its own holds the node (:func:`escaped`). No key of the
#: layout's starts with it.
ESCAPE = "~"


def escaped(dataflow: Any) -> Any:
    """The Trill *dataflow* with each node field the layout gives a node for
    something else (one :func:`mappable` finds, such as ``place``), and each
    that starts with :data:`ESCAPE`, named with :data:`ESCAPE` before its
    name: a doc holds each node, no two of a node's fields share a name, and
    :func:`unescaped` names them back. *dataflow* is left as it is."""
    return _fields_renamed(dataflow, lambda name: ESCAPE + name if name not in _NODE and (
        name in NODE_DOC_KEYS or name.startswith(ESCAPE)) else name)


def unescaped(dataflow: Any) -> Any:
    """The Trill *dataflow* a doc built from an :func:`escaped` one reads
    back, each node field named back: :data:`ESCAPE` taken off the start of
    each name that has it."""
    return _fields_renamed(dataflow, lambda name: name[len(ESCAPE):] if name.startswith(ESCAPE) else name)


def _fields_renamed(dataflow: Any, rename) -> Any:
    """*dataflow* with each field of each of its nodes named by *rename*, in
    its place."""
    name = _field_of(_DATAFLOW, NODES)
    nodes = dataflow.get(name) if isinstance(dataflow, dict) else None
    if not isinstance(nodes, list):
        return dataflow
    return {**dataflow, name: [
        {rename(field): value for field, value in node.items()} if isinstance(node, dict) else node
        for node in nodes
    ]}


def dataflow_to_doc(dataflow: dict, doc: Doc, *, doc_id: str) -> None:
    """Write the Trill *dataflow* (a spec's ``dataflow`` object) into the empty
    *doc*, which is then named *doc_id*. Raises :class:`DocMappingError` for a
    node field the layout has no place for."""
    if not isinstance(dataflow, dict):
        raise DocMappingError("a dataflow is an object")
    with doc.transaction(origin=TRILL_ORIGIN):
        meta = doc.get("meta", type=Map)
        fields = doc.get("dataflow", type=Map)
        meta["id"] = encode(doc_id)
        meta["layout"] = encode(LAYOUT["layout"])
        for name, value in dataflow.items():
            if name in OUTSIDE_THE_DOC:
                continue
            place = _DATAFLOW.get(name)
            if place == NODES:
                keyed = _keyed(value, _NODE_ID)
                if keyed is None:
                    fields[name] = encode(value)
                    continue
                nodes = doc.get("nodes", type=Map)
                for node_id, node in keyed:
                    nodes[node_id] = _node_map(node)
                doc.get("nodeOrder", type=Array).extend([node_id for node_id, _ in keyed])
            elif place == EDGES:
                keyed = _keyed(value, _EDGE_ID)
                if keyed is None:
                    fields[name] = encode(value)
                    continue
                edges = doc.get("edges", type=Map)
                for edge_id, edge in keyed:
                    edges[edge_id] = encode(edge)
                doc.get("edgeOrder", type=Array).extend([edge_id for edge_id, _ in keyed])
            elif place in _ENTRY_LISTS:
                rules = _ENTRY_LISTS[place]
                keyed = _keyed(value, rules["key"])
                if keyed is None:
                    fields[name] = encode(value)
                    continue
                meta[rules["listed"]] = encode(True)
                entries = doc.get(rules["map"], type=Map)
                for entry_id, entry in keyed:
                    entries[entry_id] = _entry_map(entry, rules["key"])
                doc.get(rules["order"], type=Array).extend([entry_id for entry_id, _ in keyed])
            else:
                fields[name] = encode(value)


def _node_map(node: dict) -> Map:
    entries: dict[str, Any] = {}
    groups: dict[str, dict] = {}
    metadata: Any = {}
    for name, value in node.items():
        place = _NODE.get(name)
        if place == KEY:
            continue
        if place is None:
            if name in NODE_DOC_KEYS:
                raise DocMappingError(
                    f"node {node.get(_NODE_ID)!r} has a field {name!r}, which is a key "
                    "the doc's layout gives a node for something else"
                )
            entries[name] = encode(value)
        elif place == TEXT:
            entries[name] = Text(value) if isinstance(value, str) else encode(value)
        elif place == METADATA:
            metadata = value
        elif "." in place:
            group, member = place.split(".", 1)
            groups.setdefault(group, {})[member] = value
        else:
            entries[place] = encode(value)
    for group, members in groups.items():
        entries[group] = encode(members)
    settings, widgets, order, selections = _metadata_parts(metadata)
    entries[_NODE_METADATA] = settings
    entries[WIDGETS_KEY] = Map(widgets)
    entries[WIDGET_ORDER_KEY] = Array(order)
    entries[SHARED_SELECTIONS_KEY] = Map(selections)
    return Map(entries)


def _metadata_parts(metadata: Any) -> tuple[Any, dict, list, dict]:
    """A node's ``metadata`` as the doc holds it: its settings (a map, or the
    JSON text of a metadata that is no object, kept whole), its widgets by
    name, their order, and its agents' selections, each view's entry as its
    JSON text."""
    widgets: dict[str, Map] = {}
    order: list[str] = []
    selections: dict[str, str] = {}
    if not isinstance(metadata, dict):
        return encode(metadata), widgets, order, selections
    settings: dict[str, Any] = {}
    for name, value in metadata.items():
        place = _METADATA.get(name)
        if place == WIDGETS:
            keyed = _keyed(value, _WIDGET_NAME)
            if keyed is None:
                settings[name] = encode(value)
                continue
            for widget_name, widget in keyed:
                widgets[widget_name] = _widget_map(widget)
            order = [widget_name for widget_name, _ in keyed]
        elif place == SHARED_SELECTIONS:
            if isinstance(value, dict):
                selections = {view: encode(entry) for view, entry in value.items() if isinstance(view, str)}
        else:
            settings[name] = encode(value)
    return Map(settings), widgets, order, selections


def _widget_map(widget: dict) -> Map:
    entries = {DEFINITION_KEY: encode({
        name: value for name, value in widget.items() if name not in (_WIDGET_NAME, _WIDGET_VALUE)
    })}
    if _WIDGET_VALUE in widget:
        entries[VALUE_KEY] = encode(widget[_WIDGET_VALUE])
    return Map(entries)


# ---------------------------------------------------------------------------
# Doc to Trill
# ---------------------------------------------------------------------------

def _keys(value: Any) -> set[str]:
    return set(value.keys()) if isinstance(value, Map) else set()


def _ordered(order: Any, entries: Map) -> list[str]:
    """The keys of *entries* in the order *order* lists them, each once; any
    it does not list come after, sorted."""
    present = _keys(entries)
    seen: set[str] = set()
    ordered: list[str] = []
    for item in order if isinstance(order, Array) else ():
        if isinstance(item, str) and item in present and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered + sorted(present - seen)


def doc_id(doc: Doc) -> Optional[str]:
    """The id *doc* was built with, if it holds one."""
    meta = doc.get("meta", type=Map)
    if "id" not in _keys(meta):
        return None
    value = decode(meta["id"])
    return value if isinstance(value, str) and value else None


def doc_to_dataflow(doc: Doc) -> dict:
    """The Trill ``dataflow`` object *doc* holds, without the sections kept
    outside the doc."""
    meta = doc.get("meta", type=Map)
    fields = doc.get("dataflow", type=Map)
    present = _keys(fields)
    out: dict[str, Any] = {}
    for name, place in _DATAFLOW.items():
        if name in present:
            out[name] = decode(fields[name])
            if place == NODES and isinstance(out[name], list):
                out[name] = [_without_selections(node) for node in out[name]]
        elif place == NODES:
            nodes = doc.get("nodes", type=Map)
            out[name] = [
                _node_out(node_id, nodes[node_id])
                for node_id in _ordered(doc.get("nodeOrder", type=Array), nodes)
            ]
        elif place == EDGES:
            edges = doc.get("edges", type=Map)
            out[name] = [
                _edge_out(edge_id, edges[edge_id])
                for edge_id in _ordered(doc.get("edgeOrder", type=Array), edges)
            ]
        elif place in _ENTRY_LISTS:
            rules = _ENTRY_LISTS[place]
            entries = doc.get(rules["map"], type=Map)
            listed = [
                _entry_out(rules, entry_id, entries[entry_id])
                for entry_id in _ordered(doc.get(rules["order"], type=Array), entries)
            ]
            if listed or (rules["listed"] in _keys(meta) and decode(meta[rules["listed"]]) is True):
                out[name] = listed
    for name in sorted(present - set(_DATAFLOW)):
        out[name] = decode(fields[name])
    return out


def node_ids(doc: Doc) -> frozenset:
    """The ids of the nodes *doc* holds: its map's keys, or, for a list of
    nodes it holds whole, one it cannot key (:func:`_apply_entries`), each id
    an entry of it has."""
    fields = doc.get("dataflow", type=Map)
    name = _field_of(_DATAFLOW, NODES)
    if name not in _keys(fields):
        return frozenset(doc.get("nodes", type=Map).keys())
    whole = decode(fields[name])
    if not isinstance(whole, list):
        return frozenset()
    return frozenset(
        node[_NODE_ID] for node in whole if isinstance(node, dict) and isinstance(node.get(_NODE_ID), str)
    )


def _with_key(field: str, key: str, value: Any) -> Any:
    """An entry kept whole, its *field* the *key* its map names it by."""
    value = decode(value)
    if isinstance(value, dict):
        if field in value:
            value[field] = key
        else:
            value = {field: key, **value}
    return value


def _without_selections(node: Any) -> Any:
    """A node held whole as the doc reads it: without the agents' selections
    its metadata names, which the doc holds in a node's own map alone."""
    metadata = node.get(_NODE_METADATA) if isinstance(node, dict) else None
    if not isinstance(metadata, dict) or SELECTIONS_FIELD not in metadata:
        return node
    return {**node, _NODE_METADATA: _settings_without_selections(metadata)}


def _settings_without_selections(metadata: Any) -> Any:
    """A metadata held whole as the doc reads it: without the agents'
    selections, which the doc holds in a node's own map alone."""
    if not isinstance(metadata, dict) or SELECTIONS_FIELD not in metadata:
        return metadata
    return {name: value for name, value in metadata.items() if name != SELECTIONS_FIELD}


def _node_out(node_id: str, node: Any) -> Any:
    if not isinstance(node, Map):
        return _without_selections(_with_key(_NODE_ID, node_id, node))
    keys = _keys(node)
    groups = {group: decode(node[group]) for group in _GROUPS if group in keys}
    out: dict[str, Any] = {}
    for name, place in _NODE.items():
        if place == KEY:
            out[name] = node_id
        elif place == TEXT:
            if name in keys:
                value = node[name]
                out[name] = str(value) if isinstance(value, Text) else decode(value)
        elif place == METADATA:
            metadata = _metadata_out(node, keys)
            if metadata is not None:
                out[name] = metadata
        elif "." in place:
            group, member = place.split(".", 1)
            members = groups.get(group)
            if isinstance(members, dict) and member in members:
                out[name] = members[member]
        elif place in keys:
            out[name] = decode(node[place])
    for name in sorted(keys - NODE_DOC_KEYS):
        out[name] = decode(node[name])
    return out


def _metadata_out(node: Map, keys: set[str]) -> Any:
    """A node's ``metadata``, or ``None`` when it has none to write. Its
    agents' selections come from the node's own map alone, never from its
    settings."""
    settings = node[_NODE_METADATA] if _NODE_METADATA in keys else None
    if settings is not None and not isinstance(settings, Map):
        return _settings_without_selections(decode(settings))
    present = _keys(settings)
    out: dict[str, Any] = {}
    for name, place in _METADATA.items():
        if place == SHARED_SELECTIONS:
            selections = _selections_out(node, keys)
            if selections:
                out[name] = selections
        elif name in present:
            out[name] = decode(settings[name])
        elif place == WIDGETS:
            widgets = _widgets_out(node, keys)
            if widgets:
                out[name] = widgets
    for name in sorted(present - set(_METADATA)):
        out[name] = decode(settings[name])
    return out or None


def _selections_out(node: Map, keys: set[str]) -> dict:
    """A node's agents' selections, by view, in the order of their views."""
    held = node[SHARED_SELECTIONS_KEY] if SHARED_SELECTIONS_KEY in keys else None
    if not isinstance(held, Map):
        return {}
    return {view: decode(held[view]) for view in sorted(held.keys())}


def _widgets_out(node: Map, keys: set[str]) -> list:
    widgets = node[WIDGETS_KEY] if WIDGETS_KEY in keys else None
    if not isinstance(widgets, Map):
        return []
    order = node[WIDGET_ORDER_KEY] if WIDGET_ORDER_KEY in keys else None
    return [_widget_out(name, widgets[name]) for name in _ordered(order, widgets)]


def _widget_out(name: str, widget: Any) -> Any:
    if not isinstance(widget, Map):
        return _with_key(_WIDGET_NAME, name, widget)
    keys = _keys(widget)
    out: dict[str, Any] = {_WIDGET_NAME: name}
    definition = decode(widget[DEFINITION_KEY]) if DEFINITION_KEY in keys else {}
    if isinstance(definition, dict):
        out.update({
            field: value for field, value in definition.items()
            if field not in (_WIDGET_NAME, _WIDGET_VALUE)
        })
    if VALUE_KEY in keys:
        out[_WIDGET_VALUE] = decode(widget[VALUE_KEY])
    return out


def _edge_out(edge_id: str, edge: Any) -> Any:
    return _with_key(_EDGE_ID, edge_id, edge)


def _entry_out(rules: dict, entry_id: str, entry: Any) -> Any:
    """The Trill of one entry of a list :data:`_ENTRY_LISTS` names: a scenario
    or a scenario set."""
    table = rules["table"]
    if not isinstance(entry, Map):
        return _with_key(rules["key"], entry_id, entry)
    keys = _keys(entry)
    out: dict[str, Any] = {}
    for name, place in table.items():
        if place == KEY:
            out[name] = entry_id
        elif place in keys:
            out[name] = decode(entry[place])
    for name in sorted(keys - set(table.values())):
        out[name] = decode(entry[name])
    return out


# ---------------------------------------------------------------------------
# A change between two Trills, made on a doc
# ---------------------------------------------------------------------------

#: A field a Trill object does not hold.
MISSING = object()


def same(a: Any, b: Any) -> bool:
    """Whether two decoded values are one value: ``5`` and ``5.0`` are two,
    two orders of an object's keys one, and so are two missing fields."""
    if a is MISSING or b is MISSING:
        return a is b
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _field(source: Any, name: str) -> Any:
    return source[name] if isinstance(source, dict) and name in source else MISSING


def _set(entries: Map, key: str, value: Any) -> None:
    """Hold *value* at *key* (``MISSING``: hold nothing there), writing nothing
    when the doc holds it already."""
    if value is MISSING:
        if key in entries:
            del entries[key]
        return
    if key in entries and not isinstance(entries[key], (Map, Array, Text)) and same(decode(entries[key]), value):
        return
    entries[key] = encode(value)


def _merge(entries: Map, key: str, base: Any, target: Any) -> None:
    """*target* at *key* when it differs from *base*: what the doc changed
    since *base* stays where the change leaves it alone."""
    if not same(base, target):
        _set(entries, key, target)


def _replace_text(text: Text, new: str) -> None:
    """Make *text* read *new*, changing only the stretch between what the two
    share at their start and at their end. pycrdt counts a text's places in
    UTF-8 bytes."""
    old = str(text)
    if old == new:
        return
    start, limit = 0, min(len(old), len(new))
    while start < limit and old[start] == new[start]:
        start += 1
    end_old, end_new = len(old), len(new)
    while end_old > start and end_new > start and old[end_old - 1] == new[end_new - 1]:
        end_old -= 1
        end_new -= 1
    at = len(old[:start].encode("utf-8"))
    removed = len(old[start:end_old].encode("utf-8"))
    if removed:
        del text[at:at + removed]
    if end_new > start:
        text.insert(at, new[start:end_new])


def apply_dataflow(doc: Doc, base: dict, target: dict, *, checked: Iterable[str] = (),
                   kept: Optional[list[str]] = None, tied: Iterable[str] = (),
                   standing: Iterable[str] = ()) -> list[str]:
    """Make *doc* carry what changed from *base* to *target*, two Trill
    ``dataflow`` objects (their parts outside the doc are left alone), in the
    transaction the caller holds or in one of its own. What the doc changed
    since *base* stays wherever the change leaves it alone.

    A node's code changes only where the doc still holds *base*'s code; the
    ids of the nodes whose code the doc changed too, and keeps, are returned.
    The metadata of a node *tied* names, its widgets among it, changes only
    where the doc then holds *target*'s code for it: what a writer declares
    with code lands with that code or not at all. Where the doc holds other
    code, a change of that metadata is refused, and the node's id is
    returned too, even where the writer left the code as it was; so is a
    tied node's change that adds a widget of a name the node took since
    (:func:`adds_a_taken_widget`), and one of a node *tied* or *standing*
    names that someone removed since, which stays out. A field of
    the dataflow *checked* names, such as its goal, changes the same way as
    code: only while the doc still holds *base*'s value. The names of those
    the doc changed too, and keeps, are added to *kept*. Only a field the
    doc holds as one value can be checked. Nothing is written where the doc
    holds the value already."""
    refused: list[str] = []
    checked = frozenset(checked)
    tied = frozenset(tied)
    standing = frozenset(standing)
    entry_lists = sorted(name for name in checked if str(_DATAFLOW.get(name, "")).startswith("@"))
    if entry_lists:
        raise ValueError(f"only a field the doc holds as one value can be checked, not {', '.join(entry_lists)}")
    with doc.transaction():
        meta = doc.get("meta", type=Map)
        fields = doc.get("dataflow", type=Map)
        names = [name for name in dict.fromkeys([*base, *target]) if name not in OUTSIDE_THE_DOC]
        for name in names:
            old, new = _field(base, name), _field(target, name)
            if same(old, new):
                continue
            place = _DATAFLOW.get(name)
            if place == NODES:
                nodes = doc.get("nodes", type=Map)
                _apply_entries(
                    fields, name, nodes, doc.get("nodeOrder", type=Array),
                    old, new, key=_NODE_ID, build=_node_map,
                    change=lambda entries, node_id, was, now: _change_node(
                        entries[node_id], node_id, was, now, refused, tied=node_id in tied),
                )
                refused.extend(_named_and_gone(nodes, tied | standing, old, new))
            elif place == EDGES:
                _apply_entries(
                    fields, name, doc.get("edges", type=Map), doc.get("edgeOrder", type=Array),
                    old, new, key=_EDGE_ID, build=encode,
                    change=lambda entries, edge_id, was, now: _set(entries, edge_id, now),
                )
            elif place in _ENTRY_LISTS:
                rules = _ENTRY_LISTS[place]
                _apply_entries(
                    fields, name, doc.get(rules["map"], type=Map), doc.get(rules["order"], type=Array),
                    old, new, key=rules["key"],
                    build=lambda entry, rules=rules: _entry_map(entry, rules["key"]),
                    change=lambda entries, entry_id, was, now, rules=rules: _change_entry(
                        entries, entry_id, was, now, rules),
                )
                _set(meta, rules["listed"], True if isinstance(new, list) else MISSING)
            elif name in checked:
                _change_field(fields, name, old, new, kept)
            else:
                _set(fields, name, new)
    return refused


def _change_field(fields: Map, name: str, was: Any, now: Any, kept: Optional[list[str]]) -> None:
    """*now* at the dataflow's field *name*, as :func:`_change_code` changes
    code: only while the doc still holds *was* there. Otherwise the doc keeps
    its own value, and *name* goes in *kept* unless that value is *now*."""
    held = decode(fields[name]) if name in fields else MISSING
    if not same(held, was):
        if not same(held, now) and kept is not None:
            kept.append(name)  # the doc changed this field too, and keeps it
        return
    _set(fields, name, now)


def _entry_map(entry: dict, key: str) -> Map:
    return Map({field: encode(item) for field, item in entry.items() if field != key})


def _apply_entries(parent: Map, name: str, entries: Map, order: Array, base: Any, target: Any, *,
                   key: str, build, change) -> None:
    """Carry a list's change into the map that holds its entries by *key* and
    the array that orders them. A list kept whole, in *parent* under *name*,
    is held whole as *target* says."""
    old = [] if base is MISSING else _keyed(base, key)
    new = [] if target is MISSING else _keyed(target, key)
    if old is None or new is None or name in parent:
        # A list that cannot be keyed is held whole, and one that can be is
        # held by its entries again: the change takes the whole list.
        for entry_id in list(entries.keys()):
            del entries[entry_id]
        if len(order):
            del order[0:len(order)]
        if new is None:
            _set(parent, name, target)
            return
        _set(parent, name, MISSING)
        for entry_id, entry in new:
            entries[entry_id] = build(entry)
        order.extend([entry_id for entry_id, _ in new])
        return
    was = dict(old)
    now = dict(new)
    before = _ordered(order, entries)
    for entry_id, entry in new:
        if entry_id not in entries:
            if entry_id not in was:
                entries[entry_id] = build(entry)
            # An entry the doc took out since base stays out.
        elif not same(was.get(entry_id, MISSING), entry):
            change(entries, entry_id, was.get(entry_id, {}), entry)
    for entry_id in was:
        if entry_id not in now and entry_id in entries:
            del entries[entry_id]
    present = _keys(entries)
    old_ids, new_ids = [entry_id for entry_id, _ in old], [entry_id for entry_id, _ in new]
    if before == old_ids:
        wanted = [entry_id for entry_id in new_ids if entry_id in present]
    else:
        wanted = [entry_id for entry_id in before if entry_id in present]
        wanted += [entry_id for entry_id in new_ids if entry_id in present and entry_id not in wanted]
    wanted += [entry_id for entry_id in sorted(present) if entry_id not in wanted]
    if list(order) != wanted:
        if len(order):
            del order[0:len(order)]
        order.extend(wanted)


def _change_entry(entries: Map, entry_id: str, was: dict, now: dict, rules: dict) -> None:
    entry = entries[entry_id]
    if not isinstance(entry, Map):
        entries[entry_id] = _entry_map(now, rules["key"])
        return
    for name in dict.fromkeys([*was, *now]):
        if name != rules["key"]:
            _merge(entry, rules["table"].get(name, name), _field(was, name), _field(now, name))


def _change_widget(entries: Map, name: str, was: dict, now: dict) -> None:
    widget = entries[name]
    if not isinstance(widget, Map):
        entries[name] = _widget_map(now)
        return

    def definition(source: dict) -> dict:
        return {field: item for field, item in source.items() if field not in (_WIDGET_NAME, _WIDGET_VALUE)}

    _merge(widget, DEFINITION_KEY, definition(was), definition(now))
    _merge(widget, VALUE_KEY, _field(was, _WIDGET_VALUE), _field(now, _WIDGET_VALUE))


def _change_node(node: Any, node_id: str, was: dict, now: dict, refused: list[str], *, tied: bool = False) -> None:
    """The change from *was* to *now* of the node *node* holds. Its code
    changes as :func:`_change_code` says; *tied*, its metadata changes only
    where the doc then holds *now*'s code, and a change of it is refused
    elsewhere, as a code change is, even where the writer left the code as
    it was. A tied change that adds a widget of a name the node holds by
    then, one someone gave it after the writer read it, is refused too:
    neither its code nor its metadata lands, and the node keeps its own."""
    if not isinstance(node, Map):
        return
    for name in dict.fromkeys([*was, *now]):
        place = _NODE.get(name)
        if place in (KEY, TEXT, METADATA) or (place is not None and "." in place):
            continue
        if place is None and name in NODE_DOC_KEYS:
            raise DocMappingError(
                f"node {node_id!r} has a field {name!r}, which is a key the doc's layout "
                "gives a node for something else"
            )
        _merge(node, place or name, _field(was, name), _field(now, name))
    for group, members in _GROUPS.items():
        old = {member: was[field] for member, field in members.items() if field in was}
        new = {member: now[field] for member, field in members.items() if field in now}
        if not same(old, new):
            _set(node, group, new or MISSING)
    if tied and adds_a_taken_widget(_field(was, _NODE_METADATA), _field(now, _NODE_METADATA),
                                    _metadata_out(node, _keys(node))):
        refused.append(node_id)  # the node took a widget of a name the writer adds, which stays its own
        return
    _change_code(node, node_id, _field(was, _CONTENT), _field(now, _CONTENT), refused)
    if tied and not same(_code_held(node), _field(now, _CONTENT)):
        if node_id not in refused and not same(_field(was, _NODE_METADATA), _field(now, _NODE_METADATA)):
            refused.append(node_id)  # the doc holds other code, which the metadata was not written for
        return
    _change_metadata(node, _field(was, _NODE_METADATA), _field(now, _NODE_METADATA))


def _widget_names(metadata: Any) -> set[str]:
    """The names of the widgets a node's Trill *metadata* lists."""
    if not isinstance(metadata, dict):
        return set()
    return {
        widget[_WIDGET_NAME]
        for name, widgets in metadata.items() if _METADATA.get(name) == WIDGETS and isinstance(widgets, list)
        for widget in widgets if isinstance(widget, dict) and isinstance(widget.get(_WIDGET_NAME), str)
    }


def adds_a_taken_widget(was: Any, now: Any, held: Any) -> bool:
    """Whether a change of a node's Trill metadata from *was* to *now* adds a
    widget of a name *held*, the metadata the node holds, lists: one someone
    gave the node after the writer read it."""
    return bool((_widget_names(now) - _widget_names(was)) & _widget_names(held))


def _named_and_gone(nodes: Map, named: frozenset, base: Any, target: Any) -> list[str]:
    """The nodes *named* (those a write ties, or needs standing) that the
    writer changed from *base* to *target*, two Trill node lists, and that
    the doc no longer holds: someone removed each after the writer read it,
    so nothing of its change landed."""
    if not named:
        return []
    was = dict(_keyed(base, _NODE_ID) or ()) if base is not MISSING else {}
    now = dict(_keyed(target, _NODE_ID) or ()) if target is not MISSING else {}
    return [
        node_id for node_id in sorted(named)
        if node_id in was and node_id in now and not same(was[node_id], now[node_id]) and node_id not in nodes
    ]


def _code_held(node: Map) -> Any:
    """The code the node *node* holds, as a dataflow writes it."""
    held = node[_CONTENT] if _CONTENT in node else MISSING
    return str(held) if isinstance(held, Text) else (decode(held) if held is not MISSING else MISSING)


def _change_code(node: Map, node_id: str, was: Any, now: Any, refused: list[str]) -> None:
    if same(was, now):
        return
    held = node[_CONTENT] if _CONTENT in node else MISSING
    holds = _code_held(node)
    if not same(holds, was):
        if not same(holds, now):
            refused.append(node_id)  # the doc changed this code too, and keeps it
        return
    if now is MISSING:
        del node[_CONTENT]
    elif isinstance(now, str) and isinstance(held, Text):
        _replace_text(held, now)
    elif isinstance(now, str):
        node[_CONTENT] = Text(now)
    else:
        node[_CONTENT] = encode(now)


def _change_metadata(node: Map, was: Any, now: Any) -> None:
    if same(was, now):
        return
    old = {} if was is MISSING else was
    new = {} if now is MISSING else now
    settings = node[_NODE_METADATA] if _NODE_METADATA in node else None
    if not isinstance(old, dict) or not isinstance(new, dict) or not isinstance(settings, Map):
        # A metadata that is no object, here or in the doc, is held whole.
        node[_NODE_METADATA], widgets, order, selections = _metadata_parts(new)
        node[WIDGETS_KEY] = Map(widgets)
        node[WIDGET_ORDER_KEY] = Array(order)
        node[SHARED_SELECTIONS_KEY] = Map(selections)
        return
    if WIDGETS_KEY not in node:
        node[WIDGETS_KEY] = Map()
    if WIDGET_ORDER_KEY not in node:
        node[WIDGET_ORDER_KEY] = Array()
    for name in dict.fromkeys([*old, *new]):
        before, after = _field(old, name), _field(new, name)
        if same(before, after):
            continue
        place = _METADATA.get(name)
        if place == WIDGETS:
            _apply_entries(
                settings, name, node[WIDGETS_KEY], node[WIDGET_ORDER_KEY], before, after,
                key=_WIDGET_NAME, build=_widget_map, change=_change_widget,
            )
        elif place == SHARED_SELECTIONS:
            _change_selections(node, before, after)
        else:
            _set(settings, name, after)


def _change_selections(node: Map, was: Any, now: Any) -> None:
    """The change of a node's agents' selections from *was* to *now*, view by
    view, each entry one value (:func:`_merge`): what the doc changed since
    *was* stays where the change leaves it alone. The node's map of them is
    made when the change sets an entry and the node holds none, as a node
    made before the map was does."""
    old = was if isinstance(was, dict) else {}
    new = now if isinstance(now, dict) else {}
    held = node[SHARED_SELECTIONS_KEY] if SHARED_SELECTIONS_KEY in node else None
    for view in dict.fromkeys([*old, *new]):
        before, after = _field(old, view), _field(new, view)
        if not isinstance(view, str) or same(before, after):
            continue
        if not isinstance(held, Map):
            if after is MISSING:
                continue
            node[SHARED_SELECTIONS_KEY] = Map()
            held = node[SHARED_SELECTIONS_KEY]
        _set(held, view, after)


# ---------------------------------------------------------------------------
# The agents' selections at the doc's door
# ---------------------------------------------------------------------------

def selections_held(doc: Doc) -> dict[str, dict[str, Optional[str]]]:
    """The agents' selections each node of *doc* holds in its map, the one
    place a read takes them from, by node id and view: each entry's JSON
    text, or ``None`` for a value held there without it."""
    out: dict[str, dict[str, Optional[str]]] = {}
    nodes = doc.get("nodes", type=Map)
    for node_id in list(nodes.keys()):
        node = nodes[node_id]
        held = node[SHARED_SELECTIONS_KEY] if isinstance(node, Map) and SHARED_SELECTIONS_KEY in node else None
        if isinstance(held, Map) and len(held):
            out[str(node_id)] = {str(view): value if isinstance(value, str) else None
                                 for view, value in held.items()}
    return out


def put_selections(doc: Doc, back: Iterable[tuple[str, str, Optional[str]]]) -> None:
    """Hold each ``(node id, view, text)`` of *back* in that node's map of
    its agents' selections, as :func:`selections_held` read the doc: *text*
    at *view*, or, for ``None``, no entry there."""
    nodes = doc.get("nodes", type=Map)
    for node_id, view, text in back:
        held = nodes[node_id][SHARED_SELECTIONS_KEY]
        if text is not None:
            held[view] = text
        elif view in held:
            del held[view]

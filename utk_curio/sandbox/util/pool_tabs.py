"""The tabs of a Data Pool, for a run of a node that goes by them.

A pool shows each table, layer and raster its inputs hold as a tab of its own,
and a map below it calls the ones with no name of their own ``input_0``,
``input_1`` and so on, by their place among them. A table with no rows has its
place there too, though the pool shows no tab for it, so a filter that empties
one gives no other its number. A Map Editor's edit, a Data Export's part and an
Autark node's data section call a table so too. Of inputs of one table each, the
list of them, which any node reads, counts as the page counts. Once an input may
hold several, a run of one of these nodes gets the tabs in their place
(``stored_inputs.POOL_TABS``).

The page's half of the rule is ``utils/inputTabs.ts`` with
``utils/poolNumbers.ts``. The cases of ``hook/dataPoolHandOn.cases.json`` hold
the two together: a pool's tabs there, what such a node receives here.
"""
from __future__ import annotations

from typing import NamedTuple, Optional

from utk_curio.sandbox.util import stored_inputs
from utk_curio.sandbox.util.stored_inputs import Gathered, OneTab, PoolInputs, PoolsLayers, PoolTabs, leaves

_FRAMES = ("geodataframe", "dataframe")


class _Tab(NamedTuple):
    """What an input gives a tab of its pool: the *item*, the *way* to it in
    the inputs (:func:`at`), and the *key* a dict has it under, which names it
    there."""

    item: object
    way: tuple = ()
    key: Optional[str] = None


def first(value):
    """The first tab, a chart's, of the Data Pool whose inputs *value* is as a
    read gets them, with rows or without."""
    inputs = value[0] if isinstance(value, list) and value and isinstance(value[0], PoolInputs) else [value]
    return _as_the_page_hands_it(_tabs_of(Gathered(inputs))[0])


def in_place(value, views: list):
    """*value*, what a run read of its request's list or of one circle, with
    the tabs of each Data Pool in it in the place of the pool's inputs, and
    each list a view gathered as a plain list, which is added to *views*."""
    if isinstance(value, OneTab):
        return _the_one_shown(value)
    if isinstance(value, PoolInputs):
        return counted(value)
    if isinstance(value, Gathered) or (isinstance(value, list) and any(isinstance(one, Gathered) for one in value)):
        plain = [in_place(one, views) for one in value]
        if isinstance(value, Gathered):
            views.append(plain)
        return plain
    return value


def counted(inputs):
    """What a node that goes by its tabs gets of a Data Pool of *inputs*: the
    list of them all (:class:`stored_inputs.PoolTabs`). A pool of one input
    hands it on as it came, a dict by its keys among them, unless it is a list
    with a value in it, of which the pool makes no tab, before a table with no
    name of its own: its number is then another than its place in the list."""
    if len(inputs) > 1 or isinstance(inputs[0], Gathered):
        return _listed(_tabs_of(inputs), _as_any_node_reads(inputs))
    [value] = inputs
    tabs = _tabs_of(value)
    if not isinstance(value, list) or all(
        tab.way == (number,) or _name_of(tab.item) for number, tab in enumerate(tabs) if tab.way
    ):
        return PoolsLayers(value) if isinstance(value, list) and any(map(_collection, value)) else value
    return _listed(tabs, value)


def of_layers(layers: PoolsLayers) -> PoolTabs:
    """The tabs of the pool whose only input is *layers*, each as its frame."""
    return _listed(_tabs_of(layers), layers)


def _listed(tabs, came) -> PoolTabs:
    """*tabs*, each as the page hands it on, with where it is in *came*."""
    handed = stored_inputs.as_of_a_wrapper([_as_the_page_hands_it(tab) for tab in tabs])
    return PoolTabs(handed, came, [tab.way for tab in tabs])


def _the_one_shown(inputs):
    """The one tab a Data Pool of *inputs* shows, by itself: the only one with
    rows. With several, or none, the list of them, or of the inputs."""
    shown = [_as_the_page_hands_it(tab) for tab in _tabs_of(Gathered(inputs)) if _has_rows(tab.item)]
    return shown[0] if len(shown) == 1 else shown or list(leaves(inputs))


def _as_any_node_reads(inputs) -> list:
    """*inputs*, those a circle gathers, as the plain list of them."""
    return [_as_any_node_reads(one) if isinstance(one, Gathered) else one for one in inputs]


def held_in(value):
    """``(key, item)`` of each thing that *value*, a tuple, a list, a dict that
    holds frames or an Autark node's wrapper, holds, in the order a page counts
    them, *key* its key or its position there; None for one thing by itself."""
    from utk_curio.sandbox.util import input_layers, rasters

    if isinstance(value, (tuple, list)):
        return list(enumerate(value))
    if stored_inputs.is_outputs_wrapper(value):  # one that names other outputs, which only a node's one input reads
        return list(enumerate(value["data"]))
    if input_layers._keyed_layers(value) is not None:
        return [(key, value[key]) for key in rasters.page_order(value)]
    return None


def at(value, way):
    """What *value* holds at *way*, the keys and positions that lead to it, one
    after another (:func:`held_in`)."""
    for key in way:
        value = (value["data"] if stored_inputs.is_outputs_wrapper(value) else value)[key]
    return value


def with_at(value, way, item):
    """*value* with *item* at *way* (:func:`at`), in the shape it has: a copy of
    each list, tuple and dict on the way."""
    if not way:
        return item
    key, *further = way
    if stored_inputs.is_outputs_wrapper(value):
        return {**value, "data": with_at(value["data"], way, item)}
    if isinstance(value, dict):
        return {**value, key: with_at(value[key], further, item)}
    held = list(value)
    held[key] = with_at(held[key], further, item)
    return tuple(held) if isinstance(value, tuple) else held


def _tabs_of(value) -> list:
    """The tabs the input *value* gives its pool, those of tables with no rows
    among them: what a tuple, a dict of frames or an Autark node's wrapper
    holds, and the tables, layers and rasters of a list; else the input
    itself."""
    if isinstance(value, Gathered):
        return [tab._replace(way=(place, *tab.way)) for place, one in enumerate(value) for tab in _tabs_of(one)]
    held = held_in(value) or []
    if isinstance(value, list) and not any(map(stored_inputs.of_a_wrapper, value)):
        held = [(place, item) for place, item in held if _is_layer(item)]
    elif stored_inputs.is_outputs_wrapper(value):
        held = [(place, item) for place, item in held if item]
    keyed = isinstance(value, dict) and not stored_inputs.is_outputs_wrapper(value)
    return [_Tab(item, (key,), str(key) if keyed else None) for key, item in held] or [_Tab(value)]


def _collection(item):
    """The FeatureCollection of a layer a list holds, an Autark data node's
    record or an envelope, else None."""
    if not isinstance(item, dict) or item.get("dataType", "geodataframe") != "geodataframe":
        return None
    held = item.get("data" if "dataType" in item else "geojson")
    return held if isinstance(held, dict) and held.get("type") == "FeatureCollection" else None


def _is_layer(item) -> bool:
    """Whether *item*, of a list, is a tab of its own: a table, a raster or a
    layer, and no value."""
    from utk_curio.sandbox.util.parsers import _is_frame_or_raster

    return _is_frame_or_raster(item) or _collection(item) is not None or (
        isinstance(item, dict) and item.get("dataType") in ("dataframe", "raster")
    )


def _has_rows(item) -> bool:
    """Whether a pool shows a tab for *item*: anything but a table or a layer
    with no rows, or one named by its output alone, whose rows the page does
    not read (``hasRows`` in ``utils/inputTabs.ts``)."""
    import pandas as pd

    from utk_curio.sandbox.util import codec

    if isinstance(item, pd.DataFrame):
        return len(item) > 0 and (len(item.columns) > 0 or bool(codec.index_levels(item)[0]))
    collection = _collection(item)
    if collection is not None:
        return bool(collection.get("features"))
    if isinstance(item, dict) and item.get("dataType") in _FRAMES:
        columns = item.get("data")
        return bool(columns) and bool(next(iter(columns.values())) if isinstance(columns, dict) else columns)
    return True


def _name_of(item):
    """The name the page calls the tab *item* by, or None for one it numbers."""
    if isinstance(item, dict):
        return item.get("layerName" if "dataType" in item else "name")
    return stored_inputs.shown_name(item)


def _as_the_page_hands_it(tab):
    """The *tab* as a run reads the one the page hands on: a layer of an Autark
    node's list as its frame, and a table or a raster of a dict under the name
    its key gives it there."""
    item, _way, key = tab
    if isinstance(item, dict) and "dataType" not in item and _collection(item) is not None:
        layer = {"dataType": "geodataframe", "data": item["geojson"], "layerName": item.get("name"), "layerType": item.get("type"),
                 "workspace": item.get("workspace")}
        return stored_inputs.read_element({name: held for name, held in layer.items() if held})
    if isinstance(item, dict) and item.get("dataType") in _FRAMES:
        return stored_inputs.read_element(item)
    if key is None:
        return item
    own = getattr(item, "__dict__", {}).get("metadata")
    own = own if isinstance(own, dict) else {}
    if hasattr(item, "columns"):
        # A copy, which shares its rows: the one in the dict keeps no name of its key.
        item = item.copy(deep=False)
        if own:
            item.__dict__["metadata"] = own
    return stored_inputs.keep_layer_identity(item, {**own, "layerName": key})

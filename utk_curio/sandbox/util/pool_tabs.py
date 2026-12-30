"""The tabs of a Data Pool, for a run of a node that goes by them.

A pool shows each table, layer and raster its inputs hold as a tab of its own,
but a table with no rows, and hands the tabs on: a map below it calls the ones
with no name of their own ``input_0``, ``input_1`` and so on, by their place
among them. A Map Editor's edit, a Data Export's part and an Autark node's data
section call a table so too, so a run of one of these gets the tabs
(``stored_inputs.POOL_TABS``), not the pool's inputs: it then counts what the
page counts.

The page's half of the rule is ``utils/inputTabs.ts`` with
``hook/useTableData.ts``. The cases of ``hook/dataPoolHandOn.cases.json`` hold
the two together: a pool's tabs there, what such a node receives here.
"""
from __future__ import annotations

from typing import NamedTuple, Optional

from utk_curio.sandbox.util import stored_inputs
from utk_curio.sandbox.util.stored_inputs import Gathered, PoolInputs, leaves

_FRAMES = ("geodataframe", "dataframe")


class _Tab(NamedTuple):
    """What an input gives a tab of its pool: the *item*, its *place* in the
    input, and the *key* a dict has it under, which names it there."""

    item: object
    place: int = 0
    key: Optional[str] = None


def first(value):
    """The first tab, a chart's, of the Data Pool whose inputs *value* is as a
    read gets them; with no row in any, the first of what they hold."""
    inputs = value[0] if isinstance(value, list) and value and isinstance(value[0], PoolInputs) else [value]
    tabs = [tab for one in inputs for tab in _tabs_of(one)]
    return _as_the_page_hands_it(next((tab for tab in tabs if _has_rows(tab.item)), tabs[0]))


def in_place(value):
    """*value*, what a run read of its request's list or of one circle, with
    the tabs of each Data Pool in it in the place of the pool's inputs, and
    each list a view gathered as a plain list."""
    if isinstance(value, PoolInputs):
        return shown(value)
    if isinstance(value, Gathered) or (isinstance(value, list) and any(isinstance(one, Gathered) for one in value)):
        return [in_place(one) for one in value]
    return value


def shown(inputs):
    """What a node that goes by its tabs gets of a Data Pool of *inputs*: the
    list of them, one tab by itself, and with no row in any, the inputs as they
    were read. A pool of one input hands it on as it came, a dict by its keys
    among them, unless its tabs give a table another number (:func:`_of_one`)."""
    if len(inputs) == 1 and not isinstance(inputs[0], Gathered):
        return _of_one(inputs[0])
    tabs = [_as_the_page_hands_it(tab) for one in inputs for tab in _tabs_of(one) if _has_rows(tab.item)]
    if len(tabs) == 1:
        return tabs[0]
    return stored_inputs.as_of_a_wrapper(tabs) if tabs else list(leaves(inputs))


def _of_one(value):
    """*value*, a pool's one input, without what the pool makes no tab of when
    that changes the number of a table with no name of its own: one with no
    rows, or a value in a list, before it. Else the same object."""
    if not isinstance(value, (tuple, list)):
        return value  # each layer of a dict goes by its key
    kept = [tab for tab in _tabs_of(value) if _has_rows(tab.item)]
    if all(tab.place == number or _name_of(tab.item) for number, tab in enumerate(kept)):
        return value
    if len(kept) == 1:
        return _as_the_page_hands_it(kept[0])
    return type(value)(stored_inputs.as_of_a_wrapper([tab.item for tab in kept]))


def _tabs_of(value) -> list:
    """The tabs the input *value* gives its pool, tables with no rows among
    them: what a tuple, a dict of frames or an Autark node's wrapper holds, and
    the tables, layers and rasters of a list; else the input itself."""
    from utk_curio.sandbox.util import input_layers, rasters

    if isinstance(value, Gathered):
        return [tab for one in value for tab in _tabs_of(one)]
    tabs: list = []
    if input_layers._keyed_layers(value) is not None:
        tabs = [_Tab(value[key], place, str(key)) for place, key in enumerate(rasters.page_order(value))]
    elif stored_inputs.is_outputs_wrapper(value):  # one that names other outputs, which only a node's one input reads
        tabs = [_Tab(item, place) for place, item in enumerate(value["data"]) if item]
    elif isinstance(value, (tuple, list)):
        whole = isinstance(value, tuple) or any(map(stored_inputs.of_a_wrapper, value))
        tabs = [_Tab(item, place) for place, item in enumerate(value) if whole or _is_layer(item)]
    return tabs or [_Tab(value)]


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
    """Whether a pool makes a tab of *item*: anything but a table or a layer
    with no rows, or one named by its output alone, whose rows the page does
    not read (``withRows`` in ``utils/inputTabs.ts``)."""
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
    item, _place, key = tab
    if isinstance(item, dict) and "dataType" not in item and _collection(item) is not None:
        layer = {"dataType": "geodataframe", "data": item["geojson"], "layerName": item.get("name"), "layerType": item.get("type"),
                 "workspace": item.get("workspace")}
        return stored_inputs.read_element({name: held for name, held in layer.items() if held})
    if isinstance(item, dict) and item.get("dataType") in _FRAMES:
        return stored_inputs.read_element(item)
    if key is None:
        return item
    own = getattr(item, "__dict__", {}).get("metadata")
    return stored_inputs.keep_layer_identity(item, {**(own if isinstance(own, dict) else {}), "layerName": key})

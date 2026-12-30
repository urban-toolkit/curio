"""What a node's input reads as, from the value its output is stored as.

One rule, which both runners follow: in process (``worker.execute_code`` and
``execute_js_code``), and in an isolated child, whose parent stages the value
(``util/staging.py``) and whose ``child.rebuild_input`` reads it here.

- A stored value that is one envelope of a frame, ``{dataType:
  'geodataframe' | 'dataframe', data}``, as an Autark node hands on one layer
  (``persistLayersToBackend`` in ``adapters/node/autkLayerMaterialize.ts``),
  reads as that frame, whatever data type the request names.
- One that is an ``outputs`` wrapper, ``{dataType: 'outputs', data: [...]}``,
  as an Autark node hands on several layers, reads as the list of what it
  holds, whatever data type the request names.
- Anything else reads as it is stored: an Autark data node's layer array
  (``[{name, type, geojson}]``), a dict a node returned.

A frame read from an envelope keeps the envelope's ``layerName``,
``layerType`` and ``workspace`` in its ``metadata`` (:func:`keep_layer_identity`),
beside the label of the bundle part it was read from, and is in the
coordinate system its FeatureCollection names. A JavaScript node gets it as
the FeatureCollection ``js_inputs.to_js_value`` writes, under its layer name.

A wrapper's elements are read one by one: an inline envelope as the value it
holds, and a reference to another output (``{path}``, or a bare artifact id)
as that output reads. A wrapper reads the outputs it names only when it is the
node's one input, whose names the backend checks before the run
(``node_exec.wrapped_input_names``); on one of several circles, or named or
held by another wrapper, a wrapper that names outputs reads as it is stored.

A node's several inputs reach the sandbox as one bundled input, the list of
their references and inline values, or its text (``str()`` of that list), which
:func:`read_bundle` reads as the Python literal it is, never as an expression.
Text that is not a literal fails the node with :data:`NOT_A_LITERAL`. An
element of that list, the request's own, can be inputs gathered on one circle,
as a Data Pool or a Simple View of several hands them on: it reads as the list
of them, each as an input of its own, at any depth (:func:`request_list`). A
node that goes by the tables, layers or tabs its input holds gets a Data Pool's
tabs in their place, which its request says (:data:`POOL_TABS`), and one that
reads one table, the pool's one tab (:data:`POOL_TAB`).
"""
from __future__ import annotations

import threading


def is_frame_envelope(value) -> bool:
    """Whether *value* is one envelope of a frame: a geodataframe's ``data``
    a FeatureCollection, a dataframe's its columns or its rows."""
    if not isinstance(value, dict) or "data" not in value:
        return False
    data = value["data"]
    if value.get("dataType") == "geodataframe":
        return isinstance(data, dict) and isinstance(data.get("features"), list)
    if value.get("dataType") == "dataframe":
        return isinstance(data, (dict, list))
    return False


def is_outputs_wrapper(value) -> bool:
    """Whether *value* is an ``outputs`` wrapper: several values in one."""
    return isinstance(value, dict) and value.get("dataType") == "outputs" and isinstance(value.get("data"), list)


def is_ref(item) -> bool:
    """Whether *item*, an element of a wrapper, names another output: a
    ``{path}`` dict or a bare artifact id."""
    return isinstance(item, str) or (isinstance(item, dict) and "path" in item)


def ref_name(item):
    """The output the reference *item* names."""
    return item["path"] if isinstance(item, dict) else item


def names_outputs(value) -> bool:
    """Whether *value* is a wrapper that names other outputs, itself or in a
    wrapper it holds."""
    held = [value]
    while held:
        wrapper = held.pop()
        if is_outputs_wrapper(wrapper):
            if any(is_ref(item) for item in wrapper["data"]):
                return True
            held.extend(wrapper["data"])
    return False


#: The most levels that the inputs gathered on a node's circles are gathered
#: in, a Data Pool's of Data Pools' and so on, and the most inputs they are in
#: all, with those on circles of their own, for a run to read them
#: (:func:`gathered_problem`).
GATHERED_LEVELS = 16
GATHERED_INPUTS = 1000


#: The data type a request gives what a Data Pool gathered, in the place of
#: ``outputs``, or its one stored output, in the place of that one's own, when
#: the node goes by the tables, layers or tabs its input holds and one of the
#: inputs may hold several: the node gets the pool's tabs (``pool_tabs``), not
#: the pool's inputs. Inputs of one table each are the pool's tabs already.
POOL_TABS = "tabs"
#: The same for a node that reads one table, a Data Summary: it gets the one tab
#: the pool shows, that of the only table with rows, by itself.
POOL_TAB = "tab"
#: The two of them, which name what a Data Pool gathered or its one output.
OF_A_POOL = (POOL_TABS, POOL_TAB)
#: The data types of the inputs gathered on one circle.
LISTS_INPUTS = ("outputs", *OF_A_POOL)


class Gathered(list):
    """Inputs gathered on one circle, in circle order: an element of a run's
    own list (:func:`request_list`), and what was read of it, until the node's
    code gets it as a plain list."""

    #: What the isolated child is told of the list (``protocol.py``).
    container = "gathered"


class PoolInputs(Gathered):
    """Those a Data Pool gathered, for a node that goes by its tabs
    (:data:`POOL_TABS`), until ``input_names.split_inputs`` gives the node the
    tabs in their place."""

    container = POOL_TABS


class OneTab(PoolInputs):
    """The same, for a node that reads the pool's one tab (:data:`POOL_TAB`)."""

    container = POOL_TAB


#: The list each data type's inputs are.
GATHERED_AS = dict(zip(LISTS_INPUTS, (Gathered, PoolInputs, OneTab)))


class PoolTabs(list):
    """A Data Pool's tabs as a node that goes by them gets them: each in its
    place, those with no rows among them. A Map Editor hands them on in the
    shape *came*, the pool's inputs as any other node reads them, in which
    *places* says where each tab is, by the keys and the positions that lead to
    it (``pool_tabs.at``)."""

    def __init__(self, tabs, came, places):
        super().__init__(tabs)
        self.came, self.places = came, places


class PoolsLayers(list):
    """The layers an Autark node loaded, a Data Pool's only input, as they came:
    a Map Editor hands them on so, and a Data Export writes them as the tabs the
    pool shows (``pool_tabs.of_layers``)."""


def _gathers(item) -> bool:
    """Whether *item*, an element of a run's own list, is inputs gathered on
    one circle, as a Data Pool or a Simple View of several hands them on: an
    envelope of one of :data:`LISTS_INPUTS` that names no stored output that
    holds them, as ``node_exec._element_ref`` tells it."""
    return isinstance(item, dict) and item.get("dataType") in LISTS_INPUTS and not any(
        isinstance(item.get(key), str) and item[key].strip() for key in ("path", "filename")
    )


def gathered_problem(elements):
    """Why a run cannot read the inputs gathered on its circles, among
    *elements*, its own list, in words; None when it can."""
    pending = [(item, 1) for item in elements if _gathers(item)]
    inputs = len(elements) - len(pending)
    while pending:
        item, level = pending.pop()
        if not isinstance(item.get("data"), list):
            return "what is gathered on one of its circles is not a list of inputs"
        if level > GATHERED_LEVELS:
            return f"its inputs are gathered in more than {GATHERED_LEVELS} levels, one inside another"
        inputs += len(item["data"])
        if inputs > GATHERED_INPUTS:
            return f"more than {GATHERED_INPUTS} inputs are gathered on its circles"
        pending.extend((held, level + 1) for held in item["data"] if _gathers(held))
    return None


def request_list(elements) -> list:
    """*elements*, the list a run's request carries of its inputs, with those
    gathered on one circle as :class:`Gathered` ones, at any depth. Raises
    ``KeyError`` with :func:`gathered_problem`'s words when they cannot be
    read. Only a request's own list is read so: a stored wrapper's elements
    are read as :func:`read_stored` reads them."""
    problem = gathered_problem(elements)
    if problem is not None:
        raise KeyError(problem)

    def read(items):
        return [GATHERED_AS[item["dataType"]](read(item["data"])) if _gathers(item) else item for item in items]

    return read(elements)


def leaves(elements):
    """Each input of *elements*, a list :func:`request_list` gave, in order,
    those gathered on one circle in their place."""
    for item in elements:
        if isinstance(item, Gathered):
            yield from leaves(item)
        else:
            yield item


#: The lists this thread's node was handed of what a view gathered, on a circle
#: or for another view, by their ``id`` alone, which keeps none in memory.
_handed = threading.local()


def tell_gathered(*values) -> None:
    """Say that *values* are those lists, the only ones the node about to run
    has (``input_names.split_inputs``)."""
    _handed.gathered = {id(value) for value in values}


def was_gathered(value) -> bool:
    """Whether *value* is one of those lists, and no list a node returned: a map
    numbers a view's inputs, as it numbers its own circles, and the items of the other."""
    return isinstance(value, list) and id(value) in getattr(_handed, "gathered", ())


def wrapper_refs(value):
    """What a node's one input whose output is stored as *value* reads
    beside it: None for a value that is no ``outputs`` wrapper
    (:func:`is_outputs_wrapper`); else ``{"refs", "rasters", "places"}``: the
    output each element names (:func:`ref_name`), None for one the wrapper
    holds itself, or no refs at all for a wrapper that names none
    (:func:`names_outputs`); whether an element it holds itself holds a
    Python node's raster (:func:`python_rasters`); and, of each element that
    is itself such a raster, the output and the part it was read from
    (:func:`raster_place`). One such raster with no wrapper around it, as an
    Autark node hands on one layer alone, has that and no refs. The sandbox
    server tells it without holding a large wrapper's value
    (``staging._wrapper_refs``, through the read ``json.wrapper``)."""
    if not is_outputs_wrapper(value):
        place = raster_place(value)
        return None if place is None else {"refs": [], "rasters": False, "places": [list(place)]}
    data = value["data"]
    places = [raster_place(item) for item in data]
    return {
        "refs": [ref_name(item) if is_ref(item) else None for item in data] if names_outputs(value) else [],
        "rasters": any(not is_ref(item) and bool(python_rasters(item)) for item in data),
        "places": [list(place) for place in places if place is not None],
    }


#: The attribute of a frame that holds the name its envelope gives it
#: (``layerName``). No store keeps it.
_SHOWN_NAME = "_curio_shown_name"


def shown_name(value):
    """The name a map shows the layer *value* by, a frame: its envelope's
    (:func:`keep_layer_identity`). None for a table a node stored, which a map
    calls by its place, ``input_<k>``, whatever name the table gives itself
    (``metadata``)."""
    return getattr(value, "__dict__", {}).get(_SHOWN_NAME)


#: The attribute of a frame that says a wrapper held it. No store keeps it.
_OF_A_WRAPPER = "_curio_of_a_wrapper"


def of_a_wrapper(value) -> bool:
    """Whether *value*, a frame, was read from an ``outputs`` wrapper, which
    reads as a list (:func:`read_stored`): a map gives each table a wrapper
    holds a place, and in a list a Python node returned none to a table
    without shapes."""
    return _OF_A_WRAPPER in getattr(value, "__dict__", {})


def as_of_a_wrapper(values: list) -> list:
    """*values*, a wrapper's or a Data Pool's tabs, which it hands on as one,
    each table told so (:func:`of_a_wrapper`)."""
    for one in values:
        if hasattr(one, "__dict__"):
            one.__dict__[_OF_A_WRAPPER] = True
    return values


def keep_layer_identity(value, envelope):
    """A layer an Autark node handed on keeps its name, its layer type and the
    workspace it is in, a table's and a raster's alike.

    Its envelope names them (``layerName``, ``layerType``, and ``workspace``
    for a table in another workspace than autk-db's default one); the frame,
    or the rasterio dataset a raster becomes (``rasters.rasters_for_python``),
    keeps them where Curio keeps a frame's own (``metadata``, which
    ``parseOutput`` hands on), so a node can tell an Autark node's layers
    apart, as the Map Editor node does to edit one of them (#662) and a layer
    chip does to read one (``input_layers.curio_layer``), and a node it hands
    the frame to loads it in its workspace. A frame that already has a name
    keeps it, and one read from a bundle keeps its part's label. The name its
    envelope gives it is told by :func:`shown_name` in every case.
    """
    from utk_curio.sandbox.util.codec import is_geospatial_frame, part_label_only
    from utk_curio.sandbox.util.rasters import is_dataset

    name = envelope.get("layerName")
    if not isinstance(name, str) or not name or not (is_geospatial_frame(value) or is_dataset(value)):
        return value
    value.__dict__[_SHOWN_NAME] = name
    meta = getattr(value, "metadata", None)
    if isinstance(meta, dict) and meta.get("name"):
        return value
    kept = {"name": name}
    for key in ("layerType", "workspace"):
        if isinstance(envelope.get(key), str) and envelope[key]:
            kept[key] = envelope[key]
    value.__dict__["metadata"] = {**kept, **(part_label_only(meta) or {})}
    return value


def _in_declared_crs(value, envelope):
    """*value*, a frame read from *envelope*, in the coordinate system its
    FeatureCollection names by its authority code, when it has none of its
    own (``geo_open.in_authority_crs``). Set in place, so the frame keeps its
    ``metadata``; an unknown name leaves the rows without one."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.codec import is_geospatial_frame
    from utk_curio.sandbox.util.input_layers import _crs_named_by

    declared = _crs_named_by(envelope.get("data"))
    if declared and is_geospatial_frame(value) and value.crs is None:
        geo_open.in_authority_crs(value, declared, inplace=True)
    return value


def python_rasters(item) -> list:
    """The envelopes of a Python node's raster that *item*, an inline element
    of a wrapper, holds: *item* itself or one in an ``outputs`` or ``list``
    envelope it holds, as ``parseInput`` reads them. A Data Pool hands such a
    raster on naming the output it was read from and its part there
    (``artifact``, ``part``), which it is read from
    (``staging.stage_outputs_list``) and which the backend checks as it
    checks a run's inputs (``node_exec.inline_raster_names``)."""
    if not isinstance(item, dict):
        return []
    data = item.get("data")
    if item.get("dataType") == "raster":
        return [item] if isinstance(data, str) else []
    if item.get("dataType") in ("outputs", "list") and isinstance(data, list):
        return [found for element in data for found in python_rasters(element)]
    return []


def raster_place(item):
    """``(output, part)``, the output *item* was read from and its part there
    (``staging.raster_source``), when *item*, a value or an element of a
    wrapper, is itself a Python node's raster (:func:`python_rasters`), or
    names one and holds no data, as an Autark node hands on an output that is
    one raster; the part is None for such an output. None for anything else: a
    raster inside another value, one that names no output, and one whose part
    is no place in it."""
    if not isinstance(item, dict) or is_ref(item) or item.get("dataType") != "raster":
        return None
    if "data" in item and not python_rasters(item):
        return None
    from utk_curio.sandbox.util.staging import raster_source

    try:
        artifact, part, _where = raster_source(item)
    except KeyError:
        return None
    return None if part is not None and part < 0 else (artifact, part)


#: What an input fails with when an output read from the store holds a
#: Python node's raster by its name (:func:`refuse_rasters_by_name`).
STORED_RASTER_BY_NAME = "an output this input reads holds a raster by its name"

#: What an input fails with when an envelope in it, such as a list's, holds an
#: output's name where a value should be (``parsers.parseInput``).
NAME_FOR_A_VALUE = "it holds the name of an output where a value should be"


def refuse_rasters_by_name(elements) -> None:
    """Raise ``KeyError(STORED_RASTER_BY_NAME)`` when one of *elements*, a
    wrapper's elements read from the store, holds a Python node's raster
    (:func:`python_rasters`) rather than naming an output (:func:`is_ref`).
    A raster held inline is read from the output its ``artifact`` names in a
    request's list (``staging.stage_outputs_list``, :func:`raster_from_output`).
    :func:`read_stored` and ``runner._build_input_spec`` call it."""
    for item in elements:
        if not is_ref(item) and python_rasters(item):
            raise KeyError(STORED_RASTER_BY_NAME)


def raster_from_output(*, session_id=None, saved_paths=None):
    """The reader a request's input reads each Python node's raster it holds
    inline with (``parsers.parseInput``'s *raster_from*): the raster the
    output it was read from holds (``artifact``), or holds at ``part``,
    counted as the canvas counts a tuple's items and a dict's values, read
    with the run's *session_id* and *saved_paths* as a named input is, by
    the one reader of an output's raster (``rasters.raster_artifact``),
    which closes each other raster it read. An isolated run reads the same
    raster, staged (``staging._staged_raster_part``), and refuses an envelope
    in the same words (``staging.raster_source``)."""

    def read(envelope):
        from utk_curio.sandbox.util.rasters import RasterRefused, raster_artifact
        from utk_curio.sandbox.util.staging import raster_source

        artifact, part, where = raster_source(envelope)
        try:
            return raster_artifact(artifact, session_id=session_id, part=part, saved_paths=saved_paths)
        except RasterRefused:
            raise KeyError(f"{where} is not a raster") from None

    return read


def read_element(item, *, raster_from=None):
    """An inline element of a wrapper as the value it holds: an envelope
    ``{dataType, data}`` as ``parseInput`` reads it, each Python node's raster
    in it read by *raster_from*, a frame keeping its layer's name, type and
    coordinate system; a wrapper that names outputs, and anything else, as it
    is."""
    if isinstance(item, dict) and "dataType" in item and "data" in item and not names_outputs(item):
        from utk_curio.sandbox.util.parsers import parseInput

        return keep_layer_identity(_in_declared_crs(parseInput(item, raster_from=raster_from), item), item)
    return item


def read_stored(value, read_ref=None):
    """What an input whose output is stored as *value* reads as (see the
    module's docstring). *read_ref*, given for a node's one input, reads the
    output an element of its wrapper names: ``read_ref(index, element)``. A
    wrapper whose elements are read fails with :data:`STORED_RASTER_BY_NAME`
    when one holds a Python node's raster by its name, before any is read
    (:func:`refuse_rasters_by_name`)."""
    if is_frame_envelope(value):
        return read_element(value)
    if not is_outputs_wrapper(value):
        return value
    if read_ref is None and names_outputs(value):
        return value
    refuse_rasters_by_name(value["data"])
    return as_of_a_wrapper([
        read_ref(index, item) if is_ref(item) else read_element(item)
        for index, item in enumerate(value["data"])
    ])


#: What a node whose bundled input is not a literal fails with, on every path.
NOT_A_LITERAL = (
    "This node's input could not be loaded: the text of its bundled input is "
    "not a Python literal, so it was not read."
)


class NotALiteral(ValueError):
    """The text of a bundled input is not a Python literal (:data:`NOT_A_LITERAL`)."""


class InputNotLoaded(Exception):
    """A node's input whose read raised *refused*, a ``KeyError``, or
    refused it in words (``reads.ReadRefused``): the node fails with these
    words before its code runs, as an isolated run fails
    (``runner.execute_isolated``)."""

    def __init__(self, refused):
        super().__init__(f"This node's input could not be loaded: {refused}")


def read_bundle(text):
    """What *text*, the text a bundled input (``dataType: 'outputs'``) arrives
    as, holds: ``str()`` of a list of references and inline values, read as
    the Python literal it is (``ast.literal_eval``: lists, dicts, text,
    numbers, None, True and False), never as an expression.

    Text that is not a literal raises :class:`NotALiteral`, which every path
    that reads a bundled input fails the node with: the isolated parent
    (``runner._parse_outputs_refs``), the in-process worker and the JavaScript
    path (``worker.execute_code``, ``worker.execute_js_code``).
    """
    import ast

    try:
        return ast.literal_eval(text)
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        raise NotALiteral(NOT_A_LITERAL) from None

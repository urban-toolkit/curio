"""The inputs a Data Pool or a Simple View gathers reach a node's code as the
list of them, each whole, on whichever of its circles the pool or the view is.

A run's request carries them as an ``outputs`` bundle in the list of the node's
inputs, naming each by its output. One list of cases (:data:`CIRCLES`) runs
through ``/exec`` and ``/execJs`` with isolation off, and with it on, where the
Python node runs, and the JavaScript node's inputs are read, in a child of a
zygote (``read_children``): each language must read the same both ways. Inputs
that cannot be read stop the node in words.

A node that goes by the tables, layers or tabs its input holds gets those of a
Data Pool in the place of the pool's inputs, which its request says of them by
their type, ``tabs`` (:data:`TABS`).

Only the request's own list gathers inputs. A bundle that is itself a stored
output reads as it is stored, the one it holds too.

What the change adds is not imported here, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json

import pytest

from .conftest import _raster, _stored_with_rasters

SESSION = "mine"
ROUTES = {"python": ("/exec", "curio.builtin/python-computation"), "javascript": ("/execJs", "curio.builtin/js-computation")}

#: What a node's code reads each stored output as, in the words of
#: :data:`SAYS`: a table as its rows, a raster by its width.
HELD = {
    "north": [{"n": 1}, {"n": 2}],
    "south": [{"n": 10}],
    "bare": [],
    "dry": {"rain": "raster 3", "wind": "raster 4"},
    "wet": {"rain": "raster 5", "stations": [{"n": 7}]},
}

#: What feeds each circle of a node: an output, or the list of what a pool or a
#: view of several gathers on it.
CIRCLES = {
    "two tables, beside a table": (["north", "south"], "south"),
    "two dicts of rasters, one with a table in it, beside a table": (["dry", "wet"], "north"),
    "after a circle of its own": ("dry", ["south", "wet"]),
    "on both circles": (["north", "dry"], ["dry", "north"]),
    "one output in several places": (["north", "north"], "north"),
    "a list in a list": ([["north", "dry"], "south"], "wet"),
    "a list in a list, on the one circle": ([["north", "dry"], "south"],),
    "one, and none": (["south"], []),
}

#: What a Data Pool gathers for a node that goes by its tabs, the tabs the node
#: gets, a table with no rows in its place and each thing a dict holds in one of
#: its own, and what a node that reads one table gets: the only tab with rows.
TABS = {
    "a table with no rows, and two more": (["bare", "north", "south"], ["bare", "north", "south"], ["north", "south"]),
    "one with rows": (["bare", "south"], ["bare", "south"], "south"),
    "a dict of a raster and a table, and a table with no rows": (
        ["wet", "bare"], ["wet.rain", "wet.stations", "bare"], ["wet.rain", "wet.stations"]),
    "those of a pool that this one gathers": ([["north", "bare"], "south"], ["north", "bare", "south"], ["north", "south"]),
}

#: A node's code that returns, as JSON, what each of its circles, ``GIVEN``,
#: gives it.
SAYS = {
    "python": """\
    import json

    def said(value):
        if hasattr(value, "width"):
            return f"raster {value.width}"
        if hasattr(value, "to_json"):
            return json.loads(value.to_json(orient="records"))
        if isinstance(value, dict):
            return {key: said(item) for key, item in value.items()}
        if isinstance(value, tuple):
            return {"a tuple": [said(item) for item in value]}
        return [said(item) for item in value] if isinstance(value, list) else value

    return json.dumps([said(value) for value in GIVEN])
""",
    # A raster reaches JavaScript as its text, which names its file.
    "javascript": """\
const said = (value) => {
  if (typeof value === "string") return `raster ${value.match(/-([0-9]+)[.]tif/)[1]}`;
  if (Array.isArray(value)) return value.map(said);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, said(item)]));
};
return JSON.stringify(GIVEN.map(said));
""",
}
#: One that returns its circles as they come, a table as its rows.
RETURNS_THEM = {
    "python": """\
    import json

    return json.dumps(GIVEN, default=lambda table: table.to_dict("records"))
""",
    "javascript": "return JSON.stringify(GIVEN);",
}


@pytest.fixture(params=["isolation-off", "isolation-on"])
def outputs(request, monkeypatch):
    """The id of each output of :data:`HELD`, in the store of a sandbox that
    runs its nodes in its own process, then of one that runs them in children."""
    import pandas as pd

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.app.worker import _worker_init
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    if request.param == "isolation-on":
        folder = request.getfixturevalue("read_children").folder
    else:
        folder = request.getfixturevalue("workspace")
        monkeypatch.setattr(api, "_isolation_state", False)
    _worker_init()

    def run(rasters, tables):
        """A dict of rasters, by their widths, and of tables."""
        opened = {name: _raster(folder, f"{name}-{width}.tif", width) for name, width in rasters.items()}
        return _stored_with_rasters({**opened, **tables}, SESSION, *opened.values())

    return {
        "north": save_to_duckdb(pd.DataFrame({"n": [1, 2]}), session_id=SESSION),
        "south": save_to_duckdb(pd.DataFrame({"n": [10]}), session_id=SESSION),
        "bare": save_to_duckdb(pd.DataFrame({"n": []}), session_id=SESSION),
        "dry": run({"rain": 3, "wind": 4}, {}),
        "wet": run({"rain": 5}, {"stations": pd.DataFrame({"n": [7]})}),
    }


def _ran(language, code, file_path, *, circles=2, data_type="outputs"):
    """What the sandbox answers for a run of *code* on *file_path*, ``GIVEN``
    the list of its *circles*."""
    from utk_curio.sandbox.app import app

    route, node_type = ROUTES[language]
    slots = list(range(circles))
    response = app.test_client().post(route, json={
        "code": code.replace("GIVEN", "[" + ", ".join(f"input_{slot}" for slot in slots) + "]"),
        "file_path": file_path, "nodeType": node_type, "dataType": data_type, "session_id": SESSION,
        "save_dataset": False, "input_slots": slots,
    })
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        return json.loads(response.get_data(as_text=True))
    finally:
        response.close()


def _made(answer):
    """What the JSON a run returned says, or what the run printed as it
    stopped. A server whose isolation is on reads a text of the store itself,
    and no list or dict."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    path = answer["output"]["path"]
    return json.loads(load_from_duckdb(path, session_id=SESSION)) if path else f"stopped: {answer['stderr']}"


def _ref(name):
    return {"path": name, "dataType": "dict"}


def _gathered(*inputs):
    return {"dataType": "outputs", "data": list(inputs)}


@pytest.mark.parametrize("language", list(ROUTES))
def test_each_circle_reads_the_inputs_gathered_on_it_as_the_list_of_them_each_whole(outputs, language):
    def sent(circle):
        return _gathered(*map(sent, circle)) if isinstance(circle, list) else _ref(outputs[circle])

    def read(circle):
        return [read(each) for each in circle] if isinstance(circle, list) else HELD[circle]

    # A node of one circle is sent what is on it, a node of several a list of each.
    given = {
        case: _made(_ran(
            language, SAYS[language], [sent(circle) for circle in circles] if len(circles) > 1 else sent(circles[0])["data"],
            circles=len(circles),
        ))
        for case, circles in CIRCLES.items()
    }

    assert given == {case: [read(circle) for circle in circles] for case, circles in CIRCLES.items()}


@pytest.mark.parametrize("language", list(ROUTES))
def test_a_circle_reads_the_tabs_of_a_data_pool_where_its_request_says_so(outputs, language):
    """On the node's one circle, and on either of two beside what a view
    gathers there, each whole: all of them, or the one a node that reads one
    table gets."""
    def sent(circle):
        return _gathered(*map(sent, circle)) if isinstance(circle, list) else _ref(outputs[circle])

    def read(tab):
        if isinstance(tab, list):
            return [read(each) for each in tab]
        name, _, part = tab.partition(".")
        return HELD[name][part] if part else HELD[name]

    view, given = _gathered(_ref(outputs["bare"]), _ref(outputs["north"])), {}
    for case, (inputs, _tabs, _one) in TABS.items():
        for data_type in ("tabs", "tab"):
            pool = {**sent(inputs), "dataType": data_type}
            given[case, data_type] = [
                _made(_ran(language, SAYS[language], circles, circles=len(circles))) for circles in ([pool], [pool, view], [view, pool])
            ]

    whole = [[], HELD["north"]]
    assert given == {
        (case, data_type): [[read(tabs)], [read(tabs), whole], [whole, read(tabs)]]
        for case, (_inputs, every, one) in TABS.items() for data_type, tabs in (("tabs", every), ("tab", one))
    }


@pytest.mark.parametrize("language", list(ROUTES))
def test_a_circle_reads_the_tabs_of_the_one_output_a_data_pool_shows(outputs, language):
    """Named by its text, as a node's one input is, under the type ``tabs``: a
    tuple, whose tables have the places they have there, one with no rows too,
    and a list with nothing before its tables stay as their node returned them.
    Of a list with a number before a table, which is no tab, its tables alone.
    Under ``tab``, the only table with rows by itself."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    def table(*rows):
        return pd.DataFrame({"n": list(rows)})

    stored = {
        "a tuple": save_to_duckdb((table(), table(1, 2), table(10)), session_id=SESSION),
        "a list": save_to_duckdb([table(1, 2), table(), 5], session_id=SESSION),
        "a number between": save_to_duckdb([table(1, 2), 5, table()], session_id=SESSION),
        "one table left": save_to_duckdb((table(), table(10)), session_id=SESSION),
        "a number first": save_to_duckdb([5, table(), table(10)], session_id=SESSION),
    }

    def given(data_type):
        return {case: _made(_ran(language, SAYS[language], name, circles=1, data_type=data_type))[0] for case, name in stored.items()}

    def a_tuple(*tables):
        return {"a tuple": list(tables)} if language == "python" else list(tables)

    assert given("tabs") == {
        "a tuple": a_tuple([], HELD["north"], HELD["south"]), "a list": [HELD["north"], [], 5],
        "a number between": [HELD["north"], []],
        "one table left": a_tuple([], HELD["south"]), "a number first": [[], HELD["south"]],
    }
    assert given("tab") == {
        "a tuple": [HELD["north"], HELD["south"]], "a list": HELD["north"], "a number between": HELD["north"],
        "one table left": HELD["south"], "a number first": HELD["south"],
    }


@pytest.mark.parametrize("language", list(ROUTES))
def test_an_input_that_came_with_its_own_value_is_read_beside_those_gathered_with_it(outputs, language):
    """A table the browser handed on, and a raster it names by the output it
    was read from, gathered with one that names its output."""
    table = {"dataType": "dataframe", "data": {"n": [5, 6]}}
    wind = {"dataType": "raster", "data": "wind-4.tif", "artifact": outputs["dry"], "part": 1}

    answer = _ran(language, SAYS[language], [_gathered(table, wind, _ref(outputs["south"])), _ref(outputs["north"])])

    assert _made(answer) == [[[{"n": 5}, {"n": 6}], "raster 4", HELD["south"]], HELD["north"]]


@pytest.mark.parametrize("language", list(ROUTES))
def test_gathered_inputs_that_cannot_be_read_stop_the_node_in_words(outputs, language):
    """Up to 16 levels of a list in a list and 1,000 inputs are read, each
    level a list of inputs, each input one that is there and holds its value."""
    south = _ref(outputs["south"])

    def nested(levels):
        held = south
        for _ in range(levels):
            held = _gathered(held)
        return held

    code = {"python": "    return '\"it ran\"'\n", "javascript": "return '\"it ran\"';"}[language]
    says = {
        "what is gathered on one of its circles is not a list of inputs": _gathered(south, {**_gathered(), "data": "south"}),
        "its inputs are gathered in more than 16 levels, one inside another": nested(17),
        # Beside the one on the other circle.
        "more than 1000 inputs are gathered on its circles": _gathered(*[south] * 1000),
        "No artifact with id 1700000000000_5a7ed0ff": _gathered(south, _ref("1700000000000_5a7ed0ff")),
        "it holds the name of an output where a value should be": _gathered(south, {"dataType": "list", "data": [south]}),
    }
    for words, circle in says.items():
        answer = _ran(language, code, [circle, south])
        assert answer["output"]["path"] == "", words
        assert words in answer["stderr"], answer["stderr"]

    assert _made(_ran(language, code, [nested(16), south])) == "it ran"


@pytest.mark.parametrize("language", list(ROUTES))
def test_a_bundle_that_a_stored_one_holds_reads_as_it_is_stored(outputs, language):
    """The output a node returned is no request's list. The outputs it names
    itself are read when it is the node's one input, as ever, and the bundle in
    it reaches the code as the node wrote it. On one circle of two, all of it does."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    held = _gathered(_ref(outputs["north"]))
    stored = _gathered(_ref(outputs["south"]), held)
    bundle = save_to_duckdb(stored, session_id=SESSION)

    alone = _ran(language, RETURNS_THEM[language], bundle, circles=1, data_type="dict")
    beside = _ran(language, RETURNS_THEM[language], [_ref(bundle), _ref(outputs["south"])])

    assert _made(alone) == [[HELD["south"], held]]
    assert _made(beside) == [stored, HELD["south"]]


def test_an_autark_nodes_raster_among_gathered_inputs_is_a_dataset_as_it_is_on_its_own(outputs):
    """The layers an Autark node hands on, a table and a heatmap in its
    envelope, gathered with a table: a Python node reads the heatmap as a
    rasterio dataset of its name."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    from .test_input_layers import envelopes, heatmap

    layers = save_to_duckdb(_gathered(envelopes()["data"][0], heatmap()), session_id=SESSION)
    code = (
        "    import json\n\n"
        "    (roads, heat), table = input_0\n"
        "    return json.dumps([type(roads).__name__, type(heat).__name__, heat.metadata['name'], heat.width, len(table)])\n"
    )

    answer = _ran("python", code, [_gathered(_ref(layers), _ref(outputs["north"])), _ref(outputs["south"])])

    assert _made(answer) == ["GeoDataFrame", "DatasetReader", "park_access", 3, 2]

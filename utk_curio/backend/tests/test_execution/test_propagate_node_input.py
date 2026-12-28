"""What a node a runner does not execute hands the nodes below it, in the
runners that are not the browser: the e2e tests' ground truth
(``test_frontend/utils/sandbox.py``, ``execute_workflow_programmatically``)
and the stress driver, both through ``workflow_spec.propagate_node_input``.

A passive node, a Data Pool or a map that only draws its input, forwards its
input, as the canvas hands it on. An Autark node whose document only loads data
hands on the tables its data section loads and makes, never its input, so it
forwards nothing: such a runner has no output for it, and the nodes below it no
ground truth. Its section may read the node's input (a heatmap of ``input_0``),
so it can have an input to wrongly forward: example 39's Python step, below such
a node, ran in the e2e ground truth on the labels its heatmap read and failed.
So does a map that also loads data or runs a pass: it hands on what it loads
and computes, which only a browser makes, and never its input alone.

Everything is imported inside each test, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json

AUTK = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
POOL = "curio.builtin/data-pool"

#: A Python node's output, as a runner records it.
POINTS = {"path": "points_artifact", "dataType": "geodataframe"}

#: A data section that bins the node's input into a heatmap, as example 39's
#: heatmap node does, and one whose OSM load reads no input.
HEATMAP_OF_THE_INPUT = {"data": [{
    "type": "heatmap", "joinDataRef": "input_0", "outputTableName": "density",
    "near": {"distance": 134}, "grid": {"rows": 2, "columns": 3},
}]}
OSM_LOAD = {"data": [{
    "type": "osm", "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf", "outputTableName": "loop",
    "queryArea": {"bbox": [-87.6382474, 41.8673, -87.6024757, 41.8906361]},
    "autoLoadLayers": {"layers": ["surface", "roads"]},
}]}
#: A map that draws the node's input, which it hands on as it came.
MAP_OF_THE_INPUT = {"map": {"layerRefs": [{"dataRef": "input_0"}]}}
#: A map that draws its input beside the roads it loads, as example 31's walk
#: map does, and one that runs a pass over its input and draws the table the
#: pass writes, as example 35's sky map does.
MAP_THAT_LOADS = {**OSM_LOAD, "map": {"layerRefs": [{"dataRef": "loop_roads"}, {"dataRef": "input_0"}]}}
MAP_THAT_COMPUTES = {
    "compute": [{
        "type": "render", "outputTableName": "sky",
        "viewpoints": {"dataRef": "input_0"}, "layers": [{"dataRef": "input_0", "type": "buildings"}],
        "aggregation": {"type": "classes"},
    }],
    "map": {"layerRefs": [{"dataRef": "sky"}]},
}


def _below_points(node_type: str, content: str):
    """A dataflow of a Python node, ``points``, feeding *node_type*, ``below``."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    return parse_workflow_dict({"dataflow": {
        "nodes": [
            {"id": "points", "type": PYTHON, "content": "return points"},
            {"id": "below", "type": node_type, "content": content},
        ],
        "edges": [{"id": "points-below", "source": "points", "target": "below",
                   "sourceHandle": "out", "targetHandle": "in"}],
    }})


def test_an_autark_node_that_only_loads_data_forwards_nothing_though_its_section_reads_its_input():
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(AUTK, json.dumps(HEATMAP_OF_THE_INPUT, indent=2))

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) is None


def test_an_autark_node_that_only_loads_its_own_sources_forwards_nothing_either():
    """The same rule for a data section that reads no table of its input."""
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(AUTK, json.dumps(OSM_LOAD, indent=2))

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) is None


def test_an_autark_map_that_loads_data_forwards_nothing_not_its_input_alone():
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(AUTK, json.dumps(MAP_THAT_LOADS, indent=2))

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) is None


def test_an_autark_map_that_runs_a_pass_over_its_input_forwards_nothing_not_its_input_alone():
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(AUTK, json.dumps(MAP_THAT_COMPUTES, indent=2))

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) is None


def test_an_autark_map_forwards_its_input():
    """Guard: a node that only draws its input hands on what it was fed."""
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(AUTK, json.dumps(MAP_OF_THE_INPUT, indent=2))

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) == POINTS


def test_a_data_pool_forwards_its_input():
    """Guard: a passive node hands on what it was fed."""
    from utk_curio.backend.app.execution.workflow_spec import propagate_node_input

    spec = _below_points(POOL, "")

    assert propagate_node_input(spec, "below", {"points": dict(POINTS)}) == POINTS


def test_the_inputs_a_data_pool_gathers_reach_one_circle_of_several_as_a_run_on_the_server_hands_them_on():
    """``both`` reads a pool of two nodes on one circle and a third node on the
    other, and a second pool gathers the same: each runner names the outputs
    a node reads as a run on the server does (``run_engine.node_input``)."""
    from utk_curio.backend.app.execution import run_engine
    from utk_curio.backend.app.execution.node_exec import input_names, parse_input_ref
    from utk_curio.backend.app.execution.workflow_spec import (
        parse_workflow_dict,
        propagate_node_input,
        resolve_node_input,
    )

    types = {"a": PYTHON, "b": PYTHON, "c": PYTHON, "pool": POOL, "both": PYTHON, "outer": POOL, "last": PYTHON}
    fed_by = {"pool": ("a", "b"), "both": ("pool", "c"), "outer": ("pool", "c"), "last": ("outer", "a")}
    spec = parse_workflow_dict({"dataflow": {
        "nodes": [{"id": node_id, "type": node_type, "content": ""} for node_id, node_type in types.items()],
        "edges": [
            {"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}
            for target, sources in fed_by.items() for source, circle in zip(sources, ("in", "in_1"))
        ],
    }})
    outputs = {name: {"path": f"art-{name}", "dataType": "dataframe"} for name in "abc"}
    handed = {name: dict(output) for name, output in outputs.items()}
    for pool in ("pool", "outer"):
        outputs[pool] = propagate_node_input(spec, pool, outputs)
        handed[pool] = run_engine.node_input(spec, pool, handed)

    for node_id, names in (("both", ["art-a", "art-b", "art-c"]), ("last", ["art-a", "art-b", "art-c"])):
        ref = resolve_node_input(spec, node_id, outputs)
        assert ref == parse_input_ref(run_engine.node_input(spec, node_id, handed)), node_id
        assert input_names(ref) == names, node_id

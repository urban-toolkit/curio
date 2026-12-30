"""A menu whose choices another node hands on (``options.choicesFrom``), where no
account and no sandbox is needed: in the scans of a saved dataflow, which read no
input, and in the run engine, whose *read* gives the value on a circle.

``codeReferences.cases.json`` pins what the resolvers make of a list. These pin
what a run hands them: always what it found on the menu's circle, a table,
nothing, the several inputs of a Data Pool or a read that failed among it, so no
run writes a pick it did not look up. ``code_references`` and ``run_engine`` are
imported inside each test, so a checkout without them fails each test on its own.
"""

from __future__ import annotations

import pytest

CODE = "curio.builtin/python-computation"
POOL = "curio.builtin/data-pool"


def _menu(source="input_0", **more) -> dict:
    return {"name": "scheme", "type": "choice", "label": "Scheme", "default": "", "value": "Kessler",
            "options": {"choicesFrom": source}, **more}


def _node(node_id: str, content="return x", *widgets, kind=CODE) -> dict:
    return {"id": node_id, "type": kind, "title": node_id.title(), "content": content,
            "metadata": {"widgets": list(widgets)}}


def _edge(source: str, target: str, circle="in") -> dict:
    return {"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}


def test_a_scan_of_a_saved_node_reads_the_pick_as_it_is_saved():
    """What the pick names is staged for a run, and a refusal of a scan's would
    leave it out."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import node_run_code

    node = _node("load", "return curio_load_data([!! scheme !!])", _menu(value="data.test.trees"))

    assert dataset_ids_in_code(node_run_code(node)) == ["data.test.trees"]


def test_the_codes_a_nodes_inputs_can_pick_hold_its_menus_saved_pick():
    from utk_curio.backend.app.execution import run_engine

    data = {"name": "data", "type": "dataset", "label": "Data", "default": "",
            "options": {"pickedBy": "input_0.tree", "choices": {"elm": "data.test.elms", "oak": "data.test.oaks"}}}
    load = _node("load", "return curio_load_data([!! data !!]), [!! scheme !!]", data, _menu("input_0.schemes"))
    plan = run_engine.plan_run({"dataflow": {"nodes": [_node("above"), load], "edges": [_edge("above", "load")]}})

    assert run_engine.codes_to_pick(plan, plan.steps["load"]) == [
        '    return curio_load_data("data.test.elms"), "Kessler"\n',
        '    return curio_load_data("data.test.oaks"), "Kessler"\n',
    ]


#: What each node above the menu's hands on: its data type and its value.
MADE = {"schemes": ("list", ["WSM6", "Kessler"]), "others": ("list", ["BMJ"]), "table": ("dataframe", None)}
BY_POOL = [_edge("schemes", "pool"), _edge("pool", "scheme")]
OF_TWO = [_edge("schemes", "pool"), _edge("others", "pool", "in_1")]
SEVERAL = (
    "Pool hands on several values. A menu takes one list of texts: connect a node that hands on that list alone, "
    "or a dict with the list under a key."
)
NOTHING = "{} hands on nothing. A menu takes a list of texts."


def _run(edges: list, source: str, read) -> tuple[list, dict]:
    """The codes a run sends of the node with the menu, which lists what is on
    *source*, and how its step ends."""
    from utk_curio.backend.app.execution import run_engine

    named = {edge[end] for edge in edges for end in ("source", "target")} - {"scheme"}
    nodes = [_node(name, kind=POOL if name == "pool" else CODE) for name in sorted(named)]
    nodes.append(_node("scheme", "# [!! scheme !!]\nreturn [!! scheme !!]", _menu(source)))
    sent = []

    def execute(step, code, _input_ref):
        if step.node_id == "scheme":
            sent.append(code)
        return {"output": {"path": step.node_id, "dataType": MADE.get(step.node_id, ("str",))[0]}}

    plan = run_engine.plan_run({"dataflow": {"nodes": nodes, "edges": edges}})
    ended = {step["nodeId"]: step for kind, step in run_engine.run_events(plan, execute, read=read)
             if kind == "step_finished"}
    return sent, ended["scheme"]


def _value(_step, input_ref, slot):
    refs = input_ref["data"] if input_ref.get("dataType") == "outputs" else [input_ref]
    return MADE[refs[slot]["path"]][1]


def _gone(*_asked):
    raise RuntimeError("its output is gone")


@pytest.mark.parametrize("edges, source", [
    ([_edge("schemes", "scheme")], "input_0"),
    (BY_POOL, "input_0"),
    ([_edge("others", "pool"), _edge("table", "pool", "in_1"), _edge("pool", "scheme"), _edge("schemes", "scheme", "in_1")],
     "input_1"),
], ids=["straight", "through-a-pool-of-one", "beside-a-pool-of-two"])
def test_a_pick_in_the_list_on_its_circle_is_written(edges, source):
    sent, ended = _run(edges, source, _value)

    assert (sent, ended["status"]) == (['    # Kessler\n    return "Kessler"\n'], "ok")


@pytest.mark.parametrize("edges, source, read, said", [
    ([*OF_TWO, _edge("pool", "scheme")], "input_0", _value, SEVERAL),
    ([*OF_TWO, _edge("table", "scheme"), _edge("pool", "scheme", "in_1")], "input_1", _value, SEVERAL),
    ([_edge("table", "scheme")], "input_0", _value, "Table hands on a table. A menu takes a list of texts."),
    ([_edge("pool", "scheme")], "input_0", _value, NOTHING.format("Pool")),
    ([_edge("schemes", "scheme")], "input_0", None, NOTHING.format("Schemes")),
    ([_edge("schemes", "scheme")], "input_0", _gone,
     "input_0 could not be read for the choices of a menu: its output is gone"),
], ids=["a-pool-of-two", "a-pool-of-two-beside-a-table", "a-table", "nothing", "nobody-reads", "a-read-that-failed"])
def test_a_run_that_finds_no_list_on_the_circle_stops_the_node_and_says_what_is_there(edges, source, read, said):
    """No code is sent: neither the first input of a pool stands in for its
    list, nor the pick as it is saved."""
    sent, ended = _run(edges, source, read)

    assert (sent, ended["status"], ended["stderrTail"]) == ([], "error", said)

"""A dataset widget an input picks (``options.pickedBy`` and ``options.choices``)
in the scans of a saved dataflow, which have no input to pick by: each scan
names every choice, so what a run of the dataflow may read is staged for it
whichever the input picks (Solve's validation, an agent's run through a node,
the collections a dataflow's runs read).

The shared cases of ``codeReferences.cases.json`` pin what a run writes once
it has read the input's value; these pin what a scan reads without it, and
which of the several inputs gathered on that circle a run reads.
``code_references`` is imported inside each test, so a checkout without it
fails each test on its own.
"""

from __future__ import annotations

CHOICES = {
    "W042": "data.test.w042-records",
    "W065": "data.test.w065-records",
    "W06E": "data.test.w06e-records",
}


def _picked(name="data", choices=None, picked_by="input_0.camera"):
    return {
        "name": name, "type": "dataset", "label": "Data", "default": "",
        "options": {"pickedBy": picked_by, "choices": dict(choices or CHOICES)},
    }


def _loader(code="data = curio_load_data([!! data !!])\nreturn data", widgets=None):
    return {
        "id": "load", "type": "curio.builtin/data-loading", "content": code,
        "metadata": {"widgets": list(widgets) if widgets is not None else [_picked()]},
    }


def test_a_scan_of_a_saved_node_names_every_choice():
    from utk_curio.backend.app.datasets.domain.code_refs import collection_ids_in_code, dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import node_run_code

    scanned = node_run_code(_loader())

    assert dataset_ids_in_code(scanned) == list(CHOICES.values()), scanned
    assert collection_ids_in_code(scanned) == list(CHOICES.values()), scanned


def test_a_scan_names_every_choice_of_each_picked_widget():
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import node_run_code

    depths = {"2020 - 2050": "data.test.depth-2020", "2050 - 2080": "data.test.depth-2050"}
    node = _loader(
        code="a = curio_load_data([!! data !!])\nb = curio_load_data([!! depth !!], bounds=bounds)\nreturn a, b",
        widgets=[_picked(), _picked(name="depth", choices=depths, picked_by="input_1")],
    )

    scanned = node_run_code(node)

    assert sorted(dataset_ids_in_code(scanned)) == sorted([*CHOICES.values(), *depths.values()]), scanned


def test_a_scan_of_a_plain_dataset_widget_names_its_dataset_as_before():
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import node_run_code

    plain = {"name": "data", "type": "dataset", "label": "Data", "default": "", "value": "data.test.trees"}

    assert dataset_ids_in_code(node_run_code(_loader(widgets=[plain]))) == ["data.test.trees"]


def test_the_collections_a_saved_dataflow_reads_are_every_choice(monkeypatch):
    """``resolve_spec_collections``, which Solve's validation and an agent's
    run through a node read a dataflow's collections with, asks for each
    choice, so the one the input picks is there when the node runs."""
    from utk_curio.backend.app.discovery.application import exec_collections

    asked = []

    def resolve(ids, user_key, **_kwargs):
        asked.extend(ids)
        return {}

    monkeypatch.setattr(exec_collections, "resolve_collections", resolve)
    monkeypatch.setattr(exec_collections, "media_dir_for", lambda *_args, **_kwargs: None)

    exec_collections.resolve_spec_collections(
        {"dataflow": {"nodes": [_loader()], "edges": []}}, "4242", user=object(),
    )

    assert asked == list(CHOICES.values())


def test_the_first_of_the_inputs_gathered_on_the_circle_that_picks_picks_the_dataset():
    """Two nodes that each return a text feed a Data Pool, and the pool the
    loader's one circle: a run on the server reads the first text. A play
    hands the server the tabs of a pool that is up to date (``reuseFor`` in
    ``serverRunSteps.ts``): the second text alone, when the first input has no
    row by then."""
    from utk_curio.backend.app.execution import node_exec, run_engine

    def edge(source: str, target: str, circle: str = "in") -> dict:
        return {"id": f"{source}-{target}", "source": source, "target": target,
                "sourceHandle": "out", "targetHandle": circle}

    text = "curio.builtin/python-computation"
    dataflow = {"dataflow": {
        "nodes": [
            {"id": "north", "type": text, "content": "return 'W042'"},
            {"id": "south", "type": text, "content": "return 'W065'"},
            {"id": "pool", "type": "curio.builtin/data-pool", "content": ""},
            _loader(widgets=[_picked(picked_by="input_0")]),
        ],
        "edges": [edge("north", "pool"), edge("south", "pool", "in_1"), edge("pool", "load")],
    }}
    texts = {"art-north": "W042", "art-south": "W065"}
    outputs = {name: {"path": f"art-{name}", "dataType": "str"} for name in ("north", "south")}

    def loaded(reuse: dict) -> list:
        """The code of the loader's run, *reuse* the outputs that are up to date."""
        def read(step, input_ref, slot):
            run = node_exec.NodeRun(code="", node_type=step.node_type, input=input_ref, input_slots=(0,))
            return texts[node_exec._input_on(run, slot)["path"]]

        def execute(_step, code, _input_ref):
            sent.append(code)
            return {"output": {"path": "art-loaded", "dataType": "dataframe"}}

        sent = []
        plan = run_engine.plan_run(dataflow, target_node_id="load", reuse=reuse)
        list(run_engine.run_events(plan, execute, read=read))
        return sent

    code = '    data = curio_load_data("{}")\n    return data\n'
    assert loaded(outputs) == [code.format(CHOICES["W042"])]
    assert loaded({**outputs, "pool": outputs["south"]}) == [code.format(CHOICES["W065"])]

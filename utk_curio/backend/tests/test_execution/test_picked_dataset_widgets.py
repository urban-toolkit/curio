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


#: Three nodes that each name a camera feed the loader, one per circle.
CAMERAS = {"north": "W042", "south": "W065", "east": "W06E"}


def _fed_by_three(picked_by: str) -> dict:
    """The loader on three circles, its dataset picked by *picked_by*."""
    return {"dataflow": {
        "nodes": [
            *({"id": name, "type": "curio.builtin/python-computation", "content": f"return {{'camera': '{camera}'}}"}
              for name, camera in CAMERAS.items()),
            _loader(widgets=[_picked(picked_by=picked_by)]),
        ],
        "edges": [
            {"id": f"{name}-load", "source": name, "target": "load", "sourceHandle": "out", "targetHandle": circle}
            for name, circle in zip(CAMERAS, ("in", "in_1", "in_2"))
        ],
    }}


def _run_of_the_loader(dataflow: dict) -> tuple[list, list, dict]:
    """What a run of the loader sends, the inputs it reads to pick by, and how
    it ends, each node above it up to date."""
    from utk_curio.backend.app.execution import node_exec, run_engine
    from utk_curio.backend.app.execution.workflow_spec import input_slot

    sent, read = [], []
    slots = tuple(input_slot(edge) for edge in dataflow["dataflow"]["edges"])

    def value(step, input_ref, slot):
        run = node_exec.NodeRun(code="", node_type=step.node_type, input=input_ref, input_slots=slots)
        read.append(node_exec._input_on(run, slot)["path"])
        return {"camera": CAMERAS[read[-1]]}

    def execute(_step, code, _input_ref):
        sent.append(code)
        return {"output": {"path": "loaded", "dataType": "dataframe"}}

    reuse = {edge["source"]: {"path": edge["source"], "dataType": "dict"} for edge in dataflow["dataflow"]["edges"]}
    plan = run_engine.plan_run(dataflow, target_node_id="load", reuse=reuse)
    events = list(run_engine.run_events(plan, execute, read=value))
    [ended] = [payload for kind, payload in events if kind == "step_finished"]
    return sent, read, ended


def test_a_pick_whose_input_went_reads_no_other_input_and_says_so():
    """The canvas closed the circles up over the input that picked, whose
    connection was deleted. A run reads none of those left, and names what
    went: a dataflow at fault, not a node that waits for its data."""
    from utk_curio.backend.app.execution.code_references import waits_for_data

    dataflow = _fed_by_three("input_?.camera")

    sent, read, ended = _run_of_the_loader(dataflow)

    said = (
        "[!! data !!]: Data is picked by input_?.camera, and the edge for this input was deleted. "
        "Write input_<k>.camera in its pickedBy, for a circle that has one."
    )
    assert (sent, read, ended["status"], ended["stderrTail"]) == ([], [], "error", said)
    widgets = dataflow["dataflow"]["nodes"][-1]["metadata"]["widgets"]
    assert not waits_for_data({"reference": "[!! data !!]", "message": said}, widgets)


def test_a_connection_a_program_takes_out_moves_no_other_so_the_pick_reads_its_own_input():
    """The canvas closes the circles up and renames what names them. The
    server does neither, for a program as for an agent: each connection left
    keeps its circle, and a pick names the input it did."""
    from utk_curio.backend.app.projects.changes import landed

    now = _fed_by_three("input_1.camera")["dataflow"]

    after = landed({"edges": now["edges"]}, {"edges": now["edges"][1:]}, now)

    assert [(edge["source"], edge["targetHandle"]) for edge in after["edges"]] == [("south", "in_1"), ("east", "in_2")]
    assert after["nodes"] == now["nodes"]
    sent, read, ended = _run_of_the_loader({"dataflow": after})
    assert (read, ended["status"]) == (["south"], "ok"), ended
    assert [CHOICES["W065"] in code for code in sent] == [True], sent


def test_the_first_of_the_inputs_gathered_on_the_circle_that_picks_picks_the_dataset():
    """Two nodes that each return a text feed a Data Pool, and the pool the
    loader's one circle: a run on the server reads the first text. A play
    hands the server the tabs of a pool that is up to date (``reuseFor`` in
    ``serverRunSteps.ts``): the second text alone, when the first input has no
    row by then, with that input's table beside it (``noRows``), which picks
    nothing."""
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
    bare = {"at": 0, "tab": {"dataType": "dataframe", "data": {"station": []}, "filename": "art-north"}}
    assert loaded({**outputs, "pool": {**outputs["south"], "noRows": [bare]}}) == [code.format(CHOICES["W065"])]

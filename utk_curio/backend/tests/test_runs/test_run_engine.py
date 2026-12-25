"""The run engine walks a saved dataflow the way Run All does, with a recording
executor in place of the sandbox.

``run_engine`` is imported inside each test, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json
import threading

import pytest

CODE = "curio.builtin/python-computation"
AUTARK = "curio.builtin/autk-grammar"
DATA_SPEC = json.dumps({"data": [{"type": "osm"}]})
#: An Autark compute step: only the browser makes its layers.
COMPUTE_SPEC = json.dumps({"compute": [{"shader": "x"}]})


def node(node_id, node_type=CODE, content="return input_0", **fields):
    return {"id": node_id, "type": node_type, "content": content, **fields}


def edge(source, target, handle=None, **fields):
    saved = {"id": f"{source}-{target}-{handle or 'in'}", "source": source, "target": target}
    if handle:
        saved["targetHandle"] = handle
    saved.update(fields)
    return saved


def spec(nodes, edges=()):
    return {"dataflow": {"nodes": list(nodes), "edges": list(edges)}}


class Recorder:
    """Stands in for the sandbox: records each call and answers with an
    artifact named after the node, or a failure for the nodes in *fail*."""

    def __init__(self, fail=(), unreachable=(), on_call=None):
        self.fail = set(fail)
        self.unreachable = set(unreachable)
        self.on_call = on_call
        self.calls = {}
        self.lock = threading.Lock()

    def __call__(self, step, code, input_ref):
        with self.lock:
            self.calls[step.node_id] = {"code": code, "input": input_ref, "engine": step.engine}
        if self.on_call:
            self.on_call(step)
        if step.node_id in self.unreachable:
            from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

            raise SandboxTransportError(
                {"error": "sandbox_timeout", "message": "The sandbox did not respond."}, 504,
            )
        if step.node_id in self.fail:
            return {"stdout": [], "stderr": "Traceback: ZeroDivisionError",
                    "output": {"path": "", "dataType": "str"}}
        return {"stdout": [f"ran {step.node_id}"], "stderr": "",
                "output": {"path": f"art-{step.node_id}", "dataType": "dataframe"}}


def run(spec_dict, recorder=None, **plan_args):
    from utk_curio.backend.app.execution.run_engine import plan_run, run_events

    recorder = recorder or Recorder()
    cancelled = plan_args.pop("cancelled", None)
    plan = plan_run(spec_dict, **plan_args)
    events = list(run_events(plan, recorder, cancelled=cancelled))
    finished = {p["nodeId"]: p for kind, p in events if kind == "step_finished"}
    return recorder, events, finished


def outcome(events):
    return next(p for kind, p in events if kind == "run_finished")


class TestPlayShapesEachNode:
    def test_a_chain_runs_in_order_and_feeds_each_node_its_upstream(self):
        recorder, events, finished = run(spec(
            [node("a"), node("b")], [edge("a", "b")],
        ))
        assert [p["nodeId"] for k, p in events if k == "step_started"] == ["a", "b"]
        assert recorder.calls["a"]["input"] is None
        assert recorder.calls["b"]["input"] == {"path": "art-a", "dataType": "dataframe"}
        assert finished["b"]["status"] == "ok"
        assert outcome(events) == {"status": "succeeded", "ok": 2, "failed": 0, "skipped": 0, "waiting": 0}

    def test_every_line_is_indented_as_the_browser_indents_it(self):
        recorder, _, _ = run(spec([node("a", content="x = 1\n\nreturn x")]))
        assert recorder.calls["a"]["code"] == "    x = 1\n    \n    return x\n"

    def test_several_inputs_arrive_as_one_bundle_in_circle_order(self):
        recorder, _, _ = run(spec(
            [node("a"), node("b"), node("c", content="return [!! input_0 !!], [!! input_1 !!]")],
            # The second circle's edge first: circle order, not edge order, decides.
            [edge("a", "c", "in_1"), edge("b", "c", "in")],
        ))
        assert recorder.calls["c"]["input"] == {"dataType": "outputs", "data": [
            {"path": "art-b", "dataType": "dataframe"},
            {"path": "art-a", "dataType": "dataframe"},
        ]}
        assert recorder.calls["c"]["code"] == "    return input_0, input_1\n"

    def test_a_widget_reference_is_resolved_before_the_run(self):
        recorder, _, _ = run(spec([node(
            "a", content="return [!! n !!]",
            metadata={"widgets": [{"name": "n", "type": "number", "default": 10, "value": 3}]},
        )]))
        assert recorder.calls["a"]["code"] == "    return 3\n"

    def test_a_selection_tags_ids_reach_the_node_that_names_it(self):
        # #662: the ids a view's selection picked, saved on the node that reads
        # them, as the canvas saves them before a run.
        tag = {"name": "picked", "node": "chart", "column": "osm_id", "ids": [101, 104]}
        recorder, _, finished = run(spec([
            node("a", content="return [!! selection picked !!]", metadata={"selections": [tag]}),
        ]))
        assert recorder.calls["a"]["code"] == "    return [101, 104]\n"
        assert finished["a"]["status"] == "ok"

    def test_a_selection_over_the_cap_fails_the_node_without_the_sandbox(self):
        over = {"name": "picked", "node": "chart", "column": "osm_id", "count": 25000}
        recorder, _, finished = run(spec([
            node("a", content="return [!! selection picked !!]", metadata={"selections": [over]}),
        ]))
        assert "a" not in recorder.calls
        assert finished["a"]["status"] == "error"
        assert "the selection holds 25000 ids" in finished["a"]["stderrTail"]

    def test_a_reference_that_cannot_resolve_fails_the_node_without_the_sandbox(self):
        recorder, _, finished = run(spec([node("a", content="return [!! input_1 !!]")]))
        assert "a" not in recorder.calls
        assert finished["a"]["status"] == "error" and finished["a"]["stderrTail"]

    def test_a_javascript_node_runs_as_javascript(self):
        recorder, _, _ = run(spec([node("j", "curio.builtin/js-computation", "return 1;")]))
        assert recorder.calls["j"]["engine"] == "javascript"

    def test_a_javascript_nodes_code_is_sent_as_written(self):
        # As JavaScriptInterpreter.ts posts it: an indented import is no longer
        # a module's own (example 08's join).
        code = "import { AutkDb } from '@urban-toolkit/autk-db';\n\nreturn 1;"
        recorder, _, _ = run(spec([node("j", "curio.builtin/js-computation", code)]))
        assert recorder.calls["j"]["code"] == code


class TestALoaderReadsWhatIsWiredIntoIt:
    def test_a_loader_reads_the_dict_a_python_node_wired_into_it_returns(self):
        """Data Loading takes inputs: a run on the server runs a loader after
        the Python node wired into its first circle and hands it that node's
        output, here the corners of an area, which its code reads as input_0.
        Each step's code runs here as the sandbox runs it (``call_as_node``),
        on the value its input names."""
        from utk_curio.sandbox.util.input_names import call_as_node

        area = node(
            "area", content='return {"topleft": [!! topleft !!], "bottomright": [!! bottomright !!]}',
            metadata={"widgets": [
                {"name": "topleft", "type": "location", "default": {"lat": 41.62, "lon": -90.69}},
                {"name": "bottomright", "type": "location", "default": {"lat": 41.41, "lon": -90.43}},
            ]},
        )
        loader = node(
            "load", "curio.builtin/data-loading",
            'region = input_0\n'
            'topleft, bottomright = region["topleft"], region["bottomright"]\n'
            'bounds = (topleft["lon"], bottomright["lat"], bottomright["lon"], topleft["lat"])\n'
            'return curio_load_data("data.test.area-raster", bounds=bounds)',
        )
        lock = threading.Lock()
        values: dict = {}
        handed: dict = {}

        def load_data(dataset_id, bounds=None):
            return {"dataset": dataset_id, "bounds": list(bounds)}

        def execute(step, code, input_ref):
            with lock:
                handed[step.node_id] = input_ref
                value = values.get((input_ref or {}).get("path"))
            result = call_as_node(code, {"curio_load_data": load_data}, value, [0] if input_ref else None)
            with lock:
                values[f"art-{step.node_id}"] = result
            return {"stdout": [], "stderr": "", "output": {"path": f"art-{step.node_id}", "dataType": "dict"}}

        _, events, finished = run(spec([area, loader], [edge("area", "load", "in")]), execute)
        assert [p["nodeId"] for k, p in events if k == "step_started"] == ["area", "load"]
        assert handed == {"area": None, "load": {"path": "art-area", "dataType": "dict"}}
        assert values["art-area"] == {"topleft": {"lat": 41.62, "lon": -90.69}, "bottomright": {"lat": 41.41, "lon": -90.43}}
        assert values["art-load"] == {"dataset": "data.test.area-raster", "bounds": [-90.69, 41.41, -90.43, 41.62]}
        assert finished["load"]["status"] == "ok"
        assert outcome(events) == {"status": "succeeded", "ok": 2, "failed": 0, "skipped": 0, "waiting": 0}


class TestFailuresStayOnTheirBranch:
    def test_a_failure_skips_what_it_feeds_and_the_other_branch_finishes(self):
        recorder, events, finished = run(spec(
            # The reason names the node as its header does: here, renamed (#775).
            [node("a"), node("bad", title="Clean rows"),
             node("after"), node("other")],
            [edge("a", "bad"), edge("bad", "after"), edge("a", "other")],
        ), Recorder(fail={"bad"}))
        assert finished["bad"]["status"] == "error"
        assert finished["after"]["status"] == "skipped"
        assert '"Clean rows", failed' in finished["after"]["skipReason"]
        assert "after" not in recorder.calls
        assert finished["other"]["status"] == "ok"
        assert outcome(events)["status"] == "failed"

    def test_an_unreachable_sandbox_fails_that_node_only(self):
        recorder, events, finished = run(spec(
            [node("a"), node("b")], [],
        ), Recorder(unreachable={"a"}))
        assert finished["a"]["status"] == "error"
        assert "did not respond" in finished["a"]["stderrTail"]
        assert finished["b"]["status"] == "ok"
        assert outcome(events)["failed"] == 1

    def test_keys_that_cannot_be_read_fail_that_node_only(self):
        from utk_curio.backend.app.execution.run_engine import plan_run, run_events

        def keys(step, code):
            if step.node_id == "a":
                raise RuntimeError("the account could not be read")
            return None

        recorder = Recorder()
        events = list(run_events(plan_run(spec([node("a"), node("b")], [])), recorder, keys=keys))
        finished = {p["nodeId"]: p for kind, p in events if kind == "step_finished"}
        assert finished["a"]["status"] == "error"
        assert "could not be read" in finished["a"]["stderrTail"]
        assert finished["b"]["status"] == "ok"
        assert outcome(events)["failed"] == 1

    @pytest.mark.parametrize("form", ["whole", "escaped", "url", "long"])
    def test_what_a_step_keeps_of_a_sandbox_it_could_not_ask_holds_no_key(self, form):
        from utk_curio.backend.app.execution.run_engine import TAIL_CHARS, plan_run, run_events
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, at_the_cut, holds_a_part
        from utk_curio.common import redaction

        named = f" refused with {PLAIN_SHORT} and {LONG}"
        said = at_the_cut(form, 3 * TAIL_CHARS, TAIL_CHARS - len(named), end=True) + named

        def unanswered(step):
            raise RuntimeError(said)

        events = list(run_events(
            plan_run(spec([node("a")])), Recorder(on_call=unanswered),
            keys=lambda step, code: {"pin": PLAIN_SHORT, "v": LONG},
        ))
        finished = {p["nodeId"]: p for kind, p in events if kind == "step_finished"}
        kept = finished["a"]["stderrTail"]
        assert finished["a"]["status"] == "error"
        assert kept and len(kept) <= TAIL_CHARS, len(kept or "")
        assert not redaction.holds(kept, [PLAIN_SHORT, LONG]), kept[:40]
        assert not holds_a_part(kept, LONG), kept[:40]

    def test_a_node_in_a_cycle_is_skipped_with_a_reason(self):
        from utk_curio.backend.app.execution.run_engine import CYCLE_REASON

        recorder, _, finished = run(spec(
            [node("a"), node("b"), node("c")], [edge("a", "b"), edge("b", "a")],
        ))
        assert finished["a"]["skipReason"] == CYCLE_REASON
        assert finished["b"]["status"] == "skipped"
        assert finished["c"]["status"] == "ok"


class TestNodesTheServerDoesNotRun:
    def test_a_pool_passes_its_input_on(self):
        recorder, _, finished = run(spec(
            [node("a"), node("pool", "curio.builtin/data-pool", ""), node("b")],
            [edge("a", "pool"), edge("pool", "b")],
        ))
        assert finished["pool"]["status"] == "forwarded"
        assert recorder.calls["b"]["input"] == {"path": "art-a", "dataType": "dataframe"}

    @pytest.mark.parametrize("shows", ["curio.builtin/data-pool", "curio.builtin/vis-simple"])
    def test_a_node_that_shows_several_inputs_passes_on_their_bundle_in_circle_order(self, shows):
        # Simple View takes several inputs as a Data Pool does (komar41's
        # #1329, case 7): the node it feeds reads the bundle of them.
        recorder, _, finished = run(spec(
            [node("a"), node("b"), node("shown", shows, ""), node("c")],
            # The second circle's edge first: circle order, not edge order, decides.
            [edge("a", "shown", "in_1"), edge("b", "shown", "in"), edge("shown", "c")],
        ))
        assert finished["shown"]["status"] == "forwarded"
        assert recorder.calls["c"]["input"] == {"dataType": "outputs", "data": [
            {"path": "art-b", "dataType": "dataframe"},
            {"path": "art-a", "dataType": "dataframe"},
        ]}

    MAP_SPEC = json.dumps({"map": {"layerRefs": [{"dataRef": "[!! input_0 !!]"}, {"dataRef": "[!! input_1 !!]"}]}})

    TEMPLATES = {
        # As the store's roster has it: the Map Editor node runs its code.
        "curio.builtin/edit-features": {"executable": True, "engine": "python"},
        "curio.builtin/python-computation": {"executable": True, "engine": "python"},
    }

    @staticmethod
    def link(a, b):
        return edge(a, b, "in/out", sourceHandle="in/out", type="Interaction")

    def test_data_interaction_map_runs_the_node_and_the_map_forwards_its_edited_layers(self):
        # Data → Interaction → map, the node and the map linked both ways: the
        # node's own run hands on the edited layers, which its code holds, and
        # the map passes them on.
        code = 'return curio_edit_features([input_0, input_1], [{"op": "remove", "where": "height < 10"}], by_input=True)'
        recorder, _, finished = run(spec(
            [node("tracts"), node("buildings"),
             node("ix", "curio.builtin/edit-features", code),
             node("map", AUTARK, self.MAP_SPEC), node("count")],
            [edge("tracts", "ix"), edge("buildings", "ix", "in_1"), edge("ix", "map"),
             self.link("ix", "map"), edge("map", "count")],
        ), templates=self.TEMPLATES)
        assert "by_input=True" in recorder.calls["ix"]["code"]
        assert '"where": "height < 10"' in recorder.calls["ix"]["code"]
        assert "map" not in recorder.calls
        assert finished["map"]["status"] == "forwarded"
        assert recorder.calls["count"]["input"]["path"] == "art-ix"

    def test_an_interaction_node_feeding_a_map_unlinked_is_just_data(self):
        recorder, _, finished = run(spec(
            [node("buildings"),
             node("ix", "curio.builtin/edit-features", "return input_0"),
             node("map", AUTARK, self.MAP_SPEC)],
            [edge("buildings", "ix"), edge("ix", "map")],
        ), templates=self.TEMPLATES)
        assert "map" not in recorder.calls
        assert finished["map"]["status"] == "forwarded"

    def test_a_map_with_no_interaction_node_still_forwards_its_input(self):
        recorder, _, finished = run(spec(
            [node("buildings"), node("map", AUTARK, self.MAP_SPEC), node("count")],
            [edge("buildings", "map"), edge("map", "count")],
        ))
        assert finished["map"]["status"] == "forwarded"
        assert "map" not in recorder.calls
        assert recorder.calls["count"]["input"] == {"path": "art-buildings", "dataType": "dataframe"}

    @pytest.mark.parametrize("unwritten", ["", "{}"])
    def test_a_map_nobody_has_written_forwards_its_input_too(self, unwritten):
        # Its editor shows the map Curio starts it with for its input, which the
        # save does not hold until someone edits it. The node below it runs with
        # no tab open.
        recorder, events, finished = run(spec(
            [node("buildings"), node("map", AUTARK, unwritten), node("count")],
            [edge("buildings", "map"), edge("map", "count")],
        ))
        assert finished["map"]["status"] == "forwarded"
        assert "map" not in recorder.calls
        assert finished["count"]["status"] == "ok"
        assert recorder.calls["count"]["input"] == {"path": "art-buildings", "dataType": "dataframe"}
        assert outcome(events)["status"] == "succeeded"

    def test_a_map_that_runs_a_pass_is_the_browsers_and_the_node_below_it_waits_for_the_canvas(self):
        # Example 35's sky map: it hands on what its pass computes, which only
        # the browser makes, so a run never hands the node below its input.
        draws_and_computes = json.dumps({
            "compute": [{"dataRef": "[!! input_0 !!]", "outputTableName": "sky", "shader": "x"}],
            "map": {"layerRefs": [{"dataRef": "sky"}]},
        })
        recorder, events, finished = run(spec(
            [node("buildings"), node("map", AUTARK, draws_and_computes, title="Sky map"), node("count")],
            [edge("buildings", "map"), edge("map", "count")],
        ))
        assert finished["map"]["status"] == "browser"
        assert "map" not in recorder.calls
        assert finished["count"]["status"] == "waiting"
        assert '"Sky map"' in finished["count"]["skipReason"]
        assert "count" not in recorder.calls
        assert outcome(events)["status"] == "needs_canvas"

    def test_data_only_the_browser_makes_leaves_the_run_needing_the_canvas(self):
        recorder, events, finished = run(spec(
            [node("shade", AUTARK, COMPUTE_SPEC,
                  title="Shade roads"),
             node("count"), node("chart", "curio.builtin/vis-vega", "{}")],
            [edge("shade", "count"), edge("count", "chart")],
        ))
        assert finished["shade"]["status"] == "browser"
        assert "shade" not in recorder.calls
        assert finished["count"]["status"] == "waiting"
        assert '"Shade roads"' in finished["count"]["skipReason"]
        assert finished["chart"]["status"] == "waiting"
        assert "count" not in recorder.calls
        assert outcome(events)["status"] == "needs_canvas"

    @pytest.mark.parametrize("unknown", ["curio.builtin/no-such-node", "curio.builtin/no-such-node@1"])
    def test_a_node_no_installed_package_provides_fails_naming_its_type_and_skips_what_it_feeds(self, unknown):
        # The canvas shows a card for it and cannot run it either, so the run
        # fails it in the card's words and skips the chart it feeds. The same
        # code in a Python Computation node runs.
        recorder, events, finished = run(spec(
            [node("a"),
             node("unknown", unknown, "return input_0", title="Keep the rows"),
             node("chart", "curio.builtin/vis-vega", "{}"),
             node("kept", CODE, "return input_0")],
            [edge("a", "unknown"), edge("unknown", "chart"), edge("a", "kept")],
        ))
        assert "unknown" not in recorder.calls
        assert finished["unknown"]["status"] == "error"
        assert finished["unknown"]["stderrTail"] == f"No installed package provides {unknown}"
        assert finished["chart"]["status"] == "skipped"
        assert '"Keep the rows", failed' in finished["chart"]["skipReason"]
        assert "kept" in recorder.calls
        assert finished["kept"]["status"] == "ok"
        assert outcome(events) == {"status": "failed", "ok": 2, "failed": 1, "skipped": 1, "waiting": 0}

    @pytest.mark.parametrize("found", ["its result", "nothing", "no lookup"])
    def test_a_node_no_installed_package_provides_answers_with_the_result_a_run_kept_of_it(self, found):
        # A copy of a dataflow brings the results its original's own packages
        # made. The node that made one cannot run, and what it feeds reads its
        # result; with none, or none that can be looked up, it fails as above.
        from utk_curio.backend.app.execution.run_engine import plan_run, run_events

        unknown = "their.package/keep-rows@1"
        reply = {"stdout": [], "stderr": "", "output": {"path": "art-kept", "dataType": "dataframe"},
                 "reused": {"madeAt": "2026-12-24T15:12:00"}}
        asked = []

        def stored(step, code, input_ref):
            asked.append((step.node_id, code, input_ref))
            if found == "no lookup":
                raise RuntimeError("the database is away")
            return reply if found == "its result" else None

        recorder = Recorder()
        plan = plan_run(spec(
            [node("a"), node("unknown", unknown, "return input_0", title="Keep the rows"), node("below")],
            [edge("a", "unknown"), edge("unknown", "below")],
        ))
        events = list(run_events(plan, recorder, stored=stored))
        finished = {p["nodeId"]: p for kind, p in events if kind == "step_finished"}

        # Asked with the code and the input its run would have been sent, and never run.
        assert asked == [("unknown", "    return input_0\n", {"path": "art-a", "dataType": "dataframe"})]
        assert "unknown" not in recorder.calls
        if found == "its result":
            assert (finished["unknown"]["status"], finished["unknown"]["reply"]) == ("ok", reply)
            assert finished["unknown"]["output"] == reply["output"]
            assert recorder.calls["below"]["input"] == {"path": "art-kept", "dataType": "dataframe"}
            assert outcome(events) == {"status": "succeeded", "ok": 3, "failed": 0, "skipped": 0, "waiting": 0}
        else:
            assert finished["unknown"]["stderrTail"] == f"No installed package provides {unknown}"
            assert finished["below"]["status"] == "skipped"
            assert outcome(events) == {"status": "failed", "ok": 1, "failed": 1, "skipped": 1, "waiting": 0}

    def test_a_name_that_starts_with_at_fails_its_node_whatever_widget_another_node_holds(self):
        # A node whose code names [!! @factor !!] fails before the sandbox, the
        # name being no widget's, though a node no package provides holds a
        # widget named factor. That one fails naming its type, and a node that
        # reads neither runs.
        unknown = "curio.builtin/no-such-node@1"
        recorder, events, finished = run(spec([
            node("p", unknown, "",
                 metadata={"widgets": [{"name": "factor", "type": "number", "default": 2, "value": 5}]}),
            node("a", content="return [!! @factor !!] * 10"),
            node("j", "curio.builtin/js-computation", "return [!! @factor !!] + 1;"),
            node("other", content="return 1"),
        ]))
        assert not {"p", "a", "j"} & set(recorder.calls)
        assert finished["p"]["status"] == "error"
        assert finished["p"]["stderrTail"] == f"No installed package provides {unknown}"
        for reader in ("a", "j"):
            assert finished[reader]["status"] == "error"
            assert (
                "[!! @factor !!] does not name a widget. Widget names are letters, digits and underscores."
                in finished[reader]["stderrTail"]
            )
        assert finished["other"]["status"] == "ok"
        assert outcome(events) == {"status": "failed", "ok": 1, "failed": 3, "skipped": 0, "waiting": 0}

    def test_a_chart_at_the_end_does_not_hold_the_run(self):
        _, events, finished = run(spec(
            [node("a"), node("chart", "curio.builtin/vis-vega", "{}")], [edge("a", "chart")],
        ))
        assert finished["chart"]["status"] == "forwarded"
        assert outcome(events)["status"] == "succeeded"


class TestAnAutarkNodeThatOnlyLoadsData:
    """It runs on the server: its document, references resolved, reaches
    *execute* as JavaScript on no input (``runs/service`` compiles it as the
    browser does), and a failed attempt is tried once more, as
    ``runDataInBackend`` tries it."""

    LOAD = {"type": "osm", "pbfFileUrl": "[!! extract !!]", "outputTableName": "table_osm",
            "autoLoadLayers": {"layers": ["roads"]}}

    def test_it_runs_as_its_document_with_its_references_resolved(self):
        recorder, events, finished = run(spec([
            node("osm", AUTARK, json.dumps({"data": [self.LOAD]}), metadata={"widgets": [
                {"name": "extract", "type": "text", "default": "",
                 "value": "docs/examples/data/back_bay.osm.pbf"},
            ]}),
        ]))
        call = recorder.calls["osm"]
        assert call["engine"] == "javascript"
        assert json.loads(call["code"]) == {
            "data": [{**self.LOAD, "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf"}],
        }
        assert call["input"] is None
        assert finished["osm"]["status"] == "ok"
        assert finished["osm"]["output"] == {"path": "art-osm", "dataType": "dataframe"}
        assert outcome(events)["status"] == "succeeded"

    def test_its_document_goes_as_written_and_reads_no_input_even_when_wired(self):
        # As the browser posts it: input '' and no circles, since a document
        # that loads its own data does not read its input.
        recorder, _, finished = run(spec(
            [node("a"), node("osm", AUTARK, DATA_SPEC)], [edge("a", "osm")],
        ))
        assert recorder.calls["osm"]["code"] == DATA_SPEC
        assert recorder.calls["osm"]["input"] is None
        assert finished["osm"]["status"] == "ok"

    def test_what_it_feeds_through_a_pool_reads_its_layers(self):
        recorder, events, finished = run(spec(
            [node("osm", AUTARK, DATA_SPEC), node("pool", "curio.builtin/data-pool", ""), node("count")],
            [edge("osm", "pool"), edge("pool", "count")],
        ))
        assert finished["osm"]["status"] == "ok"
        assert finished["pool"]["status"] == "forwarded"
        assert recorder.calls["count"]["input"] == {"path": "art-osm", "dataType": "dataframe"}
        assert outcome(events)["status"] == "succeeded"

    def test_a_failed_attempt_is_tried_once_more(self):
        attempts = []

        def second_try_works(step):
            attempts.append(step.node_id)
            if attempts.count("osm") == 2:
                recorder.fail.discard("osm")

        recorder = Recorder(fail={"osm"}, on_call=second_try_works)
        _, events, finished = run(spec(
            [node("osm", AUTARK, DATA_SPEC), node("count")], [edge("osm", "count")],
        ), recorder)
        assert attempts.count("osm") == 2
        assert finished["osm"]["status"] == "ok"
        assert finished["count"]["status"] == "ok"
        assert recorder.calls["count"]["input"] == {"path": "art-osm", "dataType": "dataframe"}
        assert outcome(events)["status"] == "succeeded"

    def test_a_sandbox_that_could_not_be_asked_is_asked_once_more(self):
        attempts = []

        def second_try_reaches(step):
            attempts.append(step.node_id)
            if attempts.count("osm") == 2:
                recorder.unreachable.discard("osm")

        recorder = Recorder(unreachable={"osm"}, on_call=second_try_reaches)
        _, _, finished = run(spec([node("osm", AUTARK, DATA_SPEC)]), recorder)
        assert attempts == ["osm", "osm"]
        assert finished["osm"]["status"] == "ok"

    def test_a_second_failure_stands(self):
        attempts = []
        recorder = Recorder(fail={"osm"}, on_call=lambda step: attempts.append(step.node_id))
        _, events, finished = run(spec(
            [node("osm", AUTARK, DATA_SPEC), node("count")], [edge("osm", "count")],
        ), recorder)
        assert attempts == ["osm", "osm"]
        assert finished["osm"]["status"] == "error"
        assert "ZeroDivisionError" in finished["osm"]["stderrTail"]
        assert finished["count"]["status"] == "skipped"
        assert "count" not in recorder.calls
        assert outcome(events)["status"] == "failed"

    def test_an_attempt_that_was_stopped_is_not_tried_again(self):
        """Its reply says so (``run_place.STOPPED``), with no output, as a
        failed attempt's has none: a Stop is no failure to try once more."""
        from utk_curio.sandbox import run_place

        attempts = []

        def stopped(step, code, input_ref):
            attempts.append(step.node_id)
            return run_place.stopped_reply()

        run(spec([node("osm", AUTARK, DATA_SPEC)]), stopped)
        assert attempts == ["osm"]

    def test_any_other_node_is_tried_once(self):
        attempts = []
        recorder = Recorder(fail={"a", "j"}, on_call=lambda step: attempts.append(step.node_id))
        _, _, finished = run(spec(
            [node("a"), node("j", "curio.builtin/js-computation", "return 1;")],
        ), recorder)
        assert sorted(attempts) == ["a", "j"]
        assert finished["a"]["status"] == "error" and finished["j"]["status"] == "error"


class TestRunningUpToANode:
    def test_it_runs_the_node_and_the_ancestors_the_canvas_could_not_reuse(self):
        recorder, _, finished = run(
            spec([node("a"), node("b"), node("c"), node("d")],
                 [edge("a", "b"), edge("b", "c"), edge("c", "d")]),
            target_node_id="c",
            reuse={"a": {"path": "art-a-kept", "dataType": "dataframe"}},
        )
        assert set(recorder.calls) == {"b", "c"}
        assert recorder.calls["b"]["input"] == {"path": "art-a-kept", "dataType": "dataframe"}
        assert set(finished) == {"b", "c"}

    def test_a_reused_bundle_reaches_the_target_whole(self):
        bundle = {"dataType": "outputs", "data": [
            {"path": "art-a", "dataType": "dataframe"},
            {"path": "art-b", "dataType": "dataframe"},
        ]}
        # A pool on two circles forwards its inputs as one bundle.
        recorder, _, _ = run(
            spec([node("a"), node("b"), node("m", "curio.builtin/data-pool", ""), node("c")],
                 [edge("a", "m", "in"), edge("b", "m", "in_1"), edge("m", "c")]),
            target_node_id="c",
            reuse={"a": {"path": "art-a", "dataType": "dataframe"},
                   "b": {"path": "art-b", "dataType": "dataframe"},
                   "m": bundle},
        )
        assert set(recorder.calls) == {"c"}
        assert recorder.calls["c"]["input"] == bundle

    def test_the_target_runs_even_when_its_output_was_offered(self):
        recorder, _, _ = run(
            spec([node("a"), node("b")], [edge("a", "b")]),
            target_node_id="b",
            reuse={"b": {"path": "art-b-old", "dataType": "dataframe"}},
        )
        assert set(recorder.calls) == {"a", "b"}

    def test_a_target_not_in_the_dataflow_is_refused(self):
        from utk_curio.backend.app.execution.run_engine import PlanError, plan_run

        with pytest.raises(PlanError):
            plan_run(spec([node("a")]), target_node_id="ghost")


class TestCancel:
    def test_nothing_starts_once_cancelled(self):
        cancelled = threading.Event()
        cancelled.set()
        recorder, events, finished = run(
            spec([node("a"), node("b")], [edge("a", "b")]), cancelled=cancelled,
        )
        assert recorder.calls == {}
        assert {p["status"] for p in finished.values()} == {"cancelled"}
        assert outcome(events)["status"] == "cancelled"

    def test_the_running_node_finishes_and_its_output_is_dropped(self):
        cancelled = threading.Event()
        recorder, events, finished = run(
            spec([node("a"), node("b")], [edge("a", "b")]),
            Recorder(on_call=lambda step: cancelled.set()),
            cancelled=cancelled,
        )
        assert set(recorder.calls) == {"a"}
        assert finished["a"]["status"] == "cancelled" and "output" not in finished["a"]
        assert finished["b"]["status"] == "cancelled"
        assert outcome(events)["status"] == "cancelled"

    def test_a_stop_as_a_step_is_told_it_starts_runs_none_of_it(self):
        """A Stop that comes as the run says a step starts, before the step
        is handed to its executor, runs none of it: the step ends cancelled,
        and nothing after it starts."""
        from utk_curio.backend.app.execution.run_engine import plan_run, run_events

        cancelled = threading.Event()
        recorder = Recorder()
        events = []
        for kind, payload in run_events(plan_run(spec([node("a"), node("b")], [edge("a", "b")])), recorder,
                                        cancelled=cancelled):
            events.append((kind, payload))
            if kind == "step_started":
                cancelled.set()
        finished = {p["nodeId"]: p for kind, p in events if kind == "step_finished"}
        assert recorder.calls == {}
        assert (finished["a"]["status"], finished["b"]["status"]) == ("cancelled", "cancelled")
        assert outcome(events)["status"] == "cancelled"


class TestStepTimes:
    """A step's start and end are stamped on the record clock
    (``common/record_clock.py``): the system clock, and in an e2e test that
    stops it, the one time it stands at, which a node's provenance then shows
    in every run."""

    def test_on_the_system_clock_a_step_is_stamped_with_the_time_it_ran(self):
        import time

        # datetime, which the record clock reads, keeps microseconds.
        slack = 0.001
        before = time.time()
        events, finished = run(spec([node("a")]))[1:]
        after = time.time()
        started = next(p["startedAt"] for kind, p in events if kind == "step_started")
        stamped = finished["a"]
        assert before - slack <= started <= stamped["startedAt"] <= stamped["finishedAt"] <= after + slack, (
            before, started, stamped, after)

    def test_on_a_stopped_record_clock_every_step_starts_and_ends_at_its_time(self):
        from datetime import datetime, timezone

        from utk_curio.backend.app.common import record_clock

        moment = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
        # A node that ran, one the sandbox did not answer, and one whose
        # reference cannot resolve: each way a step is stamped.
        nodes = [node("ran"), node("unanswered"), node("unresolved", content="return [!! input_1 !!]")]
        record_clock.set_now(moment, stopped=True)
        try:
            events, finished = run(spec(nodes), Recorder(unreachable={"unanswered"}))[1:]
        finally:
            record_clock.set_now(None)
        at = moment.timestamp()
        started = {p["nodeId"]: p["startedAt"] for kind, p in events if kind == "step_started"}
        assert started == {"ran": at, "unanswered": at, "unresolved": at}, started
        stamped = {node_id: (p["status"], p["startedAt"], p["finishedAt"], p["durationMs"])
                   for node_id, p in finished.items()}
        assert stamped == {
            "ran": ("ok", at, at, 0),
            "unanswered": ("error", at, at, 0),
            "unresolved": ("error", at, at, 0),
        }, stamped

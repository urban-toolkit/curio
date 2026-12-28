"""dev/112 (DEC-070) — the one plan-topology helper: acyclicity over DATA
edges of the NET graph, the preamble's interaction-edge rule made
executable from the roster, and the canvas's rule of what a data edge
carries, on the cases both sides run (``ConnectionValidator.cases.json``)."""
import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import plan_topology as pt

#: The cases the canvas's ``ConnectionValidator`` runs too.
CONNECTIONS = json.loads((
    Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "ConnectionValidator.cases.json"
).read_text(encoding="utf-8"))["cases"]


def _edge(eid, src, dst, **over):
    e = {"id": eid, "source": src, "target": dst, "sourceHandle": "out", "targetHandle": "in"}
    e.update(over)
    return e


# The owner's 2026-08-25 canvas, with its Merge Flow now the code step that
# combines (#662): Load, Transform, Combine, Pool, Vis.
EXISTING = [
    _edge("e1", "load", "xform"),
    _edge("e2", "xform", "combine"),
    _edge("e3", "combine", "pool"),
    _edge("e4", "pool", "vis"),
]
TYPES = {
    "load": "curio.builtin/data-loading@1",
    "xform": "curio.builtin/python-computation@1",
    "combine": "curio.builtin/python-computation@1",
    "pool": "curio.builtin/data-pool@1",
    "vis": "curio.builtin/vis-vega@1",
}


class TestFindDataCycle:
    def test_acyclic_graph_has_no_cycle(self):
        assert pt.find_data_cycle([(a, b) for a, b in (("a", "b"), ("b", "c"), ("a", "c"))]) is None

    def test_reports_the_cycle_as_a_closed_path(self):
        path = pt.find_data_cycle([("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")])
        assert path is not None
        assert path[0] == path[-1]
        assert set(path) == {"a", "b", "c"}

    def test_self_loop(self):
        assert pt.find_data_cycle([("a", "a")]) == ["a", "a"]

    def test_deterministic_and_stack_safe_on_a_long_chain(self):
        pairs = [(str(i), str(i + 1)) for i in range(5000)]
        assert pt.find_data_cycle(pairs) is None
        pairs.append(("5000", "0"))
        assert pt.find_data_cycle(pairs) is not None


class TestNetDataEdges:
    def test_the_owners_plan_closes_a_cycle(self):
        # vis → combine as a DATA edge closes Combine → Pool → Vis → Combine.
        plan = {"nodes": [], "edges": [{"from": "vis", "to": "combine"}], "removeEdges": []}
        pairs = pt.net_data_edges(EXISTING, plan, set(), set())
        path = pt.find_data_cycle(pairs)
        assert path is not None and set(path) == {"combine", "pool", "vis"}

    def test_the_same_edge_as_interaction_does_not_count(self):
        plan = {"nodes": [], "edges": [{"from": "vis", "to": "pool", "kind": "interaction"}]}
        assert pt.find_data_cycle(pt.net_data_edges(EXISTING, plan, set(), set())) is None

    def test_existing_interaction_edges_are_excluded(self):
        existing = EXISTING + [_edge("e5", "vis", "pool", type="Interaction")]
        assert pt.find_data_cycle(pt.net_data_edges(existing, {"edges": []}, set(), set())) is None

    def test_removals_and_cascade_break_cycles(self):
        cyclic = EXISTING + [_edge("e5", "vis", "combine", targetHandle="in_1")]
        # Remove-only plan naming the closing edge → acyclic.
        assert pt.find_data_cycle(pt.net_data_edges(cyclic, {"edges": []}, set(), {"e5"})) is None
        # Removing the vis node cascades e4 and e5 away → acyclic.
        assert pt.find_data_cycle(pt.net_data_edges(cyclic, {"edges": []}, {"vis"}, set())) is None
        # Untouched → the cycle is still there (reported, not blamed on the plan).
        assert pt.find_data_cycle(pt.net_data_edges(cyclic, {"edges": []}, set(), set())) is not None

    def test_ref_to_id_maps_plan_refs_to_minted_ids(self):
        plan = {"nodes": [{"ref": "n1"}], "edges": [{"from": "vis", "to": "n1"}, {"from": "n1", "to": "combine"}]}
        pairs = pt.net_data_edges(EXISTING, plan, set(), set(), ref_to_id={"n1": "real-1"})
        assert ("vis", "real-1") in pairs and ("real-1", "combine") in pairs
        assert pt.find_data_cycle(pairs) is not None

    def test_remove_and_readd_the_same_data_edge_is_still_a_cycle(self):
        # The five-round loop: removeEdges the closing edge, add it back as data.
        cyclic = EXISTING + [_edge("e5", "vis", "combine", targetHandle="in_1")]
        plan = {"nodes": [], "edges": [{"from": "vis", "to": "combine"}], "removeEdges": ["e5"]}
        assert pt.find_data_cycle(pt.net_data_edges(cyclic, plan, set(), {"e5"})) is not None


#: The roster rows the interaction rule reads, as available_templates gives them.
ROSTER = {
    "curio.builtin/data-loading": {"category": "data"},
    "curio.builtin/python-computation": {"category": "computation"},
    "curio.builtin/data-pool": {"category": "data", "bidirectional": True},
    "curio.builtin/vis-vega": {"category": "vis_grammar", "bidirectional": True},
    "curio.builtin/vis-simple": {"category": "vis_simple", "bidirectional": True},
    "curio.builtin/autk-grammar": {"category": "vis_grammar", "bidirectional": True, "behavior": "autk-grammar"},
    "curio.builtin/edit-features": {"category": "data", "bidirectional": True, "behavior": "edit-features"},
}


class TestInteractionEdgeErrors:
    type_of = staticmethod(lambda ep: TYPES.get(ep))

    def test_vis_to_pool_is_legal_both_directions(self):
        for src, dst in (("vis", "pool"), ("pool", "vis")):
            plan = {"edges": [{"from": src, "to": dst, "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, self.type_of, ROSTER) == []

    def test_vis_to_a_code_step_names_the_offender_and_the_fix(self):
        plan = {"edges": [{"from": "vis", "to": "combine", "kind": "interaction"}]}
        (err,) = pt.interaction_edge_errors(plan, self.type_of, ROSTER)
        assert err.startswith(
            "edges[0]: an interaction edge links two views when one of them highlights "
            "what it receives (autk-grammar, vis-simple, vis-vega), or links a view "
            "(autk-grammar, vis-simple, vis-vega) or a data-pool to a data-pool"
        )
        assert "'combine' is python-computation" in err
        assert "use a data edge, or end the interaction edge at a view that highlights or at a data-pool" in err

    def test_two_visualizations_linked_directly_when_one_highlights(self):
        # A selection crosses a direct edge both ways, and a Vega-Lite chart or
        # an Autark map highlights the rows it receives.
        types = {
            "bars": "curio.builtin/vis-vega@1",
            "map": "curio.builtin/autk-grammar@1",
            "table": "curio.builtin/vis-simple@1",
        }
        for src, dst in (("bars", "map"), ("map", "bars"), ("table", "bars"), ("map", "table")):
            plan = {"edges": [{"from": src, "to": dst, "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, types.get, ROSTER) == [], (src, dst)

    def test_two_simple_views_link_directly(self):
        # A Simple View lights the rows a linked view picks (#1329 case 1), so
        # an edge between two of them carries a click on a card.
        types = {"t1": "curio.builtin/vis-simple@1", "t2": "curio.builtin/vis-simple@1"}
        plan = {"edges": [{"from": "t1", "to": "t2", "kind": "interaction"}]}
        assert pt.interaction_edge_errors(plan, types.get, ROSTER) == []
        assert pt.interaction_highlighters(ROSTER) == {
            "curio.builtin/vis-vega", "curio.builtin/vis-simple", "curio.builtin/autk-grammar",
        }

    def test_every_two_of_three_views_link_directly_and_close_no_cycle(self):
        # How three views share one selection (#1329 case 4): the three edges
        # make a ring, which would be a cycle on data edges, and is none here.
        types = {
            "rows": "curio.builtin/data-loading@1",
            "bars": "curio.builtin/vis-vega@1",
            "map": "curio.builtin/autk-grammar@1",
            "table": "curio.builtin/vis-simple@1",
        }
        feeds = [{"from": "rows", "to": view} for view in ("bars", "map", "table")]
        ring = [("bars", "map"), ("map", "table"), ("table", "bars")]
        linked = {"edges": feeds + [{"from": src, "to": dst, "kind": "interaction"} for src, dst in ring]}
        assert pt.interaction_edge_errors(linked, types.get, ROSTER) == []
        assert pt.find_data_cycle(pt.net_data_edges([], linked, set(), set())) is None
        fed = {"edges": feeds + [{"from": src, "to": dst} for src, dst in ring]}
        assert pt.find_data_cycle(pt.net_data_edges([], fed, set(), set())) is not None

    def test_two_visualizations_that_highlight_nothing_are_refused(self):
        # No category a package declares is such a visualization; a manifest
        # the schema refuses could still name one, and the roster reads it.
        roster = dict(ROSTER, **{"acme.views/plain": {"category": "vis_plain", "bidirectional": True}})
        types = {"t1": "acme.views/plain@1", "t2": "acme.views/plain@1"}
        plan = {"edges": [{"from": "t1", "to": "t2", "kind": "interaction"}]}
        (err,) = pt.interaction_edge_errors(plan, types.get, roster)
        assert "two views when one of them highlights what it receives (autk-grammar, vis-simple, vis-vega)" in err
        assert "'t1' is plain" in err

    def test_pool_to_pool_is_legal_both_directions(self):
        # Two Data Pools linked by an interaction edge, as the canvas links
        # them: one flags the other's rows its `linked` column names.
        types = dict(TYPES, pool2="curio.builtin/data-pool")
        for src, dst in (("pool", "pool2"), ("pool2", "pool")):
            plan = {"edges": [{"from": src, "to": dst, "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, types.get, ROSTER) == [], (src, dst)

    def test_the_interaction_node_links_to_the_autark_map_alone(self):
        # Data → Interaction → map on data edges, and the node and the map
        # linked both ways: a pick on the map reaches the node.
        types = {
            "edit": "curio.builtin/edit-features@1", "map": "curio.builtin/autk-grammar@1",
            "bars": "curio.builtin/vis-vega@1", "pool": "curio.builtin/data-pool@1",
        }
        feeds = {"from": "edit", "to": "map"}
        for src, dst in (("edit", "map"), ("map", "edit")):
            plan = {"edges": [feeds, {"from": src, "to": dst, "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, types.get, ROSTER) == [], (src, dst)
        for other in ("bars", "pool"):
            plan = {"edges": [{"from": "edit", "to": other}, {"from": "edit", "to": other, "kind": "interaction"}]}
            (err,) = pt.interaction_edge_errors(plan, types.get, ROSTER)
            assert "joins the edit-features node to an autk-grammar map it feeds, and to no other node" in err
        # It is no pool: the other rules name the Data Pool alone.
        pools, _ = pt.interaction_roles(ROSTER)
        assert pools == {"curio.builtin/data-pool"}

    def test_the_interaction_node_links_only_to_a_map_it_feeds_and_the_refusal_names_the_fix(self):
        types = {"edit": "curio.builtin/edit-features@1", "map": "curio.builtin/autk-grammar@1", "tracts": "curio.builtin/data-loading@1"}
        link = {"from": "edit", "to": "map", "kind": "interaction"}
        # The map is fed by the data, not by the node.
        plan = {"edges": [{"from": "tracts", "to": "map"}, link]}
        (err,) = pt.interaction_edge_errors(plan, types.get, ROSTER)
        assert "'edit' does not feed 'map': add a data edge from 'edit' to 'map'" in err
        # A data edge the saved dataflow already holds feeds it.
        assert pt.interaction_edge_errors({"edges": [link]}, types.get, ROSTER, [("edit", "map")]) == []
        # Fed the other way round is not fed.
        assert len(pt.interaction_edge_errors({"edges": [link]}, types.get, ROSTER, [("map", "edit")])) == 1

    def test_the_map_editor_rule_reads_the_behavior_never_the_id(self):
        # A package's own Map Editor and map, named for what they do and not
        # for the built-in ids, get the rule; a template that only borrows the
        # built-in id's name does not.
        roster = dict(ROSTER, **{
            "acme.edits/editor": {"category": "data", "bidirectional": True, "behavior": "edit-features"},
            "acme.maps/street-map": {"category": "vis_grammar", "bidirectional": True, "behavior": "autk-grammar"},
            "acme.copy/edit-features": {"category": "data", "bidirectional": True},
        })
        types = {
            "edit": "acme.edits/editor@1", "map": "acme.maps/street-map@2", "bars": "curio.builtin/vis-vega@1",
            "pool": "curio.builtin/data-pool@1", "copy": "acme.copy/edit-features@1",
        }
        feeds = {"from": "edit", "to": "map"}
        for src, dst in (("edit", "map"), ("map", "edit")):
            plan = {"edges": [feeds, {"from": src, "to": dst, "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, types.get, roster) == [], (src, dst)
        plan = {"edges": [{"from": "edit", "to": "bars"}, {"from": "edit", "to": "bars", "kind": "interaction"}]}
        (err,) = pt.interaction_edge_errors(plan, types.get, roster)
        assert "joins the editor node to an autk-grammar or street-map map it feeds, and to no other node" in err
        # The look-alike is a pool, as any other template with the handle is.
        assert pt.interaction_edge_errors(
            {"edges": [{"from": "copy", "to": "pool", "kind": "interaction"}]}, types.get, roster
        ) == []
        pools, _ = pt.interaction_roles(roster)
        assert pools == {"curio.builtin/data-pool", "acme.copy/edit-features"}

    def test_unknown_template_fails_open(self):
        plan = {"edges": [{"from": "vis", "to": "mystery", "kind": "interaction"}]}
        assert pt.interaction_edge_errors(plan, self.type_of, ROSTER) == []
        types = dict(TYPES, other="acme.maps/unlisted@1")
        plan = {"edges": [{"from": "other", "to": "pool", "kind": "interaction"}]}
        assert pt.interaction_edge_errors(plan, types.get, ROSTER) == []

    def test_data_edges_are_never_judged(self):
        plan = {"edges": [{"from": "vis", "to": "combine"}]}
        assert pt.interaction_edge_errors(plan, self.type_of, ROSTER) == []

    def test_a_packages_visualization_is_capable_when_it_declares_it(self):
        roster = dict(ROSTER, **{"acme.maps/autk-map": {"category": "vis_grammar", "bidirectional": True}})
        types = {"m": "acme.maps/autk-map@2", "s": "curio.builtin/vis-simple", "p": "curio.builtin/data-pool"}
        for v in ("m", "s"):
            plan = {"edges": [{"from": v, "to": "p", "kind": "interaction"}]}
            assert pt.interaction_edge_errors(plan, types.get, roster) == []
        # Without the declaration it is refused like any other node.
        roster["acme.maps/autk-map"] = {"category": "vis_grammar"}
        plan = {"edges": [{"from": "m", "to": "p", "kind": "interaction"}]}
        assert len(pt.interaction_edge_errors(plan, types.get, roster)) == 1

    def test_the_roles_come_from_the_built_in_manifest(self):
        from utk_curio.backend.app.packages import service as packages_services
        from utk_curio.backend.app.packages.application.agent_reads import _catalog_manifests
        from utk_curio.backend.app.packages.application.templates import _template_entry

        manifest = _catalog_manifests()["curio.builtin@1"]
        roster = {
            row["id"]: row
            for row in (_template_entry(manifest.package_id, t) for t in manifest.templates)
        }
        pools, visualizations = pt.interaction_roles(roster)
        assert pools == {"curio.builtin/data-pool"}
        assert visualizations == {
            "curio.builtin/vis-vega", "curio.builtin/vis-simple", "curio.builtin/autk-grammar",
        }
        assert packages_services  # the roster rows are the packages layer's own


class TestDataEdgeProblems:
    @pytest.mark.parametrize("case", CONNECTIONS, ids=[case["name"] for case in CONNECTIONS])
    def test_a_plan_is_refused_what_the_canvas_does_not_draw(self, case):
        templates = {"test.ports/source": {"outputs": [{"types": port} for port in case["hands"]]},
                     "test.ports/target": {"inputs": [{"types": port} for port in case["reads"]]}}
        types = {"a": "test.ports/source@1", "b": "test.ports/target"}
        problems = pt.data_edge_problems({"edges": [{"from": "a", "to": "b"}]}, types.get, templates)
        assert [problem["why"] for problem in problems] == ([case["why"]] if case["why"] else [])

    def test_what_it_does_not_know_and_a_target_of_no_input_are_refused_nothing(self):
        """The page draws none of these; a plan's fan-in check refuses the last."""
        table = {"inputs": [{"types": ["DATAFRAME"]}], "outputs": [{"types": ["RASTER"]}]}
        templates = {"test.ports/table": table, "test.ports/note": {"inputs": [], "outputs": []}, "test.ports/bare": {}}
        for ends in (("gone", "table"), ("table", "gone"), ("bare", "table"), ("table", "note")):
            types = dict(zip("ab", (f"test.ports/{end}" for end in ends)))
            assert pt.data_edge_problems({"edges": [{"from": "a", "to": "b"}]}, types.get, templates) == [], ends


class TestHelpers:
    def test_template_suffix_and_strip(self):
        assert pt.strip_type_version("curio.builtin/data-pool@1") == "curio.builtin/data-pool"
        assert pt.template_suffix("curio.builtin/vis-vega@1") == "vis-vega"
        assert pt.template_suffix(None) == ""

    def test_is_interaction_edge_reads_spec_and_plan_shapes(self):
        assert pt.is_interaction_edge({"type": "Interaction"})
        assert pt.is_interaction_edge({"kind": "interaction"})
        assert not pt.is_interaction_edge({"sourceHandle": "out"})

    def test_format_cycle_uses_labels(self):
        assert pt.format_cycle(["a", "b", "a"], {"a": "A", "b": "B"}.get) == "A → B → A"

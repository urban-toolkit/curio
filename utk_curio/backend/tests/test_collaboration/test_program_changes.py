"""A program's change of a dataflow (``POST /api/projects/<id>/changes``).

A program sends parts of the dataflow as it read them (``from``) and as it
wants them (``to``). The change is made on the dataflow as it is by then, in
every open tab, all of it or none, as one version of the dataflow's history.

alice owns the dataflow, bob is an editor she invited, and carol watches
(``test_history.py``'s ``kept``).
"""

from __future__ import annotations

import copy

import pytest

from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, hold_own_package

from .test_dataflow_docs import room  # noqa: F401 - kept is made of it
from .test_history import _auth, _code_of, _http, _node_ids, _points, _set_fields, _synced, _type, kept  # noqa: F401

CODE = "curio.builtin/python-computation"


def _read(kept) -> dict:
    return _http(kept).get(f"/api/projects/{kept.project_id}", headers=_auth(kept)).get_json()["spec"]["dataflow"]


def _change(kept, was, wanted, label=None, name: str = "alice"):
    return _http(kept).post(f"/api/projects/{kept.project_id}/changes", headers=_auth(kept, name),
                            json={"from": was, "to": wanted, "label": label})


def _node(flow: dict, node_id: str) -> dict:
    return next(node for node in flow["nodes"] if node["id"] == node_id)


def _with_a_summary(was: dict) -> dict:
    """*was* with new code in its loader, and a node added that reads it."""
    wanted = copy.deepcopy(was)
    _node(wanted, "loader")["content"] = "x = 2\n"
    wanted["nodes"].append({"id": "summary", "type": CODE, "x": 300, "y": 400, "content": "return input_0\n"})
    wanted["edges"].append({"id": "e3", "source": "loader", "target": "summary",
                            "sourceHandle": "out", "targetHandle": "in"})
    return wanted


def test_a_change_reaches_every_tab_as_one_version_named_after_it(kept):
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    was = _read(kept)

    answer = _change(kept, was, _with_a_summary(was), "Summed up")

    assert answer.status_code == 200, answer.get_json()
    for tab in (alice, bob):
        tab.pump()
        flow = tab.dataflow()
        assert _code_of(flow, "loader") == "x = 2\n"
        assert _code_of(flow, "summary") == "return input_0\n"
        assert [edge["id"] for edge in flow["edges"]] == ["e1", "e2", "e3"]
    said, now = answer.get_json()["dataflow"], _read(kept)
    assert (said["nodes"], said["edges"]) == (now["nodes"], now["edges"])
    newest = _points(kept)[-1]
    assert (newest["what"], newest["by"]["name"]) == ("Summed up", "Alice")
    entries = _http(kept).get(f"/api/projects/{kept.project_id}/history/nodes/loader",
                              headers=_auth(kept)).get_json()["entries"]
    assert (entries[-1]["label"], entries[-1]["code"], entries[-1]["before"]) == ("Summed up", "x = 2\n", "x = 1\n")


def test_a_change_over_what_someone_typed_since_lands_nothing_and_says_where(kept):
    bob = _synced(kept, "bob")
    was = _read(kept)
    bob.edit(_type("# bob was here\n"))

    answer = _change(kept, was, _with_a_summary(was))

    assert answer.status_code == 409, answer.get_json()
    assert answer.get_json()["error"].endswith(": nodes/loader/content")
    now = _read(kept)
    assert _code_of(now, "loader") == "# bob was here\nx = 1\n"
    assert _node_ids(now) == ["loader", "shaper", "chart"]
    assert [edge["id"] for edge in now["edges"]] == ["e1", "e2"]


def test_what_others_changed_elsewhere_stays(kept):
    bob = _synced(kept, "bob")
    was = _read(kept)
    bob.edit(_type("# bob was here\n", node="shaper"))
    bob.edit(_set_fields(task="Bob's goal"))

    answer = _change(kept, was, _with_a_summary(was))

    assert answer.status_code == 200, answer.get_json()
    now = _read(kept)
    assert _code_of(now, "shaper") == "# bob was here\ny = x\n"
    assert now["task"] == "Bob's goal"
    assert _code_of(now, "summary") == "return input_0\n"


def test_a_part_the_change_does_not_hold_stays(kept):
    was = _read(kept)

    answer = _change(kept, was, {"task": "Shade in summer"})

    assert answer.status_code == 200, answer.get_json()
    assert _read(kept) == {**was, "task": "Shade in summer"}


def test_a_node_moved_since_goes_with_its_connections_and_one_someone_worked_in_stays(kept):
    was = _read(kept)
    rows = {"name": "rows", "type": "number", "default": 5}
    since = _change(kept, {"nodes": [{"id": "loader", "content": "x = 1\n"}, {"id": "shaper"}, {"id": "chart", "x": 600}]},
                    {"nodes": [{"id": "loader", "content": "x = 3\n"}, {"id": "shaper", "metadata": {"widgets": [rows]}},
                               {"id": "chart", "x": 700, "width": 500, "height": 400}]})
    assert since.status_code == 200, since.get_json()

    def without(node_id):
        return {**was, "nodes": [node for node in was["nodes"] if node["id"] != node_id]}

    for worked_in in ("loader", "shaper"):
        refused = _change(kept, was, without(worked_in))
        assert refused.status_code == 409, refused.get_json()
        assert refused.get_json()["error"].endswith(f": nodes/{worked_in}")
    gone = _change(kept, was, without("chart"))
    assert gone.status_code == 200, gone.get_json()
    now = _read(kept)
    assert _node_ids(now) == ["loader", "shaper"]
    assert [edge["id"] for edge in now["edges"]] == ["e1"]


def _with_a_chart_of_two(was: dict, name: str) -> dict:
    """*was* with a chart of the loader and the shaper, whose document draws the
    input it calls *name*, in place of the one there."""
    wanted = copy.deepcopy(was)
    wanted["nodes"] = [node for node in wanted["nodes"] if node["id"] != "chart"]
    wanted["nodes"].append({"id": "both", "type": "curio.builtin/vis-vega", "x": 600, "y": 20, "content": f'{{"data": {{"name": "{name}"}}}}'})
    wanted["edges"] = [wanted["edges"][0], *(
        {"id": f"b{at}", "source": source, "target": "both", "sourceHandle": "out", "targetHandle": circle}
        for at, (source, circle) in enumerate((("loader", "in"), ("shaper", "in_1")))
    )]
    return wanted


def test_a_connection_it_takes_out_has_the_names_of_the_others_follow_their_inputs(kept):
    """A chart counts its inputs, and the server moves none to another circle:
    the name the chart typed for its second input was its first's then. The
    same change of every tab, in one version, which a version put back undoes."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    was = _read(kept)
    assert _change(kept, was, _with_a_chart_of_two(was, "input_1")).status_code == 200
    was, version = _read(kept), _points(kept)[-1]["id"]

    answer = _change(kept, {"edges": was["edges"]}, {"edges": [edge for edge in was["edges"] if edge["id"] != "b0"]}, "Shaper alone")

    assert answer.status_code == 200, answer.get_json()
    for tab in (alice, bob):
        tab.pump()
        assert _code_of(tab.dataflow(), "both") == '{"data": {"name": "input_0"}}'
        assert [(edge["id"], edge["targetHandle"]) for edge in tab.dataflow()["edges"]] == [("e1", "in"), ("b1", "in_1")]
    assert (_points(kept)[-1]["what"], _points(kept)[-1]["parent"]) == ("Shaper alone", version)
    back = _http(kept).post(f"/api/projects/{kept.project_id}/history/{version}/put-back", headers=_auth(kept))
    assert back.status_code == 200, back.get_json()
    assert _code_of(_read(kept), "both") == '{"data": {"name": "input_1"}}'


def test_a_map_of_a_package_only_the_owner_has_follows_too(kept):
    """Only the manifest in alice's store, as Save as package node writes it, says what its node is."""
    hold_own_package(kept.users["alice"])
    was = _read(kept)
    wanted = _with_a_chart_of_two(was, "input_1")
    _node(wanted, "both").update(type=OWN_AUTARK, content='{"map": {"layerRefs": [{"dataRef": "input_1"}]}}')
    assert _change(kept, was, wanted).status_code == 200
    was = _read(kept)

    answer = _change(kept, {"edges": was["edges"]}, {"edges": [edge for edge in was["edges"] if edge["id"] != "b0"]})

    assert answer.status_code == 200, answer.get_json()
    assert _code_of(_read(kept), "both") == '{"map": {"layerRefs": [{"dataRef": "input_0"}]}}'


def test_a_document_it_writes_itself_as_it_takes_a_connection_out_stays_as_it_wrote_it(kept):
    was = _read(kept)
    assert _change(kept, was, _with_a_chart_of_two(was, "input_1")).status_code == 200
    was = _read(kept)
    wanted = copy.deepcopy(was)
    wanted["edges"] = [edge for edge in wanted["edges"] if edge["id"] != "b0"]
    _node(wanted, "both")["content"] = '{"data": {"name": "input_0"}, "mark": "bar"}'

    assert _change(kept, was, wanted).status_code == 200
    assert _code_of(_read(kept), "both") == '{"data": {"name": "input_0"}, "mark": "bar"}'


def test_a_connection_whose_names_cannot_follow_stays(kept, monkeypatch, tmp_path):
    """No change of it lands with a name left to another input."""
    from utk_curio.common import autk_data_compiler

    was = _read(kept)
    assert _change(kept, was, _with_a_chart_of_two(was, "input_1")).status_code == 200
    was = _read(kept)
    monkeypatch.setattr(autk_data_compiler, "compiler_path", lambda root=None: tmp_path / "none.cjs")

    refused = _change(kept, {"edges": was["edges"]}, {"edges": [edge for edge in was["edges"] if edge["id"] != "b0"]})

    assert refused.status_code == 503, refused.get_json()
    assert refused.get_json()["error"].startswith("Nothing was changed. The Autark data compiler is missing"), refused.get_json()
    assert _read(kept) == was


def test_a_change_sent_again_changes_nothing(kept):
    was = _read(kept)
    wanted = _with_a_summary(was)
    first = _change(kept, was, wanted, "Once")
    versions = len(_points(kept))

    again = _change(kept, was, wanted, "Once")

    assert (first.status_code, again.status_code) == (200, 200), again.get_json()
    assert again.get_json() == first.get_json()
    assert len(_points(kept)) == versions


@pytest.mark.parametrize("wanted, why", [
    ({"nodes": [{"id": "n", "type": CODE, "x": 0, "y": 0, "content": {"mark": "bar"}}]}, "nodes/n/content: "),
    ({"nodes": [{"id": "n", "type": CODE, "x": 0}]}, "nodes/n: 'y' is a required property"),
    ({"nodes": [{"id": "n", "type": CODE, "x": 0, "y": 0, "widgets": []}]}, "widgets outside its metadata"),
    ({"nodes": [{"type": CODE, "x": 0, "y": 0}]}, "nodes: send a list, each entry with an id of its own"),
    ({"nodes": [{"id": "n", "type": CODE, "x": 0, "y": 0}] * 2}, "nodes: send a list, each entry with an id of its own"),
    ({"edges": [{"id": "e", "source": "loader", "target": "gone"}]}, "edges/e: it joins a node"),
    ({"edges": [{"id": "e", "source": "loader", "target": "chart"}]}, "edges/e: its input has a connection already"),
    ({"scenarios": [{"id": name, "name": name, "color": "#1d3557", "nodes": ["loader"]} for name in ("one", "two")]},
     "Node loader is in two scenarios"),
    ("nodes", "Send the parts of spec.dataflow"),
    ({"dataflow": {"task": "Shade in summer"}}, "Send the parts of spec.dataflow"),
])
def test_a_change_no_dataflow_can_take_lands_nothing_and_says_why(kept, wanted, why):
    """A node field the doc has no place for, such as ``widgets``, would leave
    every tab without the dataflow."""
    alice = _synced(kept, "alice")
    was = _read(kept)

    answer = _change(kept, {}, wanted)

    assert answer.status_code == 400, answer.get_json()
    assert why in answer.get_json()["error"]
    assert _read(kept) == was
    alice.edit(_type("# still here\n"))
    assert _code_of(_read(kept), "loader") == "# still here\nx = 1\n"


def test_an_input_of_its_own_and_a_link_between_views_are_no_taken_input(kept):
    answer = _change(kept, {}, {"edges": [
        {"id": "second", "source": "loader", "target": "chart", "sourceHandle": "out", "targetHandle": "in_1"},
        {"id": "link", "source": "shaper", "target": "chart", "type": "Interaction",
         "sourceHandle": "in/out", "targetHandle": "in/out"},
    ]})

    assert answer.status_code == 200, answer.get_json()
    assert [edge["id"] for edge in _read(kept)["edges"]] == ["e1", "e2", "second", "link"]


def test_what_was_wrong_with_a_node_already_does_not_stop_a_change_of_it(kept):
    from utk_curio.backend.app.projects import storage

    spec = storage.read_spec(kept.owner_key, kept.project_id)
    _node(spec["dataflow"], "loader")["out"] = {"type": "string"}
    storage.write_spec(kept.owner_key, kept.project_id, spec)

    answer = _change(kept, {"nodes": [{"id": "loader", "content": "x = 1\n"}]},
                     {"nodes": [{"id": "loader", "content": "x = 2\n"}]})

    assert answer.status_code == 200, answer.get_json()
    assert _code_of(_read(kept), "loader") == "x = 2\n"


def test_the_name_the_installs_the_agents_and_their_selections_stay(kept):
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(kept.owner_key, kept.project_id)
    picked = {"*": {"field": "id", "values": [1]}}
    _node(spec["dataflow"], "chart")["metadata"] = {"sharedSelections": picked}
    spec["dataflow"]["agents"] = ["agent.curio.node-builder@1"]
    dataflow_docs.write(kept.owner_key, kept.project_id, spec, dataflow_docs.person(kept.owner_key, "test"))
    was = dataflow_docs.read(kept.owner_key, kept.project_id)["dataflow"]
    wanted = {**was, "name": "Other", "packages": ["a.b@1"], "datasets": [], "agents": [], "description": "New"}
    wanted["nodes"] = [{**node, "metadata": {}} if node["id"] == "chart" else node for node in was["nodes"]]

    answer = _change(kept, was, wanted)

    assert answer.status_code == 200, answer.get_json()
    now = dataflow_docs.read(kept.owner_key, kept.project_id)["dataflow"]
    assert (now["agents"], _node(now, "chart")["metadata"]) == (["agent.curio.node-builder@1"],
                                                                {"sharedSelections": picked})
    assert now == {**was, "description": "New"}


def test_an_invited_editor_may_change_it_and_no_one_else(kept):
    allowed = _change(kept, {"task": ""}, {"task": "Bob's goal"}, name="bob")
    assert allowed.status_code == 200, allowed.get_json()
    assert _points(kept)[-1]["by"]["name"] == "Bob"

    refused = _change(kept, {"task": "Bob's goal"}, {"task": "Carol's goal"}, name="carol")
    assert refused.status_code == 403, refused.get_json()
    assert _read(kept)["task"] == "Bob's goal"


def test_a_plans_undo_counts_a_programs_code_as_its_persons(kept):
    """What a plan's Undo asks before it takes away nodes someone wrote in."""
    from utk_curio.backend.app.collaboration import history

    _synced(kept, "alice")
    point = _points(kept)[-1]
    assert _change(kept, {"nodes": [{"id": "loader", "content": "x = 1\n"}]},
                   {"nodes": [{"id": "loader", "content": "x = 1\ny = 2\n"}]}).status_code == 200

    typed = history.typed_since(kept.owner_key, kept.project_id, point, ["loader", "shaper"])

    assert {node: [by["name"] for by in people] for node, people in typed.items()} == {"loader": ["Alice"]}

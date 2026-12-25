"""An agent's selection, kept in the dataflow's doc for everyone, at the doc's
door (``collaboration/dataflow_docs.py``, ``doc_mapping.py``).

An agent's selection is an entry of a node's ``sharedSelections`` map, by view.
Only the server's writers add or change one: what a tab's change adds to the
map or changes in it is put back at once, for every tab, while an entry a tab
takes out stays out, so a person's Clear takes it off for everyone. The
history's version of a tab's change holds the map as put back, and a version
put back brings back the entries it held. The owner's whole-dataflow PUT keeps
the doc's entries, a dataflow a person makes anew holds none, and a copy Curio
makes itself keeps them.

alice owns the dataflow, bob is an editor she invited, and carol watches. The
tabs are pycrdt docs syncing over a Flask-SocketIO test client
(``_ydoc_client.py``). New names are imported inside each test, so the module
imports on a checkout without them and each test fails on its own.
"""

from __future__ import annotations

import copy
import json

import pytest

from utk_curio.backend.tests._support.curio_account import curios_key

from .test_dataflow_docs import room  # noqa: F401 - room is a fixture
from .test_guest_copy_rooms import SPEC as EXAMPLE
from .test_guest_copy_rooms import _type as _guest_types
from .test_guest_copy_rooms import guests  # noqa: F401 - guests is a fixture
from .test_history import _add_node, _auth, _code_of, _dataflow_at, _http, _node_ids, _points, _synced, _type
from .test_history import kept  # noqa: F401 - kept is a fixture

#: The agent whose selections these are.
VIEW_ANALYST = "agent.curio.view-analyst@1"

#: The View Analyst's selections, as a write keeps them (``shared_selections.capped``):
#: one in a chart's one view, the same view picked again, and one in a map of
#: an Autark node of several views.
PICKED = {"field": "id", "values": [1142, 1207], "agent": "View Analyst", "coord": VIEW_ANALYST,
          "changeId": "c1", "asker": {"account": "1", "name": "Alice"}, "at": "2026-12-19T20:15:00Z"}
PICKED_AGAIN = {**PICKED, "values": [3], "changeId": "c2", "at": "2026-12-19T20:16:00Z"}
ROOFS = {"field": "roof_id", "values": ["r1", "r2"], "layer": "roofs", "agent": "View Analyst",
         "coord": VIEW_ANALYST, "changeId": "c3"}
#: What a tab writes as an agent's selection.
FORGED = {"field": "id", "values": [9], "agent": "View Analyst"}


def _metadata(flow: dict, node_id: str) -> dict:
    node = next(node for node in flow["nodes"] if node["id"] == node_id)
    return node.get("metadata") or {}


def _selections(flow: dict, node_id: str) -> dict:
    """The agents' selections *flow* holds on *node_id*, by view."""
    return _metadata(flow, node_id).get("sharedSelections", {})


def _held(flow: dict) -> dict:
    """The agents' selections *flow* holds, by node and view."""
    return {node["id"]: _selections(flow, node["id"]) for node in flow["nodes"] if _selections(flow, node["id"])}


def _agent_selects(room, node_id: str, view: str, entry: dict) -> None:
    """The View Analyst's selection *entry* in *view* of *node_id*, written as
    the server's writers write one."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    actor = dataflow_docs.by_agent(VIEW_ANALYST, room.users["alice"].id, "select")
    with dataflow_docs.writing(room.owner_key, room.project_id, actor) as spec:
        node = next(node for node in spec["dataflow"]["nodes"] if node["id"] == node_id)
        node.setdefault("metadata", {}).setdefault("sharedSelections", {})[view] = copy.deepcopy(entry)
    assert spec.written is not None and spec.written.wrote is True, spec.written


def _tab_sets(node_id: str, view: str, entry: dict):
    """A change that writes *entry* in *view* of *node_id*'s map of the
    agents' selections, straight into the doc."""

    def change(doc):
        from pycrdt import Map

        from utk_curio.backend.app.collaboration import doc_mapping

        doc.get("nodes", type=Map)[node_id]["sharedSelections"][view] = doc_mapping.encode(entry)

    return change


def _clear(node_id: str, view: str):
    """A person's Clear of *view* of *node_id*, as the canvas writes a change
    of its dataflow into the doc its tab holds."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        before = doc_mapping.doc_to_dataflow(doc)
        after = copy.deepcopy(before)
        metadata = _metadata(after, node_id)
        del metadata["sharedSelections"][view]
        if not metadata["sharedSelections"]:
            del metadata["sharedSelections"]
        doc_mapping.apply_dataflow(doc, before, after)

    return change


def _together(*changes):
    """*changes* made in one transaction, as one change of a tab."""

    def change(doc):
        for each in changes:
            each(doc)

    return change


def _all_ok(acks: list) -> bool:
    return bool(acks) and all(ack.get("ok") is True for ack in acks)


# ---------------------------------------------------------------------------
# A tab's change to the agents' selections
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["alice", "bob"])
def test_an_entry_a_tab_adds_is_taken_out_for_every_tab(room, who):
    """The owner's tab and an editor's alike: an entry a tab writes into a
    node's map of the agents' selections is taken out at once, in that tab's
    own doc too, and neither the server's doc nor the file holds it."""
    tabs = {"alice": _synced(room, "alice"), "bob": _synced(room, "bob")}

    acks = tabs[who].edit(_tab_sets("chart", "*", FORGED))

    assert _all_ok(acks), acks
    for name, tab in tabs.items():
        assert _held(tab.dataflow()) == {}, f"{name}'s tab holds the entry {who}'s tab added"
    assert _held(room.live()["dataflow"]) == {}
    room.docs.flush(room.project_id)
    assert _held(room.on_disk()["dataflow"]) == {}


@pytest.mark.parametrize("who", ["alice", "bob"])
def test_an_entry_a_tab_changes_is_put_back_as_the_agent_wrote_it(room, who):
    tabs = {"alice": _synced(room, "alice"), "bob": _synced(room, "bob")}
    _agent_selects(room, "chart", "*", PICKED)
    for name, tab in tabs.items():
        assert _held(tab.dataflow()) == {"chart": {"*": PICKED}}, f"the agent's selection never reached {name}"

    acks = tabs[who].edit(_tab_sets("chart", "*", {**PICKED, "values": [9]}))

    assert _all_ok(acks), acks
    for name, tab in tabs.items():
        assert _held(tab.dataflow()) == {"chart": {"*": PICKED}}, f"{name}'s tab holds the entry {who}'s tab changed"
    assert _held(room.live()["dataflow"]) == {"chart": {"*": PICKED}}
    room.docs.flush(room.project_id)
    assert _held(room.on_disk()["dataflow"]) == {"chart": {"*": PICKED}}


def test_a_tab_that_sets_the_agents_older_entry_again_leaves_the_agents_newest(room):
    """bob's tab took the agent's first selection, and not yet its second, in
    the same view, when it writes the first again: the agent's second stays,
    in every tab."""
    alice, bob = _synced(room, "alice"), _synced(room, "bob")
    _agent_selects(room, "chart", "*", PICKED)
    assert _held(bob.dataflow()) == {"chart": {"*": PICKED}}
    _agent_selects(room, "chart", "*", PICKED_AGAIN)  # bob's tab has not taken it

    acks = bob.edit(_tab_sets("chart", "*", PICKED))

    assert _all_ok(acks), acks
    for name, tab in (("alice", alice), ("bob", bob)):
        assert _held(tab.dataflow()) == {"chart": {"*": PICKED_AGAIN}}, name
    assert _held(room.live()["dataflow"]) == {"chart": {"*": PICKED_AGAIN}}


@pytest.mark.parametrize("who", ["alice", "bob"])
def test_a_persons_clear_takes_the_agents_entry_off_for_everyone(room, who):
    tabs = {"alice": _synced(room, "alice"), "bob": _synced(room, "bob")}
    _agent_selects(room, "chart", "*", PICKED)
    _agent_selects(room, "chart", "roofs", ROOFS)
    tabs[who].pump()

    acks = tabs[who].edit(_clear("chart", "*"))

    assert _all_ok(acks), acks
    for name, tab in tabs.items():
        assert _held(tab.dataflow()) == {"chart": {"roofs": ROOFS}}, name
    assert _held(room.live()["dataflow"]) == {"chart": {"roofs": ROOFS}}
    room.docs.flush(room.project_id)
    assert _held(room.on_disk()["dataflow"]) == {"chart": {"roofs": ROOFS}}


def test_a_stale_tabs_clear_of_one_view_leaves_the_agents_new_entry_in_another(room):
    """bob's tab clears the agent's selection in the chart's one view before
    it took the agent's new one in another view: his Clear takes off the one
    he saw, and the new one stays, in every tab."""
    alice, bob = _synced(room, "alice"), _synced(room, "bob")
    _agent_selects(room, "chart", "*", PICKED)
    cleared = bob.hold(_clear("chart", "*"))
    _agent_selects(room, "chart", "roofs", ROOFS)

    ack = bob.release(cleared)

    assert ack.get("ok") is True, ack
    for name, tab in (("alice", alice), ("bob", bob)):
        assert _held(tab.dataflow()) == {"chart": {"roofs": ROOFS}}, name
    assert _held(room.live()["dataflow"]) == {"chart": {"roofs": ROOFS}}


def test_a_watchers_entry_is_dropped(room):
    from utk_curio.backend.app.collaboration.events import READ_ONLY_REFUSAL

    alice, carol = room.tab("alice"), room.tab("carol")
    alice.sync()
    assert carol.sync()["role"] == "watcher"

    acks = carol.edit(_tab_sets("chart", "*", FORGED))

    assert acks == [{"ok": False, "error": "read_only", "message": READ_ONLY_REFUSAL}]
    assert _held(alice.dataflow()) == {}
    assert _held(room.live()["dataflow"]) == {}
    assert room.logged(alice.doc_id) == [], "a watcher's entry reached the log"


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

def test_the_version_of_a_tabs_change_holds_no_entry_it_added(kept):
    """alice's tab adds a node with an entry of its own, and then types in
    another, each in one change with an entry it writes into a node's map of
    the agents' selections. The version each change makes holds the node or
    the typing, with the agent's selection the doc held, and no entry of
    hers."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice = _synced(kept, "alice")
    _agent_selects(kept, "chart", "*", PICKED)
    alice.pump()
    count = len(_points(kept))

    added = _add_node("extra", metadata={"sharedSelections": {"*": FORGED}})
    assert _all_ok(alice.edit(_together(added, _tab_sets("shaper", "*", FORGED))))
    assert _all_ok(alice.edit(_together(_type("# typed\n"), _tab_sets("loader", "*", FORGED))))
    kept.clock.now += history.TYPING_PAUSE_S + 1
    dataflow_docs.flush_due(kept.clock.now)

    made = _points(kept)[count:]
    assert [point["kind"] for point in made] == ["graph", "typing"], made
    graph, typing = (_dataflow_at(kept, point["id"]) for point in made)
    assert "extra" in _node_ids(graph)
    assert _code_of(typing, "loader") == "# typed\nx = 1\n"
    for flow in (graph, typing, alice.dataflow(), kept.live()["dataflow"]):
        assert _held(flow) == {"chart": {"*": PICKED}}, flow["nodes"]


def test_a_version_put_back_brings_back_the_agents_selections_it_held(kept):
    """The agent selects in the chart, and alice's next change makes a
    version. The agent then picks again and selects elsewhere; putting that
    version back brings its selections back for every tab, and only them."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    _agent_selects(kept, "chart", "*", PICKED)
    alice.pump()
    alice.edit(_add_node("extra"))
    version = history.versions(kept.owner_key, kept.project_id)["head"]
    held = _dataflow_at(kept, version)
    assert "extra" in _node_ids(held) and _held(held) == {"chart": {"*": PICKED}}, held["nodes"]
    _agent_selects(kept, "chart", "*", PICKED_AGAIN)
    _agent_selects(kept, "chart", "roofs", ROOFS)
    _agent_selects(kept, "shaper", "*", PICKED)
    assert _held(alice.dataflow()) == {"chart": {"*": PICKED_AGAIN, "roofs": ROOFS}, "shaper": {"*": PICKED}}

    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/{version}/put-back",
                              headers=_auth(kept, "bob"))

    assert answer.status_code == 200, answer.get_json()
    for where, flow in (("alice's tab", alice.dataflow()), ("the server's doc", kept.live()["dataflow"])):
        assert _held(flow) == {"chart": {"*": PICKED}}, where


# ---------------------------------------------------------------------------
# The whole-dataflow PUT, and dataflows made anew
# ---------------------------------------------------------------------------

def test_the_owners_whole_dataflow_put_keeps_the_docs_entries(room):
    """alice saves the whole dataflow with an entry on a node that has none
    and without the agent's on another: the doc keeps its own, the agent's
    in place and no other."""
    alice = _synced(room, "alice")
    _agent_selects(room, "chart", "*", PICKED)
    sent = room.on_disk()
    assert _held(sent["dataflow"]) == {"chart": {"*": PICKED}}, "the file lacks the agent's selection"
    _metadata(sent["dataflow"], "loader")["sharedSelections"] = {"*": FORGED}
    del _metadata(sent["dataflow"], "chart")["sharedSelections"]
    sent["dataflow"]["name"] = "Put"

    answer = _http(room).put(f"/api/projects/{room.project_id}", headers=_auth(room), json={"spec": sent})

    assert answer.status_code == 200, answer.get_data(as_text=True)
    flow = room.live()["dataflow"]
    assert flow["name"] == "Put", "the PUT did not land"
    assert _held(flow) == {"chart": {"*": PICKED}}
    assert _held(alice.dataflow()) == {"chart": {"*": PICKED}}


def test_a_dataflow_a_person_makes_anew_holds_no_entry(room):
    """A new dataflow or an import, Save a copy and Duplicate each start with
    none of the agents' selections the dataflow they are made from holds."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    _agent_selects(room, "chart", "*", PICKED)
    room.docs.flush(room.project_id)
    assert _held(room.on_disk()["dataflow"]) == {"chart": {"*": PICKED}}, "the source holds no entry to copy"
    spec = {"dataflow": copy.deepcopy(room.live()["dataflow"])}
    made = {}

    answer = _http(room).post("/api/projects", headers=_auth(room),
                              data=json.dumps({"name": "Imported", "spec": spec}))
    assert answer.status_code == 201, answer.get_json()
    made["a new dataflow or an import"] = (room.owner_key, answer.get_json()["id"])
    answer = _http(room).post("/api/projects", headers=_auth(room, "bob"), data=json.dumps(
        {"name": "bob's copy", "spec": spec, "copy_of": room.project_id}))
    assert answer.status_code == 201, answer.get_json()
    made["Save a copy"] = (str(room.users["bob"].id), answer.get_json()["id"])
    answer = _http(room).post(f"/api/projects/{room.project_id}/duplicate", headers=_auth(room))
    assert answer.status_code == 201, answer.get_json()
    made["Duplicate"] = (room.owner_key, answer.get_json()["id"])

    for what, (key, project_id) in made.items():
        flow = dataflow_docs.read(key, project_id)["dataflow"]
        assert "chart" in _node_ids(flow), what
        assert _held(flow) == {}, f"{what} holds an agent's selection"
    assert _held(room.live()["dataflow"]) == {"chart": {"*": PICKED}}, "the source lost its entry"


def test_a_copy_curio_makes_itself_keeps_the_entries(guests):
    """A hosted guest's first change makes the guest's own copy of the
    example, which keeps the agents' selections the example holds."""
    from utk_curio.backend.app.projects import storage

    example = copy.deepcopy(EXAMPLE)
    _metadata(example["dataflow"], "chart")["sharedSelections"] = {"*": PICKED}
    storage.write_spec(curios_key(), guests.example, example)
    tab = guests.tab("A")
    assert _held(tab.dataflow()) == {"chart": {"*": PICKED}}

    acks = tab.edit(_guest_types("# mine\n"))

    assert _all_ok(acks), acks
    copied = guests.live(guests.own("A"))
    assert copied is not None, "the guest's change made no copy"
    assert _code_of(copied, "loader") == "# mine\nx = 1\n"
    assert _held(copied) == {"chart": {"*": PICKED}}
    assert _held(tab.dataflow()) == {"chart": {"*": PICKED}}

"""A dataflow's history, kept by the server as points in its doc's log
(``collaboration/history.py``).

Every change of an open doc is a point of the history, a transaction and its
origin each: a node or a connection added or removed, an agent's change, a
person's typing once they pause or leave the editor, a run, a Map Editor edit,
File > Save, a version or a node's code put back. A version is the doc rebuilt
up to its point, and a node's entries are notes on points. A dataflow with no
points gets them when its doc first opens: the history it carries, imported
once, or the dataflow a node and then a connection at a time. Only the owner
and the editors the owner invited read and change it, and the owner may clear
it before a version.

alice owns the dataflow, bob is an editor she invited, and carol watches. The
tabs are pycrdt docs syncing over a Flask-SocketIO test client
(``_ydoc_client.py``). Nothing waits on a clock: typing is due when a test says
the clock moved. New names are imported inside each test, so the module imports
on a checkout without them and each test fails on its own.
"""

from __future__ import annotations

import copy
import json

import pytest

from .test_dataflow_docs import room  # noqa: F401 - room is a fixture

#: The agent the agent's change here is made as.
BUILDER = "agent.curio.node-builder@1"

#: alice's dataflow, with no history: three nodes and two connections.
FLOW = {
    "dataflow": {
        "nodes": [
            {"id": "loader", "type": "curio.builtin/code", "x": 10, "y": 20, "content": "x = 1\n",
             "out": "DATAFRAME", "in": "DEFAULT", "goal": ""},
            {"id": "shaper", "type": "curio.builtin/code", "x": 300, "y": 20, "content": "y = x\n",
             "out": "DATAFRAME", "in": "DATAFRAME", "goal": ""},
            {"id": "chart", "type": "curio.builtin/vega-lite", "x": 600, "y": 20, "content": "{}",
             "out": "DEFAULT", "in": "DATAFRAME", "goal": ""},
        ],
        "edges": [
            {"id": "e1", "source": "loader", "target": "shaper", "sourceHandle": "out", "targetHandle": "in"},
            {"id": "e2", "source": "shaper", "target": "chart", "sourceHandle": "out", "targetHandle": "in"},
        ],
        "name": "Kept",
        "task": "",
        "timestamp": 1,
        "provenance_id": "Kept",
    },
}


class _Clock:
    """The doc server's clock, which a test moves."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def kept(room, monkeypatch):
    """alice's dataflow as FLOW, with no history, its server's clock the
    test's."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage

    clock = _Clock()
    monkeypatch.setattr(dataflow_docs, "_clock", clock)
    storage.drop_history(room.owner_key, room.project_id)
    storage.write_spec(room.owner_key, room.project_id, copy.deepcopy(FLOW))
    room.clock = clock
    return room


def _auth(room, name: str = "alice") -> dict:
    return {"Authorization": f"Bearer {room.tokens[name]}", "Content-Type": "application/json"}


def _http(room):
    return room.application.test_client()


def _synced(room, name: str):
    tab = room.tab(name)
    ack = tab.sync()
    assert ack["ok"] is True, ack
    return tab


def _points(room) -> list:
    from utk_curio.backend.app.collaboration import history

    return history.points(room.owner_key, room.project_id)


def _dataflow_at(room, point_id: str) -> dict:
    from utk_curio.backend.app.collaboration import history

    flow = history.dataflow_at(room.owner_key, room.project_id, point_id)
    assert flow is not None, f"the version {point_id} does not rebuild"
    return flow


def _node_ids(flow: dict) -> list:
    return [node["id"] for node in flow.get("nodes") or []]


def _code_of(flow: dict, node_id: str):
    return next((node.get("content") for node in flow.get("nodes") or [] if node["id"] == node_id), None)


def _add_node(node_id: str, **fields):
    """A change that adds a node, as a tab's canvas writes one."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        before = doc_mapping.doc_to_dataflow(doc)
        after = copy.deepcopy(before)
        after["nodes"].append({"id": node_id, "type": "curio.builtin/code", "x": 0, "y": 400,
                               "content": "z = 3\n", **fields})
        doc_mapping.apply_dataflow(doc, before, after)

    return change


def _remove_edge(edge_id: str):
    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        before = doc_mapping.doc_to_dataflow(doc)
        after = copy.deepcopy(before)
        after["edges"] = [edge for edge in after["edges"] if edge["id"] != edge_id]
        doc_mapping.apply_dataflow(doc, before, after)

    return change


def _set_fields(**fields):
    """A change to the dataflow's own fields, as a tab's canvas writes one."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        before = doc_mapping.doc_to_dataflow(doc)
        doc_mapping.apply_dataflow(doc, before, {**copy.deepcopy(before), **copy.deepcopy(fields)})

    return change


def _type(text: str, node: str = "loader", at: int = 0):
    def change(doc):
        from pycrdt import Map

        doc.get("nodes", type=Map)[node]["content"].insert(at, text)

    return change


def _erase(text: str, node: str = "loader"):
    """A change that deletes the first *text* in *node*'s code."""

    def change(doc):
        from pycrdt import Map

        content = doc.get("nodes", type=Map)[node]["content"]
        at = str(content).index(text)
        start = len(str(content)[:at].encode("utf-8"))
        del content[start:start + len(text.encode("utf-8"))]

    return change


# ---------------------------------------------------------------------------
# Points the server records
# ---------------------------------------------------------------------------

def test_each_transaction_of_a_batch_is_a_point_of_its_own_named_after_its_origin(kept):
    """Updates applied as one batch, as a burst of typing in a room makes them,
    are each a transaction of their own, and each is a point named after the
    tab that sent it."""
    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping, history

    _synced(kept, "alice")
    entry = kept.server_doc()
    people = {
        "alice": {"user_id": kept.users["alice"].id, "name": "Alice", "role": "owner"},
        "bob": {"user_id": kept.users["bob"].id, "name": "Bob", "role": "editor"},
    }
    before = len(_points(kept))
    with entry.lock:
        changes = []
        for name, node_id in (("alice", "from-alice"), ("bob", "from-bob")):
            was = doc_mapping.doc_to_dataflow(entry.doc)
            now = copy.deepcopy(was)
            now["nodes"].append({"id": node_id, "type": "curio.builtin/code", "x": 0, "y": 0, "content": ""})
            with entry.doc.transaction(origin=f"sid-{name}"):
                doc_mapping.apply_dataflow(entry.doc, was, now)
            updates, entry.updates = entry.updates, []
            touched = history.take_touched(entry)
            start, end = dataflow_docs._append(entry, updates)
            changes.append(history.Change(history.Tab(f"sid-{name}", people[name]), start, end, touched))
        history.recorded(entry, changes)
    made = _points(kept)[before:]
    assert [(p["kind"], p["what"], p["by"]["name"]) for p in made] == [
        ("graph", "Node added", "Alice"), ("graph", "Node added", "Bob"),
    ], made
    assert made[1]["parent"] == made[0]["id"], "the second change is made from the first"
    assert "from-alice" in _node_ids(_dataflow_at(kept, made[0]["id"]))
    assert "from-bob" not in _node_ids(_dataflow_at(kept, made[0]["id"]))
    assert {"from-alice", "from-bob"} <= set(_node_ids(_dataflow_at(kept, made[1]["id"])))


def test_tabs_updates_applied_as_one_batch_are_a_point_per_tab_and_transaction(kept, monkeypatch):
    """Through the server's own batch (``dataflow_docs._apply_batch``):
    updates from several tabs that wait for the doc together are written to
    the log at once, and each is still a point of its own, named after the
    account of the tab that sent it, holding the dataflow up to its change."""
    from .test_doc_batches import _Burst, _sender

    names = {"from-alice": "Alice", "from-bob": "Bob", "from-ana": "Alice"}
    tabs = {"alice": _synced(kept, "alice"), "bob": _synced(kept, "bob"), "ana": _synced(kept, "alice")}
    for tab in tabs.values():
        tab.pump()
    count = len(_points(kept))
    burst = _Burst(kept, monkeypatch)
    answers: dict = {}
    burst.run(*(_sender(tab, _add_node(f"from-{name}"), answers, name) for name, tab in tabs.items()))
    for name in tabs:
        assert all(ack["ok"] for ack in answers.get(name) or [{"ok": False}]), (name, answers.get(name))
    assert max(burst.writes) >= 2, f"no write held more than one tab's update: {burst.writes}"

    made = _points(kept)[count:]
    assert [p["kind"] for p in made] == ["graph"] * 3, made
    held: set = set()
    for i, point in enumerate(made):
        now = {node for node in _node_ids(_dataflow_at(kept, point["id"])) if node in names}
        added = now - held
        assert len(added) == 1, f"point {point['id']} holds {sorted(now)} after {sorted(held)}"
        (node,) = added
        assert (point["what"], point["by"]["name"]) == ("Node added", names[node]), (node, point)
        if i:
            assert point["start"] >= made[i - 1]["end"], "two points of one write share records"
            assert point["parent"] == made[i - 1]["id"]
        held = now
    assert held == set(names)


def test_a_node_a_tab_adds_is_a_version_holding_it(kept):
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    head = history.versions(kept.owner_key, kept.project_id)["head"]
    acks = alice.edit(_add_node("added"))
    assert all(ack["ok"] for ack in acks), acks
    listed = history.versions(kept.owner_key, kept.project_id)
    newest = listed["versions"][-1]
    assert (newest["kind"], newest["what"], newest["by"]["name"]) == ("graph", "Node added", "Alice"), newest
    assert newest["parent"] == head, "a version is made from the version on the canvas"
    assert listed["head"] == newest["id"]
    assert "added" in [node["id"] for node in newest["preview"]["nodes"]]


def test_two_tabs_list_the_same_versions(kept):
    """What either tab changes is one history, which both read the same."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    alice.edit(_add_node("by-alice"))
    bob.pump()
    bob.edit(_remove_edge("e2"))
    alice.pump()
    seen = {}
    for name in ("alice", "bob"):
        answer = _http(kept).get(f"/api/projects/{kept.project_id}/history", headers=_auth(kept, name))
        assert answer.status_code == 200, answer.get_json()
        seen[name] = [(v["id"], v["parent"], v["kind"], v["what"]) for v in answer.get_json()["versions"]]
    assert seen["alice"] == seen["bob"]
    assert [what for _id, _parent, _kind, what in seen["alice"][-2:]] == ["Node added", "Connection deleted"]


def test_a_dataflow_with_no_history_gets_a_point_for_no_node_then_one_a_node_then_one_a_connection(kept):
    """The 10-06 rule, kept by the server: the dataflow with no node, then a
    version per node, then a version per connection, each holding the whole
    graph as it stood, every connection's two nodes among its own (#195), each
    under an id of its own (#186)."""
    from utk_curio.backend.app.collaboration import history

    _synced(kept, "alice")
    listed = history.versions(kept.owner_key, kept.project_id)["versions"]
    flow = FLOW["dataflow"]
    assert len(listed) == 1 + len(flow["nodes"]) + len(flow["edges"]), listed
    assert len({v["id"] for v in listed}) == len(listed), "two versions share an id"
    assert [v["what"] for v in listed] == [""] + ["Node added"] * 3 + ["Connection added"] * 2
    for i, version in enumerate(listed):
        preview = version["preview"]
        held = {node["id"] for node in preview["nodes"]}
        assert len(preview["nodes"]) == min(i, len(flow["nodes"]))
        for edge in preview["edges"]:
            assert edge["source"] in held and edge["target"] in held, (version["id"], edge)
        if i:
            assert version["parent"] == listed[i - 1]["id"]
    last = _dataflow_at(kept, listed[-1]["id"])
    assert [(n["id"], n["content"]) for n in last["nodes"]] == [(n["id"], n["content"]) for n in flow["nodes"]]
    assert [e["id"] for e in last["edges"]] == ["e1", "e2"]


def _earlier_history() -> dict:
    """An earlier history as a canvas saved it: the load's versions, then a
    branch from the second one, each a whole copy of the dataflow, and runs
    and an edit of the loader."""
    flow = FLOW["dataflow"]
    rest = {k: v for k, v in flow.items() if k not in ("nodes", "edges", "timestamp")}
    stamps = [1_790_000_000_000 + step for step in range(5)]
    held = [
        ([], []),
        (flow["nodes"][:1], []),
        (flow["nodes"][:2], []),
        (flow["nodes"][:2], flow["edges"][:1]),
        (flow["nodes"][:1] + [{**flow["nodes"][2], "x": 900}], []),
    ]
    keys = [f"Kept_{stamp}" for stamp in stamps]
    versions = {key: {"dataflow": {"nodes": copy.deepcopy(nodes), "edges": copy.deepcopy(edges), **rest,
                                   "timestamp": stamp}}
                for key, stamp, (nodes, edges) in zip(keys, stamps, held)}
    graph_edges = [
        {"id": f"{keys[0]}_to_{keys[1]}", "source": keys[0], "target": keys[1], "label": "Node added"},
        {"id": f"{keys[1]}_to_{keys[2]}", "source": keys[1], "target": keys[2], "label": "Node added"},
        {"id": f"{keys[2]}_to_{keys[3]}", "source": keys[2], "target": keys[3], "label": "Connection added"},
        {"id": f"{keys[1]}_to_{keys[4]}", "source": keys[1], "target": keys[4], "label": "Node added"},
    ]
    entries = {
        "loader": [
            {"id": 1, "parentId": None, "code": "x = 1\n", "inputs": [], "outputs": ["DATAFRAME"],
             "startTime": "Oct 28 2026 10:1:0", "endTime": "Oct 28 2026 10:1:2"},
            {"id": 2, "parentId": 1, "code": "x = 2\n", "inputs": [], "outputs": [],
             "startTime": "Oct 28 2026 10:2:0", "endTime": "Oct 28 2026 10:2:0",
             "kind": "edit", "label": "Node Builder", "before": "x = 1\n"},
        ],
        "gone-node": [
            {"id": 3, "parentId": None, "code": "gone()\n", "inputs": [], "outputs": [],
             "startTime": "Oct 28 2026 10:3:0", "endTime": "Oct 28 2026 10:3:1"},
        ],
    }
    return {
        "dataflowProvenance": {
            "id": "Kept", "latest": keys[3],
            "graph": {"id": "Kept", "nodes": [{"id": key, "timestamp": stamp} for key, stamp in zip(keys, stamps)],
                      "edges": graph_edges},
            "versions": versions,
        },
        "nodeProvenance": entries,
    }


def test_the_earlier_history_is_imported_once_with_its_ids_times_and_parents(kept):
    """#1204's logs, read once on the dataflow's first open: each version a
    point with its id, time and parent, its dataflow the version's, the tree
    kept as parents along one timeline; each entry a note whose code is the
    entry's; the version on the canvas the one it was. The logs are then set
    aside, and a second open imports nothing."""
    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping, history
    from utk_curio.backend.app.projects import storage

    earlier = _earlier_history()
    storage.write_spec(kept.owner_key, kept.project_id, {**copy.deepcopy(FLOW), **copy.deepcopy(earlier)})
    _synced(kept, "alice")
    points = _points(kept)
    versions = earlier["dataflowProvenance"]["versions"]
    imported = [p for p in points if p["kind"] == "imported"]
    assert [p["id"] for p in imported] == list(versions)
    stamps = {node["id"]: node["timestamp"] for node in earlier["dataflowProvenance"]["graph"]["nodes"]}
    parents = {edge["target"]: edge["source"] for edge in earlier["dataflowProvenance"]["graph"]["edges"]}
    for point in imported:
        assert point["at"] == stamps[point["id"]]
        assert point.get("parent") == parents.get(point["id"]), point
        want = dataflow_docs._normalized(doc_mapping.owned(versions[point["id"]]["dataflow"]))
        assert doc_mapping.same(_dataflow_at(kept, point["id"]), want), point["id"]
    assert history.head_of(points) == earlier["dataflowProvenance"]["latest"]
    listed = history.versions(kept.owner_key, kept.project_id)
    assert listed["head"] == earlier["dataflowProvenance"]["latest"]

    loader = history.entries(kept.owner_key, kept.project_id, "loader", code="x = 1\n")
    assert [(e["id"], e["parentId"], e["code"]) for e in loader["entries"]] == [(1, None, "x = 1\n"), (2, 1, "x = 2\n")]
    assert loader["entries"][1]["kind"] == "edit" and loader["entries"][1]["label"] == "Node Builder"
    assert loader["entries"][1]["before"] == "x = 1\n"
    assert loader["current"] == 1, "the entry in use holds the node's code"
    gone = history.entries(kept.owner_key, kept.project_id, "gone-node")
    assert [e["code"] for e in gone["entries"]] == ["gone()\n"], "an entry whose node is gone keeps its code"

    # Set aside, read by nothing.
    assert not any(key in storage.read_spec(kept.owner_key, kept.project_id) for key in storage.HISTORY_KEYS)
    assert storage.history_sections(kept.owner_key, kept.project_id) == {}
    aside = kept.folder() / storage.HISTORY_DIR / storage.IMPORTED_DIR
    assert sorted(path.name for path in aside.iterdir()) == ["entries.jsonl", "versions.jsonl"]

    # Opened again, nothing is imported twice.
    count = len(_points(kept))
    dataflow_docs.close_all()
    _synced(kept, "alice")
    assert len(_points(kept)) == count


def test_an_earlier_version_the_doc_has_no_place_for_is_left_out_and_its_child_takes_its_parent(kept):
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import storage

    earlier = _earlier_history()
    keys = list(earlier["dataflowProvenance"]["versions"])
    # A node field named like a key the doc gives a node for something else.
    broken = earlier["dataflowProvenance"]["versions"][keys[2]]["dataflow"]["nodes"][1]
    broken["widgetOrder"] = ["not", "this"]
    storage.write_spec(kept.owner_key, kept.project_id, {**copy.deepcopy(FLOW), **earlier})
    _synced(kept, "alice")
    imported = {p["id"]: p for p in _points(kept) if p["kind"] == "imported"}
    assert keys[2] not in imported, "the version with no place in the doc was imported"
    assert imported[keys[3]]["parent"] == keys[1], "its child takes its parent"
    assert history.head_of(_points(kept)) == keys[3]


def test_a_tabs_typing_is_a_point_named_after_the_typist_once_they_pause_or_leave_the_editor(kept):
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    count = len(_points(kept))
    bob.edit(_type("# one\n"))
    bob.edit(_type("# two\n"))
    kept.clock.now += 5
    dataflow_docs.flush_due(kept.clock.now)
    assert len(_points(kept)) == count, "typing became a point before its pause"
    kept.clock.now += history.TYPING_PAUSE_S
    dataflow_docs.flush_due(kept.clock.now)
    made = _points(kept)[count:]
    assert [(p["kind"], p["what"], p["by"]["name"]) for p in made] == [("typing", "Bob edited", "Bob")], made
    assert [(n["node"], n["kind"], n["label"]) for n in made[0]["notes"]] == [("loader", "edit", "Bob edited")]
    assert _code_of(_dataflow_at(kept, made[0]["id"]), "loader") == "# two\n# one\nx = 1\n"

    # Leaving the editor ends it at once.
    alice.set_presence({"editing": "shaper"})
    alice.edit(_type("# alice\n", node="shaper"))
    assert len(_points(kept)) == count + 1
    alice.set_presence({"editing": None})
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"]) == ("typing", "Alice edited")
    entries = history.entries(kept.owner_key, kept.project_id, "shaper")["entries"]
    assert entries[-1]["code"] == "# alice\ny = x\n" and entries[-1]["before"] == "y = x\n"


def test_a_run_follows_the_typing_before_it_and_a_map_editor_edit_takes_its_place(kept):
    """One action, one entry: typing and then running are two, and an edit made
    in the node's body is one, under its own name."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    alice.edit(_type("# a\n"))
    answer = _http(kept).post(
        f"/api/projects/{kept.project_id}/history/nodes/loader/runs", headers=_auth(kept),
        data=json.dumps({"code": "# a\nx = 1\n", "inputs": [], "outputs": ["DATAFRAME"],
                         "startTime": "2026-10-29T10:00:00Z", "endTime": "2026-10-29T10:00:01Z"}),
    )
    assert answer.status_code == 201, answer.get_json()
    made = _points(kept)[count:]
    assert [p["kind"] for p in made] == ["typing", "run"], made
    run = made[1]["notes"][0]
    assert (run["kind"], run["outputs"], "code" in run) == ("run", ["DATAFRAME"], False)

    alice.edit(_type("# b\n"))
    answer = _http(kept).post(
        f"/api/projects/{kept.project_id}/history/nodes/loader/edits", headers=_auth(kept),
        data=json.dumps({"label": "Remove building_id 119"}),
    )
    assert answer.status_code == 201, answer.get_json()
    made = _points(kept)[count + 2:]
    assert [(p["kind"], p["what"]) for p in made] == [("edit", "Remove building_id 119")], made
    assert made[0]["start"] < made[0]["end"], "the edit's point holds the typing it took the place of"


def test_typing_that_reaches_the_doc_before_the_runs_note_follows_the_run(kept):
    """A run's note comes once the run has ended, over a request of its own,
    and the typing the runner began after the run can reach the doc first.
    That typing began from the code the run ran, so it follows the run: the
    node's line is the run, the typing, then the next run, and the typing is
    not filed first with the run on a branch under it."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    runs = f"/api/projects/{kept.project_id}/history/nodes/loader/runs"

    def run(code: str) -> None:
        answer = _http(kept).post(runs, headers=_auth(kept), data=json.dumps(
            {"code": code, "inputs": [], "outputs": ["DATAFRAME"]}))
        assert answer.status_code == 201, answer.get_json()

    # The node ran the code it loaded with; its note is on its way when the
    # typing that follows the run lands.
    alice.edit(_type("# a\n"))
    run("x = 1\n")
    run("# a\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run"), e["code"]) for e in entries["entries"]] == [
        (1, None, "run", "x = 1\n"), (2, 1, "edit", "# a\nx = 1\n"), (3, 2, "run", "# a\nx = 1\n"),
    ], entries["entries"]
    assert entries["entries"][1]["before"] == "x = 1\n", entries["entries"][1]
    assert entries["current"] == 3


def _runs_of(room):
    """Note a run of the node loader, which ran *code*, as alice's tab does
    once the run has ended."""
    runs = f"/api/projects/{room.project_id}/history/nodes/loader/runs"

    def run(code: str) -> None:
        answer = _http(room).post(runs, headers=_auth(room), data=json.dumps(
            {"code": code, "inputs": [], "outputs": ["DATAFRAME"]}))
        assert answer.status_code == 201, answer.get_json()

    return run


def test_a_run_comes_before_the_typing_that_became_an_entry_before_its_note(kept):
    """Typing while a run goes is usually an entry before the run's note
    comes: the person paused 10 s. The run still comes first: the typing
    that took the node away from the code the run ran descends from the
    run, not from the run before it, and the next run follows the typing.
    Typing from that code before the run, put back since, keeps its place."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice = _synced(kept, "alice")
    run = _runs_of(kept)

    def pause() -> None:
        kept.clock.now += history.TYPING_PAUSE_S
        dataflow_docs.flush_due(kept.clock.now)

    run("x = 1\n")
    alice.edit(_type("# a\n"))
    pause()
    put = _http(kept).post(
        f"/api/projects/{kept.project_id}/history/nodes/loader/code", headers=_auth(kept),
        data=json.dumps({"from": "# a\nx = 1\n", "code": "x = 1\n", "label": "Code put back"}),
    )
    assert put.status_code == 200, put.get_json()
    alice.pump()
    # The node runs that code again, and alice types and pauses while it
    # runs: her typing is an entry when the run's note comes.
    alice.edit(_type("# b\n"))
    pause()
    run("x = 1\n")
    run("# b\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run"), e["code"]) for e in entries["entries"]] == [
        (1, None, "run", "x = 1\n"), (2, 1, "edit", "# a\nx = 1\n"), (3, 4, "edit", "# b\nx = 1\n"),
        (4, 1, "run", "x = 1\n"), (5, 3, "run", "# b\nx = 1\n"),
    ], entries["entries"]
    assert entries["entries"][2]["before"] == "x = 1\n", entries["entries"][2]
    assert entries["current"] == 5


def test_a_nodes_first_run_comes_before_the_typing_ended_by_leaving_the_editor(kept):
    """The node has no entry yet when alice runs it, types in it and leaves
    its editor, all before the run's note comes. The run is still the node's
    first entry: her typing descends from it, and the next run follows the
    typing, on one line."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    run = _runs_of(kept)

    alice.set_presence({"editing": "loader"})
    alice.edit(_type("# a\n"))
    alice.set_presence({"editing": None})
    run("x = 1\n")
    run("# a\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run"), e["code"]) for e in entries["entries"]] == [
        (1, 2, "edit", "# a\nx = 1\n"), (2, None, "run", "x = 1\n"), (3, 1, "run", "# a\nx = 1\n"),
    ], entries["entries"]
    assert entries["entries"][0]["before"] == "x = 1\n", entries["entries"][0]
    assert entries["current"] == 3


def test_typing_that_goes_on_past_a_runs_start_is_split_at_the_code_the_run_ran(kept):
    """alice runs the node from its editor (Ctrl+Enter keeps her in it) and
    types on before the run's note comes. Her typing is two entries: up to
    the code the run ran, before the run, and the rest after it, which the
    next run follows."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    run = _runs_of(kept)

    run("x = 1\n")
    alice.edit(_type("# a\n"))
    # The node runs "# a\nx = 1\n" here, and alice types on.
    alice.edit(_type("# b\n"))
    run("# a\nx = 1\n")
    run("# b\n# a\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run"), e["code"]) for e in entries["entries"]] == [
        (1, None, "run", "x = 1\n"), (2, 1, "edit", "# a\nx = 1\n"), (3, 2, "run", "# a\nx = 1\n"),
        (4, 3, "edit", "# b\n# a\nx = 1\n"), (5, 4, "run", "# b\n# a\nx = 1\n"),
    ], entries["entries"]
    assert [e.get("before") for e in entries["entries"]] == [None, "x = 1\n", None, "# a\nx = 1\n", None]
    assert entries["current"] == 5


def _edits_of(room):
    """The note of an edit alice made in the node's body (a Map Editor's), as
    her tab sends it once the server holds her changes: its label and the code
    it made."""
    edits = f"/api/projects/{room.project_id}/history/nodes/loader/edits"

    def edit(label: str, code: str) -> None:
        answer = _http(room).post(edits, headers=_auth(room), data=json.dumps({"label": label, "code": code}))
        assert answer.status_code == 201, answer.get_json()

    return edit


def test_edits_whose_notes_come_after_the_next_edits_each_keep_the_code_they_made(kept):
    """A Map Editor edit is noted once the server holds every change the tab
    sent, so on a slow server alice's next edits reach the doc before the
    first one's note. Each entry holds the code its own edit made, on one
    line: putting the first back gives the node the first edit's code, not
    the last's."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    run = _runs_of(kept)
    edit = _edits_of(kept)

    run("x = 1\n")
    alice.edit(_type("# height\n"))
    alice.edit(_type("# name\n"))
    alice.edit(_type("# remove\n"))
    # The three notes come only now.
    edit("Set height", "# height\nx = 1\n")
    edit("Set name", "# name\n# height\nx = 1\n")
    edit("Remove", "# remove\n# name\n# height\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("label"), e["code"]) for e in entries["entries"]] == [
        (1, None, None, "x = 1\n"),
        (2, 1, "Set height", "# height\nx = 1\n"),
        (3, 2, "Set name", "# name\n# height\nx = 1\n"),
        (4, 3, "Remove", "# remove\n# name\n# height\nx = 1\n"),
    ], entries["entries"]
    assert [e.get("before") for e in entries["entries"]] == [
        None, "x = 1\n", "# height\nx = 1\n", "# name\n# height\nx = 1\n",
    ]
    assert entries["current"] == 4


def test_a_run_whose_note_comes_after_another_run_of_its_code_follows_that_run(kept):
    """Two runs of the code the node loaded with, the second's note late,
    with alice's typing after both under way: the second run follows the
    first, and the typing follows the second. A run's point holds no change
    though the typing's first one starts where it is, so the late run does
    not take the first run for the change that left their code."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    run = _runs_of(kept)

    run("x = 1\n")
    alice.edit(_type("# a\n"))
    run("x = 1\n")
    run("# a\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run")) for e in entries["entries"]] == [
        (1, None, "run"), (2, 1, "run"), (3, 2, "edit"), (4, 3, "run"),
    ], entries["entries"]


def test_a_read_before_any_tab_opened_the_dataflow_gives_it_its_first_points(kept):
    """The drawer can ask before any tab's sync opened the dataflow's doc: the
    read opens it, and lists the versions the open made."""
    from utk_curio.backend.app.collaboration import history

    assert not history.has_points(kept.owner_key, kept.project_id)
    listed = _http(kept).get(f"/api/projects/{kept.project_id}/history", headers=_auth(kept)).get_json()
    assert listed["kept"] is True, listed
    assert [v["kind"] for v in listed["versions"]] == ["load"] * (1 + 3 + 2), listed["versions"]
    assert listed["head"] == listed["versions"][-1]["id"]
    entries = _http(kept).get(f"/api/projects/{kept.project_id}/history/nodes/loader",
                              headers=_auth(kept)).get_json()
    assert entries == {"entries": [], "current": None}, entries


def test_an_entry_descends_from_the_one_whose_code_it_began_from_and_typing_that_changed_nothing_is_none(kept):
    """A node's next entry branches from the entry in use: after a run's code
    is put back, the typing and the run that follow descend from that run, not
    from the newest entry. Typing that leaves the code as it began is no
    entry."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice = _synced(kept, "alice")
    runs = f"/api/projects/{kept.project_id}/history/nodes/loader/runs"

    def run(code: str) -> None:
        answer = _http(kept).post(runs, headers=_auth(kept), data=json.dumps(
            {"code": code, "inputs": [], "outputs": ["DATAFRAME"]}))
        assert answer.status_code == 201, answer.get_json()

    run("x = 1\n")
    alice.edit(_type("# a\n"))
    run("# a\nx = 1\n")
    put = _http(kept).post(
        f"/api/projects/{kept.project_id}/history/nodes/loader/code", headers=_auth(kept),
        data=json.dumps({"from": "# a\nx = 1\n", "code": "x = 1\n", "label": "Code put back"}),
    )
    assert put.status_code == 200, put.get_json()
    alice.pump()
    alice.edit(_type("# b\n"))
    run("# b\nx = 1\n")
    entries = history.entries(kept.owner_key, kept.project_id, "loader")
    assert [(e["id"], e["parentId"], e.get("kind", "run")) for e in entries["entries"]] == [
        (1, None, "run"), (2, 1, "edit"), (3, 2, "run"), (4, 1, "edit"), (5, 4, "run"),
    ], entries["entries"]
    assert entries["current"] == 5

    # Typed and taken out again: the code is as it began, and nothing is added.
    count = len(_points(kept))
    alice.edit(_type("# c\n"))
    alice.edit(_erase("# c\n"))
    kept.clock.now += history.TYPING_PAUSE_S + 1
    dataflow_docs.flush_due(kept.clock.now)
    assert len(_points(kept)) == count, _points(kept)[count:]
    assert _code_of(kept.live()["dataflow"], "loader") == "# b\nx = 1\n"


def test_a_run_whose_code_the_doc_no_longer_holds_keeps_it(kept):
    from utk_curio.backend.app.collaboration import history

    _synced(kept, "alice")
    answer = _http(kept).post(
        f"/api/projects/{kept.project_id}/history/nodes/loader/runs", headers=_auth(kept),
        data=json.dumps({"code": "ran = True\n", "inputs": [], "outputs": []}),
    )
    assert answer.status_code == 201, answer.get_json()
    entries = history.entries(kept.owner_key, kept.project_id, "loader")["entries"]
    assert entries[-1]["code"] == "ran = True\n"


def test_file_save_is_a_version_named_saved(kept):
    _synced(kept, "alice")
    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/saved", headers=_auth(kept))
    assert answer.status_code == 201, answer.get_json()
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"], newest["by"]["name"]) == ("saved", "Saved", "Alice")
    listed = _http(kept).get(f"/api/projects/{kept.project_id}/history", headers=_auth(kept)).get_json()
    assert listed["versions"][-1]["what"] == "Saved" and listed["head"] == newest["id"]


def test_file_saves_answer_has_the_dataflows_categories_as_it_is(kept):
    """No tab saves the dataflow, so File > Save's version tells the canvas
    title its categories, as a save's answer did: those a load shows."""
    _synced(kept, "alice")
    loaded = _http(kept).get(f"/api/projects/{kept.project_id}", headers=_auth(kept)).get_json()

    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/saved", headers=_auth(kept))

    assert answer.status_code == 201, answer.get_json()
    assert answer.get_json()["categories"] == loaded["project"]["categories"]


def test_file_save_writes_the_dataflows_file_as_its_doc_holds_it(kept):
    """A tab's change reaches the dataflow's file a second after the doc took
    it. No tab sends the dataflow, so File > Save's version writes the file
    first: what reads the file (the Scenario Catalog among them) has the change
    once the save answers."""
    from utk_curio.backend.app.projects import storage

    alice = _synced(kept, "alice")
    alice.edit(_type("# typed just now\n"))
    before = storage.read_spec(kept.owner_key, kept.project_id)
    assert _code_of(before["dataflow"], "loader") == "x = 1\n", "the file had the change before the save"

    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/saved", headers=_auth(kept))

    assert answer.status_code == 201, answer.get_json()
    after = storage.read_spec(kept.owner_key, kept.project_id)
    assert _code_of(after["dataflow"], "loader") == "# typed just now\nx = 1\n"


def test_an_agents_change_is_a_version_named_after_it_with_an_entry_on_the_node_it_changed(kept):
    from utk_curio.backend.app.collaboration import dataflow_docs

    _synced(kept, "alice")
    spec = dataflow_docs.live(kept.owner_key, kept.project_id)
    next(n for n in spec["dataflow"]["nodes"] if n["id"] == "loader")["content"] = "x = 42\n"
    dataflow_docs.write(kept.owner_key, kept.project_id, spec,
                        dataflow_docs.by_agent(BUILDER, kept.owner_key, "apply"))
    listed = _http(kept).get(f"/api/projects/{kept.project_id}/history", headers=_auth(kept)).get_json()
    newest = listed["versions"][-1]
    assert (newest["kind"], newest["what"]) == ("agent", "Node Builder, asked by Alice"), newest
    entries = _http(kept).get(f"/api/projects/{kept.project_id}/history/nodes/loader",
                              headers=_auth(kept)).get_json()["entries"]
    assert (entries[-1]["kind"], entries[-1]["label"], entries[-1]["code"], entries[-1]["before"]) == (
        "edit", "Node Builder", "x = 42\n", "x = 1\n")


# ---------------------------------------------------------------------------
# Putting back, checked
# ---------------------------------------------------------------------------

def test_an_undo_after_another_persons_edit_is_refused_and_changes_nothing(kept):
    """The checked code write behind a put-back and the Map Editor's Undo and
    Redo: the code lands only if the node still holds what the undo began
    from, in the same transaction."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    bob.edit(_type("# bob was here\n"))
    alice.pump()
    url = f"/api/projects/{kept.project_id}/history/nodes/loader/code"
    refused = _http(kept).post(url, headers=_auth(kept),
                               data=json.dumps({"from": "x = 1\n", "code": "x = 0\n", "label": "Undo"}))
    assert refused.status_code == 409, refused.get_json()
    assert refused.get_json()["error"] == "Bob changed this node after; nothing was undone."
    assert _code_of(alice.dataflow(), "loader") == "# bob was here\nx = 1\n"
    assert _code_of(kept.live()["dataflow"], "loader") == "# bob was here\nx = 1\n"

    landed = _http(kept).post(url, headers=_auth(kept), data=json.dumps(
        {"from": "# bob was here\nx = 1\n", "code": "x = 0\n", "label": "Undo"}))
    assert landed.status_code == 200, landed.get_json()
    assert _code_of(bob.dataflow(), "loader") == "x = 0\n"
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"], newest["by"]["name"]) == ("code", "Undo", "Alice")


def test_putting_a_version_back_makes_every_tab_hold_it(kept):
    from utk_curio.backend.app.collaboration import history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    first = history.versions(kept.owner_key, kept.project_id)["head"]
    alice.edit(_add_node("extra"))
    bob.pump()
    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/{first}/put-back", headers=_auth(kept, "bob"))
    assert answer.status_code == 200, answer.get_json()
    assert answer.get_json()["refused"] == []
    for tab in (alice, bob):
        assert "extra" not in _node_ids(tab.dataflow())
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["restores"], newest["parent"], newest["by"]["name"]) == (
        "putBack", first, first, "Bob")
    assert history.versions(kept.owner_key, kept.project_id)["head"] == newest["id"]


def test_a_version_put_back_answers_with_the_nodes_it_took_out(kept):
    """The answer lists the nodes the version put back took out, so the tab
    that asked for it tells the others it removed them, and a tab that was
    editing one says who did."""
    from utk_curio.backend.app.collaboration import history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    first = history.versions(kept.owner_key, kept.project_id)["head"]
    alice.edit(_add_node("extra"))
    bob.pump()
    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/{first}/put-back", headers=_auth(kept, "bob"))
    assert answer.status_code == 200, answer.get_json()
    assert answer.get_json() == {"refused": [], "removed": ["extra"]}


def test_a_version_put_back_keeps_the_dataflows_name_settings_and_installs(kept):
    """A version put back brings back its nodes, connections and goal, and
    leaves the dataflow its name, hand-set categories, auto-run, packages and
    datasets as they are now: a rename made after the version stays, so the
    next save, which sends the name the tab shows, renames nothing."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    first = history.versions(kept.owner_key, kept.project_id)["head"]
    now = {
        "name": "Renamed",
        "provenance_id": "Renamed",
        "categories": {"city": ["Chicago"], "topic": ["Greenery"]},
        "autoRun": True,
        "packages": ["model.curio.ddrnet23-slim@1"],
        "datasets": [{"datasetId": "data.cityofchicago.neighborhoods",
                      "dirName": "data.cityofchicago.neighborhoods@1"}],
    }
    alice.edit(_set_fields(task="A later goal", **now))
    alice.edit(_add_node("extra"))
    bob.pump()
    answer = _http(kept).post(f"/api/projects/{kept.project_id}/history/{first}/put-back", headers=_auth(kept, "bob"))
    assert answer.status_code == 200, answer.get_json()
    for tab in (alice, bob):
        flow = tab.dataflow()
        assert "extra" not in _node_ids(flow)
        assert flow.get("task") == "", "the version's goal was not put back"
        assert {name: flow.get(name) for name in now} == now, "the put-back changed the dataflow's own fields"
    held = dataflow_docs.read(kept.owner_key, kept.project_id)["dataflow"]
    assert "extra" not in _node_ids(held)
    assert {name: held.get(name) for name in now} == now, "the server's dataflow lost its own fields"


# ---------------------------------------------------------------------------
# Who reads it, and clearing it
# ---------------------------------------------------------------------------

def test_a_watcher_and_a_guest_are_refused_the_history(kept):
    """Only the owner and the editors the owner invited see the history: a
    watcher is refused every route of it, and its tab is never told the
    history changed."""
    from ._support import make_user

    alice, bob, carol = _synced(kept, "alice"), _synced(kept, "bob"), _synced(kept, "carol")
    guest, session = make_user("visitor", is_guest=True)
    kept.tokens["visitor"] = session.token
    base = f"/api/projects/{kept.project_id}/history"
    for name in ("carol", "visitor"):
        for method, url in (("get", base), ("get", f"{base}/nodes/loader"), ("post", f"{base}/saved"),
                            ("post", f"{base}/nodes/loader/runs"), ("post", f"{base}/clear")):
            answer = getattr(_http(kept), method)(url, headers=_auth(kept, name), data=json.dumps({"before": "p1"}))
            assert answer.status_code == 403, (name, url, answer.get_json())
            assert "owner and the editors" in answer.get_json()["error"]
    owner = _http(kept).get(base, headers=_auth(kept)).get_json()
    editor = _http(kept).get(base, headers=_auth(kept, "bob")).get_json()
    assert (owner["canClear"], editor["canClear"]) == (True, False)

    for tab in (alice, bob, carol):
        tab.pump()
        tab.events.clear()
    alice.edit(_add_node("told"))
    for tab in (alice, bob, carol):
        tab.pump()
    told = {name: any(e["name"] == "history_changed" for e in tab.events)
            for name, tab in (("alice", alice), ("bob", bob), ("carol", carol))}
    assert told == {"alice": True, "bob": True, "carol": False}, told


def test_the_shared_view_of_an_imported_dataflow_carries_no_history(kept):
    from utk_curio.backend.app.projects import storage

    storage.write_spec(kept.owner_key, kept.project_id, {**copy.deepcopy(FLOW), **_earlier_history()})
    _synced(kept, "alice")
    shared = _http(kept).get(f"/api/projects/{kept.project_id}/shared").get_json()
    assert not any(key in shared["spec"] for key in storage.HISTORY_KEYS), list(shared["spec"])


def test_the_owner_clears_the_history_before_a_version(kept):
    """Clearing keeps the dataflow as it is and the versions from the one named
    on, each rebuilding to what it held; what came before, text typed and
    deleted included, is in no file of the dataflow's any more. An editor may
    not clear it."""
    from utk_curio.backend.app.collaboration import history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    alice.edit(_type("SECRET-KEY-123\n"))
    alice.edit(_erase("SECRET-KEY-123\n"))
    alice.set_presence({"editing": "loader"})
    alice.set_presence({"editing": None})
    alice.edit(_add_node("after"))
    keep_from = _points(kept)[-1]["id"]
    bob.edit(_type("# bob\n", node="shaper"))
    kept.clock.now += history.TYPING_PAUSE_S + 1
    from utk_curio.backend.app.collaboration import dataflow_docs

    dataflow_docs.flush_due(kept.clock.now)
    _http(kept).post(f"/api/projects/{kept.project_id}/history/saved", headers=_auth(kept, "bob"))
    points = _points(kept)
    index = [p["id"] for p in points].index(keep_from)
    remaining_before = {p["id"]: _dataflow_at(kept, p["id"]) for p in points[index:] if p["kind"] != "run"}

    refused = _http(kept).post(f"/api/projects/{kept.project_id}/history/clear", headers=_auth(kept, "bob"),
                               data=json.dumps({"before": keep_from}))
    assert refused.status_code == 403, refused.get_json()
    cleared = _http(kept).post(f"/api/projects/{kept.project_id}/history/clear", headers=_auth(kept),
                               data=json.dumps({"before": keep_from}))
    assert cleared.status_code == 200, cleared.get_json()

    after = _points(kept)
    assert after[0]["id"] == keep_from and after[0]["parent"] is None
    assert [p["id"] for p in after] == [p["id"] for p in points[index:]]
    for point_id, flow in remaining_before.items():
        assert _dataflow_at(kept, point_id) == flow, point_id
    for path in kept.folder().rglob("*"):
        if path.is_file():
            assert b"SECRET-KEY-123" not in path.read_bytes(), f"{path.name} still holds the text"

    # The doc's tabs sync on, and the history goes on from the version kept.
    alice.edit(_add_node("later"))
    bob.pump()
    assert "later" in _node_ids(bob.dataflow())
    newest = _points(kept)[-1]
    assert newest["what"] == "Node added" and "later" in _node_ids(_dataflow_at(kept, newest["id"]))


def test_a_clearing_whose_pointer_write_fails_leaves_the_doc_writing_where_its_pointer_names(kept, monkeypatch):
    """alice's tab adds a node one day, and the doc writes its file. The next
    day the owner clears the history before that version, and the write of
    the pointer that names the doc's log begun again fails, as on a full
    disk, so the clearing fails. alice's tab adds another node, logged and
    not yet in the file, and the backend stops in the middle of its next
    append: the doc's next open holds both nodes. Before, the clearing moved
    the doc to the day's new segment before it wrote the pointer, so the doc
    went on writing a segment the pointer did not name, and a stop lost
    every change after it."""
    from .test_dataflow_docs import _pointer_writes_fail

    alice = _synced(kept, "alice")
    assert alice.edit(_add_node("first"))[0]["ok"] is True
    keep_from = _points(kept)[-1]["id"]
    assert kept.docs.flush(kept.project_id) is True  # the file holds the doc: nothing is due
    kept.day = "2026-10-29"
    failed = _pointer_writes_fail(kept, monkeypatch)

    try:
        cleared = _http(kept).post(f"/api/projects/{kept.project_id}/history/clear", headers=_auth(kept),
                                   data=json.dumps({"before": keep_from}))
    except OSError as exc:
        cleared = exc
    assert failed, f"the clearing never wrote the pointer: {cleared!r}"
    assert alice.edit(_add_node("second"))[0]["ok"] is True

    entry = kept.server_doc()
    assert kept.pointer()["segment"] == entry.segment, "the doc writes to a segment its pointer does not name"
    path = kept.docs._segment_files(entry.log_dir(), entry.segment)[1]
    kept.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")
    assert {"first", "second"} <= set(_node_ids(kept.live()["dataflow"])), (
        "a stop lost a change made after the clearing"
    )


def test_a_clearing_on_the_docs_own_day_whose_pointer_write_fails_keeps_a_later_change_through_a_crash(
        kept, monkeypatch):
    """alice's tab types three lines and adds a node, and the doc writes its
    file. The same day the owner clears the history before that version,
    and the write of the pointer that names the doc's log begun again fails,
    as on a full disk, so the clearing fails. alice's tab adds another node,
    logged and not yet in the file, and the backend stops in the middle of
    its next append. The doc's next open holds the node. Before, the
    clearing had begun the day's segment again, which the doc then wrote
    to, while the pointer still named the place the file was written from
    in the segment as it was, past the node's record and the record cut
    short: the open, which never cuts a log below a place the pointer
    names, built the doc anew from the file, and the node was lost."""
    from .test_dataflow_docs import _pointer_writes_fail

    alice = _synced(kept, "alice")
    for line in ("# one\n", "# two\n", "# three\n"):
        assert alice.edit(_type(line))[0]["ok"] is True
    assert alice.edit(_add_node("first"))[0]["ok"] is True
    keep_from = _points(kept)[-1]["id"]
    assert kept.docs.flush(kept.project_id) is True  # the file holds the doc: nothing is due
    failed = _pointer_writes_fail(kept, monkeypatch)

    try:
        cleared = _http(kept).post(f"/api/projects/{kept.project_id}/history/clear", headers=_auth(kept),
                                   data=json.dumps({"before": keep_from}))
    except OSError as exc:
        cleared = exc
    assert failed, f"the clearing never wrote the pointer: {cleared!r}"
    assert alice.edit(_add_node("second"))[0]["ok"] is True  # logged, not in the file yet
    entry = kept.server_doc()
    path = kept.docs._segment_files(entry.log_dir(), entry.segment)[1]
    kept.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")

    assert {"first", "second"} <= set(_node_ids(kept.live()["dataflow"])), (
        "an open after a crash lost a change made after the clearing"
    )


def _a_key_typed_and_taken_out_then_a_node_added(kept) -> tuple:
    """alice's tab types a key into a node and takes it out again, then adds
    a node, and the doc writes its file. The version that adds the node, and
    her tab."""
    alice = _synced(kept, "alice")
    assert alice.edit(_type("SECRET-KEY-123\n"))[0]["ok"] is True
    assert alice.edit(_erase("SECRET-KEY-123\n"))[0]["ok"] is True
    assert alice.edit(_add_node("first"))[0]["ok"] is True
    keep_from = _points(kept)[-1]["id"]
    assert kept.docs.flush(kept.project_id) is True  # the file holds the doc: nothing is due
    return keep_from, alice


def _cleared_before(kept, point_id: str):
    """The owner's clearing of the history before the version *point_id*."""
    return _http(kept).post(f"/api/projects/{kept.project_id}/history/clear", headers=_auth(kept),
                            data=json.dumps({"before": point_id}))


def _files_holding(kept, text: bytes) -> list:
    """The files of the dataflow that hold *text*."""
    return sorted(str(path.relative_to(kept.folder())) for path in kept.folder().rglob("*")
                  if path.is_file() and text in path.read_bytes())


#: Each write of the open doc's log begun again (``restart_log``), in its order.
RESTART_STEPS = ["the day's checkpoint", "the pointer", "the emptied updates"]


def _restart_fails_at(kept, monkeypatch, step: str) -> list:
    """The next start of the open doc's log again fails at *step*, as on a
    full disk: the write of the day's checkpoint into its log, of the
    pointer that names the segment begun again, or of the segment's
    updates emptied; every other file is written as before. The paths each
    failed write named."""
    import errno

    from .test_dataflow_docs import _pointer_writes_fail

    if step == "the pointer":
        return _pointer_writes_fail(kept, monkeypatch)
    log_dir = kept.server_doc().log_dir()
    suffix = ".bin" if step == "the day's checkpoint" else ".updates"
    write = kept.docs._write_atomically
    failed: list = []

    def failing(path, data):
        if path.parent == log_dir and path.suffix == suffix and not failed:
            failed.append(path)
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return write(path, data)

    monkeypatch.setattr(kept.docs, "_write_atomically", failing)
    return failed


@pytest.mark.parametrize("step", RESTART_STEPS, ids=["checkpoint", "pointer", "updates"])
def test_a_clearing_asked_again_after_one_whose_log_restart_failed_clears(kept, monkeypatch, step):
    """alice's tab types a key into a node and takes it out again, then
    adds a node, and the doc writes its file. The next day the owner clears
    the history before that version, and a write of the doc's log begun
    again fails, as on a full disk, so the clearing fails. Asked again, the
    clearing clears: the key is in no file of the dataflow, the doc's log
    holds the day's segment alone, the version rebuilds to what it held,
    and her tab goes on. Before, the clearing asked again answered that it
    had cleared, but the failed one had already given the versions kept a
    log of their own: the second never began the doc's log again, and its
    earlier segment, which holds the key, stayed."""
    keep_from, alice = _a_key_typed_and_taken_out_then_a_node_added(kept)
    kept.day = "2026-10-29"
    failed = _restart_fails_at(kept, monkeypatch, step)
    try:
        cleared = _cleared_before(kept, keep_from)
    except OSError as exc:
        cleared = exc
    assert failed, f"the clearing never reached {step}: {cleared!r}"

    cleared = _cleared_before(kept, keep_from)

    assert cleared.status_code == 200, cleared.get_json()
    assert not _files_holding(kept, b"SECRET-KEY-123"), "the clearing asked again left what it was to take out"
    log = kept.server_doc().log_dir()
    assert sorted(path.name for path in log.iterdir() if path.suffix in (".bin", ".updates")) == [
        "2026-10-29.bin", "2026-10-29.updates",
    ]
    assert "first" in _node_ids(_dataflow_at(kept, keep_from))
    assert alice.edit(_add_node("later"))[0]["ok"] is True
    assert "later" in _node_ids(kept.live()["dataflow"])


@pytest.mark.parametrize("step", RESTART_STEPS, ids=["checkpoint", "pointer", "updates"])
def test_a_clearing_asked_again_after_one_whose_log_restart_failed_and_a_change_clears(kept, monkeypatch, step):
    """As above, but the clearing fails the day the doc's log is on, and
    alice's tab adds another node before the owner asks again. The clearing
    clears: the key is in no file of the dataflow, both versions rebuild to
    what they held, and the doc's next open holds both nodes. Before, the
    clearing asked again found the version of her change naming the doc's
    log, which still held the key, and kept that log whole."""
    keep_from, alice = _a_key_typed_and_taken_out_then_a_node_added(kept)
    failed = _restart_fails_at(kept, monkeypatch, step)
    try:
        cleared = _cleared_before(kept, keep_from)
    except OSError as exc:
        cleared = exc
    assert failed, f"the clearing never reached {step}: {cleared!r}"
    assert alice.edit(_add_node("second"))[0]["ok"] is True
    second = _points(kept)[-1]["id"]

    cleared = _cleared_before(kept, keep_from)

    assert cleared.status_code == 200, cleared.get_json()
    assert not _files_holding(kept, b"SECRET-KEY-123"), "the clearing asked again left what it was to take out"
    assert "second" not in _node_ids(_dataflow_at(kept, keep_from))
    assert {"first", "second"} <= set(_node_ids(_dataflow_at(kept, second)))
    kept.docs.reset_for_tests()  # the backend stops
    assert {"first", "second"} <= set(_node_ids(kept.live()["dataflow"]))


def _earlier_history_holding(text: str) -> dict:
    """:func:`_earlier_history`, with *text* at the start of the loader's
    code in each version that holds the loader."""
    earlier = _earlier_history()
    for version in earlier["dataflowProvenance"]["versions"].values():
        for node in version["dataflow"]["nodes"]:
            if node["id"] == "loader":
                node["content"] = text + node["content"]
    return earlier


#: What a clearing removes in the test below, and the disk refuses to: the
#: log of the first points, which the dataflow's first open made of it as its
#: file held it then, or the earlier history the first points imported, set
#: aside.
REMOVALS = ["the first points' log", "the earlier history set aside"]


@pytest.mark.parametrize("left", REMOVALS, ids=["first-points-log", "history-aside"])
def test_a_clearing_that_cannot_remove_what_it_clears_says_so_and_asked_again_clears(kept, monkeypatch, left):
    """alice's dataflow holds a key when its doc first opens, in a node's
    code or in the earlier history it carries, so its first points hold it.
    Her tab takes the key out of the code, where it is there, and adds a
    node, and the owner clears the history before that version, but the
    disk refuses to remove the first points' log, or the earlier history
    set aside, as a file it cannot delete. The clearing says part of what
    it cleared could not be removed. Asked again, it clears: the key is in
    no file of the dataflow. Before, the clearing answered that it had
    cleared while the key was still on the disk."""
    import errno
    import shutil
    from pathlib import Path

    from utk_curio.backend.app.projects import storage

    flow = copy.deepcopy(FLOW)
    if left == "the first points' log":
        flow["dataflow"]["nodes"][0]["content"] = "SECRET-KEY-123\n" + flow["dataflow"]["nodes"][0]["content"]
    else:
        flow.update(_earlier_history_holding("SECRET-KEY-123\n"))
    storage.write_spec(kept.owner_key, kept.project_id, flow)
    alice = _synced(kept, "alice")
    if left == "the first points' log":
        assert alice.edit(_erase("SECRET-KEY-123\n"))[0]["ok"] is True
    assert alice.edit(_add_node("first"))[0]["ok"] is True
    keep_from = _points(kept)[-1]["id"]
    assert kept.docs.flush(kept.project_id) is True  # the file holds the doc: nothing is due
    if left == "the first points' log":
        target = kept.folder() / kept.docs.LOG_DIR / _points(kept)[0]["doc"]
    else:
        target = kept.folder() / storage.HISTORY_DIR / storage.IMPORTED_DIR
    assert target.is_dir() and _files_holding(kept, b"SECRET-KEY-123"), "no file held the key before the clearing"
    remove = shutil.rmtree
    refused: list = []

    def refusing(path, *args, **kwargs):
        if Path(path) == target and not refused:
            refused.append(path)
            if kwargs.get("ignore_errors") or (args and args[0]):
                return None  # what it could not remove stays, and nothing says so
            raise OSError(errno.EACCES, "Permission denied", str(path))
        return remove(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", refusing)
    try:
        cleared = _cleared_before(kept, keep_from)
    except OSError as exc:
        cleared = exc
    assert refused, f"the clearing never removed {left}: {cleared!r}"
    assert _files_holding(kept, b"SECRET-KEY-123"), "the refused removal took the key out"

    assert getattr(cleared, "status_code", None) != 200, (
        "the clearing said it cleared while the key was still on the disk"
    )
    cleared = _cleared_before(kept, keep_from)
    assert cleared.status_code == 200, cleared.get_json()
    assert not _files_holding(kept, b"SECRET-KEY-123"), "the clearing asked again left what it was to take out"
    assert "first" in _node_ids(kept.live()["dataflow"])


def test_dropping_the_history_starts_it_again_from_the_dataflow(kept):
    """The seeder drops it before it puts an example back: no point stays,
    and the next change starts the history from the dataflow."""
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    alice.edit(_add_node("gone-soon"))
    history.drop(kept.owner_key, kept.project_id)
    assert _points(kept) == []
    alice.edit(_add_node("next"))
    listed = history.versions(kept.owner_key, kept.project_id)["versions"]
    assert [v["kind"] for v in listed] == ["load"] * len(listed)
    assert {"gone-soon", "next"} <= {node["id"] for node in listed[-1]["preview"]["nodes"]}


#: What a clearing answers when it cleared the points but left part of the
#: history on the disk.
CLEARED_IN_PART = ("The history before this version is cleared, but part of it could not be removed from the disk. "
                   "Clearing the history again removes it.")

#: What a clearing removes once its points are cleared, and the disk refuses
#: to, as a file it cannot delete: an earlier day's segment of the open doc's
#: log, which the log begun again leaves behind, or the earlier history the
#: first points imported, set aside.
REFUSED_UNLINKS = ["an earlier segment of the doc's log", "the earlier history set aside"]


@pytest.mark.parametrize("refused", REFUSED_UNLINKS, ids=["earlier-segment", "history-aside"])
def test_a_clearing_whose_removal_the_disk_refuses_says_so_in_its_own_words_and_asked_again_clears(
        kept, monkeypatch, refused):
    """alice's dataflow holds a key in a segment of its doc's log, typed and
    taken out the day before, or in the earlier history its first points
    imported. The owner clears the history before a later version, but the
    disk refuses to remove that segment, or the earlier history set aside.
    The clearing answers, in the history's own words, that it cleared but
    left part on the disk. Asked again, it clears: the key is in no file of
    the dataflow. Before, the refusal came out of the clearing as the disk's
    own error, which no route answers."""
    import errno
    from pathlib import Path

    from utk_curio.backend.app.projects import storage

    if refused == "an earlier segment of the doc's log":
        keep_from = _a_key_typed_and_taken_out_then_a_node_added(kept)[0]
        earlier, kept.day = kept.day, "2026-10-29"
        log_dir = kept.server_doc().log_dir()
        unlink = Path.unlink
        refusals: list = []

        def refusing(path, *args, **kwargs):
            if path.parent == log_dir and path.stem == earlier and not refusals:
                refusals.append(path)
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", refusing)
    else:
        flow = copy.deepcopy(FLOW)
        flow.update(_earlier_history_holding("SECRET-KEY-123\n"))
        storage.write_spec(kept.owner_key, kept.project_id, flow)
        alice = _synced(kept, "alice")
        assert alice.edit(_add_node("first"))[0]["ok"] is True
        keep_from = _points(kept)[-1]["id"]
        assert kept.docs.flush(kept.project_id) is True  # the file holds the doc: nothing is due
        drop_history = storage.drop_history
        refusals = []

        def refusing(user_key, project_id):
            if not refusals:
                refusals.append(project_id)
                raise PermissionError(errno.EACCES, "Permission denied")
            return drop_history(user_key, project_id)

        monkeypatch.setattr(storage, "drop_history", refusing)
    assert _files_holding(kept, b"SECRET-KEY-123"), "no file held the key before the clearing"

    try:
        cleared = _cleared_before(kept, keep_from)
    except OSError as exc:
        cleared = exc
    assert refusals, f"the clearing never removed {refused}: {cleared!r}"

    assert getattr(cleared, "status_code", None) == 500, f"the clearing did not answer in its own words: {cleared!r}"
    assert cleared.get_json() == {"error": CLEARED_IN_PART}, cleared.get_json()
    cleared = _cleared_before(kept, keep_from)
    assert cleared.status_code == 200, cleared.get_json()
    assert not _files_holding(kept, b"SECRET-KEY-123"), "the clearing asked again left what it was to take out"


def test_a_change_after_a_clearing_whose_log_restart_failed_descends_from_a_version_the_history_holds(
        kept, monkeypatch):
    """alice's dataflow carries an earlier history whose version on the
    canvas is not its newest. Her tab types a line and takes it out again,
    so her typing is under way, and the owner clears the history before
    the newest version: the version on the canvas is cleared, so the
    newest is on the canvas now. The write of the doc's log begun again
    fails, as on a full disk. Her tab then adds a node: its version
    descends from a version the history holds. Before, the history the
    open doc held in memory was the one before the clearing, so the new
    version descended from the version the clearing took out."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import storage

    earlier = _earlier_history()
    storage.write_spec(kept.owner_key, kept.project_id, {**copy.deepcopy(FLOW), **copy.deepcopy(earlier)})
    alice = _synced(kept, "alice")
    newest = list(earlier["dataflowProvenance"]["versions"])[-1]
    assert history.versions(kept.owner_key, kept.project_id)["head"] != newest
    assert alice.edit(_type("# t\n"))[0]["ok"] is True
    assert alice.edit(_erase("# t\n"))[0]["ok"] is True
    failed = _restart_fails_at(kept, monkeypatch, "the day's checkpoint")
    try:
        cleared = _cleared_before(kept, newest)
    except OSError as exc:
        cleared = exc
    assert failed, f"the clearing never began the doc's log again: {cleared!r}"

    assert alice.edit(_add_node("later"))[0]["ok"] is True

    listed = history.versions(kept.owner_key, kept.project_id)["versions"]
    held = {version["id"] for version in listed}
    assert listed[-1].get("parent") in held, (
        f"the change's version descends from {listed[-1].get('parent')}, which the history no longer holds"
    )


def test_a_history_drop_that_cannot_remove_a_log_says_so_and_dropped_again_removes_it(kept, monkeypatch):
    """alice's tab adds a node, so the first points' log is one only the
    points need. The seeder drops the history, but the disk refuses to
    remove that log, as a file it cannot delete: the drop says so, in the
    history's own words. Dropped again, the log is gone and so are the
    points. Before, the drop said nothing, and its points went first, so
    no later drop named the log it left."""
    import errno
    import shutil
    from pathlib import Path

    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    assert alice.edit(_add_node("first"))[0]["ok"] is True
    target = kept.folder() / kept.docs.LOG_DIR / _points(kept)[0]["doc"]
    assert target.is_dir() and target.name != kept.server_doc().doc_id
    remove = shutil.rmtree
    refused: list = []

    def refusing(path, *args, **kwargs):
        if Path(path) == target and not refused:
            refused.append(path)
            if kwargs.get("ignore_errors") or (args and args[0]):
                return None  # what it could not remove stays, and nothing says so
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return remove(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", refusing)
    try:
        history.drop(kept.owner_key, kept.project_id)
        said = None
    except history.HistoryError as exc:
        said = exc
    assert refused, "the drop never removed the first points' log"

    assert said is not None, "the drop said nothing of the log it left on the disk"
    history.drop(kept.owner_key, kept.project_id)
    assert not target.exists(), "the drop asked again left the log"
    assert _points(kept) == []


def test_typing_that_changed_nothing_in_a_node_added_as_the_history_began_again_is_no_point(kept):
    """The seeder drops the history while alice's tab is open, and her next
    change, a node added, gives the dataflow its first points again. She
    types a line in that node and takes it out again, so its code is as it
    began: no point is made. Before, the change whose record made the first
    points kept no digest of the new node's code, so the typing found no
    code it began from, and became a version."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice = _synced(kept, "alice")
    history.drop(kept.owner_key, kept.project_id)
    assert alice.edit(_add_node("fresh"))[0]["ok"] is True
    count = len(_points(kept))
    assert count, "the change after the drop gave the history no points"

    assert alice.edit(_type("# c\n", node="fresh"))[0]["ok"] is True
    assert alice.edit(_erase("# c\n", node="fresh"))[0]["ok"] is True
    kept.clock.now += history.TYPING_PAUSE_S + 1
    dataflow_docs.flush_due(kept.clock.now)

    made = [(point["kind"], point.get("what")) for point in _points(kept)[count:]]
    assert made == [], f"typing that changed nothing became {made}"


def test_an_open_whose_first_points_the_disk_refuses_leaves_no_log_of_theirs(kept, monkeypatch):
    """The dataflow's history has no points when its doc opens again, and
    the disk refuses the file of its first points, as when it is full. No
    log is left of the doc the first points were made in. Before, each
    refused try left that doc's log on the disk, which no point names."""
    import errno

    from utk_curio.backend.app.collaboration import dataflow_docs, history

    _synced(kept, "alice")
    dataflow_docs.close_all()
    history._points_path(kept.folder()).unlink()  # the dataflow has no points
    logs = set(dataflow_docs.doc_ids_in(kept.folder()))

    def no_points(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(history, "_write_points", no_points)
    _synced(kept, "alice")

    left = sorted(set(dataflow_docs.doc_ids_in(kept.folder())) - logs)
    assert left == [], f"the refused first points left the logs of {len(left)} doc(s)"
    assert not history.has_points(kept.owner_key, kept.project_id)


def test_the_word_that_the_history_changed_reaches_every_tab_though_a_send_to_one_raises(kept, monkeypatch):
    """alice's and bob's tabs edit the dataflow, and alice adds a node, a
    new version, so each tab is told the history changed. The send to the
    first raises, as when its connection went away mid-send: the other tab
    is told all the same. Before, the raise stopped the sends, and the tabs
    after it never heard the history changed."""
    from utk_curio.backend.app.collaboration import history

    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    sio = kept.application.extensions["socketio"]
    emit = sio.emit
    sent: list = []

    def first_raises(event, *args, **kwargs):
        if event == history.CHANGED_EVENT:
            sent.append(kwargs.get("to"))
            if len(sent) == 1:
                raise ConnectionError("the connection went away mid-send")
        return emit(event, *args, **kwargs)

    for tab in (alice, bob):
        tab.pump()
        tab.events.clear()
    monkeypatch.setattr(sio, "emit", first_raises)

    assert alice.edit(_add_node("told"))[0]["ok"] is True

    heard = []
    for tab in (alice, bob):
        tab.pump()
        heard.append(any(event["name"] == history.CHANGED_EVENT for event in tab.events))
    assert len(sent) == 2 and sorted(heard) == [False, True], f"{len(sent)} sends, heard by {heard}"


def test_node_history_read_reads_the_points(kept):
    """The agents read what the drawer lists: a node's entries, newest first,
    and one entry's code."""
    from utk_curio.backend.app.agents.application import tools

    _synced(kept, "alice")
    for code in ("x = 1\n", "ran = 2\n"):
        _http(kept).post(f"/api/projects/{kept.project_id}/history/nodes/loader/runs", headers=_auth(kept),
                         data=json.dumps({"code": code, "inputs": [], "outputs": ["DATAFRAME"]}))
    status, text = tools.execute_read_tool(
        "node.history.read", user_key=kept.owner_key, project_id=kept.project_id,
        target={"kind": "node", "targetId": "loader"}, params={},
    )
    assert status == "ok", text
    rows = json.loads(text)["entries"]
    assert [row["kind"] for row in rows] == ["run", "run"]
    status, text = tools.execute_read_tool(
        "node.history.read", user_key=kept.owner_key, project_id=kept.project_id,
        target={"kind": "node", "targetId": "loader"}, params={"entryId": rows[0]["id"]},
    )
    assert status == "ok" and json.loads(text)["code"] == "ran = 2\n", text


def test_node_history_read_names_who_made_each_entry_as_the_drawer_does(kept):
    """An agent asked who changed a node reads the names the drawer gives.
    bob's typing is an edit named after him, made by him. The Node Builder's
    change is an edit named after the agent, made by the agent asked by
    alice, as the drawer names the change's version."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    _synced(kept, "alice")
    bob = _synced(kept, "bob")
    bob.edit(_type("# bob\n"))
    kept.clock.now += history.TYPING_PAUSE_S
    dataflow_docs.flush_due(kept.clock.now)
    spec = dataflow_docs.live(kept.owner_key, kept.project_id)
    next(n for n in spec["dataflow"]["nodes"] if n["id"] == "loader")["content"] = "x = 42\n"
    dataflow_docs.write(kept.owner_key, kept.project_id, spec,
                        dataflow_docs.by_agent(BUILDER, kept.owner_key, "apply"))

    status, text = tools.execute_read_tool(
        "node.history.read", user_key=kept.owner_key, project_id=kept.project_id,
        target={"kind": "node", "targetId": "loader"}, params={},
    )
    assert status == "ok", text
    rows = json.loads(text)["entries"]
    assert [(row.get("kind"), row.get("label"), row.get("by")) for row in rows] == [
        ("edit", "Node Builder", "Node Builder, asked by Alice"),
        ("edit", "Bob edited", "Bob"),
    ], rows

    # The drawer's own names: each entry's label and who made it, and the
    # agent's change named as its version is.
    drawer = {entry["id"]: entry for entry in _http(kept).get(
        f"/api/projects/{kept.project_id}/history/nodes/loader", headers=_auth(kept)).get_json()["entries"]}
    versions = {version["id"]: version for version in _http(kept).get(
        f"/api/projects/{kept.project_id}/history", headers=_auth(kept)).get_json()["versions"]}
    agents, bobs = (drawer[row["id"]] for row in rows)
    assert [row["label"] for row in rows] == [agents.get("label"), bobs.get("label")], drawer
    assert rows[0]["by"] == versions[agents["point"]]["what"], versions
    assert rows[1]["by"] == bobs["by"]["name"], bobs


# ---------------------------------------------------------------------------
# What a load and a save carry, and copies
# ---------------------------------------------------------------------------

def test_a_load_a_shared_view_and_a_saves_answer_carry_no_history(kept):
    """The history is read from its own routes, by the owner and the editors:
    no load serves it, so a watcher's link never carries it."""
    from utk_curio.backend.app.projects import storage

    storage.write_spec(kept.owner_key, kept.project_id, {**copy.deepcopy(FLOW), **_earlier_history()})
    _synced(kept, "alice")
    base = f"/api/projects/{kept.project_id}"
    loaded = _http(kept).get(base, headers=_auth(kept)).get_json()["spec"]
    shared = _http(kept).get(f"{base}/shared").get_json()["spec"]
    answered = _http(kept).put(base, headers=_auth(kept), data=json.dumps({"name": "Renamed"})).get_json()["spec"]
    for name, spec in (("load", loaded), ("shared view", shared), ("save's answer", answered)):
        assert not set(spec) & set(storage.HISTORY_KEYS), (name, sorted(spec))
    listed = _http(kept).get(f"{base}/history", headers=_auth(kept)).get_json()
    assert [v["id"] for v in listed["versions"] if v["kind"] == "imported"] == list(
        _earlier_history()["dataflowProvenance"]["versions"]
    )


def test_a_save_carrying_history_is_imported_before_the_first_open_and_not_read_after(kept):
    """A whole save of a dataflow that has no points yet puts the history it
    carries on record, and the save's own first open imports it; once the
    dataflow has its points, what a save carries is not read, nor written
    beside the spec."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import storage

    earlier = _earlier_history()
    base = f"/api/projects/{kept.project_id}"
    saved = _http(kept).put(base, headers=_auth(kept),
                            data=json.dumps({"spec": {**copy.deepcopy(FLOW), **copy.deepcopy(earlier)}}))
    assert saved.status_code == 200, saved.get_json()
    imported = [p["id"] for p in _points(kept) if p["kind"] == "imported"]
    assert imported == list(earlier["dataflowProvenance"]["versions"])

    count = len(_points(kept))
    late = {"nodeProvenance": {"loader": [{"id": 77, "parentId": None, "code": "late()\n", "inputs": [],
                                           "outputs": [], "startTime": "", "endTime": ""}]}}
    for body in ({"history": late}, {"spec": {**copy.deepcopy(FLOW), **late}}):
        answer = _http(kept).put(base, headers=_auth(kept), data=json.dumps(body))
        assert answer.status_code == 200, answer.get_json()
    assert storage.history_sections(kept.owner_key, kept.project_id) == {}, "a late history was written beside the spec"
    assert 77 not in [e["id"] for e in history.entries(kept.owner_key, kept.project_id, "loader")["entries"]]
    assert all(p["kind"] != "imported" for p in _points(kept)[count:])


def test_a_duplicate_and_an_editors_copy_keep_the_history_and_a_watchers_copy_starts_its_own(kept):
    from utk_curio.backend.app.collaboration import history

    alice = _synced(kept, "alice")
    alice.edit(_add_node("kept-in-copies"))
    source = [v["id"] for v in history.versions(kept.owner_key, kept.project_id)["versions"]]

    def versions_of(name: str, project: dict) -> list:
        key = kept.owner_key if name == "alice" else str(kept.users[name].id)
        return [v["id"] for v in history.versions(key, project["id"])["versions"]]

    duplicate = _http(kept).post(f"/api/projects/{kept.project_id}/duplicate", headers=_auth(kept))
    assert duplicate.status_code == 201, duplicate.get_json()
    assert versions_of("alice", duplicate.get_json()) == source

    for name in ("bob", "carol"):
        made = _http(kept).post("/api/projects", headers=_auth(kept, name), data=json.dumps(
            {"name": f"{name}'s copy", "spec": copy.deepcopy(FLOW), "copy_of": kept.project_id}))
        assert made.status_code == 201, made.get_json()
        copied = made.get_json()
        if name == "bob":
            assert versions_of(name, copied) == source, "an editor's copy did not keep the history"
        else:
            own = history.versions(str(kept.users[name].id), copied["id"])["versions"]
            assert all(v["kind"] == "load" for v in own), (
                f"a watcher's copy took the history it may not read: {[(v['id'], v['kind']) for v in own]}"
            )

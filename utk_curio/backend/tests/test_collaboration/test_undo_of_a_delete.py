"""A person's delete and its Undo, as the dataflow's history has them
(``collaboration/history.py``).

A delete takes nodes and connections out and rewrites the code that names the
inputs below them, all in one transaction of the tab: one version, with an
entry on each node whose code it rewrote. Its Undo writes back what it changed.
When that leaves the dataflow as the delete found it, it is the version before
the delete put back, as Provenance's **Put this version on the canvas** makes
one, and the delete stays as a branch. Any other change that brings the nodes
back is a version of its own.

alice owns the dataflow, bob is an editor she invited (``test_history.py``'s
``kept``). Nothing waits on a clock: typing is due when a test says so.
"""

from __future__ import annotations

import copy

import pytest

from .test_dataflow_docs import room  # noqa: F401 - kept is made of it
from .test_history import (  # noqa: F401 - kept is a fixture
    _add_node, _auth, _code_of, _dataflow_at, _http, _node_ids, _points, _set_fields, _synced, _type, kept,
)

#: The code of ``shaper`` once its input is gone.
REWRITTEN = "y = [!! input_? !!]\n"


def _write(was: dict, now: dict):
    """A tab's change from *was* to *now*, in one transaction."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        assert doc_mapping.apply_dataflow(doc, was, now) == [], "the doc kept code the change rewrote"

    return change


def _without(flow: dict, *node_ids: str, **rewritten: str) -> dict:
    """*flow* once *node_ids* are deleted: their connections gone with them,
    and the code *rewritten* names."""
    out = copy.deepcopy(flow)
    out["nodes"] = [node for node in out["nodes"] if node["id"] not in node_ids]
    out["edges"] = [edge for edge in out["edges"] if edge["source"] not in node_ids and edge["target"] not in node_ids]
    for node in out["nodes"]:
        if node["id"] in rewritten:
            node["content"] = rewritten[node["id"]]
    return out


def _deletes(tab, *node_ids: str, **rewritten: str) -> tuple[dict, dict]:
    """*tab* deletes *node_ids*: the dataflow as the delete found and left it."""
    before = tab.dataflow()
    acks = tab.edit(_write(before, _without(before, *node_ids, **rewritten)))
    assert len(acks) == 1 and acks[0]["ok"], acks
    return before, tab.dataflow()


def _undoes(tab, before: dict, left: dict) -> None:
    acks = tab.edit(_write(left, before))
    assert len(acks) == 1 and acks[0]["ok"], acks


def _pause(kept) -> None:
    """Typing is due: a person stopped long enough ago."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    kept.clock.now += 2 * history.TYPING_PAUSE_S
    dataflow_docs.flush_due(kept.clock.now)


def _head(kept) -> str:
    from utk_curio.backend.app.collaboration import history

    return history.versions(kept.owner_key, kept.project_id)["head"]


def _entries(kept, node_id: str) -> list:
    from utk_curio.backend.app.collaboration import history

    return history.entries(kept.owner_key, kept.project_id, node_id)["entries"]


def _move(node_id: str, x: int):
    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        was = doc_mapping.doc_to_dataflow(doc)
        now = copy.deepcopy(was)
        next(node for node in now["nodes"] if node["id"] == node_id)["x"] = x
        doc_mapping.apply_dataflow(doc, was, now)

    return change


# ---------------------------------------------------------------------------
# One delete, one version
# ---------------------------------------------------------------------------

def test_a_delete_with_the_code_it_rewrote_is_one_version(kept):
    """The code below a deleted node, whose inputs it renumbers, is the
    delete's own: an entry of that node's on the delete's version, and no
    version of typing after it."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    _deletes(alice, "loader", shaper=REWRITTEN)
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("graph", "Node deleted")], made
    assert [(n["node"], n["kind"], n["label"]) for n in made[0]["notes"]] == [("shaper", "edit", "Node deleted")]
    assert _code_of(_dataflow_at(kept, made[0]["id"]), "shaper") == REWRITTEN
    entry = _entries(kept, "shaper")[-1]
    assert (entry["code"], entry["before"], entry["by"]["name"]) == (REWRITTEN, "y = x\n", "Alice")


def test_what_was_typed_in_a_node_the_delete_rewrote_is_a_version_before_it(kept):
    """Typing still under way in the node whose code a delete rewrites ended
    before the delete: its version holds what was typed, not the rewrite."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    alice.edit(_type("# alice\n", node="shaper"))
    _deletes(alice, "loader", shaper="# alice\n" + REWRITTEN)
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("typing", "Alice edited"), ("graph", "Node deleted")], made
    assert made[1]["parent"] == made[0]["id"]
    assert _code_of(_dataflow_at(kept, made[0]["id"]), "shaper") == "# alice\ny = x\n"
    typed, rewritten = _entries(kept, "shaper")[-2:]
    assert (typed["code"], rewritten["before"]) == ("# alice\ny = x\n", "# alice\ny = x\n")
    assert rewritten["parentId"] == typed["id"]


def test_what_was_typed_in_a_deleted_node_is_in_the_version_before_the_delete(kept):
    """On main the typing under way in a node was filed after the node was
    gone: a version after the delete, with no code to show."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    alice.edit(_type("# alice\n"))
    _deletes(alice, "loader")
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("typing", "Alice edited"), ("graph", "Node deleted")], made
    assert _code_of(_dataflow_at(kept, made[1]["parent"]), "loader") == "# alice\nx = 1\n"


def test_someone_elses_typing_in_another_node_goes_on_past_a_delete(kept):
    """A delete ends the typing in the nodes it touches alone."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    count = len(_points(kept))
    bob.edit(_type("# bob\n", node="chart"))
    alice.pump()
    _deletes(alice, "loader", shaper=REWRITTEN)
    bob.pump()
    bob.edit(_type("# goes on\n", node="chart"))
    assert [p["what"] for p in _points(kept)[count:]] == ["Node deleted"]
    _pause(kept)
    made = _points(kept)[count:]
    assert [p["what"] for p in made] == ["Node deleted", "Bob edited"], made
    assert _code_of(_dataflow_at(kept, made[1]["id"]), "chart") == "# goes on\n# bob\n{}"


def test_the_names_a_delete_changed_further_below_are_its_own_too(kept):
    """The nodes below a pool number the pool's inputs, so a delete above it
    renumbers their code as well (``followedNames.ts``)."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    _deletes(alice, "loader", shaper=REWRITTEN, chart='{"data": {"name": "input_?"}}')
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("graph", "Node deleted")], made
    assert [(n["node"], n["label"]) for n in made[0]["notes"]] == [
        ("chart", "Node deleted"), ("shaper", "Node deleted")]


def test_code_typed_in_another_node_that_came_with_a_delete_is_an_edit_of_its_own(kept):
    """All a tab did offline comes as one transaction. No connection the
    delete took out fed the loader, so what alice typed there is no rewrite of
    the delete's: it is her typing, under her name."""
    alice = _synced(kept, "alice")
    count = len(_points(kept))
    before = alice.dataflow()
    worked = copy.deepcopy(before)
    next(n for n in worked["nodes"] if n["id"] == "loader")["content"] = "# offline\nx = 1\n"
    alice.edit(_write(before, _without(worked, "chart")))
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("graph", "Node deleted"), ("typing", "Alice edited")], made
    assert "notes" not in made[0], made[0]
    entry = _entries(kept, "loader")[-1]
    assert (entry["label"], entry["code"], entry["before"]) == ("Alice edited", "# offline\nx = 1\n", "x = 1\n")


# ---------------------------------------------------------------------------
# Its Undo: the version before it, put back
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("taken_out", [("loader",), ("loader", "chart")], ids=["one-node", "two-nodes"])
def test_an_undone_delete_is_the_version_before_it_put_back(kept, taken_out):
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    version = _head(kept)
    before, left = _deletes(alice, *taken_out, shaper=REWRITTEN)
    count = len(_points(kept))
    _undoes(alice, before, left)
    _pause(kept)

    made = _points(kept)[count:]
    assert [(p["kind"], p["restores"], p["parent"], p["by"]["name"]) for p in made] == [
        ("putBack", version, version, "Alice")], made
    assert "notes" not in made[0], "the code put back is an entry the node has already"
    assert _head(kept) == made[0]["id"]
    bob.pump()
    for flow in (_dataflow_at(kept, made[0]["id"]), bob.dataflow(), kept.live()["dataflow"]):
        assert _node_ids(flow) == ["loader", "shaper", "chart"]
        assert [edge["id"] for edge in flow["edges"]] == ["e1", "e2"]
        assert _code_of(flow, "shaper") == "y = x\n"


def test_the_undo_keeps_what_was_changed_before_the_delete_and_made_no_version(kept):
    """A node moved, and a goal written, make no version: the delete found
    them so, and so does its Undo leave them."""
    alice = _synced(kept, "alice")
    version = _head(kept)
    alice.edit(_move("shaper", 777))
    alice.edit(_set_fields(task="Map the heat"))
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    _undoes(alice, before, left)

    newest = _points(kept)[-1]
    assert (newest["kind"], newest["restores"]) == ("putBack", version)
    flow = _dataflow_at(kept, newest["id"])
    assert (next(n for n in flow["nodes"] if n["id"] == "shaper")["x"], flow["task"]) == (777, "Map the heat")


def test_a_save_and_a_run_since_the_delete_leave_its_undo_the_version_put_back(kept):
    """Neither changes the dataflow."""
    import json

    alice = _synced(kept, "alice")
    version = _head(kept)
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    base = f"/api/projects/{kept.project_id}/history"
    ran = _http(kept).post(f"{base}/nodes/shaper/runs", headers=_auth(kept), data=json.dumps({
        "code": REWRITTEN, "inputs": [], "outputs": [],
        "startTime": "2026-12-30T10:00:00Z", "endTime": "2026-12-30T10:00:01Z"}))
    assert ran.status_code == 201, ran.get_json()
    saved = _http(kept).post(f"{base}/saved", headers=_auth(kept))
    assert saved.status_code == 201, saved.get_json()
    _undoes(alice, before, left)

    newest = _points(kept)[-1]
    assert (newest["kind"], newest["restores"]) == ("putBack", version)


def test_the_next_change_is_made_from_the_version_the_undo_put_back(kept):
    alice = _synced(kept, "alice")
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    _undoes(alice, before, left)
    put_back = _points(kept)[-1]
    alice.edit(_add_node("later"))
    newest = _points(kept)[-1]
    assert (newest["what"], newest["parent"]) == ("Node added", put_back["id"])


# ---------------------------------------------------------------------------
# What is no version put back
# ---------------------------------------------------------------------------

def test_a_node_brought_back_after_another_change_is_a_change_of_its_own(kept):
    """The dataflow then holds what bob added since, which no version before
    the delete did, and his node stays."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    bob.pump()
    bob.edit(_add_node("by-bob"))
    alice.pump()
    count = len(_points(kept))
    _undoes(alice, before, left)

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("graph", "Node added")], made
    flow = _dataflow_at(kept, made[0]["id"])
    assert set(_node_ids(flow)) == {"loader", "shaper", "chart", "by-bob"}
    assert _code_of(flow, "shaper") == "y = x\n"


def test_what_bob_moved_since_the_delete_stays_as_he_left_it(kept):
    """A move makes no version of its own, so the delete is still the last
    one: the Undo is no version put back all the same, and undoes no move."""
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    bob.pump()
    bob.edit(_move("chart", 1234))
    alice.pump()
    _undoes(alice, before, left)

    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"]) == ("graph", "Node added"), newest
    flow = _dataflow_at(kept, newest["id"])
    assert next(n for n in flow["nodes"] if n["id"] == "chart")["x"] == 1234


def test_the_undo_of_a_delete_made_with_other_changes_offline_keeps_them(kept):
    """All a tab did offline comes as one transaction, the delete with the
    rest. Its Undo takes back the delete alone, which leaves what no version
    holds: putting back the version before would lose the offline work."""
    alice = _synced(kept, "alice")
    before = alice.dataflow()
    worked = copy.deepcopy(before)
    next(n for n in worked["nodes"] if n["id"] == "chart").update(x=999, content='{"mark": "bar"}')
    alice.edit(_write(before, _without(worked, "loader", shaper=REWRITTEN)))
    assert _points(kept)[-1]["what"] == "Node deleted"
    count = len(_points(kept))
    _undoes(alice, worked, alice.dataflow())

    made = _points(kept)[count:]
    assert [(p["kind"], p["what"]) for p in made] == [("graph", "Node added")], made
    flow = _dataflow_at(kept, made[0]["id"])
    assert set(_node_ids(flow)) == {"loader", "shaper", "chart"}
    assert next(n for n in flow["nodes"] if n["id"] == "chart")["x"] == 999
    assert (_code_of(flow, "chart"), _code_of(flow, "shaper")) == ('{"mark": "bar"}', "y = x\n")


def test_another_person_bringing_the_node_back_makes_a_change_of_their_own(kept):
    alice, bob = _synced(kept, "alice"), _synced(kept, "bob")
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    bob.pump()
    _undoes(bob, before, left)
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"], newest["by"]["name"]) == ("graph", "Node added", "Bob")


def test_a_node_brought_back_with_other_code_is_a_change_of_its_own(kept):
    alice = _synced(kept, "alice")
    before, left = _deletes(alice, "loader", shaper=REWRITTEN)
    other = copy.deepcopy(before)
    next(n for n in other["nodes"] if n["id"] == "loader")["content"] = "x = 2\n"
    _undoes(alice, other, left)
    newest = _points(kept)[-1]
    assert (newest["kind"], newest["what"]) == ("graph", "Node added")

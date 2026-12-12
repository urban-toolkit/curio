"""A write the doc's layout has no place for goes to ``spec.trill.json``
alone (``dataflow_docs._without_doc``), and it merges what its writer changed
as a write to the doc does: a node field by field, a list entry by entry.

alice's chart holds a field the layout gives a node for something else
(``place``, ``doc_mapping.mappable``), so no doc holds her dataflow and every
write of it goes to the file alone. A writer reads the dataflow, alice writes
it meanwhile, then the writer writes: what the writer left alone stays as she
left it, a node's code lands only where the file still holds the code the
writer read (the check an Undo meets), and no connection is left pointing at a
node that is gone. Each test checks which of its writes went to the file
alone: every one, but in the case of a list of nodes the doc cannot key that
checks the doc's write too.
"""

from __future__ import annotations

import copy

import pytest

from utk_curio.backend.app.collaboration import doc_mapping

from .test_dataflow_docs import SPEC, _code, _type, room  # noqa: F401 - room is a fixture
from .test_doc_writers import BUILDER, _auth, _connection

#: A node beside alice's loader and chart.
TABLE = {"id": "table", "type": "curio.builtin/code", "x": 600, "y": 20, "content": "t = 0\n",
         "out": "DATAFRAME", "in": "DEFAULT", "goal": "", "metadata": {"keywords": []}}

#: The node fields the layout gives a node for something else.
OFF_THE_LAYOUT = sorted(doc_mapping.NODE_DOC_KEYS - set(doc_mapping.LAYOUT["node"]))


@pytest.fixture()
def alone(room, monkeypatch) -> list:
    """What each write that goes to the file alone is, its actor's ``what``,
    in order."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    without_doc = dataflow_docs._without_doc
    seen: list = []

    def recorded(*args, **kwargs):
        seen.append(next(a.what for a in (*args, *kwargs.values()) if isinstance(a, dataflow_docs.Actor)))
        return without_doc(*args, **kwargs)

    monkeypatch.setattr(dataflow_docs, "_without_doc", recorded)
    return seen


def _off_the_layout(room, **chart) -> dict:
    """Write alice's dataflow with the table beside its loader and chart, and
    on the chart ``place`` and the fields *chart* gives: fields the doc's
    layout has no place for. The spec written."""
    spec = copy.deepcopy(SPEC)
    spec["dataflow"]["nodes"][1].update({"place": "here", **chart})
    spec["dataflow"]["nodes"].append(copy.deepcopy(TABLE))
    room.write_elsewhere(spec)
    return spec


def _node(dataflow: dict, node_id: str) -> dict:
    return next(node for node in dataflow["nodes"] if node["id"] == node_id)


def _ids(entries: list) -> list:
    return sorted(entry["id"] for entry in entries)


def _without(node_id: str):
    """A change that takes the node *node_id* out."""
    def change(flow):
        flow["nodes"] = [node for node in flow["nodes"] if node["id"] != node_id]
    return change


def _read(room):
    """The dataflow as a writer reads it, to change and then write."""
    from utk_curio.backend.app.collaboration.dataflow_docs import live

    return live(room.owner_key, room.project_id)


def _alice_writes(room, change) -> None:
    """alice's own change: *change* made to the dataflow as it is now, and
    written as a tab's edit is."""
    from utk_curio.backend.app.collaboration.dataflow_docs import person, write

    spec = _read(room)
    change(spec["dataflow"])
    written = write(room.owner_key, room.project_id, spec, person(room.owner_key, "edit"))
    assert written.wrote, written


def _writes(room, spec, what: str = "solve", **kwargs):
    """The agent's write of *spec*, which :func:`_read` handed it."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_agent, write

    return write(room.owner_key, room.project_id, spec, by_agent(BUILDER, room.owner_key, what), **kwargs)


def test_a_write_to_one_node_keeps_what_someone_wrote_meanwhile_in_another(room, alone):
    """The writer changes the loader's code. alice changed the table's code
    and the chart's ``place`` meanwhile: both stay hers, as the write takes
    what the writer changed, not the list of nodes it read."""
    _off_the_layout(room)
    spec = _read(room)

    def alices(flow):
        _node(flow, "table")["content"] = "t = 1\n"
        _node(flow, "chart")["place"] = "there"

    _alice_writes(room, alices)
    _node(spec["dataflow"], "loader")["content"] = "y = 2\n"

    written = _writes(room, spec)

    assert alone == ["edit", "solve"], alone
    assert written.wrote and written.refused == (), written
    on_disk = room.on_disk()["dataflow"]
    assert _code(on_disk) == "y = 2\n"
    assert _code(on_disk, "table") == "t = 1\n", "the write put back the table's code it read over alice's"
    assert _node(on_disk, "chart")["place"] == "there", _node(on_disk, "chart")


def test_a_settings_write_keeps_the_code_someone_wrote_meanwhile_in_its_node(room, alone):
    """An agent's settings write (``node.settings.write``) changes the value
    of the loader's widget. alice typed in the loader's code meanwhile: her
    code stays, and the value lands."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, lambda flow: _node(flow, "loader").update(content="# alice\nx = 1\n"))
    _node(spec["dataflow"], "loader")["metadata"]["widgets"][0]["value"] = 9

    written = _writes(room, spec, "apply", standing=("loader",))

    assert alone == ["edit", "apply"], alone
    assert written.wrote and written.refused == (), written
    loader = _node(room.on_disk()["dataflow"], "loader")
    assert loader["content"] == "# alice\nx = 1\n", "the settings write put back the code it read over alice's"
    assert loader["metadata"]["widgets"][0]["value"] == 9, loader


def test_a_writers_code_over_code_someone_changed_meanwhile_is_refused_and_it_is_told(room, alone):
    """A writer's code lands only where the file still holds the code it
    read, as in the doc. alice typed in the loader meanwhile: her code stays,
    and the writer is told so before the file is written. Its code for the
    table lands."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, lambda flow: _node(flow, "loader").update(content="# alice\nx = 1\n"))
    _node(spec["dataflow"], "loader")["content"] = "y = 2\n"
    _node(spec["dataflow"], "table")["content"] = "t = 2\n"
    told: list = []

    def refused(ids):
        told.append((ids, _code(room.on_disk()["dataflow"], "table")))

    written = _writes(room, spec, on_refused=refused)

    assert alone == ["edit", "solve"], alone
    assert written.refused == ("loader",), written
    assert told == [(("loader",), "t = 0\n")], "the writer was not told, or told after the file was written"
    on_disk = room.on_disk()["dataflow"]
    assert _code(on_disk) == "# alice\nx = 1\n", "the writer's code replaced what alice typed"
    assert _code(on_disk, "table") == "t = 2\n"


def test_a_code_put_back_over_code_someone_changed_since_is_refused(room, alone):
    """The history's checked code write (the Map Editor's Undo and Redo, an
    agent change's Undo) puts code back only while the node still holds the
    code it began from: alice changed the loader's code since, so nothing is
    put back. From the code she wrote, it is."""
    _off_the_layout(room)
    _alice_writes(room, lambda flow: _node(flow, "loader").update(content="# alice\nx = 1\n"))
    client = room.application.test_client()
    path = f"/api/projects/{room.project_id}/history/nodes/loader/code"

    refused = client.post(path, json={"from": "x = 1\n", "code": "x = 0\n", "label": "Undo"}, headers=_auth(room))

    assert alone == ["edit", "code"], alone
    assert refused.status_code == 409, refused.get_data(as_text=True)
    assert _code(room.on_disk()["dataflow"]) == "# alice\nx = 1\n"

    put_back = client.post(path, json={"from": "# alice\nx = 1\n", "code": "x = 0\n", "label": "Undo"},
                           headers=_auth(room))

    assert put_back.status_code == 200, put_back.get_data(as_text=True)
    assert _code(room.on_disk()["dataflow"]) == "x = 0\n"


def test_nodes_and_connections_someone_added_meanwhile_stay_beside_the_writers(room, alone):
    """alice adds a note and draws a connection into the table; the writer
    adds a node of its own and draws one out of the table. Each list keeps
    both."""
    _off_the_layout(room)
    spec = _read(room)

    def alices(flow):
        flow["nodes"].append({"id": "note", "type": "curio.builtin/code", "x": 900, "y": 20, "content": ""})
        flow["edges"].append(_connection("alice-e", "loader", "table"))

    _alice_writes(room, alices)
    spec["dataflow"]["nodes"].append({"id": "extra", "type": "curio.builtin/code", "x": 900, "y": 300, "content": ""})
    spec["dataflow"]["edges"].append(_connection("writer-e", "table", "extra"))

    written = _writes(room, spec, "plan")

    assert alone == ["edit", "plan"], alone
    assert written.wrote and written.dropped == (), written
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "extra", "loader", "note", "table"], on_disk["nodes"]
    assert _ids(on_disk["edges"]) == ["alice-e", "e1", "writer-e"], on_disk["edges"]


def test_a_connection_drawn_to_a_node_removed_meanwhile_does_not_land_and_the_writer_is_told(room, alone):
    """The writer draws a connection out of the table, which alice removed
    meanwhile: it does not land, and the writer is told, as in the doc."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, _without("table"))
    spec["dataflow"]["edges"].append(_connection("writer-e", "table", "chart"))
    told: list = []

    written = _writes(room, spec, "plan", on_dropped=told.extend)

    assert alone == ["edit", "plan"], alone
    assert written.dropped == ("writer-e",) and told == ["writer-e"], (written, told)
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "loader"], on_disk["nodes"]
    assert _ids(on_disk["edges"]) == ["e1"], "a connection points at a node that is gone"


def test_a_connection_someone_drew_to_a_node_the_writer_removes_goes_with_it(room, alone):
    """alice draws a connection into the table, which the writer then
    removes: the connection goes with the table, as in the doc."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, lambda flow: flow["edges"].append(_connection("alice-e", "loader", "table")))
    _without("table")(spec["dataflow"])

    written = _writes(room, spec, "plan")

    assert alone == ["edit", "plan"], alone
    assert written.wrote and written.dropped == (), written
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "loader"], on_disk["nodes"]
    assert _ids(on_disk["edges"]) == ["e1"], "a connection points at a node that is gone"


def test_a_change_to_a_node_removed_meanwhile_brings_it_back_nowhere(room, alone):
    """The writer changes the table's code and the loader's; alice removed
    the table meanwhile. The table stays out, and the loader takes the
    writer's code."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, _without("table"))
    _node(spec["dataflow"], "table")["content"] = "t = 2\n"
    _node(spec["dataflow"], "loader")["content"] = "y = 2\n"

    _writes(room, spec)

    assert alone == ["edit", "solve"], alone
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "loader"], "the write brought back a node alice removed"
    assert _code(on_disk) == "y = 2\n"


def test_a_checked_field_someone_changed_meanwhile_keeps_theirs(room, alone):
    """The goal, a field the writer checks (``write``'s *checked*), lands only
    while the file still holds what the writer read, as in the doc: alice set
    it meanwhile, so hers stays and the writer is told. The name it changed
    beside lands."""
    _off_the_layout(room)
    spec = _read(room)
    _alice_writes(room, lambda flow: flow.update(task="Map the parks"))
    spec["dataflow"]["task"] = "Find the shaded parks"
    spec["dataflow"]["name"] = "Parks"
    told: list = []

    written = _writes(room, spec, "plan", checked=("task",), on_kept=told.extend)

    assert alone == ["edit", "plan"], alone
    assert written.kept == ("task",) and told == ["task"], (written, told)
    on_disk = room.on_disk()["dataflow"]
    assert (on_disk["task"], on_disk["name"]) == ("Map the parks", "Parks")


@pytest.mark.parametrize("field", OFF_THE_LAYOUT)
def test_fields_named_as_an_escaped_one_stay_apart(room, alone, field):
    """The chart holds a field the layout gives a node for something else,
    and two named as that field is in the doc a write to the file alone
    builds (``doc_mapping.ESCAPE`` before its name, once and twice). alice
    changes the one named with the escape once; the writer changes the field
    itself and the loader. Each change lands on its own field, the third
    stays, and the chart keeps its fields in their places."""
    escape = doc_mapping.ESCAPE
    on_file = _off_the_layout(room, **{field: {"kept": field}, escape + field: 1, escape * 2 + field: 2})
    spec = _read(room)
    _alice_writes(room, lambda flow: _node(flow, "chart").update({escape + field: 10}))
    _node(spec["dataflow"], "chart")[field] = {"kept": "the writer's"}
    _node(spec["dataflow"], "loader")["content"] = "y = 2\n"

    written = _writes(room, spec)

    assert alone == ["edit", "solve"], alone
    assert written.wrote and written.refused == (), written
    on_disk = room.on_disk()["dataflow"]
    chart = _node(on_disk, "chart")
    assert (chart[field], chart[escape + field], chart[escape * 2 + field]) == ({"kept": "the writer's"}, 10, 2), chart
    assert list(chart) == list(_node(on_file["dataflow"], "chart")), "a field of the chart moved"
    assert _code(on_disk) == "y = 2\n"


@pytest.mark.parametrize("off_the_layout", [False, True], ids=["in-the-doc", "to-the-file-alone"])
def test_a_list_of_nodes_the_doc_cannot_key_keeps_the_connections_between_them(room, alone, off_the_layout):
    """The writer adds a node with no id, so the doc cannot key its list of
    nodes and holds it whole (``doc_mapping._apply_entries``), and adds a node
    with one, which it connects the loader to. The doc still holds both ends
    of each connection, so neither alice's nor the writer's is taken out as
    one to a node that is gone, in the doc and on the file alone alike."""
    if off_the_layout:
        _off_the_layout(room)
    spec = _read(room)
    spec["dataflow"]["nodes"] += [
        {"id": "extra", "type": "curio.builtin/code", "x": 900, "y": 20, "content": "z = 1\n"},
        {"type": "curio.builtin/code", "x": 0, "y": 300, "content": "y = 1\n"},
    ]
    spec["dataflow"]["edges"].append(_connection("e2", "loader", "extra"))
    told: list = []

    written = _writes(room, spec, on_dropped=told.extend)

    assert alone == (["solve"] if off_the_layout else []), alone
    assert written.wrote and written.dropped == () and told == [], (written, told)
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["edges"]) == ["e1", "e2"], "a connection between nodes the list holds was taken out"
    assert len(on_disk["nodes"]) == len(spec["dataflow"]["nodes"]), on_disk["nodes"]


def test_a_write_off_the_layout_keeps_what_a_tab_typed_before_the_doc_wrote_it(room, alone):
    """The dataflow's doc is open, and alice typed in the loader's code, which
    the doc holds and its file does not yet: the doc writes it a while after.
    The writer gives the chart ``place`` and changes its code, so its write
    goes to the file alone and the doc is let go: what alice typed is
    written first, so it stays hers beside the writer's change, and her
    typing under way ends as a point in the history, as when a doc closes."""
    from utk_curio.backend.app.collaboration import history

    spec = _read(room)
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# typed\n"))
    assert _code(room.on_disk()["dataflow"]) == "x = 1\n", "the doc wrote what alice typed before the test asked"
    _node(spec["dataflow"], "chart").update({"place": "here", "content": '{"mark": "bar"}'})

    written = _writes(room, spec)

    assert alone == ["solve"], alone
    assert written.wrote and written.refused == (), written
    on_disk = room.on_disk()["dataflow"]
    assert _code(on_disk) == "# typed\nx = 1\n", "the write lost what alice typed before the doc wrote it"
    chart = _node(on_disk, "chart")
    assert (chart["place"], chart["content"]) == ("here", '{"mark": "bar"}'), chart
    typed = [(point["what"], [note["node"] for note in point["notes"]])
             for point in history.points(room.owner_key, room.project_id) if point["kind"] == "typing"]
    assert typed == [("Alice edited", ["loader"])], "alice's typing under way never became a point"


def test_a_write_off_the_layout_whose_doc_cannot_write_first_writes_nothing(room, alone, monkeypatch):
    """The open doc's write of what alice typed fails, as on a full disk: the
    writer's write fails with it before anything is written, and the doc
    stays open with what she typed, which its next write puts in the file."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = _read(room)
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# typed\n"))
    _node(spec["dataflow"], "chart")["place"] = "here"
    written = dataflow_docs._written

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(dataflow_docs, "_written", full)
    with pytest.raises(OSError, match="No space left"):
        _writes(room, spec)
    monkeypatch.setattr(dataflow_docs, "_written", written)

    assert alone == ["solve"], alone
    on_disk = room.on_disk()["dataflow"]
    assert (_code(on_disk), "place" in _node(on_disk, "chart")) == ("x = 1\n", False), "the failed write wrote"
    assert room.docs.is_open(room.project_id), "the doc that could not write was let go"
    assert room.docs.flush(room.project_id) is True
    assert _code(room.on_disk()["dataflow"]) == "# typed\nx = 1\n"


def test_a_write_off_the_layout_lands_when_the_typing_cannot_become_a_point(room, alone, monkeypatch):
    """alice's typing under way cannot be made a point as the doc is let go
    (the history's file cannot be written, say): the writer's write lands all
    the same, with what she typed, as a doc that closes goes all the same."""
    from utk_curio.backend.app.collaboration import history

    spec = _read(room)
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# typed\n"))
    _node(spec["dataflow"], "chart")["place"] = "here"
    close_typing = history.close_typing

    def unwritable(*args, **kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(history, "close_typing", unwritable)
    written = _writes(room, spec)
    monkeypatch.setattr(history, "close_typing", close_typing)

    assert alone == ["solve"] and written.wrote, (alone, written)
    on_disk = room.on_disk()["dataflow"]
    assert (_code(on_disk), _node(on_disk, "chart")["place"]) == ("# typed\nx = 1\n", "here"), on_disk
    assert not room.docs.is_open(room.project_id), "the doc whose typing could not be a point stayed open"


def test_a_write_off_the_layout_lets_another_accounts_doc_by_its_id_go_writing_nothing(room, alone, monkeypatch):
    """A doc open under the dataflow's id for another account's dataflow, as
    only tests reuse an id, is not this dataflow's: a write to the file alone
    lets it go writing nothing, as a doc's open lets it go (``_held``)."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = _read(room)
    assert not room.docs.is_open(room.project_id), "a doc of the dataflow was open before the test's"
    _node(spec["dataflow"], "chart")["place"] = "here"
    bobs = dataflow_docs._OpenDoc(room.project_id, str(room.users["bob"].id))
    with dataflow_docs._lock:
        dataflow_docs._docs[room.project_id] = bobs
    flushed: list = []
    flush = dataflow_docs._flush

    def recorded(entry):
        flushed.append(entry)
        return flush(entry)

    monkeypatch.setattr(dataflow_docs, "_flush", recorded)
    written = _writes(room, spec)

    assert alone == ["solve"] and written.wrote, (alone, written)
    assert flushed == [], "the write wrote another account's doc"
    assert bobs.closed and not room.docs.is_open(room.project_id), "another account's doc stayed open"
    assert _node(room.on_disk()["dataflow"], "chart")["place"] == "here"


def test_a_doc_a_tab_opened_during_a_write_off_the_layout_goes_once_it_is_written(room, alone, monkeypatch):
    """A tab that starts while a write to the file alone holds no doc opens
    one from the file as it was (a doc's open takes no spec lock). Once the
    write has put a field the layout has no place for in the file, that doc
    goes, writing nothing: its next write would put back over the file what
    it holds, the writer's change and the field left out. The next tab's
    start is refused, as no doc can be built from the file."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = _read(room)
    _node(spec["dataflow"], "chart").update({"place": "here", "content": '{"mark": "bar"}'})
    drop_pointer = dataflow_docs._drop_pointer
    opened: list = []

    def a_tab_starts(*args, **kwargs):
        drop_pointer(*args, **kwargs)
        if not opened:
            with dataflow_docs._held(room.project_id, room.owner_key) as entry:
                opened.append(entry)

    monkeypatch.setattr(dataflow_docs, "_drop_pointer", a_tab_starts)
    written = _writes(room, spec)
    monkeypatch.setattr(dataflow_docs, "_drop_pointer", drop_pointer)

    assert alone == ["solve"] and written.wrote, (alone, written)
    assert opened and opened[0].closed, "the doc a tab opened during the write stayed open"
    refused = room.tab("bob").sync()
    assert (refused["ok"], refused.get("error")) == (False, "unmappable"), refused
    chart = _node(room.on_disk()["dataflow"], "chart")
    assert (chart["place"], chart["content"]) == ("here", '{"mark": "bar"}'), chart


def test_a_put_keeps_a_node_added_after_what_it_read(room, alone):
    """The whole-dataflow PUT makes the file match what it sends from what it
    read (``put``'s *over*): a node alice added after that read stays, as in
    the doc, and the PUT's own change lands."""
    from utk_curio.backend.app.collaboration.dataflow_docs import person, put

    _off_the_layout(room)
    over = _read(room)
    sent = copy.deepcopy(dict(over))
    _node(sent["dataflow"], "loader")["x"] = 50
    _alice_writes(room, lambda flow: flow["nodes"].append(
        {"id": "note", "type": "curio.builtin/code", "x": 900, "y": 20, "content": ""}))

    written = put(room.owner_key, room.project_id, sent, over=over, actor=person(room.owner_key, "save"))

    assert alone == ["edit", "save"], alone
    assert written.wrote, written
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "loader", "note", "table"], "the PUT took out a node added since"
    assert _node(on_disk, "loader")["x"] == 50 and _node(on_disk, "chart")["place"] == "here"


def test_a_put_takes_out_the_node_it_leaves_out(room, alone):
    """The PUT that leaves the table out takes it out, and leaves the chart's
    field off the layout as it was."""
    from utk_curio.backend.app.collaboration.dataflow_docs import person, put

    _off_the_layout(room)
    over = _read(room)
    sent = copy.deepcopy(dict(over))
    _without("table")(sent["dataflow"])

    written = put(room.owner_key, room.project_id, sent, over=over, actor=person(room.owner_key, "save"))

    assert alone == ["save"], alone
    assert written.wrote, written
    on_disk = room.on_disk()["dataflow"]
    assert _ids(on_disk["nodes"]) == ["chart", "loader"], on_disk["nodes"]
    assert _node(on_disk, "chart")["place"] == "here"


def test_a_put_through_the_route_writes_what_it_sends(room, alone):
    """The Projects page's PUT of a dataflow the doc has no place for writes
    the file alone, as it sends it."""
    _off_the_layout(room)
    sent = room.on_disk()
    sent["dataflow"]["name"] = "Put"
    _node(sent["dataflow"], "chart")["content"] = '{"mark": "point"}'

    resp = room.application.test_client().put(
        f"/api/projects/{room.project_id}", json={"spec": sent}, headers=_auth(room),
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert alone and set(alone) == {"save"}, alone
    on_disk = room.on_disk()["dataflow"]
    assert on_disk["name"] == "Put" and _code(on_disk, "chart") == '{"mark": "point"}'
    assert _node(on_disk, "chart")["place"] == "here"

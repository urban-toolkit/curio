"""``view.select``: the View Analyst selects rows in a chart or a map, for everyone in the dataflow.

alice owns a dataflow, a Python node feeding a chart of building heights,
whose point selection names its rows by ``building_id``, beside a chart that
selects by position and a map that loads its own parks; she invited bob to
edit it. Each selection lands at once as the agent's change asked by its
asker, in the node's ``metadata.sharedSelections``, and its Undo puts back
what the view held before. While it lands, the agent's state in the room
names the view's node, writing a selection, and it takes no lock.

``where`` and ``top`` pick from the dataflow's last results, whoever ran
them, else from the saved output, and say which. A result a saved key of
bob's made, which he alone reads, gives way to what everyone reads, and the
change says why; with nothing else to read, nothing changes. ``values`` are
checked against the same
data, at most 10,000 in all. A column's name and a value are never SQL. A
view whose data only the browser holds takes alice's values, not counted,
and refuses bob's agent, saying why. node.read and dataflow.read tell a
selection by its count, never its values, and so does view.picture to a
model that takes no pictures, which gets the view as node.read gives it.

A tab replaces the chip of a map's layer before it draws, so a selection in
that layer is kept under the table the tab then reads, and its rows are read
as those of a layer written by its name. Below a Map Editor the rows are what
the map draws before any run, the Map Editor's edits among them, or what the
map last ran with when they cannot be read. Below a Data Pool they are those
of the pool's tab that the map calls so.

A node is a view when its template declares one. A package's ring chart,
which draws with a grammar of its own, is selected in by the field its
document names where its template's ``keyFields`` points, over what reaches
its input, as for any other view; without the declaration, with a
declaration of no key fields, or with no field at those paths, nothing
changes and the call says why. The View Analyst on the canvas is handed a
node's views skill with its first view.select or node.output.read on the
node, a refusal's among them, and holds it from then on.

The sandbox is a fake, as in ``test_node_output_read.py``, but for its
answer to a match, which the sandbox's own read makes
(``sandbox/reads/matches.py``, and for a map below a Map Editor or a Data Pool
``sandbox/reads/networks.py``) on a table each output name stands for. New
names are imported inside each test, so the module imports on a checkout
without them and each test fails on its own.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account, _Script
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play, _record_as_saved, _Reply

VA = "agent.curio.view-analyst@1"
CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
BOB_TOKEN = "bob-token-for-view-selects"
#: The chart's spec: a point selection over the column that names each row.
HEIGHTS = {"mark": "bar", "params": [{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
           "encoding": {"x": {"field": "building_id"}, "y": {"field": "height_m"}}}
#: A chart whose point selection names no fields, so it selects by position.
BY_POSITION = {"mark": "bar", "params": [{"name": "pick", "select": "point"}]}
#: A map that loads its parks itself, so only the browser holds its rows.
PARKS = {"data": [{"name": "parks"}], "map": {"layerRefs": [{"dataRef": "parks", "selectFields": ["park_id"]}]}}


class _Refusal(_Reply):
    ok = False

    def __init__(self, status, payload):
        super().__init__(payload)
        self.status_code = status


def _buildings(ids, tall) -> "object":
    """A table of buildings: those of *tall* 250 m high, the rest 150 m; the
    seventh is named ``1 OR 1=1``."""
    import pandas as pd

    ids = list(ids)
    return pd.DataFrame({"building_id": ids, "height_m": [250.0 if i in tall else 150.0 for i in ids],
                         "name": ["1 OR 1=1" if i == 7 else f"b{i}" for i in ids]})


#: The saved output: 30 buildings, the 21 from 10 on over 200 m.
SAVED = range(1, 31), range(10, 31)
#: What bob's run makes: 26 buildings, 17 of the saved output's 21 tall ones
#: among them, of which only 7 are tall in his.
BOBS = range(1, 27), range(20, 27)


@pytest.fixture()
def sandbox(monkeypatch, tmp_path):
    """A play answers an artifact of its own, named after its node and its
    turn, one table unless ``dataType`` says otherwise, or what ``tables``
    holds for the node, with its type. A match answers what
    the sandbox's own read finds on the table ``frames`` holds for its output
    name, or what ``answers`` holds for it, or not found; each is noted in
    ``matches``, and one of a map below a Map Editor or a Data Pool in
    ``networks``."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.reads import ReadRefused, matches

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"made": {}, "plays": 0, "dataType": "dataframe", "frames": {}, "answers": {}, "matches": [],
             "networks": [], "tables": {}}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["plays"] += 1
        made = f"art-{node}-{state['plays']}"
        state["made"][body["session_id"]] = made
        table, data_type = state["tables"].get(node, (None, state["dataType"]))
        if table is not None:
            state["frames"][made] = table
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": data_type}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        params = dict(kwargs.get("params") or {})
        name = params.get("fileName")
        if path == "/network":
            from utk_curio.backend.tests.test_agents import _map_networks

            state["networks"].append({"name": kwargs["json"]["file_path"], "match": kwargs["json"]["network"]["match"],
                                      "account": kwargs.get("account")})
            status, answer = _map_networks.answered(state["frames"], kwargs["json"], str(tmp_path))
            return _Reply(answer) if status == 200 else _Refusal(status, answer)
        if path != "/output-match":
            return _Reply({"dataType": "dataframe", "data": {"made": [name]}, "totalRows": 1})
        match = kwargs["json"]["match"]
        state["matches"].append({"name": name, "match": match, "account": kwargs.get("account")})
        if name in state["answers"]:
            return _Reply(state["answers"][name])
        if name not in state["frames"]:
            return _Refusal(404, {"error": "not-found", "message": "", "fileName": name})
        try:
            return _Reply(matches.matched(state["frames"][name], match, str(tmp_path)))
        except ReadRefused as refused:
            return _Refusal(refused.status, {"error": refused.code, "message": str(refused), "meta": refused.meta,
                                             "fileName": name})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(output_reads, "sandbox_request", read)
    return state


def _nodes() -> list:
    return [
        {"id": "heights", "type": CODE, "content": _content("heights"), "title": "Heights"},
        {"id": "chart", "type": CHART, "content": json.dumps(HEIGHTS), "title": "Building heights"},
        {"id": "position", "type": CHART, "content": json.dumps(BY_POSITION), "title": "By position"},
        {"id": "parks", "type": AUTARK, "content": json.dumps(PARKS), "title": "Parks map"},
    ]


@pytest.fixture()
def flow(client, db, user_and_token, tmp_curio, sandbox):
    """alice's dataflow, its View Analyst on the canvas, and bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    alice, token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    edges = [{"id": f"heights-{to}", "source": "heights", "target": to, "targetHandle": "in"}
             for to in ("chart", "position")]
    created = client.post("/api/projects", headers=_auth(token), json={
        "name": "Loop", "spec": {"dataflow": {"nodes": _nodes(), "edges": edges, "packages": []}}, "outputs": [],
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    pid = created.get_json()["id"]
    installed = client.post(f"/api/agents/projects/{pid}/install", json={"coord": VA}, headers=_auth(token))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{pid}/attachments",
                           json={"coord": VA, "target": {"kind": "canvas"}}, headers=_auth(token))
    assert attached.status_code in (200, 201), attached.get_data(as_text=True)
    access.add_editor(alice, pid, "bob")
    return SimpleNamespace(pid=pid, att=attached.get_json()["attachmentId"], key=str(alice.id),
                           alice=alice, token=token, bob=bob, sandbox=sandbox)


@pytest.fixture()
def script(monkeypatch):
    replies = _Script()
    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", replies)
    return replies


def _ask(client, flow, token, script, params, message="Select the tall buildings.") -> dict:
    """One turn of the View Analyst, asked by *token*'s account, whose model
    calls view.select with *params*, then answers."""
    call = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": "view.select", "params": params}}) + "\n```"
    # The script answers by how many calls it holds: each turn starts from none.
    script.calls.clear()
    script.replies[:] = [call, "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": message}, headers=_auth(token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran.get_json()


def _said(script) -> str:
    """What view.select answered the model."""
    _config, messages = script.calls[-1]
    said = [m["content"] for m in messages if m.get("role") == "user"
            and (m.get("content") or "").startswith("[tool result] view.select:")]
    assert len(said) == 1, said
    return said[0]


def _card(body) -> dict:
    [card] = [part for part in body["content"] if part["type"] == "change"]
    return card


def _refused(body, script) -> str:
    assert [part for part in body["content"] if part["type"] == "change"] == []
    said = _said(script)
    assert said.startswith("[tool result] view.select: refused"), said
    return said


def _held(flow, node_id="chart") -> dict:
    """The agents' selections *node_id* holds now, by view."""
    from utk_curio.backend.app.collaboration import dataflow_docs, shared_selections

    nodes = dataflow_docs.live(flow.key, flow.pid)["dataflow"]["nodes"]
    return shared_selections.entries(next(n for n in nodes if n["id"] == node_id).get("metadata"))


def _undo(client, flow, token, change_id):
    return client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/changes/{change_id}/undo",
                       headers=_auth(token))


def _message(message_id, **named) -> str:
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.message(message_id, **named)


def _alices_result(client, flow) -> str:
    """alice's play of the heights node, which made the saved output's table."""
    name = _play(client, flow.token, flow.pid, "heights")
    flow.sandbox["frames"][name] = _buildings(*SAVED)
    return name


def _bobs_result(client, flow, *, keyed=False) -> str:
    """bob's play of the heights node; *keyed*, one that used a key he saved,
    so he alone reads what it made."""
    from utk_curio.backend.app.execution import node_exec

    with pytest.MonkeyPatch.context() as patched:
        if keyed:
            patched.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
        name = _play(client, BOB_TOKEN, flow.pid, "heights")
    flow.sandbox["frames"][name] = _buildings(*BOBS)
    return name


def _saved(flow, name="art-saved") -> str:
    """The dataflow's saved output of the heights node."""
    _record_as_saved(flow.key, flow.pid, {"heights": name})
    flow.sandbox["frames"][name] = _buildings(*SAVED)
    return name


def test_where_top_and_values_select_key_values_of_the_last_results(client, flow, script):
    from utk_curio.backend.app.projects import output_reads

    mine = _alices_result(client, flow)

    body = _ask(client, flow, flow.token, script, {"nodeId": "chart", "where": {"column": "height_m", "op": ">",
                                                                               "value": 200}})

    card = _card(body)
    assert {key: card[key] for key in ("type", "kind", "tool", "nodeId", "view", "field", "count", "source",
                                       "status", "summary")} == {
        "type": "change", "kind": "selection", "tool": "view.select", "nodeId": "chart", "view": "*",
        "field": "building_id", "count": 21, "source": "last", "status": "applied",
        "summary": _message("view-select.summary", count="21", view="Building heights")}
    assert card["lines"] == [
        _message("view-select.picked-where", condition="height_m > 200", source=_message("view-select.source-last"),
                 field="building_id", values=_message("view-select.and-more", values="10, 11, 12", more="18")),
        _message("view-select.shown-all", name="Alice", count="21"),
        _message("view-select.tags-stay", name="Alice"),
    ]
    assert _said(script).startswith("[tool result] view.select: applied"), _said(script)
    entry = _held(flow)["*"]
    assert entry["field"] == "building_id" and entry["values"] == list(range(10, 31))
    assert (entry["agent"], entry["coord"], entry["attachmentId"], entry["changeId"]) == (
        "View Analyst", VA, flow.att, card["changeId"])
    assert entry["asker"] == {"account": str(flow.alice.id), "name": "Alice"} and entry["at"].endswith("Z")
    assert [entry["canvas"] for entry in body["changes"]] == [
        {"kind": "node-selection-applied", "nodeId": "chart", "view": "*", "changeId": card["changeId"]}]
    [match] = flow.sandbox["matches"]
    assert match == {"name": mine, "match": {"field": "building_id", "where": {"column": "height_m", "op": ">",
                                                                               "value": 200}},
                     "account": output_reads.reader_account(flow.alice, flow.pid)}

    _ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 3}})
    assert _held(flow)["*"]["values"] == [10, 11, 12]

    _ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [3, "4", 4]})
    # Each as the key column holds it, once.
    assert _held(flow)["*"]["values"] == [3, 4]


def test_a_selections_values_are_named_as_a_read_names_them(client, flow, script):
    """Without the asker's saved keys, in the answer, the card and the
    selection."""
    import pandas as pd

    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = "heights-key", "heights.example", "not-a-real-key-heights-0042"
    default_store().put(storage_key_for(flow.alice), name, host, value, "query:key")
    flow.sandbox["frames"][_alices_result(client, flow)] = pd.DataFrame(
        {"building_id": [f"https://{host}/b{n}?key={value}" for n in range(3)], "height_m": [250.0, 250.0, 90.0]})

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 1}}))

    first, tied = (f"https://{host}/b{n}?key=«redacted:{name}»" for n in range(2))
    assert _held(flow)["*"]["values"] == [first]
    assert first in card["lines"][0] and tied in card["lines"][1]
    assert value not in _said(script) + json.dumps([card, _held(flow)])


def test_a_top_whose_cut_falls_in_a_tie_says_so_and_names_the_values_left_out(client, flow, script):
    """alice's 21 tall buildings are all 250 m high, so the 3 tallest are 3
    of them, taken by their order in the data alone: the card, and what the
    model reads, say the cut falls in a tie, at which value, and which
    values of the key field it left out, how many in all, and the condition
    that takes the tie whole, ``>=`` for the largest and ``<=`` for the
    smallest. A cut between two values says nothing more."""
    _alices_result(client, flow)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 3}}))

    assert _held(flow)["*"]["values"] == [10, 11, 12]
    assert any("13, 14, 15" in line for line in card["lines"]), card["lines"]
    tied = _message("view-select.picked-top-tied", column="height_m", at="250.0", count="18", s="s",
                    field="building_id", values=_message("view-select.and-more", values="13, 14, 15", more="15"))
    tied = f"{tied} {_message('view-select.tied-where', column='height_m', op='>=', at='250.0')}"
    assert card["lines"][:2] == [
        _message("view-select.picked-top", n="3", order="largest", column="height_m",
                 source=_message("view-select.source-last"), field="building_id", values="10, 11, 12"),
        tied]
    assert tied in _said(script)

    # Her 9 low buildings are all 150 m high.
    card = _card(_ask(client, flow, flow.token, script,
                      {"nodeId": "chart", "top": {"column": "height_m", "n": 3, "order": "smallest"}}))
    assert _held(flow)["*"]["values"] == [1, 2, 3]
    tied = _message("view-select.picked-top-tied", column="height_m", at="150.0", count="6", s="s",
                    field="building_id", values=_message("view-select.and-more", values="4, 5, 6", more="3"))
    assert card["lines"][1] == f"{tied} {_message('view-select.tied-where', column='height_m', op='<=', at='150.0')}"

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 21}}))
    assert card["lines"][1] == _message("view-select.shown-all", name="Alice", count="21")


def test_a_tie_offers_its_where_only_when_that_takes_exactly_the_tie_and_a_selection_holds_it(client, flow, script):
    """The where on the tie's value is offered only when it takes the top
    and the tie whole and nothing more, as the read finds (its ``exact``),
    and a selection holds them together; else the line says the tie and why
    no where is offered. A tie past 10,000 values is counted as more than
    10,000, and a tie whose values are all too long for a selection says so
    in place of their names."""
    import pandas as pd

    name = _alices_result(client, flow)

    def tied_line(n, frame=None, answer=None) -> str:
        if frame is not None:
            flow.sandbox["frames"][name] = frame
        if answer is not None:
            flow.sandbox["answers"][name] = answer
        card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": n}}))
        return card["lines"][1]

    # The two tallest are infinitely high, which no where compares with.
    inf = json.dumps("inf")
    tied = _message("view-select.picked-top-tied", column="height_m", at=inf, count="1", s="", field="building_id",
                    values="2")
    assert tied_line(1, pd.DataFrame({"building_id": [1, 2, 3], "height_m": [float("inf"), float("inf"), 90.0]})) == (
        f"{tied} {_message('view-select.tied-no-where', column='height_m', at=inf)}")

    # 10,050 buildings as high: the tie past the 20 tallest is counted to more than 10,000.
    tied = _message("view-select.picked-top-tied", column="height_m", at="250.0", s="s", field="building_id",
                    count=_message("view-select.more-than", most="10,000"),
                    values=_message("view-select.and-many-more", values="21, 22, 23"))
    assert tied_line(20, pd.DataFrame({"building_id": list(range(1, 10_051)), "height_m": [250.0] * 10_050})) == (
        f"{tied} {_message('view-select.tied-too-many', most='10,000')}")
    assert _held(flow)["*"]["values"] == list(range(1, 21))

    # Each value past the cut is a text longer than a selection holds.
    tied = _message("view-select.picked-top-tied", column="height_m", at="250.0", count="2", s="s",
                    field="building_id", values=_message("view-select.tied-too-long", chars=256))
    assert tied_line(1, pd.DataFrame({"building_id": ["a", "b" * 300, "c" * 300], "height_m": [250.0] * 3})) == (
        f"{tied} {_message('view-select.tied-no-where', column='height_m', at='250.0')}")

    # A where that takes the tie exactly, past 10,000 with the top's own values.
    tied = _message("view-select.picked-top-tied", column="height_m", at="250.0", count="9,998", s="s",
                    field="building_id", values=_message("view-select.and-more", values="4, 5, 6", more="9,995"))
    assert tied_line(3, answer={"field": "building_id", "values": [1, 2, 3], "rows": 3,
                                "tie": {"at": 250.0, "count": 9_998, "values": [4, 5, 6], "exact": True}}) == (
        f"{tied} {_message('view-select.tied-too-many', most='10,000')}")


def test_an_editors_selection_lands_as_the_agents_change_named_after_him_and_his_undo_takes_it_off(
    client, flow, script,
):
    from utk_curio.backend.app.collaboration import history

    _saved(flow)

    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "where": {"column": "height_m",
                                                                                    "op": ">=", "value": 250}}))

    assert (card["source"], card["count"]) == ("saved", 21)
    assert card["lines"][1] == _message("view-select.shown-all", name="Bob", count="21")
    assert _held(flow)["*"]["asker"] == {"account": str(flow.bob.id), "name": "Bob"}
    newest = history.points(flow.key, flow.pid)[-1]
    assert (newest["kind"], newest["by"]) == ("agent", {"kind": "agent", "account": str(flow.bob.id), "agent": VA})
    versions = client.get(f"/api/projects/{flow.pid}/history", headers=_auth(BOB_TOKEN)).get_json()["versions"]
    assert versions[-1]["what"] == "View Analyst, asked by Bob"

    undone = _undo(client, flow, BOB_TOKEN, card["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    assert undone.get_json()["status"] == "undone"
    assert undone.get_json()["canvas"] == [
        {"kind": "node-selection-applied", "nodeId": "chart", "view": "*", "changeId": card["changeId"]}]
    assert _held(flow) == {}
    newest = history.points(flow.key, flow.pid)[-1]
    assert (newest["kind"], newest["what"], newest["by"]) == (
        "edit", "Undid View Analyst's change", {"kind": "person", "account": str(flow.bob.id), "name": "Bob"})


def test_an_undo_of_a_selection_that_replaced_another_puts_the_earlier_one_back(client, flow, script):
    _alices_result(client, flow)
    _saved(flow)
    first = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [1, 2]}))
    earlier = _held(flow)["*"]

    second = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 5}}))
    assert _held(flow)["*"]["values"] == [10, 11, 12, 13, 14]

    assert _undo(client, flow, BOB_TOKEN, second["changeId"]).status_code == 200
    assert _held(flow) == {"*": earlier} and earlier["changeId"] == first["changeId"]


def test_an_undo_is_refused_once_someone_changed_the_selection(client, flow, script):
    from utk_curio.backend.app.collaboration import dataflow_docs

    _alices_result(client, flow)
    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [1, 2]}))
    # A person's Clear takes the view's key off the doc.
    spec = dataflow_docs.live(flow.key, flow.pid)
    next(node for node in spec["dataflow"]["nodes"] if node["id"] == "chart")["metadata"].pop("sharedSelections")
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))

    refused = _undo(client, flow, flow.token, card["changeId"])

    assert refused.status_code == 409, refused.get_data(as_text=True)
    assert "changed this selection after; nothing was undone." in refused.get_json()["error"]
    assert _held(flow) == {}


@pytest.mark.parametrize("everyones", ["last", "saved"])
def test_a_result_an_editors_saved_key_made_gives_way_to_what_everyone_reads_saying_why(
    client, flow, script, everyones,
):
    """bob alone reads what his keyed run made: in its place his agent picks
    from the result before it, or, with none, from the saved output."""
    read = _alices_result(client, flow) if everyones == "last" else _saved(flow)
    bobs = _bobs_result(client, flow, keyed=True)

    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "where": {"column": "height_m", "op": ">",
                                                                                    "value": 200}}))

    assert (card["source"], card["count"]) == (everyones, 21)
    assert card["lines"][1:3] == [_message("view-select.why-private", name="Bob"),
                                  _message("view-select.shown-some", name="Bob", shown="17", count="21")]
    assert _held(flow)["*"]["values"] == list(range(10, 31))
    # Picked from what everyone reads, then counted in what he sees, each read
    # for the account whose run made it, or whose dataflow saved it.
    assert [(m["name"], m["account"], sorted(m["match"])) for m in flow.sandbox["matches"]] == [
        (read, str(flow.alice.id), ["field", "where"]), (bobs, str(flow.bob.id), ["field", "values"])]


def test_with_nothing_everyone_reads_to_give_way_to_nothing_changes_and_it_says_why(client, flow, script):
    _bobs_result(client, flow, keyed=True)

    said = _refused(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 3}}),
                    script)

    assert _message("view-select.private-no-saved", name="Bob", view="Building heights", owner="Alice") in said
    assert _held(flow) == {} and flow.sandbox["matches"] == []


def test_the_last_results_are_what_each_ones_agent_selects_from_whoever_ran_them(client, flow, script):
    """bob ran the node once the dataflow had a saved output: his agent and
    alice's both pick from what his run made, read for his account."""
    _saved(flow)
    his = _bobs_result(client, flow)

    for token, name in ((BOB_TOKEN, "Bob"), (flow.token, "Alice")):
        card = _card(_ask(client, flow, token, script, {"nodeId": "chart", "where": {"column": "height_m", "op": ">",
                                                                                    "value": 200}}))
        assert (card["source"], card["count"]) == ("last", 7)
        assert card["lines"][1] == _message("view-select.shown-all", name=name, count="7")
        assert _held(flow)["*"]["values"] == list(range(20, 27))
    assert [(match["name"], match["account"]) for match in flow.sandbox["matches"]] == [(his, str(flow.bob.id))] * 2


def test_values_the_data_does_not_hold_are_refused(client, flow, script):
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [1, 999, 998]}), script)

    assert _message("view-select.values-not-held", count="2", field="building_id",
                    source=_message("view-select.source-last"), missing="999, 998") in said
    assert _held(flow) == {}


def test_at_most_ten_thousand_values_and_no_more_than_an_entry_holds(client, flow, script):
    mine = _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": list(range(10_001))}),
                    script)
    assert _message("view-select.too-many", count="10,001", most="10,000") in said
    assert flow.sandbox["matches"] == []

    flow.sandbox["frames"][mine] = _buildings(range(1, 10_003), range(1, 10_002))
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "where": {"column": "height_m",
                                                                                        "op": ">", "value": 200}}),
                    script)
    assert _message("view-select.too-many", count="10,001", most="10,000") in said

    flow.sandbox["answers"][mine] = {"field": "building_id", "values": list(range(10_001)), "rows": 10_001}
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m", "n": 9}}),
                    script)
    assert _message("view-select.too-many", count="10,001", most="10,000") in said

    # Within the count, past what an entry holds: the lander's cap refuses it.
    flow.sandbox["answers"][mine] = {"field": "building_id", "values": [f"{i:0>250}" for i in range(3_000)],
                                     "rows": 3_000}
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "top": {"column": "height_m",
                                                                                      "n": 3_000}}), script)
    assert _message("view-select.entry-refused", most="10,000", kb=512) in said
    assert _held(flow) == {}


def test_a_view_that_selects_by_position_is_refused_with_the_fix(client, flow, script):
    from utk_curio.backend.app.collaboration import dataflow_docs

    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "position", "values": [1]}), script)
    assert _message("view-select.by-position", view="By position") in said

    spec = dataflow_docs.live(flow.key, flow.pid)
    brush = {"mark": "bar", "params": [{"name": "brush", "select": "interval"}]}
    next(node for node in spec["dataflow"]["nodes"] if node["id"] == "position")["content"] = json.dumps(brush)
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "position", "values": [1]}), script)
    assert _message("view-select.no-point-selection", view="By position") in said
    assert _held(flow, "position") == {} and flow.sandbox["matches"] == []


def test_a_columns_name_and_a_value_are_never_read_as_sql(client, flow, script):
    _alices_result(client, flow)
    column = 'x"; DROP TABLE t; --'

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "chart", "where": {"column": column,
                                                                                        "op": ">", "value": 3}}),
                    script)
    assert _message("view-select.no-column", column=column, source=_message("view-select.source-last")) in said

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "where": {"column": "name", "op": "=",
                                                                                     "value": "1 OR 1=1"}}))
    assert card["count"] == 1 and _held(flow)["*"]["values"] == [7]


def test_a_view_whose_data_only_the_browser_holds_takes_the_owners_values_uncounted(client, flow, script):
    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "parks", "values": ["p1", "p2"]}))

    assert (card["source"], card["count"], card["field"]) == ("unchecked", 2, "park_id")
    assert card["lines"][0] == _message("view-select.picked-unchecked", count="2", field="park_id",
                                        values='"p1", "p2"', view="Parks map")
    assert _held(flow, "parks")["*"]["values"] == ["p1", "p2"]
    assert _held(flow, "parks")["*"]["layer"] == "parks"

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "parks", "top": {"column": "area", "n": 3}}),
                    script)
    assert _message("view-select.browser-values-only", view="Parks map") in said

    said = _refused(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "parks", "values": ["p3"]}), script)
    assert _message("view-select.browser-not-owner", view="Parks map", owner="Alice") in said
    assert _held(flow, "parks")["*"]["values"] == ["p1", "p2"] and flow.sandbox["matches"] == []


def test_a_view_with_no_key_field_says_too_what_the_same_call_is_refused_for_next(client, flow, script):
    """Told only that the parks map names no ``selectFields``, alice's agent
    promised to select the large parks once it does. Her map loads its parks
    itself, so a condition is refused then as well, and bob's agent selects
    nothing there: each is told both. Her own values would land once the map
    names the field, so for them the first reason stands alone. A chart that
    selects by position, and a map of the buildings, say both until the
    heights node ran."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    parks = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "parks")
    parks["content"] = json.dumps({"data": PARKS["data"], "map": {"layerRefs": [{"dataRef": "parks"}]}})
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
    _a_map(flow, {"map": {"layerRefs": [{"dataRef": CHIP}]}})
    first = _message("view-select.no-select-fields", view="Parks map")
    for_her = _message("view-select.browser-values-only", view="Parks map")
    for_him = _message("view-select.browser-not-owner", view="Parks map", owner="Alice")
    large = {"nodeId": "parks", "where": {"column": "area", "op": ">", "value": 100}}

    def said_to(token, params) -> str:
        return _refused(_ask(client, flow, token, script, params), script)

    for token, params, too in ((flow.token, large, for_her), (BOB_TOKEN, large, for_him),
                               (BOB_TOKEN, {"nodeId": "parks", "values": ["p1"]}, for_him)):
        said = said_to(token, params)
        assert first in said and too in said, said
    said = said_to(flow.token, {"nodeId": "parks", "values": ["p1"]})
    assert first in said and for_her not in said and for_him not in said, said

    unrun = {"position": (_message("view-select.by-position", view="By position"), "By position"),
             "map": (_message("view-select.no-select-fields", view="Buildings map"), "Buildings map")}
    for node_id, (first, name) in unrun.items():
        said = said_to(flow.token, {"nodeId": node_id, "values": [3]})
        assert first in said and _message("view-select.no-data", view=name) in said, said
    _alices_result(client, flow)
    for node_id, (first, name) in unrun.items():
        said = said_to(flow.token, {"nodeId": node_id, "values": [3]})
        assert first in said and _message("view-select.no-data", view=name) not in said, said
    assert flow.sandbox["matches"] == [] and _held(flow, "parks") == _held(flow, "map") == {}


def test_node_read_and_dataflow_read_tell_a_selection_by_its_count_never_its_values(app, client, flow, script):
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.collaboration import shared_selections

    _alices_result(client, flow)
    _ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [2, 29, 28]})

    with app.test_request_context(headers={"Authorization": f"Bearer {flow.token}"}):
        reads = [tools.execute_read_tool(tool, user_key=flow.key, project_id=flow.pid, target=None, params=params)
                 for tool, params in (("node.read", {"nodeId": "chart"}), ("dataflow.read", {}),
                                      ("dataflow.read", {"include": ["content"]}))]

    outlined = [{"view": "*", "field": "building_id", "count": 3, "agent": "View Analyst", "askedBy": "Alice"}]
    read = []
    for status, text in reads:
        assert status == "ok", text
        assert "sharedSelections" not in text and "[2, 29, 28]" not in text, text
        read.append(json.loads(text))
        keys, lists = _keys_and_lists(read[-1])
        assert shared_selections.KEY not in keys, text
        # No list holds the three values, in any order, as numbers or as text.
        assert not [held for held in lists
                    if {"2", "28", "29"} <= {str(v) for v in held if isinstance(v, (int, str))}], text
    node, graph, whole = read
    assert node["agentSelections"] == outlined
    assert next(row for row in graph["nodes"] if row["id"] == "chart")["agentSelections"] == outlined
    assert next(n for n in whole["dataflow"]["nodes"] if n["id"] == "chart")["agentSelections"] == outlined


def test_a_model_that_takes_no_pictures_sees_the_chart_as_node_read_gives_it(app, client, flow, script,
                                                                             monkeypatch):
    """The View Analyst looks at the chart on a model that takes no pictures:
    the call's result holds the chart's node as node.read gives it, its
    selection told by its count, never its values."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities
    from utk_curio.backend.app.collaboration import shared_selections

    _alices_result(client, flow)
    _ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [2, 29, 28]})
    no_pictures = chat_capabilities.PictureCapability(False, chat_capabilities.SOURCE_TRIAL)
    monkeypatch.setattr(chat_capabilities, "picture_capability", lambda config, user_key: no_pictures)
    call = {"toolRequest": {"tool": "view.picture", "params": {"nodeId": "chart"}}}
    script.calls.clear()
    script.replies[:] = ["```curio.v1\n" + json.dumps(call) + "\n```", "From its spec, a bar chart of heights."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": "What does the chart look like?"}, headers=_auth(flow.token))
    assert ran.status_code == 200, ran.get_data(as_text=True)

    _config, messages = script.calls[-1]
    [said] = [m["content"] for m in messages if m.get("role") == "user"
              and (m.get("content") or "").startswith("[tool result] view.picture:")]
    assert said.startswith("[tool result] view.picture: ok"), said
    with app.test_request_context(headers={"Authorization": f"Bearer {flow.token}"}):
        status, text = tools.execute_read_tool("node.read", user_key=flow.key, project_id=flow.pid, target=None,
                                               params={"nodeId": "chart"})
    assert status == "ok", text
    assert _message("view-picture.text-instead", node=text) in said, said
    node = json.loads(text)
    keys, lists = _keys_and_lists(node)
    assert shared_selections.KEY not in keys and "sharedSelections" not in said, said
    assert not [held for held in lists
                if {"2", "28", "29"} <= {str(v) for v in held if isinstance(v, (int, str))}], said
    assert node["agentSelections"] == [
        {"view": "*", "field": "building_id", "count": 3, "agent": "View Analyst", "askedBy": "Alice"}]


def _keys_and_lists(value) -> tuple:
    """Every key of a dict and every list *value* holds, at any depth."""
    keys, lists, left = set(), [], [value]
    while left:
        item = left.pop()
        if isinstance(item, dict):
            keys.update(item)
            left.extend(item.values())
        elif isinstance(item, list):
            lists.append(item)
            left.extend(item)
    return keys, lists


def test_the_agent_names_the_view_while_it_selects_and_takes_no_lock(client, flow, script, monkeypatch):
    """While the selection lands, the View Analyst's state in the room names
    the chart, writing a selection, from just before the write to a second
    after while a tab is bound, so every tab shows its chip on the view; it
    takes no lock, as a click takes none. The change's event says the same,
    for a tab no doc binds."""
    from utk_curio.backend.app.collaboration import agent_peers, dataflow_docs, room_state, shared_selections

    _alices_result(client, flow)
    timeline: list = []
    real_state, real_lock, real_write = dataflow_docs.set_agent_state, room_state.try_lock, dataflow_docs.write

    def set_agent_state(project_id, client_id, fields, *, joining=False):
        if project_id == flow.pid and "editing" in fields and not joining:
            timeline.append(("state", fields.get("editing"), fields.get("writes")))
        return real_state(project_id, client_id, fields, joining=joining)

    def try_lock(room, node_id, user_info):
        if str(user_info.get("participant_id") or "").startswith("agent-"):
            timeline.append(("lock", node_id))
        return real_lock(room, node_id, user_info)

    def write(user_key, project_id, spec, actor, **kwargs):
        chart = next((n for n in spec["dataflow"]["nodes"] if n.get("id") == "chart"), {})
        if project_id == flow.pid and shared_selections.entries(chart.get("metadata")):
            timeline.append(("write",))
        return real_write(user_key, project_id, spec, actor, **kwargs)

    monkeypatch.setattr(dataflow_docs, "set_agent_state", set_agent_state)
    monkeypatch.setattr(room_state, "try_lock", try_lock)
    monkeypatch.setattr(dataflow_docs, "write", write)
    # A tab is bound to the dataflow's doc: the second after the write is kept.
    monkeypatch.setattr(dataflow_docs, "has_tabs", lambda project_id: True)
    monkeypatch.setattr(agent_peers, "_sleep", lambda seconds: timeline.append(("kept", seconds)))

    body = _ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [2, 29, 28]})

    assert _card(body)["status"] == "applied", body["content"]
    named = timeline.index(("state", "chart", agent_peers.SELECTION))
    wrote = timeline.index(("write",))
    kept = timeline.index(("kept", agent_peers.KEEP_AFTER_WRITE_S))
    cleared = timeline.index(("state", None, None), named)
    assert named < wrote < kept < cleared, timeline
    assert [entry for entry in timeline if entry[0] == "lock"] == [], timeline
    assert room_state.snapshot(room_state.room_for(flow.pid))["locks"] == {}
    [landed] = body["changes"]
    writing = landed["writing"]
    assert (writing["editing"], writing["writes"]) == ("chart", agent_peers.SELECTION), landed
    assert writing["user"]["name"] == "View Analyst" and writing["user"]["user_id"] is None, writing
    assert writing["user"]["agent"]["askedBy"] == {"account": str(flow.alice.id), "name": "Alice"}, writing


def test_clear_takes_the_agents_selection_off_and_its_undo_puts_it_back(client, flow, script):
    _alices_result(client, flow)
    _ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [1, 2]})
    selected = _held(flow)["*"]

    card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "clear": True}))

    assert (card["count"], card["source"], card["field"]) == (0, None, "building_id")
    assert _held(flow) == {}
    said = _refused(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "clear": True}), script)
    assert _message("view-select.nothing-to-clear", view="Building heights") in said

    assert _undo(client, flow, BOB_TOKEN, card["changeId"]).status_code == 200
    assert _held(flow) == {"*": selected}


def test_with_a_tab_of_the_askers_open_no_line_says_the_tags_stay(client, flow, script):
    from utk_curio.backend.app.collaboration import room_state

    _alices_result(client, flow)
    room_state.add_user(room_state.room_for(flow.pid), "alices-tab",
                        {"user_id": flow.alice.id, "participant_id": "p-alice", "role": "owner"})
    try:
        card = _card(_ask(client, flow, flow.token, script, {"nodeId": "chart", "values": [1]}))
    finally:
        room_state.remove_user(room_state.room_for(flow.pid), "alices-tab")

    assert _message("view-select.tags-stay", name="Alice") not in card["lines"]


def test_a_tab_of_the_askers_that_only_watches_writes_no_tags_so_the_line_says_they_stay(client, flow, script):
    """Only a tab that edits the dataflow writes a view's tags: a tab of
    bob's account that only watches it, as each of his tabs does once alice
    takes his editing away, writes none, so the card still says his
    selection tags stay as they are."""
    from utk_curio.backend.app.collaboration import room_state

    _saved(flow)
    room_state.add_user(room_state.room_for(flow.pid), "bobs-tab",
                        {"user_id": flow.bob.id, "participant_id": "p-bob", "role": "watcher"})
    try:
        card = _card(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "chart", "where": {"column": "height_m",
                                                                                        "op": ">=", "value": 250}}))
    finally:
        room_state.remove_user(room_state.room_for(flow.pid), "bobs-tab")

    assert card["lines"][-1] == _message("view-select.tags-stay", name="Bob"), card["lines"]


@pytest.mark.parametrize("params, message_id, named", [
    ({"nodeId": "chart"}, "view-select.one-way", {}),
    ({"nodeId": "chart", "values": [1], "clear": True}, "view-select.one-way", {}),
    ({"nodeId": "chart", "values": [True]}, "view-select.values-invalid", {"chars": 256}),
    ({"nodeId": "chart", "where": {"column": "height_m", "op": "like", "value": 1}}, "view-select.where-invalid",
     {"most": "10,000"}),
    ({"nodeId": "chart", "top": {"column": "height_m", "n": 0}}, "view-select.top-invalid", {"most": "10,000"}),
    ({"nodeId": "heights", "values": [1]}, "view-select.not-a-view", {"node": "Heights"}),
])
def test_a_call_the_model_can_fix_is_refused_with_what_to_give_and_changes_nothing(
    client, flow, script, params, message_id, named,
):
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, params), script)

    assert _message(message_id, **named) in said
    assert _held(flow) == {}


def test_the_view_analyst_which_checks_no_network_selects_none_of_its_problems(client, flow, script):
    """``problems`` are what network.check finds, which it does not hold: it is
    told which agent to name, and nothing is read."""
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "parks", "problems": {"kinds": ["end"]}}), script)

    assert _message("view-select.no-check") in said and "Network Fixer" in said
    assert _held(flow, "parks") == {} and flow.sandbox["networks"] == []


# ── a layer of a map ─────────────────────────────────────────────────────────

EDITOR = "curio.builtin/edit-features"
#: A layer written as a chip of its input, which holds one layer of buildings.
CHIP = "[!! input_0:buildings !!]"
#: The building alice draws in the Map Editor, the tallest of all.
DRAWN = {"op": "add", "id": 31, "values": {"height_m": 300.0}, "crs": "EPSG:4326",
         "geometry": {"type": "Polygon", "coordinates": [[[-87.7, 41.9], [-87.7, 41.901], [-87.699, 41.901],
                                                          [-87.7, 41.9]]]}}
#: A layer alice makes there, which no run made yet.
TREES = {"name": "trees", "geometry": "Point", "properties": []}


def _on_the_map(ids, tall) -> "object":
    """:func:`_buildings`, each with its shape, as a map draws them."""
    import geopandas as gpd
    from shapely.geometry import box

    table = _buildings(ids, tall)
    shapes = [box(-87.63 + i / 1e4, 41.88, -87.62995 + i / 1e4, 41.8801) for i in table["building_id"]]
    return gpd.GeoDataFrame(table, geometry=shapes, crs="EPSG:4326")


def _a_layer(ref) -> dict:
    """The document of a map of one layer, *ref*, selected in by ``building_id``."""
    return {"map": {"layerRefs": [{"dataRef": ref, "selectFields": ["building_id"]}]}}


def _joins(flow, node_id, node_type, title, content, *, fed_by=()) -> None:
    """The node *node_id* joins alice's dataflow, fed by *fed_by*, one node or
    several, each on a circle of its own."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"].append({"id": node_id, "type": node_type, "title": title, "content": content})
    for circle, source in enumerate([fed_by] if isinstance(fed_by, str) else fed_by):
        spec["dataflow"]["edges"].append({"id": f"{source}-{node_id}", "source": source, "target": node_id,
                                          "targetHandle": f"in_{circle}" if circle else "in"})
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def _a_map(flow, document, *, fed_by="heights") -> None:
    _joins(flow, "map", AUTARK, "Buildings map", json.dumps(document), fed_by=fed_by)


def _an_edited_map(flow, code, ref=CHIP) -> None:
    """A map of the heights node's buildings below a Map Editor of *code*."""
    _joins(flow, "edits", EDITOR, "My edits", code, fed_by="heights")
    _a_map(flow, _a_layer(ref), fed_by="edits")


def _saved_on_the_map(flow, node_id, name, table) -> str:
    """The dataflow's saved output *name* of the node *node_id*, *table*,
    recorded with its kind, as a save records it."""
    from utk_curio.backend.app.projects import storage

    _record_as_saved(flow.key, flow.pid, {node_id: name})
    storage.record_outputs(flow.key, flow.pid, [{"node_id": node_id, "filename": name, "data_type": "geodataframe"}])
    flow.sandbox["frames"][name] = table
    return name


def _landed(body, script) -> dict:
    """The card of a selection that landed."""
    said = _said(script)
    assert said.startswith("[tool result] view.select: applied"), said
    return _card(body)


@pytest.mark.parametrize("document, layer", [
    (_a_layer("[!! input_0:input_0 !!]"), "input_0"),
    (_a_layer(CHIP), "input_0"),
    ({"plot": {"dataRef": CHIP, "selectFields": ["building_id"]}}, None),
], ids=["a-map-of-the-inputs-chip", "a-map-of-a-layers-chip", "a-plot"])
def test_a_view_of_a_chip_is_selected_in_by_the_table_a_tab_reads_it_by(client, flow, script, document, layer):
    """A tab replaces a chip before it draws, by its input's name while that
    input is one table, whatever layer the chip names. The selection is
    checked against alice's result, takes a condition, and in a map is
    kept under that table: under any other name no tab would light it."""
    mine = _alices_result(client, flow)
    flow.sandbox["frames"][mine] = _on_the_map(*SAVED)
    _a_map(flow, document)

    card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3, "4"]}), script)

    assert (card["source"], card["count"], card["field"]) == ("last", 2, "building_id")
    entry = _held(flow, "map")["*"]
    assert (entry.get("layer"), entry["values"]) == (layer, [3, 4])

    tall = {"nodeId": "map", "where": {"column": "height_m", "op": ">", "value": 200}}
    card = _landed(_ask(client, flow, flow.token, script, tall), script)
    assert (card["count"], card["lines"][-2]) == (21, _message("view-select.shown-all", name="Alice", count="21"))
    entry = _held(flow, "map")["*"]
    assert (entry.get("layer"), entry["values"]) == (layer, list(range(10, 31)))
    assert [match["name"] for match in flow.sandbox["matches"]] == [mine, mine]


def test_a_map_of_a_chip_that_nothing_has_reached_takes_no_selection(client, flow, script):
    _a_map(flow, _a_layer(CHIP))

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3]}), script)

    assert _message("view-select.no-data", view="Buildings map") in said
    assert _held(flow, "map") == {} and flow.sandbox["matches"] == []


def test_a_chip_of_an_input_of_several_layers_is_kept_under_the_layers_own_name(client, flow, script):
    """A tab reads each layer of an input that holds several by its own name.
    The server holds no rows by it, so alice's values land there unchecked."""
    flow.sandbox["dataType"] = "list"
    _alices_result(client, flow)
    _a_map(flow, _a_layer(CHIP))

    card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3]}), script)

    assert card["source"] == "unchecked"
    entry = _held(flow, "map")["*"]
    assert (entry["layer"], entry["values"]) == ("buildings", [3])
    assert flow.sandbox["matches"] == flow.sandbox["networks"] == []


def _two_chips(titles=("All buildings", "Towers")) -> dict:
    """The document of a map of two layers of one input, each its own chip."""
    return {"map": {"layerRefs": [
        {"dataRef": f"[!! input_0:{name} !!]", "title": title, "selectFields": ["building_id"]}
        for name, title in zip(("buildings", "towers"), titles)]}}


@pytest.mark.parametrize("titles, offered", [
    (("All buildings", "Towers"), "'All buildings', 'Towers'"),
    (("Loop", "Loop"), "'input_0:buildings', 'input_0:towers'"),
], ids=["titles-of-their-own", "one-title-of-two"])
def test_a_name_that_fits_two_layers_selects_in_neither(client, flow, script, titles, offered):
    """The input's name is that of both chips, so a selection by it would land
    in whichever comes first. It is refused with a name for each, and by that
    name alice's selection lands in that layer alone."""
    flow.sandbox["dataType"] = "list"
    _alices_result(client, flow)
    _a_map(flow, _two_chips(titles))

    for layer in ({}, {"layer": "input_0"}):
        said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3], **layer}), script)
        assert _message("view-select.which-layer", view="Buildings map", layers=offered) in said
    assert _held(flow, "map") == {}

    for name, layer in ((offered.split("'")[3], "towers"), ("buildings", "buildings"), ("input_0:towers", "towers")):
        _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "layer": name, "values": [3]}), script)
        assert _held(flow, "map")["*"]["layer"] == layer


def test_a_layer_that_names_no_select_fields_takes_no_selection(client, flow, script):
    _alices_result(client, flow)
    _a_map(flow, {"map": {"layerRefs": [{"dataRef": CHIP}]}})

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3]}), script)

    assert _message("view-select.no-select-fields", view="Buildings map") in said
    assert _held(flow, "map") == {} and flow.sandbox["matches"] == []


@pytest.mark.parametrize("ref, new_layers", [("input_0", ()), (CHIP, ()), (CHIP, (TREES,))],
                         ids=["by-its-table", "by-its-chip", "by-its-chip-beside-a-new-layer"])
def test_a_map_below_a_map_editor_is_selected_in_as_it_draws_before_any_run(client, flow, script, ref, new_layers):
    """alice drew building 31 in the Map Editor, and may have made a layer of
    trees there, and ran nothing since, so the Map Editor's saved output lacks
    it while her map shows it. Its value, a condition and the tallest one all
    find it, on the Map Editor's own input with the edits its code holds, and
    a value or a column that is not there is refused as in any view."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.tests.test_agents._map_networks import editor_code

    mine = _alices_result(client, flow)
    flow.sandbox["frames"][mine] = _on_the_map(*SAVED)
    _an_edited_map(flow, editor_code(DRAWN, key="building_id", new_layers=new_layers), ref)
    _saved_on_the_map(flow, "edits", "art-before-the-edit", _on_the_map(*SAVED))

    card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [31, 3]}), script)

    assert (card["source"], card["count"]) == ("last", 2)
    assert card["lines"][1] == _message("view-select.shown-all", name="Alice", count="2")
    entry = _held(flow, "map")["*"]
    assert (entry["layer"], entry["values"]) == ("input_0", [31, 3])

    _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "top": {"column": "height_m", "n": 1}}), script)
    assert _held(flow, "map")["*"]["values"] == [31]
    tall = {"column": "height_m", "op": ">", "value": 200}
    _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "where": tall}), script)
    assert _held(flow, "map")["*"]["values"] == list(range(10, 32))

    last = _message("view-select.source-last")
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [31, 99]}), script)
    assert _message("view-select.values-not-held", count="1", field="building_id", source=last, missing="99") in said
    floors = {"column": "floors", "op": ">", "value": 2}
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "map", "where": floors}), script)
    assert _message("view-select.no-column", column="floors", source=last) in said

    assert flow.sandbox["matches"] == [], "the map's stored rows were read"
    assert flow.sandbox["networks"][0] == {"name": mine, "match": {"field": "building_id", "values": [31, 3]},
                                           "account": output_reads.reader_account(flow.alice, flow.pid)}
    assert {asked["name"] for asked in flow.sandbox["networks"]} == {mine}


def test_a_map_below_a_data_pool_is_selected_in_by_the_layers_it_draws(client, flow, script):
    """The table with no rows that the pool gathers first keeps its number, so
    the map calls the two after it ``input_1`` and ``input_2``. By either name,
    values and a condition find that layer's own buildings, those every tab then
    lights there."""
    tables = {"none": _on_the_map([], []), "heights": _on_the_map(range(1, 11), [3]), "towers": _on_the_map(range(101, 111), [105])}
    flow.sandbox["dataType"] = "geodataframe"
    for node_id in ("none", "towers"):
        _joins(flow, node_id, CODE, node_id.title(), _content(node_id))
    _joins(flow, "pool", "curio.builtin/data-pool", "All buildings", "", fed_by=tables)
    layers = [{"dataRef": f"input_{number}", "selectFields": ["building_id"]} for number in (1, 2)]
    _a_map(flow, {"map": {"layerRefs": layers}}, fed_by="pool")
    made = {node_id: _play(client, flow.token, flow.pid, node_id) for node_id in tables}
    flow.sandbox["frames"].update({made[node_id]: table for node_id, table in tables.items()})

    for layer, node_id, values, tallest in (("input_1", "heights", [4, 2], 3), ("input_2", "towers", [104, 102], 105)):
        for way, picked in (({"values": values}, values), ({"top": {"column": "height_m", "n": 1}}, [tallest])):
            card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "layer": layer, **way}), script)
            entry = _held(flow, "map")["*"]
            assert (card["source"], entry["layer"], entry["values"]) == ("last", layer, picked)
            # Each input is one table, so the layer's number says whose stored rows are read, and no other's are.
            assert {match["name"] for match in flow.sandbox["matches"]} == {made[node_id]}
            flow.sandbox["matches"].clear()


@pytest.mark.parametrize("code, reached", [
    ("return curio_edit_features(input_0, drawn_here())\n", True),
    ("return curio_edit_features(input_0, [{'op': 'set', 'ids': [1], 'column': 'geometry', 'value': 1}], "
     "key='building_id')\n", True),
    ("return curio_edit_features(input_0, [], key='building_id')\n", False),
], ids=["code-that-does-not-read", "edits-that-do-not-apply", "no-input-on-the-server"])
def test_edits_that_cannot_be_read_leave_the_map_its_stored_rows(client, flow, script, code, reached):
    """Where what the map draws now cannot be told, a selection in it is
    checked against what it last ran with, the Map Editor's saved output."""
    if reached:
        flow.sandbox["frames"][_alices_result(client, flow)] = _on_the_map(*SAVED)
    _an_edited_map(flow, code)
    _saved_on_the_map(flow, "edits", "art-edits", _on_the_map(*SAVED))

    card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "values": [3]}), script)

    assert (card["source"], card["count"]) == ("saved", 1)
    entry = _held(flow, "map")["*"]
    assert (entry["layer"], entry["values"]) == ("input_0", [3])
    assert [match["name"] for match in flow.sandbox["matches"]] == ["art-edits"]


def test_a_layer_past_what_a_check_of_a_network_takes_is_still_selected_in(client, flow, script):
    """A check of a network of lines takes 10,000 at most. A selection has no
    such bound: alice's edited map draws 12,000 buildings."""
    from utk_curio.backend.tests.test_agents._map_networks import editor_code

    mine = _alices_result(client, flow)
    flow.sandbox["frames"][mine] = _on_the_map(range(1, 12_001), range(11_990, 12_001))
    _an_edited_map(flow, editor_code({"op": "remove", "ids": [11_995]}, key="building_id"))

    tall = {"column": "height_m", "op": ">", "value": 200}
    card = _landed(_ask(client, flow, flow.token, script, {"nodeId": "map", "where": tall}), script)

    assert (card["source"], card["count"]) == ("last", 10)
    assert _held(flow, "map")["*"]["values"] == [n for n in range(11_990, 12_001) if n != 11_995]
    assert flow.sandbox["matches"] == [] and [asked["name"] for asked in flow.sandbox["networks"]] == [mine]


def test_an_editor_whose_key_made_an_edited_maps_rows_selects_from_the_saved_ones_with_the_same_edits(
    client, flow, script,
):
    """A key bob saved made what his map draws, so nobody else reads a value
    of it. With no saved output his agent selects nothing in the map and says
    why; with one, it picks from that output with the edits, and says how
    much of it bob's map holds: his buildings end at 26, but for the one
    alice drew."""
    from utk_curio.backend.tests.test_agents._map_networks import editor_code

    _an_edited_map(flow, editor_code(DRAWN, key="building_id"))
    his = _bobs_result(client, flow, keyed=True)
    flow.sandbox["frames"][his] = _on_the_map(*BOBS)

    said = _refused(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "map", "values": [30, 31]}), script)
    assert _message("view-select.private-no-saved", name="Bob", view="Buildings map", owner="Alice") in said
    assert flow.sandbox["networks"] == [] and _held(flow, "map") == {}

    saved = _saved_on_the_map(flow, "heights", "art-saved", _on_the_map(*SAVED))
    card = _landed(_ask(client, flow, BOB_TOKEN, script, {"nodeId": "map", "values": [30, 31]}), script)
    assert (card["source"], card["count"]) == ("saved", 2)
    assert card["lines"][1:3] == [_message("view-select.why-private", name="Bob"),
                                  _message("view-select.shown-some", name="Bob", shown="1", count="2")]
    assert _held(flow, "map")["*"]["values"] == [30, 31]
    assert [asked["name"] for asked in flow.sandbox["networks"]] == [saved, his]


# ── a view of another grammar ────────────────────────────────────────────────

#: A package's ring chart: it draws with a grammar of its own, by a behavior
#: of its own, so only a browser draws it, and its document names the fields
#: its selections are keyed by where its template's view says.
RINGS = "acme.rings"
RING_FIELDS = ["/rings/*/selectFields"]


def _ring_chart(flow, view, document) -> None:
    """alice's store holds the ring chart's package, its template declaring
    *view* unless it is None, and a ring chart of *document* joins her
    dataflow, fed by the heights node."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.tests.test_packages.test_available_templates import _write_package

    template = {
        "id": "ring-chart", "label": "Ring Chart", "category": "vis_grammar", "engine": "javascript",
        "editor": "grammar", "grammarId": "ring-grammar", "behavior": "ring-chart",
        "description": "Draws a ring for each row.",
        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
        "outputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
        **({"view": view} if view is not None else {}),
    }
    _write_package(flow.key, RINGS, 1, [template])
    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"].append({"id": "rings", "type": f"{RINGS}/ring-chart", "title": "Rings",
                                      "content": json.dumps(document)})
    spec["dataflow"]["edges"].append({"id": "heights-rings", "source": "heights", "target": "rings",
                                      "targetHandle": "in"})
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def test_a_view_of_another_grammar_selects_by_the_key_field_its_template_declares(client, flow, script):
    """The ring chart's document names ``building_id`` where its template's
    ``keyFields`` points. Only a browser draws the chart, and its rows are
    what reaches its input, the last result of the heights node: where
    and values land on ``building_id``, read and checked on those rows. A
    key field those rows lack is refused as any column's name is."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    _ring_chart(flow, {"keyFields": RING_FIELDS}, {"rings": [{"selectFields": ["building_id", "name"]}]})
    mine = _alices_result(client, flow)

    card = _card(_ask(client, flow, flow.token, script, {"nodeId": "rings", "where": {"column": "height_m", "op": ">",
                                                                                      "value": 200}}))

    assert {key: card[key] for key in ("nodeId", "view", "field", "count", "source", "summary")} == {
        "nodeId": "rings", "view": "*", "field": "building_id", "count": 21, "source": "last",
        "summary": _message("view-select.summary", count="21", view="Rings")}
    entry = _held(flow, "rings")["*"]
    assert entry["field"] == "building_id" and entry["values"] == list(range(10, 31)) and "layer" not in entry
    [match] = flow.sandbox["matches"]
    assert (match["name"], match["match"]["field"]) == (mine, "building_id")

    _ask(client, flow, flow.token, script, {"nodeId": "rings", "values": [3, "4"]})
    assert _held(flow, "rings")["*"]["values"] == [3, 4]
    last = _message("view-select.source-last")
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "rings", "values": [3, 999]}), script)
    assert _message("view-select.values-not-held", count="1", field="building_id", source=last,
                    missing="999") in said
    assert _held(flow, "rings")["*"]["values"] == [3, 4]

    spec = dataflow_docs.live(flow.key, flow.pid)
    ring = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "rings")
    ring["content"] = json.dumps({"rings": [{"selectFields": ["ring_id"]}]})
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "rings", "where": {"column": "height_m",
                                                                                        "op": ">", "value": 200}}),
                    script)
    assert _message("view-select.no-key-column", view="Rings", field="ring_id", source=last) in said
    assert _held(flow, "rings")["*"]["values"] == [3, 4]


@pytest.mark.parametrize("view, document, message_id, named", [
    (None, {"rings": [{"selectFields": ["building_id"]}]}, "view-select.not-a-view", {"node": "Rings"}),
    ({}, {"rings": [{"selectFields": ["building_id"]}]}, "view-select.no-key-fields", {"view": "Rings"}),
    ({"keyFields": []}, {"rings": [{"selectFields": ["building_id"]}]}, "view-select.no-key-fields",
     {"view": "Rings"}),
    ({"keyFields": RING_FIELDS}, {"rings": [{"selectFields": []}, {"title": "Tall"}, {"selectFields": "id"}]},
     "view-select.no-declared-field", {"view": "Rings", "paths": RING_FIELDS[0]}),
])
def test_a_view_of_another_grammar_with_no_declared_key_field_takes_no_selection(
    client, flow, script, view, document, message_id, named,
):
    """Without the declaration the ring chart is no view; with one that
    names no key fields it takes no selection; with no field at the paths it
    names, it says where the field goes. Nothing is read or changes."""
    _ring_chart(flow, view, document)
    _alices_result(client, flow)

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "rings", "values": [3]}), script)

    assert _message(message_id, **named) in said
    assert _held(flow, "rings") == {} and flow.sandbox["matches"] == []


# ── the views skills a view tool hands ───────────────────────────────────────

def _call(tool: str, params: dict) -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"


def _results(script, tool: str) -> list:
    """What *tool* answered the model in the turn, in order."""
    _config, messages = script.calls[-1]
    return [m["content"] for m in messages if m.get("role") == "user"
            and (m.get("content") or "").startswith(f"[tool result] {tool}:")]


def _last_execution(client, flow) -> dict:
    """What the conversation's last turn recorded of its run."""
    got = client.get(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/session", headers=_auth(flow.token))
    assert got.status_code == 200, got.get_data(as_text=True)
    return got.get_json()["turns"][-1]["execution"]


def test_a_view_tools_first_result_on_a_view_hands_the_canvas_chat_its_skills(client, flow, script):
    """The View Analyst on the canvas holds none of a node's skills. Its
    first view.select on the parks map, though refused, comes with the map's
    skills, ``autark-views`` among them, as skill.read loads them, since they
    say how the map names its selections, and its turn records them as
    loaded; its next turn holds them from its start, so its selection there
    comes with none. node.output.read hands them too: a read of the heights
    node, which draws no view, comes with none, and its first read of the
    chart with the chart's skills it does not hold yet."""
    _alices_result(client, flow)
    on_the_map = ["widgets", "selection-chips", "autark", "autark-views"]
    handed = _message("skills.handed-with-a-view", node_id=repr("parks"), names=", ".join(on_the_map))

    said = _refused(_ask(client, flow, flow.token, script, {"nodeId": "parks", "top": {"column": "area", "n": 3}}),
                    script)
    assert _message("view-select.browser-values-only", view="Parks map") in said
    assert handed in said
    assert [said.count(f'<skill_content name="{name}">') for name in on_the_map] == [1, 1, 1, 1]
    assert '<skill_content name="vega-lite-views">' not in said
    assert _last_execution(client, flow)["skillsLoaded"] == on_the_map

    _card(_ask(client, flow, flow.token, script, {"nodeId": "parks", "values": ["p1"]}))
    assert "<skill_content" not in _said(script) and handed not in _said(script)
    execution = _last_execution(client, flow)
    assert execution["pins"]["skills"]["kept"] == on_the_map and "skillsLoaded" not in execution

    script.calls.clear()
    script.replies[:] = [_call("node.output.read", {"nodeId": "heights"}),
                         _call("node.output.read", {"nodeId": "chart"}), "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": "What do the heights and the chart hold?"}, headers=_auth(flow.token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    of_heights, of_chart = _results(script, "node.output.read")
    assert of_heights.startswith("[tool result] node.output.read: ok") and "<skill_content" not in of_heights
    on_the_chart = ["vega-lite-starter", "vega-lite-maps", "vega-lite-views"]
    assert _message("skills.handed-with-a-view", node_id=repr("chart"), names=", ".join(on_the_chart)) in of_chart
    assert [of_chart.count(f'<skill_content name="{name}">') for name in on_the_chart] == [1, 1, 1]
    assert '<skill_content name="autark-views">' not in of_chart
    assert _last_execution(client, flow)["skillsLoaded"] == on_the_chart

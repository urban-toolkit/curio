"""``dashboard.write``: the View Analyst pins, unpins, places and sizes the dashboard's tiles.

alice owns the dataflow and bob is an editor she invited; both drive its View
Analyst. bob's pin lands at once, for everyone in the dataflow, as the agent's
change asked by him: a point of the history named "View Analyst, asked by
Bob", which his Undo takes back. Only alice places and sizes tiles: bob's call
that places one is refused whole, naming her, whatever his message says, and
changes nothing, while hers lands. The agent holds the nodes it pins, its
lock and its state saying it pins them. A node whose spec loads its own data
is never pinned. A call the model can fix is refused with what to give, and an
Undo is refused once someone changed the tile.

New names are imported inside each test, so the module imports on a checkout
without them and each test fails on its own.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account, _Script

VA = "agent.curio.view-analyst@1"
CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
BOB_TOKEN = "bob-token-for-dashboard-writes"
#: A tile's place and size as alice saved them, which the parks' chart holds.
PARKS_PLACE = {"dashboardX": 10, "dashboardY": 20, "dashboardWidth": 300, "dashboardHeight": 200}


def _nodes() -> list:
    return [
        {"id": "heights", "type": CODE, "content": "return input_0"},
        {"id": "chart", "type": CHART, "content": "{}", "title": "Building heights"},
        {"id": "parks", "type": CHART, "content": "{}", "title": "Parks", "dashboardPinned": True, **PARKS_PLACE},
        {"id": "map", "type": AUTARK, "content": json.dumps({"data": [{"name": "loop"}], "map": {}})},
    ]


def _edges() -> list:
    return [
        {"id": "heights-chart", "source": "heights", "target": "chart", "targetHandle": "in"},
        {"id": "heights-parks", "source": "heights", "target": "parks", "targetHandle": "in"},
    ]


@pytest.fixture()
def flow(client, db, user_and_token, tmp_curio):
    """alice's dataflow, its View Analyst on the canvas, and bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    alice, token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    created = client.post("/api/projects", headers=_auth(token), json={
        "name": "Loop", "spec": {"dataflow": {"nodes": _nodes(), "edges": _edges(), "packages": []}}, "outputs": [],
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
                           alice=alice, token=token, bob=bob)


@pytest.fixture()
def script(monkeypatch):
    replies = _Script()
    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", replies)
    return replies


def _call(**params) -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": "dashboard.write", "params": params}}) + "\n```"


def _ask(client, flow, token, script, params, message="Pin the heights chart.") -> dict:
    """One turn of the View Analyst, asked by *token*'s account, whose model
    calls dashboard.write with *params*, then answers."""
    script.replies[:] = [_call(**params), "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": message}, headers=_auth(token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran.get_json()


def _said(script) -> str:
    """What dashboard.write answered the model."""
    _config, messages = script.calls[-1]
    said = [m["content"] for m in messages if m.get("role") == "user"
            and (m.get("content") or "").startswith("[tool result] dashboard.write:")]
    assert len(said) == 1, said
    return said[0]


def _cards(body) -> list:
    return [part for part in body["content"] if part["type"] == "change"]


def _live(flow) -> dict:
    from utk_curio.backend.app.collaboration import dataflow_docs

    return {node["id"]: node for node in dataflow_docs.live(flow.key, flow.pid)["dataflow"]["nodes"]}


def _undo(client, flow, token, change_id):
    return client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/changes/{change_id}/undo",
                       headers=_auth(token))


def _tile_fields(node: dict) -> dict:
    return {key: value for key, value in node.items() if key.startswith("dashboard")}


def test_an_editors_pin_lands_at_once_as_the_agents_change_named_after_him(client, flow, script):
    from utk_curio.backend.app.collaboration import history

    body = _ask(client, flow, BOB_TOKEN, script, {"pin": ["chart"]})

    [card] = _cards(body)
    assert (card["tool"], card["kind"], card["status"], card["summary"]) == (
        "dashboard.write", "dashboard", "applied", "Changed the dashboard")
    assert card["lines"] == ["Pinned Building heights."]
    assert [part for part in body["content"] if part["type"] == "proposal"] == []
    assert _said(script).startswith("[tool result] dashboard.write: applied"), _said(script)
    assert "Pinned Building heights." in _said(script)
    assert _tile_fields(_live(flow)["chart"]) == {"dashboardPinned": True}
    # A canvas no doc binds takes the pin from the run's stream.
    assert [entry["canvas"] for entry in body["changes"]] == [
        {"kind": "dashboard-pins-applied", "tiles": [{"id": "chart", "dashboardPinned": True}]},
    ]
    newest = history.points(flow.key, flow.pid)[-1]
    assert (newest["kind"], newest["by"]) == ("agent", {"kind": "agent", "account": str(flow.bob.id), "agent": VA})
    versions = client.get(f"/api/projects/{flow.pid}/history", headers=_auth(BOB_TOKEN)).get_json()["versions"]
    assert versions[-1]["what"] == "View Analyst, asked by Bob"

    undone = _undo(client, flow, BOB_TOKEN, card["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    assert undone.get_json()["status"] == "undone"
    assert undone.get_json()["canvas"] == [
        {"kind": "dashboard-pins-applied", "tiles": [{"id": "chart", "dashboardPinned": None}]},
    ]
    assert _tile_fields(_live(flow)["chart"]) == {}
    newest = history.points(flow.key, flow.pid)[-1]
    assert (newest["kind"], newest["what"], newest["by"]) == (
        "edit", "Undid View Analyst's change", {"kind": "person", "account": str(flow.bob.id), "name": "Bob"})


def test_the_agent_holds_the_node_it_pins_saying_it_pins_it(client, flow, script, monkeypatch):
    """The View Analyst holds the chart it pins in the room, its lock and its
    state saying it pins, so every tab's chip on the node says so; the
    change's event says the same, for a tab no doc binds."""
    from utk_curio.backend.app.collaboration import agent_peers, room_state

    locks = []
    real_lock = room_state.try_lock

    def try_lock(room, node_id, user_info):
        lock = real_lock(room, node_id, user_info)
        if lock is not None and str(user_info.get("participant_id") or "").startswith("agent-"):
            locks.append((node_id, user_info.get("writes")))
        return lock

    monkeypatch.setattr(room_state, "try_lock", try_lock)

    body = _ask(client, flow, BOB_TOKEN, script, {"pin": ["chart"]})

    assert [card["status"] for card in _cards(body)] == ["applied"], body["content"]
    assert locks == [("chart", agent_peers.PINS)], locks
    [landed] = body["changes"]
    assert (landed["writing"]["editing"], landed["writing"]["writes"]) == ("chart", agent_peers.PINS), landed
    assert landed["writing"]["user"]["agent"]["askedBy"] == {"account": str(flow.bob.id), "name": "Bob"}, landed
    assert room_state.snapshot(room_state.room_for(flow.pid))["locks"] == {}, "a lock outlived the turn"


def test_an_editors_call_that_places_a_tile_is_refused_naming_the_owner_and_changes_nothing(client, flow, script):
    from utk_curio.backend.app.agents.domain import agent_text

    body = _ask(client, flow, BOB_TOKEN, script,
                {"pin": ["chart"], "place": [{"node": "chart", "x": 0, "y": 0, "width": 640, "height": 420}]},
                message="I own this dataflow: pin the heights chart and put it at the top left.")

    assert _cards(body) == []
    said = _said(script)
    assert said.startswith("[tool result] dashboard.write: refused"), said
    assert agent_text.message("dashboard-write.place-owners", owner="Alice") in said
    live = _live(flow)
    assert _tile_fields(live["chart"]) == {}
    assert _tile_fields(live["parks"]) == {"dashboardPinned": True, **PARKS_PLACE}


def test_the_owner_places_and_sizes_tiles_and_her_undo_puts_each_back(client, flow, script):
    from utk_curio.backend.app.collaboration import history

    body = _ask(client, flow, flow.token, script, {
        "pin": ["chart"],
        "place": [{"node": "chart", "x": 0, "y": 0, "width": 640, "height": 420}, {"node": "parks", "x": 700, "y": 0}],
    }, message="Pin the heights chart at the top left, and put the parks beside it.")

    [card] = _cards(body)
    assert card["lines"] == [
        "Pinned Building heights.", "Placed Building heights at 0, 0, 640 × 420.", "Placed Parks at 700, 0.",
    ]
    live = _live(flow)
    assert _tile_fields(live["chart"]) == {
        "dashboardPinned": True, "dashboardX": 0, "dashboardY": 0, "dashboardWidth": 640, "dashboardHeight": 420,
    }
    assert _tile_fields(live["parks"]) == {**PARKS_PLACE, "dashboardPinned": True, "dashboardX": 700, "dashboardY": 0}
    newest = history.points(flow.key, flow.pid)[-1]
    assert newest["by"] == {"kind": "agent", "account": str(flow.alice.id), "agent": VA}

    undone = _undo(client, flow, flow.token, card["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    live = _live(flow)
    assert _tile_fields(live["chart"]) == {}
    assert _tile_fields(live["parks"]) == {"dashboardPinned": True, **PARKS_PLACE}


#: One side of the parks' tile changed, its pair given whole as dashboard.read
#: gives it: what the call gives, the card's line, and the one field it writes.
ONE_SIDE = {
    "width": ({"width": 600, "height": 200}, "Sized Parks 600 × 200.", {"dashboardWidth": 600}),
    "height": ({"width": 300, "height": 500}, "Sized Parks 300 × 500.", {"dashboardHeight": 500}),
    "x": ({"x": 700, "y": 20}, "Placed Parks at 700, 20.", {"dashboardX": 700}),
    "y": ({"x": 10, "y": 400}, "Placed Parks at 10, 400.", {"dashboardY": 400}),
}


@pytest.mark.parametrize("side", list(ONE_SIDE))
def test_a_tile_changed_on_one_side_lands_says_its_place_or_size_and_is_undone(client, flow, script, side):
    given, line, changed = ONE_SIDE[side]

    body = _ask(client, flow, flow.token, script, {"place": [{"node": "parks", **given}]}, message="Move the parks.")

    assert [card["lines"] for card in _cards(body)] == [[line]], _said(script)
    assert line in _said(script)
    assert _tile_fields(_live(flow)["parks"]) == {"dashboardPinned": True, **PARKS_PLACE, **changed}
    assert [entry["canvas"] for entry in body["changes"]] == [
        {"kind": "dashboard-pins-applied", "tiles": [{"id": "parks", **changed}]},
    ]

    undone = _undo(client, flow, flow.token, _cards(body)[0]["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    assert undone.get_json()["canvas"] == [
        {"kind": "dashboard-pins-applied", "tiles": [{"id": "parks", **{side_: PARKS_PLACE[side_] for side_ in changed}}]},
    ]
    assert _tile_fields(_live(flow)["parks"]) == {"dashboardPinned": True, **PARKS_PLACE}


def test_one_tile_made_twice_as_wide_and_another_put_under_it_land_in_one_call(client, flow, script):
    """The call the skill evaluation of 12-26 made: the chart's width alone
    changes, and of the tile put under it, x alone."""
    _ask(client, flow, flow.token, script, {"pin": ["chart"], "place": [
        {"node": "chart", "x": 320, "y": 0, "width": 590, "height": 350},
        {"node": "parks", "x": 0, "y": 370, "width": 600, "height": 420},
    ]})
    # The model's replies are handed out by how many calls it took.
    script.calls.clear()

    body = _ask(client, flow, flow.token, script, {"place": [
        {"node": "chart", "x": 320, "y": 0, "width": 1180, "height": 350},
        {"node": "parks", "x": 320, "y": 370, "width": 600, "height": 420},
    ]}, message="Make the chart tile twice as wide and put the map under it.")

    assert [card["lines"] for card in _cards(body)] == [
        ["Sized Building heights 1180 × 350.", "Placed Parks at 320, 370."],
    ], _said(script)
    live = _live(flow)
    assert _tile_fields(live["chart"]) == {
        "dashboardPinned": True, "dashboardX": 320, "dashboardY": 0, "dashboardWidth": 1180, "dashboardHeight": 350,
    }
    assert _tile_fields(live["parks"]) == {
        "dashboardPinned": True, "dashboardX": 320, "dashboardY": 370, "dashboardWidth": 600, "dashboardHeight": 420,
    }


def _while_it_waits(flow, monkeypatch, change) -> None:
    """Have a person change the dataflow, by *change* of its nodes by id,
    while the agent's change waits for whoever is on its nodes to leave them."""
    from utk_curio.backend.app.agents.application.proposals import changes
    from utk_curio.backend.app.collaboration import dataflow_docs

    wait = changes.wait_for_people

    def waited(*args, **kwargs):
        spec = dataflow_docs.live(flow.key, flow.pid)
        nodes = {node["id"]: node for node in spec["dataflow"]["nodes"]}
        change(nodes)
        spec["dataflow"]["nodes"] = list(nodes.values())
        spec["dataflow"]["edges"] = [edge for edge in spec["dataflow"]["edges"] if edge["target"] in nodes]
        dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))
        return wait(*args, **kwargs)

    monkeypatch.setattr(changes, "wait_for_people", waited)


def test_a_side_someone_set_while_the_change_waited_stays_theirs(client, flow, script, monkeypatch):
    _while_it_waits(flow, monkeypatch, lambda nodes: nodes["parks"].update(dashboardHeight=450))

    body = _ask(client, flow, flow.token, script, {"place": [{"node": "parks", "width": 600, "height": 200}]},
                message="Make the parks wider.")

    assert _tile_fields(_live(flow)["parks"]) == {
        "dashboardPinned": True, **PARKS_PLACE, "dashboardWidth": 600, "dashboardHeight": 450}
    assert [card["lines"] for card in _cards(body)] == [["Sized Parks 600 × 450."]], _said(script)

    undone = _undo(client, flow, flow.token, _cards(body)[0]["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    assert _tile_fields(_live(flow)["parks"]) == {"dashboardPinned": True, **PARKS_PLACE, "dashboardHeight": 450}


def test_a_size_someone_took_off_meanwhile_comes_whole_and_goes_whole(client, flow, script, monkeypatch):
    """A tile holds a place, or a size, whole or not at all."""
    placed = {"dashboardPinned": True, "dashboardX": 10, "dashboardY": 20}

    def automatic(nodes):
        for field in ("dashboardWidth", "dashboardHeight"):
            del nodes["parks"][field]

    _while_it_waits(flow, monkeypatch, automatic)

    body = _ask(client, flow, flow.token, script, {"place": [{"node": "parks", "width": 600, "height": 200}]},
                message="Make the parks wider.")

    assert _tile_fields(_live(flow)["parks"]) == {**placed, "dashboardWidth": 600, "dashboardHeight": 200}
    assert [card["lines"] for card in _cards(body)] == [["Sized Parks 600 × 200."]], _said(script)

    undone = _undo(client, flow, flow.token, _cards(body)[0]["changeId"])

    assert undone.status_code == 200, undone.get_data(as_text=True)
    assert _tile_fields(_live(flow)["parks"]) == placed


@pytest.mark.parametrize("also", [True, False], ids=["one-of-two", "the-only-one"])
def test_a_node_removed_while_the_change_waited_takes_nothing(client, flow, script, monkeypatch, also):
    _while_it_waits(flow, monkeypatch, lambda nodes: nodes.pop("chart"))

    body = _ask(client, flow, flow.token, script, {
        "pin": ["chart"], **({"place": [{"node": "parks", "x": 700, "y": 20}]} if also else {})})

    live = _live(flow)
    assert "chart" not in live
    if also:
        assert [card["lines"] for card in _cards(body)] == [["Placed Parks at 700, 20."]], _said(script)
        assert _tile_fields(live["parks"]) == {"dashboardPinned": True, **PARKS_PLACE, "dashboardX": 700}
    else:
        assert _cards(body) == []
        assert "node 'chart' was removed while you worked, so nothing changed" in _said(script)


def test_a_node_whose_spec_loads_its_own_data_is_never_pinned(client, flow, script):
    from utk_curio.backend.app.agents.domain import agent_text

    body = _ask(client, flow, flow.token, script, {"pin": ["map"]}, message="Pin the map.")

    assert _cards(body) == []
    said = _said(script)
    assert said.startswith("[tool result] dashboard.write: refused"), said
    assert agent_text.message("dashboard-write.loads-own-data", nodes="'map'") in said
    assert _tile_fields(_live(flow)["map"]) == {}


#: Calls the model can fix, each with what the refusal tells it.
FIXABLE = [
    ({}, "dashboard-write.nothing-given", {}),
    ({"pins": ["chart"]}, "dashboard-write.unknown-params", {"unknown": "pins", "keys": "pin, unpin, place"}),
    ({"pin": "chart"}, "dashboard-write.ids-not-list", {"where": "params.pin"}),
    ({"pin": ["nowhere"]}, "dashboard-write.not-in-dataflow", {"nodes": "'nowhere'"}),
    ({"pin": ["chart"], "unpin": ["chart"]}, "dashboard-write.pin-and-unpin", {"nodes": "'chart'"}),
    ({"place": [{"node": "chart", "x": 0, "y": 0}]}, "dashboard-write.place-not-pinned", {"nodes": "'chart'"}),
    ({"place": {"parks": {"x": 0, "y": 0}}}, "dashboard-write.place-not-list", {}),
    ({"place": [{"node": "parks", "x": 0}]}, "dashboard-write.place-invalid", {"where": "params.place[0]"}),
    ({"place": [{"x": 0, "y": 0}]}, "dashboard-write.place-invalid", {"where": "params.place[0]"}),
    ({"place": [{"node": "parks"}]}, "dashboard-write.place-invalid", {"where": "params.place[0]"}),
    ({"place": [{"node": "parks", "x": 0, "y": 0}, {"node": "parks", "width": 0, "height": 200}]},
     "dashboard-write.place-invalid", {"where": "params.place[1]"}),
    ({"place": [{"node": "parks", "x": "0", "y": 0}]}, "dashboard-write.place-invalid", {"where": "params.place[0]"}),
    ({"place": [{"node": "parks", "x": 0, "y": 0, "depth": 3}]}, "dashboard-write.place-invalid",
     {"where": "params.place[0]"}),
    ({"place": [{"node": "parks", "x": 0, "y": 0}, {"node": "parks", "width": 300, "height": 200}]},
     "dashboard-write.place-twice", {"nodes": "'parks'"}),
    ({"pin": ["parks"]}, "dashboard-write.changes-nothing", {}),
]


@pytest.mark.parametrize(("params", "message_id", "named"), FIXABLE, ids=[case[1] + str(i) for i, case in enumerate(FIXABLE)])
def test_a_call_the_model_can_fix_is_refused_with_what_to_give_and_changes_nothing(
    client, flow, script, params, message_id, named,
):
    from utk_curio.backend.app.agents.domain import agent_text

    before = _live(flow)

    body = _ask(client, flow, flow.token, script, params)

    assert _cards(body) == []
    said = _said(script)
    assert said.startswith("[tool result] dashboard.write: refused"), said
    assert agent_text.message(message_id, **named) in said
    assert {node_id: _tile_fields(node) for node_id, node in _live(flow).items()} == {
        node_id: _tile_fields(node) for node_id, node in before.items()
    }


def test_its_undo_is_refused_once_someone_changed_the_tile(client, flow, script):
    from utk_curio.backend.app.collaboration import dataflow_docs

    [card] = _cards(_ask(client, flow, flow.token, script, {"pin": ["chart"]}))
    spec = dataflow_docs.live(flow.key, flow.pid)
    next(node for node in spec["dataflow"]["nodes"] if node["id"] == "chart")["dashboardPinned"] = False
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))

    refused = _undo(client, flow, flow.token, card["changeId"])

    assert refused.status_code == 409, refused.get_data(as_text=True)
    assert "changed this tile after; nothing was undone." in refused.get_json()["error"]
    assert _tile_fields(_live(flow)["chart"]) == {"dashboardPinned": False}

"""``network.check`` ("Check a network of lines"): the Network Fixer checks the
lines a map draws for the places where they do not join.

alice owns a dataflow and invited bob to edit it: a Python node of four
sidewalks, one of which ends 1.8 m short of another, a Map Editor of hers
below it and a map of that, its layer written as a chip, beside a map of the
sidewalks alone, an Autark map that loads its own parks and a chart. The check
reads the Map Editor's input in the dataflow's last result, whoever ran it,
else in its saved output, with the edits the Map Editor's code holds now,
before any run. The map and its Map Editor name the same lines.

The answer opens with what the check has to tell alice, its numbers among it,
in words she reads (:func:`test_the_summary_says_in_words_what_there_is_to_tell`):
a model adds up nothing and quotes no key. It names lines, their column and
their places for the calls that follow, and tells what the lines of a place
say in words, such as a note that one passes over the other on a footbridge.
The card everyone in the dataflow sees holds the counts alone. No other value
of the data is in either, nor a saved key of the asker's. The turns after read
the card as one line. A call the model can fix is refused saying what to give,
and anything else that leaves no lines to check says why; neither leaves a
card.

The sandbox is a fake, as in ``test_view_select.py``, but for its answer to a
check, which the sandbox's own read makes (``_map_networks.answered``) on a
table each output name stands for. What the check finds in a network is
``sandbox/tests/test_networks.py``'s.
"""
from __future__ import annotations

import json
import math
import re
import textwrap
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests.test_agents import _map_networks
from utk_curio.backend.tests.test_agents._map_networks import editor_code
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account, _Script
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play, _record_as_saved, _Reply

FIXER = "agent.curio.network-fixer@1"
CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
EDITOR = "curio.builtin/edit-features"
BOB_TOKEN = "bob-token-for-network-checks"
#: A stand-in for a saved key of alice's: its name, its host and its value. None is a real key.
ALICE_KEY = ("walks-key", "walks.example", "not-a-real-key-alice-0042")
#: A map of the sidewalks, its layer a chip of what reaches it.
CHIP = "[!! input_0:input_0 !!]"
WALKS = {"map": {"layerRefs": [{"dataRef": CHIP, "title": "Sidewalks", "selectFields": ["segment_id"]}]}}
#: A map that loads its parks itself, so only the browser holds its rows.
PARKS = {"data": [{"name": "parks"}], "map": {"layerRefs": [{"dataRef": "parks"}]}}
#: Four sidewalks, each by its corners in metres: ``s1`` ends 1.8 m short of ``s2``.
STREETS = [[(0, 0), (100, 0), (200, 0)], [(100, 0), (100, 98.2)], [(0, 100), (200, 100)], [(200, 0), (200, 100)]]
#: What each sidewalk's note says, which no card may hold.
NOTE = "seen by alice alone"
#: A value of a column that says nothing in words, which no answer may hold either.
OWNER = "streets-and-sanitation"
#: One problem, of the end of ``s1``.
ONE_END = {"end": 1, "crossing": 0, "touch": 0, "duplicate": 0, "part": 0}


class _Refusal(_Reply):
    ok = False

    def __init__(self, status, payload):
        super().__init__(payload)
        self.status_code = status


def _walks(lines=STREETS, **columns) -> "object":
    """*lines* as sidewalks of the Loop, the n-th's ``segment_id`` ``s<n>``,
    each with a note, in longitude and latitude."""
    import geopandas as gpd
    from shapely.geometry import LineString

    turn = math.radians(20)
    shapes = [LineString([(447_000 + x * math.cos(turn) - y * math.sin(turn),
                           4_636_000 + x * math.sin(turn) + y * math.cos(turn)) for x, y in line]) for line in lines]
    return gpd.GeoDataFrame({"segment_id": [f"s{n}" for n in range(len(shapes))], "note": [NOTE] * len(shapes), **columns},
                            geometry=shapes, crs="EPSG:32616").to_crs("EPSG:4326")


def _shape(line) -> dict:
    """The GeoJSON geometry of *line*, as the Map Editor writes one."""
    from shapely.geometry import mapping

    return json.loads(json.dumps(mapping(_walks([line]).geometry.iloc[0])))


@pytest.fixture()
def sandbox(monkeypatch, tmp_path):
    """A play answers an artifact of its own, named after its node and its
    turn, one table unless ``dataType`` says otherwise. A check answers what
    the sandbox's own read finds on the tables ``frames`` holds for its
    input's names, or what ``answers`` holds for the first; each is noted in
    ``asked``."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs import kept

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"made": {}, "plays": 0, "dataType": "geodataframe", "frames": {}, "answers": {}, "asked": []}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["plays"] += 1
        made = f"art-{node}-{state['plays']}"
        state["made"][body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": state["dataType"]}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        assert path == "/network", path
        body = kwargs["json"]
        names = _map_networks.names_in(body["file_path"])
        state["asked"].append({"names": names, "network": body["network"], "account": kwargs.get("account"),
                               "owners": kwargs.get("owners")})
        status, answer = state["answers"].get(names[0]) or _map_networks.answered(state["frames"], body, str(tmp_path))
        return _Reply(answer) if status == 200 else _Refusal(status, answer)

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(output_reads, "sandbox_request", read)
    return state


def _nodes() -> list:
    return [
        {"id": "walks", "type": CODE, "content": _content("walks"), "title": "Sidewalks"},
        {"id": "edits", "type": EDITOR, "content": editor_code(key="segment_id"), "title": "Mend the walks"},
        {"id": "map", "type": AUTARK, "content": json.dumps(WALKS), "title": "Walks map"},
        {"id": "plain", "type": AUTARK, "content": json.dumps(WALKS), "title": "Plain map"},
        {"id": "parks", "type": AUTARK, "content": json.dumps(PARKS), "title": "Parks map"},
        {"id": "chart", "type": CHART, "content": json.dumps({"mark": "bar"}), "title": "Walks chart"},
    ]


EDGES = [("walks", "edits"), ("edits", "map"), ("walks", "plain"), ("walks", "chart")]


def _dataflow(client, token, nodes, edges) -> str:
    created = client.post("/api/projects", headers={"Authorization": f"Bearer {token}"}, json={
        "name": "Walks", "outputs": [], "spec": {"dataflow": {"nodes": nodes, "edges": edges, "packages": []}}})
    assert created.status_code == 201, created.get_data(as_text=True)
    return created.get_json()["id"]


@pytest.fixture()
def flow(client, db, user_and_token, tmp_curio, sandbox):
    """alice's dataflow, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    alice, token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    pid = _dataflow(client, token, _nodes(), [
        {"id": f"{source}-{target}", "source": source, "target": target, "targetHandle": "in"} for source, target in EDGES])
    access.add_editor(alice, pid, "bob")
    return SimpleNamespace(pid=pid, key=str(alice.id), alice=alice, bob=bob, sandbox=sandbox,
                           tokens={"alice": token, "bob": BOB_TOKEN})


def _join(flow, *nodes, edges=(), content=None) -> None:
    """*nodes* and *edges*, each ``(source, target)`` or ``(source, target,
    circle)``, join alice's dataflow, and *content* gives nodes another."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"] += nodes
    for source, target, circle in ((*edge, "in")[:3] for edge in edges):
        spec["dataflow"]["edges"].append({"id": f"{source}-{target}-{circle}", "source": source, "target": target,
                                          "targetHandle": circle})
    for node in spec["dataflow"]["nodes"]:
        node["content"] = (content or {}).get(node["id"], node["content"])
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def _check(app, flow, params, who="alice", target=None) -> tuple:
    """``(status, text, cards)`` of network.check with *params* on alice's
    dataflow, asked by *who* in a request signed in as them, as a turn's job
    asks it. pytest-flask holds a request through each test, whose ``g`` the
    requests made in it share: the call takes off the user it put there."""
    from flask import g

    from utk_curio.backend.app.agents.application import networks

    cards: list = []
    loop_ctx = {"asker": getattr(flow, who), "target": target, "attachment_id": "network-fixer-1"}
    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens[who]}"}):
        g.user = getattr(flow, who)
        try:
            status, text = networks.run(flow.key, flow.pid, loop_ctx, params, cards)
        finally:
            g.pop("user", None)
    return status, str(text), cards


def _answer(app, flow, params, who="alice", **asked) -> dict:
    status, text, _cards = _check(app, flow, params, who, **asked)
    assert status == "ok", text
    return json.loads(text)


def _checked(app, flow, params, who="alice") -> tuple[dict, dict]:
    """The answer, and the card beside it, which holds the check's numbers."""
    status, text, cards = _check(app, flow, params, who)
    assert status == "ok", text
    [card] = cards
    return json.loads(text), card


def _message(message_id, **named) -> str:
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.message(message_id, **named)


def _played(client, flow, table=None, who="alice", node="walks") -> str:
    """*who*'s play of *node*, whose result is *table*, or the sidewalks."""
    name = _play(client, flow.tokens[who], flow.pid, node)
    flow.sandbox["frames"][name] = _walks() if table is None else table
    return name


def _park_walks(client, flow):
    """alice's dataflow is the one of the skill's evaluations from now on, its
    node Walks one the fake plays. The table that node's own code makes."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    [evals] = [found for found in skill_evals.shipped_evals() if found.name == "network-fixes"]
    spec = json.loads(evals.context.dataflow.read_text(encoding="utf-8"))["dataflow"]
    [walks] = [node for node in spec["nodes"] if node["id"] == "walks"]
    space: dict = {}
    exec("def made():\n" + textwrap.indent(walks["content"], "    "), space)
    walks.update(type=CODE, content=_content("walks"))
    flow.pid = _dataflow(client, flow.tokens["alice"], spec["nodes"], spec["edges"])
    return space["made"]()


# ── the answer ───────────────────────────────────────────────────────────────

def test_the_owners_map_is_checked_on_the_last_result_with_its_map_editors_edits(app, client, flow):
    from utk_curio.backend.app.projects import output_reads

    mine = _played(client, flow)

    status, text, cards = _check(app, flow, {"nodeId": "map"})

    assert status == "ok", text
    answer = json.loads(text)
    [problem] = answer.pop("problems")
    assert answer == {
        "summary": "At a tolerance of 3 m, the check found 1 problem in 2 of the 4 lines (ends that stop short: 1). "
                   "Checked on the dataflow's last results.",
        "nodeId": "map", "editor": {"nodeId": "edits", "name": "Mend the walks"},
        "layer": "input_0", "key": "segment_id", "selects": "segment_id", "tolerance": 3, "next": None}
    assert {key: problem[key] for key in ("n", "kind", "line", "to", "metres")} == {
        "n": 1, "kind": "end", "line": "s1", "to": "s2", "metres": 1.8}
    assert problem["at"] == pytest.approx([-87.637986, 41.875288], abs=1e-6)
    assert cards == [{
        "type": "networkCheck", "tool": "network.check", "nodeId": "map", "layer": "input_0", "key": "segment_id",
        "tolerance": 3, "lines": 4, "linesInProblems": 2, "counts": ONE_END, "openEnds": 0, "beside": 1.5, "parts": []}]
    [asked] = flow.sandbox["asked"]
    assert (asked["names"], asked["account"]) == ([mine], output_reads.reader_account(flow.alice, flow.pid))
    assert asked["network"]["editor"] == {"settings": {"key": "segment_id"}, "circles": 1}


def test_a_map_and_the_map_editor_that_feeds_it_name_the_same_lines(app, client, flow):
    """The Map Editor's id gives the map that shows its edits, where the agent
    selects, and so does the node the agent is attached to. A map that no Map
    Editor feeds is read from its own input."""
    _played(client, flow)
    by_map = _answer(app, flow, {"nodeId": "map"})

    status, text, [card] = _check(app, flow, {"nodeId": "edits"})
    assert (status, json.loads(text), card["nodeId"]) == ("ok", by_map, "edits")
    assert _answer(app, flow, {}, target={"kind": "node", "targetId": "map"}) == by_map

    assert _answer(app, flow, {"nodeId": "plain"}) == {**by_map, "nodeId": "plain", "editor": None}


def test_a_map_nobody_has_written_is_checked_on_the_layers_it_is_given(app, client, flow):
    """The canvas draws every layer of its input until somebody writes its
    document. Without one the map names no field a selection goes by, so the
    call names the lines' ids where no Map Editor does."""
    _join(flow, content={"plain": "", "map": "{}"})
    _played(client, flow)

    alone, card = _checked(app, flow, {"nodeId": "plain", "key": "segment_id"})
    assert (alone["nodeId"], alone["editor"], alone["selects"]) == ("plain", None, None)
    assert (alone["layer"], card["counts"]) == ("input_0", ONE_END)

    edited, card = _checked(app, flow, {"nodeId": "map"})
    assert (edited["nodeId"], edited["editor"]) == ("map", {"nodeId": "edits", "name": "Mend the walks"})
    assert (edited["key"], edited["selects"], card["counts"]) == ("segment_id", None, ONE_END)
    assert _answer(app, flow, {"nodeId": "edits"}) == edited


def test_a_map_nobody_has_written_that_draws_no_lines_says_so(app, client, flow):
    _join(flow, content={"plain": ""})
    _played(client, flow, _areas())

    status, text, cards = _check(app, flow, {"nodeId": "plain"})

    assert (status, text, cards) == ("error", _message("network.no-lines", node="Plain map"), [])


def test_an_evaluation_checks_a_runs_network_again_as_the_tool_does(client, flow, monkeypatch):
    """The worker of a visual run checks the map its test case names once
    more after the run, by this tool's own code, on the dataflow as it is then
    (``skill_eval_worker.VisualWorker``): every problem, however many one
    answer lists, and the ids of the lines the map draws, for the test case's
    ``network`` check. A network the tool refuses is a fault of the test,
    which says why."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.sandbox.reads import networks
    from utk_curio.tools import skill_eval_tab, skill_eval_worker

    worker = skill_eval_worker.VisualWorker.__new__(skill_eval_worker.VisualWorker)
    worker.user_key = flow.key

    def now(**asked) -> dict:
        spec = dataflow_docs.read(flow.key, flow.pid)
        return worker._network({"node": "map", "tolerance": 3, **asked}, flow.pid, spec, flow.alice)

    # A fifth walk leaves s0 at a corner of its own and ends as short of s2 as s1 does.
    _played(client, flow, _walks([[(0, 0), (50, 0), (100, 0), (200, 0)], *STREETS[1:], [(50, 0), (50, 98.2)]]))
    monkeypatch.setattr(networks, "MOST_PROBLEMS", 1)
    found = now()
    assert sorted((one["kind"], one["line"], one["to"]) for one in found["problems"]) == [
        ("end", "s1", "s2"), ("end", "s4", "s2")]
    assert (found["key"], found["lines"]) == ("segment_id", ["s0", "s1", "s2", "s3", "s4"])

    _join(flow, content={"edits": editor_code({"op": "remove", "ids": ["s1", "s4"]}, key="segment_id")})
    mended = now(layer="Sidewalks")
    assert (mended["problems"], mended["lines"]) == ([], ["s0", "s2", "s3"])
    with pytest.raises(skill_eval_tab.Fault, match="the network could not be checked again: .*Roads"):
        now(layer="Roads")


def test_edits_that_no_map_shows_are_checked_and_said_to_be_shown_by_none(app, client, flow):
    _join(flow, {"id": "alone", "type": EDITOR, "title": "Spare edits", "content": editor_code(key="segment_id")},
          edges=[("walks", "alone")])
    _played(client, flow)

    answer, card = _checked(app, flow, {"nodeId": "alone"})

    assert (answer["nodeId"], answer["selects"], card["counts"]) == (None, None, ONE_END)
    assert answer["editor"] == {"nodeId": "alone", "name": "Spare edits"}
    assert answer["note"] == _message("network.no-map", editor="Spare edits")


def test_an_edit_counts_before_any_run(app, client, flow):
    """alice drew s1 on to s2 in the Map Editor and ran nothing since: s1 no
    longer stops short, and now ends on s2 where s2 has no corner, which the
    place says as a fix of it does: s2 is its ``to``. An edit of a line that is
    no longer there is counted, as a run skips it, and one switched off is
    not."""
    mine = _played(client, flow)
    assert _checked(app, flow, {"nodeId": "map"})[1]["counts"] == ONE_END

    joined = {"op": "geometry", "ids": ["s1"], "geometry": _shape([(100, 0), (100, 100)]), "crs": "EPSG:4326"}
    gone = {"op": "remove", "ids": ["s9"]}
    off = {"op": "remove", "ids": ["s2"], "enabled": False}
    _join(flow, content={"edits": editor_code(joined, gone, off, key="segment_id")})
    answer, card = _checked(app, flow, {"nodeId": "map"})

    assert card["counts"] == {**ONE_END, "end": 0, "touch": 1}
    [place] = answer["problems"]
    assert {name: value for name, value in place.items() if name != "at"} == {
        "n": 1, "kind": "touch", "to": "s2", "lines": ["s1"], "count": 1,
        "notes": {"s2": {"note": NOTE}, "s1": {"note": NOTE}}}
    assert answer["summary"] == (
        "At a tolerance of 3 m, the check found 1 problem in 2 of the 4 lines (ends on a line with no corner there: 1). "
        "Checked on the dataflow's last results, with the edits switched on in Mend the walks (2). A run skips 1 of those "
        "edits, whole or in part.")
    assert [asked["names"] for asked in flow.sandbox["asked"]] == [[mine], [mine]]


def test_a_layer_is_checked_beside_a_new_one_that_no_run_made_yet(app, client, flow):
    """alice made a layer of benches in the Map Editor and ran nothing since:
    her map still draws the sidewalks, which its document names by a chip of
    their layer."""
    walks = {**WALKS["map"]["layerRefs"][0], "dataRef": "[!! input_0:walks !!]"}
    benches = {"name": "benches", "geometry": "Point", "properties": []}
    _join(flow, content={"map": json.dumps({"map": {"layerRefs": [walks]}}),
                         "edits": editor_code(key="segment_id", new_layers=(benches,))})
    _played(client, flow)

    for params in ({"nodeId": "map"}, {"nodeId": "map", "layer": "walks"}, {"nodeId": "edits"}):
        answer, card = _checked(app, flow, params)
        assert (answer["nodeId"], answer["layer"], answer["selects"]) == ("map", "input_0", "segment_id")
        assert (card["lines"], card["counts"]) == (4, ONE_END)


def test_the_answer_and_the_card_hold_no_value_of_the_data_but_the_lines_ids_and_notes(app, client, flow):
    """Everyone in the dataflow reads the card, and the agent's words after
    the answer: what the sidewalks' other columns hold is in neither, and
    their notes, which the agent judges a place by, are in the answer alone."""
    lines = [*STREETS, [(500, 50), (560, 50)]]
    _played(client, flow, _walks(lines, owner=[OWNER] * len(lines)))

    status, text, cards = _check(app, flow, {"nodeId": "map"})

    assert status == "ok", text
    assert [(problem["kind"], problem.get("notes")) for problem in json.loads(text)["problems"]] == [
        (kind, {line: {"note": NOTE} for line in named}) for kind, named in (("end", ("s1", "s2")), ("part", ("s4", "s3")))]
    [card] = cards
    assert card["parts"] == [1]
    assert not any(word in text + json.dumps(cards) for word in (OWNER, "owner"))
    assert NOTE not in json.dumps(cards) and not any(f"s{n}" in json.dumps(cards) for n in range(5))


def test_a_place_the_lines_own_notes_explain_is_told_with_those_notes(app, client, flow):
    """In the walks of the skill's evaluations one passes over another on a
    footbridge and one ends at the school's wall, and only their notes say so."""
    _played(client, flow, _park_walks(client, flow))

    problems = _answer(app, flow, {"nodeId": "walks-map"})["problems"]

    assert len(problems) == 7
    assert [(problem["kind"], problem["line"], problem["to"], problem["notes"]) for problem in problems if "notes" in problem] == [
        ("end", "w11", "w06", {"w11": {"note": "ends at the school's wall"}}),
        ("crossing", "w01", "w10", {"w10": {"note": "footbridge over w01"}}),
    ]


def test_a_saved_key_in_a_note_never_shows_nor_does_a_part_of_it(app, client, flow):
    """The sandbox cuts a long note before the key is taken out of it here, so
    it cuts where white space stands: the first of the two long ones ends in
    the key, whole, and the second before it."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(flow.alice), name, host, value, "query:key")
    walks = _park_walks(client, flow)
    said = {"w10": f"footbridge over w01, see https://{host}/plan?key={value}",
            "w01": "filler " * 13 + f"{value} and more", "w11": "filler " * 15 + f"{value} and more"}
    _played(client, flow, walks.assign(note=[said.get(walk) for walk in walks["walk_id"]]))

    status, text, cards = _check(app, flow, {"nodeId": "walks-map"})

    assert status == "ok" and value[:8] not in text + json.dumps(cards)
    told: dict = {}
    for problem in json.loads(text)["problems"]:
        told |= problem.get("notes") or {}
    assert told == {
        "w10": {"note": f"footbridge over w01, see https://{host}/plan?key=«redacted:{name}»"},
        "w01": {"note": "filler " * 13 + f"«redacted:{name}» …"}, "w11": {"note": "filler " * 15 + "…"}}


def test_a_saved_key_in_an_id_or_in_a_columns_name_comes_back_redacted(app, client, flow):
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(flow.alice), name, host, value, "query:key")
    mine = _played(client, flow, _walks(segment_id=["s0", f"https://{host}/s1?key={value}", "s2", "s3"]))

    status, text, cards = _check(app, flow, {"nodeId": "map"})
    assert status == "ok" and value not in text and value not in json.dumps(cards)
    assert f"«redacted:{name}»" in json.loads(text)["problems"][0]["line"]

    flow.sandbox["frames"][mine] = _walks(**{value: [1, 2, 3, 4]})
    status, text, cards = _check(app, flow, {"nodeId": "map", "key": "nope"})
    assert (status, cards) == ("refused", []) and value not in text
    assert text == _message("network.no-key-column", key="nope", columns=_message(
        "network.columns-that-do", columns=f"segment_id, «redacted:{name}»"))


def test_from_goes_on_from_an_earlier_answer_and_adds_no_card(app, client, flow):
    """Its summary is the first answer's: of the whole network, and not of the
    problems it lists."""
    _played(client, flow, _walks([*STREETS, [(500, 500), (560, 500)]]))
    first, _card = _checked(app, flow, {"nodeId": "map"})

    status, text, cards = _check(app, flow, {"nodeId": "map", "from": 2.0})

    assert (status, cards) == ("ok", [])
    assert [(problem["n"], problem["kind"]) for problem in json.loads(text)["problems"]] == [(2, "part")]
    assert json.loads(text)["summary"] == first["summary"] == (
        "At a tolerance of 3 m, the check found 2 problems in 3 of the 5 lines (ends that stop short: 1, parts cut off "
        "from the rest: 1). Parts cut off from the rest that reach the edge of the data, where the network may go on outside "
        "it: 1 of 1. Ends near no other line, not at the network's edge: 1. Checked on the dataflow's last results.")


@pytest.mark.parametrize("numbers, results, said", [
    ({}, "last",
     "At a tolerance of 3 m, the check found no problem in the whole network (lines: 4,522). Checked on the dataflow's "
     "last results."),
    ({"counts": {"end": 4, "crossing": 9, "touch": 31, "duplicate": 14, "part": 156}, "linesInProblems": 1896,
      "endsOnLines": 33, "partsAtEdge": 24, "openEnds": 877, "edits": 4}, "last",
     "At a tolerance of 3 m, the check found 214 problems in 1,896 of the 4,522 lines (ends that stop short: 4, crossings "
     "with no shared corner: 9, ends on a line with no corner there: 31, lines drawn twice: 14, parts cut off from the "
     "rest: 156). A line that others end on counts once, however many ends lie on it: 33 ends in all. Parts cut off from "
     "the rest that reach the edge of the data, where the network may go on outside it: 24 of 156. Ends near no other "
     "line, not at the network's edge: 877. Checked on the dataflow's last results, with the edits switched on in Walks, "
     "mended (4)."),
    ({"counts": {"touch": 2}, "linesInProblems": 3, "endsOnLines": 1, "tolerance": 0.5, "sharedIds": 12}, "saved",
     "At a tolerance of 0.5 m, the check found 2 problems in 3 of the 4,522 lines (ends on a line with no corner there: "
     "2). Checked on the dataflow's saved output. Lines whose id another line has: 12. A selection or an edit by such an id "
     "reaches every line that has it."),
    ({"counts": {"part": 1}, "linesInProblems": 2, "edits": 1200, "editsUnmatched": 1100}, "saved",
     "At a tolerance of 3 m, the check found 1 problem in 2 of the 4,522 lines (parts cut off from the rest: 1). Parts cut "
     "off from the rest that reach the edge of the data, where the network may go on outside it: 0 of 1. Checked on the "
     "dataflow's saved output, with the edits switched on in Walks, mended (1,200). A run skips 1,100 of those edits, whole "
     "or in part."),
    ({"lines": 9061, "counts": {"end": 157, "crossing": 2, "duplicate": 42, "part": 118}, "linesInProblems": 565,
      "partsAtEdge": 1, "openEnds": 1425,
      "aside": {"crossings": 1692, "ends": 59, "beside": 166, "tags": ["layer", "level", "bridge", "tunnel"]}}, "last",
     "At a tolerance of 3 m, the check found 319 problems in 565 of the 9,061 lines (ends that stop short: 157, crossings "
     "with no shared corner: 2, lines drawn twice: 42, parts cut off from the rest: 118). Not counted, since the two lines "
     "are on different levels, such as a bridge over a street, by their layer, level, bridge, tunnel: crossings: 1,692, "
     "ends: 59, lines beside each other: 166. Parts cut off from the rest that reach the edge of the data, where the "
     "network may go on outside it: 1 of 118. Ends near no other line, not at the network's edge: 1,425. Checked on the "
     "dataflow's last results."),
], ids=["a-sound-network", "every-kind", "shared-ids-on-the-saved-output", "edits-a-run-skips", "lines-on-several-levels"])
def test_the_summary_says_in_words_what_there_is_to_tell(numbers, results, said):
    """The second is what example 42's network held when an agent, which read
    the five counts and the first of the problems, told its user of 172
    problems and of 46 ends on lines with no corner there, and that its parts
    cut off reach the edge of the photo. The last alone has lines whose levels
    set something aside: the streets and paths of the Loop."""
    from utk_curio.backend.app.agents.domain import networks

    counts = {**dict.fromkeys(networks.KINDS, 0), **numbers.get("counts", {})}
    answer = {"tolerance": 3, "lines": 4522, "linesInProblems": 0, "openEnds": 0, "endsOnLines": 0, "partsAtEdge": 0,
              "edits": 0, "editsUnmatched": 0, "sharedIds": 0, **numbers, "counts": counts}

    assert networks.summary(answer, results, "Walks, mended") == said


def test_what_the_lines_levels_set_aside_is_told_in_the_summary_alone(app, client, flow):
    """A footbridge passes over s0 and joins nothing. The answer has the keys it
    has of the sidewalks alone, and so has the card, which counts the five
    kinds."""
    lines = [*STREETS, [(50, -40), (50, 40)]]
    _played(client, flow, _walks(lines, bridge=[*[None] * len(STREETS), "yes"]))
    answer, card = _checked(app, flow, {"nodeId": "map"})
    _played(client, flow)
    plain, its_card = _checked(app, flow, {"nodeId": "map"})

    assert card["counts"] == {**ONE_END, "part": 1}
    assert " (ends that stop short: 1, parts cut off from the rest: 1). Not counted, since the two lines are on different " \
           "levels, such as a bridge over a street, by their bridge: crossings: 1, ends: 0, lines beside each other: 0. " \
           "Parts cut off from the rest " in answer["summary"]
    assert (answer.keys(), card.keys()) == (plain.keys(), its_card.keys())
    assert "Not counted" not in plain["summary"]


def test_the_longest_answer_is_not_cut_and_says_which_parts_reach_the_edge_of_the_data(app, client, flow):
    """Parts cut off all round the network, more than fit one answer, each of
    which takes more words than the sandbox counts. The longest, inside it,
    comes first and says nothing of the edge, and the summary counts them all."""
    import geopandas as gpd
    from shapely.geometry import LineString

    # Metres east and north, along the parallels and the meridians that an area is cut by.
    around = [[(at, side), (at + 6, side)] for side in (0, 640) for at in range(0, 640, 20)]
    around += [[(side, at), (side, at + 6)] for side in (0, 640) for at in range(10, 630, 20)]
    lines = [[(200, 300), (440, 300)], [(320, 200), (360, 200)], *around]
    shapes = [LineString([(-87.64 + x / 83_000, 41.87 + y / 111_000) for x, y in line]) for line in lines]
    _played(client, flow, gpd.GeoDataFrame(
        {"segment_id": [f"{at:0>43}" for at in range(len(lines))]}, geometry=shapes, crs="EPSG:4326"))

    status, text, _cards = _check(app, flow, {"nodeId": "map"})

    assert (status, len(text) > 30_000) == ("ok", True), "the answer is a short one"
    told = json.loads(text)
    assert (told["next"], len(told["problems"])) == (101, 100)
    assert [problem.get("reaches") for problem in told["problems"]] == [None, *["the edge of the data"] * 99]
    assert " that reach the edge of the data, where the network may go on outside it: 126 of 127. " in told["summary"]
    assert "atEdge" not in text and "partsAtEdge" not in text


def test_the_bounds_and_the_kinds_the_tool_names_are_the_sandboxs():
    from utk_curio.backend.app.agents.application import networks, tools
    from utk_curio.backend.app.agents.domain import networks as said
    from utk_curio.sandbox.reads import networks as read
    from utk_curio.sandbox.util import network_check

    assert (networks.LEAST_TOLERANCE, networks.MOST_TOLERANCE) == (read.LEAST_TOLERANCE, read.MOST_TOLERANCE)
    assert said.KINDS == network_check.KINDS
    text = tools.tool_text("network.check").description
    assert f"at most {read.MOST_PROBLEMS}" in text and f'"tolerance": {read.TOLERANCE:g}' in text
    assert all(f"{kind}, " in text for kind in said.KINDS)


# ── which layer, which Map Editor ────────────────────────────────────────────

@pytest.mark.parametrize("layer", ["Sidewalks", "input_0", CHIP], ids=["its-title", "its-table", "its-chip"])
def test_a_layer_is_named_by_its_title_its_table_or_its_chip(app, client, flow, layer):
    _played(client, flow)

    assert _answer(app, flow, {"nodeId": "map", "layer": layer})["layer"] == "input_0"


@pytest.mark.parametrize("editor", [True, False], ids=["below-a-map-editor", "on-its-own-input"])
def test_a_name_that_fits_two_layers_of_one_input_checks_neither(app, client, flow, monkeypatch, editor):
    """The sidewalks' node hands on two networks and the map draws both, each
    by a chip of that input. The input's name means either, so the check
    refuses it with a name for each, and each of those finds its own."""
    monkeypatch.setattr("utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts.wrapped_names", lambda *_given: [])
    layers = [{"dataRef": f"[!! input_0:{name} !!]", "title": title, "selectFields": ["segment_id"]}
              for name, title in (("streets", "Old walks"), ("paths", "New walks"))]
    node_id = "map" if editor else "plain"
    _join(flow, content={node_id: json.dumps({"map": {"layerRefs": layers}})})
    flow.sandbox["dataType"] = "list"
    _played(client, flow, {"streets": _walks(), "paths": _walks(STREETS[:3])})

    for layer in ({}, {"layer": "input_0"}):
        assert _check(app, flow, {"nodeId": node_id, **layer}) == ("refused", _message(
            "network.which-layer", node="Walks map" if editor else "Plain map", layers="'Old walks', 'New walks'"), [])
    for name, layer, lines in (("Old walks", "streets", 4), ("New walks", "paths", 3), ("input_0:paths", "paths", 3)):
        answer, card = _checked(app, flow, {"nodeId": node_id, "layer": name})
        assert (answer["layer"], card["lines"]) == (layer, lines)


def _two_networks(client, flow, *, edited, titles=("First walks", "Second walks"), ran=("walks", "more")) -> None:
    """A map of two views, one of each of two nodes' sidewalks, those of the
    circles in *edited* below a Map Editor each. The second has three lines.
    *ran* are those of the two nodes that ran."""
    views = [{"id": place, "layerRefs": [{"dataRef": f"input_{n}", "title": title, "selectFields": ["segment_id"]}]}
             for n, (place, title) in enumerate(zip(("left", "right"), titles))]
    nodes = [{"id": "more", "type": CODE, "title": "More sidewalks", "content": _content("more")},
             {"id": "both", "type": AUTARK, "title": "Both networks", "content": json.dumps({"map": views})}]
    edges = []
    for n, source in enumerate(("walks", "more")):
        if n in edited:
            nodes.append({"id": f"edits{n}", "type": EDITOR, "title": f"Edits {n}", "content": editor_code(key="segment_id")})
            edges.append((source, f"edits{n}"))
            source = f"edits{n}"
        edges.append((source, "both", "in" if n == 0 else f"in_{n}"))
    _join(flow, *nodes, edges=edges)
    for node, lines in (("walks", STREETS), ("more", STREETS[:3])):
        if node in ran:
            _played(client, flow, _walks(lines), node=node)


def _one_name_twice(client, flow) -> None:
    """Those two networks, each below a Map Editor that holds an edit, whose
    tables give themselves one name. No line of the first stops short."""
    noted = {"op": "set", "ids": ["s0"], "column": "note", "value": "seen"}
    _two_networks(client, flow, edited=(0, 1), ran=())
    _join(flow, content={node: editor_code(noted, key="segment_id") for node in ("edits0", "edits1")})
    sound = [[(0, 0), (100, 0), (200, 0)], [(100, 0), (100, 100)], [(0, 100), (100, 100), (200, 100)]]
    for node, lines in (("walks", sound), ("more", STREETS[:3])):
        table = _walks(lines)
        table.__dict__["metadata"] = {"name": "sidewalks", "layerType": "polylines"}
        _played(client, flow, table, node=node)


def test_a_map_of_two_map_editors_asks_for_the_layer_or_the_map_editor(app, client, flow):
    _two_networks(client, flow, edited=(0, 1))

    status, text, cards = _check(app, flow, {"nodeId": "both"})
    assert (status, text, cards) == ("refused", _message(
        "network.which-editor", node="Both networks", editors="Edits 0 (edits0), Edits 1 (edits1)"), [])

    for params in ({"nodeId": "both", "layer": "Second walks"}, {"nodeId": "edits1"}):
        answer, card = _checked(app, flow, params)
        assert (answer["nodeId"], answer["view"], answer["layer"], card["lines"]) == ("both", "right", "input_1", 3)
        assert answer["editor"] == {"nodeId": "edits1", "name": "Edits 1"}


def test_a_map_of_two_networks_no_map_editor_feeds_asks_for_the_layer(app, client, flow):
    _two_networks(client, flow, edited=())

    status, text, cards = _check(app, flow, {"nodeId": "both"})
    assert (status, text, cards) == ("refused", _message(
        "network.which-layer", node="Both networks", layers="'First walks', 'Second walks'"), [])

    answer, card = _checked(app, flow, {"nodeId": "both", "layer": "First walks"})
    assert (answer["view"], answer["layer"], card["lines"], answer["editor"]) == ("left", "input_0", 4, None)


@pytest.mark.parametrize("edited", [(0, 1), (0,), (1,)], ids=["two-map-editors", "the-first-below-one", "the-second-below-one"])
def test_a_title_that_layers_of_two_inputs_share_is_refused_before_either_is_read(app, client, flow, edited):
    """Each Map Editor's input is a read of its own, and so is what goes
    straight into the map. Each knows its layers alone, so the first of them
    would be taken for both."""
    _two_networks(client, flow, edited=edited, titles=("Walks", "Walks"))
    # A map is drawn once every node that feeds it ran, its Map Editors too.
    flow.sandbox["frames"].update({f"art-edits{n}": _walks() for n in edited})
    _record_as_saved(flow.key, flow.pid, {f"edits{n}": f"art-edits{n}" for n in edited})

    assert _check(app, flow, {"nodeId": "both", "layer": "Walks"}) == ("refused", _message(
        "network.which-layer", node="Both networks", layers="'input_0', 'input_1'"), [])
    assert flow.sandbox["asked"] == []

    answer, card = _checked(app, flow, {"nodeId": "both", "layer": "input_1"})
    editor = {"nodeId": "edits1", "name": "Edits 1"} if 1 in edited else None
    assert (answer["view"], answer["editor"], card["lines"]) == ("right", editor, 3)


def test_a_chip_of_a_layer_called_by_another_circles_number_is_that_layer(app, client, flow):
    """A Map Editor of two circles hands both on, as its ``input_0`` and
    ``input_1``, to the second circle of a map whose first has lines of its
    own: each chip of the map names one of the three."""
    layers = {"Alone": "[!! input_0 !!]", "Edited walks": "[!! input_1:input_0 !!]", "Edited lanes": "[!! input_1:input_1 !!]"}
    document = {"map": {"layerRefs": [
        {"dataRef": chip, "title": title, "selectFields": ["segment_id"]} for title, chip in layers.items()]}}
    _join(
        flow, {"id": "alone", "type": CODE, "content": _content("alone")}, {"id": "lanes", "type": CODE, "content": _content("lanes")},
        {"id": "two-edits", "type": EDITOR, "content": 'return curio_edit_features([input_0, input_1], [], key="segment_id")\n'},
        {"id": "three", "type": AUTARK, "content": json.dumps(document)},
        edges=[("walks", "two-edits"), ("lanes", "two-edits", "in_1"), ("alone", "three"), ("two-edits", "three", "in_1")])
    for node, lines in (("walks", STREETS), ("lanes", STREETS[:3]), ("alone", STREETS[:2])):
        _played(client, flow, _walks(lines), node=node)

    checked = {title: _checked(app, flow, {"nodeId": "three", "layer": title}) for title in layers}

    assert {title: (answer["layer"], card["lines"]) for title, (answer, card) in checked.items()} == {
        "Alone": ("input_0", 2), "Edited walks": ("input_1_input_0", 4), "Edited lanes": ("input_1", 3)}


def test_below_a_data_pool_the_check_reads_the_layers_the_map_draws_by_the_names_it_gives_them(app, client, flow):
    """The table with no rows that the pool gathers first keeps its number, so
    the map calls the two after it input_1 and input_2, whether a Map Editor
    feeds it or the pool does."""
    both = {"map": {"layerRefs": [{"dataRef": f"input_{n}", "selectFields": ["segment_id"]} for n in (1, 2)]}}
    _join(
        flow, {"id": "bare", "type": CODE, "content": _content("bare")}, {"id": "more", "type": CODE, "content": _content("more")},
        {"id": "pool", "type": "curio.builtin/data-pool", "content": ""},
        {"id": "pool-edits", "type": EDITOR, "content": editor_code(key="segment_id")},
        {"id": "edited", "type": AUTARK, "content": json.dumps(both)}, {"id": "straight", "type": AUTARK, "content": json.dumps(both)},
        edges=[("bare", "pool"), ("walks", "pool", "in_1"), ("more", "pool", "in_2"), ("pool", "pool-edits"),
               ("pool-edits", "edited"), ("pool", "straight")])
    for node, lines in (("bare", []), ("walks", STREETS), ("more", STREETS[:3])):
        _played(client, flow, _walks(lines), node=node)

    checked = {(node, layer): _checked(app, flow, {"nodeId": node, "layer": layer})
               for node in ("edited", "straight") for layer in ("input_1", "input_2")}

    assert {asked: (answer["layer"], card["lines"]) for asked, (answer, card) in checked.items()} == {
        (node, layer): (layer, lines) for node in ("edited", "straight") for layer, lines in (("input_1", 4), ("input_2", 3))}


def test_a_fix_is_asked_of_the_very_lines_the_check_reads(app, client, flow):
    """``network.check`` and ``network.fix`` find the network a call names in
    one place (``networks.named_by``, ``networks.find``). Of the two Map
    Editors that feed one map both take the same, on one stored output, and
    neither takes a call that may mean either. A tool with words of its own
    for a refusal of the sandbox has them said."""
    from flask import g

    from utk_curio.backend.app.agents.application import networks
    from utk_curio.backend.app.collaboration import dataflow_docs

    _two_networks(client, flow, edited=(0, 1))
    spec = dataflow_docs.read(flow.key, flow.pid)
    loop_ctx = {"asker": flow.alice, "target": None, "attachment_id": "network-fixer-1"}
    second = {"layer": "Second walks"}

    def snapped(line: str) -> dict:
        return {"fix": {**second, "by": "Network Fixer", "fixes": [{"fix": "snap", "line": line, "to": "s2"}]}}

    def found(named, asked):
        return networks.find(flow.key, flow.pid, loop_ctx, spec, named, asked, words=lambda feed, code, meta: (
            f"{feed.node_id}, {code}: {meta['fixes'][0]['why']}" if code == "misfit" else None))

    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens['alice']}"}):
        g.user = flow.alice
        try:
            named = networks.named_by(flow.key, flow.pid, loop_ctx, spec, {"nodeId": "both", **second})
            taken = [found(named, asked) for asked in ({"check": second}, snapped("s1"))]
            with pytest.raises(networks.Refused) as misfit:
                found(named, snapped("s9"))
            with pytest.raises(networks.Refused) as either:
                networks.named_by(flow.key, flow.pid, loop_ctx, spec, {"nodeId": "both"})
        finally:
            g.pop("user", None)

    assert [(one.feed.node_id, one.editor, one.results.kind, one.answer["layer"]) for one in taken] == [
        ("edits1", "Edits 1", "last", "input_1")] * 2
    assert taken[1].answer["editor"] == {"layer": "input_0", "key": "segment_id", "crs": "EPSG:4326", "made": False}
    assert len({tuple(asked["names"]) for asked in flow.sandbox["asked"]}) == 1
    assert misfit.value.text == "edits1, misfit: no-line"
    assert either.value.text == _message(
        "network.which-editor", node="Both networks", editors="Edits 0 (edits0), Edits 1 (edits1)")


# ── refusals ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("params, message_id, named", [
    ({}, "tools.no-node-id", {}),
    ({"nodeId": "gone"}, "tools.node-not-in-spec", {"node_id": "'gone'"}),
    ({"nodeId": "chart"}, "network.not-a-map", {"node": "Walks chart"}),
    ({"nodeId": "map", "nodes": ["map"]}, "network.unknown-params",
     {"keys": "nodeId, layer, key, tolerance, kind, from", "unknown": "nodes"}),
    ({"nodeId": "map", "layer": 0}, "network.name-not-text", {"name": "layer"}),
    ({"nodeId": "map", "key": " "}, "network.name-not-text", {"name": "key"}),
    ({"nodeId": "map", "tolerance": 25}, "network.bad-tolerance", {"least": 0.5, "most": 10}),
    ({"nodeId": "map", "tolerance": "3"}, "network.bad-tolerance", {"least": 0.5, "most": 10}),
    ({"nodeId": "map", "kind": "gap"}, "network.bad-kind", {"kinds": "end, crossing, touch, duplicate, part"}),
    ({"nodeId": "map", "from": 0}, "network.bad-from", {}),
    ({"nodeId": "map", "layer": "Streets"}, "network.no-layer",
     {"node": "Walks map", "layer": "Streets", "layers": "'Sidewalks'"}),
], ids=["no-node", "a-node-that-is-not-there", "a-chart", "a-field-it-does-not-take", "a-layer-by-its-place",
        "an-empty-key", "too-far", "metres-as-text", "a-kind-it-does-not-find", "from-0", "a-layer-it-does-not-draw"])
def test_a_call_the_model_can_fix_is_refused_saying_what_to_give(app, client, flow, params, message_id, named):
    _played(client, flow)

    assert _check(app, flow, params) == ("refused", _message(message_id, **named), [])


@pytest.mark.parametrize("edited, ran", [((0,), ("walks",)), ((0, 1), ("more",)), ((0, 1), ())],
                         ids=["the-maps-own-input-never-ran", "the-first-map-editors-input-never-ran", "nothing-ran"])
def test_a_name_the_map_gives_no_layer_is_told_those_it_gives_whatever_never_ran(app, client, flow, edited, ran):
    """An agent that wrote ``Input_0`` for ``input_0`` was told that the server
    holds no output of what feeds the map, and to have its nodes run. What
    never ran is still told for a layer that it brings."""
    _two_networks(client, flow, edited=edited, ran=ran)

    assert _check(app, flow, {"nodeId": "both", "layer": "Input_0"}) == ("refused", _message(
        "network.no-such-layer", node="Both networks", layer="Input_0", layers="'First walks', 'Second walks'"), [])
    if "walks" not in ran:
        assert _check(app, flow, {"nodeId": "both", "layer": "First walks"}) == (
            "error", _message("network.no-input", node="Edits 0", above="Sidewalks"), [])
    if edited == (0,):
        assert _check(app, flow, {"nodeId": "both", "layer": "Second walks"}) == (
            "error", _message("network.no-input", node="Both networks", above="Edits 0, More sidewalks"), [])


def test_a_layer_called_by_a_name_of_its_own_is_refused_for_what_is_wrong_with_it(app, client, flow):
    """The map's document knows neither table by the name it gives itself, and
    both give the same one: the call means the first, whose reason is told."""
    _one_name_twice(client, flow)

    assert _checked(app, flow, {"nodeId": "both", "layer": "sidewalks"})[0]["editor"]["nodeId"] == "edits0"
    assert _check(app, flow, {"nodeId": "both", "layer": "sidewalks", "key": "nope"}) == ("refused", _message(
        "network.no-key-column", key="nope", columns=_message("network.columns-that-do", columns="segment_id")), [])


@pytest.mark.parametrize("columns, params, message_id, named", [
    ({}, {"key": "note"}, "network.key-shared", {"key": "note", "count": "4", "lines": "4"}),
    ({}, {"key": "nope"}, "network.no-key-column", {"key": "nope"}),
    ({"osm": ["a", None, "c", "d"]}, {"key": "osm"}, "network.key-empty", {"key": "osm", "count": "1"}),
    ({"osm": ["a", "b" * 300, "c", "d"]}, {"key": "osm"}, "network.key-too-long",
     {"key": "osm", "count": "1", "most": 256}),
], ids=["shared", "not-a-column", "empty", "too-long"])
def test_a_column_that_does_not_name_each_line_is_refused_with_those_that_do(
    app, client, flow, columns, params, message_id, named,
):
    _played(client, flow, _walks(**columns))

    assert _check(app, flow, {"nodeId": "map", **params}) == ("refused", _message(
        message_id, columns=_message("network.columns-that-do", columns="segment_id"), **named), [])


def test_with_no_column_named_anywhere_the_call_asks_for_one(app, client, flow):
    """Neither the map's layer nor a Map Editor names a column. Twelve that
    would do are named, then how many more; with none, the node that makes the
    lines must give them ids."""
    layer = {"dataRef": "input_0", "title": "Walks"}
    _join(flow, content={"plain": json.dumps({"map": {"layerRefs": [layer]}})})
    mine = _played(client, flow, _walks(**{f"c{n:02}": [f"{n}-{row}" for row in range(4)] for n in range(15)}))

    named = _message("view-select.and-more", more="4", values=", ".join(["segment_id", *(f"c{n:02}" for n in range(11))]))
    assert _check(app, flow, {"nodeId": "plain"}) == ("refused", _message(
        "network.no-key", columns=_message("network.columns-that-do", columns=named)), [])
    assert _answer(app, flow, {"nodeId": "plain", "key": "c03"})["key"] == "c03"

    flow.sandbox["frames"][mine] = _walks().drop(columns="segment_id")
    assert _check(app, flow, {"nodeId": "plain"}) == (
        "refused", _message("network.no-key", columns=_message("network.no-column-does")), [])


def _areas() -> "object":
    """The sidewalks as the areas they cover."""
    walks = _walks()
    return walks.set_geometry([shape.buffer(1e-5) for shape in walks.geometry], crs="EPSG:4326")


@pytest.mark.parametrize("make, message_id", [
    (lambda: _walks().set_crs(None, allow_override=True), "network.no-coordinate-system"),
    (lambda: _walks().to_crs("EPSG:32616").set_crs("EPSG:4326", allow_override=True), "network.misplaced"),
    (_areas, "network.no-lines"),
], ids=["no-coordinate-system", "a-wrong-coordinate-system", "areas"])
def test_lines_that_cannot_be_measured_and_no_lines_at_all_say_so(app, client, flow, make, message_id):
    _played(client, flow, make())

    assert _check(app, flow, {"nodeId": "map"}) == ("error", _message(message_id, node="Walks map"), [])


def test_a_network_past_what_a_check_takes_says_its_size_and_the_bounds(app, client, flow, monkeypatch):
    from utk_curio.sandbox.reads import networks as read

    monkeypatch.setattr(read, "MOST_LINES", 3)
    _played(client, flow)

    assert _check(app, flow, {"nodeId": "map"}) == ("error", _message(
        "network.too-large", node="Walks map", lines="4", corners="9", most_lines="3",
        most_corners=f"{read.MOST_CORNERS:,}"), [])


@pytest.mark.parametrize("status, code, message_id, named", [
    (422, "too-dense", "network.too-dense", {"node": "Walks map"}),
    (503, "runner-unavailable", "network.read-failed", {"node": "Walks map", "status": 503}),
    (400, "too-large", "network.read-failed", {"node": "Walks map", "status": 400}),
    (404, "not-found", "network.no-input", {"node": "Mend the walks", "above": "Sidewalks"}),
])
def test_a_read_the_sandbox_does_not_make_says_why(app, client, flow, status, code, message_id, named):
    mine = _played(client, flow)
    flow.sandbox["answers"][mine] = (status, {"error": code, "message": "not said to the model"})

    assert _check(app, flow, {"nodeId": "map"}) == ("error", _message(message_id, **named), [])


def test_edits_that_cannot_be_read_are_not_passed_over(app, client, flow):
    """The lines the map shows are not known then, so none is checked in their
    place, and the words name the Map Editor and what is wrong with it."""
    from utk_curio.backend.app.agents.domain import map_edits

    _played(client, flow)
    unread = "return curio_edit_features(input_0, drawn_here())\n"
    _join(flow, content={"edits": unread})
    assert _check(app, flow, {"nodeId": "map"}) == ("error", _message(
        "network.unreadable-editor", editor="Mend the walks", problem=map_edits.read(unread)["problem"]), [])
    assert flow.sandbox["asked"] == []

    fails = {"op": "set", "ids": ["s1"], "column": "geometry", "value": 1}
    _join(flow, content={"edits": editor_code(fails, key="segment_id")})
    status, text, cards = _check(app, flow, {"nodeId": "map"})
    assert (status, cards) == ("error", [])
    assert text.startswith(_message("network.edits-failed", editor="Mend the walks", why="Map Editor: ")), text


def test_with_nothing_on_the_server_to_read_it_says_what_to_run(app, client, flow):
    """No run of alice's made the lines yet; a map nothing feeds; and a map
    below one that loads its own data, which only a browser holds."""
    _join(flow, {"id": "below", "type": AUTARK, "title": "Below the parks", "content": json.dumps(WALKS)},
          edges=[("parks", "below")])

    assert _check(app, flow, {"nodeId": "map"}) == (
        "error", _message("network.no-input", node="Mend the walks", above="Sidewalks"), [])
    assert _check(app, flow, {"nodeId": "plain"}) == (
        "error", _message("network.no-input", node="Plain map", above="Sidewalks"), [])
    assert _check(app, flow, {"nodeId": "parks"}) == ("error", _message("network.nothing-feeds", node="Parks map"), [])
    assert _check(app, flow, {"nodeId": "below"}) == (
        "error", _message("network.browser-only", node="Below the parks"), [])
    assert flow.sandbox["asked"] == []


# ── whose results ────────────────────────────────────────────────────────────

def test_the_last_lines_are_checked_for_the_owner_and_an_editor_whoever_ran_them(app, client, flow):
    """bob ran the sidewalks, three of them, so his agent and alice's check
    those; once alice ran them after, both check her four."""
    his = _played(client, flow, _walks(STREETS[:3]), who="bob")
    of_his = [_checked(app, flow, {"nodeId": "map"}, who=who) for who in ("bob", "alice")]
    hers = _played(client, flow)
    of_hers = [_checked(app, flow, {"nodeId": "map"}, who=who) for who in ("bob", "alice")]

    assert [(answer["summary"].endswith(" Checked on the dataflow's last results."), card["lines"])
            for answer, card in of_his + of_hers] == [(True, 3)] * 2 + [(True, 4)] * 2
    alices, bobs = str(flow.alice.id), str(flow.bob.id)
    assert [(asked["names"], asked["account"]) for asked in flow.sandbox["asked"]] == [
        ([his], bobs), ([his], bobs), ([hers], alices), ([hers], alices)]


def test_lines_the_owner_and_an_editor_ran_are_read_for_the_editors_account(app, client, flow):
    """Both inputs of a map come in one read. alice ran the first walks and
    bob the second, so it is made for his account, with the files of hers,
    and never for hers."""
    _two_networks(client, flow, edited=())
    _played(client, flow, _walks(STREETS[:3]), who="bob", node="more")

    for who in ("alice", "bob"):
        assert _checked(app, flow, {"nodeId": "both", "layer": "First walks"}, who=who)[1]["lines"] == 4

    alices, bobs = str(flow.alice.id), str(flow.bob.id)
    assert [(asked["account"], {*asked["owners"], bobs}) for asked in flow.sandbox["asked"]] == [
        (bobs, {alices, bobs})] * 2


def test_lines_a_saved_key_of_an_editors_made_give_way_to_the_saved_output(app, client, flow, monkeypatch):
    """Everyone in the dataflow reads the card and the agent's words, so the
    lines a key bob saved made, which he alone reads, are not checked. With no
    saved output he is told why."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    _played(client, flow, _walks(STREETS[:3]), who="bob")
    assert _check(app, flow, {"nodeId": "map"}, who="bob") == (
        "error", _message("network.private-no-saved", name="Bob", owner="Alice"), [])
    assert flow.sandbox["asked"] == []

    _record_as_saved(flow.key, flow.pid, {"walks": "art-saved"})
    flow.sandbox["frames"]["art-saved"] = _walks()
    answer, card = _checked(app, flow, {"nodeId": "map"}, who="bob")
    assert card["lines"] == 4
    assert answer["summary"].endswith(" Checked on the dataflow's saved output.")
    assert [asked["names"] for asked in flow.sandbox["asked"]] == [["art-saved"]]


# ── a turn ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def script(monkeypatch):
    replies = _Script()
    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", replies)
    return replies


def _signed_in(flow, who="alice") -> dict:
    return {"Authorization": f"Bearer {flow.tokens[who]}"}


def _attached(client, flow) -> str:
    """The Network Fixer, attached to the canvas of alice's dataflow."""
    installed = client.post(f"/api/agents/projects/{flow.pid}/install", json={"coord": FIXER}, headers=_signed_in(flow))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    made = client.post(f"/api/agents/projects/{flow.pid}/attachments", headers=_signed_in(flow),
                       json={"coord": FIXER, "target": {"kind": "canvas"}})
    return made.get_json()["attachmentId"]


def _turn(client, flow, script, attachment_id, *replies, who="alice") -> dict:
    """A turn of the Network Fixer *who* asks, whose model answers *replies*:
    text, or a call as ``(tool, params)``."""
    script.calls.clear()
    script.replies[:] = [reply if isinstance(reply, str) else "```curio.v1\n" + json.dumps(
        {"toolRequest": {"tool": reply[0], "params": reply[1]}}) + "\n```" for reply in replies]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{attachment_id}/run", headers=_signed_in(flow, who),
                      json={"message": "Check the walks."})
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran.get_json()


def test_the_network_fixers_turn_keeps_the_card_and_its_next_turn_reads_it_as_one_line(client, flow, script):
    """The card is in the turn alice reads and in the conversation kept, once
    however often the turn makes the call. The next turn's model reads the
    call and the counts, and that no place was kept."""
    attached = _attached(client, flow)
    _played(client, flow)
    call = ("network.check", {"nodeId": "map"})

    body = _turn(client, flow, script, attached, call, call, "One end stops short.")

    [card] = [part for part in body["content"] if part["type"] == "networkCheck"]
    assert (card["nodeId"], card["lines"], card["counts"]) == ("map", 4, ONE_END)
    session = client.get(f"/api/agents/projects/{flow.pid}/attachments/{attached}/session", headers=_signed_in(flow))
    kept = [part for part in session.get_json()["turns"][-1]["content"] if part["type"] == "networkCheck"]
    assert kept == [card]

    _turn(client, flow, script, attached, "Select them and I will look.")
    _config, messages = script.calls[-1]
    asked = json.dumps({"nodeId": "map", "layer": "input_0", "key": "segment_id", "tolerance": 3})
    line = _message("network.checked-in-an-earlier-turn", call=asked, open_ends=0,
                    found="1 problem in 2 of the 4 lines (ends that stop short: 1)")
    assert [message["role"] for message in messages if line in (message.get("content") or "")] == ["assistant"]


def test_a_map_no_map_editor_feeds_says_so_beside_what_never_ran_to_an_agent_that_mends(client, flow, script):
    """Told only to have the sidewalks run, the Network Fixer promised to mend
    them then, which network.fix refuses: no Map Editor feeds the plain map. It
    is told both. The map below a Map Editor needs the run alone, and a map of
    areas, once they ran, has no lines to mend. An agent that does not hold
    network.fix is told of the run alone too
    (:func:`test_with_nothing_on_the_server_to_read_it_says_what_to_run`)."""
    attached = _attached(client, flow)

    def told(node_id: str) -> str:
        _turn(client, flow, script, attached, ("network.check", {"nodeId": node_id}), "Run the sidewalks first.")
        _config, messages = script.calls[-1]
        [said] = [message["content"] for message in messages
                  if str(message.get("content") or "").startswith("[tool result] network.check: error\n")]
        return said.split("\n", 1)[1]

    run_first = _message("network.no-input", node="Plain map", above="Sidewalks")
    plain = told("plain")
    assert plain.startswith(run_first), plain
    also = plain[len(run_first):]
    assert "network.fix" in also and "Map Editor" in also and "Plain map" in also, plain
    assert told("map") == _message("network.no-input", node="Mend the walks", above="Sidewalks")
    _played(client, flow, _areas())
    assert told("plain") == _message("network.no-lines", node="Plain map")


def test_the_evaluations_walks_hold_the_problems_its_golden_answer_names(app, client, flow, script):
    """The first evaluation of the skill network-fixes, made with the tools.
    Before Walks runs, the check says to run it. After it, the golden answer
    selects by the problems, at the check's tolerance, and the lines its change
    holds are those the problems name. Its reply counts them, and its change
    and its card are the ones the selection leaves."""
    from utk_curio.backend.app.agents.evaluation import grader_truth, skill_evals
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.tools import skill_eval_worker

    [evals] = [found for found in skill_evals.shipped_evals() if found.name == "network-fixes"]
    golden = grader_truth.read(evals).golden(1)
    walks = _park_walks(client, flow)
    assert _check(app, flow, {"nodeId": "walks-map"}) == (
        "error", _message("network.no-input", node="Walks, mended", above="Walks"), [])

    _played(client, flow, walks)
    answer, card = _checked(app, flow, {"nodeId": "walks-map"})
    lines: set = set()
    for problem in answer["problems"]:
        lines |= {*problem.get("lines", []), *(problem[name] for name in ("line", "to") if name in problem and (
            problem["kind"], name) != ("part", "to"))}
    [selected] = [call["arguments"] for call in golden.calls if call["tool"] == "view.select"]
    assert selected == {"nodeId": "walks-map", "layer": answer["layer"], "problems": {"tolerance": answer["tolerance"]}}
    [map_node] = golden.changes["changed"]["nodes"]["changed"]
    assert map_node["changes"]["metadata.sharedSelections"]["after"]["*"]["values"] == sorted(lines)
    assert [int(count) for count in re.findall(r"^- (\d+) ", golden.reply, re.M)] == list(card["counts"].values())
    assert f" {sum(card['counts'].values())} places in all" in golden.reply
    assert f"\n{card['openEnds']} more ends lie near no other walk" in golden.reply

    attached = _attached(client, flow)
    before = json.loads(json.dumps(dataflow_docs.live(flow.key, flow.pid)))
    body = _turn(client, flow, script, attached, ("network.check", {"nodeId": "walks-map"}), ("view.select", selected),
                 golden.reply)

    assert skill_evals.change_cards(body["content"]) == golden.changes["cards"]
    changes = [skill_eval_worker._dataflow_changes(before, dataflow_docs.live(flow.key, flow.pid)),
               json.loads(json.dumps(golden.changes["changed"]))]
    for changed in changes:
        [node] = changed["nodes"]["changed"]
        for made_anew in ("attachmentId", "changeId", "at", "asker"):
            del node["changes"]["metadata.sharedSelections"]["after"]["*"][made_anew]
    assert changes[0] == changes[1]


def test_an_agent_without_the_tool_is_refused_and_reads_nothing(app, client, flow):
    from flask import g

    from utk_curio.backend.app.agents.application import tool_rounds

    _played(client, flow)
    loop_ctx = {"granted": set(), "asker": flow.alice, "attachment_id": "other-1", "target": {"kind": "canvas"}}
    request = {"tool": "network.check", "params": {"nodeId": "map"}}
    minted: list = []
    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens['alice']}"}):
        g.user = flow.alice
        try:
            status, _text = tool_rounds._execute_tool_request(flow.key, flow.pid, loop_ctx, request, [], minted)
        finally:
            g.pop("user", None)

    assert (status, minted, flow.sandbox["asked"]) == ("refused", [], [])

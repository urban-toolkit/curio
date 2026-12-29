"""A call of a package's tool that changes the dataflow, from the agent's request to its Undo.

alice's dataflow is the one of ``test_package_tool_calls.py``, with an agent
that changes dataflows on its canvas; bob is an editor she invited. Beside the
four streets its sidewalks hold three stubs. The test package takes short lines
out (``drop-short``), sets a widget to a count (``set-to-count``) and selects
short lines (``pick-short``). A test that needs a function to give something
else writes one over it in alice's copy of the package (:func:`_as`). The
sandbox is a fake, but for what it answers, which its own code makes.

- **Edits of a map's lines** go into the list of the Map Editor that feeds the
  map, as one change with a row and an Undo for each. **Settings** are set in
  the node the call names, and **rows** selected in the view it names. The card
  of each names the package.
- **A change of anything else** is refused whole, and the dataflow stays as it
  was. So is one of a map no Map Editor feeds, whose card says what to do.
- **Who asks**, and what **others do** while the tool works.
- **What the function is told** of the Map Editor and of its message so far,
  and the **save**, which Curio makes by itself.
"""
from __future__ import annotations

import json
import shutil
import textwrap
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.application import run_tools, tools
from utk_curio.backend.app.agents.domain import agent_text, builtin
from utk_curio.backend.tests._support import tools_test_package as line_tools
from utk_curio.backend.tests.test_agents._map_networks import editor_code
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account
from utk_curio.backend.tests.test_agents.test_network_check import (  # noqa: F401 - flow, sandbox and script are fixtures
    ALICE_KEY,
    CHIP,
    CODE,
    EDGES,
    FIXER,
    NOTE,
    STREETS,
    _attached,
    _join,
    _nodes,
    _played,
    _shape,
    _signed_in,
    _turn,
    _two_networks,
    _walks,
    flow,
    sandbox,
    script,
)
from utk_curio.backend.tests.test_agents.test_network_fix import (
    _cards_in_the_chat,
    _changes,
    _opened,
    _undo,
    _while_it_waits,
)
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _record_as_saved, _Reply
from utk_curio.backend.tests.test_agents.test_package_tool_calls import (  # noqa: F401 - answered and used are fixtures
    TEETH,
    UNDER,
    _contracts,
    _uses,
    _words,
    answered,
    used,
)
from utk_curio.backend.tests.test_agents.test_skill_runs import _attach
from utk_curio.backend.tests.test_agents.test_view_select import VA, _held

DROP, SET, PICK = line_tools.DROP_SHORT, line_tools.SET_TO_COUNT, line_tools.PICK_SHORT
#: The Map Editor's name.
NAME = "Mend the walks"
#: The four streets, then stubs of 3, 4 and 2 m: ``s4`` to ``s6``.
STUBBED = [*STREETS, [(300, 0), (300, 3)], [(310, 0), (310, 4)], [(320, 0), (320, 2)]]
#: A call that takes the three out.
STUBS = {"nodeId": "map", "under": 5}
#: A number a person sets on a node.
MOST = {"name": "most", "type": "number", "label": "Most", "default": 2}
#: An edit a person made.
HERS = {"op": "set", "ids": ["s0"], "column": "note", "value": "seen", "label": "Checked"}
#: Cuts each line *keep* names in two at its middle.
HALVES = '''
    def drop_short(lines, under, keep=()):
        from shapely.geometry import mapping
        from shapely.ops import substring

        changes = []
        for name in keep:
            [place] = lines.find(name)
            line, line_id = lines.table.geometry.iloc[place], lines.ids[place]
            half = line.length / 2
            changes.append({"title": f"Cut {name} in two", "label": "cut", "edits": [
                {"op": "geometry", "ids": [line_id], "geometry": mapping(substring(line, 0, half))},
                {"op": "add", "id": next(lines.new_ids), "from": line_id,
                 "geometry": mapping(substring(line, half, line.length))}]})
        return {"title": "Lines of {node} cut", "summary": "Cut in two.", "changes": changes}
'''


@pytest.fixture()
def changing(client, used, monkeypatch, tmp_path):  # noqa: F811 - a fixture's name
    """alice's dataflow with an agent that changes dataflows on its canvas.
    The rows of a chart are found by the sandbox's own read."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.sandbox.reads import matches

    others = output_reads.sandbox_request

    def reply(method, path, **kwargs):
        if path != "/output-match":
            return others(method, path, **kwargs)
        frame = used.sandbox["frames"][kwargs["params"]["fileName"]]
        return _Reply(matches.matched(frame, kwargs["json"]["match"], str(tmp_path)))

    monkeypatch.setattr(output_reads, "sandbox_request", reply)
    used.att = _attached(client, used)
    return used


def _as(flow, source: str) -> None:  # noqa: F811
    """The functions *source* defines, in place of those of their names in
    alice's copy of the package."""
    from utk_curio.backend.app.packages.repositories.store import package_dir

    module = package_dir(flow.key, line_tools.LINE_TOOLS) / "sources" / "line_tools" / "__init__.py"
    module.write_text(f"{module.read_text(encoding='utf-8')}\n\n{textwrap.dedent(source)}", encoding="utf-8")


def _gives(function: str, answer: dict) -> str:
    """The source of a *function* that gives *answer*, whatever it is handed."""
    return f"def {function}(*_handed, **_asked):\n    return {answer!r}\n"


def _asking(flow, who="alice") -> dict:  # noqa: F811
    """What a turn of the agent asked by *who* tells its calls."""
    contracts, granted = _contracts(flow, who, builtin.get_builtin_manifest(FIXER))
    person = getattr(flow, who)
    return {"granted": granted, run_tools.CONTRACTS: contracts, "asker": person, "asker_id": person.id,
            "attachment_id": flow.att, "session_id": "its-chat", "target": {"kind": "canvas"}}


def _calls(app, flow, tool, params, who="alice", turn=None, record=None) -> tuple:  # noqa: F811
    """``(status, text, parts)`` of a call of *tool* in a turn asked by *who*:
    *turn*, else one of its own. *record* takes what the turn's record keeps of
    the call."""
    from flask import g

    from utk_curio.backend.app.agents.application import tool_rounds

    parts: list = []
    with app.test_request_context(headers=_signed_in(flow, who)):
        g.user = getattr(flow, who)
        try:
            status, text = tool_rounds._execute_tool_request(
                flow.key, flow.pid, turn if turn is not None else _asking(flow, who),
                {"tool": tool, "params": params}, record if record is not None else [], parts)
        finally:
            g.pop("user", None)
    return status, str(text), parts


def _landed(app, flow, tool, params, **asked) -> dict:  # noqa: F811
    """The card of a call that lands."""
    status, text, parts = _calls(app, flow, tool, params, **asked)
    assert status == "applied", text
    [card] = parts
    return card


def _dataflow(flow) -> dict:  # noqa: F811
    """alice's dataflow as it is now, with the changes its agents keep."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    return json.loads(json.dumps(dataflow_docs.live(flow.key, flow.pid)["dataflow"]))


def _refused(app, flow, tool, params, said, **asked) -> None:  # noqa: F811
    """The call is refused with *said*. It shows no card, and the dataflow
    stays as it was."""
    before = _dataflow(flow)

    assert _calls(app, flow, tool, params, **asked) == ("refused", said, [])

    assert _dataflow(flow) == before


def _node(flow, node_id="edits") -> dict:  # noqa: F811
    [node] = [node for node in _dataflow(flow)["nodes"] if node["id"] == node_id]
    return node


def _settings(flow, node_id="edits") -> dict:  # noqa: F811
    """What the Map Editor's code holds, as the node reads it."""
    from utk_curio.backend.app.agents.domain import map_edits

    return map_edits.read(_node(flow, node_id)["content"])["settings"]


def _edits(flow, node_id="edits") -> list:  # noqa: F811
    return _settings(flow, node_id).get("edits") or []


def _outside(tool, why) -> str:
    return _words("package-tool.outside", tool=tool, package="Line Tools", why=why)


def _summed(client, flow, widget=MOST, **columns) -> None:  # noqa: F811
    """A node with a *widget* joins alice's dataflow and gives the seven
    sidewalks."""
    _join(flow, {"id": "sum", "type": CODE, "content": _content("sum"), "title": "Sum", "metadata": {"widgets": [widget]}})
    _played(client, flow, _walks(STUBBED, **columns), node="sum")


def _keyed(flow) -> tuple:  # noqa: F811
    """``(ids, shown, value)``: the seven sidewalks' ids, whose fifth holds a
    key alice saved, that id as people read it, and the key."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(flow.alice), name, host, value, "query:key")
    return (["s0", "s1", "s2", "s3", f"https://{host}/s4?key={value}", "s5", "s6"],
            f"https://{host}/s4?key=«redacted:{name}»", value)


# ── edits of a map's lines ───────────────────────────────────────────────────

def test_what_a_tool_takes_out_of_a_map_lands_as_one_change_with_its_card(app, client, changing):
    """In the list of the Map Editor, after what a person put there, under the
    agent's name. The model reads the function's summary, where the change
    shows, how it is undone, what the function says last, and what it left."""
    _join(changing, content={"edits": editor_code(HERS, key="segment_id")})
    _played(client, changing, _walks(STUBBED))

    status, text, parts = _calls(app, changing, DROP, {**STUBS, "keep": ["s4"]})

    assert status == "applied", text
    assert json.loads(text) == {
        "summary": " ".join(["2 of 2 lines shorter than 5 metres taken out.", _words("network-fix.landed"),
                             _words("network-fix.drawn-already", nodes="Walks map"),
                             "Taken out for this message so far: 2 of 7 lines."]),
        "left": [{"lines": ["s4"], "why": "kept, as asked"}]}
    [card], titles = parts, ["Took out s5", "Took out s6"]
    assert card == {
        "type": "change", "changeId": card["changeId"], "kind": "network", "tool": DROP, "package": "Line Tools",
        "title": "2 short lines taken out of {node}", "summary": f"2 short lines taken out of {NAME}",
        "status": "applied", "nodeId": "edits",
        "lines": [*titles, agent_text.message("network-fix.line-left", lines="s4", why="kept, as asked")],
        "network": {"by": "Network Fixer", "edits": 2, "left": [{"lines": ["s4"], "why": "kept, as asked"}],
                    "fixes": [{"n": n, "title": title, "status": "applied"} for n, title in enumerate(titles, start=1)]}}
    assert _edits(changing) == [HERS, *(
        {"op": "remove", "ids": [line], "label": "Network Fixer, short"} for line in ("s5", "s6"))]
    [change] = _changes(changing)
    assert (change["changeId"], change["tool"], change["nodeId"]) == (card["changeId"], DROP, "edits")


def test_a_part_of_a_line_a_tool_adds_takes_the_values_of_the_line(app, client, changing):
    """They go from the data into the node's code alone, and the chat names
    the lines by their ids. A column of lists, which an edit cannot hold, is
    named."""
    _as(changing, HALVES)
    _played(client, changing, _walks(tags=[["a"]] * 4))

    status, text, parts = _calls(app, changing, DROP, {**STUBS, "keep": ["s0", "s2"]})

    assert status == "applied", text
    redrawn, added, _redrawn, other = _edits(changing)
    assert (redrawn["op"], redrawn["ids"], added["op"], added["id"], other["id"]) == (
        "geometry", ["s0"], "add", "new-11", "new-12")
    assert added["values"] == {"note": NOTE} and redrawn["crs"] == added["crs"] == "EPSG:4326"
    assert json.loads(text)["summary"].startswith(
        f"Cut in two. {_words('network-fix.columns-left', columns='tags')} {_words('network-fix.landed')}")
    [change] = _changes(changing)
    assert [(fix["title"], fix["added"], fix["redrew"]) for fix in change["fixes"]] == [
        ("Cut s0 in two", ["new-11"], ["s0"]), ("Cut s2 in two", ["new-12"], ["s2"])]
    said = json.dumps([text, parts, change])
    assert NOTE not in said and "coordinates" not in said


def test_a_change_goes_into_the_map_editor_of_the_layer_the_call_names(app, client, changing):
    _two_networks(client, changing, edited=(0, 1))

    card = _landed(app, changing, DROP, {"nodeId": "both", "layer": "Second walks", "under": 99})

    assert (card["nodeId"], card["summary"]) == ("edits1", "1 short lines taken out of Edits 1")
    assert [edit["ids"] for edit in _edits(changing, "edits1")] == [["s1"]] and _edits(changing, "edits0") == []


def test_a_change_reaches_the_canvas_the_history_and_the_next_turn(client, changing, script):  # noqa: F811
    """bob asks. The agent's state says it writes the node's code, a canvas no
    doc binds takes the code from the turn's stream, the history names the
    change after both, and the next turn's model reads the card as one line."""
    _record_as_saved(changing.key, changing.pid, {"walks": "art-saved"})
    changing.sandbox["frames"]["art-saved"] = _walks(STUBBED)

    body = _turn(client, changing, script, changing.att, (DROP, STUBS), "Three stubs are out.", who="bob")

    [card] = [part for part in body["content"] if part["type"] == "change"]
    [landed] = body["changes"]
    assert (landed["tool"], landed["writing"]["editing"], landed["writing"]["writes"]) == (DROP, "edits", "code")
    assert landed["canvas"] == {"kind": "node-content-applied", "nodeId": "edits", "content": _node(changing)["content"],
                                "agent": "Network Fixer"}
    versions = client.get(f"/api/projects/{changing.pid}/history", headers=_signed_in(changing, "bob")).get_json()["versions"]
    assert versions[-1]["what"] == "Network Fixer, asked by Bob"
    _config, messages = script.calls[-1]
    assert messages[-1]["content"].startswith(f'[tool result] {DROP}: applied\n{{"summary": "3 of 3 lines ')

    _turn(client, changing, script, changing.att, "They are out.")
    _config, messages = script.calls[-1]
    line = f"[{card['summary']}: Took out s4; Took out s5; Took out s6]"
    assert [message["role"] for message in messages if line in (message.get("content") or "")] == ["assistant"]


def test_a_later_turn_reads_the_line_a_function_gives_in_place_of_each_change(client, changing, script):  # noqa: F811
    """And how many of them were undone since. An Undo names each by the
    number the function gave it."""
    changes = [{"title": f"Took out {line}", "label": "short", "edits": [{"op": "remove", "ids": [line]}]} for line in ("s4", "s5")]
    changes[0]["n"] = 4
    _as(changing, _gives("drop_short", {"title": "T", "summary": "S", "later": "two stubs taken out", "changes": changes}))
    _played(client, changing, _walks(STUBBED))

    body = _turn(client, changing, script, changing.att, (DROP, STUBS), "Done.")

    [card] = [part for part in body["content"] if part["type"] == "change"]
    assert ([fix["n"] for fix in card["network"]["fixes"]], card["lines"]) == ([4, 5], ["two stubs taken out"])
    assert _undo(client, changing, card, fix=4).status_code == 200
    [kept] = _cards_in_the_chat(client, changing)
    lines = ["two stubs taken out", agent_text.message("network-fix.line-undone-since", count="1")]
    assert (kept["title"], kept["package"], kept["lines"]) == ("T", "Line Tools", lines)
    _turn(client, changing, script, changing.att, "One is back.")
    _config, messages = script.calls[-1]
    assert [message["role"] for message in messages if f"[T: {'; '.join(lines)}]" in (message.get("content") or "")] == [
        "assistant"]


def test_each_change_of_a_card_is_undone_by_itself_or_with_the_others(app, client, changing):
    _played(client, changing, _walks(STUBBED))
    card = _landed(app, changing, DROP, STUBS)
    first, *others = _edits(changing)

    answer = _undo(client, changing, card, fix=1).get_json()

    assert answer == {
        "attachmentId": changing.att, "changeId": card["changeId"], "status": "applied", "kept": [],
        "canvas": [{"kind": "node-content-applied", "nodeId": "edits", "content": _node(changing)["content"],
                    "agent": "Undid Network Fixer's change"}],
        "network": {**card["network"], "edits": 2, "fixes": [
            {**fix, "status": "undone" if fix["n"] == 1 else "applied"} for fix in card["network"]["fixes"]]}}
    assert first["ids"] == ["s4"] and _edits(changing) == others
    for number, status, error in ((1, 409, "this change was undone already"), (9, 404, "change 9 not found")):
        refused = _undo(client, changing, card, fix=number)
        assert (refused.status_code, refused.get_json()["error"]) == (status, error)
    assert _undo(client, changing, card).get_json()["status"] == "undone"
    assert _edits(changing) == []


def test_a_change_stays_while_something_after_it_builds_on_it(app, client, changing):
    """One the function said ends a line on what it made (``on``), and a
    person's edit of such a line."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    _as(changing, _gives("drop_short", {"title": "T", "summary": "S", "changes": [
        {"title": "Cut s0", "label": "cut", "edits": [
            {"op": "geometry", "ids": ["s0"], "geometry": _shape([(0, 0), (100, 0)])},
            {"op": "add", "id": "new-1", "from": "s0", "geometry": _shape([(100, 0), (200, 0)])}]},
        {"title": "Ended s1 on new-1", "label": "end", "on": ["new-1"], "edits": [
            {"op": "geometry", "ids": ["s1"], "geometry": _shape([(100, 0), (100, 98)])}]}]}))
    _played(client, changing)
    card = _landed(app, changing, DROP, STUBS)

    def stays(because: str) -> None:
        before = _dataflow(changing)
        refused = _undo(client, changing, card, fix=1)
        assert (refused.status_code, refused.get_json()["error"]) == (409, f'"Cut s0" was not undone: {because}')
        assert _dataflow(changing) == before

    stays('"Ended s1 on new-1" came after it and builds on it. Undo that one first.')
    assert _undo(client, changing, card, fix=2).get_json()["status"] == "applied"
    settings = _settings(changing)
    typed = {**settings, "edits": [*settings["edits"], {"op": "set", "ids": ["new-1"], "column": "note", "value": "mine"}]}
    _join(changing, content={"edits": edit_features_code(typed, 1)})
    stays("a later edit in the list changes new-1. Take that edit out first.")


# ── settings ─────────────────────────────────────────────────────────────────

def test_settings_a_tool_gives_are_set_in_the_node_the_call_names(app, client, changing):
    """As a change of its settings, whose Undo puts the old value back."""
    def value() -> object:
        [widget] = _node(changing, "sum")["metadata"]["widgets"]
        return widget.get("value", widget["default"])

    _summed(client, changing)

    status, text, parts = _calls(app, changing, SET, {"nodeId": "sum", "widget": "most"})

    assert (status, value()) == ("applied", 7), text
    waits = _words("change.settings-waits-for-a-run", node_id="'sum'", why=_words("change.settings-auto-run-off"))
    assert json.loads(text) == {
        "summary": f"most is 7 now. {_words('change.settings-written', node_id=repr('sum'))}. {waits}"}
    [card] = parts
    node = card["lines"][0]
    assert node.endswith("node · Sum") and card == {
        "type": "change", "changeId": card["changeId"], "kind": "settings", "tool": SET, "package": "Line Tools",
        "summary": f"Changed the settings of the {node}", "preview": "Most: 7", "settingLines": ["Most: 7"],
        "status": "applied", "nodeId": "sum", "lines": [node, "Most: 7"]}
    assert _undo(client, changing, card).get_json() == {
        "attachmentId": changing.att, "changeId": card["changeId"], "status": "undone",
        "canvas": [{"kind": "node-settings-applied", "nodeId": "sum", "settings": {"widgets": {"most": 2}}}]}
    assert value() == 2


@pytest.mark.parametrize("settings, others", [
    ({"nodeId": "walks", "widgets": {"most": 3}}, "nodeId"),
    ({"content": "return 3"}, "content"),
], ids=["of-another-node", "code"])
def test_anything_but_the_settings_of_that_node_is_refused_whole(app, client, changing, settings, others):
    _as(changing, _gives("set_to_count", {"summary": "S", "settings": settings}))
    _summed(client, changing)

    _refused(app, changing, SET, {"nodeId": "sum", "widget": "most"}, _outside(SET, agent_text.message(
        "package-tool.other-settings", others=others, settings="dataPool, simpleVis, widgets")))


def test_a_setting_the_node_does_not_take_is_refused_with_why(app, client, changing):
    """In the words of a change of its settings: the node has no such widget."""
    _summed(client, changing)
    before = _dataflow(changing)

    status, text, parts = _calls(app, changing, SET, {"nodeId": "sum", "widget": "least"})

    assert (status, parts, _dataflow(changing)) == ("refused", [], before)
    said = _words("package-tool.settings-not-taken", tool=SET, node="Sum", why="")
    assert text.startswith(said) and "'least'" in text[len(said):], text


# ── rows, selected ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("node, name", [("map", "Walks map"), ("plain", "Plain map")], ids=["edited", "with-no-map-editor"])
def test_the_lines_a_tool_picks_are_selected_in_the_map_the_call_names(app, client, changing, node, name):
    _played(client, changing, _walks(STUBBED))

    status, text, parts = _calls(app, changing, PICK, {"nodeId": node, "under": 5})

    assert status == "applied", text
    lines = [_words("view-select.picked-by-a-tool", count="3", source=agent_text.message("view-select.source-last"),
                    field="segment_id", values='"s4", "s5", "s6"'),
             agent_text.message("view-select.shown-all", name="Alice", count="3"),
             agent_text.message("view-select.tags-stay", name="Alice")]
    assert json.loads(text) == {"summary": "3 lines shorter than 5 metres selected. " + _words(
        "change.selection-written", view=name, lines=" ".join(lines))}
    [card] = parts
    assert card == {
        "type": "change", "changeId": card["changeId"], "kind": "selection", "tool": PICK, "package": "Line Tools",
        "summary": agent_text.message("view-select.summary", count="3", view=name), "view": "*", "field": "segment_id",
        "count": 3, "source": "last", "status": "applied", "lines": lines, "nodeId": node}
    entry = _held(changing, node)["*"]
    assert (entry["values"], entry["agent"], entry["changeId"]) == (["s4", "s5", "s6"], "Network Fixer", card["changeId"])
    assert _undo(client, changing, card).get_json()["status"] == "undone"
    assert _held(changing, node) == {}


#: Picks the rows whose ids the text *widget* holds.
PICKS = '''
    def set_to_count(value, widget):
        picked = [place for place, line in enumerate(value["segment_id"]) if line in widget.split()]
        return {"title": "Rows of {node} picked", "summary": f"{len(picked)} picked.", "select": picked}
'''


@pytest.fixture()
def charted(client, changing):
    """The chart of the sidewalks takes a selection by their ids."""
    chart = {"mark": "bar", "params": [{"name": "pick", "select": {"type": "point", "fields": ["segment_id"]}}]}
    _join(changing, content={"chart": json.dumps(chart)})
    _as(changing, PICKS)
    _played(client, changing)
    return changing


def test_the_rows_a_tool_picks_of_what_a_node_gave_are_selected_in_its_view(app, client, charted):
    """The card has the title the function gives, with the node's name."""
    card = _landed(app, charted, SET, {"nodeId": "chart", "widget": "s1 s3"})

    assert (card["title"], card["summary"], card["count"], card["field"]) == (
        "Rows of {node} picked", "Rows of Walks chart picked", 2, "segment_id")
    assert _held(charted)["*"]["values"] == ["s1", "s3"]
    assert _undo(client, charted, card).get_json()["canvas"] == [
        {"kind": "node-selection-applied", "nodeId": "chart", "view": "*", "changeId": card["changeId"]}]
    assert _held(charted) == {}


def test_rows_are_selected_in_the_layer_the_call_names(app, client, charted):
    """A map that draws them as two layers asks which one."""
    layers = [{"dataRef": CHIP, "title": title, "selectFields": ["segment_id"]} for title in ("Fill", "Outline")]
    _join(charted, content={"plain": json.dumps({"map": {"layerRefs": layers}})})
    picks = {"nodeId": "plain", "widget": "s1 s3"}

    _refused(app, charted, SET, picks, _words("view-select.which-layer", view="Plain map", layers="'Outline'"))

    assert _landed(app, charted, SET, {**picks, "layer": "Outline"})["count"] == 2
    assert _held(charted, "plain")["*"]["values"] == ["s1", "s3"]


def test_rows_are_selected_only_in_a_view_that_draws_them(app, charted):
    """Not in a node that draws none, nor in a layer whose data is another
    than what the function was handed, here an input no node feeds. No run
    changed it, so the call is not told to be made again."""
    layers = [{"dataRef": table, "title": title, "selectFields": ["segment_id"]} for table, title in (
        (CHIP, "Sidewalks"), ("input_1", "Parks"))]
    _join(charted, content={"plain": json.dumps({"map": {"layerRefs": layers}})})

    _refused(app, charted, SET, {"nodeId": "walks", "widget": "s1"}, _words("view-select.not-a-view", node="Sidewalks"))
    _refused(app, charted, SET, {"nodeId": "plain", "widget": "s1", "layer": "Parks"}, _words(
        "view-select.draws-other-rows", view="Plain map", node="Plain map"))

    assert _landed(app, charted, SET, {"nodeId": "plain", "widget": "s1", "layer": "Sidewalks"})["count"] == 1


def test_a_view_with_no_key_field_says_too_that_it_never_drew_the_rows(app, client, charted, monkeypatch):
    """A key field alone would not do: the layer the call names draws an input
    no node feeds. A layer that draws what the function was handed has the
    first reason alone, and so has any once the node gave something else
    meanwhile, which the call made again would read."""
    layers = [{"dataRef": table, "title": title} for table, title in ((CHIP, "Sidewalks"), ("input_1", "Parks"))]
    _join(charted, content={"plain": json.dumps({"map": {"layerRefs": layers}})})
    picks, first = {"nodeId": "plain", "widget": "s1"}, _words("view-select.no-select-fields", view="Plain map")
    then = _words("view-select.draws-other-rows", view="Plain map", node="Plain map")

    _refused(app, charted, SET, {**picks, "layer": "Parks"}, _words("view-select.refused-again", first=first, then=then))
    for layer in ({}, {"layer": "Sidewalks"}):
        _refused(app, charted, SET, {**picks, **layer}, first)

    _once_it_answered(monkeypatch, lambda: _played(client, charted))
    assert _calls(app, charted, SET, {**picks, "layer": "Parks"}) == ("refused", first, [])


# ── nothing lands ────────────────────────────────────────────────────────────

def test_a_change_of_nothing_answers_and_leaves_the_dataflow_as_it_was(app, client, changing):
    _played(client, changing)
    before = _dataflow(changing)

    for tool, summary in (
        (DROP, "0 of 0 lines shorter than 5 metres taken out. Taken out for this message so far: 0 of 4 lines."),
        (PICK, "0 lines shorter than 5 metres selected."),
    ):
        assert _calls(app, changing, tool, STUBS) == ("ok", json.dumps({"summary": summary}), [])

    assert _dataflow(changing) == before


def _with_a_good_one(*edits) -> dict:
    """What a function gives: a change of a stub, then one of *edits*."""
    return {"title": "T", "summary": "S", "changes": [
        {"title": "A stub", "label": "good", "edits": [{"op": "remove", "ids": ["s6"]}]},
        {"title": "Another", "label": "other", "edits": list(edits)}]}


@pytest.mark.parametrize("edit, message_id, named", [
    ({"op": "remove", "ids": ["s9"]}, "network-fix.no-line", {"id": "s9"}),
    ({"op": "remove", "ids": ["s6"]}, "network-fix.no-line", {"id": "s6"}),
    ({"op": "add", "id": "s1", "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
     "package-tool.id-taken", {"id": "s1"}),
    ({"op": "geometry", "ids": ["s1"], "geometry": {"type": "Point", "coordinates": [0, 0]}},
     "package-tool.no-shape", {"id": "s1"}),
], ids=["no-line-has-the-id", "the-change-before-took-it-out", "a-line-has-the-new-id", "a-point"])
def test_an_edit_of_anything_but_a_line_of_the_layer_refuses_the_change_whole(
    app, client, changing, edit, message_id, named,
):
    _as(changing, _gives("drop_short", _with_a_good_one(edit)))
    _played(client, changing, _walks(STUBBED))

    _refused(app, changing, DROP, STUBS, _outside(DROP, agent_text.message(message_id, **named)))


def test_an_edit_of_an_id_that_several_lines_share_refuses_the_change_whole(app, client, changing):
    _as(changing, _gives("drop_short", _with_a_good_one({"op": "remove", "ids": ["twice"]})))
    ids = ["twice", "twice", *(f"s{at}" for at in range(2, len(TEETH)))]
    _played(client, changing, _walks(TEETH, segment_id=ids))

    _refused(app, changing, DROP, STUBS, _outside(DROP, agent_text.message("network-fix.shared-id", id="twice", count=2)))


@pytest.mark.parametrize("names", [{"on": ["s9"]}, {"on": ["s6"]}, {"cornered": ["s9"]}], ids=["on", "on-one-taken-out", "cornered"])
def test_a_change_that_names_a_line_that_is_not_there_is_refused_whole(app, client, changing, names):
    """What its Undo goes by. ``s6`` went with the change before it."""
    answer = _with_a_good_one({"op": "remove", "ids": ["s5"]})
    answer["changes"][1].update(names)
    _as(changing, _gives("drop_short", answer))
    _played(client, changing, _walks(STUBBED))
    [[line]] = names.values()

    _refused(app, changing, DROP, STUBS, _outside(DROP, agent_text.message("network-fix.no-line", id=line)))


def test_a_function_that_asks_a_list_that_names_its_lines_by_another_column_is_told_which(app, client, changing):
    """An id for a new line is asked of the Map Editor's list, whose edits
    name the lines by a column the call does not."""
    _as(changing, HALVES)
    _join(changing, content={"edits": editor_code(HERS, key="segment_id")})
    _played(client, changing, _walks(way=["w0", "w1", "w2", "w3"]))

    _refused(app, changing, DROP, {**STUBS, "key": "way", "keep": ["w0"]}, _words(
        "network-fix.other-key", editor=NAME, key="way", editor_key="segment_id"))


def test_a_change_of_what_a_saved_key_of_an_editors_made_says_that_nothing_changed(app, client, changing, monkeypatch):
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    _played(client, changing, _walks(STUBBED), who="bob")

    _refused(app, changing, DROP, STUBS, _words("network-fix.private-no-saved", name="Bob", owner="Alice"), who="bob")


@pytest.mark.parametrize("tool, node, function, answer, why", [
    (DROP, "map", "drop_short", _with_a_good_one({"op": "remove", "ids": ["s4"], "layer": "input_1"}),
     "edit 1 of change 2 holds layer, where it may hold op, ids"),
    (SET, "walks", "set_to_count", _with_a_good_one({"op": "remove", "ids": ["s4"]}),
     "it gives changes, which only a tool on lines makes"),
    (PICK, "map", "pick_short", {"summary": "S", "select": [7]},
     "the places of its selection are no rows of the table it was handed"),
    (DROP, "map", "drop_short", {"summary": "S", "settings": {}, "select": []},
     "it gives settings and select of changes, settings, select, where a change gives one"),
], ids=["another-layer", "lines-it-was-not-handed", "a-row-that-is-none", "two-kinds-of-change"])
def test_what_is_no_change_of_a_tool_is_refused_whole_and_told(app, client, changing, tool, node, function, answer, why):
    _as(changing, _gives(function, answer))
    _played(client, changing, _walks(STUBBED))
    params = {"nodeId": node, **({"widget": "most"} if tool == SET else {"under": 5})}

    _refused(app, changing, tool, params, _words("package-tool.no-answer", tool=tool, package="Line Tools", why=why))


def test_a_function_that_raises_changes_nothing_and_the_chat_can_name_the_call(app, client, changing):
    _as(changing, "def drop_short(lines, under, keep=()):\n    raise KeyError('height')\n")
    _played(client, changing, _walks(STUBBED))
    before, record = _dataflow(changing), []

    status, text, parts = _calls(app, changing, DROP, STUBS, record=record)

    assert (status, parts, _dataflow(changing)) == ("refused", [], before)
    assert "KeyError in line_tools/__init__.py" in text and "changed nothing" in text, text
    assert {name: record[0][name] for name in ("tool", "status", "label", "reason")} == {
        "tool": DROP, "status": "refused", "label": "Take out short lines", "reason": text}


@pytest.mark.parametrize("parameters", [True, False], ids=["of-its-parameters", "of-the-call"])
def test_a_function_refuses_a_change_in_its_own_words(app, client, changing, parameters):
    _as(changing, _gives("drop_short", {"refused": "Nothing here is a stub.", "parameters": parameters}))
    _played(client, changing, _walks(STUBBED))

    _refused(app, changing, DROP, STUBS, "Nothing here is a stub.")


@pytest.mark.parametrize("tool, params, messages", [
    (DROP, {}, [("package-tool.missing-params", {"missing": "under"})]),
    (DROP, {"under": 900}, [("package-tool.bad-param", {"name": "under", "schema": UNDER})]),
    (DROP, {"under": 5, "kinds": ["tiny"]}, [
        ("package-tool.unknown-params", {"keys": "nodeId, view, layer, key, save, under, keep", "unknown": "kinds"})]),
    (DROP, {"under": 5, "keep": ["s4", 5, "s5", 7]}, [
        ("package-tool.bad-entries", {"name": "keep", "numbers": "2, 4", "schema": '{"type": "string"}'})]),
    (DROP, {"save": True, "under": 5}, [("package-tool.save-alone", {"others": "under"})]),
    (PICK, {"save": True}, [("package-tool.unknown-params", {"keys": "nodeId, view, layer, key, under", "unknown": "save"}),
                            ("package-tool.missing-params", {"missing": "under"})]),
], ids=["no-length", "too-long", "another-parameter", "entries-of-another-kind", "a-save-with-a-length",
        "a-save-of-a-tool-that-makes-none"])
def test_a_call_that_does_not_fit_says_how_and_reads_nothing(app, client, changing, tool, params, messages):
    _played(client, changing, _walks(STUBBED))

    _refused(app, changing, tool, {"nodeId": "map", **params},
             "\n".join(_words(message_id, tool=tool, **named) for message_id, named in messages))
    assert changing.sandbox["calls"] == []


def test_with_no_map_editor_before_the_map_the_card_says_what_to_do_once_a_turn(app, client, changing):
    """A tool that saves is told so before anything is read, and before what
    its call lacks. Another one, which may select as well, once its function
    gave edits."""
    turn = _asking(changing)
    text = _words("network-fix.no-editor", above="Sidewalks", node="Plain map")
    card = {"type": "card", "kind": "result", "title": agent_text.message("network-fix.card-title"),
            "lines": [agent_text.message("network-fix.card-line", above="Sidewalks", node="Plain map")]}

    assert _calls(app, changing, DROP, {"nodeId": "plain"}, turn=turn) == ("refused", text, [card])
    assert _calls(app, changing, DROP, {"nodeId": "plain", "save": True}, turn=turn) == ("refused", text, [])
    assert changing.sandbox["calls"] == []

    _as(changing, _gives("pick_short", _with_a_good_one({"op": "remove", "ids": ["s4"]})))
    _played(client, changing, _walks(STUBBED))
    picks = {"nodeId": "plain", "under": 5}
    assert _calls(app, changing, PICK, picks, turn=turn) == ("refused", text, [])
    assert _calls(app, changing, PICK, picks) == ("refused", text, [card]), "another turn shows no card"
    assert len(changing.sandbox["calls"]) == 2 and _changes(changing) == []


def test_a_change_with_no_lines_on_the_server_says_what_to_run(app, changing):
    _refused(app, changing, DROP, STUBS, _words("network.no-input", node=NAME, above="Sidewalks"))
    _refused(app, changing, SET, {"nodeId": "walks", "widget": "most"},
             _words("package-tool.no-output", node="Sidewalks", tool=SET))


def test_lines_that_never_ran_and_that_no_map_editor_feeds_say_both_to_an_agent_that_changes_lines(app, changing):
    """As a check of a network says both to an agent that mends. Told only to
    have the sidewalks run, it would promise a change that is refused then.
    Below a Map Editor they need the run alone, and an agent that changes no
    lines is told of the run alone."""
    read = line_tools.SHORT_LINES
    run = _words("network.no-input", node="Plain map", above="Sidewalks")
    both = f"{run}\n{_words('network.no-editor-either', node='Plain map')}"

    def told(tool, *others, node="plain") -> tuple:
        turn = {**_asking(changing), "granted": [tool, *others]}
        return _calls(app, changing, tool, {"nodeId": node, "under": 5}, turn=turn)

    added = "The Node Builder can add one, connected to what feeds Plain map, and the user connects it to Plain map."
    assert "Map Editor" in both and "network.fix" not in both and both.endswith(added), both
    for change in ("network.fix", DROP, PICK):
        assert told(read, change) == ("error", both, []), change
    assert told(PICK) == ("refused", both, [])
    assert told(read, line_tools.COUNT, SET) == ("error", run, [])
    for tool, status in ((read, "error"), (PICK, "refused")):
        assert told(tool, DROP, node="map") == (status, _words("network.no-input", node=NAME, above="Sidewalks"), [])


# ── who asks ─────────────────────────────────────────────────────────────────

def test_the_owner_and_her_editors_have_a_tool_change_the_dataflow(app, client, db, changing):
    """bob's call runs as him, and lands. carol, whom alice invited to
    nothing, is refused before anything is read."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key

    changing.carol = _account(db, "carol", "Carol", "carol-token-for-line-tools")
    changing.tokens["carol"] = "carol-token-for-line-tools"
    _played(client, changing, _walks(STUBBED))

    asked = {**_asking(changing), "asker": changing.carol, "asker_id": changing.carol.id}
    for tool, params in ((DROP, STUBS), (DROP, {"nodeId": "map", "save": True}), (PICK, STUBS)):
        _refused(app, changing, tool, params, access.AGENTS_WATCHER_REFUSAL, who="carol", turn=asked)
    assert changing.sandbox["calls"] == []

    assert _landed(app, changing, DROP, STUBS, who="bob")["status"] == "applied"
    [call] = changing.sandbox["calls"]
    assert call["user_key"] == _user_dir_key(changing.bob)


def test_a_hosted_guest_has_a_tool_change_their_own_copy_alone(client, db, tmp_curio, answered, script, monkeypatch):  # noqa: F811
    """The change lands in the guest's copy of an example, and the guest alone
    undoes it. What another guest opens stays as Curio ships it. A guest's
    runs keep nothing, so a save is refused with the way to a file."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.execution.node_exec import VISITOR_OUTPUT_REASON
    from utk_curio.backend.tests._support.curio_account import curios_dataflow, hosted_guests

    tokens = {who: f"line-tools-{who}" for who in ("guest", "other")}
    hosted_guests(*tokens.values())
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    line_tools.in_store(GUEST_KEY)
    edges = [{"id": f"{source}-{target}", "source": source, "target": target, "targetHandle": "in"} for source, target in EDGES]
    pid = curios_dataflow(client, {"name": "Walks", "outputs": [], "spec": {"dataflow": {
        "nodes": _nodes(), "edges": edges, "packages": [line_tools.LINE_TOOLS]}}})
    example = SimpleNamespace(pid=pid, key=GUEST_KEY, sandbox=answered, tokens=tokens)
    example.att = _attach(client, _signed_in(example, "guest"), pid, FIXER)
    _played(client, example, _walks(STUBBED), who="guest")

    body = _turn(client, example, script, example.att, (DROP, STUBS), "They are out.", who="guest")

    [card] = [part for part in body["content"] if part["type"] == "change"]
    assert (card["package"], len(card["network"]["fixes"])) == ("Line Tools", 3)
    assert (answered["calls"][-1]["user_key"], answered["calls"][-1]["visitor"]) == ("guest", True)
    assert "Network Fixer, short" in _opened(client, example, "guest", "edits")["content"]
    assert _opened(client, example, "other", "edits")["content"] == editor_code(key="segment_id")
    _turn(client, example, script, example.att, (DROP, {"nodeId": "map", "save": True}), "It cannot be saved.", who="guest")
    _config, messages = script.calls[-1]
    assert messages[-1]["content"] == f"[tool result] {DROP}: refused\n" + _words(
        "network-fix.guest-save", why=VISITOR_OUTPUT_REASON, file=_words(
            "network-fix.file", node=_words("network-fix.file-to-connect", editor=NAME)))
    assert _undo(client, example, card, who="other").status_code == 404
    assert _undo(client, example, card, who="guest").get_json()["status"] == "undone"
    assert "Network Fixer" not in _opened(client, example, "guest", "edits")["content"]


def test_a_change_an_agent_names_runs_from_the_shipped_package_in_any_dataflow(app, client, changing, tmp_path, monkeypatch):
    """On one that uses no package, whose owner's store has none."""
    from utk_curio.backend.app.agents.domain.manifest import ToolRequirement
    from utk_curio.backend.app.packages.repositories.store import package_dir

    root = line_tools.shipped_with(tmp_path / "shipped", monkeypatch)
    line_tools.copied(root)
    _uses(changing)
    shutil.rmtree(package_dir(changing.key, line_tools.LINE_TOOLS))
    named = run_tools.named_by(SimpleNamespace(tools=[ToolRequirement(id=DROP, required=True)]))
    turn = {**_asking(changing), "granted": [DROP], run_tools.CONTRACTS: {**tools.REGISTRY, **named}}
    _played(client, changing, _walks(STUBBED))

    assert _landed(app, changing, DROP, STUBS, turn=turn)["package"] == "Line Tools"

    [call] = changing.sandbox["calls"]
    assert call["package_modules"]["root"] == str(root.resolve() / line_tools.LINE_TOOLS / "sources")


# ── meanwhile ────────────────────────────────────────────────────────────────

def _once_it_answered(monkeypatch, happens) -> None:
    """*happens* is called once, as the function of a call has answered: what
    it read is from before, and nothing it gave is worked out yet."""
    from flask import g

    from utk_curio.backend.app.projects import output_reads

    call_tool = output_reads.call_tool

    def answered(*args, **kwargs) -> dict:
        answer = call_tool(*args, **kwargs)
        monkeypatch.setattr(output_reads, "call_tool", call_tool)
        # The requests made here share the call's own, and take its user off.
        asker = g.get("user")
        happens()
        g.user = asker
        return answer

    monkeypatch.setattr(output_reads, "call_tool", answered)


#: Where in a call something else happens: once its function answered, and
#: while what it gave waits for whoever is in the node.
ANSWERED, WAITS = pytest.param(_once_it_answered, id="answered"), pytest.param(_while_it_waits, id="waits")
#: A call of each kind of change, the last of Curio's own selection of the rows
#: a read lists.
EDITS, SETTINGS, ROWS, LISTED = (DROP, STUBS), (SET, {"nodeId": "sum", "widget": "most"}), (PICK, STUBS), (
    "view.select", {"nodeId": "map", "problems": {"tool": line_tools.SHORT_LINES, "under": 5}})


@pytest.fixture()
def stubbed(client, changing):
    """The dataflow with the three stubs on its maps, which the node Sum, with a
    widget to set, gives too."""
    _summed(client, changing)
    _played(client, changing, _walks(STUBBED))
    return changing


def _without(flow, node_id) -> None:  # noqa: F811
    """The node *node_id* leaves the canvas, with its connections."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["nodes"] = [node for node in spec["dataflow"]["nodes"] if node["id"] != node_id]
    spec["dataflow"]["edges"] = [edge for edge in spec["dataflow"]["edges"] if node_id not in (edge["source"], edge["target"])]
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def _most(flow, *value) -> None:  # noqa: F811
    """A person sets the widget of Sum to *value*, or with none takes it out."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    [node] = [node for node in spec["dataflow"]["nodes"] if node["id"] == "sum"]
    node["metadata"]["widgets"] = [{**MOST, "value": one} for one in value]
    dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "edit"))


def _redrawn(flow) -> None:  # noqa: F811
    """A person has the map select its lines by their notes."""
    _join(flow, content={"map": _node(flow, "map")["content"].replace('["segment_id"]', '["note"]')})


#: What a person or a run does meanwhile, and what each refusal says of it.
AN_EDIT = (lambda _client, flow: _join(flow, content={"edits": editor_code(HERS, key="segment_id")}),
           "network-fix.changed-meanwhile", {"editor": NAME})
A_RUN = (lambda client, flow: _played(client, flow, _walks(STUBBED[:5])), "network-fix.input-changed", {"editor": NAME})
NO_EDITOR = (lambda _client, flow: _without(flow, "edits"), "change.node-removed-meanwhile", {"node_id": "'edits'"})
NO_MAP = (lambda _client, flow: _without(flow, "map"), "change.node-removed-meanwhile", {"node_id": "'map'"})
ANOTHER_MAP = (lambda _client, flow: _redrawn(flow), "change.changed-meanwhile", {"node_id": "'map'"})
SUMMED_AGAIN = (lambda client, flow: _played(client, flow, _walks(STUBBED[:4]), node="sum"),
                "package-tool.output-changed", {"node": "Sum"})
NO_WIDGET = (lambda _client, flow: _most(flow), "change.widget-gone-meanwhile", {"node_id": "'sum'", "widget": "most"})


@pytest.mark.parametrize("when, call, happens, message_id, named", [
    *(pytest.param(when.values[0], EDITS, *meanwhile, id=f"edits-{when.id}-{name}") for when in (ANSWERED, WAITS)
      for name, meanwhile in (("an-edit", AN_EDIT), ("a-run", A_RUN), ("no-node", NO_EDITOR))),
    *(pytest.param(when.values[0], SETTINGS, *SUMMED_AGAIN, id=f"settings-{when.id}-a-run") for when in (ANSWERED, WAITS)),
    pytest.param(_while_it_waits, SETTINGS, *NO_WIDGET, id="settings-waits-no-widget"),
    *(pytest.param(_once_it_answered, call, *meanwhile, id=f"{of}-{name}") for of, call in (("rows", ROWS), ("listed", LISTED))
      for name, meanwhile in (("an-edit", AN_EDIT), ("a-run", A_RUN), ("no-map-editor", NO_EDITOR), ("no-map", NO_MAP),
                              ("another-map", ANOTHER_MAP))),
    pytest.param(_once_it_answered, (PICK, {**STUBS, "nodeId": "plain"}), A_RUN[0], A_RUN[1], {"editor": "Plain map"},
                 id="rows-with-no-map-editor-a-run"),
])
def test_what_others_do_while_a_tool_works_stays_and_its_change_does_not_land(
    app, client, stubbed, monkeypatch, when, call, happens, message_id, named,
):
    """What it gave was worked out on lines, rows or a map that are others by
    then."""
    after = []

    def meanwhile() -> None:
        happens(client, stubbed)
        after.append(_dataflow(stubbed))

    when(monkeypatch, meanwhile)

    status, text, parts = _calls(app, stubbed, *call)

    assert (status, parts) == ("refused", []) and [_dataflow(stubbed)] == after, text
    assert text == _words(message_id, **named)


def test_rows_picked_of_what_a_node_gave_before_are_not_selected_in_its_view(app, client, charted, monkeypatch):
    _once_it_answered(monkeypatch, lambda: _played(client, charted))

    status, text, parts = _calls(app, charted, SET, {"nodeId": "chart", "widget": "s1 s3"})

    assert (status, parts, _held(charted)) == ("refused", [], {}), text
    assert text == _words("package-tool.output-changed", node="Walks chart")


@pytest.mark.parametrize("when, call", [
    pytest.param(when.values[0], call, id=f"{of}-{when.id}") for of, call, when in (
        ("edits", EDITS, ANSWERED), ("edits", EDITS, WAITS), ("settings", SETTINGS, ANSWERED), ("settings", SETTINGS, WAITS),
        ("rows", ROWS, ANSWERED), ("listed", LISTED, ANSWERED), ("save", (DROP, {"nodeId": "map", "save": True}), WAITS))])
def test_what_happens_to_the_agents_chat_while_a_tool_works_stays(app, client, stubbed, monkeypatch, when, call):
    """alice names the chat, tells its agent what to do and undoes an older
    change of it. The tool's change lands beside them."""
    from utk_curio.backend.app.agents.application import attachments
    from utk_curio.backend.app.collaboration import dataflow_docs

    older = _landed(app, stubbed, PICK, {**STUBS, "nodeId": "plain"})

    def meanwhile() -> None:
        named = client.patch(f"/api/agents/projects/{stubbed.pid}/attachments/{stubbed.att}", headers=_signed_in(stubbed),
                             json={"title": "Stubs", "intent": "Ask before you change a map."})
        assert named.status_code == 200, named.get_data(as_text=True)
        assert _undo(client, stubbed, older).get_json()["status"] == "undone"

    when(monkeypatch, meanwhile)
    card = _landed(app, stubbed, *call)

    record = attachments.get_attachment(dataflow_docs.live(stubbed.key, stubbed.pid), stubbed.att)
    assert (record.get("title"), record.get("intent")) == ("Stubs", "Ask before you change a map.")
    assert [(change["changeId"], change["status"]) for change in record["changes"]] == [
        (older["changeId"], "undone"), (card["changeId"], "applied")]
    assert _held(stubbed, "plain") == {}


@pytest.mark.parametrize("call", [ROWS, LISTED], ids=["rows", "listed"])
def test_the_undo_of_a_selection_gives_back_what_the_view_held_right_before_it(app, client, stubbed, monkeypatch, call):
    """Nothing, when the selection there was taken off while the tool worked,
    and what another agent selected there meanwhile."""
    def selected(values, turn=None) -> dict:
        return _landed(app, stubbed, "view.select", {"nodeId": "map", "values": values}, turn=turn)

    first = selected(["s0"])
    _once_it_answered(monkeypatch, lambda: _undo(client, stubbed, first))
    assert _undo(client, stubbed, _landed(app, stubbed, *call)).get_json()["status"] == "undone"
    assert _held(stubbed, "map") == {}

    another = {**_asking(stubbed), "attachment_id": _attach(client, _signed_in(stubbed), stubbed.pid, VA)}
    _once_it_answered(monkeypatch, lambda: selected(["s1", "s2"], another))
    card = _landed(app, stubbed, *call)
    assert _held(stubbed, "map")["*"]["values"] == ["s4", "s5", "s6"]
    assert _undo(client, stubbed, card).get_json()["status"] == "undone"
    assert _held(stubbed, "map")["*"]["values"] == ["s1", "s2"]


def test_the_undo_of_settings_gives_back_what_the_node_held_right_before_them(app, client, stubbed, monkeypatch):
    """What alice set as the change waited for her to leave the node."""
    _while_it_waits(monkeypatch, lambda: _most(stubbed, 3))
    card = _landed(app, stubbed, *SETTINGS)
    assert [widget["value"] for widget in _node(stubbed, "sum")["metadata"]["widgets"]] == [7]

    assert _undo(client, stubbed, card).get_json()["status"] == "undone"

    assert [widget["value"] for widget in _node(stubbed, "sum")["metadata"]["widgets"]] == [3]


def test_a_save_a_person_turned_on_meanwhile_stays_theirs(app, stubbed, monkeypatch):
    """The call answers that it is on, and keeps no change whose Undo would
    turn it off."""
    def turned_on() -> None:
        from utk_curio.backend.app.collaboration import dataflow_docs

        spec = dataflow_docs.live(stubbed.key, stubbed.pid)
        next(node for node in spec["dataflow"]["nodes"] if node["id"] == "edits")["saveOutputDataset"] = True
        dataflow_docs.write(stubbed.key, stubbed.pid, spec, dataflow_docs.person(stubbed.key, "edit"))

    _while_it_waits(monkeypatch, turned_on)

    status, text, parts = _calls(app, stubbed, DROP, {"nodeId": "map", "save": True})

    assert (status, parts, _changes(stubbed)) == ("ok", [], []), text
    assert _calls(app, stubbed, DROP, {"nodeId": "map", "save": True}) == ("ok", text, [])
    assert _node(stubbed)["saveOutputDataset"] is True


@pytest.mark.parametrize("when, call", [
    pytest.param(_once_it_answered, call, id=of) for of, call in (
        ("edits", EDITS), ("settings", SETTINGS), ("rows", ROWS), ("listed", LISTED))
] + [pytest.param(_while_it_waits, (DROP, {"nodeId": "map", "save": True}), id="save")])
def test_nothing_lands_once_its_turn_was_stopped(app, stubbed, monkeypatch, when, call):
    stopped: list = []
    when(monkeypatch, lambda: stopped.append(True))
    before = _dataflow(stubbed)

    status, text, parts = _calls(app, stubbed, *call, turn={**_asking(stubbed), "stopping": lambda: bool(stopped)})

    assert (status, parts) == ("refused", []) and _dataflow(stubbed) == before, text
    assert text == agent_text.message("change.turn-stopped")


def test_the_chat_says_that_a_stopped_tool_changed_nothing(client, stubbed, script, monkeypatch):  # noqa: F811
    """alice stops the turn while the function works. Its model is asked
    nothing more, and the reply names the tool and why it changed nothing."""
    from utk_curio.backend.app.agents.application.turns import turn_jobs

    def stops() -> None:
        [ask] = turn_jobs.asks_of(stubbed.key, stubbed.pid, stubbed.att)
        turn_jobs.stop(stubbed.key, stubbed.pid, stubbed.att, ask["askId"])

    _once_it_answered(monkeypatch, stops)

    body = _turn(client, stubbed, script, stubbed.att, EDITS, "They are out.")

    assert (body["stopped"]["by"]["name"], len(script.calls)) == ("Alice", 1)
    assert ([part for part in body["content"] if part["type"] == "change"], _edits(stubbed), _changes(stubbed)) == ([], [], [])
    session = client.get(f"/api/agents/projects/{stubbed.pid}/attachments/{stubbed.att}/session", headers=_signed_in(stubbed))
    [call] = session.get_json()["turns"][-1]["execution"]["toolCalls"]
    assert (call["label"], call["status"], call["reason"]) == (
        "Take out short lines", "refused", agent_text.message("change.turn-stopped"))


def test_a_change_waits_for_whoever_is_in_the_node_and_says_who_still_is(app, client, changing, monkeypatch):
    from utk_curio.backend.app.agents.application.proposals import changes
    from utk_curio.backend.tests.test_agents import test_agent_changes

    monkeypatch.setattr(changes, "LOCK_WAIT_S", 0.1)
    monkeypatch.setattr(changes, "_LOCK_POLL_S", 0.02)
    _played(client, changing, _walks(STUBBED))
    in_it = test_agent_changes.TestAChangeWaitsForAPersonInTheNode._hold(monkeypatch, ("someone-else", "Ana"), node="edits")

    _refused(app, changing, DROP, STUBS, _words("change.person-editing", name="Ana"))

    in_it["held"] = False
    assert _landed(app, changing, DROP, STUBS)["status"] == "applied"


@pytest.mark.parametrize("written", [False, True], ids=["before-its-write", "after-its-write"])
def test_a_failure_of_curios_ends_the_turn_only_once_the_change_was_written(client, changing, script, monkeypatch, written):  # noqa: F811
    """Before it, the call answers with the failure and the turn goes on.
    After it, the turn ends, so the change is there once."""
    from utk_curio.backend.app.agents.application.proposals import changes, map_changes

    def fails(*_args, **_kwargs):
        raise RuntimeError("a bug")

    monkeypatch.setattr(*((changes, "landed") if written else (map_changes, "composed")), fails)
    _played(client, changing, _walks(STUBBED))
    script.calls.clear()
    script.replies[:] = ["```curio.v1\n" + json.dumps({"toolRequest": {"tool": DROP, "params": STUBS}}) + "\n```", "It failed."]

    ran = client.post(f"/api/agents/projects/{changing.pid}/attachments/{changing.att}/run", json={"message": "Go."},
                      headers=_signed_in(changing))

    if written:
        assert ran.status_code == 502 and ran.get_json()["error"].startswith("agent run failed"), ran.get_json()
        assert (len(script.calls), len(_edits(changing)), len(_changes(changing))) == (1, 3, 1)
        return
    assert ran.status_code == 200, ran.get_data(as_text=True)
    _config, messages = script.calls[-1]
    assert messages[-1]["content"].startswith(
        f"[tool result] {DROP}: error\n{agent_text.message('tools.tool-failed', exc='a bug')}")
    assert (_edits(changing), _changes(changing)) == ([], [])


# ── what the function is told ────────────────────────────────────────────────

def test_each_call_is_told_what_its_message_made_so_far_and_the_lines_there_were(app, client, changing):
    """What the calls before it took out, and how many lines there would be
    with them. The next message starts from none."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(changing.alice), name, host, value, "query:key")
    _played(client, changing, _walks(STUBBED))
    message, one = _asking(changing), {"label": "short", "edits": 1, "added": 0, "removed": 1}

    for turn, under, so_far, made in ((message, 2.5, 1, []), (message, 3.5, 2, [one]), (_asking(changing), 5, 1, [])):
        status, text, _parts = _calls(app, changing, DROP, {**STUBS, "under": under}, turn=turn)
        assert status == "applied", text
        assert text.endswith(f'Taken out for this message so far: {so_far} of 7 lines."}}'), text
        told = changing.sandbox["calls"][-1]["tool"]["change"]
        assert (told["by"], told["made"]) == ("Network Fixer", made)
    assert [edit["ids"] for edit in _edits(changing)] == [["s6"], ["s4"], ["s5"]]
    assert value not in json.dumps(changing.sandbox["calls"])


def test_a_tool_takes_out_as_many_lines_as_the_map_editors_list_has_room_for(app, client, changing, monkeypatch):
    """What a node's code may be holds: its next call has no room left, and
    changes nothing."""
    from utk_curio.backend.app.agents.domain import content

    _played(client, changing, _walks(TEETH))
    monkeypatch.setattr(content, "PLAN_TAIL_MAX_BYTES", 3_000)

    card = _landed(app, changing, DROP, {**STUBS, "under": 60})

    held = _node(changing)["content"]
    assert 20 < len(card["network"]["fixes"]) == card["network"]["edits"] < 50 and 2_400 < len(held) <= 3_000
    status, text, parts = _calls(app, changing, DROP, {**STUBS, "under": 60})
    assert (status, parts, _node(changing)["content"]) == ("ok", [], held), text


def test_a_call_that_takes_out_the_most_says_there_are_more(app, client, changing):
    """250 changes in one call, and the agent is told to call again."""
    _played(client, changing, _walks([[(at * 10, 0), (at * 10, 3)] for at in range(260)]))

    status, text, [card] = _calls(app, changing, DROP, STUBS)

    told = json.loads(text)
    assert (status, len(card["network"]["fixes"])) == ("applied", 250)
    assert told["summary"].startswith("250 of 260 lines ") and told["next"] == "Call this tool again for the rest."


def test_the_same_call_goes_on_until_it_takes_out_none(client, changing, script):  # noqa: F811
    """The agent does as it is told. Its second call takes out the ten the
    first left, its third none, since only a long line is there, and a fourth
    is not run, since nothing changed since the third."""
    _played(client, changing, _walks([*([(at * 10, 0), (at * 10, 3)] for at in range(260)), [(0, 50), (100, 50)]]))

    body = _turn(client, changing, script, changing.att, *[EDITS] * 4, "All 260 are out.")

    cards = [part for part in body["content"] if part["type"] == "change"]
    assert [len(card["network"]["fixes"]) for card in cards] == [250, 10], script.calls[-1][1][-1]
    assert (len(_edits(changing)), len(changing.sandbox["calls"])) == (260, 3)
    _config, messages = script.calls[-1]
    assert messages[-1]["content"] == f"[tool result] {DROP}: error\n{agent_text.message('tool-round.made-again')}"


def test_the_same_settings_and_the_same_selection_land_once(client, stubbed, script):  # noqa: F811
    """What a node gives may be other rows once its settings changed, so the
    call that set them runs again, and is refused when they are the same. A
    selection changes nothing a tool reads."""
    body = _turn(client, stubbed, script, stubbed.att, SETTINGS, SETTINGS, ROWS, ROWS, "Set and selected.")

    assert [part["tool"] for part in body["content"] if part["type"] == "change"] == [SET, PICK]
    assert [call["tool"]["function"] for call in stubbed.sandbox["calls"]] == ["set_to_count", "set_to_count", "pick_short"]
    _config, messages = script.calls[-1]
    said = [message["content"] for message in messages if message["content"].startswith("[tool result] ")]
    assert said[1].startswith(f"[tool result] {SET}: refused\n") and said[3].endswith(agent_text.message("tool-round.made-again"))


# ── the save ─────────────────────────────────────────────────────────────────

def test_a_save_turns_on_the_map_editors_save_and_its_undo_turns_it_off(app, client, changing):
    """No function is called and no line read: nothing of the dataflow has run."""
    held, summary = _node(changing), agent_text.message("network-fix.summary-save", editor=NAME)

    status, text, parts = _calls(app, changing, DROP, {"nodeId": "map", "save": True})

    assert (status, text) == ("applied", _words("change.network-saved", summary=summary, saves=_words(
        "network-fix.saves", run=_words("network-fix.run-play"))))
    [card] = parts
    assert card == {
        "type": "change", "changeId": card["changeId"], "kind": "network", "tool": DROP, "package": "Line Tools",
        "summary": summary, "status": "applied", "nodeId": "edits", "lines": [], "network": {"save": {
            "name": NAME, "owner": {"account": str(changing.alice.id), "name": "Alice"}, "exports": []}}}
    assert _node(changing) == {**held, "saveOutputDataset": True}
    assert changing.sandbox["calls"] == changing.sandbox["asked"] == []

    assert _calls(app, changing, DROP, {"nodeId": "map", "save": True})[::2] == ("ok", [])
    assert _undo(client, changing, card).get_json()["status"] == "undone"
    assert _node(changing) == {**held, "saveOutputDataset": False}


def test_a_save_that_is_false_is_no_save(app, client, changing):
    _played(client, changing, _walks(STUBBED))

    assert len(_landed(app, changing, DROP, {**STUBS, "save": False})["network"]["fixes"]) == 3
    assert "saveOutputDataset" not in _node(changing)


# ── saved keys ───────────────────────────────────────────────────────────────

def test_a_saved_key_in_the_data_comes_back_redacted_and_is_not_written(app, client, changing):
    """A line whose id holds one is left as it is, and the user is told where
    the key stands."""
    ids, shown, value = _keyed(changing)
    _played(client, changing, _walks(STUBBED, segment_id=ids))
    record: list = []

    status, text, parts = _calls(app, changing, DROP, {**STUBS, "keep": [ids[4]]}, record=record)

    assert status == "applied", text
    assert json.loads(text)["left"] == [{"lines": [shown], "why": "kept, as asked"}]
    assert value not in json.dumps([text, parts, record, _dataflow(changing)])
    _refused(app, changing, DROP, STUBS, _words("network-fix.holds-a-key", editor=NAME), record=record)
    assert value not in json.dumps(record)


def test_a_setting_a_tool_takes_from_the_data_is_set_without_a_saved_key_and_undone(app, client, changing):
    ids, shown, value = _keyed(changing)
    _summed(client, changing, {"name": "longest", "type": "text", "label": "Longest", "default": "none"}, segment_id=ids)
    _as(changing, """
        def set_to_count(value, widget):
            return {"summary": "Named.", "settings": {"widgets": {widget: value["segment_id"].iloc[4]}}}
    """)

    status, text, parts = _calls(app, changing, SET, {"nodeId": "sum", "widget": "longest"})

    assert status == "applied", text
    [card] = parts
    assert card["settingLines"] == [f"Longest: {shown}"]
    assert value not in json.dumps([text, parts, _dataflow(changing)])
    assert _undo(client, changing, card).get_json()["status"] == "undone"
    [widget] = _node(changing, "sum")["metadata"]["widgets"]
    assert widget.get("value", widget["default"]) == "none"


def test_the_rows_a_tool_picks_are_selected_by_values_without_a_saved_key(app, client, charted):
    ids, shown, value = _keyed(charted)
    _played(client, charted, _walks(STUBBED, segment_id=ids))
    _as(charted, _gives("set_to_count", {"summary": "Picked.", "select": [4, 5]}))

    status, text, parts = _calls(app, charted, SET, {"nodeId": "chart", "widget": "any"})

    assert status == "applied", text
    assert _held(charted)["*"]["values"] == [shown, "s5"] and shown in text
    assert value not in json.dumps([text, parts, _dataflow(charted)])

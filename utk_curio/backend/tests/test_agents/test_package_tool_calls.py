"""A call of a package's tool that reads, from the agent's request to its answer.

alice's dataflow is the one of ``test_network_check.py``: four sidewalks, a Map
Editor below them and a map of that, beside a map of the sidewalks alone. It
uses the test package (``_support/tools_test_package.py``), whose ``short-lines``
reads the lines a map draws and whose ``count`` reads what a node gave. The
sandbox is a fake, but for its answer to a call, which its own code makes
(``_package_tools.answered``).

- **The answer**: the tool's summary and what was read, where it worked, its
  facts and one page of its rows; the card and the line of the turns after.
- **What the sandbox is sent**: whom the call runs for, on whose results, with
  which copy of the package.
- **Refusals**: a call the model can fix, lines or an output that are not
  there, and a function that gives no answer, in the tool's own words where it
  has some.
- **The lines in its rows**, selected with ``view.select``.
"""
from __future__ import annotations

import json
import shutil
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.application import package_calls, run_tools, tools
from utk_curio.backend.app.agents.domain import agent_text, builtin, content
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support import tools_test_package as line_tools
from utk_curio.backend.tests.test_agents import _package_tools
from utk_curio.backend.tests.test_agents._map_networks import editor_code
from utk_curio.backend.tests.test_agents.test_network_check import (  # noqa: F401 - flow, sandbox and script are fixtures
    ALICE_KEY,
    FIXER,
    STREETS,
    _areas,
    _attached,
    _join,
    _played,
    _signed_in,
    _turn,
    _two_networks,
    _walks,
    flow,
    sandbox,
    script,
)
from utk_curio.backend.tests.test_agents.test_node_output_read import _record_as_saved
from utk_curio.backend.tests.test_agents.test_view_select import _card, _held, _refused

SHORT, COUNT = line_tools.SHORT_LINES, line_tools.COUNT
#: Lines of 50 m side by side, more than one answer lists.
TEETH = [[(at * 10, 0), (at * 10, 50)] for at in range(150)]


def _uses(flow, *packages) -> None:  # noqa: F811
    """alice's dataflow now uses *packages*."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["packages"] = list(packages)
    assert dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.key, "save")).wrote


@pytest.fixture()
def answered(sandbox, monkeypatch, tmp_path):  # noqa: F811 - a fixture's name
    """The sandbox, which answers a call of a tool by its own code, or refuses
    it as ``refuses`` says, ``(status, code, meta)``. Each is noted in
    ``calls``."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.tests.test_agents.test_node_output_read import _Reply

    sandbox.update(calls=[], refuses=None)
    others = output_reads.sandbox_request

    def reply(method, path, **kwargs):
        if path != "/tool":
            return others(method, path, **kwargs)
        assert (method, set(kwargs)) == ("post", {"label", "timeout", "json"}), kwargs
        sandbox["calls"].append(kwargs["json"])
        if sandbox["refuses"] is not None:
            status, code, meta = sandbox["refuses"]
            return _Reply({"refused": {"status": status, "code": code, "message": "not said", "meta": meta}})
        return _Reply(_package_tools.answered(sandbox["frames"], kwargs["json"], str(tmp_path)))

    monkeypatch.setattr(output_reads, "sandbox_request", reply)
    return sandbox


@pytest.fixture()
def used(flow, answered):  # noqa: F811 - a fixture's name
    """alice's dataflow, which uses the test package of her store."""
    line_tools.in_store(flow.key)
    _uses(flow, line_tools.LINE_TOOLS)
    return flow


def _contracts(flow, who="alice", manifest=None) -> tuple:  # noqa: F811
    from utk_curio.backend.app.collaboration import dataflow_docs

    return run_tools.for_chat(flow.key, flow.pid, manifest, dataflow_docs.read(flow.key, flow.pid), asker=getattr(flow, who))


def _call(app, flow, params, tool=SHORT, who="alice", target=None, contract=None) -> tuple:  # noqa: F811
    """``(status, text, parts)`` of a call of *tool* with *params* on alice's
    dataflow, asked by *who*, as a turn's job asks it."""
    from flask import g

    contracts, granted = _contracts(flow, who)
    parts: list = []
    loop_ctx = {"asker": getattr(flow, who), "target": target, "attachment_id": "helper-1", "granted": granted,
                run_tools.CONTRACTS: contracts}
    with app.test_request_context(headers={"Authorization": f"Bearer {flow.tokens[who]}"}):
        g.user = getattr(flow, who)
        try:
            status, text = package_calls.run(flow.key, flow.pid, loop_ctx, contract or contracts[tool], params, parts)
        finally:
            g.pop("user", None)
    return status, str(text), parts


def _answer(app, flow, params, tool=SHORT, **asked) -> dict:  # noqa: F811
    status, text, _parts = _call(app, flow, params, tool, **asked)
    assert status == "ok", text
    return json.loads(text)


def _words(message_id, **named) -> str:
    """A message as a call of a package's tool says it, when the tool has no
    words of its own for it."""
    with agent_text.in_the_words_of(tools.tool_text(tools.PACKAGE_TOOL).messages):
        return agent_text.message(message_id, **named)


# ── the answer ───────────────────────────────────────────────────────────────

def test_a_read_of_a_maps_lines_answers_its_rows_and_leaves_its_card(app, client, used):
    """The lines are those the map draws, with the edits its Map Editor holds,
    whether the call names the map or the Map Editor."""
    _played(client, used)

    status, text, parts = _call(app, used, {"nodeId": "map", "under": 99})

    assert status == "ok", text
    assert json.loads(text) == {
        "summary": "1 of 4 lines are shorter than 99 metres. Read from the dataflow's last results.",
        "nodeId": "map", "editor": {"nodeId": "edits", "name": "Mend the walks"}, "layer": "input_0",
        "key": "segment_id", "selects": "segment_id", "under": 99, "next": None,
        "found": [{"n": 1, "kind": "short", "line": "s1", "metres": 98.2}]}
    said = agent_text.message(
        "package-tool.called-in-an-earlier-turn", tool=SHORT, later="1 lines shorter than 99 metres, of 4",
        call=json.dumps({"nodeId": "map", "layer": "input_0", "key": "segment_id", "under": 99}))
    assert parts == [{
        "type": "packageTool", "tool": SHORT, "package": "Line Tools", "nodeId": "map", "title": "1 short lines of 4",
        "rows": [{"name": "Short", "text": "Under 99 m.", "value": 1}, {"name": "Tiny", "text": "Under 9.9 m.", "value": 0}],
        "said": said}]

    dropped = {"op": "remove", "ids": ["s1"]}
    _join(used, content={"edits": editor_code(dropped, key="segment_id")})
    answer = _answer(app, used, {"nodeId": "edits", "under": 99})
    assert (answer["nodeId"], answer["found"]) == ("map", [])
    assert answer["summary"] == ("0 of 3 lines are shorter than 99 metres. Read from the dataflow's last results, with the "
                                 "edits switched on in Mend the walks (1).")
    assert _answer(app, used, {"nodeId": "plain", "under": 99})["editor"] is None


def test_a_read_of_what_a_node_gave_answers_where_it_was_read(app, client, used):
    """The dataflow's last result, whoever ran it, else its saved output. The
    node defaults to the one the agent is attached to, and an answer with no
    card leaves none."""
    _record_as_saved(used.key, used.pid, {"walks": "art-saved"})
    used.sandbox["frames"]["art-saved"] = _walks(STREETS[:3])
    assert _call(app, used, {"nodeId": "walks"}, COUNT) == ("ok", json.dumps({
        "summary": "3 rows. Read from the dataflow's saved output.", "nodeId": "walks", "source": "saved"}), [])

    _played(client, used, who="bob")
    target = {"kind": "node", "targetId": "walks"}
    assert _answer(app, used, {}, COUNT, target=target) == {
        "summary": "4 rows. Read from the dataflow's last results.", "nodeId": "walks", "source": "last"}


def test_a_page_lists_a_hundred_rows_and_the_next_call_goes_on(app, client, used):
    """The rows are numbered over all of them, whatever kind a call asks for,
    and an answer that goes on from another adds no card."""
    _played(client, used, _walks(TEETH))

    first = _answer(app, used, {"nodeId": "map", "under": 60})
    assert ([row["n"] for row in first["found"]], first["next"]) == (list(range(1, 101)), 101)
    status, text, parts = _call(app, used, {"nodeId": "map", "under": 60, "from": 101.0})
    second = json.loads(text)
    assert (status, parts) == ("ok", [])
    assert ([row["line"] for row in second["found"]], second["next"]) == ([f"s{at}" for at in range(100, 150)], None)
    assert _answer(app, used, {"nodeId": "map", "under": 60, "kind": "tiny"})["found"] == []
    assert {name: second[name] for name in ("summary", "under")} == {name: first[name] for name in ("summary", "under")}


def test_a_parameter_given_as_null_is_left_out(app, client, used):
    _played(client, used)

    assert _answer(app, used, {"nodeId": "map", "under": None, "kind": None})["under"] == 5


def test_a_layer_and_a_map_of_several_are_named_as_a_check_names_them(app, client, used):
    _two_networks(client, used, edited=(0, 1))

    assert _call(app, used, {"nodeId": "both"})[:2] == ("refused", _words(
        "network.which-editor", node="Both networks", editors="Edits 0 (edits0), Edits 1 (edits1)"))
    answer = _answer(app, used, {"nodeId": "both", "layer": "Second walks", "under": 100})
    assert (answer["nodeId"], answer["view"], answer["layer"], answer["editor"]["name"]) == (
        "both", "right", "input_1", "Edits 1")
    assert _answer(app, used, {"nodeId": "both", "view": "right", "under": 100})["layer"] == "input_1"


def test_the_card_is_kept_once_and_a_later_turn_reads_its_line(client, used, script):  # noqa: F811
    """In the turn alice reads and in the conversation kept, however often the
    turn makes the call. The next turn's model reads the call and what it
    found, and no row."""
    attached = _attached(client, used)
    _played(client, used)
    call = (SHORT, {"nodeId": "map", "under": 99})

    body = _turn(client, used, script, attached, call, call, "One line is short.")

    [card] = [part for part in body["content"] if part["type"] == "packageTool"]
    assert (card["title"], card["package"]) == ("1 short lines of 4", "Line Tools")
    session = client.get(f"/api/agents/projects/{used.pid}/attachments/{attached}/session", headers=_signed_in(used))
    assert [part for part in session.get_json()["turns"][-1]["content"] if part["type"] == "packageTool"] == [card]

    _turn(client, used, script, attached, "Select it and I will look.")
    _config, messages = script.calls[-1]
    assert [message["role"] for message in messages if card["said"] in (message.get("content") or "")] == ["assistant"]


def test_a_card_or_a_line_alone_makes_a_part_and_a_long_parameter_is_left_out_of_the_line():
    from utk_curio.backend.app.agents.domain import package_tools

    card = {"title": "T", "rows": []}
    assert package_tools.part_of(SHORT, "Line Tools", "map", {}, {"summary": "S"}) is None
    assert package_tools.part_of(SHORT, "Line Tools", "map", {}, {"card": card}) == {
        "type": "packageTool", "tool": SHORT, "package": "Line Tools", "nodeId": "map", "title": "T", "rows": []}
    part = package_tools.part_of(SHORT, "Line Tools", "map", {"keep": ["s1"] * 100, "under": 5}, {"later": "two"})
    assert "title" not in part and json.dumps({"nodeId": "map", "under": 5}) in part["said"]
    assert package_tools.said(part) == part["said"] and package_tools.said({"type": "packageTool"}) is None


# ── what the sandbox is sent ─────────────────────────────────────────────────

def test_what_the_sandbox_is_sent_of_a_call(app, client, used):
    """The function and its own parameters, the names Curio's answer takes, the
    map's layers, the stored result and the package's modules in alice's store,
    field for field."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(used.alice), name, host, value, "query:key")
    mine = _played(client, used)
    _answer(app, used, {"nodeId": "map", "key": "segment_id", "kind": "short", "under": 99})

    [body] = used.sandbox["calls"]
    assert set(body) == {"file_path", "dataType", "input_slots", "saved_paths", "session_id", "tool", "package_modules",
                         "user_key", "files_of"}
    assert (body["file_path"], list(body["saved_paths"]), body["user_key"], body["files_of"]) == (mine, [mine], used.key, [])
    [modules] = body["package_modules"]
    assert modules["names"] == ["line_tools"] and modules["root"].endswith(f"/{used.key}/packages/{line_tools.LINE_TOOLS}/sources")
    call = body["tool"]
    assert call.pop("map")["editor"] == {"settings": {"key": "segment_id"}, "circles": 1}
    assert call == {
        "module": "line_tools", "function": "short_lines", "takes": "lines", "parameters": {"under": 99},
        "rows": {"name": "found", "kinds": ["short", "tiny"]}, "kind": "short", "layer": None, "key": "segment_id",
        "taken": ["summary", "note", "nodeId", "view", "editor", "layer", "key", "selects", "source", "next", "found"],
        "node": "Walks map", "editor": "Mend the walks"}
    assert value not in json.dumps(body)


def test_a_call_runs_for_whoever_asks(app, client, used):
    """bob, whom alice invited, runs it as himself, with her libraries after
    his own, on the result she made; and she on the one he made."""
    alices, bobs = used.key, _user_dir_key(used.bob)
    _played(client, used)
    _answer(app, used, {"nodeId": "map"}, who="bob")
    _played(client, used, who="bob")
    _answer(app, used, {"nodeId": "map"}, who="alice")

    his, hers = used.sandbox["calls"]
    assert (his["user_key"], his.get("library_keys"), "visitor" in his) == (bobs, [alices], False)
    assert (hers["user_key"], hers.get("library_keys"), "visitor" in hers) == (alices, None, False)
    # The package is alice's for both, from her store.
    assert his["package_modules"] == hers["package_modules"]


def test_a_hosted_guests_call_is_marked_theirs(app, client, db, tmp_curio, monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.tests._support.curio_account import hosted_guests

    guest = hosted_guests("hosted-guest-of-the-line-tools")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    assert node_exec.runs_as(guest, None, (), kept_on=None) == {"user_key": "guest", "visitor": True, "files_of": []}
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    assert node_exec.runs_as(guest, None, (), kept_on=None) == {"user_key": "guest", "files_of": []}


def test_a_tool_an_agent_names_runs_from_the_shipped_package_in_any_dataflow(app, client, used, tmp_path, monkeypatch):
    """On one that uses no package, whose owner's store has none."""
    from utk_curio.backend.app.agents.domain.manifest import ToolRequirement
    from utk_curio.backend.app.packages.repositories.store import package_dir

    root = line_tools.shipped_with(tmp_path / "shipped", monkeypatch)
    line_tools.copied(root)
    _uses(used)
    shutil.rmtree(package_dir(used.key, line_tools.LINE_TOOLS))
    named = run_tools.named_by(SimpleNamespace(tools=[ToolRequirement(id=COUNT, required=True)]))[COUNT]
    _played(client, used)

    answer = _answer(app, used, {"nodeId": "walks"}, contract=named)

    assert answer["summary"].startswith("4 rows.")
    assert used.sandbox["calls"][-1]["package_modules"] == {
        "root": str(root.resolve() / line_tools.LINE_TOOLS / "sources"), "names": ["line_tools"]}


def test_a_result_a_saved_key_of_an_editors_made_gives_way_to_the_saved_output(app, client, used, monkeypatch):
    """Everyone in the dataflow reads the card and the agent's words. With no
    saved output bob is told why."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    _played(client, used, _walks(STREETS[:3]), who="bob")
    refused = ("error", _words("network.private-no-saved", name="Bob", owner="Alice"), [])
    assert _call(app, used, {"nodeId": "map"}, who="bob") == refused
    assert _call(app, used, {"nodeId": "walks"}, COUNT, who="bob") == refused
    assert used.sandbox["calls"] == []

    _record_as_saved(used.key, used.pid, {"walks": "art-saved"})
    used.sandbox["frames"]["art-saved"] = _walks()
    assert _answer(app, used, {"nodeId": "map"}, who="bob")["summary"].startswith("0 of 4 lines")
    assert _answer(app, used, {"nodeId": "walks"}, COUNT, who="bob")["source"] == "saved"


def test_a_saved_key_in_the_data_comes_back_redacted_everywhere(app, client, used):
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(used.alice), name, host, value, "query:key")
    _played(client, used, _walks(segment_id=["s0", f"https://{host}/s1?key={value}", "s2", "s3"]))

    status, text, parts = _call(app, used, {"nodeId": "map", "under": 99})

    assert status == "ok" and value not in text + json.dumps(parts)
    assert json.loads(text)["found"][0]["line"] == f"https://{host}/s1?key=«redacted:{name}»"


# ── refusals ─────────────────────────────────────────────────────────────────

UNDER = '{"type": "number", "minimum": 0.5, "maximum": 100}'


@pytest.mark.parametrize("params, message_id, named", [
    ({"under": 0.1}, "package-tool.bad-param", {"name": "under", "schema": UNDER}),
    ({"under": "5"}, "package-tool.bad-param", {"name": "under", "schema": UNDER}),
    ({"kind": "long"}, "package-tool.bad-param", {"name": "kind", "schema": '{"type": "string", "enum": ["short", "tiny"]}'}),
    ({"from": 0}, "package-tool.bad-param", {"name": "from", "schema": '{"type": "integer", "minimum": 1}'}),
    ({"layer": 3}, "package-tool.bad-param", {"name": "layer", "schema": '{"type": "string", "minLength": 1}'}),
    ({"nodes": ["map"], "tolerance": 3}, "package-tool.unknown-params",
     {"keys": "nodeId, view, layer, key, kind, from, under", "unknown": "nodes, tolerance"}),
], ids=["too-short", "metres-as-text", "a-kind-it-does-not-list", "from-0", "a-layer-by-its-place", "fields-it-does-not-take"])
def test_parameters_the_manifest_does_not_take_are_refused_and_nothing_is_read(app, client, used, params, message_id, named):
    _played(client, used)

    assert _call(app, used, {"nodeId": "map", **params}) == ("refused", _words(message_id, tool=SHORT, **named), [])
    assert used.sandbox["calls"] == []


def test_every_parameter_that_does_not_fit_is_named_at_once(app, used):
    status, text, _parts = _call(app, used, {"under": 300, "kind": "long", "nodes": 1})

    assert status == "refused" and len(text.splitlines()) == 3


@pytest.mark.parametrize("tool, params, message_id, named", [
    (SHORT, {}, "tools.no-node-id", {}),
    (COUNT, {}, "tools.no-node-id", {}),
    (SHORT, {"nodeId": "gone"}, "tools.node-not-in-spec", {"node_id": "'gone'"}),
    (COUNT, {"nodeId": "gone"}, "tools.node-not-in-spec", {"node_id": "'gone'"}),
    (SHORT, {"nodeId": "chart"}, "network.not-a-map", {"node": "Walks chart"}),
    (SHORT, {"nodeId": "map", "layer": "Streets"}, "network.no-layer",
     {"node": "Walks map", "layer": "Streets", "layers": "'Sidewalks'"}),
])
def test_a_call_that_names_nothing_it_can_read_is_refused_saying_what_to_give(app, client, used, tool, params, message_id, named):
    _played(client, used)

    assert _call(app, used, params, tool) == ("refused", _words(message_id, **named), [])


def test_with_nothing_on_the_server_to_read_it_says_what_to_run(app, client, used):
    assert _call(app, used, {"nodeId": "map"}) == ("error", (
        "the server holds no output of what feeds Mend the walks, so there are no lines to read. Tell the user to run "
        "Sidewalks, then call this tool again."), [])
    assert _call(app, used, {"nodeId": "walks"}, COUNT) == (
        "error", _words("package-tool.no-output", node="Sidewalks", tool=COUNT), [])
    assert _call(app, used, {"nodeId": "parks"}, COUNT) == (
        "error", _words("package-tool.browser-output", node="Parks map", tool=COUNT), [])

    _played(client, used, _areas())
    assert _call(app, used, {"nodeId": "map"}) == ("error", _words("network.no-lines", node="Walks map"), [])


def test_a_layer_past_what_a_tool_takes_says_its_size_and_the_bounds(app, client, used):
    _played(client, used)
    used.sandbox["refuses"] = (422, "too-large", {"lines": 12_000, "corners": 24_000, "mostLines": 10_000, "mostCorners": 185_000})

    assert _call(app, used, {"nodeId": "map"}) == ("error", _words(
        "network.too-large", node="Walks map", lines="12,000", corners="24,000", most_lines="10,000",
        most_corners="185,000"), [])


@pytest.mark.parametrize("code, meta, message_id, named", [
    ("tool-raised", {"why": "KeyError: 'height'"}, "package-tool.raised", {"package": "Line Tools", "why": "KeyError: 'height'"}),
    ("tool-answer", {"why": "its summary is no text"}, "package-tool.no-answer",
     {"package": "Line Tools", "why": "its summary is no text"}),
    ("tool-too-much", {"megabytes": 2}, "package-tool.too-much", {"package": "Line Tools", "megabytes": 2}),
    ("tool-time", {"seconds": 300, "megabytes": 1024}, "package-tool.out-of-time", {"seconds": 300}),
    ("tool-memory", {"why": "the tool ran out of memory"}, "package-tool.out-of-memory", {}),
    ("tool-ended", None, "package-tool.ended", {"package": "Line Tools"}),
])
@pytest.mark.parametrize("tool, node", [(SHORT, "map"), (COUNT, "walks")])
def test_a_function_that_gives_no_answer_says_why(app, client, used, tool, node, code, meta, message_id, named):
    _played(client, used)
    used.sandbox["refuses"] = (422, code, meta)

    assert _call(app, used, {"nodeId": node}, tool) == ("error", _words(message_id, tool=tool, **named), [])


def test_a_sandbox_that_cannot_run_it_now_says_to_try_again(app, client, used):
    _played(client, used)
    used.sandbox["refuses"] = (503, "runner-unavailable", None)

    assert _call(app, used, {"nodeId": "map"}) == (
        "error", _words("network.read-failed", node="Walks map", status=503), [])
    assert _call(app, used, {"nodeId": "walks"}, COUNT) == ("error", _words("package-tool.not-run", tool=COUNT, status=503), [])


def _with(used, *, page=None, source=None) -> None:
    """alice's copy of the package, its page or its module changed: each
    ``(old, new)``."""
    from utk_curio.backend.app.packages.repositories.store import package_dir

    root = package_dir(used.key, line_tools.LINE_TOOLS)
    for name, change in (("tools.md", page), ("sources/line_tools/short.py", source)):
        if change is not None:
            text = (root / name).read_text(encoding="utf-8")
            assert text.count(change[0]) == 1, change
            (root / name).write_text(text.replace(*change), encoding="utf-8")


def test_the_tool_says_a_refusal_in_words_of_its_own(app, client, used):
    """Those its page gives under ``### Messages``. A text that names a value
    the message has none of is passed over, for Curio's own."""
    _with(used, page=("- under: The length in metres, from 0.5 to 100. 5 when left out.\n", (
        "- under: The length in metres, from 0.5 to 100. 5 when left out.\n\n### Messages\n\n"
        "- network.no-input: nothing ran yet: have {above} run, then look for short lines again\n"
        "- package-tool.bad-param: a length is a number of metres, not what {name} says\n")))

    assert _call(app, used, {"nodeId": "map"})[1] == "nothing ran yet: have Sidewalks run, then look for short lines again"
    assert _call(app, used, {"nodeId": "map", "under": 0})[1] == "a length is a number of metres, not what under says"
    # The package's other tool has none.
    assert _call(app, used, {"nodeId": "walks", "of": 1}, COUNT)[1] == _words(
        "package-tool.unknown-params", tool=COUNT, keys="nodeId", unknown="of")
    curios = agent_text.message("network.no-input", node="N", above="A")
    with agent_text.in_the_words_of({"network.no-input": "run {what}"}, {"network.no-input": "run {above}"}):
        assert agent_text.message("network.no-input", node="N", above="A") == "run A"
    assert agent_text.message("network.no-input", node="N", above="A") == curios != "run A"


def test_a_function_refuses_a_call_in_its_own_words(app, client, used):
    """One the model can fix is a refusal of its parameters, another an error."""
    _played(client, used)
    first = '    rows = [\n        {"kind"'
    for parameters, status in ((True, "refused"), (False, "error")):
        told = f'    return {{"refused": "No line is that short.", "parameters": {parameters}}}\n'
        _with(used, source=(first, told + first))
        assert _call(app, used, {"nodeId": "map"}) == (status, "No line is that short.", [])
        _with(used, source=(told + first, first))


def test_an_error_of_the_function_is_said_with_its_line_and_no_saved_key(app, client, used):
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(used.alice), name, host, value, "query:key")
    _played(client, used)
    lengths = "    lengths = lines.table.to_crs(lines.table.estimate_utm_crs()).length\n"
    _with(used, source=(lengths, f"    raise ValueError('no such page: https://{host}/?key={value} on it')\n"))

    status, text, parts = _call(app, used, {"nodeId": "map"})

    assert (status, parts) == ("error", []) and value not in text
    assert text == _words("package-tool.raised", tool=SHORT, package="Line Tools", why=(
        f"ValueError in line_tools/short.py, line 8: no such page: https://{host}/?key=«redacted:{name}» on it"))


def test_a_calls_lists_have_a_budget_of_their_own():
    """Hundreds of ids reach the tool, in a fenced block too, while what is
    beside them keeps the budget of any call."""
    ids = [f"segment-{at:04}" for at in range(600)]
    call = {"tool": line_tools.DROP_SHORT, "params": {"nodeId": "map", "under": 5, "keep": ids}}

    assert content.parse_tool_request_verbose(call) == ({"type": "toolRequest", **call}, [])
    [part] = content.parse_parts(json.dumps({"toolRequest": call}))
    assert part["params"]["keep"] == ids
    padded = {**call, "params": {**call["params"], "layer": "x" * 1_100}}
    request, [why] = content.parse_tool_request_verbose(padded)
    assert request is None and why.startswith("the params other than params.keep are ")
    alone = {"tool": line_tools.DROP_SHORT, "params": {"layer": "x" * 1_100}}
    assert content.parse_tool_request_verbose(alone)[1][0].startswith("toolRequest.params is ")
    huge = {**call, "params": {"keep": ["x" * 300_000]}}
    assert content.parse_tool_request_verbose(huge)[1][0].startswith("params.keep are ")


# ── the lines in its rows, selected ──────────────────────────────────────────

def _select(client, used, script, attached, **params) -> dict:  # noqa: F811
    return _turn(client, used, script, attached, ("view.select", params), "Done.")


def test_the_lines_in_the_rows_a_tool_lists_are_selected_however_many(client, used, script):  # noqa: F811
    """All 150, past the 100 an answer lists, by the field the map selects them
    by. The card says which tool listed them, where."""
    _played(client, used, _walks([*TEETH, [(0, 60), (1500, 60)]]))
    attached = _attached(client, used)

    card = _card(_select(client, used, script, attached, nodeId="map", problems={"tool": SHORT, "under": 60}))

    entry = _held(used, "map")["*"]
    assert (entry["field"], entry["layer"], entry["values"]) == ("segment_id", "input_0", [f"s{at}" for at in range(150)])
    assert (card["count"], card["source"], card["summary"]) == (
        150, "last", agent_text.message("view-select.summary", count="150", view="Walks map"))
    assert card["lines"][:2] == [
        agent_text.message("view-select.picked-rows-of-a-tool", tool=SHORT, kinds="short, tiny", count="150",
                           source=agent_text.message("view-select.source-last"), field="segment_id",
                           values=agent_text.message("view-select.and-more", values='"s0", "s1", "s2"', more="147")),
        agent_text.message("view-select.shown-all", name="Alice", count="150")]
    [call] = [body["tool"] for body in used.sandbox["calls"]]
    assert (call["picks"], call["parameters"], call["key"]) == ([], {"under": 60}, None)


def test_a_kind_picks_its_rows_and_the_values_are_the_maps(client, used, script):  # noqa: F811
    """The map selects by another column than the tool names the lines by: a
    line that holds none is not selected, and the card says how many do."""
    layer = {"dataRef": "input_0", "title": "Walks", "selectFields": ["way"]}
    _join(used, content={"map": json.dumps({"map": {"layerRefs": [layer]}})})
    _played(client, used, _walks([*STREETS, [(500, 0), (500, 3)]], way=["a", "b", None, "b", "c"]))
    attached = _attached(client, used)

    card = _card(_select(client, used, script, attached, nodeId="map",
                         problems={"tool": SHORT, "under": 100, "key": "segment_id", "kinds": ["tiny"]}))
    assert (_held(used, "map")["*"]["values"], card["count"]) == (["c"], 1)

    card = _card(_select(client, used, script, attached, nodeId="map",
                         problems={"tool": SHORT, "under": 100, "key": "segment_id"}))
    assert _held(used, "map")["*"]["values"] == ["b", "c"]
    assert _words("view-select.problems-values", count="2", field="way") in card["lines"]


@pytest.mark.parametrize("problems, message_id, named", [
    ({"tool": SHORT, "under": 60, "kinds": ["tiny"]}, "view-select.no-rows-of-a-tool",
     {"tool": SHORT, "view": "Walks map", "kinds": "tiny"}),
    ({"tool": SHORT, "kinds": ["end"]}, "view-select.kinds-of-a-tool", {"tool": SHORT, "kinds": "short, tiny"}),
    ({"tool": COUNT}, "view-select.which-tool", {"tools": SHORT}),
    ({"tool": "test.other/lines"}, "view-select.which-tool", {"tools": SHORT}),
    ({"tool": SHORT, "tolerance": 3}, "package-tool.unknown-params", {"tool": SHORT, "keys": "key, under", "unknown": "tolerance"}),
    ({"tool": SHORT, "under": 900}, "package-tool.bad-param", {"tool": SHORT, "name": "under", "schema": UNDER}),
], ids=["none-of-the-kind", "another-tools-kind", "a-tool-that-lists-none", "a-tool-nobody-has", "another-tools-parameter",
        "out-of-bounds"])
def test_a_selection_the_tool_cannot_make_changes_nothing_and_says_why(
    client, used, script, problems, message_id, named,  # noqa: F811
):
    _played(client, used)
    attached = _attached(client, used)

    said = _refused(_select(client, used, script, attached, nodeId="map", problems=problems), script)

    assert _words(message_id, **named) in said, said
    assert _held(used, "map") == {}


def test_without_such_a_tool_a_selection_asks_for_another_way(client, flow, script):  # noqa: F811
    _played(client, flow)
    attached = _attached(client, flow)

    body = _select(client, flow, script, attached, nodeId="map", problems={"tool": SHORT})

    assert agent_text.message("view-select.no-such-tool") in _refused(body, script)


def _without_kinds(used) -> None:
    """The rows alice's copy of ``short-lines`` lists have no kinds."""
    from utk_curio.backend.app.packages.repositories.store import package_dir

    line_tools_dir = package_dir(used.key, line_tools.LINE_TOOLS)
    manifest = json.loads((line_tools_dir / "manifest.json").read_text(encoding="utf-8"))
    [tool] = [one for one in manifest["tools"] if one["id"] == "short-lines"]
    del tool["rows"]["kinds"]
    (line_tools_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_a_selection_of_rows_that_have_no_kinds_is_told_to_leave_them_out(client, used, script):  # noqa: F811
    _without_kinds(used)
    _played(client, used)
    attached = _attached(client, used)

    for kinds in (["short"], ["found"]):
        body = _select(client, used, script, attached, nodeId="map", problems={"tool": SHORT, "under": 99, "kinds": kinds})
        assert agent_text.message("view-select.no-kinds-of-a-tool", tool=SHORT) in _refused(body, script)


def _of_problems(contracts) -> dict:
    """What a run that holds *contracts* is offered inside view.select's problems."""
    return contracts["view.select"].parameters["properties"]["problems"]["properties"]


def test_a_run_that_holds_such_a_tool_is_told_that_a_selection_takes_it(used):
    """In ``view.select``'s own words, with the tools and their kinds and
    parameters in its schema, beside those of a check of a network for an
    agent that has it alone; another run is told what it always was."""
    held, _granted = _contracts(used, manifest=builtin.get_builtin_manifest(FIXER))
    curios, its = tools.REGISTRY["view.select"], held["view.select"]
    text = tools.tool_text(tools.PACKAGE_TOOL).parameters[tools.ROWS_OF_A_TOOL]

    assert its.description == f"{curios.description} {text}" and its.native_description == curios.native_description
    inside = _of_problems(held)
    assert inside.pop("tool") == {"type": "string", "enum": [SHORT], "description": text}
    assert inside.pop("under")["type"] == "number"
    kinds = ["end", "crossing", "touch", "duplicate", "part"]
    assert inside.pop("kinds")["items"]["enum"] == [*kinds, "short", "tiny"]
    plain = _of_problems({"view.select": curios})
    assert plain["kinds"]["items"]["enum"] == kinds and "tool" not in plain
    assert set(inside) == set(plain) - {"kinds"}
    assert run_tools.for_chat(used.key, "p", None, {"dataflow": {"nodes": []}})[0]["view.select"] is curios

    alone = _of_problems(_contracts(used)[0])
    assert (alone["kinds"]["items"]["enum"], set(alone)) == (["short", "tiny"], {"tool", "kinds", "key", "under"})
    _without_kinds(used)
    assert set(_of_problems(_contracts(used)[0])) == {"tool", "key", "under"}

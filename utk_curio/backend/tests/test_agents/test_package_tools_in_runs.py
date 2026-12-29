"""A package's tools in runs: who holds them, what an agent is told of them, and what a call of one answers.

A run holds one map of tool contracts (``agents/application/run_tools.py``):
Curio's own, and those of node packages. Every agent on a dataflow that uses a
package holds its tools that read, an agent that changes dataflows its tools
that change too, and an agent whose manifest names a package's tool or skill
holds it in every dataflow, from the package as it ships with Curio. The test
package is ``test.line-tools@1`` (``_support/tools_test_package.py``). Runs go
through the scripted provider (``testing_provider``), on the fenced protocol
unless a test scripts native tools.
"""

from __future__ import annotations

import json
import logging
import shutil

import pytest

from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import run_tools, skill_catalog, skill_runs, tools
from utk_curio.backend.app.agents.application.turns import prepare
from utk_curio.backend.app.agents.domain import agent_text, builtin, tool_names
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.repositories import imports, storage
from utk_curio.backend.app.packages.repositories.store import package_dir
from utk_curio.backend.app.packages.repositories.tools import page_texts
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support import tools_test_package as line_tools
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import (  # noqa: F401 - fixtures
    BOB_TOKEN,
    flow,
    people,
    script,
)
from utk_curio.backend.tests.test_agents.test_native_tools import _stream
from utk_curio.backend.tests.test_agents.test_package_skills import _project
from utk_curio.backend.tests.test_agents.test_skill_picks import picking  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_skill_runs import (  # noqa: F401 - scripted is a fixture
    DF,
    ENDPOINT,
    EVALUATOR,
    NB,
    RS,
    VA,
    _attach,
    _manifest,
    _run,
    _run_calls,
    _slot,
    _tail,
    _turns,
    _user_agent,
    _wrapped,
    scripted,
)

FIXER = "agent.curio.network-fixer@1"
HELPER = "agent.test.line-helper@1"
#: A hosted guest's sign-in to the shared guest account.
GUEST_TOKEN = "hosted-guest-of-the-line-tools"
#: What a change of lines answers of that node, which draws no map.
NO_MAP = agent_text.message("network.not-a-map", node="Row Count")
#: What a read of the output of :data:`NODES`' node, which never ran, answers.
NOTHING_RAN = agent_text.message("package-tool.no-output", node="Row Count", tool=line_tools.COUNT)
#: A dataflow's node of the test package.
NODES = [{"id": "count", "type": line_tools.ROW_COUNT, "content": "return 1", "x": 0, "y": 0}]


def _curios(coord: str) -> list[str]:
    """The tools the manifest of an agent Curio ships names, in its order."""
    return tools.resolve_grants(_manifest(coord).tools)


@pytest.fixture()
def account(user_and_token, tmp_curio):
    """The account's store, the test package in it."""
    user, _token = user_and_token
    line_tools.in_store(_user_dir_key(user))
    return user


@pytest.fixture()
def shipped(tmp_path, monkeypatch):
    """The folder of the packages that ship, for a Curio that ships the test
    package alone."""
    root = line_tools.shipped_with(tmp_path / "shipped", monkeypatch)
    line_tools.copied(root)
    return root


def _prepared(user, pid: str, att: str) -> dict:
    """The loop context of the attachment's next run."""
    *_rest, loop_ctx = prepare._prepare_run(_user_dir_key(user), pid, att, "go", ENDPOINT)
    return loop_ctx


# --- Who holds a package's tools -----------------------------------------------------------


@pytest.mark.parametrize("coord, changes", [
    (NB, True), (RS, True), (VA, True), (FIXER, True), (EVALUATOR, False), (DF, False),
])
def test_every_agent_holds_the_reads_of_its_dataflows_package_and_one_that_changes_dataflows_its_changes(
    client, account, scripted, coord, changes,
):
    """Its own tools first, then the package's reads, then its changes, then
    skill.read. The Dataset Finder only proposes installs, which change no
    dataflow. On a dataflow without the package it holds its own alone."""
    with_it = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    without = _project(client, scripted)
    package = [*line_tools.READS, *(line_tools.CHANGES if changes else [])]
    for pid, more in ((with_it, package), (without, [])):
        held = _prepared(account, pid, _attach(client, scripted, pid, coord))
        assert held["granted"] == [*_curios(coord), *more, "skill.read"], pid
        assert set(tools.REGISTRY) <= set(held[run_tools.CONTRACTS])


@pytest.mark.parametrize("named, changes", [
    ([], False), (["dataflow.read"], False), (["ghost.tool"], False),
    (["dataset.install", "package.install", "discovery.acquire", "package.draft.apply"], False),
    (["package.install", "node.settings.write"], True), (["view.select"], True),
])
def test_an_imported_agent_holds_changes_when_its_manifest_names_one_and_never_for_an_install(
    client, account, scripted, named, changes,
):
    _user_agent(account, HELPER, tools=named)
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    held = _prepared(account, pid, _attach(client, scripted, pid, HELPER))
    package = [*line_tools.READS, *(line_tools.CHANGES if changes else [])]
    assert held["granted"] == [*(tool for tool in named if tool in tools.REGISTRY), *package, "skill.read"]


def test_a_package_the_accounts_store_does_not_hold_gives_no_tool(client, user_and_token, tmp_curio, scripted,
                                                                  tmp_path, monkeypatch):
    """The catalog holds the package and the dataflow names it: its nodes do
    not run for the account until it is added, and neither do its tools."""
    user, _ = user_and_token
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(tmp_path / "catalog"))
    line_tools.copied(tmp_path / "catalog")
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, EVALUATOR)
    assert _prepared(user, pid, att)["granted"] == [*_curios(EVALUATOR), "skill.read"]
    line_tools.in_store(_user_dir_key(user))
    assert _prepared(user, pid, att)["granted"] == [*_curios(EVALUATOR), *line_tools.READS, "skill.read"]


@pytest.mark.parametrize("lockfile, major", [([1], 1), ([2], 2), ([1, 2], 2)])
def test_a_tool_is_the_copys_a_run_of_the_packages_nodes_takes(account, lockfile, major):
    """Of two majors in the store, the one the dataflow's lockfile names, the
    highest when it names both, whose module a run is handed too."""
    from utk_curio.backend.app.packages.service import dataflow_tools, modules_for_node

    key = _user_dir_key(account)
    second = line_tools.in_store(key, major=2, change=lambda raw: raw["tools"].pop())
    spec = {"dataflow": {"nodes": NODES, "edges": [],
                         "packages": [f"{line_tools.LINE_TOOLS_ID}@{number}" for number in lockfile]}}
    (package,) = dataflow_tools(key, spec)
    assert package.manifest.major == major and package.store_key == key
    assert package.root == (second.parent / f"{line_tools.LINE_TOOLS_ID}@{major}").resolve()
    every = [*line_tools.READS, *line_tools.CHANGES]
    assert len(package.tools) == len(every) - (major == 2)
    if len(lockfile) == 1 and major == 2:
        assert modules_for_node(key, line_tools.ROW_COUNT)["root"] == str(package.root / "sources")


def test_a_package_that_cannot_be_read_gives_no_tool_and_the_log_says_so(account, caplog):
    from utk_curio.backend.app.packages.service import dataflow_tools

    key = _user_dir_key(account)
    other = line_tools.in_store(key, package_id="test.other-tools")
    (other / "tools.md").write_text("## count\n\nCount.\n\n### Parameters\n\nnone\n", encoding="utf-8")
    spec = {"dataflow": {"nodes": [], "edges": [], "packages": ["test.other-tools@1", line_tools.LINE_TOOLS]}}
    with caplog.at_level(logging.WARNING):
        assert [package.manifest.dir_name for package in dataflow_tools(key, spec)] == [line_tools.LINE_TOOLS]
    assert any("test.other-tools@1" in record.getMessage() and "cannot be read" in record.getMessage()
               for record in caplog.records)


def test_an_editors_agent_holds_the_tools_of_the_packages_the_owner_added_and_no_others(client, people, flow, script):
    """Bob's chat on alice's dataflow holds the tools of the package she added
    to it, as it holds its skills, and not those of a package of hers only his
    own change names. Her own chat holds both."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    line_tools.in_store(flow.owner_key)
    line_tools.in_store(flow.owner_key, package_id="test.other-tools")

    def add(dir_name: str, person) -> None:
        spec = dataflow_docs.live(flow.owner_key, flow.pid)
        spec["dataflow"]["packages"] = [*spec["dataflow"].get("packages", []), dir_name]
        assert dataflow_docs.write(flow.owner_key, flow.pid, spec, dataflow_docs.person(person.id, "save")).wrote

    def held(token: str) -> tuple[list[str], list[str]]:
        """The packages' tools and skills the run of an ask with *token* was
        pinned: what it was granted and what it listed."""
        chat = f"/api/agents/projects/{flow.pid}/attachments/{flow.att}"
        resp = client.post(f"{chat}/run", json={"message": "go"}, headers=_auth(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        pins = client.get(f"{chat}/session", headers=_auth(token)).get_json()["turns"][-1]["execution"]["pins"]
        return ([tool for tool in pins["tools"] if tool.startswith("test.")],
                [skill for skill in pins["skills"]["catalog"] if skill == line_tools.SKILL])

    add(line_tools.LINE_TOOLS, people.alice)
    owner_uses.recorded(flow.owner_key, flow.pid)
    add("test.other-tools@1", people.bob)
    hers = [*line_tools.READS, *line_tools.CHANGES]
    named_by_him = [tool.replace(line_tools.LINE_TOOLS_ID, "test.other-tools") for tool in hers]
    assert held(BOB_TOKEN) == (hers, [line_tools.SKILL])
    everything, skills = held(people.alice_token)
    assert sorted(everything) == sorted([*hers, *named_by_him]) and skills == [line_tools.SKILL]


@pytest.mark.parametrize("in_store", [True, False], ids=["in-the-guests-store", "not-there"])
def test_a_hosted_guests_agent_holds_the_tools_of_the_packages_the_guests_store_holds(
    client, db, tmp_curio, script, monkeypatch, in_store,
):
    """On the guest's own copy of an example that uses the package, from the
    store the hosted guests share, where the nodes of their runs find it."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.tests._support.curio_account import curios_dataflow, hosted_guests

    hosted_guests(GUEST_TOKEN)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example = curios_dataflow(client, {"name": "Example", "outputs": [], "spec": {"dataflow": {
        "nodes": NODES, "edges": [], "packages": [line_tools.LINE_TOOLS]}}})
    if in_store:
        line_tools.in_store(GUEST_KEY)
    for coord, package in ((NB, [*line_tools.READS, *line_tools.CHANGES]), (EVALUATOR, line_tools.READS)):
        chat = f"/api/agents/projects/{example}/attachments/{_attach(client, _auth(GUEST_TOKEN), example, coord)}"
        resp = client.post(f"{chat}/run", json={"message": "go"}, headers=_auth(GUEST_TOKEN))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        turn = client.get(f"{chat}/session", headers=_auth(GUEST_TOKEN)).get_json()["turns"][-1]
        assert [tool for tool in turn["execution"]["pins"]["tools"] if tool.startswith("test.")] == (
            package if in_store else []), coord


# --- What an agent is told of them ------------------------------------------------------------


def test_a_fenced_run_is_told_each_tools_description_and_a_native_one_is_offered_it_with_its_parameters(
    client, account, scripted,
):
    testing_provider.script_chat_capabilities(tools=True)
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    prepared = _prepared(account, pid, _attach(client, scripted, pid, NB))
    texts = page_texts(line_tools.LINE_TOOLS_DIR)
    # The system turn a run on the fenced protocol gets.
    fenced = _slot(prepared["fenced_system"], "tool-protocol")
    for tool_id in (*line_tools.READS, *line_tools.CHANGES):
        assert f"- {tool_id}: {texts[tool_id.split('/')[1]].description}\n" in fenced, tool_id

    offered = {spec["name"]: spec for spec in prepared["native_tools"]}
    short = offered["test__line-tools___short-lines"]
    assert short["description"] == texts["short-lines"].native_description
    curios = tools.tool_text(tools.PACKAGE_TOOL).parameters
    node_id = tools.tool_text(tools.SHARED_PARAMETERS).parameters["nodeId"]
    assert short["parameters"] == {"type": "object", "properties": {
        "nodeId": {"type": "string", "description": node_id},
        "view": {"type": "string", "description": curios["view"]},
        "layer": {"type": "string", "description": curios["layer"]},
        "key": {"type": "string", "description": curios["key"]},
        "under": {"type": "number", "description": "The length in metres, from 0.5 to 100. 5 when left out."},
        "kind": {"type": "string", "enum": ["short", "tiny"], "description": curios["kind"]},
        "from": {"type": "integer", "description": curios["from"]},
    }}
    drop = offered["test__line-tools___drop-short"]["parameters"]
    assert list(drop["properties"]) == ["nodeId", "view", "layer", "key", "under", "keep", "save"]
    # A call of it that saves gives no length, so none is asked of every call.
    assert "required" not in drop and drop["properties"]["save"]["type"] == "boolean"
    assert offered["test__line-tools___pick-short"]["parameters"]["required"] == ["under"]
    # The text two of its tools share, from the page's own section for them.
    assert drop["properties"]["under"]["description"] == "The length in metres, from 0.5 to 100."
    count = offered["test__line-tools___count"]
    assert count["description"] == texts["count"].description
    assert count["parameters"] == {"type": "object", "properties": {"nodeId": {"type": "string", "description": node_id}}}
    # Curio's own tools are offered as they were.
    curios_own = {spec["name"]: spec for spec in tools.native_tools(_curios(NB))}
    assert curios_own.items() <= offered.items()


def test_a_pick_and_a_request_asked_again_without_it_change_the_skills_of_a_run_and_none_of_its_tools(
    client, account, scripted, picking,  # noqa: F811 - the fixture imported above
):
    """The chat's model picks the package's skill for the message. Its server
    refuses the native request with that skill and without it, so the turn
    goes on fenced and holds it again. Each request offers, or is told of,
    the tools the run was prepared with, and the package's tool answers a
    call there."""
    testing_provider.script_chat_capabilities(tools=True)
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, NB)
    prepared = _prepared(account, pid, att)
    refused = {"error": "tools are not supported", "status": 400}
    testing_provider.push_picks(line_tools.SKILL)
    testing_provider.push_replies(
        refused, refused, _calls("fenced", line_tools.COUNT, {"nodeId": "count"}), "It never ran.")

    answer = _run(client, scripted, pid, att)

    assert (answer["reply"], answer["skills"]["picked"]) == ("It never ran.", [line_tools.SKILL])
    native, without, fenced, last = _run_calls()
    held = [line_tools.SKILL in _wrapped(_slot(call[0], "skills")) for call in (native, without, fenced, last)]
    assert held == [True, False, True, True]
    names = [spec["name"] for spec in prepared["native_tools"]]
    assert {tool_names.wire_name(tool) for tool in (*line_tools.READS, *line_tools.CHANGES)} <= set(names)
    assert [offer["tools"] for offer in testing_provider.offered()[:4]] == [names, names, [], []]
    told = _slot(prepared["fenced_system"], "tool-protocol")
    assert line_tools.COUNT in told
    assert _slot(fenced[0], "tool-protocol") == _slot(last[0], "tool-protocol") == told
    assert _slot(native[0], "tool-protocol") == _slot(without[0], "tool-protocol") != told
    assert last[-1]["content"] == f"[tool result] {line_tools.COUNT}: error\n{NOTHING_RAN}"


def test_a_packages_page_may_word_a_parameter_curio_adds(account):
    key = _user_dir_key(account)
    page = line_tools.in_store(key, package_id="test.worded-tools") / "tools.md"
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("- keep: Lines", "- layer: The lines to thin out.\n- keep: Lines"), encoding="utf-8")
    spec = {"dataflow": {"nodes": [], "edges": [], "packages": ["test.worded-tools@1"]}}
    contracts, _granted = run_tools.for_chat(key, "p", None, spec)
    properties = contracts["test.worded-tools/drop-short"].parameters["properties"]
    assert properties["layer"]["description"] == "The lines to thin out."
    assert properties["key"]["description"] == tools.tool_text(tools.PACKAGE_TOOL).parameters["key"]


# --- What a call of one answers ------------------------------------------------------------------


def _calls(protocol: str, tool_id: str, params: dict) -> str | dict:
    """A reply that calls *tool_id*, a fenced block or a native call."""
    if protocol == "fenced":
        return _tail({"toolRequest": {"tool": tool_id, "params": params}}, prose="")
    return {"text": "", "toolCalls": [{"name": tool_names.wire_name(tool_id), "arguments": params}]}


@pytest.mark.parametrize("protocol", ["fenced", "native"])
@pytest.mark.parametrize("tool_id, params, label, status, why", [
    (line_tools.COUNT, {"nodeId": "count"}, "Count rows", "error", NOTHING_RAN),
    (line_tools.DROP_SHORT, {"nodeId": "count", "under": 5}, "Take out short lines", "refused", NO_MAP),
], ids=["a-read", "a-change"])
def test_a_call_of_a_packages_tool_that_gives_no_answer_says_why_and_the_turn_goes_on(
    client, account, scripted, protocol, tool_id, params, label, status, why,
):
    """The model reads why and answers. The call's record names the tool as
    people do, no card and no change comes of it, and the run is pinned the
    tools it held."""
    testing_provider.script_chat_capabilities(tools=protocol == "native")
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, NB)
    testing_provider.push_replies(_calls(protocol, tool_id, params), "It cannot run here yet.")
    answer = _run(client, scripted, pid, att)
    assert answer["reply"] == "It cannot run here yet."
    assert not answer.get("changes")
    first, second = _run_calls()
    said = second[-1]["content"]
    assert said == (f"[tool result] {tool_id}: {status}\n{why}" if protocol == "fenced" else f"{status}: {why}")
    turn = _turns(client, scripted, pid, att)[-1]
    (call,) = turn["execution"]["toolCalls"]
    assert {key: call[key] for key in ("tool", "status", "label", "reason")} == {
        "tool": tool_id, "status": status, "label": label, "reason": why.splitlines()[0]}
    assert json.loads(call["arguments"]) == params
    assert turn["execution"]["pins"]["tools"] == [
        *_curios(NB), *line_tools.READS, *line_tools.CHANGES, "skill.read"]
    assert not [part for part in turn.get("content") or [] if part["type"] in ("change", "proposal", "card", "packageTool")]


def test_a_streamed_calls_event_names_the_tool_as_people_do(client, account, scripted):
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, NB)
    testing_provider.push_replies(_calls("fenced", line_tools.COUNT, {"nodeId": "count"}), _tail(
        {"toolRequest": {"tool": "node.read", "params": {"nodeId": "none-here"}}}, prose=""), "Done.")
    results = [data for name, data in _stream(client, scripted, pid, att) if name == "tool_result"]
    assert results[0] == {"tool": line_tools.COUNT, "status": "error", "label": "Count rows", "reason": NOTHING_RAN}
    assert results[1]["tool"] == "node.read" and "label" not in results[1]


@pytest.mark.parametrize("protocol", ["fenced", "native"])
def test_a_change_of_a_package_is_refused_to_an_agent_that_does_not_hold_it(client, account, scripted, protocol):
    testing_provider.script_chat_capabilities(tools=protocol == "native")
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, EVALUATOR)
    testing_provider.push_replies(_calls(protocol, line_tools.DROP_SHORT, {"under": 5}), "I only read.")
    _run(client, scripted, pid, att)
    assert agent_text.message("tool-round.not-granted", tool=repr(line_tools.DROP_SHORT)) in _run_calls()[-1][-1]["content"]


def test_a_block_of_a_packages_change_that_does_not_parse_is_corrected_and_never_shown(client, account, scripted):
    """As a change of Curio's own is: the block is held back from the reply,
    and the model is asked for it again."""
    pid = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    att = _attach(client, scripted, pid, NB)
    broken = ('Taking them out.\n\n```curio.v1\n{"toolRequest": {"tool": "' + line_tools.DROP_SHORT
              + '", "params": {"under": 5}\n```')
    testing_provider.push_replies(broken, "Never mind.")
    events = _stream(client, scripted, pid, att)
    shown = "".join(data["text"] for name, data in events if name == "delta")
    assert "Never mind." in shown and "toolRequest" not in shown, shown
    assert [name for name, _data in events].count("tool_revision") == 1


# --- An agent that names a package's tool or skill ---------------------------------------------------


def test_an_agent_that_names_a_packages_tool_holds_it_in_every_dataflow_from_the_shipped_package(
    client, account, shipped, scripted,
):
    """On a dataflow without the package it holds the tool it names. On one
    with it, that tool is still the shipped package's, and the package's other
    tools are the dataflow's copy's. A change it names makes it an agent that
    changes dataflows."""
    without = _project(client, scripted)
    with_it = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    for named, more in ((line_tools.COUNT, [line_tools.SHORT_LINES]),
                        (line_tools.DROP_SHORT, [*line_tools.READS, line_tools.SET_TO_COUNT, line_tools.PICK_SHORT])):
        _user_agent(account, HELPER, tools=["node.read", named])
        for pid, others in ((without, []), (with_it, more)):
            held = _prepared(account, pid, _attach(client, scripted, pid, HELPER))
            assert held["granted"] == ["node.read", named, *others, "skill.read"]
            contracts = held[run_tools.CONTRACTS]
            assert (contracts[named].package.root.parent, contracts[named].package.store_key) == (shipped, None)
            for tool_id in others:
                assert contracts[tool_id].package.store_key == _user_dir_key(account)


@pytest.mark.parametrize("named, there", [
    (["node.read", line_tools.DROP_SHORT], True), (["node.settings.write"], True), (["dataset.install"], True),
    (["node.read", line_tools.COUNT], False),
], ids=["a-packages-change", "a-change-of-curios", "an-install", "reads"])
def test_an_agent_that_only_wrote_of_a_change_is_named_when_its_own_chat_makes_one(
    client, account, shipped, scripted, named, there,
):
    """The Node Builder hands the helper a task and gets words back, which say
    that nothing changed. They send the user to the helper's own chat when it
    holds a tool there that changes the dataflow, one of a package its manifest
    names as one of Curio's, or that proposes an install."""
    _user_agent(account, HELPER, tools=named)
    pid = _project(client, scripted)
    client.post(f"/api/agents/projects/{pid}/install", json={"coord": HELPER}, headers=scripted)
    att = _attach(client, scripted, pid, NB)
    testing_provider.route_by_intent({"tidy the lines": "Take the three stubs out."})
    testing_provider.push_replies(_tail({"delegateRequest": {
        "capability": "conversation.respond", "inputs": {"intent": "tidy the lines"}}}, prose=""),
        "It proposes to take them out.", attachment=att)

    answer = _run(client, scripted, pid, att)

    assert answer["reply"] == "It proposes to take them out."
    ask_there = agent_text.message("delegate.ask-there", agent="My Helper")
    alone = agent_text.message("delegate.in-words-alone", there=f" {ask_there}" if there else "")
    said = _run_calls()[-1][-1]["content"]
    assert said.endswith(f"\nTake the three stubs out.\n{alone}"), said


def test_a_named_tool_is_the_one_of_the_package_the_list_names(client, account, shipped, scripted):
    """At the major the list of the packages that ship names, beside a later
    one of the folder and a package the list does not name, and with another
    copy in the account's store."""
    line_tools.copied(shipped, major=2, change=lambda raw: raw["tools"][0].update(label="Count anything"))
    line_tools.copied(shipped, package_id="test.other-tools")
    line_tools.in_store(_user_dir_key(account), package_id="test.third-tools")
    named = [line_tools.COUNT, "test.other-tools/count", "test.third-tools/count", f"{line_tools.LINE_TOOLS_ID}/none"]
    _user_agent(account, HELPER, tools=named)
    pid = _project(client, scripted)
    held = _prepared(account, pid, _attach(client, scripted, pid, HELPER))
    assert held["granted"] == [line_tools.COUNT, "skill.read"]
    contract = held[run_tools.CONTRACTS][line_tools.COUNT]
    assert (contract.label, contract.package.manifest.dir_name) == ("Count rows", line_tools.LINE_TOOLS)


@pytest.mark.parametrize("needs, held", [
    ({"python": {"shapely": ">=2.0", "Geo_Pandas": ""}}, True),
    ({"python": {"torch": ">=2.0"}}, False),
    ({"packages": {"curio.media": "*"}}, False),
])
def test_a_named_tool_needs_no_more_than_every_account_has(account, tmp_path, monkeypatch, caplog, needs, held):
    root = line_tools.shipped_with(tmp_path / "shipped", monkeypatch, [line_tools.LINE_TOOLS, "curio.builtin@1"])
    line_tools.copied(root, change=lambda raw: raw["dependencies"].update(needs))
    real = builtin.agents_dir().parent / "packages" / "curio.builtin@1"
    (root / real.name).mkdir()
    raw = json.loads((real / "manifest.json").read_text(encoding="utf-8"))
    raw["dependencies"]["python"]["geo-pandas"] = ""
    (root / real.name / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
    _user_agent(account, HELPER, tools=[line_tools.COUNT])
    manifest = agents_catalog._resolve_definition(_user_dir_key(account), HELPER)
    with caplog.at_level(logging.WARNING):
        assert list(run_tools.named_by(manifest)) == ([line_tools.COUNT] if held else [])
    assert any("which not every account has" in record.getMessage() for record in caplog.records) is not held


def test_a_required_tool_no_shipped_package_defines_refuses_the_run(client, account, shipped, scripted):
    """As a required tool Curio does not have does."""
    pid = _project(client, scripted)
    for named, status in ((line_tools.COUNT, 200), ("test.other-tools/count", 422)):
        _user_agent(account, HELPER)
        definition = storage.read_definition_bundle(_user_dir_key(account), HELPER)
        definition["manifest"]["tools"] = [{"id": named, "required": True}]
        storage.write_definition_atomic(
            _user_dir_key(account), HELPER, definition["manifest"], definition["prompts"], replace=True)
        att = _attach(client, scripted, pid, HELPER)
        testing_provider.push_reply("Hello.")
        resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": "go"}, headers=scripted)
        assert resp.status_code == status, resp.get_data(as_text=True)
        testing_provider.reset()


def test_an_agent_that_names_a_packages_skill_holds_it_in_every_dataflow_from_the_shipped_package(
    client, account, shipped, scripted, caplog,
):
    """Listed once, under its own name, from the shipped package: on a dataflow
    without the package, and on one with it, whose own copy says something
    else. The account may take it off the agent and give it back."""
    key = _user_dir_key(account)
    page = line_tools.LINE_TOOLS_DIR / "skills" / line_tools.SKILL / "SKILL.md"
    own = package_dir(key, line_tools.LINE_TOOLS) / "skills" / line_tools.SKILL / "SKILL.md"
    own.write_text(page.read_text(encoding="utf-8") + "\nThe account's copy.\n", encoding="utf-8")
    _user_agent(account, HELPER, skills=["widgets", line_tools.SKILL_REF], preamble="You help.")
    imports.save_imported_agents(key, [HELPER])
    without = _project(client, scripted)
    with_it = _project(client, scripted, packages=[line_tools.LINE_TOOLS], nodes=NODES)
    with caplog.at_level(logging.WARNING, logger=skill_runs.__name__):
        for pid in (without, with_it):
            skills = _prepared(account, pid, _attach(client, scripted, pid, HELPER))["skills"]
            assert skills.names == ["widgets", line_tools.SKILL], pid
            assert skills.catalog[1].folder == shipped / line_tools.LINE_TOOLS / "skills" / line_tools.SKILL
            assert skills.packages == {line_tools.SKILL: line_tools.LINE_TOOLS}
    assert not caplog.records, [record.getMessage() for record in caplog.records]

    def rows() -> tuple[list[str], bool]:
        found = skill_catalog.agent_skill_rows(key, HELPER)
        return [row["name"] for row in found["skills"]], line_tools.SKILL in {row["name"] for row in found["addable"]}

    assert rows() == (["widgets", line_tools.SKILL], False)
    skill_catalog.remove_skill(key, HELPER, line_tools.SKILL)
    assert rows() == (["widgets"], True)
    assert _prepared(account, without, _attach(client, scripted, without, HELPER))["skills"].names == ["widgets"]
    skill_catalog.add_skill(key, HELPER, line_tools.SKILL)
    assert rows() == (["widgets", line_tools.SKILL], False)


def test_a_packages_skill_an_instruction_or_a_capability_names_is_handed_to_its_runs(account, shipped):
    from utk_curio.backend.app.agents.domain.manifest import parse_agent_manifest

    manifest = parse_agent_manifest({
        "id": "agent.test.line-helper", "name": "Line Helper", "category": "canvas", "version": "1.0.0",
        "capabilities": [{"id": "lines.tidy", "contractVersion": "1", "instruction": "tidy",
                          "skills": [line_tools.SKILL_REF]}, {"id": "lines.tell", "contractVersion": "1"}],
        "prompts": {"instruction": {"path": "prompts/chat.md", "skills": [line_tools.SKILL_REF]},
                    "tidy": {"path": "prompts/tidy.md"}},
        "skills": [], "provenance": {"publisher": "me", "trust": "imported"},
    })
    key, spec = _user_dir_key(account), {"dataflow": {"nodes": [], "edges": [], "packages": []}}
    chat = skill_runs.for_chat(key, "p", manifest, spec, {"kind": "canvas"}, None, [])
    assert [skill.name for skill in chat.handed] == [line_tools.SKILL] and chat.catalog == ()
    for capability in ("lines.tidy", "lines.tell"):
        run = skill_runs.for_delegated(key, "p", manifest, capability, {}, spec, None)
        assert [skill.name for skill in run.handed] == [line_tools.SKILL], capability


def test_a_packages_skill_of_a_name_curio_ships_is_left_out(account, shipped, caplog):
    folder = shipped / line_tools.LINE_TOOLS / "skills"
    text = (folder / line_tools.SKILL / "SKILL.md").read_text(encoding="utf-8")
    shutil.move(folder / line_tools.SKILL, folder / "widgets")
    (folder / "widgets" / "SKILL.md").write_text(text.replace("name: short-lines", "name: widgets"), encoding="utf-8")
    _user_agent(account, HELPER, skills=[f"{line_tools.LINE_TOOLS_ID}/widgets", "widgets"])
    key = _user_dir_key(account)
    manifest = agents_catalog._resolve_definition(key, HELPER)
    with caplog.at_level(logging.WARNING, logger=skill_runs.__name__):
        run = skill_runs.for_chat(key, "p", manifest, {"dataflow": {}}, {"kind": "canvas"}, None, [])
    (skill,) = run.catalog
    assert skill.name == "widgets" and skill.folder.parent.name == "skills" and shipped not in skill.folder.parents
    assert any("its name is a skill Curio ships" in record.getMessage() for record in caplog.records)


# --- What an agent's details say ------------------------------------------------------------------------


def test_a_card_names_the_package_of_a_tool_its_manifest_names_and_which_of_a_dataflows_it_holds(
    client, account, shipped, scripted,
):
    _user_agent(account, HELPER, tools=["node.create", line_tools.COUNT, line_tools.DROP_SHORT, "ghost.tool"])
    manifest = agents_catalog._resolve_definition(_user_dir_key(account), HELPER)
    package = {"dirName": line_tools.LINE_TOOLS, "name": line_tools.LINE_TOOLS_NAME}
    assert agents_catalog.agent_tools(manifest) == [
        {"id": line_tools.COUNT, "label": "Count rows", "package": package},
        {"id": "node.create", "label": "Add a node"},
        {"id": line_tools.DROP_SHORT, "label": "Take out short lines", "package": package},
    ]
    listing = client.get("/api/agents/catalog", headers=scripted).get_json()["items"]
    said = {card["id"]: card["packageTools"] for card in listing}
    assert {coord: said[coord.split("@")[0]] for coord in (NB, RS, VA, FIXER, EVALUATOR, DF)} == {
        NB: "all", RS: "all", VA: "all", FIXER: "all", EVALUATOR: "reads", DF: "reads"}
    assert agents_catalog.package_tools(builtin.get_builtin_manifest("agent.curio.dataflow-planner@1")) is None

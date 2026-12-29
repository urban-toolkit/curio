"""A turn runs until its model answers with no tool call.

Every request of a turn offers the tools (``tool_choice`` auto), and no count
of rounds ends it. What else ends a turn keeps what it said and landed, and
says why in a line at the end of its reply (``turn_loop``, "What ends a
turn"): its clock (``policy.TURN_DEADLINE_S``), four rounds in a row that
change nothing (``policy.UNCHANGED_ROUNDS``), and a conversation too long for
the model's context window, which is asked once more with the results of the
calls before the last round left out (``_RunConversation.shrink``). What a
result left out carried can be had again: a skill, one of its files, the
skills a view tool's result handed, and a read's result, which made again is a
result the turn had not had, once.

Runs go through the scripted provider, scripted to call tools natively
(``testing_provider.script_chat_capabilities``). What a test checks is read
as a value (``_message``), so a checkout without these ends fails at an
assertion.
"""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.agents.application.turns import policy, titles
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import READER, _auth, _write_reader
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_user_skills as user_skills

NB = "agent.curio.node-builder@1"
VA = "agent.curio.view-analyst@1"
CA = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
TEMPLATES = [
    {
        "id": "python-computation", "label": "Python Computation",
        "category": "computation", "engine": "python", "editor": "code",
        "description": "Run python analysis code.",
        "inputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "[1,n]"}],
        "outputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "1"}],
    },
]
PATHS = ["run", "run/stream"]
#: The dataflow's nodes, n1 to n12, each read by a call of its own.
NODES = 12
#: The rounds in a row that change nothing after which a turn ends.
UNCHANGED = 4
#: The turn's clock, in minutes.
MINUTES = 15
#: A server's refusal of a request too long for its model's context window,
#: in vLLM's words.
TOO_LONG = {"error": "This model's maximum context length is 32768 tokens. However, your request has 33120 "
                     "input tokens. Please reduce the length of the input messages.", "status": 400}
#: The same refusal in llama.cpp's words.
TOO_LONG_FOR_LLAMA_CPP = {"error": "request (33120 tokens) exceeds the available context size (32768 tokens), try "
                                   "increasing it", "status": 400}
#: A call written as text, in OpenAI's harmony format, as muse-glimmer wrote
#: one (test_native_tools.py's ``CALL_AS_TEXT``).
CALL_AS_TEXT = (
    "<|start|>assistant to=node__read<|message|><atem:function_calls>\n"
    '<atem:invoke name="node__read">\n'
    '<atem:parameter name="nodeId">n1</atem:parameter>\n'
    "</atem:invoke>\n"
    "</atem:function_calls>"
)


def _call(name, arguments=None, call_id=None) -> dict:
    call = {"name": name, "arguments": arguments or {}}
    if call_id:
        call["id"] = call_id
    return call


#: A node the Node Builder adds, which lands at once.
CREATE = {"toolCalls": [_call("node.create", {"nodeType": CA, "content": "return 20", "title": "Twenty"})]}
#: The same call with no code, which its params check refuses.
REFUSED_CREATE = {"toolCalls": [_call("node.create", {"nodeType": CA})]}


@pytest.fixture()
def project(client, user_and_token):
    """A dataflow of :data:`NODES` code nodes, n1 to n12."""
    user, token = user_and_token
    routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(user), templates=TEMPLATES)
    _write_reader(user)
    nodes = [{"id": f"n{i}", "type": CA, "goal": f"return {i}", "content": f"return {i}", "x": 200 * i, "y": 0}
             for i in range(1, NODES + 1)]
    resp = client.post("/api/projects", json={
        "name": "p", "spec": {"dataflow": {"nodes": nodes, "edges": [], "packages": []}}, "outputs": [],
    }, headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


@pytest.fixture()
def headers(client, user_and_token):
    """A scripted configuration as the default, calling tools natively."""
    testing_provider.reset()
    _, token = user_and_token
    h = _auth(token)
    created = client.post("/api/agents/llm/configs", headers=h, json={
        "label": "Scripted", "apiType": "testing", "model": "scripted"})
    assert created.status_code == 201, created.get_json()
    client.put("/api/agents/llm/default", headers=h, json={"configId": created.get_json()["config"]["id"]})
    testing_provider.script_chat_capabilities(tools=True)
    yield h
    testing_provider.reset()


def _attach(client, headers, pid, coord) -> str:
    client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=headers)
    resp = client.post(
        f"/api/agents/projects/{pid}/attachments", json={"coord": coord, "target": {"kind": "canvas"}},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.get_json()
    return resp.get_json()["attachmentId"]


def _ask(client, headers, pid, att, path) -> dict:
    """How the turn asked through *path* ended: the blocking answer's body,
    or the stream's ``done``."""
    resp = client.post(
        f"/api/agents/projects/{pid}/attachments/{att}/{path}", json={"message": "go"}, headers=headers,
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    if path == "run":
        return resp.get_json()
    events = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    kind, done = events[-1]
    assert kind == "done", events[-1]
    return done


def _last_turn(client, headers, pid, att) -> dict:
    turns = client.get(f"/api/agents/projects/{pid}/attachments/{att}/session", headers=headers).get_json()["turns"]
    return turns[-1]


def _is_title(messages: list) -> bool:
    return bool(messages) and messages[0].get("content") == titles.title_prompt()


def _run_calls() -> list[list]:
    """The captured message lists of the turn's own requests, the title's left out."""
    return [messages for messages in testing_provider.captured() if not _is_title(messages)]


def _offered() -> list[dict]:
    return [offer for offer, messages in zip(testing_provider.offered(), testing_provider.captured())
            if not _is_title(messages)]


def _message(message_id: str, **values) -> str | None:
    """The message *message_id* of messages.md, filled; None when the page
    has no such message."""
    try:
        return agent_text.message(message_id, **values)
    except agent_text.AgentTextError:
        return None


def _tool_message(messages: list, call_id: str) -> dict | None:
    """The tool message that answers the call *call_id* in *messages*."""
    return next((m for m in messages if m.get("role") == "tool" and m.get("tool_call_id") == call_id), None)


class TestATurnRunsUntilItsModelAnswers:
    @pytest.mark.parametrize("path", PATHS)
    def test_twelve_calls_in_a_row_all_run_and_the_answer_ends_the_turn(self, client, headers, project, path):
        """Twelve reads, each of a node of its own, then an answer: every
        request offers the tools, every call runs, and the answer is the
        reply."""
        att = _attach(client, headers, project, READER)
        reads = [{"toolCalls": [_call("node.read", {"nodeId": f"n{i}"})]} for i in range(1, NODES + 1)]
        testing_provider.push_replies(*reads, "All twelve nodes read.")
        ended = _ask(client, headers, project, att, path)
        assert ended.get("reply") == "All twelve nodes read.", ended
        assert len(_run_calls()) == NODES + 1
        assert [offer["toolChoice"] for offer in _offered()] == ["auto"] * (NODES + 1)
        execution = _last_turn(client, headers, project, att)["execution"]
        assert [(c["tool"], c["status"]) for c in execution["toolCalls"]] == [("node.read", "ok")] * NODES
        assert (execution["status"], execution.get("endedBy"), execution.get("rounds")) == (
            "ok", "answer", NODES + 1), execution

    @pytest.mark.parametrize("path", PATHS)
    def test_a_call_written_as_text_every_round_ends_the_turn_after_four_requests(
            self, client, headers, project, path):
        """A call written as text is asked for as a call, a round that
        changes nothing: the fourth in a row ends the turn with its line, and
        no piece of the markup reaches the reply."""
        att = _attach(client, headers, project, READER)
        testing_provider.push_replies(*[CALL_AS_TEXT] * (2 * UNCHANGED))
        ended = _ask(client, headers, project, att, path)
        assert len(_run_calls()) == UNCHANGED
        assert [offer["toolChoice"] for offer in _offered()] == ["auto"] * UNCHANGED
        line = _message("turn.ended-unchanged", rounds=UNCHANGED)
        assert line is not None and ended.get("reply") == line, ended
        assert "<|" not in json.dumps(ended), ended
        execution = _last_turn(client, headers, project, att)["execution"]
        assert "toolCalls" not in execution
        assert (execution["status"], execution.get("endedBy"), execution.get("rounds")) == (
            "ok", "unchanged", UNCHANGED), execution


class TestWhatElseEndsATurn:
    @pytest.mark.parametrize("path", PATHS)
    @pytest.mark.parametrize("end", ["clock", "unchanged", "context"])
    def test_a_turn_that_ends_before_its_answer_keeps_what_landed_and_says_why(
            self, client, user_and_token, headers, project, monkeypatch, end, path):
        """The Node Builder adds a node, which lands, then the turn ends
        another way: its clock passes 15 minutes as the model answers its
        second request, whose call does not run; four creates in a row are
        refused; or its server refuses the conversation as too long, asked
        once more with the older results left out, and again. The node stays,
        and the reply ends with the line of what ended the turn."""
        user, _ = user_and_token
        att = _attach(client, headers, project, NB)
        if end == "clock":
            monkeypatch.setattr(
                policy, "_turn_clock", lambda: 0.0 if len(_run_calls()) < 2 else float(10 ** 9), raising=False,
            )
            script = [CREATE, {"text": "Adding another.", "toolCalls": [
                _call("node.create", {"nodeType": CA, "content": "return 30", "title": "Thirty"})]}]
            line, requests, tools = _message("turn.ended-at-deadline", minutes=MINUTES), 2, ["node.create"]
        elif end == "unchanged":
            script = [CREATE, *[REFUSED_CREATE] * UNCHANGED]
            line, requests = _message("turn.ended-unchanged", rounds=UNCHANGED), 1 + UNCHANGED
            tools = ["node.create"] * (1 + UNCHANGED)
        else:
            # A change's result is never left out: two reads follow it, and
            # the first read's is the one the refusal leaves out.
            script = [CREATE, *[{"toolCalls": [_call("node.read", {"nodeId": f"n{i}"})]} for i in (1, 2)],
                      TOO_LONG, TOO_LONG]
            line, requests = _message("turn.ended-context-full"), 5
            tools = ["node.create", "node.read", "node.read"]
        testing_provider.push_replies(*script)
        ended = _ask(client, headers, project, att, path)
        assert line is not None and str(ended.get("reply")).endswith(line), ended
        assert len(_run_calls()) == requests
        assert [p["tool"] for p in ended["content"] if p["type"] == "change"] == ["node.create"], ended["content"]
        nodes = projects_storage.read_spec(_user_dir_key(user), project)["dataflow"]["nodes"]
        assert [n.get("content") for n in nodes if n["id"] not in {f"n{i}" for i in range(1, NODES + 1)}] == [
            "return 20"], nodes
        execution = _last_turn(client, headers, project, att)["execution"]
        assert [c["tool"] for c in execution["toolCalls"]] == tools, execution["toolCalls"]
        assert (execution["status"], execution.get("endedBy")) == ("ok", end), execution
        if end == "context":
            *_, refused, again = _run_calls()
            # The create's call, then the two reads', in the order made.
            created, first_read, _ = [c["id"] for m in again if m.get("role") == "assistant"
                                      for c in m.get("tool_calls") or ()]
            # The node's result stays whole, and the first read's is one line.
            kept = _tool_message(refused, created)
            assert kept is not None and _tool_message(again, created) == kept, _tool_message(again, created)
            left_out = _message("tool-round.result-left-out", call='node.read {"nodeId":"n1"}')
            assert left_out is not None and _tool_message(again, first_read)["content"] == left_out

    @pytest.mark.parametrize("refusal", [TOO_LONG, TOO_LONG_FOR_LLAMA_CPP], ids=["vllm", "llama.cpp"])
    @pytest.mark.parametrize("path", PATHS)
    def test_a_request_too_long_is_asked_once_more_with_the_older_results_left_out(
            self, client, headers, project, path, refusal):
        """The server refuses the third request as too long. It is asked once
        more, the same conversation but for the first call's result, now one
        line that names the call; the last round's result stays whole, every
        call keeps its one answer, and the answer ends the turn."""
        att = _attach(client, headers, project, READER)
        testing_provider.push_replies(
            {"text": "Reading the dataflow.", "toolCalls": [_call("dataflow.read", call_id="c1")]},
            {"toolCalls": [_call("node.read", {"nodeId": "n1"}, "c2")]},
            refusal,
            "Node n1 returns 1.",
        )
        ended = _ask(client, headers, project, att, path)
        assert ended.get("reply") == "Reading the dataflow.\n\nNode n1 returns 1.", ended
        calls = _run_calls()
        assert len(calls) == 4, len(calls)
        _, second, refused, again = calls
        whole = _tool_message(refused, "c1")
        # Nothing is left out before the server refuses.
        assert whole is not None and whole == _tool_message(second, "c1"), whole
        line = _message("tool-round.result-left-out", call="dataflow.read {}")
        assert line is not None and "\n" not in line
        assert whole["content"] != line
        assert _tool_message(again, "c1") == {**whole, "content": line}, _tool_message(again, "c1")
        kept = _tool_message(refused, "c2")
        assert kept is not None and _tool_message(again, "c2") == kept, _tool_message(again, "c2")
        assert len(again) == len(refused)
        assert [m for m in again if m.get("role") != "tool"] == [m for m in refused if m.get("role") != "tool"]
        for messages in (refused, again):
            asked = [c["id"] for m in messages if m.get("role") == "assistant" for c in m.get("tool_calls") or ()]
            answered = [m["tool_call_id"] for m in messages if m.get("role") == "tool"]
            assert asked == answered == ["c1", "c2"], (asked, answered)
        assert [offer["toolChoice"] for offer in _offered()] == ["auto"] * 4
        execution = _last_turn(client, headers, project, att)["execution"]
        assert [(c["tool"], c["status"]) for c in execution["toolCalls"]] == [
            ("dataflow.read", "ok"), ("node.read", "ok")], execution["toolCalls"]
        assert (execution["status"], execution.get("endedBy"), execution.get("rounds")) == (
            "ok", "answer", 3), execution


class TestWhatALeftOutResultCarriedIsHadAgain:
    """The line of a result left out says to make its call again if the model
    still needs it, and the call made again brings what the result carried."""

    @pytest.mark.parametrize("path", PATHS)
    @pytest.mark.parametrize("what", ["skill", "file"])
    def test_a_skill_or_its_file_left_out_is_read_again(self, client, headers, project, what, path):
        """The Node Builder reads a skill of the account's own, or one of its
        files; that result is left out, and the same call made again brings
        the same text, never the line that the conversation holds it already.
        Read a third time, the conversation does hold it, and the line says
        so. The turn records the skill once."""
        files = {"SKILL.md": user_skills._skill_md(), "references/species.md": "Oak, elm, maple."}
        given = client.post(user_skills.IMPORT, headers=headers, content_type="multipart/form-data",
                            data=user_skills._form(files, agents=[NB]))
        assert given.status_code == 201, given.get_data(as_text=True)
        read, text, already = {
            "skill": ({"name": user_skills.NAME}, "Count trees by block.",
                      _message("skills.already-loaded", name=user_skills.NAME)),
            "file": ({"name": user_skills.NAME, "path": "references/species.md"}, "Oak, elm, maple.",
                     _message("skills.file-already-read", name=user_skills.NAME, path="references/species.md")),
        }[what]
        att = _attach(client, headers, project, NB)
        testing_provider.push_replies(
            {"toolCalls": [_call("skill.read", read, "c1")]},
            {"toolCalls": [_call("node.read", {"nodeId": "n1"}, "c2")]},
            TOO_LONG,
            {"toolCalls": [_call("skill.read", read, "c3")]},
            {"toolCalls": [_call("skill.read", read, "c4")]},
            "Done.",
        )
        ended = _ask(client, headers, project, att, path)
        assert ended.get("reply") == "Done.", ended
        _, second, *_, last = _run_calls()
        whole = _tool_message(second, "c1")["content"]
        assert text in whole, whole
        assert _tool_message(last, "c1")["content"] == _message(
            "tool-round.result-left-out", call=f"skill.read {json.dumps(read, separators=(',', ':'))}")
        assert _tool_message(last, "c3")["content"] == whole, _tool_message(last, "c3")
        assert already is not None and _tool_message(last, "c4")["content"] == already, _tool_message(last, "c4")
        execution = _last_turn(client, headers, project, att)["execution"]
        assert execution.get("skillsLoaded") == ([user_skills.NAME] if what == "skill" else None), execution

    @pytest.mark.parametrize("path", PATHS)
    def test_the_skills_a_views_result_handed_are_had_again_once_it_was_left_out(self, client, headers, path):
        """The View Analyst's first result on the chart hands its chat on the
        canvas the chart's skills, and is left out. The model reads one of
        them, which comes whole, then asks of the chart again, whose result
        hands the others again. The turn records each once."""
        nodes = [{"id": "n1", "type": CA, "goal": "", "content": "return 1", "x": 0, "y": 0},
                 {"id": "chart", "type": CHART, "goal": "", "content": "{}", "x": 200, "y": 0}]
        made = client.post("/api/projects", headers=headers, json={
            "name": "chart", "outputs": [], "spec": {"dataflow": {"nodes": nodes, "edges": [], "packages": []}}})
        assert made.status_code == 201, made.get_data(as_text=True)
        project = made.get_json()["id"]
        att = _attach(client, headers, project, VA)
        testing_provider.push_replies(
            {"toolCalls": [_call("view.picture", {"nodeId": "chart"}, "c1")]},
            {"toolCalls": [_call("node.read", {"nodeId": "n1"}, "c2")]},
            TOO_LONG,
            {"toolCalls": [_call("skill.read", {"name": "vega-lite-views"}, "c3")]},
            {"toolCalls": [_call("view.picture", {"nodeId": "chart"}, "c4")]},
            "Done.",
        )
        ended = _ask(client, headers, project, att, path)
        assert ended.get("reply") == "Done.", ended
        _, second, *_, last = _run_calls()

        def held(messages, call_id) -> list[str]:
            return re.findall(r'<skill_content name="([^"]+)">', _tool_message(messages, call_id)["content"])

        handed = held(second, "c1")
        assert len(handed) > 1 and "vega-lite-views" in handed, handed
        assert held(last, "c1") == [], _tool_message(last, "c1")
        assert held(last, "c3") == ["vega-lite-views"], _tool_message(last, "c3")["content"][:300]
        assert held(last, "c4") == [name for name in handed if name != "vega-lite-views"], held(last, "c4")
        execution = _last_turn(client, headers, project, att)["execution"]
        assert execution["skillsLoaded"] == handed, execution["skillsLoaded"]

    @pytest.mark.parametrize("path", PATHS)
    def test_reads_made_again_once_left_out_are_no_rounds_that_changed_nothing(self, client, headers, project, path):
        """Five nodes read, the first four's results left out: the model reads
        those four again, one after the other, and each answers what it did
        before. The conversation held none of them any more, so the turn goes
        on to its answer."""
        att = _attach(client, headers, project, READER)
        reads = [{"toolCalls": [_call("node.read", {"nodeId": f"n{i}"})]} for i in range(1, UNCHANGED + 2)]
        testing_provider.push_replies(*reads, TOO_LONG, *reads[:UNCHANGED], "All five read.", attachment=att)
        ended = _ask(client, headers, project, att, path)
        assert ended.get("reply") == "All five read.", ended
        assert testing_provider.pending() == 0
        assert _last_turn(client, headers, project, att)["execution"].get("endedBy") == "answer"

    @pytest.mark.parametrize("path", PATHS)
    def test_two_results_that_never_fit_together_still_end_the_turn(self, client, headers, project, path):
        """Each of two reads leaves the other out, round after round: each made
        again counts once as a result the turn had not had, and from then on
        as a round that changed nothing, so the fourth ends the turn."""
        att = _attach(client, headers, project, READER)
        one, two = ({"toolCalls": [_call("node.read", {"nodeId": node})]} for node in ("n1", "n2"))
        testing_provider.push_replies(one, two, *[TOO_LONG, one, TOO_LONG, two] * 3, "Not asked for.", attachment=att)
        ended = _ask(client, headers, project, att, path)
        line = _message("turn.ended-unchanged", rounds=UNCHANGED)
        assert line is not None and ended.get("reply") == line, ended
        assert (len(_run_calls()), testing_provider.pending()) == (14, 1)
        assert _last_turn(client, headers, project, att)["execution"].get("endedBy") == "unchanged"

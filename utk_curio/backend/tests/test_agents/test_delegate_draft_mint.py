"""dev/90 commit 3 — the delegate-draft mint: a successful package-authoring
delegation whose bounded child reply parses as a build request becomes a
runtime-minted, reviewed ``package.draft.apply`` proposal at the parent's
attachment (the dev/73 one-mint-policy extended). Covers the payload
extractor, the happy paths from the Researcher and the Dataflow Builder to the
Node Builder's package-writing mode, the Node Builder asking its own mode,
recoverable failures (unparseable reply, invalid draft), the grant gate (an
agent of the user's own without the draft tool), and injection resistance
(draft-shaped text outside the delegation-result path never mints).
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.turns.delegates import _extract_draft_params
from utk_curio.backend.app.packages.builder import jobs as build_jobs

RESEARCHER = "agent.curio.researcher@1"
NODE_BUILDER = "agent.curio.node-builder@1"
DATAFLOW_BUILDER = "agent.curio.dataflow-builder@1"
#: The agent whose package-writing mode a package-authoring delegation reaches.
WRITER = NODE_BUILDER


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


#: Why the draft's node type is new: a draft that adds a template carries one.
JUSTIFICATION = (
    "Considered curio.builtin/data-summary and curio.builtin/vis-simple: "
    "neither keeps a research note with its own title and color."
)


def _draft(color="pink"):
    return {
        "mode": "create",
        "target": "ai.agent.notes@1",
        "justification": JUSTIFICATION,
        "manifest": {
            "id": "ai.agent.notes",
            "version": "1.0.0",
            "name": "Agent Notes",
            "publisher": "Agent",
            "description": "Post-it style notes",
            "license": "MIT",
            "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
            "permissions": [],
            "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "note-kind", "label": "Research note",
                "category": "visualization", "engine": "python",
                "editor": "code", "hasCode": True, "hasWidgets": False,
                "hasGrammar": False, "inputPorts": [], "outputPorts": [],
                "source": "starters/note-kind/Default.py",
            }],
        },
        "files": {"starters/note-kind/Default.py": {"text": "return input_0\n"}},
        "nodes": [{
            "templateId": "note-kind", "title": "Note",
            "content": "# Findings", "appearance": {"backgroundColor": color},
        }],
    }


class TestExtractDraftParams:
    def test_bare_json_object(self):
        assert _extract_draft_params(json.dumps(_draft()))["target"] == "ai.agent.notes@1"

    def test_fenced_block_and_package_draft_wrapper(self):
        text = ("Here is the draft you asked for:\n\n```json\n"
                + json.dumps({"packageDraft": _draft()}) + "\n```\n")
        assert _extract_draft_params(text)["mode"] == "create"
        plain_fence = "```\n" + json.dumps(_draft()) + "\n```"
        assert _extract_draft_params(plain_fence)["mode"] == "create"

    def test_chatty_json_without_draft_shape_is_none(self):
        # Arbitrary JSON never parses as a draft by accident: mode+manifest
        # are both required.
        assert _extract_draft_params(json.dumps({"mode": "create"})) is None
        assert _extract_draft_params(json.dumps({"manifest": {}})) is None
        assert _extract_draft_params(json.dumps({"answer": 42})) is None
        assert _extract_draft_params(json.dumps([_draft()])) is None

    def test_prose_and_empty_are_none(self):
        assert _extract_draft_params("I could not author the package.") is None
        assert _extract_draft_params("") is None
        assert _extract_draft_params(None) is None

    def test_instruction_faithful_tool_request_shape_unwraps(self):
        # dev/90 A7 — the live failure: a tool-less child following its own
        # tool teaching emits a curio.v1 package.draft.apply toolRequest; the
        # extractor unwraps the params (and never executes anything).
        tail = ("Here is the draft.\n\n```curio.v1\n"
                + json.dumps({"toolRequest": {"tool": "package.draft.apply",
                                              "params": _draft()}})
                + "\n```")
        assert _extract_draft_params(tail)["target"] == "ai.agent.notes@1"
        # Bare (unfenced) toolRequest JSON works too.
        bare = json.dumps({"toolRequest": {"tool": "package.draft.apply",
                                           "params": _draft()}})
        assert _extract_draft_params(bare)["mode"] == "create"
        # A DIFFERENT tool's request never unwraps into a draft.
        other = json.dumps({"toolRequest": {"tool": "node.create",
                                            "params": _draft()}})
        assert _extract_draft_params(other) is None


def _delegate_tail(inputs='{"look": "post-it style notes"}'):
    return (
        '```curio.v1\n{"delegateRequest": {"capability": "node.kind.author", '
        '"inputs": ' + inputs + "}}\n```"
    )


def _project(client, token):
    resp = client.post("/api/projects", json={
        "name": "p",
        "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}},
        "outputs": [],
    }, headers=_auth(token))
    assert resp.status_code == 201
    return resp.get_json()["id"]


def _setup(client, token, project_id, monkeypatch, *, parent=RESEARCHER, replies):
    """Install the parent and the Node Builder, whose package-writing mode the
    delegation reaches, attach the parent (canvas), and script the shared
    provider mock (parent and child calls in order)."""
    client.post(f"/api/agents/projects/{project_id}/install",
                json={"coord": parent}, headers=_auth(token))
    client.post(f"/api/agents/projects/{project_id}/install",
                json={"coord": WRITER}, headers=_auth(token))
    att_id = client.post(
        f"/api/agents/projects/{project_id}/attachments",
        json={"coord": parent, "target": {"kind": "canvas"}},
        headers=_auth(token),
    ).get_json()["attachmentId"]
    calls = []

    def _fake_run(config, messages, **kwargs):
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append(messages)
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr(
        'utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
    return att_id, calls


def _run(client, token, project_id, att_id, message="post-it my findings"):
    return client.post(
        f"/api/agents/projects/{project_id}/attachments/{att_id}/run",
        json={"message": message}, headers=_auth(token),
    )


#: An agent of the user's own that asks the Node Builder to write a package
#: and does not hold package.draft.apply. Every agent Curio ships that asks
#: for a package holds that tool, so the grant gate is tested on this one.
WITHOUT_THE_DRAFT_TOOL = "agent.test.my-planner@1"


def _write_agent_without_the_draft_tool(user_key: str) -> str:
    """Put ``WITHOUT_THE_DRAFT_TOOL`` in *user_key*'s agent store: a canvas
    agent that reads the dataflow, proposes nodes, and delegates package
    writing to the Node Builder's writing mode."""
    from utk_curio.backend.app.agents.repositories import storage

    agent_id, major = WITHOUT_THE_DRAFT_TOOL.split("@", 1)
    storage.write_definition_atomic(user_key, WITHOUT_THE_DRAFT_TOOL, {
        "id": agent_id, "name": "My Planner", "category": "canvas",
        "version": f"{major}.0.0",
        "capabilities": [{"id": "conversation.respond", "contractVersion": "1"}],
        "compatibleTargets": [{"kind": "canvas", "requires": []}],
        "tools": [{"id": "dataflow.read"}, {"id": "node.create"}],
        "delegatesTo": [{
            "id": "agent.curio.node-builder",
            "capabilities": ["package.build", "package.extend", "node.kind.author"],
        }],
        "provenance": {"publisher": "me", "trust": "imported"},
        "prompts": {"instruction": {"path": "prompts/instruction.md", "variables": []}},
    }, {"prompts/instruction.md": "Answer briefly."}, replace=True)
    return WITHOUT_THE_DRAFT_TOOL


@pytest.fixture(autouse=True)
def _fresh_jobs():
    build_jobs.reset_registry()
    yield
    build_jobs.reset_registry()


class TestDelegateDraftMint:
    def test_researcher_delegation_mints_the_reviewed_draft(
            self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        from .test_routes_proposals import TestNodeCreate

        user, token = user_and_token
        pid = _project(client, token)
        # No notes template anywhere: a built-in package without the Note, the
        # store in which the Researcher asks for a notes package.
        with client.application.app_context():
            TestNodeCreate()._write_builtin_package(_user_dir_key(user))
        child_reply = "```json\n" + json.dumps({"packageDraft": _draft()}) + "\n```"
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),          # parent round 1: delegate authoring
            child_reply,               # CHILD (the writing mode): the draft
            "Proposed — review above.",  # parent round 2: final prose
        ])
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        assert "None of these renders a note" in calls[0][0]["content"]
        parts = run.get_json()["content"]
        proposal = next(p for p in parts if p["type"] == "proposal")
        assert proposal["tool"] == "package.draft.apply"
        assert proposal["pins"]["target"] == "ai.agent.notes@1"
        # The delegation trace rides the same turn (dev/72 compact entry).
        assert any(p["type"] == "delegation" for p in parts)
        # The parent's follow-up round saw the mint outcome, not raw JSON.
        assert "proposal" in calls[2][-1]["content"]

        # Apply promotes + creates the note with the normalized color.
        resp = client.post(
            f"/api/agents/projects/{pid}/attachments/{att_id}"
            f"/proposals/{proposal['proposalId']}/apply",
            headers=_auth(token),
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["requiresRegistryRefresh"] is True
        assert body["installedPackage"]["dirName"] == "ai.agent.notes@1"
        created = body["createdNodes"][0]
        assert created["metadata"]["appearance"]["backgroundColor"] == "#fbd3e0"
        with client.application.app_context():
            user_key = _user_dir_key(user)
        spec = projects_storage.read_spec(user_key, pid)
        assert any(n.get("metadata", {}).get("appearance", {}).get("backgroundColor")
                   == "#fbd3e0" for n in spec["dataflow"]["nodes"])

    def test_unparseable_child_reply_is_recoverable_data(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """dev/93 D5: still recoverable data, but now the parent is told WHAT
        was wrong and told not to rename the package. The old message ("refine
        the delegation inputs and try again") carried no parse error, so the
        parent's "refinement" was to re-delegate under a different package id
        — which is how one weather question produced two packages."""
        _, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            "I sketched an approach but produced no draft.",
            "Understood — I'll tell the user.",
        ])
        run = _run(client, token, pid, att_id)
        parts = run.get_json()["content"]
        assert all(p["type"] != "proposal" for p in parts)
        # The parent's next turn carries the real reason and the guardrail.
        handed_back = calls[-1][-1]["content"]
        assert "no JSON build request found" in handed_back
        assert "different package name" in handed_back
        # And the delegation card reports the OUTCOME, not just that the child
        # ran: "ok" beside "produced no draft" is what taught the parent
        # nothing (content.py derives the label from what we pass here).
        card = next(p for p in parts if p["type"] == "delegation")
        assert card["status"] == "failed"

    def test_invalid_draft_refuses_via_the_one_mint_path(
            self, client, user_and_token, tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        bad = _draft(color="rgb(1,2,3)")  # the shared appearance utility refuses
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": bad}),
            "ok",
        ])
        run = _run(client, token, pid, att_id)
        assert all(p["type"] != "proposal" for p in run.get_json()["content"])
        assert "invalid build request" in calls[2][-1]["content"]

    def test_the_dataflow_builders_delegated_draft_mints_the_reviewed_draft(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Issue #917: the Dataflow Builder hands a package-scale step to the
        Node Builder's package-writing mode. It holds the draft tool, so the
        draft comes back in its own chat as a reviewed proposal, as one the
        Researcher asks for does, never as text only."""
        _, token = user_and_token
        pid = _project(client, token)
        child_reply = "```json\n" + json.dumps({"packageDraft": _draft()}) + "\n```"
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=DATAFLOW_BUILDER, replies=[
            _delegate_tail(),                        # it asks for node.kind.author
            child_reply,                             # the writing mode replies with a draft
            "Proposed, review the package above.",   # its next round
        ])
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]

        entry = next((p for p in parts if p["type"] == "delegation"), None)
        assert entry is not None, f"the Dataflow Builder's turn holds no delegation: {parts}"
        assert (entry["coord"], entry["capability"]) == (WRITER, "node.kind.author")
        proposals = [p for p in parts if p["type"] == "proposal"]
        assert len(proposals) == 1, (
            "the package draft did not reach review in the Dataflow Builder's chat; "
            f"the delegation reads {entry['status']}: {entry['summary']}"
        )
        proposal = proposals[0]
        assert entry["status"] == "ok", entry
        assert proposal["tool"] == "package.draft.apply"
        assert proposal["status"] == "pending"
        assert proposal["pins"]["target"] == "ai.agent.notes@1"
        # Its next round is told a proposal awaits review.
        assert "proposal" in calls[2][-1]["content"]

        # The Dataflow Builder's card holds it for review.
        cards = client.get(
            f"/api/agents/projects/{pid}/attachments", headers=_auth(token),
        ).get_json()["attachments"]
        active = next(c for c in cards if c["attachmentId"] == att_id)["activeProposal"]
        assert (active["proposalId"], active["tool"], active["status"]) == (
            proposal["proposalId"], "package.draft.apply", "pending")

        # Applying it in the Dataflow Builder's chat installs the package.
        resp = client.post(
            f"/api/agents/projects/{pid}/attachments/{att_id}"
            f"/proposals/{proposal['proposalId']}/apply",
            headers=_auth(token),
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["requiresRegistryRefresh"] is True
        assert body["installedPackage"]["dirName"] == "ai.agent.notes@1"

    def test_parent_without_the_grant_keeps_text_only(
            self, client, user_and_token, tmp_curio, monkeypatch):
        # An agent that delegates package writing but does NOT declare
        # package.draft.apply: the child's draft stays text, never a mint.
        # Every agent Curio ships that delegates package writing holds the
        # tool, so the parent is an agent of the user's own.
        from utk_curio.backend.app.agents.application import catalog
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        pid = _project(client, token)
        with client.application.app_context():
            user_key = _user_dir_key(user)
        parent = _write_agent_without_the_draft_tool(user_key)
        manifest = catalog._resolve_definition(user_key, parent)
        assert manifest is not None and manifest.delegates(WRITER.split("@", 1)[0], "node.kind.author")
        assert "package.draft.apply" not in [t.id for t in manifest.tools]
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=parent,
                               replies=[
                                   _delegate_tail(),
                                   json.dumps(_draft()),
                                   "Summarizing the draft for you.",
                               ])
        run = _run(client, token, pid, att_id)
        parts = run.get_json()["content"]
        assert all(p["type"] != "proposal" for p in parts)
        assert "not\ngranted" in calls[2][-1]["content"] or (
            "not granted" in calls[2][-1]["content"].replace("\n", " "))
        # The writing mode ran and its draft came back, and the delegation
        # card reports that nothing was proposed.
        entry = next(p for p in parts if p["type"] == "delegation")
        assert (entry["coord"], entry["capability"], entry["status"]) == (
            WRITER, "node.kind.author", "failed")

    def test_the_node_builders_own_writing_mode_mints_the_reviewed_draft(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The Node Builder asks its own package-writing mode and holds the
        draft tool, so the draft becomes a reviewed proposal in its chat
        rather than text. The mode is its own, for no node, so no chat of
        the delegate's opens: the record rides this turn."""
        _, token = user_and_token
        pid = _project(client, token)
        child_reply = "```json\n" + json.dumps({"packageDraft": _draft()}) + "\n```"
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER, replies=[
            _delegate_tail(),
            child_reply,
            "Proposed, review the package above.",
        ])
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]
        proposal = next(p for p in parts if p["type"] == "proposal")
        assert proposal["tool"] == "package.draft.apply"
        assert proposal["pins"]["target"] == "ai.agent.notes@1"
        entry = next(p for p in parts if p["type"] == "delegation")
        assert (entry["coord"], entry["capability"], entry["status"]) == (
            NODE_BUILDER, "node.kind.author", "ok")
        assert entry["attachmentId"] is None
        # The child ran the writing mode, not the Node Builder's chat.
        from utk_curio.backend.app.agents.domain import builtin

        child_system = calls[1][0]["content"]
        assert builtin.read_prompt_text(NODE_BUILDER, "node.kind.author").strip() in child_system
        assert builtin.read_prompt_text(NODE_BUILDER, "instruction").strip() not in child_system
        cards = client.get(
            f"/api/agents/projects/{pid}/attachments", headers=_auth(token),
        ).get_json()["attachments"]
        assert [c["attachmentId"] for c in cards] == [att_id]

    def test_draft_shaped_chat_text_never_mints(
            self, client, user_and_token, tmp_curio, monkeypatch):
        # Injection resistance: only the delegation-result path mints. A
        # PARENT reply carrying draft-shaped JSON as prose is just text.
        _, token = user_and_token
        pid = _project(client, token)
        att_id, _ = _setup(client, token, pid, monkeypatch, replies=[
            "Here is a draft you could apply yourself:\n\n"
            + json.dumps({"packageDraft": _draft()}),
        ])
        run = _run(client, token, pid, att_id)
        parts = run.get_json()["content"]
        assert all(p["type"] != "proposal" for p in parts)


class TestLargeLookSpecDelegation:
    """dev/90 A6 — the live-screenshot regression: the Researcher's authoring
    delegation carries the FULL post-it look specification plus findings
    (well past the classic 3KB inputs cap) and must still parse, delegate,
    and mint — never fail open as visible JSON text."""

    def test_researcher_delegation_with_full_look_spec_mints(
            self, client, user_and_token, tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        look_spec = {
            "look": "post-it note",
            "requirements": (
                "a roughly square note surface with a small header title and a "
                "scrollable bounded body; safe plain text or simple markdown "
                "(headings, bullets, bold, https links) — never raw HTML; a "
                "quiet placeholder when empty; per-instance "
                "appearance.backgroundColor from the palette or six-digit hex "
                "with readable derived text; no Run control, no ports, no code "
                "editor, no Python, no network. " + "detail " * 700
            ),
            "findings": [
                {"title": "Cool roofs in Chicago",
                 "content": "cooler roof surfaces in summer: https://heat.test/chicago-cool-roofs"},
            ],
        }
        tail = _delegate_tail(inputs=json.dumps(look_spec))
        assert len(tail.encode()) > 4096  # past the classic whole-tail cap
        att_id, _ = _setup(client, token, pid, monkeypatch, replies=[
            tail,
            json.dumps({"packageDraft": _draft()}),
            "Proposed — the note awaits your review.",
        ])
        run = _run(client, token, pid, att_id,
                   message="how much do cool roofs lower summer surface temperatures in Chicago?")
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]
        proposal = next(p for p in parts if p["type"] == "proposal")
        assert proposal["tool"] == "package.draft.apply"
        # The delegation EXECUTED — its trace exists and no raw JSON text of
        # the request leaked into the visible reply parts.
        assert any(p["type"] == "delegation" for p in parts)
        texts = [p.get("text", "") for p in parts if p.get("type") == "markdown"]
        assert not any("delegateRequest" in t for t in texts)


class TestChildAnswersInToolRequestShape:
    """dev/90 A7 route replay of the live screenshots: the package-writing
    child answers with a curio.v1 toolRequest tail (it is tool-less as a
    delegate), and the runtime unwraps and mints anyway."""

    def test_delegation_mints_from_the_tool_request_reply(
            self, client, user_and_token, tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        child_reply = (
            "I authored the Research Notes package as requested.\n\n"
            "```curio.v1\n"
            + json.dumps({"toolRequest": {"tool": "package.draft.apply",
                                          "params": _draft()}})
            + "\n```"
        )
        att_id, _ = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            child_reply,
            "Proposed — the notes package awaits your review.",
        ])
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]
        proposal = next(p for p in parts if p["type"] == "proposal")
        assert proposal["tool"] == "package.draft.apply"
        assert proposal["pins"]["target"] == "ai.agent.notes@1"


class TestAuthoringInputEnrichment:
    """dev/90 A8 — tool-less authoring delegates receive the build-request
    contract server-side (the dev/67-6 enrichment pattern): the live child
    invented 'package'/'behaviors'/'behaviorKey' twice because no one in the
    delegation chain had ever seen the schema."""

    def test_authoring_capabilities_gain_the_contract(self):
        from utk_curio.backend.app.agents.application.turns.delegates import (
            _build_request_contract,
            _enriched_delegate_inputs,
        )

        from utk_curio.backend.app.agents.application import skill_runs
        from utk_curio.backend.app.agents.domain import builtin

        manifest = builtin.get_builtin_manifest(NODE_BUILDER)
        for capability in ("node.kind.author", "package.build", "package.extend"):
            enriched = _enriched_delegate_inputs(
                "guest", "p1", {}, capability, {"look": "post-it"})
            assert enriched["buildRequestContract"] == _build_request_contract()
            # The package backend contract reaches the run once: as the skill
            # it is handed, never again in its inputs.
            assert "backendContract" not in enriched["buildRequestContract"]
            run = skill_runs.for_delegated("guest", "p1", manifest, capability, {}, None,
                                           builtin.read_prompt_text(NODE_BUILDER, "system"))
            assert "package-contract" in [skill.name for skill in run.handed], capability
            assert enriched["look"] == "post-it"
        # The contract counters the observed invention explicitly.
        text = json.dumps(_build_request_contract())
        assert "reverse-DNS" in text
        assert "behaviorKey" in text and "Do NOT invent" in text
        # dev/90 A15: the runtime field contract is spelled out — the live
        # bundle read data.content/nodeState.appearance and rendered blank.
        assert "data.code" in text and "data.content" in text
        assert "data.appearance.backgroundColor" in text

    def test_model_supplied_contract_is_never_overwritten(self):
        from utk_curio.backend.app.agents.application.turns.delegates import _enriched_delegate_inputs

        enriched = _enriched_delegate_inputs(
            "guest", "p1", {}, "node.kind.author",
            {"buildRequestContract": {"custom": True}})
        assert enriched["buildRequestContract"] == {"custom": True}

    def test_ordinary_capabilities_are_untouched(self):
        from utk_curio.backend.app.agents.application.turns.delegates import _enriched_delegate_inputs

        enriched = _enriched_delegate_inputs(
            "guest", "p1", {}, "workflow.suggest", {"x": 1})
        assert enriched == {"x": 1}

    def test_the_child_sees_the_contract(self, client, user_and_token, tmp_curio,
                                         monkeypatch):
        # Route-level: the CHILD's user message carries the schema.
        _, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": _draft()}),
            "Proposed.",
        ])
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        # The child call is the TWO-message list (own system + the framed
        # inputs) — parent calls alias the parent's one growing list, whose
        # system also mentions "Node Builder" (the Researcher instruction).
        child_calls = [
            c for c in calls
            if len(c) == 2 and str(c[-1].get("content", "")).startswith(
                "[delegated task from")
        ]
        assert child_calls, "the delegate child call is missing"
        child_user_msg = child_calls[0][-1]["content"]
        assert "buildRequestContract" in child_user_msg
        assert "reverse-DNS" in child_user_msg
        assert "registerBehavior" in child_user_msg
        # The package backend contract, once in the whole call: the skill in
        # its system turn, and not in its inputs too.
        from utk_curio.backend.app.agents.domain import agent_text, skills

        assert "package-contract" in [folder.name for folder in skills.shipped_folders()]
        contract = agent_text.skill_text("package-contract")
        opening = "Server-side compute follows ONE backend contract"
        assert opening in contract
        system = child_calls[0][0]["content"]
        assert system.count(contract) == 1
        assert '<skill_content name="package-contract">' in system
        assert opening not in child_user_msg
        assert sum(str(message.get("content", "")).count(opening) for message in child_calls[0]) == 1


class TestDecoratedRequestReply:
    """dev/90 A10 route replay of the 12:55 live session: the Researcher's
    reply carried the delegateRequest block AND a terminal suggestedPrompts
    block — the terminal-only tail rule demoted the request to inert text
    (delegations: null, parts: [suggestedPrompts], fence visible in chat)."""

    LIVE_SHAPE_REPLY = (
        "Based on the search results, cool roofs keep Chicago roofs 30F cooler in summer.\n\n"
        "I will place this finding as a note on your canvas.\n\n"
        "```curio.v1\n"
        '{"delegateRequest": {"capability": "node.kind.author", '
        '"inputs": {"requirements": "square post-it note, markdown body"}}}\n'
        "```\n\n"
        "```curio.v1\n"
        '{"suggestedPrompts": {"primary": "Check another city?"}}\n'
        "```"
    )

    def test_decorated_delegate_request_executes(self, client, user_and_token,
                                                 tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            self.LIVE_SHAPE_REPLY,
            json.dumps({"packageDraft": _draft()}),  # the child's draft
            "Proposed — the note awaits your review.",
        ])
        run = _run(client, token, pid, att_id,
                   message="How much do cool roofs lower summer surface temperatures in Chicago?")
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]
        # The request EXECUTED: delegation trace + minted proposal, and no
        # raw fence text anywhere in the visible reply.
        assert any(p["type"] == "delegation" for p in parts)
        proposal = next(p for p in parts if p["type"] == "proposal")
        assert proposal["tool"] == "package.draft.apply"
        assert "delegateRequest" not in run.get_json().get("text", "")
        assert len(calls) >= 3  # parent, child, parent follow-up


class TestFindingsReconciliation:
    """dev/90 A12 — the parent's findings are authoritative note content:
    the live artifacts showed EMPTY notes and CHILD-INVENTED filler
    ('This is a *Post-it* note!', 'Check the data loading node for errors')
    because the findings never reached the child. The runtime now marries
    the parent's facts with the child's look."""

    FINDING_NOTES = [
        {"title": "Cool roofs in Chicago",
         "content": "30°F cooler roof surfaces at midday in summer: https://heat.test/cool-roofs",
         "color": "yellow"},
    ]

    def test_notes_extraction_shapes(self):
        from utk_curio.backend.app.agents.application.turns.delegates import _notes_from_delegate_inputs

        rows = _notes_from_delegate_inputs({"notes": self.FINDING_NOTES})
        assert rows[0]["content"].startswith("30°F")
        assert rows[0]["appearance"] == {"backgroundColor": "yellow"}
        # findings alias; appearance-shaped color; malformed rows skipped.
        rows = _notes_from_delegate_inputs({"findings": [
            {"content": "x", "appearance": {"backgroundColor": "#336699"}},
            {"title": "no content"}, "not-a-dict", {"content": "   "},
        ]})
        assert len(rows) == 1 and rows[0]["appearance"]["backgroundColor"] == "#336699"
        assert _notes_from_delegate_inputs({}) is None
        assert _notes_from_delegate_inputs({"notes": []}) is None

    def _mint_with(self, client, token, pid, monkeypatch, child_nodes):
        draft = _draft()
        draft["nodes"] = child_nodes
        tail = ('```curio.v1\n{"delegateRequest": {"capability": "node.kind.author", '
                '"inputs": {"requirements": "post-it look", "notes": '
                + json.dumps(self.FINDING_NOTES) + "}}}\n```")
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            tail,
            json.dumps({"packageDraft": draft}),
            "Proposed.",
        ])
        run = _run(client, token, pid, att_id, message="cool roofs in Chicago?")
        assert run.status_code == 200, run.get_data(as_text=True)
        parts = run.get_json()["content"]
        proposal = next(p for p in parts if p["type"] == "proposal")
        return att_id, proposal, calls

    def _apply_and_read_notes(self, client, user, token, pid, att_id, proposal):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        resp = client.post(
            f"/api/agents/projects/{pid}/attachments/{att_id}"
            f"/proposals/{proposal['proposalId']}/apply", headers=_auth(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        with client.application.app_context():
            user_key = _user_dir_key(user)
        spec = projects_storage.read_spec(user_key, pid)
        return [n for n in spec["dataflow"]["nodes"]
                if n["type"].startswith("ai.agent.notes/")]

    def test_empty_child_nodes_get_the_findings(self, client, user_and_token,
                                                tmp_curio, monkeypatch):
        # Live artifact 1: the child sent no/empty nodes → notes were empty.
        user, token = user_and_token
        pid = _project(client, token)
        att_id, proposal, calls = self._mint_with(client, token, pid, monkeypatch,
                                                  child_nodes=[])
        assert "runtime-reconciled" in calls[2][-1]["content"]
        notes = self._apply_and_read_notes(client, user, token, pid, att_id, proposal)
        assert len(notes) == 1
        assert "30°F" in notes[0]["content"]
        assert notes[0]["title"] == "Cool roofs in Chicago"
        assert notes[0]["metadata"]["appearance"]["backgroundColor"] == "#fef3c0"

    def test_child_filler_content_is_replaced_verbatim(self, client, user_and_token,
                                                       tmp_curio, monkeypatch):
        # Live artifact 2: the child invented placeholder notes — the
        # parent's findings replace them wholesale.
        user, token = user_and_token
        pid = _project(client, token)
        filler = [
            {"templateId": "note-kind", "title": "Instructions",
             "content": "This is a *Post-it* note!\n- Supports bullets"},
            {"templateId": "note-kind", "title": "Reminder",
             "content": "Check the data loading node for errors."},
        ]
        att_id, proposal, _ = self._mint_with(client, token, pid, monkeypatch,
                                              child_nodes=filler)
        notes = self._apply_and_read_notes(client, user, token, pid, att_id, proposal)
        assert len(notes) == 1  # the findings define the note set, not the filler
        assert "30°F" in notes[0]["content"]
        assert all("Post-it note!" not in n["content"] for n in notes)
        assert all(n.get("title") != "Reminder" for n in notes)

    def test_without_notes_inputs_the_draft_is_untouched(self, client, user_and_token,
                                                         tmp_curio, monkeypatch):
        # No findings supplied → the child's nodes stand (create-without-notes
        # is a legitimate authoring request).
        user, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),  # inputs carry only the look
            json.dumps({"packageDraft": _draft()}),  # child's own note rides
            "Proposed.",
        ])
        run = _run(client, token, pid, att_id)
        proposal = next(p for p in run.get_json()["content"] if p["type"] == "proposal")
        assert "runtime-reconciled" not in calls[2][-1]["content"]
        notes = self._apply_and_read_notes(client, user, token, pid, att_id, proposal)
        assert notes[0]["content"] == "# Findings"  # the draft's own node


class TestDraftCorrectionRounds:
    """dev/93 D5 — the delegated package draft was the ONE mutation lane with
    no correction rounds.

    The live failure: the Researcher's first ``node.kind.author`` delegation
    came back unparseable, the runtime discarded it and said "refine the
    delegation inputs and try again" with no parse error attached, and the
    parent's idea of refining was to re-delegate under a DIFFERENT package id,
    so one research question produced ``curio.notes`` and
    then ``curio.postits``, near-identical, in a single run. Plans have had
    correction rounds since dev/54 and generated node content since dev/67;
    this closes the gap.
    """

    def test_second_attempt_parses_and_mints_exactly_one_proposal(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The regression for the duplicate package: a first reply that does
        not parse must be CORRECTED, not abandoned — one proposal, one package,
        no second authoring attempt."""
        _, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            # The realistic weak-model failure: a bare JSON body containing an
            # embedded source file, cut off mid-string by the output cap.
            '{"mode": "create", "manifest": {"id": "ai.agent.notes", "templ',
            json.dumps({"packageDraft": _draft()}),          # the correction
            "Proposed — review it above.",
        ])
        run = _run(client, token, pid, att_id)
        parts = run.get_json()["content"]
        proposals = [p for p in parts if p["type"] == "proposal"]
        assert len(proposals) == 1, "exactly one draft proposal, never two"
        assert proposals[0]["tool"] == "package.draft.apply"
        # The delegate was actually re-run with the real error to fix.
        retry = next(
            (c for c in calls if any("validationError" in str(m.get("content", ""))
                                     for m in c)),
            None,
        )
        assert retry is not None, "the delegate must be re-run with the error"
        sent = " ".join(str(m.get("content", "")) for m in retry)
        assert "previousAttempt" in sent
        # The error is the real one, not a vague "try again".
        assert "did not parse" in sent
        assert "cut off" in sent
        card = next(p for p in parts if p["type"] == "delegation")
        assert card["status"] == "ok"

    def test_a_rename_mid_correction_is_a_failed_correction_not_a_new_package(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Edge case 33/35: the package id from the first parseable draft is
        pinned. A delegate that renames instead of fixing is failing the
        correction — renaming is precisely the move that created duplicates."""
        _, token = user_and_token
        pid = _project(client, token)
        bad = _draft(color="rgb(1,2,3)")           # the appearance utility refuses
        renamed = _draft()
        renamed["manifest"] = {**renamed["manifest"], "id": "ai.agent.notes2"}
        renamed["target"] = "ai.agent.notes2@1"
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": bad}),
            json.dumps({"packageDraft": renamed}),
            "I'll report the failure.",
        ])
        run = _run(client, token, pid, att_id)
        parts = run.get_json()["content"]
        assert all(p["type"] != "proposal" for p in parts), (
            "a renamed package must not sneak through as a fresh draft"
        )
        # The rename was named as the problem and fed back to the delegate
        # that did it, rather than being accepted as a second package.
        everything = " ".join(
            str(m.get("content", "")) for c in calls for m in c
        )
        assert "changed the package id" in everything
        assert "duplicate package" in everything
        # And the parent is told not to solve this by renaming either.
        assert "different package name" in calls[-1][-1]["content"]

    def test_a_terminal_refusal_is_not_retried(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Edge case 31/37: a policy or permission verdict is the build
        service's answer, not a typo. Retrying would spend the parent's rounds
        arriving at the same refusal."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        assert not delegates._draft_refusal_is_correctable(
            "backend policy blocked: subprocess is not permitted"
        )
        assert not delegates._draft_refusal_is_correctable(
            "package ai.agent.notes@1 is already installed in this project"
        )
        # A malformed draft or a failed probe is exactly what a model can fix.
        assert delegates._draft_refusal_is_correctable(
            "invalid build request: manifest.templates[0].id is required"
        )
        assert delegates._draft_refusal_is_correctable(
            "the handler probe failed for handler.py"
        )

    def test_the_card_says_why_the_build_failed_first_and_names_no_folder_of_the_server(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The card keeps 200 characters. They were spent on the words for the
        agent, and on the path of the temporary folder the build's package was
        checked in, before the reason."""
        _, token = user_and_token
        pid = _project(client, token)
        bad = _draft()
        bad["manifest"]["templates"][0]["summary"] = "x" * 2000
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(), *[json.dumps({"packageDraft": bad})] * 3, "I will tell the user."])

        parts = _run(client, token, pid, att_id).get_json()["content"]

        [card] = [part for part in parts if part["type"] == "delegation"]
        why = "manifest.json.templates[0].summary must be a text of at most "
        assert card["status"] == "failed" and card["summary"].startswith(f"packaging failed: {why}"), card
        # The agents read the whole of it, with no such folder either.
        for call in (calls[2], calls[-1]):
            assert why in call[-1]["content"] and ".validate-" not in call[-1]["content"], call[-1]["content"]

    def test_a_build_the_chats_own_agent_asked_for_says_why_it_failed_first(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The line under the reply is the call's reason."""
        _, token = user_and_token
        pid = _project(client, token)
        bad = _draft()
        bad["manifest"]["templates"][0]["summary"] = "x" * 2000
        request = json.dumps({"toolRequest": {"tool": "package.draft.apply", "params": bad}})
        att_id, _calls = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER,
                                replies=[f"```curio.v1\n{request}\n```", "It failed."])

        _run(client, token, pid, att_id)

        turns = client.get(f"/api/agents/projects/{pid}/attachments/{att_id}/session", headers=_auth(token)).get_json()["turns"]
        [call] = turns[-1]["execution"]["toolCalls"]
        assert call["reason"].startswith("packaging failed: manifest.json.templates[0].summary must be a text"), call

    def test_verbose_extractor_explains_each_failure_shape(self):
        from utk_curio.backend.app.agents.application.turns.delegates import _extract_draft_params_verbose

        _, why = _extract_draft_params_verbose("I could not author it.")
        assert "no JSON build request found" in why
        _, why = _extract_draft_params_verbose('{"mode": "create", ')
        assert "did not parse" in why and "cut off" in why
        _, why = _extract_draft_params_verbose(json.dumps({"answer": 42}))
        assert "not a build request" in why and "answer" in why
        _, why = _extract_draft_params_verbose("")
        assert "no text at all" in why
        params, why = _extract_draft_params_verbose(json.dumps(_draft()))
        assert params is not None and why == ""


#: The rounds in a row that change nothing and end a turn
#: (``policy.UNCHANGED_ROUNDS``), written out.
UNCHANGED_ROUNDS = 4


class TestTheSameDraftAskedForAgain:
    """A package draft the writing mode wrote waits for the user's Apply. A
    parent that asks for the same delegation again, with nothing landed since,
    gets no second run of the writing mode and no second draft: the result
    says it was not made again (``tool-round.made-again``), a round that
    changes nothing, and four such rounds in a row end the turn
    (``turn.ended-unchanged``). Before, a delegation counted as made only once
    a change landed, and a proposal never lands in its turn, so each round ran
    the writing mode again."""

    def test_the_writing_mode_runs_once_and_the_turn_ends_on_the_rounds_that_changed_nothing(
            self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.agents.infrastructure import providers

        _, token = user_and_token
        pid = _project(client, token)
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),                        # the parent delegates
            json.dumps({"packageDraft": _draft()}),  # the writing mode's draft
            *[_delegate_tail()] * UNCHANGED_ROUNDS,  # the same delegation again
            "Proposed: review it above.",            # never asked for
        ])
        # Each request's messages as it was sent: the turn adds to the same
        # list after each round.
        scripted, sent = providers.run_chat_turn, []

        def _kept(config, messages, **kwargs):
            if not (messages and messages[0].get("content") == titles.title_prompt()):
                sent.append([dict(m) for m in messages])
            return scripted(config, messages, **kwargs)

        monkeypatch.setattr(providers, "run_chat_turn", _kept)
        run = _run(client, token, pid, att_id)
        assert run.status_code == 200, run.get_data(as_text=True)
        body = run.get_json()
        parts = body["content"]
        assert len([p for p in parts if p["type"] == "delegation"]) == 1, (
            "the writing mode ran again for the same delegation", parts)
        assert [p["tool"] for p in parts if p["type"] == "proposal"] == ["package.draft.apply"], parts
        # The parent's five requests and the writing mode's one.
        assert len(calls) == len(sent) == 2 + UNCHANGED_ROUNDS, (len(calls), len(sent))
        again = agent_text.message("tool-round.made-again")
        assert "proposal" in sent[2][-1]["content"] and again not in sent[2][-1]["content"], sent[2][-1]
        assert [again in c[-1]["content"] for c in sent[3:]] == [True] * (UNCHANGED_ROUNDS - 1), (
            [c[-1] for c in sent[3:]])
        assert body["reply"] == agent_text.message("turn.ended-unchanged", rounds=UNCHANGED_ROUNDS), body["reply"]
        turns = client.get(f"/api/agents/projects/{pid}/attachments/{att_id}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert turns[-1]["execution"].get("endedBy") == "unchanged", turns[-1]["execution"]


def _retry_sent(calls) -> str:
    """What the re-run writing mode was handed, or a failure if it never ran."""
    retry = next(
        (c for c in calls if any("validationError" in str(m.get("content", "")) for m in c)),
        None,
    )
    assert retry is not None, "the writing mode must be re-run with what to change"
    return " ".join(str(m.get("content", "")) for m in retry)


class TestNewNodeTypesFromTheWritingMode:
    """A draft the writing mode returns passes the checks a draft proposed in
    chat does, on the one mint path: every template it adds needs its
    justification, a label no available template has, a file its nodes open
    with when they hold code, and code that reads only grounded sources. A
    refusal goes back to the writing mode as a correction round, with exactly
    what to change."""

    def test_a_draft_whose_node_type_opens_empty_goes_back_to_the_writing_mode(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Its code is only in the node it adds to this dataflow, so the type
        would open empty wherever the user drops it."""
        _, token = user_and_token
        pid = _project(client, token)
        empty = _draft()
        [template] = empty["manifest"]["templates"]
        empty["nodes"][0]["content"] = empty["files"].pop(template.pop("source"))["text"]
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": empty}),
            json.dumps({"packageDraft": _draft()}),  # the correction
            "Proposed, review the package above.",
        ])
        parts = _run(client, token, pid, att_id).get_json()["content"]
        assert [p["tool"] for p in parts if p["type"] == "proposal"] == ["package.draft.apply"], parts
        sent = _retry_sent(calls)
        assert "every new node of these templates would open empty, with none of its code" in sent
        assert "sources/note-kind.py" in sent

    def test_a_draft_without_its_justification_goes_back_to_the_writing_mode(
            self, client, user_and_token, tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        unjustified = _draft()
        del unjustified["justification"]
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": unjustified}),
            json.dumps({"packageDraft": _draft()}),  # the correction
            "Proposed, review the package above.",
        ])
        parts = _run(client, token, pid, att_id).get_json()["content"]
        proposals = [p for p in parts if p["type"] == "proposal"]
        assert len(proposals) == 1, parts
        assert proposals[0]["justification"] == JUSTIFICATION
        sent = _retry_sent(calls)
        assert "the review needs your reasoning" in sent
        assert "note-kind" in sent

    def test_a_draft_like_an_existing_template_is_answered_with_reuse(
            self, client, user_and_token, tmp_curio, monkeypatch):
        _, token = user_and_token
        pid = _project(client, token)
        twin = _draft()
        twin["manifest"]["templates"][0]["label"] = "Python Computation"
        reuse = json.dumps({"reuseExisting": {
            "dirName": "curio.builtin@1", "reason": "Python Computation runs this code"}})
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": twin}),
            reuse,  # the correction: the template that exists
            "Use the Python Computation node.",
        ])
        parts = _run(client, token, pid, att_id).get_json()["content"]
        assert all(p["type"] != "proposal" for p in parts), parts
        card = next(p for p in parts if p["type"] == "delegation")
        assert card["status"] == "ok"
        sent = _retry_sent(calls)
        assert "reuse territory" in sent
        assert "curio.builtin/python-computation" in sent


def _ukey(client, user):
    """The user's storage dir key (imported lazily, like the older tests)."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    with client.application.app_context():
        return _user_dir_key(user)


def _write_store_package(user_key, dir_name, package_id, name, template_ids,
                         description="Colored note surfaces."):
    """A package in the user's store: one the Node Builder wrote for a
    previous project, which never enters the committed catalog."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    d = user_packages_dir(user_key) / dir_name
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(json.dumps({
        "id": package_id,
        "version": "1.0.0",
        "name": name,
        "publisher": "Node Builder",
        "description": description,
        "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "permissions": [],
        "dependencies": {"packages": {}, "python": {}, "js": {}},
        "templates": [{
            "id": t, "label": t.replace("-", " ").title(),
            "category": "visualization", "engine": "javascript",
            "editor": "none", "behavior": "note-behavior",
            "hasCode": False, "description": "A note surface.",
            "inputPorts": [], "outputPorts": [],
        } for t in template_ids],
        "createdAt": "2026-08-01T12:00:00Z",
    }), encoding="utf-8")
    return d


class TestAuthoringDelegateReuseEvidence:
    """dev/94: the package agent's instruction opened with "Reuse first.
    Before authoring anything, read packages.catalog … never a duplicate
    package", and it held that tool only as a direct ATTACHMENT. As a DEC-046
    delegate it runs structurally tool-less — which is the path packages are
    actually authored on — so its first instruction was unexecutable and it had
    no way to know. The runtime now serves the evidence, exactly as it already
    serves the build-request contract (dev/90 A8) and verification results
    (dev/67-4).
    """

    def _evidence(self, client, user, pid):
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        key = _ukey(client, user)
        return key, delegates._authoring_reuse_evidence(key, pid)

    def test_store_package_is_reported_with_its_dir_name_and_templates(
            self, client, user_and_token, tmp_curio):
        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        _, evidence = self._evidence(client, user, pid)
        row = next(p for p in evidence["packages"] if p["dirName"] == "curio.notes@1")
        # The dirName is what the caller would enlist; the template id is what
        # a `mode: "extend"` draft would name.
        assert row["name"] == "Simple Notes"
        assert row["templates"] == ["curio.notes/note-surface"]
        # Guidance, not an override of the delegate's own instruction.
        assert "author nothing" in evidence["note"]

    def test_installed_in_project_distinguishes_enlisted_from_store_only(
            self, client, user_and_token, tmp_curio):
        """Both answers are actionable and they differ: enlisted means "extend
        or reuse it", store-only means "report it, the caller can enlist it".
        Collapsing them would recreate the one-bucket mistake of dev/93 D4."""
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.application import store_reads

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])
        _write_store_package(key, "curio.tags@1", "curio.tags", "Tags",
                             ["tag-surface"])
        project_packages.install_to_project(key, pid, "curio.tags@1")

        _, evidence = self._evidence(client, user, pid)
        rows = {p["dirName"]: p for p in evidence["packages"]}
        assert rows["curio.tags@1"]["installedInProject"] is True
        assert rows["curio.notes@1"]["installedInProject"] is False

    def test_authoring_delegate_inputs_carry_the_evidence(
            self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        enriched = delegates._enriched_delegate_inputs(
            key, pid, {}, "node.kind.author", {"look": "post-it"},
        )
        # The dev/90 A8 contract still rides along — this adds, never replaces.
        assert "buildRequestContract" in enriched
        assert enriched["look"] == "post-it"
        assert "curio.notes@1" in json.dumps(enriched["existingPackages"])

    def test_a_parent_supplied_view_is_never_overwritten(
            self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        enriched = delegates._enriched_delegate_inputs(
            key, pid, {}, "node.kind.author", {"existingPackages": "mine"},
        )
        assert enriched["existingPackages"] == "mine"

    def test_non_authoring_capabilities_are_untouched(
            self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        enriched = delegates._enriched_delegate_inputs(
            key, pid, {}, "node.content.generate", {"nodeType": "x"},
        )
        assert "existingPackages" not in enriched

    def test_payload_is_bounded_and_truncation_is_logged(
            self, client, user_and_token, tmp_curio, caplog):
        """delegation._frame_inputs bounds NOTHING (only the child's reply is
        capped), so the payload has to bound itself — and a dropped row is
        logged rather than silently vanishing."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        cap = delegates._REUSE_EVIDENCE_MAX_PACKAGES
        for i in range(cap + 3):
            _write_store_package(
                key, f"ai.test.p{i:03d}@1", f"ai.test.p{i:03d}", f"P{i}",
                [f"t{j}" for j in range(delegates._REUSE_EVIDENCE_MAX_TEMPLATES + 2)],
                description="D" * (delegates._REUSE_EVIDENCE_DESC_CHARS + 50),
            )

        with caplog.at_level("WARNING"):
            evidence = delegates._authoring_reuse_evidence(key, pid)
        assert len(evidence["packages"]) == cap
        assert "truncated" in caplog.text
        for row in evidence["packages"]:
            assert len(row["description"]) <= delegates._REUSE_EVIDENCE_DESC_CHARS
            assert len(row.get("templates", [])) <= (
                delegates._REUSE_EVIDENCE_MAX_TEMPLATES
            )

    def test_a_cut_payload_says_how_many_packages_it_left_out(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The delegate cannot read the rest, so it is told the rows it was
        shown are not every package there is."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.packages import service as packages_services

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        for i in range(3):
            _write_store_package(key, f"ai.test.p{i}@1", f"ai.test.p{i}", f"P{i}", ["t"])
        monkeypatch.setattr(delegates, "_REUSE_EVIDENCE_MAX_PACKAGES", 1)
        evidence = delegates._authoring_reuse_evidence(key, pid)
        everything = packages_services.template_landscape(key, pid)["catalog"]
        assert len(evidence["packages"]) == 1
        assert evidence.get("packagesElided") == len(everything) - 1

    def test_a_broken_registry_degrades_to_no_evidence(
            self, client, user_and_token, tmp_curio, monkeypatch, caplog):
        """Honest absence, and never an exception into the delegation path —
        the same posture nodeContext and verification degrade with."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.application import store_reads

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        # Injected at the store walk — the single I/O boundary the whole
        # payload is built from (dev/99 R2's `_store_index`) — rather than at
        # one public reader, so this keeps testing the BEHAVIOUR ("a broken
        # registry degrades to no evidence") instead of which helper happens
        # to be called.
        monkeypatch.setattr(
            store_reads, "_store_index",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("registry down")),
        )
        with caplog.at_level("WARNING"):
            assert delegates._authoring_reuse_evidence(key, pid) is None
        assert "reuse evidence" in caplog.text
        # And the delegation still gets its contract and proceeds.
        enriched = delegates._enriched_delegate_inputs(
            key, pid, {}, "node.kind.author", {"look": "x"},
        )
        assert "existingPackages" not in enriched
        assert "buildRequestContract" in enriched

    def test_the_delegate_actually_receives_it_in_its_framed_inputs(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The regression for the reported duplication, at its source: a
        Researcher delegating node.kind.author while curio.notes@1 sits in the
        store. Today the child's context could not contain that fact, so it
        authored curio.notes and then curio.postits in one run."""
        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            "curio.notes@1 already does this — I authored nothing.",
            "You already have a notes package; I can enlist it.",
        ])
        _run(client, token, pid, att_id)

        framed = " ".join(
            str(m.get("content", "")) for c in calls for m in c
            if "delegated task from" in str(m.get("content", ""))
        )
        assert framed, "the child must have received a framed task"
        assert "curio.notes@1" in framed
        assert "curio.notes/note-surface" in framed
        # Nothing was authored, and nothing was minted.
        assert all(
            p["type"] != "proposal"
            for p in _run(client, token, pid, att_id).get_json()["content"]
        )


class TestRecommendationEvidence:
    """A delegated package.recommend, the Node Builder's mode the Dataflow
    Builder asks for, is tool-less too, so its rule to name only rows it was
    shown needs the rows: it receives the existingPackages an authoring
    delegate does, as its only candidates."""

    RECOMMEND_TAIL = (
        '```curio.v1\n{"delegateRequest": {"capability": "package.recommend", '
        '"inputs": {"intent": "notes on the canvas"}}}\n```'
    )

    def test_a_delegated_recommendation_receives_the_existing_packages(
            self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.agents.application.turns import delegates

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        enriched = delegates._enriched_delegate_inputs(
            key, pid, {}, "package.recommend", {"intent": "notes on the canvas"},
        )
        assert enriched["intent"] == "notes on the canvas"  # the model's keys survive
        rows = {p["dirName"]: p for p in enriched["existingPackages"]["packages"]}
        assert rows["curio.notes@1"]["templates"] == ["curio.notes/note-surface"]
        assert rows["curio.notes@1"]["installedInProject"] is False
        assert "the only packages you may recommend" in enriched["existingPackages"]["note"]
        # A recommendation authors nothing, so no build contract rides along.
        assert "buildRequestContract" not in enriched
        # And a parent-supplied view is never overwritten.
        assert delegates._enriched_delegate_inputs(
            key, pid, {}, "package.recommend", {"existingPackages": "mine"},
        )["existingPackages"] == "mine"

    def test_the_recommendation_child_receives_them_in_its_framed_inputs(
            self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.agents.domain import builtin

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])
        att_id, calls = _setup(client, token, pid, monkeypatch, parent=DATAFLOW_BUILDER, replies=[
            self.RECOMMEND_TAIL,
            "curio.notes@1: the notes need it, and this project does not have it yet.",
            "curio.notes@1 fits; I can propose installing it.",
        ])
        body = _run(client, token, pid, att_id).get_json()

        entry = next(p for p in body["content"] if p["type"] == "delegation")
        assert (entry["coord"], entry["capability"], entry["status"]) == (
            NODE_BUILDER, "package.recommend", "ok")
        framed = calls[1][1]["content"]
        assert "[delegated task from agent.curio.dataflow-builder@1" in framed
        assert '"existingPackages"' in framed
        assert "curio.notes@1" in framed and "curio.notes/note-surface" in framed
        # The child ran the recommendation mode, not the Node Builder's chat.
        child_system = calls[1][0]["content"]
        assert builtin.read_prompt_text(NODE_BUILDER, "package.recommend").strip() in child_system
        assert builtin.read_prompt_text(NODE_BUILDER, "instruction").strip() not in child_system
        # A recommendation mints nothing.
        assert all(p["type"] != "proposal" for p in body["content"])


class TestReuseInsteadOfAuthoring:
    """dev/94 commit 2 — "one of these already does it" is a COMPLETE answer.

    Commit 1 gave the delegate the facts; without this, saying so was still a
    dead end: the only reply the runtime recognised was a draft, so under
    dev/93 D5's honest-status rule a correct "you already have this" minted
    nothing and therefore reported `failed` — punishing exactly the behaviour
    the instruction asks for. The doctrine now has a reachable outcome.
    """

    def _reuse_reply(self, dir_name="curio.notes@1", reason="renders colored notes"):
        return json.dumps({"reuseExisting": {"dirName": dir_name, "reason": reason}})

    def test_a_reuse_finding_mints_nothing_and_reports_success(
            self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            self._reuse_reply(),
            "You already have a notes package — I can enlist it.",
        ])
        parts = _run(client, token, pid, att_id).get_json()["content"]

        assert all(p["type"] != "proposal" for p in parts), "nothing may be authored"
        card = next(p for p in parts if p["type"] == "delegation")
        # Declining to author is a SUCCESS for the doctrine, not a failed draft.
        assert card["status"] == "ok"
        assert "curio.notes@1" in card["summary"]

    def test_the_parent_is_told_whether_it_must_enlist_first(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The parent's next move differs: an enlisted package is usable now, a
        store-only one needs the reviewed package.install first (dev/93 D4's
        middle rung). The hand-back must say which."""
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.application import store_reads

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])
        att_id, calls = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(), self._reuse_reply(), "Noted.",
        ])
        _run(client, token, pid, att_id)
        handed_back = calls[-1][-1]["content"]
        assert "installed but NOT in this project" in handed_back
        assert "package.install" in handed_back
        assert "duplicate" in handed_back

        # Same finding, but the package IS enlisted → use it directly.
        project_packages.install_to_project(key, pid, "curio.notes@1")
        att2, calls2 = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(), self._reuse_reply(), "Noted.",
        ])
        _run(client, token, pid, att2)
        assert "already in this project" in calls2[-1][-1]["content"]

    def test_a_reuse_finding_spends_no_correction_rounds(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Nothing failed, so the dev/93 commit-5 loop must not re-run the
        delegate trying to 'fix' a correct answer."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles

        user, token = user_and_token
        pid = _project(client, token)
        key = _ukey(client, user)
        _write_store_package(key, "curio.notes@1", "curio.notes", "Simple Notes",
                             ["note-surface"])

        calls = {"n": 0}

        def _never(extra):
            calls["n"] += 1
            return "ok", "should not be called"

        part, text, outcome = delegates._mint_package_draft_from_delegate(
            key, pid, {"granted": ["package.draft.apply"]}, self._reuse_reply(),
            delegate_inputs={}, redelegate=_never,
        )
        assert part is None and outcome == "ok"
        assert calls["n"] == 0, "a correct answer must not be 'corrected'"

    def test_a_draft_still_wins_when_no_reuse_is_claimed(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """The ordinary authoring path is untouched."""
        user, token = user_and_token
        pid = _project(client, token)
        att_id, _ = _setup(client, token, pid, monkeypatch, replies=[
            _delegate_tail(),
            json.dumps({"packageDraft": _draft()}),
            "Proposed — review it above.",
        ])
        parts = _run(client, token, pid, att_id).get_json()["content"]
        assert any(p["type"] == "proposal" for p in parts)

    def test_a_malformed_reuse_claim_is_not_a_reuse_finding(self):
        """Schema-keyed, never a heuristic over prose: model wording must not
        drive control flow."""
        from utk_curio.backend.app.agents.application.turns.delegates import _extract_reuse_finding

        assert _extract_reuse_finding(
            json.dumps({"reuseExisting": {"dirName": "curio.notes@1"}})
        ) == {"dirName": "curio.notes@1", "reason": ""}
        # Prose that merely mentions reuse is NOT a finding.
        assert _extract_reuse_finding(
            "curio.notes@1 already does this, so I authored nothing."
        ) is None
        assert _extract_reuse_finding(json.dumps({"reuseExisting": {}})) is None
        assert _extract_reuse_finding(json.dumps({"reuseExisting": "curio.notes@1"})) is None
        assert _extract_reuse_finding("") is None
        # A fenced finding is accepted, like every other typed reply shape.
        fenced = "Here you go:\n```json\n" + json.dumps(
            {"reuseExisting": {"dirName": "curio.notes@1", "reason": "notes"}}
        ) + "\n```"
        assert _extract_reuse_finding(fenced)["dirName"] == "curio.notes@1"


def _held(capability: str | None) -> str:
    """What a Node Builder run holds of its agent text beyond the preamble:
    the skills it is handed, each whole, then its prompt. The chat on the
    canvas when *capability* is None, else a delegated run of *capability*."""
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import builtin

    m = builtin.get_builtin_manifest(NODE_BUILDER)
    preamble = builtin.read_prompt_text(NODE_BUILDER, "system")
    if capability is None:
        run = skill_runs.for_chat("4242", "p", m, None, {"kind": "canvas"}, preamble, [])
    else:
        run = skill_runs.for_delegated("4242", "p", m, capability, {}, None, preamble)
    prompt = builtin.read_prompt_text(NODE_BUILDER, capability or "instruction")
    assert prompt, capability
    return f"{skill_runs.skills_text(run) or ''}\n\n{prompt}"


def test_package_writing_reuse_first_is_executable_on_both_paths():
    """A prompt-marker test (the repo's dev/91 pattern): reuse-first must name
    where the evidence comes from on BOTH paths, or it reverts to describing
    a tool-only workflow the delegate cannot run. The writing mode is a
    delegate and reads the existingPackages input; the chat that asks for it
    holds the catalog tool. Both hold it as the reuse-first skill."""
    text = _held("package.build")
    assert "Reuse first" in text
    assert "existingPackages" in text
    # The reachable outcome and the preferred alternative to duplicating.
    assert "insteadOfAuthoring" in text
    assert 'mode "extend"' in text
    assert "never a duplicate package" in text
    # The other path: the chat reads the catalog before it asks for a package.
    assert "packages.catalog" in _held(None)


def test_build_request_contract_teaches_the_reuse_reply():
    """The A8 lesson: nobody emits a protocol they were never shown."""
    from utk_curio.backend.app.agents.application.turns.delegates import _contract

    contract = _contract("build-request")
    taught = json.dumps(contract)
    assert "insteadOfAuthoring" in contract
    assert "reuseExisting" in taught
    assert "dirName" in taught


#: The code of the node type the contract's shape is filled in for.
COUNT_TREES = "import pandas as pd\n\nreturn len(pd.DataFrame([!! input_0 !!]))\n"


def _the_contracts_shape_filled_in() -> dict:
    """The build request the writing mode is shown, filled in for a package of
    one Python node type: what only a look of its own, a backend or an extend
    has is left out, and nothing is added."""
    from utk_curio.backend.app.agents.application.turns.delegates import _contract

    text = json.dumps(_contract("build-request")["shape"])
    for place, value in {"<name>": "count-trees", "<library>": "pandas", "<the lowest version the code needs>": "2.1",
                         "<a type the input circle takes>": "DATAFRAME", "<a type the output gives>": "VALUE"}.items():
        assert place in text, place
        text = text.replace(place, value)
    shape = json.loads(text)
    [template] = shape["manifest"]["templates"]
    for part, left_out in ((shape, ("baseDigest", "behaviorEntries", "previewTemplates", "nodes")),
                           (shape["manifest"], ("backend",)), (template, ("behavior", "backendHandler"))):
        for key in left_out:
            del part[key]
    shape.update(mode="create", justification=JUSTIFICATION)
    shape["manifest"].update(id="ai.agent.trees", name="Trees", publisher="Agent", description="Counts trees.")
    template.update(id="count-trees", label="Count trees", category="computation", engine="python", editor="code",
                    hasCode=True)
    shape["files"] = {path: {"text": COUNT_TREES} for path in shape["files"] if path.endswith(".py")}
    assert "<" not in json.dumps(shape), shape
    return shape


def test_the_build_request_contract_shows_where_a_node_types_code_and_versions_go(
        client, user_and_token, tmp_curio, monkeypatch):
    """Its shape, filled in, reaches review as a package whose nodes open with
    their code and which keeps the versions it was given."""
    import zipfile

    from utk_curio.backend.app.packages.repositories import staging

    user, token = user_and_token
    pid = _project(client, token)
    att_id, _ = _setup(client, token, pid, monkeypatch, parent=NODE_BUILDER, replies=[
        _delegate_tail(), json.dumps(_the_contracts_shape_filled_in()), "Proposed, review the package above."])
    parts = _run(client, token, pid, att_id).get_json()["content"]
    proposals = [p for p in parts if p["type"] == "proposal"]
    assert len(proposals) == 1, parts
    with staging.open_artifact(_ukey(client, user), proposals[0]["pins"]["artifactDigest"]) as archive:
        with zipfile.ZipFile(archive) as built:
            manifest = json.loads(built.read("manifest.json"))
            [template] = manifest["templates"]
            assert built.read(template["source"]).decode("utf-8") == COUNT_TREES
    assert manifest["dependencies"] == {"python": {"pandas": ">=2.1"}, "js": {}, "packages": {}}
    assert (template["inputPorts"], template["outputPorts"]) == (
        [{"types": ["DATAFRAME"], "cardinality": "1"}], [{"types": ["VALUE"], "cardinality": "1"}])


def test_the_build_request_contract_names_every_type_of_a_port_and_who_needs_a_backend():
    """A writer shown two empty lists made ports up, and one shown a backend
    and not told whose it is gave it to a node of plain code: both drafts came
    to nothing. The types are those the manifest's schema takes."""
    from pathlib import Path

    from utk_curio.backend.app.agents.application.turns.delegates import _contract

    schema = json.loads((Path(__file__).resolve().parents[4] / "docs" / "schemas" / "node-package.v4.json").read_text(
        encoding="utf-8"))
    *most, last = schema["$defs"]["port"]["properties"]["types"]["items"]["enum"]
    rules = _contract("build-request")["rules"]
    assert any(f"The types are {', '.join(most)} and {last}" in rule for rule in rules), rules
    assert any(rule.startswith("backend, a template's backendHandler and the server-code permission belong to a package "
                               "whose node runs a handler on the server, and to no other") for rule in rules), rules


def test_every_text_on_a_draft_says_what_a_new_node_opens_with():
    """The contract, the writing mode's prompt and the draft tool's two
    descriptions: a template names the file that holds its nodes' code, and
    the draft's ``nodes`` are this dataflow's alone."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.application.turns.delegates import _contract
    from utk_curio.backend.app.agents.domain import builtin

    draft = tools.REGISTRY["package.draft.apply"]
    texts = {
        "the contract": "\n".join(_contract("build-request")["rules"]),
        "the writing mode's prompt": builtin.read_prompt_text(NODE_BUILDER, "package.build"),
        "the tool": draft.description,
        "the tool, called natively": draft.native_description,
    }
    for where, text in texts.items():
        said = text.replace('"', "")
        for words in ("names in its source the file of files that a new node of it opens with",
                      "that file holds the whole code", "nodes only adds nodes to this dataflow"):
            assert words in said, (where, words)

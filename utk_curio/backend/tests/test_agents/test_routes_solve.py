"""Integration tests for the /api/agents solve routes (routes/solve.py).

Solve, streamed Solve, Simulation Mode, run-node and validate-node. The app
runs on a SQLite file, as on a server, so a Solve's threads and the requests
beside them each use a database connection of their own."""

from __future__ import annotations

import threading

import pytest

from utk_curio.backend.app.agents.repositories import ledger

from utk_curio.backend.tests._support.agent_routes import (
    _auth,
    _block_closure_repair,
    _drop_from_lockfile,
)
from utk_curio.backend.tests.test_agents._solve_session import _on_a_loaded_runner

# Imported for their helpers. conftest.py runs each class only in the
# file that defines it, never again here.
from utk_curio.backend.tests.test_agents.test_routes_proposals import (
    TestDataflowPlanMint,
    TestNodeCreate,
)


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file (``_unit_fixtures.app_on_a_file``), so each
    thread gets a connection of its own, as on a server. The in-memory engine
    the other agent tests use hands every thread the same connection."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "routes-solve.db") as application:
        yield application


class TestSolve:
    """dev/52 Solve (DEC-048): one authenticated batch, per-node digest
    guards, bounded children with all dev/48 guarantees, subset retry."""

    #: Who writes a Solve's node content: the Node Builder, in its
    #: node.content.generate mode.
    WRITER = "agent.curio.node-builder@1"
    DFB = "agent.curio.dataflow-builder@1"

    def _applied_plan(self, client, user, token, project_id, monkeypatch, replies=None, install_writer=True):
        helper = TestDataflowPlanMint()
        att_id, calls = helper._setup(client, user, token, project_id, monkeypatch, replies=replies)
        # dev/118 (DEC-075): Solve now RUNS every executable node. These
        # plans are computation nodes; a fake sandbox that passes keeps the
        # tests about the batch's mechanics, not about the code they generate.
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec",
            lambda endpoint, payload: {"stdout": [], "stderr": "",
                                       "output": {"path": "art-1", "dataType": "dataframe"}},
        )
        if install_writer:
            client.post(f"/api/agents/projects/{project_id}/install", json={"coord": self.WRITER}, headers=_auth(token))
        else:
            # dev/106: installing the Builder brings the Node Builder along;
            # the missing-specialist state is a legacy/hand-edited lockfile.
            # dev/126: and DEC-080 repairs exactly that at the next action, so
            # a test about the reviewed install lane must also stand in for the
            # one case the repair cannot fix (see _block_closure_repair).
            _drop_from_lockfile(user, project_id, self.WRITER)
            self._release_repair = _block_closure_repair(monkeypatch)
        r = helper._run(client, token, project_id, att_id)
        body = r.get_json()
        # The plan landed with the reply: no review waits for it. Its graph is
        # the canvas mutation the reply carries for a canvas no doc binds.
        assert not [p for p in body["content"] if p["type"] == "proposal"], "a plan waited for review"
        [landed] = [c for c in body.get("changes") or [] if c["tool"] == "dataflow.plan.write"]
        return att_id, landed["canvas"], calls

    def _solve(self, client, token, project_id, att_id, node_ids=None):
        payload = {"nodeIds": node_ids} if node_ids is not None else {}
        return client.post(
            f"/api/agents/projects/{project_id}/attachments/{att_id}/solve",
            json=payload, headers=_auth(token),
        )

    def _spec_nodes(self, user, project_id):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        return projects_storage.read_spec(_user_dir_key(user), project_id)["dataflow"]["nodes"]

    def test_solve_fills_pending_nodes_and_reaches_ready(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        runs_before = ledger.aggregates(_user_dir_key(user))["runs"]
        resp = self._solve(client, token, alice_project, att_id)
        assert resp.status_code == 200
        body = resp.get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        assert body["builderSession"]["phase"] == "ready"
        assert len(body["appliedContents"]) == 2
        # Children reserved individually (2 runs); the endpoint itself none.
        assert ledger.aggregates(_user_dir_key(user))["runs"] == runs_before + 2
        # Contents landed in the saved spec.
        nodes = {n["id"]: n for n in self._spec_nodes(user, alice_project)}
        for item in body["appliedContents"]:
            assert nodes[item["nodeId"]]["content"] == item["content"]
            assert item["content"]  # the child reply
        # The transcript logged the batch with its delegations.
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        assert len(solve_turn["execution"]["delegations"]) == 2
        assert all(
            d["parentExecutionId"] == body["executionId"]
            for d in solve_turn["execution"]["delegations"]
        )
        # Its sentence says how the batch ended, each node's row its own: the
        # batch's card of lines is a run detail.
        assert solve_turn["text"] == "Solved 2 of 2 plan nodes.", solve_turn["text"]
        card = next(p for p in solve_turn["content"] if p.get("type") == "card" and p.get("title") == "Solve: 2 of 2 nodes")
        assert card["runDetails"] is True, card

    def test_solve_needs_only_the_dataflow_builder_and_the_node_builder(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """Node content is the Node Builder's own mode, so a dataflow holding
        just the two solves its computation nodes: every child is the Node
        Builder running its content prompt, and nothing asks for an install."""
        from utk_curio.backend.app.agents.domain import builtin
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.agents.repositories import project_agents
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        key = _user_dir_key(user)
        spec = projects_storage.read_spec(key, alice_project)
        project_agents.set_project_agents(spec, [self.DFB, self.WRITER])
        projects_storage.write_spec(key, alice_project, spec)
        _block_closure_repair(monkeypatch)  # the two stay the two
        prompts = []
        inner = providers.run_chat_turn

        def _recording(config, messages, **kwargs):
            prompts.append(messages[0]["content"])
            return inner(config, messages, **kwargs)

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _recording)
        resp = self._solve(client, token, alice_project, att_id)
        assert resp.status_code == 200, resp.get_json()
        body = resp.get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        assert "reason" not in body
        spec = projects_storage.read_spec(key, alice_project)
        assert sorted(project_agents.project_agents(spec)) == sorted([self.DFB, self.WRITER])
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        children = solve_turn["execution"]["delegations"]
        assert len(children) == len(applied["nodes"])
        assert {(c["coord"], c["capability"]) for c in children} == {(self.WRITER, "node.content.generate")}
        assert all(p["type"] != "proposal" for p in solve_turn.get("content") or [])
        mode_prompt = builtin.read_prompt_text(self.WRITER, "node.content.generate").strip()
        chat_instruction = builtin.read_prompt_text(self.WRITER, "instruction").strip()
        assert prompts and all(mode_prompt in p and chat_instruction not in p for p in prompts)

    def _child_config(self, client, token, label="Child", model="child-model"):
        body = {"label": label, "apiType": "openai_compatible", "baseUrl": "https://llm.example.com/v1",
                "apiKey": "sk-child-key-0123456789", "model": model}
        return client.post("/api/agents/llm/configs", json=body, headers=_auth(token)).get_json()["config"]["id"]

    def _record_models(self, monkeypatch, on_call=None):
        from utk_curio.backend.app.agents.application.solve import session as packages_session
        from utk_curio.backend.app.agents.application.solve import simulation
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.agents.infrastructure import providers

        inner = providers.run_chat_turn
        seen = []

        def _recording(config, messages, **kwargs):
            seen.append((config.model, config.source))
            if on_call is not None:
                on_call(len(seen))
            return inner(config, messages, **kwargs)

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _recording)
        return seen

    def test_each_child_runs_on_and_pins_its_own_configuration(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        att_id, _, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        child_config = self._child_config(client, token)
        client.put("/api/agents/llm/assignments", json={"agent.curio.node-builder": child_config},
                   headers=_auth(token))
        seen = self._record_models(monkeypatch)
        resp = self._solve(client, token, alice_project, att_id)
        assert resp.status_code == 200, resp.get_json()
        assert seen and all(call == ("child-model", "assigned") for call in seen)
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        # The summary pins the Builder's configuration, each child its own.
        assert solve_turn["execution"]["pins"]["llm"]["source"] == "deployment"
        for child in solve_turn["execution"]["delegations"]:
            assert child["pins"]["llm"]["configId"] == child_config
            assert child["pins"]["model"] == "child-model"

    def test_a_broken_delegate_choice_refuses_before_anything_is_written(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        from utk_curio.backend.app.agents.infrastructure import llm_configs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, _, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        child_config = self._child_config(client, token)
        client.put("/api/agents/llm/assignments", json={"agent.curio.node-builder": child_config},
                   headers=_auth(token))
        store = llm_configs.default_store()
        doc = store.read(_user_dir_key(user))
        del doc["configs"][child_config]  # the choice now names nothing
        store._write(_user_dir_key(user), doc)
        seen = self._record_models(monkeypatch)
        resp = self._solve(client, token, alice_project, att_id)
        assert resp.status_code == 400
        assert resp.get_json()["remedy"] == {"kind": "llm-config", "agentId": "agent.curio.node-builder"}
        assert seen == []
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert session["phase"] != "solving" and not session.get("solveExecutionId")

    def test_a_choice_changed_mid_solve_reaches_the_later_children(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        from utk_curio.backend.app.agents.infrastructure import llm_configs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, _, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        child_config = self._child_config(client, token)
        client.put("/api/agents/llm/assignments", json={"agent.curio.node-builder": child_config},
                   headers=_auth(token))

        def _clear_after_first(n):
            if n == 1:  # the user clears the choice while the first node is generated
                llm_configs.default_store().set_choice(
                    _user_dir_key(user), "agent.curio.node-builder", None
                )

        seen = self._record_models(monkeypatch, on_call=_clear_after_first)
        resp = self._solve(client, token, alice_project, att_id)
        assert resp.status_code == 200, resp.get_json()
        assert seen[0] == ("child-model", "assigned")
        # A delegate resolves when it starts: the next one inherits the Builder's.
        assert seen[-1] == ("test-model", "caller")

    def test_user_edited_node_is_skipped_never_overwritten(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        key = _user_dir_key(user)
        edited_id = applied["nodes"][0]["id"]
        spec = projects_storage.read_spec(key, alice_project)
        node = next(n for n in spec["dataflow"]["nodes"] if n["id"] == edited_id)
        node["content"] = "print('mine')"  # the user typed here
        projects_storage.write_spec(key, alice_project, spec)
        body = self._solve(client, token, alice_project, att_id).get_json()
        assert body["results"][edited_id]["status"] == "skipped"
        nodes = {n["id"]: n for n in self._spec_nodes(user, alice_project)}
        assert nodes[edited_id]["content"] == "print('mine')"

    @pytest.mark.parametrize("sandbox_run_s", [0, 1.2], ids=["idle", "loaded"])
    def test_child_failure_isolates_and_retry_resolves_subset(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch, sandbox_run_s
    ):
        user, token = user_and_token
        att_id, applied, calls = self._applied_plan(client, user, token, alice_project, monkeypatch)
        # The retry is the session's second pass. One sandbox run of 1.2 s in
        # the first pass outlasts a one-second session.
        _on_a_loaded_runner(monkeypatch, sandbox_run_s)
        # The next TWO child calls: first succeeds, second explodes.
        state = {"n": 0}

        def _fake_run(config, messages, **kwargs):
            from utk_curio.backend.app.agents.application.solve import session as packages_session
            from utk_curio.backend.app.agents.application.solve import simulation
            from utk_curio.backend.app.agents.application.turns import delegates
            from utk_curio.backend.app.agents.application.turns import titles
            from utk_curio.backend.app.agents.infrastructure import providers

            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            state["n"] += 1
            if state["n"] == 2:
                raise RuntimeError("child provider down")
            return f"generated-{state['n']}"

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        body = self._solve(client, token, alice_project, att_id).get_json()
        statuses = sorted(r["status"] for r in body["results"].values())
        # dev/131: a child failure still isolates — the sibling solved on the
        # same pass — and the SESSION now retries it instead of handing the
        # user a failure to click through: the second pass succeeds and the
        # session reaches ready by itself.
        assert statuses == ["solved", "solved"], (
            f"endedBy {body.get('endedBy')!r} after {body.get('passes')} pass(es)"
        )
        assert body["passes"] > 1
        assert body["builderSession"]["phase"] == "ready"
        # Nothing is left to solve, so a re-run of the batch says so rather
        # than re-burning the same calls.
        again = self._solve(client, token, alice_project, att_id)
        assert again.status_code == 409

    def test_solve_without_applied_plan_409s(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        att_id, _ = helper._setup(client, user, token, alice_project, monkeypatch)
        assert self._solve(client, token, alice_project, att_id).status_code == 409

    def test_missing_specialist_fails_batch_with_one_install_proposal(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(
            client, user, token, alice_project, monkeypatch, install_writer=False,
        )
        body = self._solve(client, token, alice_project, att_id).get_json()
        assert all(r["status"] == "failed" for r in body["results"].values())
        assert all("install proposal awaits review" in r["error"] for r in body["results"].values())
        # ONE reviewed install proposal (not per node) — the active mirror.
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        active = next(c for c in cards if c["attachmentId"] == att_id)["activeProposal"]
        assert active["tool"] == "project.install"
        assert active["status"] == "pending"
        # dev/106 D1: the proposal RIDES THE SOLVE TURN — the assertion whose
        # absence let an invisible proposal ship. One reason line, not six.
        assert body["reason"].startswith("specialist not installed")
        assert "Node Builder (agent.curio.node-builder@1)" in body["reason"]
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        kinds = [p["type"] for p in solve_turn["content"]]
        assert kinds == ["card", "proposal"]
        assert solve_turn["content"][1]["tool"] == "project.install"
        assert solve_turn["content"][1]["proposalId"] == active["proposalId"]
        reason_lines = [l for l in solve_turn["content"][0]["lines"] if l.startswith("reason:")]
        assert len(reason_lines) == 1
        assert "Apply it, then Retry" in reason_lines[0]

    def test_a_batch_keeps_its_reasons_on_the_plans_ledger_for_every_tab(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The batch's card of lines is a run detail, so its words on each node
        are kept on the plan's ledger, which the listing hands every tab and a
        reload: why each node failed, and the batch's own reason."""
        user, token = user_and_token
        att_id, _applied, _ = self._applied_plan(
            client, user, token, alice_project, monkeypatch, install_writer=False,
        )
        body = self._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in body["results"].values()} == {"failed"}
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert session["nodeReasons"] == {nid: r["error"] for nid, r in body["results"].items()}, session
        assert session["batchReason"] == body["reason"], session
        assert session["batchReason"].startswith("specialist not installed"), session
        # Nothing ran: no node claims a check.
        assert not session.get("nodeChecks"), session

    def test_a_batch_keeps_how_it_checked_each_node_and_drops_its_old_reasons(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Each node a batch ran in the sandbox keeps that check on the plan's
        ledger, which its row's tick says; a node it solved keeps no reason of
        an earlier batch, nor the plan the earlier batch's own."""
        user, token = user_and_token
        att_id, _applied, _ = self._applied_plan(
            client, user, token, alice_project, monkeypatch, install_writer=False,
        )
        failed = self._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in failed["results"].values()} == {"failed"}
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        before = next(c for c in cards if c["attachmentId"] == att_id)
        assert set(before["builderSession"]["nodeReasons"]) == set(failed["results"]), before["builderSession"]
        # The specialist installed through its review, as the migration path does.
        self._release_repair()
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/proposals/"
            f"{before['activeProposal']['proposalId']}/apply",
            headers=_auth(token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        body = self._solve(client, token, alice_project, att_id, node_ids=list(failed["results"])).get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}, body["results"]
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert session["nodeChecks"] == {ref: "ran" for ref in session["nodeIds"]}, session
        assert "nodeReasons" not in session and "batchReason" not in session, session

    def test_missing_specialist_apply_then_retry_solves(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # The migration path for every pre-dev/106 project (edge 8).
        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(
            client, user, token, alice_project, monkeypatch, install_writer=False,
        )
        body = self._solve(client, token, alice_project, att_id).get_json()
        failed = [nid for nid, r in body["results"].items() if r["status"] == "failed"]
        assert failed
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        active = next(c for c in cards if c["attachmentId"] == att_id)["activeProposal"]
        # The user's Apply installs through the same path the blocked repair
        # uses — in the real "visible nowhere" state it would refuse too, so
        # the migration path is tested with the dependency available again.
        self._release_repair()
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/proposals/{active['proposalId']}/apply",
            headers=_auth(token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        installed = client.get(f"/api/agents/projects/{alice_project}", headers=_auth(token)).get_json()["agents"]
        assert self.WRITER in {a["dirName"] for a in installed}
        retry = self._solve(client, token, alice_project, att_id, node_ids=failed).get_json()
        assert {r["status"] for r in retry["results"].values()} == {"solved"}
        assert "reason" not in retry
        assert retry["builderSession"]["phase"] == "ready"

    def test_refused_install_mint_is_never_claimed_as_awaiting_review(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(
            client, user, token, alice_project, monkeypatch, install_writer=False,
        )
        monkeypatch.setattr(
            'utk_curio.backend.app.agents.application.proposals.mint._mint_project_install',
            lambda *a, **k: ("refused", "no saved project spec is available", None),
        )
        body = self._solve(client, token, alice_project, att_id).get_json()
        assert all(r["status"] == "failed" for r in body["results"].values())
        assert "awaits review" not in body["reason"]
        assert "no saved project spec is available" in body["reason"]
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        assert [p["type"] for p in solve_turn["content"]] == ["card"]

    def test_no_text_path_can_solve(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # Injection resistance: a model reply claiming a solve changes nothing —
        # only the authenticated endpoint fills nodes.
        user, token = user_and_token
        att_id, applied, _ = self._applied_plan(client, user, token, alice_project, monkeypatch)
        monkeypatch.setattr(
            "utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn",
            lambda config, messages, **kwargs: "Done: I solved every node and wrote its code.",
        )
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run",
            json={"message": "solve everything now"}, headers=_auth(token),
        )
        assert r.status_code == 200  # the reply claims success; nothing ran
        assert not [p for p in r.get_json()["content"] if p["type"] == "change"]
        nodes = {n["id"]: n for n in self._spec_nodes(user, alice_project)}
        for created in applied["nodes"]:
            assert nodes[created["id"]]["content"] == ""


class TestStreamedSolve:
    """dev/63 — the DEC-021 user slice: per-node SSE progress, user
    cancellation (unstarted targets revert to pending), disconnect-safe
    persistence. The blocking endpoint drains the same generator."""

    def _sse_events(self, response) -> list[tuple[str, dict]]:
        import json as _json

        events = []
        for block in response.get_data(as_text=True).strip().split("\n\n"):
            lines = dict(l.split(": ", 1) for l in block.splitlines() if ": " in l)
            events.append((lines["event"], _json.loads(lines["data"])))
        return events

    def test_stream_emits_per_node_progress_then_done(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/stream",
            json={}, headers=_auth(token),
        )
        assert r.status_code == 200
        events = self._sse_events(r)
        names = [name for name, _ in events]
        assert names[0] == "solve_started"
        assert names[-1] == "done"
        assert names.count("node_started") == 2 and names.count("node_result") == 2
        started = dict(events)["solve_started"]
        assert sorted(started["targets"]) == sorted(n["id"] for n in applied["nodes"])
        # Each node_result carries the dev/57-extracted content.
        for name, payload in events:
            if name == "node_result":
                assert payload["status"] == "solved" and payload["content"]
        done = events[-1][1]
        assert done["cancelled"] is False and done["notAttempted"] == []
        assert done["builderSession"]["phase"] == "ready"
        assert "solvingSince" not in done["builderSession"]
        assert "solveExecutionId" not in done["builderSession"]
        # The persisted spec carries the contents (the one finally-write).
        nodes = {n["id"]: n for n in helper._spec_nodes(user, alice_project)}
        for item in done["appliedContents"]:
            assert nodes[item["nodeId"]]["content"] == item["content"]

    def test_a_plans_solve_runs_carry_the_askers_session(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        """Each run of a plan's Solve carries the session of whoever asked, as
        Run node's do, the run of a node that reads the output an earlier run
        of the Solve made among them."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, _applied, _ = TestSolve()._applied_plan(client, user, token, alice_project, monkeypatch)
        sent = []

        def _exec(endpoint, payload):
            sent.append(payload)
            return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        (edge,) = projects_storage.read_spec(_user_dir_key(user), alice_project)["dataflow"]["edges"]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/stream",
            json={}, headers=_auth(token),
        )
        assert r.status_code == 200
        results = self._sse_events(r)[-1][1]["results"]
        assert {result["status"] for result in results.values()} == {"solved"}, results
        # The second node ran alone, on the output the first node's run made.
        assert results[edge["target"]]["attempts"][0]["reusedNodes"] == [edge["source"]]
        assert len(sent) == 2
        assert [payload.get("session_id") for payload in sent] == [token, token]

    def test_preflight_errors_stay_json(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        att_id, _ = helper._setup(client, user, token, alice_project, monkeypatch)
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/stream",
            json={}, headers=_auth(token),
        )
        assert r.status_code == 409  # no applied plan — never a stream
        assert "apply a plan first" in r.get_json()["error"]

    def _solve_gen(self, user, project_id, att_id):
        from utk_curio.backend.app.agents.application.solve import session as packages_session
        from utk_curio.backend.app.agents.application.solve import simulation
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
        from utk_curio.backend.app.projects.services import _user_dir_key

        config = ProviderConfig(api_key="k", api_type="openai_compatible", base_url="http://x", model="m")
        return packages_session.solve_attachment_stream(
            _user_dir_key(user), project_id, att_id, config
        )

    def test_cancel_reverts_unstarted_targets_to_pending(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        import json as _json
        import threading

        from utk_curio.backend.app.agents.application.solve import session as packages_session
        from utk_curio.backend.app.agents.application.solve import simulation
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestSolve()
        # A 5-node plan: 3 dispatch immediately (the worker pool), 2 queue.
        plan = {"goal": "big", "nodes": [
            {"ref": f"n{i}", "nodeType": "curio.builtin/python-computation",
             "title": f"Step {i}", "intent": f"do step {i}"}
            for i in range(5)
        ], "edges": []}
        reply = f"```curio.v1\n{_json.dumps({'dataflowPlan': plan})}\n```"
        att_id, applied, _ = helper._applied_plan(
            client, user, token, alice_project, monkeypatch, replies=[reply],
        )
        gate = threading.Event()
        # A child's call of its builder: its first round is in flight. A Stop
        # ends a node's rounds before the next (``batch.SolveBatch``), so a
        # child the cancel finds before its first round runs none.
        in_a_round = threading.Semaphore(0)

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            in_a_round.release()
            gate.wait(timeout=10)  # children hold until the cancel lands
            return "generated"

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        gen = self._solve_gen(user, alice_project, att_id)
        events: list = []
        done_evt = threading.Event()
        started_count = threading.Semaphore(0)

        def _drain():
            for kind, payload in gen:
                events.append((kind, payload))
                if kind == "node_started":
                    started_count.release()
            done_evt.set()

        t = threading.Thread(target=_drain)
        t.start()
        for _ in range(3):  # the full worker pool is busy
            assert started_count.acquire(timeout=10)
        for _ in range(3):  # each child's first round is in flight
            assert in_a_round.acquire(timeout=10)
        packages_session.request_solve_cancel(_user_dir_key(user), alice_project, att_id)
        gate.set()  # in-flight children finish and are KEPT
        assert done_evt.wait(timeout=10)
        t.join(timeout=10)
        done = next(p for k, p in events if k == "done")
        assert done["cancelled"] is True
        assert len(done["notAttempted"]) == 2
        statuses = sorted(r["status"] for r in done["results"].values())
        assert statuses == ["solved", "solved", "solved"]
        # Unstarted victims stay pending; the phase honestly says applied.
        runs = done["builderSession"]["nodeRuns"]
        assert sorted(runs.values()) == ["pending", "pending", "solved", "solved", "solved"]
        assert done["builderSession"]["phase"] == "applied"
        assert "cancelRequested" not in done["builderSession"]

    def test_disconnect_persists_partials_and_exits_solving(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        gen = self._solve_gen(user, alice_project, att_id)
        seen = []
        for kind, payload in gen:
            seen.append(kind)
            if kind == "node_result":
                break
        gen.close()  # the client vanished mid-stream (GeneratorExit)
        # dev/115 (DEC-021 single-process slice): the client's disconnect only
        # UNSUBSCRIBES — the batch runs on as a detached job and finishes on
        # its own; the persisted session is the truth once it has.
        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        job = agent_jobs.latest_job(_user_dir_key(user), alice_project, att_id)
        assert job is not None
        job.thread.join(timeout=10)
        assert job.status == "done"
        spec = projects_storage.read_spec(_user_dir_key(user), alice_project)
        record = next(
            a for a in spec["dataflow"]["agentAttachments"] if a["attachmentId"] == att_id
        )
        session = record["builderSession"]
        # Everything that completed persisted; the phase is never wedged.
        assert session["phase"] in ("ready", "applied")
        assert "solvingSince" not in session and "solveExecutionId" not in session
        assert "solved" in session["nodeRuns"].values()

    def test_cancel_endpoint_requires_a_running_solve(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/cancel",
            headers=_auth(token),
        )
        assert r.status_code == 409
        assert "no solve is running" in r.get_json()["error"]

    def test_cancel_endpoint_sets_the_durable_flag(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        import threading

        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        key = _user_dir_key(user)
        spec = projects_storage.read_spec(key, alice_project)
        record = next(a for a in spec["dataflow"]["agentAttachments"] if a["attachmentId"] == att_id)
        # dev/115: a "solving" session is live only while THIS process holds
        # its job (single-process lease); simulate the running batch with a
        # registered job that blocks until released.
        gate = threading.Event()

        def _events():
            gate.wait(timeout=10)
            yield "done", {}

        job = agent_jobs.start_job(
            user_key=key, project_id=alice_project, attachment_id=att_id,
            kind="solve-batch", job_id="live-solve", events=_events(),
        )
        record["builderSession"]["phase"] = "solving"
        record["builderSession"]["solvingSince"] = 1.0
        record["builderSession"]["solveExecutionId"] = "live-solve"
        projects_storage.write_spec(key, alice_project, spec)
        try:
            r = client.post(
                f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/cancel",
                headers=_auth(token),
            )
            assert r.status_code == 200 and r.get_json()["cancelRequested"] is True
            spec = projects_storage.read_spec(key, alice_project)
            record = next(a for a in spec["dataflow"]["agentAttachments"] if a["attachmentId"] == att_id)
            assert record["builderSession"]["cancelRequested"] is True
            # Idempotent while "running".
            assert client.post(
                f"/api/agents/projects/{alice_project}/attachments/{att_id}/solve/cancel",
                headers=_auth(token),
            ).status_code == 200
        finally:
            gate.set()
            job.thread.join(timeout=5)


class TestASolveThatIsStarting:
    """The tabs list the agents as soon as a Solve's session says solving,
    while the request that started it still resolves what its batch needs.
    From that write on, the Solve is this process's."""

    def test_a_listing_while_the_solve_starts_finds_it_solving_and_it_runs_to_ready(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        import threading

        from utk_curio.backend.app.agents.application.proposals import acquire

        user, token = user_and_token
        helper = TestSolve()
        att_id, _, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        settle = acquire._settle_discovery_acquisitions
        listings: list = []

        def _listed_meanwhile(user_key, project_id):
            # Another tab lists the agents, on a thread of its own as the
            # server serves it, after the session's write and before the
            # batch's job runs.
            if not listings:
                def _list():
                    listings.append(client.application.test_client().get(
                        f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token),
                    ))

                other = threading.Thread(target=_list, daemon=True)
                other.start()
                other.join(timeout=30)
            return settle(user_key, project_id)

        monkeypatch.setattr(acquire, "_settle_discovery_acquisitions", _listed_meanwhile)
        resp = helper._solve(client, token, alice_project, att_id)

        [listing] = listings
        assert listing.status_code == 200, listing.get_json()
        [card] = [a for a in listing.get_json()["attachments"] if a["attachmentId"] == att_id]
        session = card["builderSession"]
        assert session["phase"] == "solving", session
        # The dock's running dot names the execution the session does.
        assert (card["liveJob"] or {}).get("executionId") == session["solveExecutionId"], card["liveJob"]
        assert resp.status_code == 200, resp.get_json()
        body = resp.get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        assert body["builderSession"]["phase"] == "ready"
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        assert not [t for t in turns if (t.get("text") or "").startswith("Solve was interrupted")]

    def test_a_solve_that_fails_to_start_leaves_its_attachment_free_to_solve(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        from utk_curio.backend.app.agents.application.turns import grounding

        user, token = user_and_token
        helper = TestSolve()
        att_id, _, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        ground = grounding._solve_grounding_base

        def _broken(*args, **kwargs):
            raise RuntimeError("the grounding broke")

        monkeypatch.setattr(grounding, "_solve_grounding_base", _broken)
        with pytest.raises(RuntimeError, match="the grounding broke"):
            TestStreamedSolve()._solve_gen(user, alice_project, att_id)
        monkeypatch.setattr(grounding, "_solve_grounding_base", ground)
        resp = helper._solve(client, token, alice_project, att_id)
        assert resp.status_code == 200, resp.get_json()
        body = resp.get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        assert body["builderSession"]["phase"] == "ready"


class TestGeneratedContentExtraction:
    """dev/57 — Solve and the node mints write only executable content."""

    def test_solve_strips_child_response_formatting(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        solve_helper = TestSolve()
        att_id, _, _ = None, None, None
        att_id, applied, _ = solve_helper._applied_plan(client, user, token, alice_project, monkeypatch)
        wrapped = "Here is the code:\n```python\nprint('clean')\n```\nEnjoy!"
        state = {"n": 0}

        def _fake_run(config, messages, **kwargs):
            from utk_curio.backend.app.agents.application.solve import session as packages_session
            from utk_curio.backend.app.agents.application.solve import simulation
            from utk_curio.backend.app.agents.application.turns import delegates
            from utk_curio.backend.app.agents.application.turns import titles
            from utk_curio.backend.app.agents.infrastructure import providers

            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            state["n"] += 1
            return wrapped

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        body = solve_helper._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        for item in body["appliedContents"]:
            assert item["content"] == "print('clean')"
        nodes = {n["id"]: n for n in solve_helper._spec_nodes(user, alice_project)}
        for created in applied["nodes"]:
            assert nodes[created["id"]]["content"] == "print('clean')"

    def test_node_create_mint_strips_wrapped_params(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestNodeCreate()
        wrapped_content = "Here you go:\\n```python\\nprint('tidy')\\n```"
        att_id, _ = helper._setup(
            client, token=token, user=user, project_id=alice_project, monkeypatch=monkeypatch,
            replies=[helper._create_tail(content=wrapped_content), "done"],
        )
        r = helper._run(client, token, alice_project, att_id)
        card = next(p for p in r.get_json()["content"] if p["type"] == "change")
        assert card["preview"] == "print('tidy')"
        [landed] = r.get_json()["changes"]
        assert landed["canvas"]["node"]["content"] == "print('tidy')"
        nodes = {n["id"]: n for n in TestSolve()._spec_nodes(user, alice_project)}
        assert nodes[landed["canvas"]["node"]["id"]]["content"] == "print('tidy')"


class TestTheBlockingSolveWrites:
    """The Solve batch writes each solved node's content (its one mode)."""

    def test_the_blocking_solve_writes_directly(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, _ = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        body = helper._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}
        assert "mode" not in body  # byte-compatible blocking payload
        assert body["builderSession"]["phase"] == "ready"


def _landed_plan(client, user, token, project_id, monkeypatch, replies=None, install_nb=False):
    """A plan the Dataflow Builder landed: its attachment, the plan's change
    card, and each plan ref with the node it placed."""
    helper = TestDataflowPlanMint()
    att_id, calls = helper._setup(
        client, user, token, project_id, monkeypatch,
        **({"replies": replies} if replies else {}),
    )
    if install_nb:
        client.post(
            f"/api/agents/projects/{project_id}/install",
            json={"coord": "agent.curio.node-builder@1"}, headers=_auth(token),
        )
    r = helper._run(client, token, project_id, att_id)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert not [p for p in body["content"] if p["type"] == "proposal"], "a plan waited for review"
    card = next(p for p in body["content"] if p["type"] == "change")
    cards = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token)).get_json()["attachments"]
    planner = next(c for c in cards if c["attachmentId"] == att_id)
    return att_id, card, dict(planner["builderSession"]["nodeIds"]), calls


def _node_agent(client, token, project_id, node_id):
    """The Node Builder attached to the node *node_id*, as the listing has it."""
    cards = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token)).get_json()["attachments"]
    return next((c for c in cards if c["target"] == {"kind": "node", "targetId": node_id}
                 and c["coord"].startswith("agent.curio.node-builder@")), None)


def _saved_nodes(user, project_id) -> dict:
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    spec = projects_storage.read_spec(_user_dir_key(user), project_id)
    return {n["id"]: n for n in spec["dataflow"]["nodes"]}


class TestALandedPlan:
    """dev/71: a plan lands whole: its nodes, each with its agent, and every
    connection it draws, in one write; per-node Run executes through the node
    and journals real results for the agents."""

    def test_its_connections_land_with_it(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        att_id, card, ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        assert card["kind"] == "plan" and card["status"] == "applied"
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        spec = projects_storage.read_spec(_user_dir_key(user), alice_project)
        (edge,) = spec["dataflow"]["edges"]
        assert (edge["source"], edge["target"]) == (ids[refs[0]], ids[refs[1]])

    def test_edges_to_existing_nodes_land_with_it(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        import json as _json

        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        plan = {"goal": "extend", "nodes": [
            {"ref": "a", "nodeType": "curio.builtin/python-computation",
             "title": "Analyze", "intent": "crunch"},
        ], "edges": [{"from": "n1", "to": "a"}]}  # n1 = the seeded baseline node
        reply = f"Plan.\n```curio.v1\n{_json.dumps({'dataflowPlan': plan})}\n```"
        _att, _card, ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch, replies=[reply])
        spec = projects_storage.read_spec(_user_dir_key(user), alice_project)
        (edge,) = spec["dataflow"]["edges"]
        assert edge["source"] == "n1"  # the existing node, wired with the plan
        assert edge["target"] == ids["a"]

    def test_it_attaches_the_node_builder_when_installed(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        _att, card, ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch, install_nb=True)
        for node_id in ids.values():
            attached = _node_agent(client, token, alice_project, node_id)
            assert attached is not None, node_id
        # The card says it, as the result of an apply did.
        assert any("Node Builder" in line for line in card["lines"]), card["lines"]

    def test_it_repairs_the_closure_and_attaches_the_node_builder(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # dev/126 (DEC-080): the Node Builder is a required agent of the
        # Dataflow Builder, so a plan in a project that lacks it completes the
        # closure and the created node carries its agent.
        user, token = user_and_token
        _att, _card, ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        assert all(_node_agent(client, token, alice_project, node_id) for node_id in ids.values())

    def test_without_the_node_builder_its_nodes_still_land(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # The remaining path to an agent-less node: the closure cannot be
        # completed (a required agent visible nowhere). Creation never fails
        # over its agent (dev/71).
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        att_id, _ = helper._setup(client, user, token, alice_project, monkeypatch)
        _drop_from_lockfile(user, alice_project, "agent.curio.node-builder@1")
        _block_closure_repair(monkeypatch)
        r = helper._run(client, token, alice_project, att_id)
        assert r.status_code == 200, r.get_json()
        changes = [p for p in r.get_json()["content"] if p["type"] == "change"]
        assert changes, [p["type"] for p in r.get_json()["content"]]
        card = changes[0]
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()["attachments"]
        ids = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]["nodeIds"]
        assert len(ids) == 2
        assert all(node_id in _saved_nodes(user, alice_project) for node_id in ids.values())
        assert all(_node_agent(client, token, alice_project, node_id) is None for node_id in ids.values())
        assert card["status"] == "applied"

    def test_run_node_executes_the_chain_and_journals_real_runs(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.execution import runtime_journal
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec",
            lambda endpoint, payload: {
                "stdout": ["ran"], "stderr": "",
                "output": {"path": "art-run", "dataType": "dataframe"},
            },
        )
        att_id, card, ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
            json={"ref": refs[1]}, headers=_auth(token),
        )
        assert r.status_code == 200
        events = TestStreamedSolve()._sse_events(r)
        names = [k for k, _ in events]
        assert names[0] == "run_started" and "node_executed" in names
        done = events[-1][1]
        assert done["ok"] is True
        assert len(done["order"]) == 2  # the upstream chain ran too
        target = done["nodes"][ids[refs[1]]]
        assert target["output"]["dataType"] == "dataframe"
        # A REAL run in the journal — agents read it via node.runtime.read.
        record = runtime_journal.read_record(_user_dir_key(user), alice_project, ids[refs[1]])
        assert record["validation"] is False and record["status"] == "ok"

    def test_run_node_tags_every_artifact_with_the_callers_session(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # Play tags each artifact with the browser's sign-in token, and the
        # sandbox serves a tagged artifact only to that session. An untagged
        # one is served to any signed-in session that names its id.
        user, token = user_and_token
        sent = []

        def _exec(endpoint, payload):
            sent.append(payload)
            return {
                "stdout": ["ran"], "stderr": "",
                "output": {"path": "art-run", "dataType": "dataframe"},
            }

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        att_id, card, _ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
            json={"ref": refs[1]}, headers=_auth(token),
        )
        assert TestStreamedSolve()._sse_events(r)[-1][1]["ok"] is True
        assert len(sent) == 2  # the upstream node and the target
        assert [payload.get("session_id") for payload in sent] == [token, token]

    def test_run_node_failure_reports_honestly(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec",
            lambda endpoint, payload: {
                "stdout": [], "stderr": "Traceback: NameError boom",
                "output": {"path": "", "dataType": "str"},
            },
        )
        att_id, card, _ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        ref = card["plan"]["nodes"][0]["ref"]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
            json={"ref": ref}, headers=_auth(token),
        )
        done = TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["ok"] is False and done["blocker"]
        # Guards: unknown ref / missing node.
        assert client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
            json={"ref": "ghost"}, headers=_auth(token),
        ).status_code == 409
        assert client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
            json={}, headers=_auth(token),
        ).status_code == 422

    @pytest.mark.filterwarnings(
        "ignore:(?s)Exception in thread.*a socket the test refuses:pytest.PytestUnhandledThreadExceptionWarning")
    def test_run_node_raises_what_its_runs_thread_raised_past_every_except(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The run is on a thread of its own, which hands the stream its
        report. What no Exception handler takes, as a test's network guard
        raises for a socket it refuses, ended that thread with nothing handed
        over, and the stream waited for ever. The stream raises it where it
        waits. Read on a thread of its own, so a stream that still waits fails
        this test rather than hanging the suite."""

        class Refused(BaseException):
            """What no Exception handler takes."""

        def _exec(endpoint, payload):
            raise Refused("a socket the test refuses")

        user, token = user_and_token
        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        att_id, card, _ids, _ = _landed_plan(client, user, token, alice_project, monkeypatch)
        ref = card["plan"]["nodes"][0]["ref"]
        raised = []

        def _read():
            response = client.post(
                f"/api/agents/projects/{alice_project}/attachments/{att_id}/run-node",
                json={"ref": ref}, headers=_auth(token),
            )
            try:
                response.get_data()
            except Refused as exc:
                raised.append(exc)

        reader = threading.Thread(target=_read, daemon=True)
        reader.start()
        reader.join(timeout=30)
        assert not reader.is_alive(), "the run-node stream still waits for a run whose thread is gone"
        assert [str(exc) for exc in raised] == ["a socket the test refuses"]


class TestBuildAndValidate:
    """dev/67-9 (DEC-054): Build & validate over the plan that landed: one
    transition function for Step and auto; validate, then approve, per node
    in plan order. Code that passes lands as the agent's change, with its
    Undo, and approving only records it; a failure pauses with nothing
    downstream written, and resume continues from the persisted state."""

    def _fake_exec(self, monkeypatch, fail_markers=()):
        def _exec(endpoint, payload):
            if any(m in payload["code"] for m in fail_markers):
                return {"stdout": [], "stderr": "Traceback: boom",
                        "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "",
                    "output": {"path": "art", "dataType": "dataframe"}}

        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec", _exec
        )

    def _setup(self, client, user, token, project_id, monkeypatch, replies):
        att_id, card, ids, calls = _landed_plan(
            client, user, token, project_id, monkeypatch, replies=replies, install_nb=True,
        )
        return att_id, card, ids, calls

    def _simulate(self, client, token, project_id, att_id, mode):
        r = client.post(
            f"/api/agents/projects/{project_id}/attachments/{att_id}/simulate",
            json={"mode": mode}, headers=_auth(token),
        )
        assert r.status_code == 200, r.get_json()
        return TestStreamedSolve()._sse_events(r)

    def test_auto_fills_the_landed_plans_nodes_in_order(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, card, ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        # The plan landed with no code: Build & validate writes it.
        assert all(_saved_nodes(user, alice_project)[ids[ref]]["content"] == "" for ref in refs)
        events = self._simulate(client, token, alice_project, att_id, "auto")
        done = events[-1][1]
        assert done["status"] == "completed"
        session = done["builderSession"]
        assert set(session["nodeStates"].values()) == {"approved"}
        assert session["phase"] == "ready"
        # In plan order: validate then approve, node by node.
        actions = [(p["action"], p["ref"]) for k, p in events if k == "action_result"]
        assert actions == [("validate", refs[0]), ("approve", refs[0]), ("validate", refs[1]), ("approve", refs[1])]
        # Each validated node's code landed as a change, whose event rides the
        # stream for a canvas no doc binds; nothing is created or connected.
        names = [k for k, _ in events]
        assert names.count("change") == 2
        assert not {"node_created", "edges_created", "plan_removals"} & set(names)
        saved = _saved_nodes(user, alice_project)
        assert all(saved[ids[ref]]["content"] == "print('generated')" for ref in refs)
        # The approval is recorded on each node's change (DEC-054), whose card
        # is in the node's own agent's chat (dev/72).
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        records = {
            record["attachmentId"]: record
            for record in projects_storage.read_spec(_user_dir_key(user), alice_project)["dataflow"]["agentAttachments"]
        }
        for ref in refs:
            entry = session["nodeChanges"][ref]
            assert entry["attachmentId"] != att_id
            kept = next(c for c in records[entry["attachmentId"]]["changes"] if c["changeId"] == entry["changeId"])
            assert kept["approvedBy"] == "simulation-auto"
            home = client.get(
                f"/api/agents/projects/{alice_project}/attachments/{entry['attachmentId']}/session",
                headers=_auth(token),
            ).get_json()["turns"]
            assert any(p.get("changeId") == entry["changeId"] for t in home for p in t.get("content") or [])

    def test_build_and_validate_runs_carry_the_askers_session(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Each run of Build & validate carries the session of whoever asked,
        as Run node's do, the run of a node before the one it checks among
        them."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        sent = []

        def _exec(endpoint, payload):
            sent.append(payload)
            return {"stdout": [], "stderr": "", "output": {"path": "art", "dataType": "dataframe"}}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        att_id, _card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        done = self._simulate(client, token, alice_project, att_id, "auto")[-1][1]
        assert done["status"] == "completed", done
        # Load alone, then Load again before Analyze.
        assert len(sent) == 3
        assert [payload.get("session_id") for payload in sent] == [token, token, token]

    def test_a_build_that_builds_the_whole_plan_ends_with_one_sentence(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The plan's chat keeps each node's own turn for the agents, its row
        on the plan's card saying it for people, and says once, when the build
        leaves every node built, how each node's code was checked and where
        its code and checks are. The ledger keeps each node's check, which
        its row's tick says."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        done = self._simulate(client, token, alice_project, att_id, "auto")[-1][1]
        assert done["status"] == "completed"
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        assert done["builderSession"]["nodeChecks"] == {ref: "ran" for ref in refs}
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session", headers=_auth(token),
        ).get_json()["turns"]
        per_node = [t for t in turns if "the trace and the change live in the node's" in (t.get("text") or "")]
        assert len(per_node) == len(refs) and all(t.get("forAgents") is True for t in per_node), per_node
        last = turns[-1]
        assert last["role"] == "agent" and not last.get("forAgents"), last
        assert last["text"] == (
            "Built all 2 nodes. Load and Analyze ran in the sandbox. "
            "Each node's code and checks are in its Node Builder."
        ), last["text"]

    def test_the_closing_sentence_says_each_check_in_words(self):
        from utk_curio.backend.app.agents.application.solve.simulation import built_sentence

        assert built_sentence(
            [("CPL branches", "ran"), ("Branch points", "ran"), ("Library branch map", "valid")], "Node Builder",
        ) == (
            "Built all 3 nodes. CPL branches and Branch points ran in the sandbox, and Library branch map is "
            "valid against its grammar. Only a browser runs that document: run the dataflow to see it. "
            "Each node's code and checks are in its Node Builder."
        )
        # Several of a kind, a node with no code to run, and nodes whose code
        # landed with different agents.
        assert built_sentence(
            [("Load", "ran"), ("Map", "valid"), ("Chart", "valid"), ("Notes", "written")], None,
        ) == (
            "Built all 4 nodes. Load ran in the sandbox, Map and Chart are valid against their grammar, and "
            "Notes was written, with no code to run. Only a browser runs those documents: run the dataflow to "
            "see them. Each node's code and checks are in its own agent's chat."
        )
        # One node; a node whose check the ledger does not hold says none.
        assert built_sentence([("Load", None)], "Node Builder") == (
            "Built its node. Its code and checks are in its Node Builder."
        )

    def test_the_closing_sentence_claims_no_check_of_code_changed_after_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The first node's row Solve ran its code in the sandbox; then
        someone changed that code by hand. The check was of the code before:
        the listing every tab reads holds it no more, and the build that
        builds the rest says how each node it can vouch for was checked,
        never that the changed one ran."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, card, ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        first = TestValidateNode()._validate(client, token, alice_project, att_id, {"ref": refs[0]})[-1][1]
        assert first["verdict"] == "pass"
        assert first["builderSession"]["nodeChecks"] == {refs[0]: "ran"}
        # The row's Solve keeps where its code's change lives, as a build does.
        assert first["builderSession"]["nodeChanges"][refs[0]] == {
            "changeId": first["changeId"], "attachmentId": first["changeAttachmentId"],
        }

        def listed_checks():
            cards = client.get(
                f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token),
            ).get_json()["attachments"]
            return next(c for c in cards if c["attachmentId"] == att_id)["builderSession"].get("nodeChecks")

        assert listed_checks() == {refs[0]: "ran"}
        key = _user_dir_key(user)
        spec = projects_storage.read_spec(key, alice_project)
        next(n for n in spec["dataflow"]["nodes"] if n["id"] == ids[refs[0]])["content"] = "print('mine')"
        projects_storage.write_spec(key, alice_project, spec)
        assert listed_checks() == {}
        done = self._simulate(client, token, alice_project, att_id, "auto")[-1][1]
        assert done["status"] == "completed"
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session", headers=_auth(token),
        ).get_json()["turns"]
        assert turns[-1]["text"] == (
            "Built all 2 nodes. Analyze ran in the sandbox. Each node's code and checks are in its Node Builder."
        ), turns[-1]["text"]
        assert listed_checks() == {refs[1]: "ran"}

    def test_a_build_that_leaves_a_node_to_build_says_no_sentence(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A Step that builds the plan's first node leaves the second to
        build: the plan is not built, and its chat says nothing of it."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, _card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        done = self._simulate(client, token, alice_project, att_id, "step")[-1][1]
        assert done["status"] == "stepped"
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session", headers=_auth(token),
        ).get_json()["turns"]
        assert not [t for t in turns if (t.get("text") or "").startswith("Built ")], turns

    def test_undo_of_a_validated_nodes_code_puts_back_the_code_before(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, card, ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        done = self._simulate(client, token, alice_project, att_id, "auto")[-1][1]
        ref = card["plan"]["nodes"][0]["ref"]
        entry = done["builderSession"]["nodeChanges"][ref]
        undone = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{entry['attachmentId']}/changes/{entry['changeId']}/undo",
            headers=_auth(token),
        )
        assert undone.status_code == 200, undone.get_json()
        assert _saved_nodes(user, alice_project)[ids[ref]]["content"] == ""
        assert undone.get_json()["canvas"][0]["content"] == ""

    def test_a_plan_that_removes_removes_when_it_lands_and_build_fills_the_rest(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        from utk_curio.backend.tests.test_agents.test_routes_proposals import TestDestructiveReplan

        user, token = user_and_token
        self._fake_exec(monkeypatch)
        base = TestDestructiveReplan()
        att_id, _ = base._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Revising.\n" + base._revision_tail(
                nodes=[base._new_node()], edges=[{"from": "a", "to": "cleaner"}],
            ), "print('generated')"],
        )
        client.post(
            f"/api/agents/projects/{alice_project}/install",
            json={"coord": "agent.curio.node-builder@1"}, headers=_auth(token),
        )
        r = base._run(client, token, alice_project, att_id)
        card = next(p for p in r.get_json()["content"] if p["type"] == "change")
        assert card["plan"]["removals"][0]["id"] == "old-loader"
        saved = _saved_nodes(user, alice_project)
        assert "old-loader" not in saved
        # The topology verdict rides the card, as it rode the apply's result.
        assert any(line.startswith("Topology") for line in card["lines"]), card["lines"]
        events = self._simulate(client, token, alice_project, att_id, "auto")
        assert events[-1][1]["status"] == "completed", events[-1]
        assert not any(kind == "plan_removals" for kind, _ in events)

    def test_a_victim_someone_edits_while_the_plan_waits_is_kept_and_the_plan_refused(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """DEC-049.1: a node a plan removes is held to the code the plan read.
        Waiting for a person in the node, the plan finds it changed: nothing
        lands, the victim keeps its code."""
        import time as real_time
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.application.proposals import changes
        from utk_curio.backend.app.collaboration import dataflow_docs, room_state
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.backend.tests.test_agents.test_routes_proposals import TestDestructiveReplan

        user, token = user_and_token
        key = _user_dir_key(user)
        base = TestDestructiveReplan()
        att_id, _ = base._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Revising.\n" + base._revision_tail(
                nodes=[base._new_node()], edges=[{"from": "a", "to": "cleaner"}],
            ), "It changed."],
        )
        held = {"on": True}
        monkeypatch.setattr(room_state, "snapshot", lambda room: {
            "users": [], "outputs": {}, "activity": [],
            "locks": {"old-loader": {"user_id": "someone-else", "name": "Ana"}} if held["on"] else {},
        })

        def _sleep(seconds):
            # Ana edits the node she is in, then leaves it.
            spec = dataflow_docs.live(key, alice_project)
            next(n for n in spec["dataflow"]["nodes"] if n["id"] == "old-loader")["content"] = "precious_new_work()"
            dataflow_docs.write(key, alice_project, spec, dataflow_docs.person(key, "edit"))
            held["on"] = False

        monkeypatch.setattr(changes, "time", SimpleNamespace(monotonic=real_time.monotonic, sleep=_sleep))
        r = base._run(client, token, alice_project, att_id)
        assert r.status_code == 200, r.get_json()
        assert not [p for p in r.get_json()["content"] if p["type"] == "change"]
        saved = _saved_nodes(user, alice_project)
        assert sorted(saved) == ["cleaner", "old-loader"]
        assert saved["old-loader"]["content"] == "precious_new_work()"

    def test_step_performs_exactly_one_action(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        events = self._simulate(client, token, alice_project, att_id, "step")
        done = events[-1][1]
        assert done["status"] == "stepped"
        assert [(p["action"], p["ref"]) for k, p in events if k == "action_result"] == [("validate", refs[0])]
        assert done["nextAction"] == {"action": "approve", "ref": refs[0]}
        states = done["builderSession"]["nodeStates"]
        assert (states[refs[0]], states[refs[1]]) == ("validated", "created")  # exactly ONE action
        # Step to completion: N step calls ≡ one auto run. The completing
        # step reports nextAction None; a further call refuses honestly.
        for _ in range(20):
            events = self._simulate(client, token, alice_project, att_id, "step")
            done = events[-1][1]
            if done["status"] == "completed" or (
                done["status"] == "stepped" and done.get("nextAction") is None
            ):
                break
        assert set(done["builderSession"]["nodeStates"].values()) == {"approved"}
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/simulate",
            json={"mode": "step"}, headers=_auth(token),
        )
        assert r.status_code == 409  # complete: nothing to build

    def test_validation_failure_pauses_and_resume_continues(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        # Every generation fails validation: the run pauses at the FIRST node.
        self._fake_exec(monkeypatch, fail_markers=("always_bad",))
        att_id, card, ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "always_bad()"],
        )
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        events = self._simulate(client, token, alice_project, att_id, "auto")
        done = events[-1][1]
        assert done["status"] == "paused"
        assert done["reason"]["kind"] == "validation-failed"
        assert done["reason"]["ref"] == refs[0]
        assert "nothing was written" in done["reason"]["message"]
        session = done["builderSession"]
        assert session["nodeStates"][refs[0]] == "failed"
        # Nothing downstream of the failure was validated or written.
        assert session["nodeStates"][refs[1]] == "created"
        assert not [k for k, _ in events if k == "change"]
        saved = _saved_nodes(user, alice_project)
        assert saved[ids[refs[0]]]["content"] == saved[ids[refs[1]]]["content"] == ""
        # RESUME, once the sandbox behaves, continues from the failed node.
        self._fake_exec(monkeypatch)
        monkeypatch.setattr(
            "utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn",
            lambda config, messages, **kw: "print('fixed')",
        )
        events = self._simulate(client, token, alice_project, att_id, "auto")
        done = events[-1][1]
        assert done["status"] == "completed"
        assert set(done["builderSession"]["nodeStates"].values()) == {"approved"}
        assert [p["ref"] for k, p in events if k == "action_result" and p["action"] == "validate"] == refs

    def test_a_pause_on_a_failed_node_ends_once_its_rows_solve_builds_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A build paused because a node's check failed. The pause is about
        that node alone: once its row's Solve builds it, the plan is paused on
        nothing, and the line says where the plan stands, Ready once every
        node is built, never that it is paused on a node that is built."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch, fail_markers=("always_bad",))
        att_id, card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "always_bad()"],
        )
        refs = [n["ref"] for n in card["plan"]["nodes"]]
        done = self._simulate(client, token, alice_project, att_id, "auto")[-1][1]
        assert done["status"] == "paused"
        assert done["reason"]["kind"] == "validation-failed" and done["reason"]["ref"] == refs[0]
        # The sandbox behaves now: each row's Solve builds its node.
        self._fake_exec(monkeypatch)
        monkeypatch.setattr(
            "utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn",
            lambda config, messages, **kw: "print('fixed')",
        )
        rows = TestValidateNode()
        first = rows._validate(client, token, alice_project, att_id, {"ref": refs[0]})[-1][1]
        assert first["verdict"] == "pass"
        assert first["builderSession"]["nodeStates"][refs[0]] == "validated"
        assert "pauseReason" not in first["builderSession"], first["builderSession"]["pauseReason"]
        second = rows._validate(client, token, alice_project, att_id, {"ref": refs[1]})[-1][1]
        assert second["verdict"] == "pass"
        # The listing every tab reads: every node built, and no pause.
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token),
        ).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert {session["nodeStates"][ref] for ref in refs} == {"validated"}, session["nodeStates"]
        assert "pauseReason" not in session, session["pauseReason"]

    def test_cancel_stops_at_the_next_boundary(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        from utk_curio.backend.app.agents.application.solve import simulation
        from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, _card, _ids, _ = self._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"],
        )
        # Service-level: cancel after the first action_result.
        config = ProviderConfig(api_key="k", api_type="openai_compatible",
                                base_url="http://x", model="m")
        gen = simulation.simulate_stream(
            _user_dir_key(user), alice_project, att_id, config, mode="auto",
        )
        seen = []
        for kind, payload in gen:
            seen.append((kind, payload))
            if kind == "action_result":
                simulation.request_simulate_cancel(
                    _user_dir_key(user), alice_project, att_id
                )
        done = seen[-1][1]
        assert done["status"] == "cancelled"
        # Everything already done stays done; the guard is cleared.
        assert "simulatingSince" not in done["builderSession"]
        assert "created" in done["builderSession"]["nodeStates"].values()

    def test_preflight_guards(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        att_id, _ = helper._setup(client, user, token, alice_project, monkeypatch)
        base = f"/api/agents/projects/{alice_project}/attachments/{att_id}/simulate"
        # No plan landed yet.
        assert client.post(base, json={"mode": "auto"}, headers=_auth(token)).status_code == 409
        assert client.post(base, json={"mode": "bulk"}, headers=_auth(token)).status_code == 400
        assert client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/simulate/cancel",
            headers=_auth(token),
        ).status_code == 409


class TestValidateNode:
    """dev/67-7: validate one node of a landed plan: generate → execute
    through → verdict → self-correct. Code that passes lands as the agent's
    change, with its validation block; code that fails is not written, and its
    attempts stay in the node's agent chat."""

    def _fake_exec(self, monkeypatch, fail_markers=()):
        calls = []

        def _exec(endpoint, payload):
            calls.append((endpoint, payload))
            if any(m in payload["code"] for m in fail_markers):
                return {"stdout": [], "stderr": "Traceback: ValueError bad column",
                        "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "",
                    "output": {"path": "art-1", "dataType": "dataframe"}}

        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec", _exec
        )
        return calls

    def _setup_plan_node(self, client, user, token, project_id, monkeypatch, replies):
        att_id, card, ids, calls = _landed_plan(
            client, user, token, project_id, monkeypatch, replies=replies, install_nb=True,
        )
        ref = card["plan"]["nodes"][0]["ref"]
        return att_id, ref, ids[ref], calls

    def _validate(self, client, token, project_id, att_id, body):
        r = client.post(
            f"/api/agents/projects/{project_id}/attachments/{att_id}/validate-node",
            json=body, headers=_auth(token),
        )
        assert r.status_code == 200, r.get_json()
        return TestStreamedSolve()._sse_events(r)

    def _card(self, client, token, project_id, attachment_id, change_id):
        turns = client.get(
            f"/api/agents/projects/{project_id}/attachments/{attachment_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        return next(p for t in reversed(turns) for p in (t.get("content") or [])
                    if p.get("type") == "change" and p.get("changeId") == change_id)

    def test_a_pass_lands_the_code_as_the_agents_change(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, ref, node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('validated code')"],
        )
        events = self._validate(client, token, alice_project, att_id, {"ref": ref})
        names = [k for k, _ in events]
        assert names[0] == "validation_started"
        assert "generation_round" in names and "node_executed" in names
        assert "change" in names
        assert names[-1] == "done"
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 1
        assert done["evidence"]["outputDataType"] == "dataframe"
        assert done["builderSession"]["nodeStates"][ref] == "validated"
        # The code that passed is the node's now.
        assert _saved_nodes(user, alice_project)[node_id]["content"] == "print('validated code')"
        # Its card, at the node's agent (dev/72), carries the validation block.
        part = self._card(client, token, alice_project, done["changeAttachmentId"], done["changeId"])
        assert part["validation"]["verdict"] == "pass"
        assert part["kind"] == "content"

    def test_a_pass_keeps_how_it_was_checked_and_says_its_news_where_people_look(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The plan's ledger keeps how the node's code was checked (it ran in
        the sandbox), which its row's tick says. The node's agent's chat draws
        the task the plan's agent asked of it as one quiet line (``asked``),
        says the code ran, and keeps the Solve's trace as a run detail, its
        rounds being the change card's Verification. The plan's chat keeps
        its turn of the node for the agents: the node's row says it is built."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, ref, _node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('validated code')"],
        )
        done = self._validate(client, token, alice_project, att_id, {"ref": ref})[-1][1]
        assert done["builderSession"]["nodeChecks"] == {ref: "ran"}

        def turns_of(attachment_id):
            return client.get(
                f"/api/agents/projects/{alice_project}/attachments/{attachment_id}/session", headers=_auth(token),
            ).get_json()["turns"]

        home = turns_of(done["changeAttachmentId"])
        [asked] = [t for t in home if t["role"] == "user"]
        assert asked["asked"] == {"by": "Dataflow Builder", "task": "solve Load"}, asked
        assert asked["text"].startswith("[Delegated by Dataflow Builder] Solve 'Load'"), asked["text"]
        reply = home[-1]
        assert reply["text"] == "Validated Load: its code ran after 1 round and is written into the node.", reply["text"]
        trace = next(p for p in reply["content"] if p.get("type") == "card")
        assert trace["runDetails"] is True, trace
        plan_chat = turns_of(att_id)
        [solved] = [t for t in plan_chat if "the trace and the change live in the node's" in (t.get("text") or "")]
        assert solved["forAgents"] is True, solved

    def test_an_agents_chat_write_of_a_checked_nodes_code_keeps_no_check(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The node's own agent rewrites its code in its chat. That write runs
        nothing, so the plan keeps no check of the node, the one its row's
        Solve made of the code before included: its row claims none."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch)
        att_id, ref, node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('validated code')"],
        )
        done = self._validate(client, token, alice_project, att_id, {"ref": ref})[-1][1]
        assert done["builderSession"]["nodeChecks"] == {ref: "ran"}
        write = (
            '```curio.v1\n{"toolRequest": {"tool": "node.content.write", '
            f'"params": {{"nodeId": "{node_id}", "content": "print(3)"}}}}}}\n```'
        )
        script = [write, "Rewritten."]
        calls: list = []

        def _fake_run(config, messages, **kwargs):
            from utk_curio.backend.app.agents.application.turns import titles

            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            calls.append(messages)
            return script[min(len(calls) - 1, len(script) - 1)]

        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{done['changeAttachmentId']}/run",
            json={"message": "rewrite it"}, headers=_auth(token),
        )
        assert r.status_code == 200, r.get_json()
        assert _saved_nodes(user, alice_project)[node_id]["content"] == "print(3)"
        records = {
            record["attachmentId"]: record
            for record in projects_storage.read_spec(_user_dir_key(user), alice_project)["dataflow"]["agentAttachments"]
        }
        kept = records[att_id]["builderSession"]
        assert kept["nodeStates"][ref] == "approved", kept
        assert ref not in (kept.get("nodeChecks") or {}), kept
        assert ref not in (kept.get("nodeCheckedCode") or {}), kept
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()["attachments"]
        listed = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert ref not in (listed.get("nodeChecks") or {}), listed

    def test_failure_self_corrects_with_the_traceback(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch, fail_markers=("bad_attempt",))
        att_id, ref, node_id, calls = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "bad_attempt()", "good_attempt()"],
        )
        events = self._validate(client, token, alice_project, att_id, {"ref": ref})
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 2
        verdicts = [p["verdict"] for k, p in events if k == "round_verdict"]
        assert verdicts == ["fail", "pass"]
        # The corrective child saw the previous attempt AND the traceback.
        correction = calls[-1][-1]["content"]
        assert '"previousAttempt"' in correction and "bad_attempt" in correction
        assert "ValueError bad column" in correction
        assert _saved_nodes(user, alice_project)[node_id]["content"] == "good_attempt()"

    def test_a_rows_solve_runs_carry_the_askers_session(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        """Each run of a row's Solve carries the session of whoever asked, as
        Run node's do, the run of its correction among them."""
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        runs = self._fake_exec(monkeypatch, fail_markers=("bad_attempt",))
        att_id, ref, _node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "bad_attempt()", "good_attempt()"],
        )
        done = self._validate(client, token, alice_project, att_id, {"ref": ref})[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 2, done
        assert len(runs) == 2  # the round that failed, then its correction
        assert [payload.get("session_id") for _endpoint, payload in runs] == [token, token]

    def test_exhaustion_fails_loudly_and_writes_nothing(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._fake_exec(monkeypatch, fail_markers=("always_bad",))
        att_id, ref, node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            # Three DIFFERENT failing corrections: a comment-only repeat is not
            # run again (dev/116 live fix).
            replies=["Plan.\n" + helper._plan_tail(), "always_bad()", "always_bad(1)", "always_bad(2)"],
        )
        events = self._validate(client, token, alice_project, att_id, {"ref": ref})
        done = events[-1][1]
        assert done["verdict"] == "fail" and done["rounds"] == 3
        assert done["builderSession"]["nodeStates"][ref] == "failed"
        assert "Traceback" in done["evidence"]["stderrTail"]
        # Failed code is never written; no change is made of it.
        assert "changeId" not in done
        assert not [k for k, _ in events if k == "change"]
        assert _saved_nodes(user, alice_project)[node_id]["content"] == ""
        # Its attempts, each with the code it ran, are in the node's agent chat.
        home = _node_agent(client, token, alice_project, node_id)
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{home['attachmentId']}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        assert any(p.get("type") == "solveAttempts" for t in turns for p in t.get("content") or [])

    def test_a_browser_rendered_plan_node_lands_as_not_executable(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        # dev/118 (DEC-075): a data-pool (or Vega) plan node used to validate
        # as PASS with nothing executed. The generation lands, labeled, and
        # the plan ledger proceeds as for a pass.
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        calls = self._fake_exec(monkeypatch)
        pool_plan = helper._plan_tail(
            nodes=[{"ref": "p", "nodeType": "curio.builtin/data-pool", "title": "Pool", "intent": "hold the data"}],
            edges=[],
        )
        att_id, ref, _node_id, _ = self._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + pool_plan, "{}"],
        )
        events = self._validate(client, token, alice_project, att_id, {"ref": ref})
        done = events[-1][1]
        assert done["verdict"] == "not-executable" and done["rounds"] == 1
        assert done["evidence"]["kind"] == "not-executable"
        assert "no code the sandbox could run" in done["evidence"]["detail"]
        assert calls == []  # nothing reached the sandbox
        assert done["builderSession"]["nodeStates"][ref] == "validated"  # the plan proceeds
        part = self._card(client, token, alice_project, done["changeAttachmentId"], done["changeId"])
        assert part["validation"]["verdict"] == "not-executable"
        assert part["validation"]["attempts"][0]["kind"] == "not-executable"

    def test_preflight_guards(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        att_id, _ = helper._setup(client, user, token, alice_project, monkeypatch)
        base = f"/api/agents/projects/{alice_project}/attachments/{att_id}/validate-node"
        # No ref/nodeId; unknown node; a ref with no landed plan.
        assert client.post(base, json={}, headers=_auth(token)).status_code == 422
        assert client.post(base, json={"nodeId": "ghost"}, headers=_auth(token)).status_code == 404
        assert client.post(base, json={"ref": "a"}, headers=_auth(token)).status_code == 409


class TestNodeContextEnrichment:
    """dev/67-6 — content generation is never blind: Solve children and
    node.content.generate delegates receive the composed node context."""

    def test_solve_children_receive_the_neighborhood(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestSolve()
        att_id, applied, calls = helper._applied_plan(client, user, token, alice_project, monkeypatch)
        helper._solve(client, token, alice_project, att_id)
        child_frames = [
            c[-1]["content"] for c in calls
            if c and "[delegated task" in (c[-1].get("content") or "")
        ]
        assert child_frames  # the children ran
        framed = child_frames[-1]
        assert '"nodeContext"' in framed
        assert '"upstream"' in framed and '"graphSummary"' in framed
        assert '"runtimeStatus"' in framed

    def test_delegate_inputs_enriched_only_for_content_generation(self, tmp_curio):
        from utk_curio.backend.app.agents.application.solve import session as packages_session
        from utk_curio.backend.app.agents.application.solve import simulation
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.application.turns import titles
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.projects import storage as projects_storage

        projects_storage.write_spec("4242", "p-enrich", {"dataflow": {"nodes": [
            {"id": "n1", "type": "t", "goal": "g", "content": ""},
        ], "edges": []}})
        loop_ctx = {"target": {"kind": "node", "targetId": "n1"}}
        enriched = delegates._enriched_delegate_inputs(
            "4242", "p-enrich", loop_ctx, "node.content.generate", {"intent": "x"}
        )
        assert enriched["nodeContext"]["nodeId"] == "n1"
        assert enriched["intent"] == "x"  # the model's keys survive
        # Other capabilities and explicit model-provided context: untouched.
        assert delegates._enriched_delegate_inputs(
            "4242", "p-enrich", loop_ctx, "workflow.plan.create", {"a": 1}
        ) == {"a": 1}
        assert delegates._enriched_delegate_inputs(
            "4242", "p-enrich", loop_ctx, "node.content.generate",
            {"nodeContext": {"mine": True}},
        ) == {"nodeContext": {"mine": True}}


class TestSolveTraceHome:
    """dev/72 — a node's Solve lifecycle lives in its attached Node Builder:
    the trace, the change its code landed as, and the cross-attachment ledger
    advance."""

    def _passing_sandbox(self, monkeypatch):
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec",
            lambda endpoint, payload: {
                "stdout": [], "stderr": "",
                "output": {"path": "art", "dataType": "dataframe"},
            },
        )

    def test_validate_homes_the_trace_and_the_change_at_the_nodes_agent(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._passing_sandbox(monkeypatch)
        att_id, card, ids, _ = _landed_plan(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('validated')"], install_nb=True,
        )
        ref = card["plan"]["nodes"][0]["ref"]
        home = _node_agent(client, token, alice_project, ids[ref])  # dev/71's auto-attached agent
        assert home
        home_id = home["attachmentId"]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/validate-node",
            json={"ref": ref}, headers=_auth(token),
        )
        done = TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["verdict"] == "pass"
        # The change lives with the NODE's agent (dev/72), and it landed: no
        # review waits there.
        assert done["changeAttachmentId"] == home_id
        assert (_node_agent(client, token, alice_project, ids[ref]).get("activeProposal") or {}).get("status") != "pending"
        # Its transcript: the framed task, then the trace card + the change.
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{home_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        assert any("[Delegated by Dataflow Builder] Solve" in t["text"] for t in turns)
        result_turn = next(
            t for t in turns
            if any(p.get("type") == "change" for p in (t.get("content") or []))
        )
        trace = next(p for p in result_turn["content"] if p.get("type") == "card")
        assert trace["title"] == "Solve trace · PASS"
        assert any(line.startswith("round 1: pass") for line in trace["lines"])
        # The PARENT summarizes and links (the delegation part).
        builder_turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/session",
            headers=_auth(token),
        ).get_json()["turns"]
        link = next(
            p for t in reversed(builder_turns) for p in (t.get("content") or [])
            if p.get("type") == "delegation"
        )
        assert link["attachmentId"] == home_id and link["status"] == "ok"
        # The code landed AT THE NODE'S AGENT, and the BUILDER's ledger
        # advanced: the node is validated, its run solved.
        cards = client.get(
            f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)
        ).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == att_id)["builderSession"]
        assert session["nodeStates"][ref] == "validated"
        assert session["nodeRuns"][ids[ref]] == "solved"

    def test_build_and_validate_approves_through_the_home(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        helper = TestDataflowPlanMint()
        self._passing_sandbox(monkeypatch)
        att_id, _card, _ids, _ = _landed_plan(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + helper._plan_tail(), "print('generated')"], install_nb=True,
        )
        resp = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{att_id}/simulate",
            json={"mode": "auto"}, headers=_auth(token),
        )
        done = TestStreamedSolve()._sse_events(resp)[-1][1]
        assert done["status"] == "completed"
        assert set(done["builderSession"]["nodeStates"].values()) == {"approved"}
        # nodeChanges carries the dev/72 {changeId, attachmentId} shape.
        entry = next(iter(done["builderSession"]["nodeChanges"].values()))
        assert entry["changeId"] and entry["attachmentId"] != att_id

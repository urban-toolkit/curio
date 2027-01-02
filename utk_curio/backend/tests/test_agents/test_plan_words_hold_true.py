"""What a plan's ledger, its words and a Dataset Finder's chat say holds true
(fix rounds 3 and 4 of #1654, from reviews of 61c6203c4b and 7f69bb7844).

- A check holds only on the code it ran on: a batch's end, a row's Solve and
  Solve this node keep the digest of the code they checked, never of code a
  person typed meanwhile.
- A check of a node outranks an earlier batch's run of it, and its reason.
- What comes of a pick says nothing that stops being true when a build ends,
  and promises no build nobody starts.
- A batch's clock keeps the batch's start through its waves.
- When no card shows a Finder's candidates, its chat says plainly what it
  found and why none is offered; when another chat's card shows them, it says
  where they are. A list that parses and names nothing found no usable
  source; only a reply Curio could not read says so (step 5.12 of the agent
  chat plan: its two checks of an empty list, and the empty list's case of the
  words, fail at their own assertions on 242487a5c4; the other cases pass
  there).
- A call the runtime kept as text without running it is marked on its turn;
  a call quoted as an example is not.
- The closing sentence and the checks line say what boards S06 and S02 say.
- The reconstruction's intents hold no dash.

Each round 3 check fails at its own assertion on 61c6203c4b, and each round 4
check on 7f69bb7844.
"""

from __future__ import annotations

import json
import time

import pytest

from utk_curio.backend.app.agents.application import dataset_selection
from utk_curio.backend.app.agents.application.proposals import plans
from utk_curio.backend.app.agents.application.solve import node_solve
from utk_curio.backend.app.agents.application.solve import rounds as agents_rounds
from utk_curio.backend.app.agents.application.solve import session as solve_session
from utk_curio.backend.app.agents.application.solve import simulation
from utk_curio.backend.app.agents.application.solve import validate
from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth
# The suites' helpers are reached through their modules: a Test class imported
# by name would be collected, and run, here again.
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_routes_solve as routes_solve
from utk_curio.backend.tests.test_agents import test_source_grounding_routes as source_grounding
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _Harness
from utk_curio.backend.tests.test_agents.test_routes_solve import _landed_plan, _node_agent, _saved_nodes

#: The code the Node Builder writes for each node, and the code a person types.
WRITTEN, TYPED = "print('generated')", "print('mine')"
#: A Dataset Finder's answer when it searched and found nothing: a block that
#: parses, and no lane holds a row.
EMPTY_LIST = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: A candidates block that does not parse: its catalog lane never closes.
UNREADABLE = '{"datasetCandidates": {"lanes": {"external": [], "catalog": [}}}'
#: What a Finder's chat says of a reply whose list Curio could not read.
COULD_NOT_READ = "Curio could not read a list of candidates in my reply"


def _a_person_types(user_key: str, project_id: str, node_id: str, code: str) -> None:
    """A person's edit of the node *node_id*'s code, through the dataflow's one
    writer, as a tab's typing reaches it."""
    with projects_storage.spec_write_lock(user_key, project_id):
        live = dataflow_docs.live(user_key, project_id)
        next(n for n in live["dataflow"]["nodes"] if n["id"] == node_id)["content"] = code
        dataflow_docs.write(user_key, project_id, live, dataflow_docs.person(user_key, "edit"))


def _listed_session(client, token, project_id, attachment_id) -> dict:
    """The plan's ledger as the listing hands it every tab."""
    cards = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token)).get_json()["attachments"]
    return next(c for c in cards if c["attachmentId"] == attachment_id)["builderSession"]


def _scripted(monkeypatch, on_call=None):
    """Every child of a Solve writes :data:`WRITTEN`; *on_call* runs at each
    call, with how many came before it."""
    asked: list = []

    def _fake_run(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        asked.append(1)
        if on_call is not None:
            on_call(len(asked))
        return WRITTEN

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
    return asked


class TestACheckHoldsOnTheCodeItRan:
    def test_a_batch_keeps_no_check_of_a_node_typed_into_after_its_wave(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Wave 1 solves the first node; while wave 2 works on the second, a
        person types into the first. The batch ran the code it wrote, so its
        end keeps that check on that code, which the node holds no more.
        Before, the batch's end kept the check on the code the person typed."""
        user, token = user_and_token
        key = _user_dir_key(user)
        solve = routes_solve.TestSolve()
        att_id, _canvas, _calls = solve._applied_plan(client, user, token, alice_project, monkeypatch)
        ids = _listed_session(client, token, alice_project, att_id)["nodeIds"]
        asked = _scripted(monkeypatch, on_call=lambda n: n == 2 and _a_person_types(key, alice_project, ids["a"], TYPED))
        body = solve._solve(client, token, alice_project, att_id).get_json()
        assert len(asked) == 2 and body["results"][ids["a"]]["status"] == "solved", body["results"]
        assert _saved_nodes(user, alice_project)[ids["a"]]["content"] == TYPED
        assert _listed_session(client, token, alice_project, att_id).get("nodeChecks") == {"b": "ran"}

    def test_a_rows_solve_keeps_no_check_of_code_typed_after_it_landed(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The row's Solve landed the code that passed; a person typed into the
        node before its row was settled. Before, the check was kept on the
        person's code."""
        user, token = user_and_token
        key = _user_dir_key(user)
        rows = routes_solve.TestValidateNode()
        rows._fake_exec(monkeypatch)
        att_id, ref, node_id, _ = rows._setup_plan_node(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + routes_proposals.TestDataflowPlanMint()._plan_tail(), WRITTEN],
        )
        landing = validate._land_validated

        def _then_a_person_types(*args, **kwargs):
            landed = yield from landing(*args, **kwargs)
            _a_person_types(key, alice_project, node_id, TYPED)
            return landed

        monkeypatch.setattr(validate, "_land_validated", _then_a_person_types)
        done = rows._validate(client, token, alice_project, att_id, {"ref": ref})[-1][1]
        assert done["verdict"] == "pass", done
        assert ref not in (_listed_session(client, token, alice_project, att_id).get("nodeChecks") or {})

    def test_solve_this_node_keeps_no_check_of_code_typed_after_it_wrote(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Solve this node wrote the code that passed into the empty node; a
        person typed into it before the plan's row was settled. Before, the
        plan kept the check on the person's code."""
        user, token = user_and_token
        key = _user_dir_key(user)
        routes_solve.TestValidateNode()._fake_exec(monkeypatch)
        att_id, card, ids, _ = _landed_plan(
            client, user, token, alice_project, monkeypatch,
            replies=["Plan.\n" + routes_proposals.TestDataflowPlanMint()._plan_tail(), WRITTEN], install_nb=True,
        )
        ref = card["plan"]["nodes"][0]["ref"]
        node_id = ids[ref]
        concluding = node_solve._conclude

        def _then_a_person_types(*args, **kwargs):
            said = concluding(*args, **kwargs)
            _a_person_types(key, alice_project, node_id, TYPED)
            return said

        monkeypatch.setattr(node_solve, "_conclude", _then_a_person_types)
        builder = _node_agent(client, token, alice_project, node_id)["attachmentId"]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{builder}/solve-node",
            json={"nodeId": node_id}, headers=_auth(token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        done = routes_solve.TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["verdict"] == "pass", done
        assert ref not in (_listed_session(client, token, alice_project, att_id).get("nodeChecks") or {})


class TestACheckOutranksAnEarlierBatch:
    def test_a_rows_failed_check_after_a_batch_leaves_no_word_of_the_batch_on_its_node(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A batch solved both nodes; then the first node's row Solve checked
        it again, and it failed. Its row reads failed, and the line pauses on
        it: the batch's word on the node is older. Before, the batch's
        "solved" stayed on the node, so the line read it built."""
        user, token = user_and_token
        solve = routes_solve.TestSolve()
        att_id, _canvas, _calls = solve._applied_plan(client, user, token, alice_project, monkeypatch)
        _scripted(monkeypatch)
        ids = _listed_session(client, token, alice_project, att_id)["nodeIds"]
        body = solve._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}, body["results"]
        rows = routes_solve.TestValidateNode()
        rows._fake_exec(monkeypatch, fail_markers=(WRITTEN,))
        done = rows._validate(client, token, alice_project, att_id, {"ref": "a"})[-1][1]
        assert done["verdict"] == "fail", done
        listed = _listed_session(client, token, alice_project, att_id)
        assert listed["nodeStates"]["a"] == "failed", listed
        assert (listed.get("nodeRuns") or {}).get(ids["a"]) != "solved", listed
        assert ids["a"] not in (listed.get("nodeReasons") or {}), listed

    def _a_batch_that_left_its_reasons(self, client, user, token, project_id, monkeypatch):
        """A batch that failed every node, no node writer being in the
        project, keeping its reason on each; then the writer installed through
        its review. Returns the solve helper, the plan's attachment, its node
        ids and the reasons the batch kept."""
        solve = routes_solve.TestSolve()
        att_id, _canvas, _calls = solve._applied_plan(client, user, token, project_id, monkeypatch, install_writer=False)
        failed = solve._solve(client, token, project_id, att_id).get_json()
        assert {r["status"] for r in failed["results"].values()} == {"failed"}, failed["results"]
        listed = _listed_session(client, token, project_id, att_id)
        ids, reasons = listed["nodeIds"], listed.get("nodeReasons") or {}
        assert ids["a"] in reasons, listed
        solve._release_repair()
        cards = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token)).get_json()
        proposal = next(c for c in cards["attachments"] if c["attachmentId"] == att_id)["activeProposal"]["proposalId"]
        r = client.post(
            f"/api/agents/projects/{project_id}/attachments/{att_id}/proposals/{proposal}/apply", headers=_auth(token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        return solve, att_id, ids, reasons

    def test_a_rows_failed_check_says_its_own_failure_not_the_batchs_reason(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A batch left the node failed with its reason; once its writer is
        in, the row's Solve checks the node, and the check fails on its code.
        The row's failure is the check's: the batch's reason goes with the
        batch's run. Before, the row read Failed with the batch's old reason."""
        user, token = user_and_token
        _solve, att_id, ids, _reasons = self._a_batch_that_left_its_reasons(
            client, user, token, alice_project, monkeypatch,
        )
        _scripted(monkeypatch)
        rows = routes_solve.TestValidateNode()
        rows._fake_exec(monkeypatch, fail_markers=(WRITTEN,))
        done = rows._validate(client, token, alice_project, att_id, {"ref": "a"})[-1][1]
        assert done["verdict"] == "fail", done
        listed = _listed_session(client, token, alice_project, att_id)
        assert listed["nodeStates"]["a"] == "failed" and listed["nodeRuns"][ids["a"]] == "failed", listed
        assert ids["a"] not in (listed.get("nodeReasons") or {}), listed

    def test_solve_this_node_drops_the_batchs_reason_for_the_node_it_built(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A batch left the node failed with its reason; Solve this node then
        builds it. The node's run is solved, and the batch's reason for it
        goes. Before, the ledger kept the old reason beside the new run."""
        user, token = user_and_token
        _solve, att_id, ids, _reasons = self._a_batch_that_left_its_reasons(
            client, user, token, alice_project, monkeypatch,
        )
        _scripted(monkeypatch)
        routes_solve.TestValidateNode()._fake_exec(monkeypatch)
        # The writer came in after the plan landed, so no node holds it yet.
        builder = client.post(
            f"/api/agents/projects/{alice_project}/attachments",
            json={"coord": routes_solve.TestSolve.WRITER, "target": {"kind": "node", "targetId": ids["a"]}},
            headers=_auth(token),
        ).get_json()["attachmentId"]
        r = client.post(
            f"/api/agents/projects/{alice_project}/attachments/{builder}/solve-node",
            json={"nodeId": ids["a"]}, headers=_auth(token),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        done = routes_solve.TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["verdict"] == "pass", done
        listed = _listed_session(client, token, alice_project, att_id)
        assert listed["nodeRuns"][ids["a"]] == "solved", listed
        assert ids["a"] not in (listed.get("nodeReasons") or {}), listed


class TestWhatComesOfAPickStaysTrue:
    def test_a_pick_while_a_build_runs_names_no_run_that_ends(self, monkeypatch):
        """A pick made while Build & validate or a Step runs said "the Dataflow
        Builder's Build & validate, running now, builds X from it", which every
        tab kept showing after the build ended. It says what the plan does."""
        monkeypatch.setattr(dataset_selection, "_plan_agent_name", lambda user_key, coord: "Dataflow Builder")
        monkeypatch.setattr(dataset_selection, "_node_named", lambda user_key, project_id, node_id: "Load parks")
        said = {
            running: dataset_selection._plan_waiting("u", "p", "n1", {
                "coord": "agent.curio.dataflow-builder@1", "attachmentId": "dfb", "ref": "parks", "running": running,
            })["reason"]
            for running in ("auto", "step")
        }
        # A running Step leaves the next Step to the person: nothing builds
        # the node until it is pressed, as the words say.
        assert said == {
            "auto": "the Dataflow Builder builds Load parks from it",
            "step": "the Dataflow Builder's next Step builds Load parks from it",
        }


class _Clock:
    """The Solve session's clock, stopped at *at*; anything else of ``time``."""

    def __init__(self, at: float) -> None:
        self.at = at

    def time(self) -> float:
        return self.at

    def __getattr__(self, name):
        return getattr(time, name)


class TestTheBatchClock:
    def test_a_batch_keeps_when_it_began_through_its_waves(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The plan line's clock counts from ``solvingSince``: a chat opened
        during the second wave counts from the batch's start. Before, each
        wave's persist moved it to that wave's end."""
        user, token = user_and_token
        key = _user_dir_key(user)
        solve = routes_solve.TestSolve()
        att_id, _canvas, _calls = solve._applied_plan(client, user, token, alice_project, monkeypatch)
        began = time.time() - 60
        monkeypatch.setattr(solve_session, "_time", _Clock(began))
        seen: list = []

        def _read_the_clock(n: int) -> None:
            if n == 2:
                spec = projects_storage.read_spec(key, alice_project)
                record = next(a for a in spec["dataflow"]["agentAttachments"] if a["attachmentId"] == att_id)
                seen.append(record["builderSession"].get("solvingSince"))

        _scripted(monkeypatch, on_call=_read_the_clock)
        body = solve._solve(client, token, alice_project, att_id).get_json()
        assert {r["status"] for r in body["results"].values()} == {"solved"}, body["results"]
        assert seen == [began], seen


class TestTheFindersChatWithNoCard:
    def test_it_says_what_it_found_and_why_none_is_offered(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Every row the Finder named was rated under the fit floor: the
        runtime made no card. Its chat says so, in a line of its own, and the
        reply stays. Before, its chat drew nothing after the asked line."""
        rows = [{
            "name": f"Chicago context {i}", "sourceType": "portal",
            "url": f"https://data.example.org/context-{i}.geojson",
            "fit": {"score": score, "rationale": "context of the boundaries"},
        } for i, score in enumerate((20, 30))]
        reply = json.dumps({"datasetCandidates": {"lanes": {"external": rows, "catalog": []}}})
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[reply])
        h.solve()
        said = [
            t.get("text") for t in h.session_turns(h.finder_attachment_id())
            if t.get("role") == "agent" and not t.get("forAgents")
        ]
        assert "I found 2 candidates for Load boundaries, and none can be offered: 2 were rated under a fit of 50." in said, said

    def test_a_chats_delegation_says_it_in_the_finders_chat_alone(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A Node Builder's chat turn asks the Dataset Finder for sources
        (turn_loop's delegation), and every row the Finder names is rated
        under the fit floor: no card. The Finder's chat says what it found
        and why none is offered; the chat that asked does not, its turn
        saying the delegation's outcome. Before, the Finder's chat said
        nothing of it."""
        _, token = user_and_token
        nb, df = source_grounding.NB, source_grounding.DF
        source_grounding._install(client, token, alice_project, nb, df)
        asker = source_grounding._attach(client, token, alice_project, nb)
        rows = [{
            "name": f"Chicago context {i}", "sourceType": "portal",
            "url": f"https://data.example.org/context-{i}.geojson",
            "fit": {"score": score, "rationale": "context of the heat"},
        } for i, score in enumerate((20, 30))]
        source_grounding._script(monkeypatch, [
            source_grounding._delegate_tail("dataset.discover", {"intent": "tract-level heat data"}),
            json.dumps({"datasetCandidates": {"lanes": {"external": rows, "catalog": []}}}),
            "None of the sources fit.",
        ])
        source_grounding._run(client, token, alice_project, asker, "build a node that loads tract-level heat data")
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()
        finder = next(c["attachmentId"] for c in cards["attachments"] if c["coord"] == df)

        def said(attachment_id: str) -> list:
            turns = client.get(
                f"/api/agents/projects/{alice_project}/attachments/{attachment_id}/session", headers=_auth(token),
            ).get_json()["turns"]
            return [t.get("text") for t in turns if t.get("role") == "agent"]

        line = "I found 2 candidates, and none can be offered: 2 were rated under a fit of 50."
        assert line in said(finder), said(finder)
        assert line not in said(asker), said(asker)

    # Step 5.12 of the agent chat plan (dev check of 0.17.448,
    # ci-reports/merges-dev-1129, side finding 1): a Finder that answered a
    # block that parses, with no candidate in it, read "Curio could not read a
    # list of candidates in my reply" in its chat.

    def test_a_valid_empty_list_says_the_finder_found_no_usable_source(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The Finder a Solve asked searched and found nothing: its block
        parses, and no lane holds a row. Its chat says it found no usable
        source, as every place that waits on it says, and never that Curio
        could not read its list."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY_LIST])
        h.solve()
        said = _finders_lines(h)
        assert "I found no usable source for Load boundaries." in said, said
        assert not [line for line in said if COULD_NOT_READ in line], said

    def test_a_chats_delegation_of_a_valid_empty_list_says_the_finder_found_no_usable_source(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A Node Builder's chat turn asks the Dataset Finder, which answers a
        block with no candidate in it: the Finder's chat says it found no
        usable source, not that Curio could not read its list."""
        _, token = user_and_token
        nb, df = source_grounding.NB, source_grounding.DF
        source_grounding._install(client, token, alice_project, nb, df)
        asker = source_grounding._attach(client, token, alice_project, nb)
        source_grounding._script(monkeypatch, [
            source_grounding._delegate_tail("dataset.discover", {"intent": "tract-level heat data"}),
            EMPTY_LIST,
            "No source fits.",
        ])
        source_grounding._run(client, token, alice_project, asker, "build a node that loads tract-level heat data")
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()
        finder = next(c["attachmentId"] for c in cards["attachments"] if c["coord"] == df)
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{finder}/session", headers=_auth(token),
        ).get_json()["turns"]
        said = [t.get("text") or "" for t in turns if t.get("role") == "agent"]
        assert "I found no usable source." in said, said
        assert not [line for line in said if COULD_NOT_READ in line], said

    def test_a_block_curio_still_cannot_read_says_so(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A block that does not parse, asked for once more and still not
        parsing, is a reply Curio could not read: its chat says so."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[UNREADABLE])
        h.solve()
        said = _finders_lines(h)
        assert f"I offered no candidates for Load boundaries: {COULD_NOT_READ}." in said, said

    @pytest.mark.parametrize(("reply", "line"), [
        (EMPTY_LIST, "I found no usable source for Load."),
        ("No source covers that.", f"I offered no candidates for Load: {COULD_NOT_READ}."),
        (UNREADABLE, f"I offered no candidates for Load: {COULD_NOT_READ}."),
        (json.dumps({"datasetCandidates": {"lanes": {"external": "none", "catalog": []}}}),
         f"I offered no candidates for Load: {COULD_NOT_READ}."),
        (json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": [
            {"datasetId": "data.nowhere", "name": "Nowhere", "fit": {"score": 90, "rationale": "the boundaries"}},
        ]}}}), "I found 1 candidate for Load, and none can be offered: 1 is not in the Data Catalog."),
        # Review of #1666 (round 2): rows under a lane Curio does not read are
        # a list it could not read; a lane left null names nothing.
        (json.dumps({"datasetCandidates": {"lanes": {"Catalog": [
            {"datasetId": "data.cityofchicago.neighborhoods", "name": "Chicago Neighborhoods"},
        ]}}}), f"I offered no candidates for Load: {COULD_NOT_READ}."),
        (json.dumps({"datasetCandidates": {"lanes": {"external": None, "catalog": []}}}),
         "I found no usable source for Load."),
    ], ids=["empty-list", "prose", "unparsed-block", "lane-not-a-list", "not-in-the-catalog", "lane-it-does-not-read",
            "null-lane"])
    def test_only_a_reply_curio_could_not_read_says_so(self, app, reply, line):
        """What the Finder's chat says of each reply no card shows: a block
        that parses and names nothing found nothing; prose, a block that does
        not parse and a lane that is no list are replies Curio could not
        read; rows the Data Catalog does not hold were found, and none can be
        offered."""
        from utk_curio.backend.app.agents.application.turns import delegates

        loop_ctx: dict = {}
        with app.app_context():
            part, _text, outcome = delegates._mint_candidates_from_delegate(loop_ctx, reply, [])
        assert (part, outcome) == (None, "no-candidates")
        assert delegates.no_card_words(loop_ctx[delegates.NO_CARD], "Load") == line

    def test_the_finders_lines_are_its_agents_text(self, monkeypatch):
        """The Finder reads its chat's lines again as its own words
        (``sessions.context_messages``), so they are agents/ text, each a
        message of the base entry (review of #1666, round 2): with every
        message read as its id, each line is its message."""
        from utk_curio.backend.app.agents.application.turns import delegates
        from utk_curio.backend.app.agents.domain import agent_text

        monkeypatch.setattr(agent_text, "message", lambda message_id, /, **values: f"<{message_id}>")
        said = [delegates.no_card_words(why, "Load") for why in (
            {"named": 0, "unread": True}, {"named": 0}, {"named": 2, "dropped": 1, "under": 1},
        )]
        assert said == [
            "<dataset.finder-could-not-read>", "<dataset.finder-found-nothing>", "<dataset.finder-none-offered>",
        ], said


def _finders_lines(h) -> list[str]:
    """What the chat of the loader's Dataset Finder says to the person: its
    agent turns that a chat draws."""
    return [
        t.get("text") or "" for t in h.session_turns(h.finder_attachment_id())
        if t.get("role") == "agent" and not t.get("forAgents")
    ]


class TestTheBoardsWords:
    def test_the_closing_sentence_says_the_chart_of_a_node_is_valid(self, monkeypatch):
        """Board S06: "…, and the chart of Library branch map is valid." Before,
        "Library branch map is valid against its grammar"."""
        spec = {"dataflow": {"nodes": [
            {"id": "n1", "type": "curio.builtin/python-computation", "content": "print(1)"},
            {"id": "n2", "type": "curio.builtin/vis-vega", "content": "{}"},
        ], "agentAttachments": []}}
        session = {
            "nodeIds": {"a": "n1", "b": "n2"},
            "nodeStates": {"a": "approved", "b": "approved"},
            "nodeChecks": {"a": "ran", "b": "valid"},
            "nodeCheckedCode": {"a": agents_rounds._content_sha("print(1)"), "b": agents_rounds._content_sha("{}")},
        }
        proposal = {"plan": {"nodes": [
            {"ref": "a", "title": "CPL branches", "nodeType": "curio.builtin/python-computation"},
            {"ref": "b", "title": "Library branch map", "nodeType": "curio.builtin/vis-vega"},
        ]}}
        said: list = []
        monkeypatch.setattr(simulation.sessions, "append_turns",
                            lambda user_key, project_id, session_id, attachment_id, turns: said.extend(turns))
        driver = object.__new__(simulation.SimulationDriver)
        driver.user_key, driver.project_id, driver.attachment_id = "u", "p", "dfb"
        driver._say_built(spec, {"attachmentId": "dfb", "sessionId": "s1"}, session, proposal)
        assert [turn["text"] for turn in said] == [
            "Built all 2 nodes. CPL branches ran in the sandbox, and the chart of Library branch map is valid. "
            "Only a browser runs that document: run the dataflow to see it. Each node's code and checks are in its own agent's chat."
        ]

    def test_the_checks_line_says_none_on_the_kind_of_node_it_does_not_attach_to(self):
        """Board S02-details: "Checks: no cycles. Node Builder on 3 nodes,
        Dataset Finder on CPL branches; none on the Python Computation node,
        where it does not attach." Before, "no Dataset Finder on Branch
        points, where it does not attach"."""
        spec = {"dataflow": {"nodes": [
            {"id": "n1", "type": "curio.builtin/data-loading", "title": "CPL branches"},
            {"id": "n2", "type": "curio.builtin/python-computation", "title": "Branch points"},
            {"id": "n3", "type": "curio.builtin/vis-vega", "title": "Library branch map"},
        ], "edges": []}}
        attached = [{
            "attached": [
                {"agentId": "nb", "name": "Node Builder", "nodeId": "n1"},
                {"agentId": "nb", "name": "Node Builder", "nodeId": "n2"},
                {"agentId": "nb", "name": "Node Builder", "nodeId": "n3"},
                {"agentId": "df", "name": "Dataset Finder", "nodeId": "n1"},
            ],
            "skipped": [{"agentId": "df", "name": "Dataset Finder", "nodeId": "n2", "notItsKind": True}],
        }]
        titles_of = {"n1": "CPL branches", "n2": "Branch points", "n3": "Library branch map"}
        templates = {"curio.builtin/python-computation": "Python Computation", "curio.builtin/data-loading": "Data Loading",
                     "curio.builtin/vis-vega": "Vega-Lite"}
        assert plans._plan_checks(spec, attached, titles_of, templates=templates) == [
            "Checks: no cycles. Node Builder on 3 nodes, Dataset Finder on CPL branches; "
            "none on the Python Computation node, where it does not attach."
        ]


class TestACallWrittenAsText:
    """A request block the runtime did not run, kept in the reply's words, is
    marked on its turn (a ``callNotRun`` part naming its tool), so the chat
    leaves it out and says it did not run; a call quoted as an example, in any
    other fence, is the reply's own words, and marks nothing."""

    def _reply(self, client, token, project_id, monkeypatch, reply):
        att, _calls = routes_proposals.TestReviewProposals()._setup(
            client, token, project_id, monkeypatch, replies=[reply],
        )
        body = source_grounding._run(client, token, project_id, att, "how would you search the web?")
        turns = client.get(
            f"/api/agents/projects/{project_id}/attachments/{att}/session", headers=_auth(token),
        ).get_json()["turns"]
        return body, [t for t in turns if t.get("role") == "agent"][-1]

    def test_a_request_block_the_runtime_did_not_run_marks_its_turn(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The Node Builder holds no web.search: its request block, whose
        params are no object, is no request the runtime runs or corrects, and
        stays in the words. Before, the turn said nothing of it."""
        _, token = user_and_token
        block = '```curio.v1\n{"toolRequest": {"tool": "web.search", "params": "heat islands in Chicago"}}\n```'
        body, turn = self._reply(client, token, alice_project, monkeypatch, f"I would search the web first.\n\n{block}")
        assert block in turn["text"], turn["text"]
        marks = [p for p in turn.get("content") or [] if p.get("type") == "callNotRun"]
        assert marks == [{"type": "callNotRun", "tools": ["web.search"]}], turn.get("content")
        assert [p for p in body["content"] if p.get("type") == "callNotRun"] == marks, body["content"]

    def test_a_call_quoted_as_an_example_marks_nothing(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Asked how a web search is called, the reply quotes one in a json
        fence: the reply's own words, which the chat draws as written."""
        _, token = user_and_token
        example = '```json\n{"tool": "web.search", "params": {"query": "heat islands in Chicago"}}\n```'
        _body, turn = self._reply(client, token, alice_project, monkeypatch, f"A web search is called so:\n\n{example}")
        assert example in turn["text"], turn["text"]
        assert not [p for p in turn.get("content") or [] if p.get("type") == "callNotRun"], turn.get("content")

    def test_a_copy_of_a_call_that_ran_is_dropped_and_only_a_call_that_did_not_run_is_marked(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The reply writes its dataflow.read twice, once mid-reply and once as
        its last block, which runs, beside a web.search the Node Builder does
        not hold. The copy of the call that ran leaves the words and is not
        marked; the web.search alone is. Before, the copy was marked as a call
        that did not run, beside the one that ran."""
        _, token = user_and_token
        read = '```curio.v1\n{"toolRequest": {"tool": "dataflow.read", "params": {}}}\n```'
        search = '```curio.v1\n{"toolRequest": {"tool": "web.search", "params": {"query": "heat"}}}\n```'
        att, _calls = routes_proposals.TestReviewProposals()._setup(
            client, token, alice_project, monkeypatch,
            replies=[f"First a search.\n\n{search}\n\nThen the dataflow.\n\n{read}\n\nReading it now.\n\n{read}",
                     "It holds one node."],
        )
        source_grounding._run(client, token, alice_project, att, "what does the dataflow hold?")
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{att}/session", headers=_auth(token),
        ).get_json()["turns"]
        turn = [t for t in turns if t.get("role") == "agent"][-1]
        assert [p for p in turn.get("content") or [] if p.get("type") == "callNotRun"] == [
            {"type": "callNotRun", "tools": ["web.search"]}
        ], turn.get("content")
        assert search in turn["text"] and "dataflow.read" not in turn["text"], turn["text"]
        assert "Then the dataflow." in turn["text"] and "It holds one node." in turn["text"], turn["text"]

    def test_what_counts_as_a_call_kept_in_curios_fence(self):
        """Each call in a ``curio.v1`` block, by its tool or capability, None
        for one too broken to name, a block the words end inside among them;
        a call in another fence, and a block that is no call, count for
        nothing."""
        from utk_curio.backend.app.agents.domain import content

        assert content.calls_in_curio_blocks(
            'A.\n```curio.v1\n{"toolRequest": {"tool": "web.search", "params": "x"}}\n```\nB.\n'
            '```curio.v1\n{"delegateRequest": {"capability": "dataset.discover", "inputs": 3}}\n```'
        ) == ["web.search", "dataset.discover"]
        assert content.calls_in_curio_blocks('```curio.v1\n{"toolRequest": {"tool": "web.se\n```') == [None]
        assert content.calls_in_curio_blocks('Reading it.\n\n```curio.v1\n{"toolRequest": {"tool": "dataflow.re') == [None]
        assert content.calls_in_curio_blocks('```json\n{"tool": "web.search", "params": {}}\n```') == []
        assert content.calls_in_curio_blocks('```curio.v1\n{"suggestedPrompts": ["a"]}\n```') == []
        assert content.calls_in_curio_blocks("Answer.\n```curio.v1\n{broken\n```") == []


class TestTheFindersChatWhenItsCardIsElsewhere:
    def _delegated(self, client, token, project_id, monkeypatch):
        """A Node Builder's chat turn that asks the Dataset Finder for two
        sources it rates well: returns the Node Builder's attachment, the
        Finder's, and the card the Node Builder's turn holds."""
        nb, df = source_grounding.NB, source_grounding.DF
        source_grounding._install(client, token, project_id, nb, df)
        asker = source_grounding._attach(client, token, project_id, nb)
        urls = [f"https://data.example.org/heat-{i}.geojson" for i in range(2)]
        source_grounding._fake_probe(
            monkeypatch, {url: {"status": "verified", "httpStatus": 200, "checkedAt": "now"} for url in urls},
        )
        rows = [{
            "name": f"Chicago heat {i}", "sourceType": "portal", "url": url,
            "fit": {"score": 85, "rationale": "tract-level heat"},
        } for i, url in enumerate(urls)]
        source_grounding._script(monkeypatch, [
            source_grounding._delegate_tail("dataset.discover", {"intent": "tract-level heat data"}),
            json.dumps({"datasetCandidates": {"lanes": {"external": rows, "catalog": []}}}),
            "Pick one of the sources, and I will build the loader.",
        ])
        body = source_grounding._run(client, token, project_id, asker, "build a node that loads tract-level heat data")
        [card] = [p for p in body["content"] if p["type"] == "datasetCandidates"]
        cards = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token)).get_json()
        finder = next(c["attachmentId"] for c in cards["attachments"] if c["coord"] == df)
        return asker, finder, card

    def _elsewhere(self, client, token, project_id, finder) -> dict:
        turns = client.get(
            f"/api/agents/projects/{project_id}/attachments/{finder}/session", headers=_auth(token),
        ).get_json()["turns"]
        return next(p for t in turns for p in t.get("content") or [] if p.get("type") == "candidatesElsewhere")

    def test_a_cleared_chat_leaves_the_finders_line_saying_nothing_of_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The Node Builder's chat that held the card is cleared: the Finder's
        line names a card no chat holds, so its read says the card is gone,
        and the clear tells the Finder's chat it changed. Before, the line
        kept saying where the candidates were."""
        _, token = user_and_token
        asker, finder, _card = self._delegated(client, token, alice_project, monkeypatch)
        assert not self._elsewhere(client, token, alice_project, finder).get("gone")
        told: list = []
        monkeypatch.setattr(sessions, "_change_hooks", [lambda user_key, project_id, att: told.append(att)])
        r = client.delete(f"/api/agents/projects/{alice_project}/attachments/{asker}/session", headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        assert finder in told, told
        assert self._elsewhere(client, token, alice_project, finder).get("gone") is True

    def test_a_detached_asker_leaves_the_finders_line_saying_nothing_of_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The Node Builder that asked is detached: its chat goes with it, so
        the Finder's line says its card is gone, and the Finder's chat is told
        it changed."""
        _, token = user_and_token
        asker, finder, _card = self._delegated(client, token, alice_project, monkeypatch)
        told: list = []
        monkeypatch.setattr(sessions, "_change_hooks", [lambda user_key, project_id, att: told.append(att)])
        r = client.delete(f"/api/agents/projects/{alice_project}/attachments/{asker}", headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        assert finder in told, told
        assert self._elsewhere(client, token, alice_project, finder).get("gone") is True

    def test_it_says_in_one_line_which_chat_holds_its_candidates(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """A Node Builder's chat turn asks the Dataset Finder for sources, and
        the card of what it found is made on the Node Builder's turn. The
        Finder's chat, which holds no card, says where its candidates are, in
        a line whose part names that chat and the card, so the chat leaves
        the reply's candidates out (board F4). Before, it drew the reply's
        JSON."""
        _, token = user_and_token
        nb, df = source_grounding.NB, source_grounding.DF
        source_grounding._install(client, token, alice_project, nb, df)
        asker = source_grounding._attach(client, token, alice_project, nb)
        urls = [f"https://data.example.org/heat-{i}.geojson" for i in range(2)]
        source_grounding._fake_probe(
            monkeypatch, {url: {"status": "verified", "httpStatus": 200, "checkedAt": "now"} for url in urls},
        )
        rows = [{
            "name": f"Chicago heat {i}", "sourceType": "portal", "url": url,
            "fit": {"score": 85, "rationale": "tract-level heat"},
        } for i, url in enumerate(urls)]
        source_grounding._script(monkeypatch, [
            source_grounding._delegate_tail("dataset.discover", {"intent": "tract-level heat data"}),
            json.dumps({"datasetCandidates": {"lanes": {"external": rows, "catalog": []}}}),
            "Pick one of the sources, and I will build the loader.",
        ])
        body = source_grounding._run(client, token, alice_project, asker, "build a node that loads tract-level heat data")
        [card] = [p for p in body["content"] if p["type"] == "datasetCandidates"]
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()
        finder = next(c["attachmentId"] for c in cards["attachments"] if c["coord"] == df)
        turns = client.get(
            f"/api/agents/projects/{alice_project}/attachments/{finder}/session", headers=_auth(token),
        ).get_json()["turns"]
        line = [t for t in turns if t.get("role") == "agent"][-1]
        assert line["text"] == "I found 2 candidates; they are in the Node Builder's chat to pick from.", turns
        assert line.get("content") == [
            {"type": "candidatesElsewhere", "attachmentId": asker, "discoveryId": card["discoveryId"]},
        ], line


class TestNoDashInTheOraclesIntents:
    def test_each_intent_says_its_parts_with_a_colon_and_a_semicolon(self):
        """Curio's text holds no en or em dash: the reconstruction's intents,
        which its plan card's rows draw, put an em dash before "covers" and
        "reads"."""
        from utk_curio.backend.app.agents.evaluation import oracle

        intents = {"loads": {"mustMention": ["branches", "addresses"]}, "chart": {"mustMention": ["count"]}}
        said = [
            oracle._intent_for("loads", "loader", intents, ["data/cpl.csv"]),
            oracle._intent_for("loads", "loader", {}, ["data/cpl.csv"]),
            oracle._intent_for("loads", "loader", {}, (), synthetic=True),
            oracle._intent_for("chart", "visualization", intents),
            oracle._intent_for("chart", "visualization", {}),
        ]
        assert said == [
            "Load for loads: covers branches, addresses; reads data/cpl.csv",
            "Load step for loads: reads data/cpl.csv",
            "Load step for loads: builds sample data inline (synthetic)",
            "Visualise for chart: covers count",
            "Visualise step for chart",
        ]
        assert not [text for text in said if "—" in text or "–" in text], said

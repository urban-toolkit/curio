"""Step 5.6 of the agent chat plan: what the dev check of #1652 found.

On dev 0.17.441 (11-28, ci-reports/finder-candidates-dev-1128/SUMMARY.md):

- After the owner's Apply of an invited editor's pick, nothing built the
  loader: the Apply ended the plan's pause, and with it the Resume the pick
  had told the editor to press, and outside a plan the pick named no control.
- One row of a Finder's card whose reason ran past 160 characters voided the
  whole card ("Dataset Finder returned no usable candidates"), and the loader
  was then built and approved from a dataset nobody picked, which its
  dataflow did not hold.
- The owner's request card named no loader, only a node id.
- A pick's portal download landed titled by its file name, outside the
  dataflow, where a catalog pick's dataset joins it.
- A sentence that started with a dataset's name capitalized it.
- A Hub row linking its ``/about`` page read Verified, though the page is no
  data: the check probed the item's metadata in its place.
- Once one loader's pick added a dataset to the dataflow, another loader's
  card still said Not installed for it.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application import spec_reads
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.application.proposals import acquire
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _reads,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_fetch_delegation import _plan_session, _select
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import (
    CHICAGO,
    LIBRARIES,
    LIBRARIES_NAME,
    _downloads,
    _held_by_the_dataflow,
    _requests_of,
    _the_portals,
)

#: What an editor's pick that waits for the owner says builds the loader once
#: she adds the dataset, by how the loader waits: the plan's Resume, whose pause
#: her Apply leaves, the plan row's Solve that left it waiting, and outside a
#: plan Solve this node, in the loader's Node Builder chat.
#: For a plan's pause, and a run on the plan at the pick, which may pause on
#: the loader or be stopped with no pause kept: Resume, or, on a line that
#: holds no Resume, the start that goes on (*start*: Build & validate plan,
#: or Step for a Step's run).
RESUME_OR_START_ONCE_ADDED = (
    "once it is added, press Resume in the Dataflow Builder's chat, or {start} when the plan's line holds no "
    "Resume, to build the loader"
)
RESUME_OR_BUILD_ONCE_ADDED = RESUME_OR_START_ONCE_ADDED.format(start="Build & validate plan")
ROW_SOLVE_ONCE_ADDED = "once it is added, press its row's Solve in the Dataflow Builder's chat to build the loader"
SOLVE_THIS_NODE_ONCE_ADDED = "once it is added, press Solve this node in the loader's Node Builder chat to build the loader"
#: A second dataset of the portal, which a second loader's pick downloads.
HOURS = "a3vx-4qab"
#: Two loaders of the library branches, which two picks can download.
TWO_BRANCH_LOADERS = {
    "goal": "map the library branches",
    "nodes": [
        {"ref": "load", "nodeType": "curio.builtin/data-loading", "title": "Library branches",
         "intent": "load the library branches"},
        {"ref": "hours", "nodeType": "curio.builtin/data-loading", "title": "Branch hours",
         "intent": "load the branches' hours"},
        {"ref": "both", "nodeType": "curio.builtin/python-computation", "title": "Both",
         "intent": "join the branches and their hours"},
    ],
    "edges": [{"from": "load", "to": "both"}, {"from": "hours", "to": "both"}],
}
#: A dataset named as the dev check's download was, in lower case.
LOWER_NAME = "x8fc-8rcq.geojson (Chicago Public Library locations)"
#: A fit reason as long as the dev check's 100-year loader's (179 characters there).
LONG_REASON = (
    "Peak water depths at the river gauge for the simulated 10-, 50- and 100-year storms, "
    "one row per storm and return period, which is exactly what this 100-year loader keeps."
)
LONG_COVERAGE = (
    "The river gauge on the Chicago River at the Lake Street bridge, the simulated 10-, 50- and "
    "100-year design storms of the 2024 study, every fifteen minutes through each storm's peak."
)


def _catalog_reply(*rows) -> str:
    """The Finder's reply holding *rows* in its Data Catalog lane, each
    ``(dataset id, name, fit, rationale)``."""
    return json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": [
        {"name": name, "sourceType": "catalog", "datasetId": dataset_id,
         "fit": {"score": fit, "rationale": rationale}}
        for dataset_id, name, fit, rationale in rows
    ]}}})


def _listed(h, token: str) -> dict:
    """The dataflow's agents as the canvas of the account of *token* lists
    them, by attachment id: what a tab reads when it opens, and again when
    the dataflow's room says the agents changed."""
    r = h.client.get(f"/api/agents/projects/{h.pid}/attachments", headers=_auth(token))
    assert r.status_code == 200, r.get_data(as_text=True)
    return {card["attachmentId"]: card for card in r.get_json()["attachments"]}


def _resume_said(card: dict) -> str | None:
    """What the plan line of the Dataflow Builder's *card*, as the listing
    gives it, says beside its Resume: the pause's message, when the line holds
    Resume (``AgentBuilderStrip``: a pause stands, no build runs, and the plan
    that landed has a node left to build); else None."""
    session = card.get("builderSession") or {}
    plan = card.get("planProposal") or {}
    states = session.get("nodeStates") or {}
    left = plan.get("status") == "applied" and any(
        states.get(ref, "created") != "approved" for ref in plan.get("appliedRefs") or []
    )
    reason = session.get("pauseReason")
    if not (isinstance(reason, dict) and left and not card.get("buildRunning")):
        return None
    return str(reason.get("message") or "")


#: Dev's dataflow B, cut to two storms: two loaders of one plan, which a pick
#: of one dataset on each loader's card can feed.
TWO_STORMS = {
    "goal": "chart the peak depths of two storms",
    "nodes": [
        {"ref": "load_10", "nodeType": "curio.builtin/data-loading", "title": "10-year storm",
         "intent": "load the 10-year storm's peaks"},
        {"ref": "load_50", "nodeType": "curio.builtin/data-loading", "title": "50-year storm",
         "intent": "load the 50-year storm's peaks"},
        {"ref": "both", "nodeType": "curio.builtin/python-computation", "title": "Both storms",
         "intent": "stack the two storms' peaks"},
    ],
    "edges": [{"from": "load_10", "to": "both"}, {"from": "load_50", "to": "both"}],
}


def _rewrite(h, change) -> None:
    """Change the dataflow as a person's edit does: *change* takes the
    dataflow as the server holds it now."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(h.ukey, h.pid)
    change(spec)
    dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(h.ukey, "edit"))


def _a_build_runs(h, mode: str = "auto") -> None:
    """The plan's Build & validate runs now, or its Step (*mode*), as a tab of
    this start began it: in flight, the pause it resumes from dropped, as its
    start drops it."""
    import time

    from utk_curio.backend.app.agents.application import attachments
    from utk_curio.backend.app.agents.application.solve import node_work

    def _running(spec):
        session = attachments.get_attachment(spec, h.att)["builderSession"]
        session.update({"simulatingSince": time.time(), "simulateBootId": node_work.this_start(),
                        "simulateMode": mode})
        session.pop("pauseReason", None)

    _rewrite(h, _running)


def _two_storms_wait(client, db, user_and_token, monkeypatch, *, stepping: bool = False):
    """Dev's B cut to two storms, with an editor: Bob's Build & validate, or
    his two Steps (*stepping*), left both loaders waiting for their source, a
    pause naming both, and each loader's card offers one dataset of his.
    Returns ``(harness, alice's token, dataset id)``."""
    from utk_curio.backend.app.agents.application.solve import validate
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    dataset_id = _a_dataset(bob, "Peak depths")
    h = _Harness(client, alice, alice_token, monkeypatch, plan=TWO_STORMS,
                 discover_replies=[_catalog_reply((dataset_id, "Peak depths", 97, "the storms' peaks"))],
                 dl_replies=[_reads(dataset_id)])
    access.add_editor(alice, h.pid, "bob")
    h.token = BOB_TOKEN
    for _ in range(2 if stepping else 1):
        h.simulate("step" if stepping else "auto")
    session = _plan_session(h)
    assert {session["nodeStates"]["load_10"], session["nodeStates"]["load_50"]} <= set(validate.SOURCE_WAITS), session
    assert [n.get("ref") for n in (session.get("pauseReason") or {}).get("nodes") or []] == ["load_10", "load_50"]
    return h, alice_token, dataset_id


def _refuse_installs(monkeypatch, why: str = "the store is full") -> None:
    """The Data Catalog refuses to add any dataset to a dataflow."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

    def _refused(self, *args, **kwargs):
        raise DatasetCatalogError(why)

    monkeypatch.setattr(DatasetCatalogService, "install_dataset", _refused)


def _an_editors_pick_waits(client, db, user_and_token, monkeypatch, *, whose: str = "his",
                           name: str = "Library branches", before_the_pick=None):
    """A plan whose loader paused for its source, and Bob's pick of the
    dataset *name*, of his own Data Catalog (*whose* ``his``) or of Alice's,
    the owner (``hers``), which waits for her review. Alice's run made the
    card of her dataset, as on dev; Bob's run made the card of his.
    *before_the_pick* takes the harness just before Bob picks. Returns
    ``(harness, alice's token, bob, dataset id, the pick's answer)``."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    dataset_id = _a_dataset(bob if whose == "his" else alice, name)
    h = _Harness(client, alice, alice_token, monkeypatch,
                 discover_replies=[_catalog_reply((dataset_id, name, 90, "the branches the loader asks for"))],
                 dl_replies=[_reads(dataset_id)])
    access.add_editor(alice, h.pid, "bob")
    if whose == "his":
        h.token = BOB_TOKEN
    done = h.simulate("auto")[-1][1]
    assert (done.get("status"), (done.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), done
    h.token = BOB_TOKEN
    if before_the_pick is not None:
        before_the_pick(h)
    picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": dataset_id}])
    assert picked.status_code == 200, picked.get_data(as_text=True)
    body = picked.get_json()
    assert body["status"] == dr.STATE_AWAITING_INSTALL, body
    return h, alice_token, bob, dataset_id, body


def _an_editors_pick_outside_a_plan(client, db, user_and_token, monkeypatch, *, builder: bool = True):
    """No plan waits for the loader: Bob's Solve this node, in the loader's
    Node Builder chat, asked its Finder, and Bob picks a dataset of his own,
    which waits for Alice's review. Without *builder*, Alice took the Node
    Builder off the loader before he picked. Returns ``(harness, alice's
    token, dataset id, the pick's answer)``."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _solve_this_node

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    dataset_id = _a_dataset(bob, "Library branches")
    h = _Harness(client, alice, alice_token, monkeypatch,
                 discover_replies=[_catalog_reply((dataset_id, "Library branches", 90, "the branches"))],
                 dl_replies=[_reads(dataset_id)])
    access.add_editor(alice, h.pid, "bob")
    h.token = BOB_TOKEN
    assert _solve_this_node(h, h.node_builder_attachment_id()).get("verdict") == "awaiting-source"
    if not builder:
        gone = client.delete(f"/api/agents/projects/{h.pid}/attachments/{h.node_builder_attachment_id()}",
                             headers=_auth(alice_token))
        assert gone.status_code in (200, 204), gone.get_data(as_text=True)
        assert h.node_builder_attachment_id() is None
    picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": dataset_id}])
    assert picked.status_code == 200, picked.get_data(as_text=True)
    body = picked.get_json()
    assert body["status"] == dr.STATE_AWAITING_INSTALL, body
    return h, alice_token, dataset_id, body


def _the_owner_applies(client, h, alice_token) -> list[dict]:
    """Alice applies Bob's request from her Data Catalog's drawer. Returns
    the requests her review held."""
    requests = _requests_of(client, h, alice_token)
    applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{requests[0]['proposalId']}/apply",
                          headers=_auth(alice_token))
    assert applied.status_code == 200, applied.get_data(as_text=True)
    return requests


def _what_the_pick_said(h, body, *chats: str) -> list[str]:
    """What the pick said comes of it: its answer, the record every tab
    shows (``next``) and the Source recorded turn of each of *chats*, the
    loader's Dataset Finder's by default."""
    return [
        (body.get("delegated") or {}).get("reason") or "",
        dr.source_record(h.spec(), h.load).get("next") or "",
        *[h.session_turns(chat)[-1].get("text") or "" for chat in chats or (h.finder_attachment_id(),)],
    ]


# ── 1. After the owner's Apply, the control the pick named is there ──────────


class TestTheOwnersApplyLeavesTheControlThePickNamed:
    """On dev the owner's Apply of an invited editor's pick ended the pause
    of the plan the pick waited on and started nothing: the line read
    "Planned · 4 nodes, 4 to solve" with no Resume, while the pick had told
    the editor to "press Resume in the Dataflow Builder's chat", and nothing
    built the loader in 421 s. Her Apply still starts nothing: it approves
    adding the dataset, and the editor's tab may be closed or open twice. The
    pause stands, saying the source was added, so the Resume the pick named
    is on the line in every tab, and a click builds the loader. Each way a
    loader waits names its own control."""

    @pytest.mark.parametrize("whose", ["his", "hers"])
    def test_after_her_apply_the_pause_stands_saying_the_source_was_added(
        self, client, db, user_and_token, tmp_curio, monkeypatch, whose
    ):
        h, alice_token, _bob, _dataset_id, _body = _an_editors_pick_waits(
            client, db, user_and_token, monkeypatch, whose=whose,
        )
        _the_owner_applies(client, h, alice_token)
        # His tab as the room's notice has it read the listing, hers, and his
        # after a reload: each line holds Resume, saying the source was added.
        for token in (BOB_TOKEN, alice_token, BOB_TOKEN):
            card = _listed(h, token)[h.att]
            assert _resume_said(card) == "the source of Load boundaries was added: press Resume to build it", card
            session = card["builderSession"]
            assert session["nodeStates"]["load"] == "created", session
            assert [(n.get("ref"), n.get("added")) for n in session["pauseReason"]["nodes"]] == [("load", True)]

    def test_resume_builds_the_loader_once_from_the_added_source(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, _bob, dataset_id, _body = _an_editors_pick_waits(client, db, user_and_token, monkeypatch)
        _the_owner_applies(client, h, alice_token)
        assert _resume_said(_listed(h, BOB_TOKEN)[h.att]), "the line holds no Resume after her Apply"
        built = len(h.dl_calls)
        # His Resume: the line's button, a Build & validate.
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert len(h.dl_calls) == built + 1, h.dl_calls[built:]
        assert f'curio_load_data("{dataset_id}")' in h.node_content(h.load)
        assert _resume_said(_listed(h, BOB_TOKEN)[h.att]) is None

    def test_her_apply_starts_no_run(self, client, db, user_and_token, tmp_curio, monkeypatch):
        """Nothing runs that nobody clicked: no Build & validate, no row's
        Solve, no Solve this node, no model call, in any tab's name."""
        h, alice_token, _bob, _dataset_id, _body = _an_editors_pick_waits(client, db, user_and_token, monkeypatch)
        calls, code = len(h.model_calls), h.node_content(h.load)
        _the_owner_applies(client, h, alice_token)
        for token in (BOB_TOKEN, alice_token):
            for card in _listed(h, token).values():
                assert not card.get("buildRunning") and not card.get("validating") and not card.get("liveJob"), card
        session = _plan_session(h)
        assert not {"simulatingSince", "validatingSince"} & set(session), session
        assert (len(h.model_calls), h.node_content(h.load)) == (calls, code)

    def test_a_plan_pause_names_resume_which_stays_after_her_apply(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The pick names the plan's Resume in its answer, in the record every
        tab shows and in both chats' Source recorded turns, and it is on the
        line once she added the dataset; and Build & validate plan for a line
        that holds no Resume once no pause stands (while another loader still
        needs a pick, it names the row's Solve:
        ``test_a_pick_while_another_loader_waits_for_a_pick_names_the_rows_solve_the_line_names``).
        A dataset's name keeps its own case in it (step 6)."""
        h, alice_token, _bob, _dataset_id, body = _an_editors_pick_waits(
            client, db, user_and_token, monkeypatch, name=LOWER_NAME,
        )
        said = _what_the_pick_said(h, body, h.finder_attachment_id(), h.att)
        for text in said:
            assert RESUME_OR_BUILD_ONCE_ADDED in text, text
        _the_owner_applies(client, h, alice_token)
        assert "press Resume" in (_resume_said(_listed(h, BOB_TOKEN)[h.att]) or ""), "no Resume after her Apply"
        for text in said:
            assert "Alice" in text and LOWER_NAME in text, text
            assert LOWER_NAME[0].upper() + LOWER_NAME[1:] not in text, text

    def test_a_rows_solve_wait_names_the_rows_solve_which_stays_after_her_apply(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """His plan row's Solve left the loader waiting, with no pause: the
        pick names that row's Solve, and once she added the dataset the row is
        placed again, which keeps its Solve, and the row's Solve builds it."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_reply((dataset_id, "Library branches", 90, "the branches"))],
                     dl_replies=[_reads(dataset_id)])
        access.add_editor(alice, h.pid, "bob")
        h.token = BOB_TOKEN
        assert h.validate("load")[-1][1].get("verdict") == "awaiting-source"
        picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        for text in _what_the_pick_said(h, picked.get_json()):
            assert ROW_SOLVE_ONCE_ADDED in text, text
        _the_owner_applies(client, h, alice_token)
        session = _listed(h, BOB_TOKEN)[h.att]["builderSession"]
        assert session["nodeStates"]["load"] == "created" and "pauseReason" not in session, session
        built = len(h.dl_calls)
        assert h.validate("load")[-1][1].get("verdict") == "pass"
        assert len(h.dl_calls) == built + 1
        assert f'curio_load_data("{dataset_id}")' in h.node_content(h.load)

    def test_outside_a_plan_the_wait_names_solve_this_node_in_the_loaders_node_builder_chat(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """No plan waits for the loader: Solve this node asked its Finder. On
        main the pick said "Solve the node once it is added", which names no
        control. It names Solve this node, in the loader's Node Builder chat,
        which holds it once she added the dataset, and which builds it."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _solve_this_node

        h, alice_token, dataset_id, body = _an_editors_pick_outside_a_plan(client, db, user_and_token, monkeypatch)
        for text in _what_the_pick_said(h, body):
            assert SOLVE_THIS_NODE_ONCE_ADDED in text, text
        _the_owner_applies(client, h, alice_token)
        builder = _listed(h, BOB_TOKEN)[h.node_builder_attachment_id()]
        assert (builder["target"], builder["solvesNodes"]) == ({"kind": "node", "targetId": h.load}, True), builder
        built = len(h.dl_calls)
        assert _solve_this_node(h, builder["attachmentId"]).get("verdict") == "pass"
        assert len(h.dl_calls) == built + 1
        assert f'curio_load_data("{dataset_id}")' in h.node_content(h.load)

    def test_outside_a_plan_with_no_builder_the_wait_names_the_builder_to_attach(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's Node Builder was taken off before he picked: the pick
        names no chat that is not there, and says to attach one first."""
        h, _alice_token, _dataset_id, body = _an_editors_pick_outside_a_plan(
            client, db, user_and_token, monkeypatch, builder=False,
        )
        for text in _what_the_pick_said(h, body):
            assert "once it is added, attach a Node Builder to the loader and press Solve this node in its chat" in text, text
            assert "Node Builder chat" not in text, text

    @pytest.mark.parametrize("stepping", [False, True])
    def test_one_apply_of_his_picks_on_two_loaders_keeps_one_pause_whose_resume_builds_both(
        self, client, db, user_and_token, tmp_curio, monkeypatch, stepping
    ):
        """Dev's B with an editor: his Build & validate, or his Steps, paused
        on both loaders, and he picks one dataset on both cards, one request.
        His first pick, made while the other loader still waits for its pick,
        names its row's Solve, as the plan's line does then; his second, with
        no pick left waiting, names Resume. Her one Apply leaves one pause
        naming both, and one Resume builds both, once each."""
        h, alice_token, dataset_id = _two_storms_wait(client, db, user_and_token, monkeypatch, stepping=stepping)
        for loader, then in zip(h.loaders, (ROW_SOLVE_ONCE_ADDED, RESUME_OR_BUILD_ONCE_ADDED)):
            picked = _select(h, h.finder_attachment_id(loader), [{"lane": "catalog", "key": dataset_id}])
            assert picked.status_code == 200, picked.get_data(as_text=True)
            assert then in (picked.get_json().get("delegated") or {}).get("reason", ""), picked.get_json()
        assert len(_the_owner_applies(client, h, alice_token)) == 1
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att])
        assert said == "the sources of 10-year storm and 50-year storm were added: press Resume to build them", said
        built = len(h.dl_calls)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        assert len(h.dl_calls) == built + 2, h.dl_calls[built:]
        assert all(f'curio_load_data("{dataset_id}")' in h.node_content(loader) for loader in h.loaders)

    def test_a_pick_while_another_loader_waits_for_a_pick_names_the_rows_solve_the_line_names(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The leaner chat's dev check (check 7, case D): Bob picks a dataset
        for one loader while the other still waits for its pick. After her
        Apply the plan's line holds no Resume and says the added loader's
        row's Solve builds it, so his pick names that Solve, in its answer, on
        the record and in both chats' Source recorded turns. It said "press
        Resume in the Dataflow Builder's chat, or Build & validate plan when
        the plan's line holds no Resume"."""
        h, alice_token, dataset_id = _two_storms_wait(client, db, user_and_token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(h.load), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        for text in _what_the_pick_said(h, picked.get_json(), h.finder_attachment_id(h.load), h.att):
            assert ROW_SOLVE_ONCE_ADDED in text, text
            assert "Resume" not in text, text
        _the_owner_applies(client, h, alice_token)
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att]) or ""
        assert said.startswith("the source of 10-year storm was added: its row's Solve builds it now;"), said

    def test_a_rows_solve_of_an_added_loader_takes_it_off_the_pause(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """After her Apply, Bob builds the loader with its row's Solve, not
        Resume. The pause went on saying "press Resume to build it" of a
        loader already built: a row's Solve moved its row and left the pause
        as it was. It names the loader no more, and ends, as it names no
        other; the next Build & validate approves the loader and builds it no
        more."""
        h, alice_token, _bob, dataset_id, _body = _an_editors_pick_waits(client, db, user_and_token, monkeypatch)
        _the_owner_applies(client, h, alice_token)
        assert _resume_said(_listed(h, BOB_TOKEN)[h.att]), "the premise: her Apply kept the pause"
        assert h.validate("load")[-1][1].get("verdict") == "pass"
        session = _listed(h, BOB_TOKEN)[h.att]["builderSession"]
        assert session["nodeStates"]["load"] == "validated", session
        assert "pauseReason" not in session, session
        built = len(h.dl_calls)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert f'curio_load_data("{dataset_id}")' in h.node_content(h.load)

    @pytest.mark.parametrize("builds_it", ["row-solve", "resume"])
    def test_a_pause_kept_for_an_added_loader_beside_one_that_needs_a_pick_names_no_resume(
        self, client, db, user_and_token, tmp_curio, monkeypatch, builds_it
    ):
        """He picks on the 10-year loader's card alone. After her Apply the
        pause names the 10-year loader as added and the 50-year one as needing
        a pick. A line that holds no Resume while a pick waits shows none, so
        the words name what every line holds: the added loader's row's Solve,
        and the pick, which goes on with the plan by itself, as a direct pick
        does. This line draws Resume while the pause stands: Resume builds the
        first and pauses on the second again. On main the pause named the
        50-year loader alone."""
        h, alice_token, dataset_id = _two_storms_wait(client, db, user_and_token, monkeypatch)
        first, second = h.loaders
        picked = _select(h, h.finder_attachment_id(first), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        _the_owner_applies(client, h, alice_token)
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att]) or ""
        assert said == ("the source of 10-year storm was added: its row's Solve builds it now; "
                        "50-year storm needs a source: pick one on its card in this chat, and the plan goes on "
                        "with both"), said
        if builds_it == "resume":
            done = h.simulate("auto")[-1][1]
            assert (done.get("status"), [n.get("ref") for n in (done.get("reason") or {}).get("nodes") or []]) == (
                "paused", ["load_50"]), done
            assert f'curio_load_data("{dataset_id}")' in h.node_content(first)
            assert "curio_load_data" not in h.node_content(second)
        else:
            # Its row's Solve builds the added loader, and the pause names the other alone.
            assert h.validate("load_10")[-1][1].get("verdict") == "pass"
            said = _resume_said(_listed(h, BOB_TOKEN)[h.att]) or ""
            assert said == "50-year storm needs a source: pick one on its card in this chat", said
            # The pick of the other's source goes on with the plan, as a direct pick does.
            picked = _select(h, h.finder_attachment_id(second), [{"lane": "catalog", "key": dataset_id}])
            assert picked.status_code == 200, picked.get_data(as_text=True)
            assert (picked.get_json().get("delegated") or {}).get("continueWith") == "build", picked.get_json()
            assert h.simulate("auto")[-1][1].get("status") == "completed"
            assert all(f'curio_load_data("{dataset_id}")' in h.node_content(loader) for loader in h.loaders)

    def test_a_pick_waiting_in_the_plans_ledger_outside_the_pause_names_no_resume(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The 50-year loader's Finder chat was cleared, which took it off the
        pause, and its row's Solve asked its Finder again: its pick waits in
        the plan's ledger, not in the pause. Once her Apply added the 10-year
        loader's source, the pause named that loader alone and said "press
        Resume to build it", while a line that holds no Resume while any pick
        waits shows none. The words follow the ledger, as such a line does."""
        h, alice_token, dataset_id = _two_storms_wait(client, db, user_and_token, monkeypatch)
        first, second = h.loaders
        picked = _select(h, h.finder_attachment_id(first), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        cleared = client.delete(f"/api/agents/projects/{h.pid}/attachments/{h.finder_attachment_id(second)}/session",
                                headers=_auth(alice_token))
        assert cleared.status_code == 200, cleared.get_data(as_text=True)
        assert h.validate("load_50")[-1][1].get("verdict") == "awaiting-source"
        _the_owner_applies(client, h, alice_token)
        session = _plan_session(h)
        assert session["nodeStates"]["load_50"] == "awaiting-source", session
        assert [(n.get("ref"), n.get("added")) for n in session["pauseReason"]["nodes"]] == [("load_10", True)]
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att]) or ""
        assert said == "the source of 10-year storm was added: its row's Solve builds it now", said

    @pytest.mark.parametrize("mode, start", [("auto", "Build & validate plan"), ("step", "Step")])
    def test_a_pick_made_while_a_build_runs_says_what_comes_once_it_is_added(
        self, client, db, user_and_token, tmp_curio, monkeypatch, mode, start
    ):
        """Bob picked while a Build & validate, or a Step, ran on the plan.
        That run may pause on the loader, which waits for her review, or be
        stopped, which keeps no pause: so the pick names Resume, and for a
        line that holds no Resume the start that goes on, a Step after a Step
        as a direct pick goes on, and never that run, "running now", which
        has long ended by the time she adds the dataset. Here it was stopped,
        and that start builds the loader."""
        h, alice_token, _bob, dataset_id, body = _an_editors_pick_waits(
            client, db, user_and_token, monkeypatch, before_the_pick=lambda h: _a_build_runs(h, mode=mode),
        )
        reason = (body.get("delegated") or {}).get("reason") or ""
        assert RESUME_OR_START_ONCE_ADDED.format(start=start) in reason and "running now" not in reason, reason
        stopped = client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/simulate/cancel",
                              headers=_auth(BOB_TOKEN))
        assert stopped.status_code == 200, stopped.get_data(as_text=True)
        _the_owner_applies(client, h, alice_token)
        assert _resume_said(_listed(h, BOB_TOKEN)[h.att]) is None
        done = h.simulate(mode)[-1][1]
        assert done.get("status") == {"auto": "completed", "step": "stepped"}[mode], done
        assert f'curio_load_data("{dataset_id}")' in h.node_content(h.load)


class TestAnEditorsPickOfADatasetHeImportedWaitsForTheOwner:
    """An invited editor's pick changes no account but his own, so a pick of
    a dataset the dataflow does not hold waits for the owner's review. A
    dataset he imported after the card was offered was the one exception:
    his pick asked the owner to add it, and the pick said it was resolved."""

    def test_his_pick_of_a_dataset_he_imported_asks_her_and_waits(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        offered = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_reply((offered, "Library branches", 90, "the branches"))],
                     dl_replies=[_reads(offered)])
        access.add_editor(alice, h.pid, "bob")
        done = h.simulate("auto")[-1][1]
        assert (done.get("status"), (done.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), done
        imported = _a_dataset(bob, "Library branches as he imported them")
        h.token = BOB_TOKEN
        picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": imported}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        body = picked.get_json()
        assert [pick.get("imported") for pick in body["picks"]] == [True], body
        assert [request["datasetId"] for request in _requests_of(client, h, alice_token)] == [imported]
        assert body["status"] == dr.STATE_AWAITING_INSTALL, body
        assert (body.get("delegated") or {}).get("status") == "owner-review", body


# ── 2. A free-text field over its limit is cut on a word, not the card ────────


class TestAFieldOverItsLimitIsCutNotTheCard:
    """On dev, the 100-year loader's Finder offered the right dataset at fit
    97 with a 179-character reason. The limit is 160, the parser refused the
    row, and one refused row voided the whole card, so the loader got no card.
    A free-text field over its limit is cut on a word now, and the row stays;
    a name, an id, a link or a score that breaks the contract still voids it."""

    def test_a_reason_and_a_coverage_over_their_limit_are_cut_on_a_word_and_every_row_kept(self):
        long_row = {"name": "Storm peaks", "sourceType": "catalog", "datasetId": "imported.peaks",
                    "fit": {"score": 97, "rationale": LONG_REASON}}
        short_row = {"name": "Storm gauges", "sourceType": "catalog", "datasetId": "imported.gauges",
                     "fit": {"score": 70, "rationale": "the gauges"}}
        portal_row = {"name": "Storm depths", "sourceType": "portal", "url": "https://data.example.org/depths.csv",
                      "coverage": LONG_COVERAGE}
        parsed = content._parse_dataset_candidates({"lanes": {"catalog": [long_row, short_row],
                                                              "external": [portal_row]}})
        assert parsed is not None, "one field over its limit voided the card"
        [peaks, gauges] = parsed["lanes"]["catalog"]
        [depths] = parsed["lanes"]["external"]
        assert gauges["fit"] == {"score": 70, "rationale": "the gauges"}, gauges
        assert peaks["fit"]["score"] == 97, peaks
        for cut, whole in ((peaks["fit"]["rationale"], LONG_REASON), (depths["coverage"], LONG_COVERAGE)):
            assert len(cut) <= content._CANDIDATE_TEXT_MAX_CHARS and cut.endswith("…"), cut
            body = cut[:-1]
            assert whole.startswith(body) and not whole[len(body)].isalnum(), f"{cut!r} halves a word"

    def test_a_field_whose_first_word_alone_passes_its_limit_is_left_empty_never_cut(self):
        """One word longer than the bound, such as a long link, cannot be cut
        on a word: the field is left out of the row (a reason, empty), and the
        row stays, with no word cut in the middle."""
        token = "https://data.example.org/" + "peaks" * 40
        row = {"name": "Storm peaks", "sourceType": "catalog", "datasetId": "imported.peaks",
               "coverage": token, "fit": {"score": 97, "rationale": token}}
        parsed = content._parse_dataset_candidates({"lanes": {"catalog": [row], "external": []}})
        assert parsed is not None, "one word over its limit voided the card"
        [kept] = parsed["lanes"]["catalog"]
        assert kept["fit"] == {"score": 97, "rationale": ""}, kept
        assert "coverage" not in kept, kept

    def test_a_cut_never_ends_on_a_bracket_it_opened_or_on_a_stop(self):
        """A cut on a word could end "(Chicago…", with its bracket open, or
        "storms.…", a stop before the ellipsis."""
        bracket = content._fitted_text("Branch locations of the city (Chicago Public Library) and their hours", 40)
        assert bracket == "Branch locations of the city…", bracket
        stop = content._fitted_text("Peak depths of the simulated storms. One row per storm and period", 40)
        assert stop == "Peak depths of the simulated storms…", stop

    def test_a_bracket_left_open_early_loses_its_mark_not_the_words_after_it(self):
        """Cut back to before a bracket opened early, "Libraries (all 81
        branches…" read "Libraries…", a field that opens with one read "",
        and a bracket that opened another, closed, stayed open."""
        early = content._fitted_text(
            "Libraries (all 81 branches, with their hours and services, refreshed weekly by the city", 60,
        )
        assert early == "Libraries all 81 branches, with their hours and services…", early
        first = content._fitted_text("(all 81 branches of the city's public libraries, with their hours and services", 40)
        assert first == "all 81 branches of the city's public…", first
        nested = content._fitted_text("Branches (by ward (north side) and their hours, refreshed weekly by the city", 40)
        assert nested == "Branches by ward (north side) and…", nested

    def test_a_chats_own_block_with_a_reason_over_its_limit_is_a_card(self):
        reply = ("I found it.\n\n```curio.v1\n"
                 + _catalog_reply(("imported.peaks", "Storm peaks", 97, LONG_REASON)) + "\n```")
        _visible, parts = content.extract_content(reply)
        assert [part.get("type") for part in parts] == ["datasetCandidates"], parts

    def test_a_loaders_card_with_a_reason_over_its_limit_is_offered_and_waits_for_its_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Example table: peak depths of simulated storms")
        h = _Harness(client, user, token, monkeypatch,
                     discover_replies=[_catalog_reply((dataset_id, "Peak depths", 97, LONG_REASON))],
                     dl_replies=[_reads(dataset_id)])
        done = h.simulate("auto")[-1][1]
        cards = [part for turn in h.session_turns(h.finder_attachment_id())
                 for part in turn.get("content") or [] if part.get("type") == "datasetCandidates"]
        assert cards, "the Finder's card was voided"
        [row] = cards[-1]["lanes"]["catalog"]
        assert row["datasetId"] == dataset_id and row["fit"]["score"] == 97, row
        assert (done.get("status"), (done.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), done
        assert h.node_content(h.load) == ""


# ── 3. A loader with its own Finder is built only from a dataset tied to it ───


class TestALoaderIsBuiltOnlyFromADatasetTiedToIt:
    """On dev the 100-year loader's Finder was asked first, as #1642 asks it:
    the dataflow held no dataset, and the Data Catalog's listing holds every
    dataset Curio ships, which says nothing of the loader. Its card was voided
    (step 2), so its rounds went on, as for a Finder that found nothing, and
    its Node Builder, handed the account's listing, wrote
    ``curio_load_data("data.curio.example-peak-depths")``, which the round's
    check grounded on that listing: the build approved a loader of a dataset
    nobody picked and the dataflow did not hold. #1652 meant such a loader to
    keep its own rounds and their failure. A loader with its own Dataset
    Finder is built only from a dataset tied to it, as #1642's first attempt
    is: the dataflow's, one its goal names, one picked for it, its widget's or
    its code's."""

    @pytest.mark.parametrize("tie", ["nothing", "the-task-names-another"])
    @pytest.mark.parametrize("entry", ["row-solve", "solve"])
    @pytest.mark.parametrize("finder_said", ["nothing", "under-the-floor"])
    def test_a_loader_whose_finder_left_no_card_is_not_built_from_a_dataset_nobody_picked(
        self, client, user_and_token, tmp_curio, monkeypatch, finder_said, entry, tie
    ):
        """With another dataset tied to the loader, here by the dataflow's
        task, its rounds run, and its Node Builder is handed that dataset and
        not the one nothing ties to it. With nothing tied no round could pass,
        so none runs, and the loader waits for another search (step 5.9): on
        main its rounds ran then too."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _a_task_naming

        user, token = user_and_token
        dataset_id = _a_dataset(user, "Storm peaks")
        prepare = tied = None
        if tie != "nothing":
            tied = _a_dataset(user, "Ward offices")
            prepare = _a_task_naming("Ward offices")
        reply = (json.dumps({"datasetCandidates": {"lanes": {"catalog": []}}}) if finder_said == "nothing"
                 else _catalog_reply((dataset_id, "Storm peaks", 25, "a neighbour of the data, not the data")))
        h = _Harness(client, user, token, monkeypatch, discover_replies=[reply], dl_replies=[_reads(dataset_id)],
                     prepare=prepare)
        if entry == "solve":
            outcome = h.solve()["results"][h.load]
            built = outcome.get("status") == "solved"
            waits = outcome.get("status") == "pending"
        else:
            outcome = h.validate("load")[-1][1]
            built = outcome.get("verdict") == "pass"
            waits = outcome.get("verdict") == "awaiting-source"
        if tied is None:
            assert h.dl_calls == [], "a round ran for a loader nothing is tied to"
            assert waits and len(h.discover_calls) == 1, (len(h.discover_calls), outcome)
        else:
            assert h.dl_calls, "the loader's rounds never ran"
            assert dataset_id not in h.dl_calls[0], "its Node Builder was handed a dataset nothing ties to the loader"
            assert tied in h.dl_calls[0], "its Node Builder was not handed the dataset tied to the loader"
        assert not built, outcome
        assert h.node_content(h.load) == ""
        assert dataset_id not in _held_by_the_dataflow(h)


# ── 4. The owner's request card names the loader ─────────────────────────────


class TestTheRequestNamesTheLoader:
    """On dev the owner's card read "Add dataset · x8fc-8rcq.geojson" and
    named no loader: the request carried only the node's id, though #1652
    said it names the loader."""

    @pytest.mark.parametrize("whose", ["his", "hers"])
    def test_an_editors_pick_asks_for_the_dataset_naming_the_loader(
        self, client, db, user_and_token, tmp_curio, monkeypatch, whose
    ):
        h, alice_token, _bob, dataset_id, _body = _an_editors_pick_waits(
            client, db, user_and_token, monkeypatch, whose=whose,
        )
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (dataset_id, [h.load]), request
        assert request.get("nodeNames") == {h.load: "Load boundaries"}, request


# ── 5. A pick's download keeps the portal's title and joins the dataflow ─────


def _a_libraries_card(client, user, token, monkeypatch) -> _Harness:
    """A loader whose Finder offers Chicago's library branches by their
    portal's coordinate, under a name of its own, not the portal's title."""
    reply = json.dumps({"datasetCandidates": {"lanes": {"catalog": [], "external": [{
        "name": "Chicago library branches", "sourceType": "discovery", "sourceId": CHICAGO,
        "resourceId": LIBRARIES, "format": "geojson", "fit": {"score": 96, "rationale": "the branches"},
    }]}}})
    h = _Harness(client, user, token, monkeypatch, discover_replies=[reply])
    h.validate("load")
    return h


class TestAPicksDownloadIsNamedAndJoinsTheDataflow:
    """On dev the pick of the portal's library branches downloaded them as
    ``imported.xefd08dde184e``, titled ``x8fc-8rcq.geojson`` in the Data
    Catalog where the portal calls them "Libraries - Locations, Contact
    Information, and Usual Hours of Operation", and left the dataflow without
    them, where a pick of a Data Catalog row adds it."""

    def test_the_download_keeps_the_portals_title_and_joins_the_dataflow(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        _the_portals(monkeypatch)
        landed = _a_dataset(user, "x8fc-8rcq.geojson")
        asked: list[dict] = []

        def _start(self, dir_name, resource_id, **kwargs):
            asked.append({"source": dir_name, "resource": resource_id, **kwargs})
            return {"jobId": "job-1", "status": "queued"}

        monkeypatch.setattr(DiscoveryService, "start_acquire", _start)
        monkeypatch.setattr(DiscoveryService, "get_job",
                            lambda self, job_id: {"status": "completed", "datasetId": landed})
        h = _a_libraries_card(client, user, token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert [(a["source"], a["resource"]) for a in asked] == [(CHICAGO, LIBRARIES)], asked
        assert asked[0].get("title") == LIBRARIES_NAME, asked
        assert landed in _held_by_the_dataflow(h), _held_by_the_dataflow(h)
        assert [p.get("installed") for p in picked.get_json()["picks"]] == [True], picked.get_json()

    def test_a_download_that_lands_after_the_pick_joins_the_dataflow(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.datasets.repositories import user_store

        user, token = user_and_token
        _the_portals(monkeypatch)
        _downloads(monkeypatch)
        h = _a_libraries_card(client, user, token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert (picked.get_json().get("delegated") or {}).get("status") == "acquiring", picked.get_json()
        landed = _a_dataset(user, LIBRARIES_NAME)
        monkeypatch.setattr(user_store.UserDatasetRepository, "discovery_resource_index",
                            lambda self: {(CHICAGO, LIBRARIES): landed})
        with monkeypatch.context() as patched:
            patched.setattr(spec_reads, "_acting_user", lambda: user)
            acquire._settle_discovery_acquisitions(h.ukey, h.pid)
        assert dr.source_record(h.spec(), h.load)["status"] == dr.STATE_RESOLVED
        assert landed in _held_by_the_dataflow(h), _held_by_the_dataflow(h)

    def test_a_download_that_lands_as_a_dataset_held_from_another_resource_joins_it(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The same bytes are one dataset, so a download can land as one the
        account holds from another resource, as a layer of ArcGIS Hub under
        its id from before. The pick was looked for by its own resource
        alone, and its loader read "Downloading its source" at every Solve."""
        user, token = user_and_token
        _the_portals(monkeypatch)
        _downloads(monkeypatch)
        h = _a_libraries_card(client, user, token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert (picked.get_json().get("delegated") or {}).get("status") == "acquiring", picked.get_json()
        held = _a_dataset(user, LIBRARIES_NAME)
        _settle_as(h, user, monkeypatch)
        assert dr.source_record(h.spec(), h.load)["status"] == dr.STATE_AWAITING_INSTALL, "it still runs"
        monkeypatch.setattr(DiscoveryService, "get_job",
                            lambda self, job_id: {"status": "completed", "datasetId": held, "alreadyPresent": True})
        _settle_as(h, user, monkeypatch)
        record = dr.source_record(h.spec(), h.load)
        assert (record["status"], [pick.get("datasetId") for pick in record["picks"]]) == (dr.STATE_RESOLVED, [held]), record
        assert held in _held_by_the_dataflow(h), _held_by_the_dataflow(h)

    def test_a_download_that_landed_but_could_not_join_the_dataflow_says_so(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        _the_portals(monkeypatch)
        landed = _a_dataset(user, LIBRARIES_NAME)
        monkeypatch.setattr(DiscoveryService, "start_acquire",
                            lambda self, dir_name, resource_id, **kwargs: {"jobId": "job-1", "status": "queued"})
        monkeypatch.setattr(DiscoveryService, "get_job",
                            lambda self, job_id: {"status": "completed", "datasetId": landed})
        h = _a_libraries_card(client, user, token, monkeypatch)
        _refuse_installs(monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert landed not in _held_by_the_dataflow(h)
        said = [dr.source_record(h.spec(), h.load).get("next") or "",
                *[h.session_turns(chat)[-1].get("text") or "" for chat in (h.finder_attachment_id(), h.att)]]
        for text in said:
            assert "could not be added to the dataflow" in text and "the store is full" in text, text

    def test_a_download_that_lands_later_but_cannot_join_the_dataflow_says_so(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.datasets.repositories import user_store

        user, token = user_and_token
        _the_portals(monkeypatch)
        _downloads(monkeypatch)
        h = _a_libraries_card(client, user, token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert (picked.get_json().get("delegated") or {}).get("status") == "acquiring", picked.get_json()
        landed = _a_dataset(user, LIBRARIES_NAME)
        monkeypatch.setattr(user_store.UserDatasetRepository, "discovery_resource_index",
                            lambda self: {(CHICAGO, LIBRARIES): landed})
        _refuse_installs(monkeypatch)
        with monkeypatch.context() as patched:
            patched.setattr(spec_reads, "_acting_user", lambda: user)
            acquire._settle_discovery_acquisitions(h.ukey, h.pid)
        assert landed not in _held_by_the_dataflow(h)
        said = dr.source_record(h.spec(), h.load).get("next") or ""
        assert "could not be added to the dataflow" in said and "the store is full" in said, said

    def test_a_download_that_lands_later_and_cannot_join_says_so_in_the_chats_of_its_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """DISCOVERY-CATALOG.md says the chat says so: a pick's chats say
        what comes of it in a turn, and the record's ``next`` alone, which
        main's Recorded card does not draw, reached no chat."""
        from utk_curio.backend.app.datasets.repositories import user_store

        user, token = user_and_token
        _the_portals(monkeypatch)
        _downloads(monkeypatch)
        h = _a_libraries_card(client, user, token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        landed = _a_dataset(user, LIBRARIES_NAME)
        monkeypatch.setattr(user_store.UserDatasetRepository, "discovery_resource_index",
                            lambda self: {(CHICAGO, LIBRARIES): landed})
        _refuse_installs(monkeypatch)
        with monkeypatch.context() as patched:
            patched.setattr(spec_reads, "_acting_user", lambda: user)
            acquire._settle_discovery_acquisitions(h.ukey, h.pid)
        for chat in (h.finder_attachment_id(), h.att):
            said = h.session_turns(chat)[-1].get("text") or ""
            assert "could not be added to the dataflow" in said and "the store is full" in said, (chat, said)

    def test_two_settles_at_once_say_a_late_add_failure_once(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Two settles at once, as two tabs' Solves starting together: each
        read the landed download before the spec lock, and each said in the
        chats that it could not join, so every chat said it twice. The settle
        that lands the download, decided under the lock, says it."""
        user, token = user_and_token
        h = _a_download_that_cannot_join(client, user, token, monkeypatch)
        add = acquire._add_to_the_dataflow
        others: list = []

        def _add_while_another_settles(*args, **kwargs):
            # The other settle runs to its end between this one's read and its lock.
            if not others:
                others.append(True)
                acquire._settle_discovery_acquisitions(h.ukey, h.pid)
            return add(*args, **kwargs)

        monkeypatch.setattr(acquire, "_add_to_the_dataflow", _add_while_another_settles)
        _settle_as(h, user, monkeypatch)
        assert others, "the other settle never ran"
        for chat in (h.finder_attachment_id(), h.att):
            said = [turn.get("text") for turn in h.session_turns(chat)
                    if "could not be added to the dataflow" in (turn.get("text") or "")]
            assert len(said) == 1, (chat, said)

    def test_a_late_add_failure_is_said_by_the_pick_of_that_download_alone(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Another loader's pick of the dataset the download landed as is not
        that download's: it said what came of it, and keeps it. Each pick of
        the dataset's id was told, and its record and its chats said a
        download of its own could not join."""
        user, token = user_and_token
        landed = _a_dataset(user, LIBRARIES_NAME)
        h = _a_download_that_cannot_join(
            client, user, token, monkeypatch, plan=TWO_BRANCH_LOADERS, landed=landed,
            other=_catalog_reply((landed, LIBRARIES_NAME, 90, "the branches and their hours")),
        )
        hours = h.loaders[1]
        picked = _select(h, h.finder_attachment_id(hours), [{"lane": "catalog", "key": landed}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        its_own = dr.source_record(h.spec(), hours).get("next") or ""
        assert its_own.startswith("The picked dataset"), its_own
        _settle_as(h, user, monkeypatch)
        assert (dr.source_record(h.spec(), h.load).get("next") or "").startswith("The downloaded dataset")
        assert dr.source_record(h.spec(), hours).get("next") == its_own
        said = [turn.get("text") or "" for turn in h.session_turns(h.finder_attachment_id(hours))]
        assert not any(text.startswith("The downloaded dataset") for text in said), said

    def test_two_downloads_that_land_in_one_settle_are_each_added_and_each_failure_said_once(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Two loaders' picks download two datasets of the portal, and both
        land before one settle, whose add the Data Catalog refuses for the
        first. The add stopped at that refusal: the second never joined the
        dataflow, and nothing said so or tried it again, as only a pick still
        downloading is settled. Each is added on its own now: the second
        joins, and the first's failure is said once, in its own pick's chats."""
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
        from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
        from utk_curio.backend.app.datasets.repositories import user_store
        from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

        user, token = user_and_token
        _the_portals(monkeypatch)
        _downloads(monkeypatch)

        def _describe(self, dir_name, resource_id):
            if (dir_name, resource_id) not in ((CHICAGO, LIBRARIES), (CHICAGO, HOURS)):
                raise DiscoveryError(f"{resource_id} is not on {dir_name}")
            return {"resourceId": resource_id, "name": f"Libraries {resource_id}", "formats": ["csv", "geojson"]}

        monkeypatch.setattr(DiscoveryService, "describe_resource", _describe)
        replies = [json.dumps({"datasetCandidates": {"lanes": {"catalog": [], "external": [{
            "name": f"Chicago {resource}", "sourceType": "discovery", "sourceId": CHICAGO, "resourceId": resource,
            "format": "geojson", "fit": {"score": 96, "rationale": "the branches"},
        }]}}}) for resource in (LIBRARIES, HOURS)]
        h = _Harness(client, user, token, monkeypatch, plan=TWO_BRANCH_LOADERS, discover_replies=replies)
        h.simulate("auto")
        for loader, resource in zip(h.loaders, (LIBRARIES, HOURS)):
            picked = _select(h, h.finder_attachment_id(loader), [{"lane": "external", "key": f"{CHICAGO}/{resource}"}])
            assert picked.status_code == 200, picked.get_data(as_text=True)
            assert (picked.get_json().get("delegated") or {}).get("status") == "acquiring", picked.get_json()
        landed = {LIBRARIES: _a_dataset(user, "Library branches"), HOURS: _a_dataset(user, "Branch hours")}
        held = {(CHICAGO, resource): dataset_id for resource, dataset_id in landed.items()}
        monkeypatch.setattr(user_store.UserDatasetRepository, "discovery_resource_index", lambda self: dict(held))
        first, second = (row["datasetId"] for row in acquire._landed_downloads(h.spec(), held))
        install = DatasetCatalogService.install_dataset

        def _the_first_refused(self, project_id, dataset_id, *args, **kwargs):
            if dataset_id == first:
                raise DatasetCatalogError("the store is full")
            return install(self, project_id, dataset_id, *args, **kwargs)

        monkeypatch.setattr(DatasetCatalogService, "install_dataset", _the_first_refused)
        _settle_as(h, user, monkeypatch)
        assert (first in _held_by_the_dataflow(h), second in _held_by_the_dataflow(h)) == (False, True)
        loader_of = {landed[LIBRARIES]: h.loaders[0], landed[HOURS]: h.loaders[1]}
        joined = dr.source_record(h.spec(), loader_of[second])
        assert [pick.get("installed") for pick in joined["picks"]] == [True], joined

        def _failures(loader):
            return [turn.get("text") for turn in h.session_turns(h.finder_attachment_id(loader))
                    if "could not be added to the dataflow" in (turn.get("text") or "")]

        assert (len(_failures(loader_of[first])), len(_failures(loader_of[second]))) == (1, 0)


def _a_download_that_cannot_join(client, user, token, monkeypatch, *, plan=None, landed=None, other=None):
    """A loader whose pick of Chicago's library branches downloads them, and
    the download outlasts the pick's wait; then it lands, as *landed* (a new
    dataset of *user*'s by default), and the Data Catalog refuses to add any
    dataset to the dataflow. With *plan*, its second loader's Finder answers
    *other*. Returns the harness, its plan paused with nothing built."""
    from utk_curio.backend.app.datasets.repositories import user_store

    _the_portals(monkeypatch)
    _downloads(monkeypatch)
    reply = json.dumps({"datasetCandidates": {"lanes": {"catalog": [], "external": [{
        "name": "Chicago library branches", "sourceType": "discovery", "sourceId": CHICAGO,
        "resourceId": LIBRARIES, "format": "geojson", "fit": {"score": 96, "rationale": "the branches"},
    }]}}})
    h = _Harness(client, user, token, monkeypatch, plan=plan, discover_replies=[reply, *([other] if other else [])])
    h.simulate("auto")
    picked = _select(h, h.finder_attachment_id(), [{"lane": "external", "key": f"{CHICAGO}/{LIBRARIES}"}])
    assert picked.status_code == 200, picked.get_data(as_text=True)
    assert (picked.get_json().get("delegated") or {}).get("status") == "acquiring", picked.get_json()
    landed = landed or _a_dataset(user, LIBRARIES_NAME)
    monkeypatch.setattr(user_store.UserDatasetRepository, "discovery_resource_index",
                        lambda self: {(CHICAGO, LIBRARIES): landed})
    _refuse_installs(monkeypatch)
    return h


def _settle_as(h, user, monkeypatch) -> None:
    """A Solve's entry settles what came since the picks, as *user*."""
    with monkeypatch.context() as patched:
        patched.setattr(spec_reads, "_acting_user", lambda: user)
        acquire._settle_discovery_acquisitions(h.ukey, h.pid)


# ── 6. A sentence never changes the case of a name it starts with ────────────


class TestASentenceKeepsANamesCase:
    """On dev the editor's pick read "X8fc-8rcq.geojson (Chicago Public
    Library locations) waits for ...": a sentence made of a reason capitalized
    its first letter, the dataset's name. A pick's reasons start with Curio's
    own words; ``test_a_plan_pause_names_resume_which_stays_after_her_apply``
    checks the owner's review, this one an add the Data Catalog refuses."""

    def test_an_add_that_fails_says_so_in_the_names_own_case(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
        from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

        user, token = user_and_token
        dataset_id = _a_dataset(user, LOWER_NAME)
        h = _Harness(client, user, token, monkeypatch,
                     discover_replies=[_catalog_reply((dataset_id, LOWER_NAME, 90, "the branches"))])
        h.simulate("auto")

        def _refused(self, *args, **kwargs):
            raise DatasetCatalogError("the store is full")

        monkeypatch.setattr(DatasetCatalogService, "install_dataset", _refused)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        reason = (picked.get_json().get("delegated") or {}).get("reason") or ""
        assert "could not be added" in reason and "the store is full" in reason, reason
        said = [dr.source_record(h.spec(), h.load).get("next") or "",
                *[h.session_turns(chat)[-1].get("text") or "" for chat in (h.finder_attachment_id(), h.att)]]
        for text in said:
            assert LOWER_NAME in text and LOWER_NAME[0].upper() + LOWER_NAME[1:] not in text, text


# ── 8. A card says what the dataflow holds now ───────────────────────────────


def _catalog_rows_of(h, attachment_id: str, *, node_id: str) -> list[dict]:
    """The Data Catalog rows the cards of the chat of *attachment_id* offer
    for the loader *node_id*: its Dataset Finder's own cards, and the copies
    in a chat that asked (``sourcePick``)."""
    return [
        row for turn in h.session_turns(attachment_id) for part in turn.get("content") or []
        if part.get("type") == "datasetCandidates"
        or (part.get("type") == "sourcePick" and part.get("nodeId") == node_id)
        for row in (part.get("lanes") or {}).get("catalog") or []
    ]


class TestACardSaysWhatTheDataflowHoldsNow:
    """On dev, in dataflow B, the 10-year loader's pick added the shipped
    peak depths to the dataflow, and the 50-year loader's card still said
    Not installed for the same dataset: a row's ``installed`` was kept as the
    Data Catalog listing said it when the card was minted, never read again.
    Every card that offers a dataset says it is installed once the dataflow
    holds it, however it got there."""

    def test_the_other_loaders_card_says_installed_once_a_pick_added_the_dataset(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS,
                     discover_replies=[_catalog_reply((dataset_id, "Peak depths", 97, "the storms' peaks"))],
                     dl_replies=[_reads(dataset_id)])
        done = h.simulate("auto")[-1][1]
        assert (done.get("status"), (done.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), done
        first, second = h.loaders
        assert [row["installed"] for row in _catalog_rows_of(h, h.finder_attachment_id(second), node_id=second)] \
            == [False], "the premise: the dataflow does not hold it yet"
        picked = _select(h, h.finder_attachment_id(first), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert dataset_id in _held_by_the_dataflow(h)
        for chat in (h.finder_attachment_id(second), h.att):
            rows = [row for row in _catalog_rows_of(h, chat, node_id=second) if row.get("datasetId") == dataset_id]
            assert rows and all(row.get("installed") is True for row in rows), (chat, rows)


# ── 7. A link to a page reads Web page, whatever its portal's metadata says ──


#: An ArcGIS Hub item with one layer, as the dev check's second row named it.
HUB_ITEM = "9f031888499b4eee9b3713f238e22dcd_0"
#: Where every ArcGIS Hub site describes an item, and what it answers there.
HUB_METADATA = "/api/search/v1/collections/all/items/"
HUB_ANSWER = {"id": HUB_ITEM.partition("_")[0], "type": "Feature", "properties": {"title": "Library Location"}}


def _resolver(host: str):
    def _resolve(name):
        if name == host:
            return ["93.184.216.34"]
        raise OSError(f"unknown host {name}")

    return _resolve


def _a_portal_that_answers(metadata_marker: str, metadata: dict, page_title: str):
    """A portal whose metadata endpoint (any URL holding *metadata_marker*)
    answers *metadata* as JSON, and whose every other URL answers an HTML
    page titled *page_title*. Records each URL asked."""
    asked: list[str] = []

    def _fn(method, url, headers=None):
        asked.append(url)
        if metadata_marker in url:
            return 200, {"Content-Type": "application/json"}, json.dumps(metadata).encode(), None
        page = f"<html><head><title>{page_title}</title></head><body>app</body></html>"
        return 200, {"Content-Type": "text/html; charset=utf-8"}, page.encode(), None

    return _fn, asked


class TestAPageLinkReadsWebPage:
    """DISCOVERY-CATALOG.md part 6: each external row says what its link
    answered, Verified for data, Web page for a page about the data. A link
    a provider recognizes was read through the provider's metadata of its
    dataset alone, so a link to the dataset's page read Verified, and its row
    was one code could fetch."""

    def test_a_hub_link_to_its_about_page_reads_web_page(self):
        url = f"https://hub.arcgis.com/datasets/{HUB_ITEM}/about"
        request_fn, asked = _a_portal_that_answers(HUB_METADATA, HUB_ANSWER, "Library Location | ArcGIS Hub")
        outcome = verify.verify_external_source(url, request_fn=request_fn, resolver=_resolver("hub.arcgis.com"))
        assert url in asked, asked
        assert (outcome.get("status"), outcome.get("webPage")) == ("verified", True), outcome
        assert (outcome.get("provider"), outcome.get("datasetId")) == ("arcgis", HUB_ITEM), outcome
        assert outcome.get("datasetName") == "Library Location", outcome
        assert verify.classify_access(outcome, url)["access"] == verify.ACCESS_MANUAL, outcome

    def test_an_items_page_on_arcgis_online_is_confirmed_by_arcgis_hub(self):
        """www.arcgis.com has none of ArcGIS Hub's APIs: asked there, it
        answered 404 (12-23), which made the row of a good item read as
        broken. hub.arcgis.com describes every public item."""
        url = f"https://www.arcgis.com/home/item.html?id={HUB_ANSWER['id']}"

        def _fn(method, asked, headers=None):
            if asked == f"https://hub.arcgis.com{HUB_METADATA}{HUB_ANSWER['id']}":
                return 200, {"Content-Type": "application/geo+json"}, json.dumps(HUB_ANSWER).encode(), None
            page = b"<html><title>ArcGIS Online</title></html>"
            return (200 if asked == url else 404), {"Content-Type": "text/html"}, page, None

        outcome = verify.verify_external_source(url, request_fn=_fn, resolver=lambda host: ["93.184.216.34"])
        assert (outcome.get("status"), outcome.get("webPage")) == ("verified", True), outcome
        assert outcome.get("datasetName") == "Library Location", outcome

    def test_a_link_of_arcgis_hubs_older_api_is_no_link_code_can_fetch(self):
        """Esri switched that API off: the item is still described, and the
        link answers 410 (12-23), which its row says."""
        url = f"https://hub.arcgis.com/api/v3/datasets/{HUB_ITEM}"

        def _fn(method, asked, headers=None):
            if HUB_METADATA in asked:
                return 200, {"Content-Type": "application/geo+json"}, json.dumps(HUB_ANSWER).encode(), None
            return 410, {"Content-Type": "application/json"}, b'{"errors": [{"status": "410"}]}', None

        outcome = verify.verify_external_source(url, request_fn=_fn, resolver=_resolver("hub.arcgis.com"))
        assert "410" in (outcome.get("linkUnchecked") or ""), outcome
        access = verify.classify_access(outcome, url)
        assert access["access"] == verify.ACCESS_UNKNOWN and "410" in access["why"], access

    @pytest.mark.parametrize("host,path", [
        ("opendata.arcgis.com", f"/api/v3/datasets/{HUB_ITEM}/downloads/data?format=csv&spatialRefId=4326"),
        ("hub.arcgis.com", f"/api/download/v1/items/{HUB_ANSWER['id']}/csv?layers=0"),
        ("opendata.dc.gov", f"/api/download/v1/items/{HUB_ANSWER['id']}/csv?layers=0"),
    ], ids=["a-made-file", "a-download", "a-citys-download"])
    def test_a_link_to_a_file_of_arcgis_hub_reads_as_the_file_it_is(self, host, path):
        """These links still answer with a file (12-23), the first one's
        address under the older API among them. The link is asked itself and
        nothing else, so its row is a CSV code can fetch: it asks nothing of
        the pages' allowance, spent here, and its item's metadata, which is
        GeoJSON whatever the file is, does not speak for it."""
        from utk_curio.backend.app.common.egress_policy import CallBudget

        url, asked = f"https://{host}{path}", []

        def _fn(method, link, headers=None):
            asked.append(link)
            if HUB_METADATA in link:
                return 200, {"Content-Type": "application/geo+json"}, json.dumps(HUB_ANSWER).encode(), None
            return 200, {"Content-Type": "text/csv"}, b"name\nHarold Washington\n", None

        outcome = verify.verify_external_source(
            url, request_fn=_fn, resolver=_resolver(host), budget=CallBudget(1), page_budget=CallBudget(0),
        )
        assert asked == [url], asked
        assert (outcome.get("status"), outcome.get("contentType")) == ("verified", "text/csv"), outcome
        assert not {"webPage", "linkUnchecked"} & set(outcome), outcome
        assert verify.classify_access(outcome, url)["access"] == verify.ACCESS_FETCHABLE, outcome
        assert acquire._acquire_format({"url": url, "resourceId": url, "verification": outcome}) == "csv", outcome

    def test_a_socrata_landing_page_link_reads_web_page(self):
        url = f"https://data.cityofchicago.org/d/{LIBRARIES}"
        request_fn, asked = _a_portal_that_answers(
            f"/api/views/{LIBRARIES}.json", {"name": LIBRARIES_NAME, "columns": [{"fieldName": "branch_"}]},
            "Libraries | City of Chicago | Data Portal",
        )
        outcome = verify.verify_external_source(
            url, request_fn=request_fn, resolver=_resolver("data.cityofchicago.org"),
        )
        assert url in asked, asked
        assert (outcome.get("status"), outcome.get("webPage")) == ("verified", True), outcome
        assert (outcome.get("provider"), outcome.get("datasetId")) == ("socrata", LIBRARIES), outcome
        assert outcome.get("datasetName") == LIBRARIES_NAME, outcome

    def test_a_page_that_answers_no_probe_keeps_the_verdict_its_metadata_gave(self):
        """The page refused the probe, as a portal refuses robots: what the
        link serves is not known, and the dataset its metadata confirmed
        stays verified, never Refused, and no link code can fetch. Its link
        is a page by its URL, so it reads Web page: Verified means the link
        answered with data, and it kept reading Verified."""
        url = f"https://hub.arcgis.com/datasets/{HUB_ITEM}/about"

        def _fn(method, url, headers=None):
            if HUB_METADATA in url:
                return 200, {"Content-Type": "application/json"}, json.dumps(HUB_ANSWER).encode(), None
            return 403, {"Content-Type": "text/html"}, b"<html><title>Forbidden</title></html>", None

        outcome = verify.verify_external_source(url, request_fn=_fn, resolver=_resolver("hub.arcgis.com"))
        assert outcome.get("status") == "verified", outcome
        assert (outcome.get("provider"), outcome.get("datasetId")) == ("arcgis", HUB_ITEM), outcome
        assert verify.classify_access(outcome, url)["access"] == verify.ACCESS_UNKNOWN, outcome
        assert outcome.get("webPage") is True, outcome

    def test_a_data_file_link_whose_probe_answers_no_2xx_reads_no_web_page(self):
        """A Hub link to a dataset's GeoJSON file names a data file, so it is
        no page: when its own probe answers no 2xx, it keeps the verdict its
        metadata gave, Verified, with no `webPage`. Round 6 read every such
        link of the family as a page."""
        url = f"https://hub.arcgis.com/datasets/{HUB_ITEM}.geojson"

        def _fn(method, url, headers=None):
            if HUB_METADATA in url:
                return 200, {"Content-Type": "application/json"}, json.dumps(HUB_ANSWER).encode(), None
            return 403, {"Content-Type": "text/html"}, b"<html><title>Forbidden</title></html>", None

        outcome = verify.verify_external_source(url, request_fn=_fn, resolver=_resolver("hub.arcgis.com"))
        assert (outcome.get("status"), outcome.get("datasetId")) == ("verified", HUB_ITEM), outcome
        assert outcome.get("linkUnchecked"), outcome
        assert "webPage" not in outcome, outcome

    def test_a_page_probe_spends_none_of_the_runs_web_budget(self):
        """A run's web budget is fixed, and its rows' describes come after
        the rows' probes: a page probe that spent it left later rows with no
        describe. The run here has one call left, the metadata's."""
        from utk_curio.backend.app.common.egress_policy import CallBudget

        url = f"https://hub.arcgis.com/datasets/{HUB_ITEM}/about"
        request_fn, asked = _a_portal_that_answers(HUB_METADATA, HUB_ANSWER, "Library Location")
        budget = CallBudget(1)
        outcome = verify.verify_external_source(
            url, request_fn=request_fn, resolver=_resolver("hub.arcgis.com"), budget=budget,
        )
        assert url in asked, asked
        assert (outcome.get("status"), outcome.get("webPage")) == ("verified", True), outcome
        assert budget.used == 1, budget.used

    def test_a_cards_page_checks_spend_an_allowance_of_their_own_and_no_more(self, monkeypatch):
        """Eight Hub rows of one card link their pages, each a redirect away.
        Each page check had a budget of its own, so the card sent 16 page
        requests beside the run's budget, 48 with longer redirects. They
        share one allowance of 8 calls now, beside the run's budget and never
        from it, and a row past it keeps the verdict its metadata gave. Every
        row's link is a page, so each reads Web page, the four past the
        allowance among them."""
        from utk_curio.backend.app.agents.application.turns import grounding
        from utk_curio.backend.app.agents.infrastructure import egress

        metadata = json.dumps(HUB_ANSWER).encode()
        asked: list[str] = []

        def _request(method, url, **kw):
            asked.append(url)
            if HUB_METADATA in url:
                return 200, {"Content-Type": "application/json"}, metadata, None
            if url.endswith("/final"):
                return 200, {"Content-Type": "text/html"}, b"<html><title>Hub</title></html>", None
            return 302, {"Location": url + "/final"}, b"", url + "/final"

        monkeypatch.setattr(egress, "_default_request", _request)
        monkeypatch.setattr(egress, "check_url", lambda url, **kw: (True, ""))
        rows = [{"name": f"Row {i}", "url": f"https://hub.arcgis.com/datasets/{i:032x}_0/about"} for i in range(8)]
        grounding._verify_candidate_parts([{"type": "datasetCandidates", "lanes": {"external": rows}}], {})
        pages = [url for url in asked if "/about" in url]
        assert len(pages) <= 8, pages
        assert [row["verification"]["status"] for row in rows] == ["verified"] * 8, rows
        assert [row["verification"].get("webPage") for row in rows] == [True] * 8, rows
        assert [bool(row["verification"].get("linkUnchecked")) for row in rows] == [False] * 4 + [True] * 4, rows

    def test_a_page_link_of_a_dataset_its_portal_does_not_have_still_answers_its_error(self):
        """A guard: the page of a made-up id may answer 200, as a Hub page
        does for any path; its portal's metadata answers 404, and so does
        the row."""
        url = f"https://hub.arcgis.com/datasets/{'0' * 32}_0/about"

        def _fn(method, url, headers=None):
            if HUB_METADATA in url:
                return 404, {"Content-Type": "application/json"}, b"{}", None
            return 200, {"Content-Type": "text/html"}, b"<html><title>Hub</title></html>", None

        outcome = verify.verify_external_source(url, request_fn=_fn, resolver=_resolver("hub.arcgis.com"))
        assert (outcome.get("status"), outcome.get("httpStatus")) == (verify.HTTP_ERROR, 404), outcome

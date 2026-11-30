"""The agents' listing names the loaders that wait for another search, as it
names those whose pick waits, and only while the wait holds, by the rules a
build ends it with.

A loader whose Dataset Finder found no usable source, with nothing tied to
it, waits for the person's ask in the Finder's chat for another search
(``dataset_resolution.source_wait`` ``search``). The listing names it for the
Finder and for each chat that asked for its source (``waitsForSearch``), as
``waitsForYou`` names a loader whose pick waits. No whole-plan Solve writes
the ledger's ``awaiting-search``, so a tab whose Solve ended reads the wait
there, and its plan line goes to the Finder's chat.

A dataset the dataflow holds since the Finder found nothing ends that wait
(``dataset_resolution.search_ended``), as it ends it for a build, whose
rounds then load it. Otherwise the Finder's record is what the listing
reads, and the build writes it whenever it ends a wait: a pick, a skip, a
round of the loader that passes. What the person gives the loader on the
node keeps its wait until then. A node its plan counts as built waits for no
source at all, whatever its Finder's record says.

Step 7.4 of the agent chat plan, the final review of #1664 (finding 2), and
the reviews of its rounds 5 (findings 1 and 5) and 6 (findings B and E).
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application.solve import batch as solve_batch
from utk_curio.backend.app.agents.application.solve import validate
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    URL,
    _a_dataset,
    _a_task_naming,
    _builder_session,
    _Harness,
    _in_the_dataflow,
    _left_on_the_plan,
    _pick_on,
    _reads,
    _solve_this_node,
    _the_loader_holds,
)
from utk_curio.backend.tests.test_agents.test_fetch_delegation import PORTAL_OBSERVATION
from utk_curio.backend.tests.test_agents.test_finder_found_nothing import EMPTY, INVENTED, NOTHING_USABLE, _finder_says


class TestTheListingNamesALoaderThatWaitsForAnotherSearch:
    @pytest.mark.parametrize("said", list(NOTHING_USABLE))
    def test_after_a_whole_plan_solve_the_plan_agent_and_the_finder_wait_for_the_search(
        self, client, user_and_token, tmp_curio, monkeypatch, said
    ):
        """A whole-plan Solve leaves the loader waiting for another search,
        its Finder having found nothing usable. The listing names the loader
        for the plan's agent, whose Solve asked for its source, and for the
        loader's Finder, under ``waitsForSearch``, and for neither under
        ``waitsForYou``, which names picks. On 94ecfa4fee no card named it."""
        user, token = user_and_token
        replies, _asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        h.solve()
        cards = h.cards()
        finder = h.finder_attachment_id()
        assert (cards[h.att].get("waitsForSearch"), cards[finder].get("waitsForSearch")) == ([h.load], [h.load]), cards
        assert (cards[h.att].get("waitsForYou"), cards[finder].get("waitsForYou")) == ([], []), cards


class TestADatasetAddedSinceEndsTheSearchWait:
    """The person adds a dataset to the dataflow (Add to project) while the
    loader waits for another search. A build reads the wait as ended
    (``search_ended``): the loader is placed again, and its next rounds load
    the dataset. The listing names it under ``waitsForSearch`` no more. On
    76f1ad6c41 it still named the loader for the plan's agent and its
    Finder: the plan line went to the Finder's chat and offered no Solve,
    the loader's row offered none, and every node below it waited, in every
    tab and after a reload. Review of #1664's round 5, finding 1."""

    def test_after_a_whole_plan_solve(self, client, user_and_token, tmp_curio, monkeypatch):
        """Scenario A: the whole-plan Solve left the loader waiting for another
        search, and the person stopped there."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        h.solve()
        finder = h.finder_attachment_id()
        _in_the_dataflow(h, _a_dataset(user, "Ward offices"))
        cards = h.cards()
        assert (cards[h.att].get("waitsForSearch"), cards[finder].get("waitsForSearch")) == ([], []), cards
        # What the dataflow lists, as every caller hands it (``dataset_resolution.listed_of``).
        listed = dr.listed_of(h.ukey, h.pid, h.spec())
        assert validate.plan_wait_state(h.spec(), h.load, h.ukey, listed=listed) == "created"

    def test_no_caller_reads_the_wait_without_what_the_dataflow_lists(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Step 5.17, from #1659's last review: every caller hands what the
        dataflow lists, so none can forget to and leave standing the wait the
        added dataset ended. On main a call that handed nothing read the wait
        as standing."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        h.solve()
        _in_the_dataflow(h, _a_dataset(user, "Ward offices"))
        with pytest.raises(TypeError):
            validate.plan_wait_state(h.spec(), h.load, h.ukey)

    def test_while_a_build_paused_on_the_search(self, client, user_and_token, tmp_curio, monkeypatch):
        """Scenario B: Build & validate paused on the loader's search. The
        add puts the loader back on the ledger, and the pause says its source
        was added, so Resume builds it."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        paused = h.simulate("auto")[-1][1]
        assert (paused.get("status"), (paused.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), paused
        finder = h.finder_attachment_id()
        _in_the_dataflow(h, _a_dataset(user, "Ward offices"))
        cards = h.cards()
        assert (cards[h.att].get("waitsForSearch"), cards[finder].get("waitsForSearch")) == ([], []), cards
        assert _builder_session(h)["nodeStates"]["load"] == "created"


class TestASourceGivenOnTheLoaderKeepsItsWait:
    """Build & validate paused on the loader, which waits for the pick on its
    Finder's card. The Finder's record is what the listing reads, and only the
    build ends that wait: what the person gives the loader on the node keeps
    it, the rail's dot and the hold on the nodes below among it, until a
    round of the loader passes on it (a build counts only what the loader
    holds since the card was offered, once its gate grounds it: ``held``,
    ``grounding._node_own_source``); what it held before does not end it."""

    @pytest.mark.parametrize("given", ["widget", "code", "half-typed code"])
    def test_what_the_person_gives_the_loader_keeps_its_wait_until_a_round_of_it_passes(
        self, client, user_and_token, tmp_curio, monkeypatch, given
    ):
        """The person gives the loader its source on the node, a dataset on
        its Data widget or code that reads one, or only starts typing its
        code. The listing still names it under ``waitsForYou`` for the plan's
        agent and its Finder. Then the loader's row's Solve runs: on a source
        given, its round passes and no one waits for the loader any more; on
        half-typed code no round passes, and the wait stays. On 5f225afe8c
        the listing ended the wait as soon as the code or the widget changed,
        while the build still waited on the card. Review of #1664's round 6,
        finding E."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        built = "data = curio_load_data([!! data !!])\nreturn data" if given == "widget" else _reads(dataset_id)
        h = _Harness(client, user, token, monkeypatch, dl_replies=[built])
        paused = h.simulate("auto")[-1][1]
        assert (paused.get("reason") or {}).get("kind") == "awaiting-source", paused
        finder = h.finder_attachment_id()
        before = h.cards()
        assert (before[h.att].get("waitsForYou"), before[finder].get("waitsForYou")) == ([h.load], [h.load]), before
        if given == "widget":
            _the_loader_holds(h, datasets={"data": dataset_id})
        elif given == "code":
            _the_loader_holds(h, content=_reads(dataset_id))
        else:
            _the_loader_holds(h, content="data = curio_load_da")
        held = h.cards()
        assert (held[h.att].get("waitsForYou"), held[finder].get("waitsForYou")) == ([h.load], [h.load]), held
        done = h.validate("load")[-1][1]
        cards = h.cards()
        waits = (cards[h.att].get("waitsForYou"), cards[finder].get("waitsForYou"))
        if given == "half-typed code":
            assert done.get("verdict") == "awaiting-source", done
            assert waits == ([h.load], [h.load]), cards
        else:
            assert done.get("verdict") == "pass", done
            assert waits == ([], []), cards

    @pytest.mark.parametrize("held", ["widget", "code"])
    def test_what_the_loader_held_before_its_card_keeps_the_wait_in_the_listing(
        self, client, user_and_token, tmp_curio, monkeypatch, held
    ):
        """The loader held a dataset before its Finder's card was offered, on
        its Data widget or in its code, and its goal is about other data: its
        rounds were refused for their source, and its Finder was asked. The
        listing names the loader under ``waitsForYou`` for the plan's agent
        and its Finder, as a build keeps waiting on the card."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch)
        if held == "widget":
            _the_loader_holds(h, datasets={"data": dataset_id})
        else:
            _the_loader_holds(h, content=_reads(dataset_id))
        paused = h.simulate("auto")[-1][1]
        assert (paused.get("reason") or {}).get("kind") == "awaiting-source", paused
        finder = h.finder_attachment_id()
        cards = h.cards()
        assert (cards[h.att].get("waitsForYou"), cards[finder].get("waitsForYou")) == ([h.load], [h.load]), cards


class TestANodeItsPlanBuiltWaitsForNothing:
    """A node its plan counts as built, by its ledger's state (validated,
    approved) or by its run (solved), waits for no source, as the plan
    card's rows and the dock read it (``planBuild.isBuiltNode``): the
    listing names it under neither ``waitsForYou`` nor ``waitsForSearch``,
    whatever its Finder's record still says. Review of #1664's round 6, the
    coordinator's call on its search waits."""

    def test_a_loader_filled_by_hand_after_its_finder_found_nothing_then_built_by_its_rows_solve(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The whole-plan Solve leaves the loader waiting for another search,
        its Finder having found nothing usable. The person fills the loader
        by hand with code that reads a dataset of the Data Catalog, and its
        row's Solve builds it from that code. The plan's ledger counts it
        built, and the listing names it for no one, so its row offers no
        Finder action and nothing below it waits for it."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.solve()
        finder = h.finder_attachment_id()
        before = h.cards()
        assert (before[h.att].get("waitsForSearch"), before[finder].get("waitsForSearch")) == ([h.load], [h.load]), before
        _the_loader_holds(h, content=_reads(dataset_id))
        done = h.validate("load")[-1][1]
        assert done.get("verdict") == "pass", done
        assert _builder_session(h)["nodeStates"]["load"] == "validated"
        cards = h.cards()
        waits = {who: (cards[who].get("waitsForYou"), cards[who].get("waitsForSearch")) for who in (h.att, finder)}
        assert waits == {h.att: ([], []), finder: ([], [])}, waits

    @pytest.mark.parametrize("built", ["validated", "approved", "run solved"])
    @pytest.mark.parametrize("wait", ["pick", "search"])
    def test_a_node_its_plan_counts_as_built_is_named_as_waiting_for_no_one(
        self, client, user_and_token, tmp_curio, monkeypatch, wait, built
    ):
        """The loader's row's Solve leaves it waiting for its pick, or, its
        Finder having found nothing usable, for another search. Then its plan
        counts it built, its Finder's record unchanged: its ledger's state is
        validated or approved, or its run solved, as a build or a Solve that
        built it from another source leaves it. The listing names it for
        neither the plan's agent nor its Finder. On f6ea67af92 it named it
        for both, by the record alone."""
        user, token = user_and_token
        search = wait == "search"
        h = _Harness(client, user, token, monkeypatch,
                     discover_replies=[EMPTY] if search else None, dl_replies=INVENTED if search else None)
        h.validate("load")
        finder = h.finder_attachment_id()
        named = "waitsForSearch" if search else "waitsForYou"
        before = h.cards()
        assert (before[h.att].get(named), before[finder].get(named)) == ([h.load], [h.load]), before
        session = _builder_session(h)
        if built == "run solved":
            _left_on_the_plan(h, nodeRuns={**(session.get("nodeRuns") or {}), h.load: "solved"})
        else:
            _left_on_the_plan(h, nodeStates={**(session.get("nodeStates") or {}), "load": built})
        cards = h.cards()
        assert (cards[h.att].get(named), cards[finder].get(named)) == ([], []), cards


class TestALoaderItsRoundsBuiltWaitsForNothing:
    """A round of a loader that waits for its source passes: the build writes
    its Finder's record as ended, whatever it waited for, so the record says
    it waits for nothing, the room hears it, and the listing names it for no
    one. Review of #1664's round 6, finding B."""

    @pytest.mark.parametrize("entry", ["solve", "row", "node"])
    def test_a_loader_whose_finder_found_nothing_built_on_a_dataset_the_task_ties_waits_for_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch, entry
    ):
        """A whole-plan Solve leaves the loader waiting for another search, its
        Finder having found nothing usable. Then the dataflow's task names the
        title of a dataset in the person's Data Catalog, not in the dataflow,
        which ties it to the loader: a Solve of the whole plan, the loader's
        row's Solve or Solve this node runs its rounds on it, and they pass.
        Its Finder's record waits for nothing, and the listing names the
        loader for no one, so nothing below it waits for it. On 5f225afe8c
        the record still said its Finder found nothing usable."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.solve()
        finder = h.finder_attachment_id()
        assert dr.source_wait(dr.source_record(h.spec(), h.load)) == dr.WAITS_FOR_SEARCH
        _a_task_naming("Ward offices")(h)
        if entry == "solve":
            assert h.solve()["results"][h.load]["status"] == "solved"
        elif entry == "row":
            assert h.validate("load")[-1][1].get("verdict") == "pass"
        else:
            assert _solve_this_node(h, h.node_builder_attachment_id()).get("verdict") == "pass"
        record = dr.source_record(h.spec(), h.load)
        assert dr.source_wait(record) is None, record
        cards = h.cards()
        waits = {who: (cards[who].get("waitsForYou"), cards[who].get("waitsForSearch")) for who in (h.att, finder)}
        assert waits == {h.att: ([], []), finder: ([], [])}, waits

    def test_a_loader_whose_code_changed_as_the_solve_wrote_it_keeps_its_wait(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The case above, with a whole-plan Solve, and as the Solve writes the
        loader its rounds built, the person types into the loader. The
        dataflow keeps her code, and the Solve skips the loader: its code
        changed while Solve worked on it. Nothing built the loader, so its
        Finder's record still waits for another search, and the listing names
        it. On 6244ac3f3d the Solve ended the record before its write, and the
        record said the loader needed nothing. Review of #1664's round 7,
        N3."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.solve()
        finder = h.finder_attachment_id()
        _a_task_naming("Ward offices")(h)
        typed = 'data = curio_load_data("data.typed-by-hand")\nreturn data'
        keep = solve_batch.SolveBatch._keep_checks
        typing: list = []

        def _keep_checks(batch, session, node_ids):
            # Under the Solve's spec lock, after it read the dataflow and
            # before it writes: a person's change through the one writer, on
            # the Solve's own thread, which holds the lock.
            if h.load in node_ids and not typing:
                typing.append(True)
                live = dataflow_docs.live(h.ukey, h.pid)
                next(n for n in live["dataflow"]["nodes"] if n["id"] == h.load)["content"] = typed
                dataflow_docs.write(h.ukey, h.pid, live, dataflow_docs.person(h.ukey, "edit"))
            return keep(batch, session, node_ids)

        monkeypatch.setattr(solve_batch.SolveBatch, "_keep_checks", _keep_checks)
        result = h.solve()["results"][h.load]
        assert typing, "the person typed as the Solve wrote the loader"
        assert (result.get("status"), result.get("reason")) == ("skipped", solve_batch.CHANGED_MEANWHILE), result
        assert h.node_content(h.load) == typed
        record = dr.source_record(h.spec(), h.load)
        assert dr.source_wait(record) == dr.WAITS_FOR_SEARCH, record
        cards = h.cards()
        assert (cards[h.att].get("waitsForSearch"), cards[finder].get("waitsForSearch")) == ([h.load], [h.load]), cards


class TestALoaderInNoPlan:
    """A loader no landed plan holds: the person took the plan's agent, the
    Dataflow Builder, off the dataflow. The loader's Dataset Finder's record
    alone says what the loader waits for, and the listing reads it. A round
    of the loader that passes ends the wait, whatever it waited for: a pick,
    the import of a portal file picked, or another search. Review of #1664's
    round 7, N3."""

    def _no_plan(self, h):
        r = h.client.delete(f"/api/agents/projects/{h.pid}/attachments/{h.att}", headers=_auth(h.token))
        assert r.status_code == 200, r.get_data(as_text=True)

    def test_a_portal_pick_a_passing_round_built_past_waits_for_nothing_and_its_pick_changes_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The person picks a portal row, whose file she downloads and imports
        from the card: the loader waits for that, and the listing names it
        for its Finder. She fills the loader by hand instead, with code that
        reads a dataset of her Data Catalog, and Solve this node builds it.
        The Finder's record waits for nothing, and the listing names the
        loader for no one. When she then imports the portal file and picks it
        on the card, as the card posts it, the pick is refused (409): the
        card is closed, the built loader keeps its code, and the record does
        not change. On 6244ac3f3d the record still waited for the import, so
        the listing named the built loader."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch)
        h.solve()
        finder = h.finder_attachment_id()
        self._no_plan(h)
        monkeypatch.setattr(
            'utk_curio.backend.app.agents.application.verify.verify_external_source',
            lambda url, **k: dict(PORTAL_OBSERVATION),
        )
        picked = h.select(URL)
        assert (picked.get("delegated") or {}).get("status") == "manual-download", picked
        assert h.cards()[finder].get("waitsForYou") == [h.load]
        _the_loader_holds(h, content=_reads(dataset_id))
        assert _solve_this_node(h, h.node_builder_attachment_id()).get("verdict") == "pass"
        assert h.cards()[finder].get("waitsForYou") == [], h.cards()[finder]
        record = dr.source_record(h.spec(), h.load)
        assert dr.source_wait(record) is None, record
        card = next(
            part for turn in h.session_turns(finder) for part in (turn.get("content") or [])
            if part.get("type") == "datasetCandidates"
        )
        imported = _a_dataset(user, "Chicago community areas")
        r = _pick_on(h, finder, card.get("discoveryId"), [{"lane": "catalog", "key": imported}])
        assert r.status_code == 409, r.get_data(as_text=True)
        assert h.node_content(h.load) == _reads(dataset_id)
        assert dr.source_record(h.spec(), h.load) == record

    def test_a_loader_whose_finder_found_nothing_built_on_a_dataset_the_task_ties_waits_for_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The case of the class above, on a loader in no plan, through the
        listing: its Finder found nothing usable, then Solve this node builds
        it on a dataset the dataflow's task ties to it. The listing names it
        for no one. The guard of a passing round's record on a loader in no
        plan, which 6244ac3f3d already wrote."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.solve()
        finder = h.finder_attachment_id()
        self._no_plan(h)
        assert h.cards()[finder].get("waitsForSearch") == [h.load]
        _a_task_naming("Ward offices")(h)
        assert _solve_this_node(h, h.node_builder_attachment_id()).get("verdict") == "pass"
        listed = h.cards()[finder]
        assert (listed.get("waitsForYou"), listed.get("waitsForSearch")) == ([], []), listed

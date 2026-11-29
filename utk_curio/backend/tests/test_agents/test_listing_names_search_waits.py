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
rounds then load it. A source the person gives the loader on the node since
its card was offered, a dataset on its Data widget or code that reads one,
ends the wait on the card (``held``, #1642), as it ends it for a build; what
the loader held before its card does not. A node its plan counts as built
waits for no source at all, whatever its Finder's record says.

Step 7.4 of the agent chat plan, the final review of #1664 (finding 2), and
the review of its round 5 (findings 1 and 5).
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application.solve import validate
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _builder_session,
    _Harness,
    _in_the_dataflow,
    _left_on_the_plan,
    _reads,
    _the_loader_holds,
)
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
        assert validate.plan_wait_state(h.spec(), h.load, h.ukey) == "created"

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


class TestASourceGivenOnTheLoaderEndsItsWait:
    """Build & validate paused on the loader, which waits for the pick on its
    Finder's card. A build counts only what the loader holds since the card
    was offered (``held``, ``grounding._node_own_source``): a source given
    on the node since ends the wait, and Resume builds the loader from it,
    while what it held before does not."""

    @pytest.mark.parametrize("given", ["widget", "code"])
    def test_a_source_given_since_its_card_ends_the_wait_in_the_listing(
        self, client, user_and_token, tmp_curio, monkeypatch, given
    ):
        """The person gives the loader its source on the node: a dataset on
        its Data widget, or code that reads one. The listing names it under
        ``waitsForYou`` for neither the plan's agent nor its Finder. On
        76f1ad6c41 it named it for both until the Finder's record changed,
        so every node below the loader waited, and Solve this node there.
        Review of #1664's round 5, finding 5."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch)
        paused = h.simulate("auto")[-1][1]
        assert (paused.get("reason") or {}).get("kind") == "awaiting-source", paused
        finder = h.finder_attachment_id()
        before = h.cards()
        assert (before[h.att].get("waitsForYou"), before[finder].get("waitsForYou")) == ([h.load], [h.load]), before
        if given == "widget":
            _the_loader_holds(h, datasets={"data": dataset_id})
        else:
            _the_loader_holds(h, content=_reads(dataset_id))
        cards = h.cards()
        assert (cards[h.att].get("waitsForYou"), cards[finder].get("waitsForYou")) == ([], []), cards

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

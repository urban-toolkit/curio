"""The agents' listing names the loaders that wait for another search, as it
names those whose pick waits.

A loader whose Dataset Finder found no usable source, with nothing tied to
it, waits for the person's ask in the Finder's chat for another search
(``dataset_resolution.source_wait`` ``search``). The listing names it for the
Finder and for each chat that asked for its source (``waitsForSearch``), as
``waitsForYou`` names a loader whose pick waits. No whole-plan Solve writes
the ledger's ``awaiting-search``, so a tab whose Solve ended reads the wait
there, and its plan line goes to the Finder's chat.

Step 7.4 of the agent chat plan, the final review of #1664 (finding 2).
"""

from __future__ import annotations

import pytest

from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _Harness
from utk_curio.backend.tests.test_agents.test_finder_found_nothing import INVENTED, NOTHING_USABLE, _finder_says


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

"""Step 5.9 of the agent chat plan: a Dataset Finder that found nothing usable costs no rounds.

The dev check of #1655 on dev 0.17.443 (11-28,
ci-reports/finder-follow-ups-dev-1128/SUMMARY.md, side finding 1): a plan's
10-year storm loader got its own Dataset Finder, which named the right
dataset, but its candidates block was not valid JSON: a row's object never
closed before ``]``. So no card was read, and a block that does not parse
counted as found nothing. #1655's tie then left the loader's rounds no
dataset they could load, so no round could pass, yet the loop ran to its cap:
40 model calls in about 80 s. Then the build paused with "validation failed
and nothing was written", and the other loaders were never reached.

- A reply whose candidates block does not parse is asked once more for the
  block, with the parse error named, before it counts as found nothing.
- When the loader's own Finder found nothing usable and nothing is tied to
  the loader, no round runs: the loader waits for a source with no card, and
  the plan pauses there once, saying its Dataset Finder found no usable source
  and what to do with the controls on screen. So do a plan row's Solve, Solve
  this node and a Solve.
- No other loader is held back by it.

The review of #1660 (11-28):

- The hold sees every source the round's check accepts beside a dataset
  tied to the loader: synthetic data the user asked for in the chat that
  asked, a path the user typed, a URL a card there verified, values the user
  typed there, a saved connection key's host. With any of them the rounds
  run, as on main. A goal that names a dataset no listing holds names none.
- The plan's ledger keeps such a loader ``awaiting-search``, and its pause
  follows the wait: a card its Finder's chat offers turns it into a wait for
  the pick, a dataset added to the dataflow ends it, and the user's own code
  on the loader ends it when that code is built.
- A reply in the Finder's own chat whose block does not parse is asked once
  more too, and every chat that reaches the loader gets the next card.

Its second review (11-28):

- The owner's Apply of an editor's request, and Add to all projects, end the
  wait as Add to project does.
- A number the user typed counts as the check counts it
  (``source_grounding.added_values``), a pasted CSV among them; and a source
  other than a dataset tied to the loader gives it three rounds at most
  (``budgets.FOUND_NOTHING_MAX_ATTEMPTS``), not the whole budget.
- Both readers of a Finder's reply take its last candidates block as its
  answer.

The answer to the hand-back of that review (11-29): once those three rounds
fail, the loader waits for another search, and the plan pauses there, saying
both, not on the loader's failure. A later build runs the three again while
that source is still there. Rounds that build the loader mark no wait.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.tests._support import candidate_blocks
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _pick_on,
    _reads,
    _solve_this_node,
    _source_picks,
)
from utk_curio.backend.tests.test_agents.test_fetch_delegation import _plan_session, _select
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _cards
from utk_curio.backend.tests.test_agents.test_finder_follow_ups import TWO_STORMS, _catalog_reply

#: What every place that says why a loader waits says of one whose Dataset
#: Finder found no usable source, and what to do with the controls on screen.
FOUND_NOTHING = (
    "its Dataset Finder found no usable source, so ask it in its chat for another search, "
    "then pick a source on its card"
)
#: What the same places say of such a loader once the three rounds that
#: another source the check accepts gave it failed: both, in words true of
#: every such source, a saved key's among them, and that a dataset added to
#: the dataflow ends the wait too.
FOUND_NOTHING_AFTER_ROUNDS = (
    "its Dataset Finder found no usable source, and its 3 rounds built from the other sources at hand failed, "
    "so ask it in its chat for another search, then pick a source on its card, or add a dataset to the dataflow"
)
#: A valid candidates block with no candidate in it.
EMPTY = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: The loader's code in each of the dev check's rounds: data written inline,
#: a new table each round, which no source gives.
INVENTED = [
    "import pandas as pd\n"
    f"return pd.DataFrame({{'gauge': ['river'], 'peak_depth_m': [{1 + attempt / 10:.1f}]}})"
    for attempt in range(40)
]
#: The plan's ledger state of a loader that waits for another search.
SEARCH = "awaiting-search"


def _a_block_that_does_not_parse(dataset_id: str, name: str) -> str:
    """The dev check's reply: the right dataset named in words, then its
    candidates block, whose row's object never closes before ``]``."""
    valid = _catalog_reply((dataset_id, name, 95, "one row per storm with the gauge's peak depth"))
    broken = valid.replace('"}}]}}}', '"}]}}}')
    assert broken != valid
    return f"The catalog's {name!r} matches this loader exactly.\n\n```curio.v1\n{broken}\n```"


def _the_shipped_cap(monkeypatch) -> None:
    """The rounds' cap Curio ships, 40 attempts: the suite pins three
    (``conftest._pinned_repair_budget``)."""
    from utk_curio.backend.app.agents.application.solve import budgets

    monkeypatch.delenv("CURIO_SOLVE_MAX_ATTEMPTS", raising=False)
    assert budgets.solve_max_attempts() == budgets.DEFAULT_SOLVE_ATTEMPTS == 40


def _asked(h, before: int) -> tuple[int, int, int]:
    """How many times each model was asked: the Dataset Finders, the
    loaders' Node Builders, and every model call since *before*."""
    return len(h.discover_calls), len(h.dl_calls), len(h.model_calls) - before


def _said_in(h, attachment_id: str, words: str) -> list[str]:
    """The turns of the chat of *attachment_id* that hold *words*."""
    return [t.get("text") or "" for t in h.session_turns(attachment_id) if words in (t.get("text") or "")]


# ── 1. A block that does not parse is asked for once more ───────────────────


class TestABlockThatDoesNotParseIsAskedForOnceMore:
    """On dev the Finder named the right dataset, and its block's row never
    closed before ``]``: the runtime read no card, and the loader's Node
    Builder was asked 40 times for a loader no round could pass."""

    def test_a_build_asks_the_finder_once_more_and_spends_no_round(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Asked again, the Finder answers a block that still does not
        parse: two model calls in all, where main made 41, the Finder's and
        the 40 rounds of the loader's Node Builder, and paused on the failure."""
        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        broken = _a_block_that_does_not_parse(dataset_id, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[broken], dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (2, 0, 2), (_asked(h, before), done.get("reason"))
        # The second ask names the parse error and hands back the reply.
        again = h.discover_calls[1]
        assert "Expecting ',' delimiter" in again and "previousAttempt" in again, again[-1500:]
        assert "discoveryReplyContract" in again
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load"], reason
        assert reason.get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", reason
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        assert h.node_content(h.load) == ""
        # The chat that asked says it once, in the same words.
        assert _said_in(h, h.att, "found no usable source") == [f"**Load boundaries** needs a source: {FOUND_NOTHING}."]

    def test_a_block_that_parses_when_asked_again_is_the_card_and_its_pick_builds_the_loader(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Asked again, the Finder answers a block that parses: its card is
        offered as any card is, in the Finder's chat and in the chat that
        asked, the loader waits for its pick, and the pick's build reads the
        dataset picked, in one round."""
        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[
            _a_block_that_does_not_parse(dataset_id, "Peak depths"),
            _catalog_reply((dataset_id, "Peak depths", 95, "one row per storm with the gauge's peak depth")),
        ], dl_replies=[_reads(dataset_id)])
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (2, 0, 2), (_asked(h, before), done.get("reason"))
        finder = h.finder_attachment_id()
        assert [[row["datasetId"] for row in card["lanes"]["catalog"]] for card in _cards(h, finder)] == [[dataset_id]]
        assert [[row["datasetId"] for row in part["lanes"]["catalog"]] for part in _source_picks(h, h.att)] == [
            [dataset_id]
        ]
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert reason.get("message") == "Load boundaries needs a source: pick one on its card in this chat", reason
        assert dr.source_record(h.spec(), h.load)["status"] == dr.STATE_CANDIDATES_PENDING
        picked = _select(h, finder, [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        h.simulate("auto")
        assert (len(h.discover_calls), len(h.dl_calls)) == (2, 1)
        assert h.node_content(h.load) == _reads(dataset_id)
        assert _plan_session(h)["nodeStates"]["load"] == "approved"


class TestWhatTheSecondAskNames:
    """The parse error the second ask names, read from the reply alone."""

    def test_a_row_that_never_closes_names_the_json_error_and_where_it_is(self):
        from utk_curio.backend.app.agents.application.turns import delegates

        why = delegates._candidates_block_error(_a_block_that_does_not_parse("data.peaks", "Peak depths"))
        assert why and "Expecting ',' delimiter" in why and "line 1 column" in why, why
        assert "peak depth" in why, why  # the words near the error

    def test_a_block_cut_off_before_its_fence_closes_is_named(self):
        from utk_curio.backend.app.agents.application.turns import delegates

        why = delegates._candidates_block_error("Found one.\n```curio.v1\n" + EMPTY[:30])
        assert why, why

    @pytest.mark.parametrize("place", candidate_blocks.PLACES)
    @pytest.mark.parametrize("form", candidate_blocks.READ)
    def test_a_list_is_read_in_every_form_a_chat_makes_a_card_of(self, form, place):
        """One that another agent's Finder wrote and this reader did not know
        read as found nothing, and the person was told that there was none.
        ``test_content.py`` holds the chat's reader to the same forms."""
        from utk_curio.backend.app.agents.application.turns import delegates

        body = candidate_blocks.listed("Rio de Janeiro aerial photo 2024")
        reply, _words = candidate_blocks.said(candidate_blocks.READ[form](body), place)

        assert delegates._extract_candidates_reply(reply) == json.loads(body)["datasetCandidates"]
        assert delegates._candidates_block_error(reply) is None

    @pytest.mark.parametrize("form, place", candidate_blocks.UNREAD_PLACES)
    def test_a_list_in_any_other_form_is_asked_for_once_more_with_what_is_wrong_named(self, form, place):
        """It lists candidates, so the Finder found some."""
        from utk_curio.backend.app.agents.application.turns import delegates

        make, why = candidate_blocks.UNREAD[form]
        reply, _words = candidate_blocks.said(make(candidate_blocks.listed("A photo")), place)

        assert delegates._extract_candidates_reply(reply) is None
        assert why in (delegates._candidates_block_error(reply) or "")

    def test_the_error_named_is_the_answers_not_an_example_block_before_it(self):
        """The reply shows a broken example of the block, then its own
        answer, which does not parse either: the second ask names the
        answer's error, that of the reply's last block that names
        ``datasetCandidates``. Review of #1660."""
        from utk_curio.backend.app.agents.application.turns import delegates

        example = '```json\n{datasetCandidates: {"lanes": {}}}\n```'
        reply = f"A block reads like this:\n{example}\n\n" + _a_block_that_does_not_parse("data.peaks", "Peak depths")
        why = delegates._candidates_block_error(reply)
        assert why and "Expecting ',' delimiter" in why, why
        assert "property name" not in why, why

    def test_the_card_is_read_from_the_answer_too_not_an_example_before_it(self):
        """Both readers take the reply's last block that names
        ``datasetCandidates`` as its answer: the card comes from it, and when
        it does not parse, an example block before it that does is no card.
        Second review of #1660."""
        from utk_curio.backend.app.agents.application.turns import delegates

        example = _catalog_reply(("data.example", "An example", 50, "the shape of a row"))
        answer = _catalog_reply(("data.peaks", "Peak depths", 95, "the storms' peak depths"))
        reply = f"A block reads like this:\n```json\n{example}\n```\n\nMine:\n```curio.v1\n{answer}\n```"
        block = delegates._extract_candidates_reply(reply)
        assert [row["datasetId"] for row in block["lanes"]["catalog"]] == ["data.peaks"], block
        broken = f"A block reads like this:\n```json\n{example}\n```\n\n" + _a_block_that_does_not_parse(
            "data.peaks", "Peak depths")
        assert delegates._extract_candidates_reply(broken) is None
        assert "Expecting ',' delimiter" in (delegates._candidates_block_error(broken) or ""), broken

    @pytest.mark.parametrize("reply", [
        "No source covers that.",
        EMPTY,
        "Here.\n```curio.v1\n" + EMPTY + "\n```",
        'An aside.\n```json\n{"answer": "no datasets"}\n```',
        'Nothing covers it. A road of that file reads {"highway": "primary", "lanes": "2"}.',
    ], ids=["prose", "bare-block", "fenced-block", "other-json", "the-lanes-of-a-road"])
    def test_a_reply_whose_block_parses_or_that_holds_none_names_nothing(self, reply):
        """Prose, a block that parses, and JSON that names no candidates are
        no block that fails to parse: the Finder is not asked again for them."""
        from utk_curio.backend.app.agents.application.turns import delegates

        assert delegates._candidates_block_error(reply) is None


class TestEveryListOfAReplyIsOnTheCard:
    """A Finder another agent asked may write a list for each lane, or for
    each kind of data. A chat makes a card of each, and a node waits for the
    pick of one, so one card holds them all. Only the last was read."""

    LISTING = [{"id": f"data.{at}", "name": f"Dataset {at}", "installed": False} for at in range(12)]

    def _card(self, *lists) -> dict:
        """The card of a reply that writes *lists*, each ``{lane: [(id, fit), ...]}``."""
        from utk_curio.backend.app.agents.application.turns import delegates

        def row(lane, which, fit):
            known = {"datasetId": f"data.{which}"} if lane == "catalog" else {}
            return {"name": f"Row {which} at {fit}", "sourceType": "catalog" if known else "portal", **known,
                    "fit": {"score": fit, "rationale": "It covers it"}}

        bodies = [json.dumps({"datasetCandidates": {"lanes": {
            lane: [row(lane, *one) for one in rows] for lane, rows in one_list.items()}}}) for one_list in lists]
        reply = "\n\nAnd:\n\n".join(candidate_blocks.fenced(body, tag) for body, tag in zip(bodies, ("curio.v1", "json") * 2))
        part, _text, outcome = delegates._mint_candidates_from_delegate({}, reply, list(self.LISTING))
        assert outcome == "ok", reply
        return {lane: [(one["name"], one["fit"]["score"]) for one in rows] for lane, rows in part["lanes"].items()}

    def test_a_list_for_each_lane(self, app):
        card = self._card({"catalog": [(1, 90), (2, 80)]}, {"external": [("a", 70)], "catalog": []})

        assert card == {"catalog": [("Row 1 at 90", 90), ("Row 2 at 80", 80)], "external": [("Row a at 70", 70)]}

    def test_a_row_two_lists_name_is_there_once_as_the_last_has_it(self, app):
        assert self._card({"catalog": [(1, 60), (2, 80)]}, {"catalog": [(1, 95)]}) == {
            "catalog": [("Row 1 at 95", 95), ("Row 2 at 80", 80)], "external": []}

    def test_each_lists_fits_are_read_by_themselves(self, app):
        """One writes shares of 1, the other of 100."""
        for lists in (({"catalog": [(1, 0.9)]}, {"catalog": [(2, 80)]}), ({"catalog": [(2, 80)]}, {"catalog": [(1, 0.9)]})):
            assert self._card(*lists)["catalog"] == [("Row 1 at 0.9", 90), ("Row 2 at 80", 80)], lists

    def test_a_lane_holds_as_many_rows_as_a_list_may(self, app):
        """The last list keeps all its rows, and the one before fills what is left."""
        names = [name for name, _fit in self._card({"catalog": [(at, 99) for at in range(4, 9)]},
                                                   {"catalog": [(at, 60) for at in range(4)]})["catalog"]]

        assert names == [*(f"Row {at} at 99" for at in range(4, 8)), *(f"Row {at} at 60" for at in range(4))]


# ── 2. Nothing usable and nothing tied: no rounds, one pause ─────────────────


#: Each way a loader's own Finder finds nothing usable: an empty list of
#: candidates (asked once), and a block that still does not parse when asked
#: again (asked twice).
NOTHING_USABLE = {
    "empty-list": ([EMPTY], 1),
    "unparsed-twice": (["broken", "broken"], 2),
}


def _finder_says(user, said: str) -> tuple[list[str], int]:
    replies, asks = NOTHING_USABLE[said]
    if "broken" in replies:
        dataset_id = _a_dataset(user, "Peak depths")
        replies = [_a_block_that_does_not_parse(dataset_id, "Peak depths")] * len(replies)
    return replies, asks


class TestNothingUsableAndNothingTiedSpendsNoRound:
    """The loader's Finder found nothing usable, and no dataset is tied to
    the loader: no round could pass, so none runs, on every path the tie
    applies to. The loader waits for a source with no card, and each path says
    why and what to do. On main each ran its rounds, three here (the suite's
    cap), and failed."""

    @pytest.mark.parametrize("said", list(NOTHING_USABLE))
    def test_build_and_validate_pauses_once_on_the_loader(self, client, user_and_token, tmp_curio, monkeypatch, said):
        user, token = user_and_token
        replies, asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (asks, 0, asks), (_asked(h, before), done.get("reason"))
        assert h.exec_payloads == []
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert reason.get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", reason
        assert _plan_session(h)["nodeStates"] == {"load": SEARCH, "stats": "created"}
        assert _said_in(h, h.att, "found no usable source") == [f"**Load boundaries** needs a source: {FOUND_NOTHING}."]

    @pytest.mark.parametrize("said", list(NOTHING_USABLE))
    def test_a_rows_solve_leaves_the_row_needing_a_source(self, client, user_and_token, tmp_curio, monkeypatch, said):
        user, token = user_and_token
        replies, asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.validate("load")[-1][1]
        assert _asked(h, before) == (asks, 0, asks), (_asked(h, before), done.get("evidence"))
        evidence = done.get("evidence") or {}
        assert (done.get("verdict"), done.get("rounds"), done.get("attempts")) == ("awaiting-source", 0, []), done
        assert (evidence.get("sourceWait"), evidence.get("detail")) == ("search", FOUND_NOTHING), evidence
        assert (evidence.get("remedy") or {}).get("attachmentId") == h.finder_attachment_id(), evidence
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        assert _said_in(h, h.att, "found no usable source") == [f"**Load boundaries** needs a source: {FOUND_NOTHING}."]

    @pytest.mark.parametrize("said", list(NOTHING_USABLE))
    def test_solve_this_node_says_why_in_the_loaders_node_builder_chat(
        self, client, user_and_token, tmp_curio, monkeypatch, said
    ):
        user, token = user_and_token
        replies, asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        builder = h.node_builder_attachment_id()
        before = len(h.model_calls)
        done = _solve_this_node(h, builder)
        assert _asked(h, before) == (asks, 0, asks), (_asked(h, before), done.get("evidence"))
        assert (done.get("verdict"), done.get("rounds"), done.get("sourceWait")) == ("awaiting-source", 0, "search"), done
        said_there = _said_in(h, builder, "found no usable source")
        assert said_there == [f"Awaiting a source for 'Load boundaries': {FOUND_NOTHING}. Nothing was generated or written."]

    @pytest.mark.parametrize("said", list(NOTHING_USABLE))
    def test_a_solve_leaves_the_loader_pending_and_asks_its_finder_once(
        self, client, user_and_token, tmp_curio, monkeypatch, said
    ):
        """Over the session's two passes the Finder is asked once (twice for
        a block that does not parse), and no pass writes a round. No other
        model is asked: since step 5.16 the upstream rule holds the dependent
        node back while the loader waits, so its builder is asked in no pass
        (test_solve_waits_upstream.py). On main it was asked in each."""
        user, token = user_and_token
        replies, asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        before = len(h.model_calls)
        body = h.solve()
        load = body["results"][h.load]
        dependents = [call for call in h.model_calls[before:] if f'"nodeId": "{h.stats}"' in (call or "")]
        assert dependents == [] and _asked(h, before) == (asks, 0, asks), (_asked(h, before), len(dependents), load)
        assert (load.get("status"), load.get("reason")) == ("pending", f"awaiting a source: {FOUND_NOTHING}"), load
        assert body["results"][h.stats]["status"] == "pending"


# ── 3. No other loader is held back ─────────────────────────────────────────


#: The dataset of the two storms' loaders: a title neither the plan's goal
#: (the dataflow's task once it lands) nor a loader's goal names, so nothing
#: ties it to a loader.
GAUGE = "Gauge readings"


class TestNoOtherLoaderIsHeldBack:
    """Dev's dataflow cut to two storms: the 10-year loader's Finder answers
    a block that does not parse, twice; the 50-year loader's offers its card.
    On main the 10-year loader spent 40 rounds and the build paused on its
    failure, so the 50-year loader's Finder was never asked."""

    @pytest.mark.parametrize("mode", ["auto", "step"])
    def test_the_build_asks_the_other_loaders_finder_and_pauses_once_naming_both(
        self, client, user_and_token, tmp_curio, monkeypatch, mode
    ):
        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        dataset_id = _a_dataset(user, GAUGE)
        broken = _a_block_that_does_not_parse(dataset_id, GAUGE)
        card = _catalog_reply((dataset_id, GAUGE, 95, "the 50-year storm's peak depth"))
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS,
                     discover_replies=[broken, broken, card], dl_replies=[_reads(dataset_id)])
        before = len(h.model_calls)
        runs = 0
        done: dict = {}
        while runs < 4 and done.get("status") != "paused":
            done = h.simulate(mode)[-1][1]
            runs += 1
        assert _asked(h, before) == (3, 0, 3), (_asked(h, before), done.get("reason"))
        assert runs == (1 if mode == "auto" else 2), (runs, done)
        reason = done.get("reason") or {}
        assert reason.get("kind") == "awaiting-source", done
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load_10", "load_50"], reason
        assert reason.get("message") == (
            "50-year storm needs a source: pick one on its card in this chat; "
            f"10-year storm needs a source: {FOUND_NOTHING}"
        ), reason
        assert _plan_session(h)["nodeStates"] == {
            "load_10": SEARCH, "load_50": "awaiting-source", "both": "created",
        }

    def test_the_other_loaders_pick_builds_it_while_the_first_still_waits(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The 50-year loader's card offers a link code fetches, whose pick
        adds no dataset to the dataflow: the Resume builds that loader, asks
        the 10-year loader's Finder nothing, and pauses again on it alone."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import CANDIDATES, FETCHABLE, URL

        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        broken = _a_block_that_does_not_parse("data.peaks", GAUGE)
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS, discover_replies=[broken, broken, CANDIDATES],
                     dl_replies=[f'import pandas as pd\nreturn pd.read_json("{URL}")'])
        monkeypatch.setattr(
            "utk_curio.backend.app.agents.application.verify.verify_external_source", lambda url, **k: dict(FETCHABLE),
        )
        h.simulate("auto")
        load_50 = h.loaders[1]
        assert h.select(URL, node_id=load_50)["status"] == dr.STATE_RESOLVED
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (3, 1, 1), (_asked(h, before), done.get("reason"))
        assert URL in h.node_content(load_50)
        reason = done.get("reason") or {}
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load_10"], reason
        assert reason.get("message") == f"10-year storm needs a source: {FOUND_NOTHING}", reason
        states = _plan_session(h)["nodeStates"]
        assert (states["load_10"], states["load_50"]) == (SEARCH, "approved"), states

    def test_a_dataset_the_other_loaders_pick_adds_to_the_dataflow_ends_the_first_ones_wait(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The 50-year loader's pick of a Data Catalog dataset adds it to the
        dataflow, and a dataset of the dataflow is tied to every loader of it
        (``grounding.datasets_tied_to``): the Resume builds both loaders from
        it, one round each, and asks no Finder."""
        from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _held_by_the_dataflow

        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        dataset_id = _a_dataset(user, GAUGE)
        broken = _a_block_that_does_not_parse(dataset_id, GAUGE)
        card = _catalog_reply((dataset_id, GAUGE, 95, "every storm's peak depth at the gauge"))
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS,
                     discover_replies=[broken, broken, card], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        load_10, load_50 = h.loaders
        picked = _select(h, h.finder_attachment_id(load_50), [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert dataset_id in _held_by_the_dataflow(h)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        both = h.ref_ids()["both"]
        dependents = [call for call in h.model_calls[before:] if f'"nodeId": "{both}"' in (call or "")]
        assert _asked(h, before) == (3, 2, 2 + len(dependents)) and len(dependents) == 1, (_asked(h, before), done)
        assert done.get("status") == "completed", done
        assert h.node_content(load_10) == h.node_content(load_50) == _reads(dataset_id)

    def test_two_loaders_whose_finders_found_nothing_are_each_named_with_their_own_finder(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Both storms' Finders find nothing usable: the build pauses once,
        naming both, and says to ask each loader's own Finder in its chat,
        never "ask it" of two. Review of #1660, a nit of
        ``simulation._waits_said``."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS, discover_replies=[EMPTY], dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (2, 0, 2), (_asked(h, before), done.get("reason"))
        reason = done.get("reason") or {}
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load_10", "load_50"], reason
        assert reason.get("message") == (
            "10-year storm and 50-year storm need a source: the Dataset Finder of each found no usable "
            "source, so ask each one in its chat for another search, then pick a source on its card"
        ), reason
        assert _plan_session(h)["nodeStates"] == {"load_10": SEARCH, "load_50": SEARCH, "both": "created"}

    def test_two_waiting_loaders_one_of_whose_rounds_failed_are_each_said_in_a_clause_of_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Both storms' loaders wait for another search, and the 10-year
        storm's few rounds failed first, as the end of those rounds records it
        (``dataset_resolution.wait_for_another_search`` with its rounds). The
        Resume asks no model and pauses again, saying each loader in a clause
        of its own, joined with "; ", each naming its own Finder, and only the
        10-year storm's says its rounds failed. The answer to the second
        review of #1660."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=TWO_STORMS, discover_replies=[EMPTY], dl_replies=INVENTED)
        h.simulate("auto")
        node_10 = h.ref_ids()["load_10"]
        node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == node_10)
        assert dr.wait_for_another_search(h.ukey, h.pid, node, asked_by=h.att, rounds=3) is not None
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert len(h.model_calls) == before, h.model_calls[before:]
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load_10", "load_50"], reason
        assert reason.get("message") == (
            f"10-year storm needs a source: {FOUND_NOTHING_AFTER_ROUNDS}; 50-year storm needs a source: {FOUND_NOTHING}"
        ), reason
        assert _plan_session(h)["nodeStates"] == {"load_10": SEARCH, "load_50": SEARCH, "both": "created"}


# ── 4. The way on the reason names ───────────────────────────────────────────


def _another_search_offers(h, card_id: str, dataset_id: str) -> None:
    """The user asks the loader's Dataset Finder for another search in its
    chat, and its reply offers the card *card_id* of *dataset_id* there, as a
    chat reply's card is offered (``turn_loop`` then ``offer_from_chat``,
    with the plans' waits to follow it, as the turn hands them)."""
    from utk_curio.backend.app.agents.application.solve import simulation

    node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
    finder = h.finder_attachment_id()
    card = {"type": "datasetCandidates", "discoveryId": card_id, "lanes": {"external": [], "catalog": [{
        "datasetId": dataset_id, "name": "Peak depths", "sourceType": "catalog", "installed": False,
        "fit": {"score": 95, "rationale": "the gauge's peak depth"},
    }]}}
    dr._append_candidates_turn(h.ukey, h.pid, finder, node, card, 1)
    dr.offer_from_chat(h.ukey, h.pid, finder, card, follow=simulation.follow_the_sources)


class TestTheWayOnTheReasonNames:
    """The reason says to ask the loader's Dataset Finder in its chat for
    another search, then to pick a source on its card: that card is the one
    the loader waits on, and its pick builds the loader. Until then a Resume
    asks no model and pauses again."""

    def test_resume_before_another_search_asks_no_model_and_pauses_again(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        first = h.simulate("auto")[-1][1]
        before = len(h.model_calls)
        again = h.simulate("auto")[-1][1]
        assert len(h.model_calls) == before, h.model_calls[before:]
        assert (again.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", again
        assert (again.get("reason") or {}) == (first.get("reason") or {}), (first, again)
        assert _said_in(h, h.att, "found no usable source") == [f"**Load boundaries** needs a source: {FOUND_NOTHING}."]

    def test_a_card_another_search_offers_waits_for_its_pick_which_builds_the_loader(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        _another_search_offers(h, "another-search", dataset_id)
        record = dr.source_record(h.spec(), h.load) or {}
        assert (record.get("status"), record.get("discoveryId")) == (dr.STATE_CANDIDATES_PENDING, "another-search"), record
        # The chat that asked holds that card too, to pick it there.
        assert [part.get("discoveryId") for part in _source_picks(h, h.att)] == ["another-search"]
        picked = _pick_on(h, h.finder_attachment_id(), "another-search", [{"lane": "catalog", "key": dataset_id}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        h.simulate("auto")
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert h.node_content(h.load) == _reads(dataset_id)
        assert _plan_session(h)["nodeStates"]["load"] == "approved"

    def test_a_dataset_tied_since_gives_the_loader_its_rounds_and_asks_its_finder_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The wait lasts only while nothing is tied to the loader. Once the
        dataflow's task names a dataset of the Data Catalog, which no literal
        of the loader names, a Resume gives the loader its rounds, which may
        load that dataset, as a first ask with that tie does, and its Finder
        is not asked again."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _a_task_naming

        user, token = user_and_token
        tied = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(tied)])
        first = h.simulate("auto")[-1][1]
        assert (first.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", first
        _a_task_naming("Ward offices")(h)
        h.simulate("auto")
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert tied in h.dl_calls[0], "its Node Builder was not handed the dataset tied to the loader"
        assert h.node_content(h.load) == _reads(tied)
        assert _plan_session(h)["nodeStates"]["load"] == "approved"

    def test_clearing_the_finders_chat_ends_the_wait_and_the_next_build_asks_it_again(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        h.simulate("auto")
        cleared = client.delete(f"/api/agents/projects/{h.pid}/attachments/{h.finder_attachment_id()}/session",
                                headers=_auth(token))
        assert cleared.status_code == 200, cleared.get_data(as_text=True)
        session = _plan_session(h)
        assert (session["nodeStates"]["load"], session.get("pauseReason")) == ("created", None), session
        done = h.simulate("auto")[-1][1]
        assert (len(h.discover_calls), len(h.dl_calls)) == (2, 0)
        assert (done.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", done


class TestThePauseFollowsTheWait:
    """The plan's ledger keeps a loader that waits for another search in a
    state of its own, ``awaiting-search``, which its line and its row say,
    and its pause follows that wait as it does a pick's: a card the Finder's
    chat offers turns it into a wait for the card's pick, a dataset added to
    the dataflow ends it, and so does the user's own code on the loader,
    once that code is built. Review of #1660."""

    def test_a_card_another_search_offers_turns_the_pause_into_a_wait_for_its_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The card comes from the Finder's chat, where no run of the plan
        goes on: the loader's row waits for its pick now, and the pause says
        so, with no Resume asked for."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        _another_search_offers(h, "another-search", dataset_id)
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "awaiting-source", session
        reason = session.get("pauseReason") or {}
        assert reason.get("message") == "Load boundaries needs a source: pick one on its card in this chat", reason
        assert [entry.get("ref") for entry in reason.get("nodes") or []] == ["load"], reason

    def test_a_dataset_added_to_the_dataflow_ends_the_wait_and_its_resume_builds_the_loader(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Add to project puts a dataset in the dataflow, which is tied to
        every loader of it: the loader waits for nothing, and the pause stands
        for it, saying its source was added, as an applied install's does.
        Its Resume builds it from that dataset in one round, and asks its
        Finder nothing."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _in_the_dataflow

        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        _in_the_dataflow(h, dataset_id)
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "created", session
        reason = session.get("pauseReason") or {}
        assert reason.get("message") == "the source of Load boundaries was added: press Resume to build it", reason
        assert [(entry.get("ref"), entry.get("added")) for entry in reason.get("nodes") or []] == [("load", True)]
        done = h.simulate("auto")[-1][1]
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(dataset_id)

    def test_the_owners_apply_of_an_editors_request_ends_the_wait_and_its_resume_builds_the_loader(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Bob, an editor Alice invited, built the plan, and the loader's
        Finder found nothing usable. He asks Alice to add a dataset of his to
        her dataflow, and her Apply adds it: the loader waits for nothing, the
        pause stands saying its source was added, and Bob's Resume builds it
        from that dataset, asking its Finder nothing. Second review of #1660:
        the Apply ended no search wait."""
        from utk_curio.backend.app.projects import access
        from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
        from utk_curio.backend.tests.test_agents.test_finder_follow_ups import _the_owner_applies

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(bob, "Peak depths")
        h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        access.add_editor(alice, h.pid, "bob")
        h.token = BOB_TOKEN
        h.simulate("auto")
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        asked = client.post(f"/api/dataflows/{h.pid}/datasets/requests", json={"datasetId": dataset_id, "add": True},
                            headers=_auth(BOB_TOKEN))
        assert asked.status_code == 201, asked.get_data(as_text=True)
        _the_owner_applies(client, h, alice_token)
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "created", session
        reason = session.get("pauseReason") or {}
        assert reason.get("message") == "the source of Load boundaries was added: press Resume to build it", reason
        done = h.simulate("auto")[-1][1]
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(dataset_id)

    def test_add_to_all_projects_ends_the_wait_and_its_resume_builds_the_loader(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Add to all projects puts the dataset in every dataflow of the
        account, each through the process that owns it, with no request of
        the dataflow's own: the loader waits for nothing, the pause says its
        source was added, and the Resume builds it. Second review of #1660."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        added = client.post("/api/datasets/defaults", json={"datasetId": dataset_id}, headers=_auth(token))
        assert added.status_code == 200, added.get_data(as_text=True)
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "created", session
        reason = session.get("pauseReason") or {}
        assert reason.get("message") == "the source of Load boundaries was added: press Resume to build it", reason
        done = h.simulate("auto")[-1][1]
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(dataset_id)

    def test_the_users_own_code_on_the_loader_ends_the_wait_once_solve_this_node_builds_it(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The user writes the loader's code, which reads a dataset of the
        Data Catalog, and Solve this node runs it as it is: the plan counts
        the loader built, and its pause, which named it alone, ends. No model
        is asked."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _the_loader_holds

        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        h.simulate("auto")
        _the_loader_holds(h, content=_reads(dataset_id))
        before = len(h.model_calls)
        done = _solve_this_node(h, h.node_builder_attachment_id())
        assert done.get("verdict") == "pass", done
        assert len(h.model_calls) == before, h.model_calls[before:]
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "validated", session
        assert session.get("pauseReason") is None, session
        assert h.node_content(h.load) == _reads(dataset_id)

    def test_the_users_own_code_on_the_loader_ends_the_wait_once_a_resume_builds_it(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The same code, then Build & validate again: the loader's source is
        its own code's, so its rounds run, with no new ask of its Finder, and
        the plan completes."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _the_loader_holds

        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        _the_loader_holds(h, content=_reads(dataset_id))
        done = h.simulate("auto")[-1][1]
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1)
        assert done.get("status") == "completed", done
        assert _plan_session(h)["nodeStates"]["load"] == "approved"

    def test_every_chat_that_reaches_the_waiting_loader_gets_the_next_card(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Build & validate left the loader waiting for another search, and
        Solve this node, from the loader's Node Builder chat, reached it
        since: that chat joins the chats that asked, so the card the next
        search offers reaches both, and its pick builds the loader."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        builder = h.node_builder_attachment_id()
        done = _solve_this_node(h, builder)
        assert (done.get("verdict"), done.get("sourceWait")) == ("awaiting-source", "search"), done
        assert len(h.discover_calls) == 1
        assert dr.askers_of(dr.source_record(h.spec(), h.load)) == [h.att, builder]
        _another_search_offers(h, "another-search", dataset_id)
        for chat in (h.att, builder):
            assert [part.get("discoveryId") for part in _source_picks(h, chat)] == ["another-search"], chat


# ── 5. A chat's own delegation asks once more too ────────────────────────────


NB = "agent.curio.node-builder@1"
DF = "agent.curio.dataset-finder@1"


def _a_node_builders_project(client, user, token) -> str:
    """A dataflow with one empty loader, and the Node Builder and the Dataset
    Finder installed: the project of ``test_source_grounding_routes``."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
    from utk_curio.backend.tests.test_agents.test_source_grounding_routes import DL, TEMPLATES

    routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(user), templates=TEMPLATES)
    body = {"name": "p", "spec": {"dataflow": {"nodes": [
        {"id": "n1", "type": DL, "goal": "load the peak depths of the storms", "content": "", "x": 10, "y": 20},
    ], "edges": [], "packages": []}}, "outputs": []}
    created = client.post("/api/projects", json=body, headers=_auth(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    project = created.get_json()["id"]
    for coord in (NB, DF):
        client.post(f"/api/agents/projects/{project}/install", json={"coord": coord}, headers=_auth(token))
    return project


class TestAChatsDelegationAsksOnceMoreToo:
    def test_a_delegated_finder_whose_block_does_not_parse_is_asked_again_and_its_card_shown(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A Node Builder's chat asks the Dataset Finder for datasets; its
        block does not parse, and the same Finder is asked once more, with
        the parse error, before its card is minted on the turn. On main the
        second reply went to the Node Builder instead."""
        from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
            _attach,
            _delegate_tail,
            _run,
            _script,
        )

        user, token = user_and_token
        project = _a_node_builders_project(client, user, token)
        att = _attach(client, token, project, NB)
        dataset_id = _a_dataset(user, "Peak depths")
        calls = _script(monkeypatch, [
            _delegate_tail("dataset.discover", {"intent": "the peak depths of the storms"}),
            _a_block_that_does_not_parse(dataset_id, "Peak depths"),
            _catalog_reply((dataset_id, "Peak depths", 95, "the storms' peak depths")),
            "Please select the source you want and confirm.",
        ])
        body = _run(client, token, project, att, "build a node that loads the peak depths of the storms")
        again = calls[2][-1]["content"]
        assert "discoveryReplyContract" in again and "Expecting ',' delimiter" in again, again[-1500:]
        part = next(p for p in body["content"] if p["type"] == "datasetCandidates")
        assert [row["datasetId"] for row in part["lanes"]["catalog"]] == [dataset_id]

    def test_a_delegated_finder_that_answers_in_prose_alone_is_asked_for_its_block(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """It named the dataset and wrote no block, which read as found
        nothing. The second ask says that one that found nothing answers with
        a block too, so no row is made up to fill it."""
        from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
            _attach,
            _delegate_tail,
            _run,
            _script,
        )

        user, token = user_and_token
        project = _a_node_builders_project(client, user, token)
        att = _attach(client, token, project, NB)
        dataset_id = _a_dataset(user, "Peak depths")
        prose = "Your catalog's Peak depths holds them."
        calls = _script(monkeypatch, [
            _delegate_tail("dataset.discover", {"intent": "the peak depths of the storms"}),
            prose,
            _catalog_reply((dataset_id, "Peak depths", 95, "the storms' peak depths")),
            "Please select the source you want and confirm.",
        ])
        body = _run(client, token, project, att, "build a node that loads the peak depths of the storms")

        again = calls[2][-1]["content"]
        assert "discoveryReplyContract" in again and prose in again, again[-1500:]
        assert "holds no datasetCandidates block" in again and "both lanes are empty lists" in again, again[-1500:]
        assert [[row["datasetId"] for row in part["lanes"]["catalog"]] for part in body["content"]
                if part["type"] == "datasetCandidates"] == [[dataset_id]], body["content"]

    @pytest.mark.parametrize("form", ["no-fence", "no-last-bracket"])
    def test_a_delegated_finders_list_is_the_turns_card_at_its_first_ask(
        self, client, user_and_token, tmp_curio, monkeypatch, form
    ):
        """Its list after its words in no fence, which read as found nothing,
        or short of a bracket, which cost another ask."""
        from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
            _attach,
            _delegate_tail,
            _run,
            _script,
        )

        user, token = user_and_token
        project = _a_node_builders_project(client, user, token)
        att = _attach(client, token, project, NB)
        dataset_id = _a_dataset(user, "Peak depths")
        found = _catalog_reply((dataset_id, "Peak depths", 95, "the storms' peak depths"))
        calls = _script(monkeypatch, [
            _delegate_tail("dataset.discover", {"intent": "the peak depths of the storms"}),
            f"The catalog holds them.\n\n{candidate_blocks.READ[form](found)}",
            "Please select the source you want and confirm.",
        ])
        body = _run(client, token, project, att, "build a node that loads the peak depths of the storms")

        assert [[row["datasetId"] for row in part["lanes"]["catalog"]] for part in body["content"]
                if part["type"] == "datasetCandidates"] == [[dataset_id]], body["content"]
        assert len(calls) == 3, [call[-1]["content"][:200] for call in calls]


# ── 6. A reply in the Finder's own chat is asked once more too ──────────────


#: What the user asks the loader's Dataset Finder in its own chat.
ANOTHER_SEARCH = "please search again for the peak depths of the storms"


def _the_finders_chat_answers(h, monkeypatch, replies: list) -> list:
    """The model answers each call of a turn that holds the user's ask in the
    loader's Dataset Finder's chat (:data:`ANOTHER_SEARCH`) with *replies*,
    in turn; any other call is the harness's. Returns the last message of
    each of those calls, as it was sent."""
    from utk_curio.backend.app.agents.application.turns import titles

    ask = providers.run_chat_turn
    asked: list = []

    def _answer(config, messages, **kwargs):
        title = bool(messages) and messages[0].get("content") == titles.title_prompt()
        if title or not any(ANOTHER_SEARCH in str(m.get("content") or "") for m in messages or []):
            return ask(config, messages, **kwargs)
        asked.append(str(messages[-1].get("content") or ""))
        h.model_calls.append(asked[-1])
        return replies[min(len(asked) - 1, len(replies) - 1)]

    monkeypatch.setattr(providers, "run_chat_turn", _answer)
    return asked


class TestTheFindersOwnChatAsksOnceMoreToo:
    def test_a_reply_whose_block_does_not_parse_is_asked_again_and_its_card_offered(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A build left the loader waiting for another search, and the user
        asks its Dataset Finder for one in its chat. The reply names the
        dataset, but its candidates block does not parse: the same turn asks
        once more, naming the parse error, and the reply that parses is the
        turn's card, which the loader waits on now. On the head this review
        read, the turn ended on the broken block, with no card. Review of
        #1660."""
        user, token = user_and_token
        dataset_id = _a_dataset(user, "Peak depths")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
        h.simulate("auto")
        finder = h.finder_attachment_id()
        asked = _the_finders_chat_answers(h, monkeypatch, [
            _a_block_that_does_not_parse(dataset_id, "Peak depths"),
            "Found it.\n\n```curio.v1\n"
            + _catalog_reply((dataset_id, "Peak depths", 95, "the storms' peak depths")) + "\n```",
        ])
        r = client.post(f"/api/agents/projects/{h.pid}/attachments/{finder}/run",
                        json={"message": ANOTHER_SEARCH}, headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        assert len(asked) == 2, asked
        assert "Expecting ',' delimiter" in asked[1] and "does not parse" in asked[1], asked[1][-1500:]
        cards = [part for part in r.get_json().get("content") or [] if part.get("type") == "datasetCandidates"]
        assert [[row["datasetId"] for row in card["lanes"]["catalog"]] for card in cards] == [[dataset_id]], cards
        record = dr.source_record(h.spec(), h.load) or {}
        assert (record.get("status"), record.get("discoveryId")) == (
            dr.STATE_CANDIDATES_PENDING, cards[0].get("discoveryId"),
        ), record
        # The plan that waited for the search waits for the card's pick now.
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "awaiting-source", session
        reason = session.get("pauseReason") or {}
        assert reason.get("message") == "Load boundaries needs a source: pick one on its card in this chat", reason


# ── 7. Every source the round's check accepts gives the loader its rounds ───


#: What the user says in the Dataflow Builder's chat to have made-up data.
SYNTHETIC = "use synthetic data if none exists"
#: A dataset id in the form the Data Catalog gives an import, which no
#: listing holds: an editor's goal naming the owner's dataset she never
#: listed reads it so once 5.7 lands (the review of #1659).
NOWHERE = "imported.x0a1b2c3d4e5f"

#: Counts the user pastes in the Dataflow Builder's chat, as a CSV.
PASTED_CSV = "name,count\nLoop,2450\nPilsen,1500\nHyde Park,1700"
#: The loader's code its Node Builder writes from them, every value typed.
PASTED_CSV_LOADER = (
    "import pandas as pd\n"
    "return pd.DataFrame({'name': ['Loop', 'Pilsen', 'Hyde Park'], 'count': [2450, 1500, 1700]})"
)
#: The loader's code its Node Builder writes from the years the user typed,
#: every value typed, as the check lets inline data write them.
YEARS_LOADER = "import pandas as pd\nreturn pd.DataFrame([2019, 2023])"

#: Each source a round's grounding context may hold beside a dataset tied to
#: the loader, by the fields that hold it, and whether the hold stands with it.
#: A number the user typed is one the check lets inline data write
#: (``source_grounding.added_values``), whatever it says.
SOURCES = {
    "nothing": ({}, True),
    "a-chat-asking-for-no-data": ({"user_messages": ("plan it",)}, True),
    "years-in-the-chat": ({"user_messages": ("Compare 2019 with 2023",)}, False),
    "a-pasted-csv-of-counts": ({"user_messages": (PASTED_CSV,)}, False),
    "synthetic-data-asked-for": ({"synthetic_requested": True}, False),
    "a-path-the-user-typed": ({"user_paths": {"/data/street_poles.csv"}}, False),
    "a-url-a-card-verified": ({"verified_urls": {"https://data.example.org/poles.csv": {"status": "verified"}}}, False),
    "values-the-user-typed": ({"user_messages": ("Use these: Loop 2450, Pilsen 1500, Hyde Park 1700",)}, False),
    "a-saved-key": ({"secrets": "city"}, False),
}


def _the_user_says(h, words: str) -> None:
    """The user says *words* in the Dataflow Builder's chat, which answers,
    as a chat turn keeps them: the plan's chat, whose messages a build's
    rounds read. That turn's own model call is not this test's."""
    session_id = (attachments.get_attachment(h.spec(), h.att) or {}).get("sessionId")
    sessions.append_turns(h.ukey, h.pid, session_id, h.att, [
        sessions.make_turn("user", words), sessions.make_turn("agent", "I will use made-up data where none exists."),
    ])


def _a_context_holding(source: str):
    """The round's grounding context that holds the source *source* of
    :data:`SOURCES`, and nothing else."""
    from utk_curio.backend.app.agents.application import source_grounding

    fields, _holds = SOURCES[source]
    if "secrets" in fields:
        fields = {"secrets": {"city": source_grounding.SecretRef("city", "data.cityofchicago.org")}}
    return source_grounding.GroundingContext(**fields)


class TestEverySourceTheCheckAcceptsGivesTheRounds:
    """The hold sees every source the round's check accepts beside a dataset
    tied to the loader: made-up data the user asked for in the chat that
    asked, a path the user typed, a URL a card there verified, a number the
    user typed there, which the check lets inline data write, by the check's
    own rule (``source_grounding.added_values``), or a saved connection key.
    With any of them the rounds may pass, so they run, at most
    ``budgets.FOUND_NOTHING_MAX_ATTEMPTS`` of them, since such a source is
    often none of this loader's: when they fail, the loader waits for another
    search, as with no source, and the plan pauses there, saying both. With
    none they could not, so none runs. A goal naming a dataset no listing
    holds is none of them. Review of #1660, its second review and its answer,
    and of #1659 for the last."""

    @pytest.mark.parametrize("source", list(SOURCES))
    def test_the_hold_stands_only_when_the_context_holds_no_source_the_check_accepts(self, source):
        from utk_curio.backend.app.agents.application.turns import grounding

        node = {"id": "n1", "goal": "load the street poles"}
        assert grounding._nothing_tied_to(node, _a_context_holding(source), texts=("map the street poles",)) is (
            SOURCES[source][1]
        )

    @pytest.mark.parametrize("source", list(SOURCES))
    def test_another_source_gets_the_loader_three_rounds_at_most_and_none_gets_it_none(self, source):
        """The rounds a loader gets once its Finder found nothing usable: the
        few of ``FOUND_NOTHING_MAX_ATTEMPTS`` on another source, none with no
        source; a dataset tied to it keeps its whole budget (None)."""
        from utk_curio.backend.app.agents.application import source_grounding
        from utk_curio.backend.app.agents.application.solve import budgets
        from utk_curio.backend.app.agents.application.turns import grounding

        assert budgets.FOUND_NOTHING_MAX_ATTEMPTS == 3
        node = {"id": "n1", "goal": "load the street poles"}
        expected = 0 if SOURCES[source][1] else budgets.FOUND_NOTHING_MAX_ATTEMPTS
        assert grounding._rounds_at_most(node, _a_context_holding(source), texts=()) == expected
        tied = source_grounding.CatalogRef("data.poles", "Street poles", "csv", "", installed=False)
        ctx = _a_context_holding(source)
        ctx.catalog_ids = {"data.poles": tied}
        assert grounding._rounds_at_most(node, ctx, texts=()) is None

    def test_a_pasted_csv_of_counts_gives_the_loader_rounds_that_build_it_inline(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The user pastes the counts the loader is to hold, as a CSV, in the
        Dataflow Builder's chat. Its Finder finds nothing usable, and its
        first round builds it inline from them, which the check accepts.
        On the head the second review read, the rule read no CSV, so no round
        ran, and the build paused."""
        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, message=f"plan it, from these counts:\n{PASTED_CSV}",
                     discover_replies=[EMPTY], dl_replies=[PASTED_CSV_LOADER])
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 1, 3), (_asked(h, before), done.get("reason"))
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == PASTED_CSV_LOADER

    @pytest.mark.parametrize("source", ["years-in-the-chat", "a-saved-key"])
    def test_another_source_that_is_not_the_loaders_costs_three_rounds_then_the_search_pause(
        self, client, user_and_token, tmp_curio, monkeypatch, source
    ):
        """Years the user wrote in the Dataflow Builder's chat ("Compare 2019
        with 2023"), or a saved connection key and nothing else, are sources
        the check accepts, so the loader gets its rounds; none of them is its
        data, so each is refused. After three of them, at the shipped budget
        of 40 attempts, the loader waits for another search, and the plan
        pauses there, saying both: 4 model calls where the head the second
        review read made 41. The next build, that source still there, runs the
        three again, asks the Finder nothing, and pauses so again. On the head
        the answer to that review read, the plan paused on the loader's
        failure ("validation failed")."""
        from utk_curio.backend.app.users.connection_keys import default_store

        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        message = "Compare 2019 with 2023" if source == "years-in-the-chat" else "plan it"
        if source == "a-saved-key":
            default_store().put(str(user.id), "city", "data.cityofchicago.org", "not-a-real-key", "query:key")
        h = _Harness(client, user, token, monkeypatch, message=message, discover_replies=[EMPTY], dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 3, 4), (_asked(h, before), done.get("reason"))
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert reason.get("message") == f"Load boundaries needs a source: {FOUND_NOTHING_AFTER_ROUNDS}", reason
        assert _plan_session(h)["nodeStates"] == {"load": SEARCH, "stats": "created"}
        assert _said_in(h, h.att, "found no usable source") == [
            f"**Load boundaries** needs a source: {FOUND_NOTHING_AFTER_ROUNDS}."
        ]
        assert h.node_content(h.load) == ""
        before = len(h.model_calls)
        again = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 6, 3), (_asked(h, before), again.get("reason"))
        assert (again.get("reason") or {}).get("message") == reason.get("message"), again
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        assert h.node_content(h.load) == ""

    def test_three_rounds_that_build_the_loader_mark_no_wait(self, client, user_and_token, tmp_curio, monkeypatch):
        """The same years, and the loader's third round, the last of the
        three, builds it inline from them, which the check accepts: the
        loader is built, its Finder's record marks no wait, and the plan
        goes on to its end."""
        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, message="Compare 2019 with 2023", discover_replies=[EMPTY],
                     dl_replies=[*INVENTED[:2], YEARS_LOADER])
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 3, 5), (_asked(h, before), done.get("reason"))
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == YEARS_LOADER
        assert _plan_session(h)["nodeStates"]["load"] == "approved"
        assert dr.source_wait(dr.source_record(h.spec(), h.load)) is None

    def test_solve_this_node_after_its_three_rounds_failed_says_both(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Solve this node of the loader, with a saved connection key and
        nothing else in reach: its three rounds are refused, and it waits for
        another search, its chat saying both. Its rounds were generated, so
        it says that nothing was written."""
        from utk_curio.backend.app.users.connection_keys import default_store

        _the_shipped_cap(monkeypatch)
        user, token = user_and_token
        default_store().put(str(user.id), "city", "data.cityofchicago.org", "not-a-real-key", "query:key")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        builder = h.node_builder_attachment_id()
        before = len(h.model_calls)
        done = _solve_this_node(h, builder)
        assert _asked(h, before) == (1, 3, 4), (_asked(h, before), done.get("evidence"))
        assert (done.get("verdict"), done.get("rounds"), done.get("sourceWait")) == ("awaiting-source", 3, "search"), done
        assert _said_in(h, builder, "found no usable source") == [
            f"Awaiting a source for 'Load boundaries': {FOUND_NOTHING_AFTER_ROUNDS}. Nothing was written."
        ]
        assert h.node_content(h.load) == ""

    def test_a_goal_naming_a_dataset_that_exists_nowhere_runs_no_round_and_pauses(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's goal names a dataset id no Data Catalog listing
        holds: it grounds nothing, and the round's check refuses a read of
        it, so once the Finder finds nothing no round could pass. None runs,
        and the build pauses on the loader."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, goal=f"load the community area boundaries, dataset {NOWHERE}",
                     discover_replies=[EMPTY], dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 0, 1), (_asked(h, before), done.get("reason"))
        assert h.exec_payloads == []
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert reason.get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", reason

    def test_synthetic_data_asked_for_in_the_builders_chat_gives_the_loader_its_rounds(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The user asked the Dataflow Builder for the plan and for made-up
        data where none exists. The loader's Finder finds nothing usable, and
        its rounds build it inline, as on main: the check accepts made-up
        data the user asked for. On the head this review read, no round ran,
        and the build paused."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, message=f"plan it, and {SYNTHETIC}",
                     discover_replies=[EMPTY], dl_replies=INVENTED)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 1, 3), (_asked(h, before), done.get("reason"))
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == INVENTED[0]

    def test_synthetic_data_asked_for_after_the_pause_gives_the_next_build_its_rounds(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The build paused on the loader, whose Finder found nothing usable,
        and the user then asks for made-up data in the Dataflow Builder's
        chat. The next build gives the loader its rounds, which build it
        inline, with no new ask of its Finder and no pause: the wait is no
        dead end that asks no model."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED)
        first = h.simulate("auto")[-1][1]
        assert (first.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", first
        _the_user_says(h, SYNTHETIC)
        before = len(h.model_calls)
        done = h.simulate("auto")[-1][1]
        assert _asked(h, before) == (1, 1, 2), (_asked(h, before), done.get("reason"))
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == INVENTED[0]
        assert _plan_session(h).get("pauseReason") is None


# ── 8. The record a Finder that found nothing leaves ─────────────────────────


def _a_finder_holding(record: dict | None) -> dict:
    """A dataflow of one loader, ``n1``, and its Dataset Finder, ``finder``,
    whose record is *record*."""
    finder = {"attachmentId": "finder", "coord": DF, "target": {"kind": "node", "targetId": "n1"}, "revision": 1}
    if record is not None:
        finder[dr.RECORD_KEY] = record
    return {"dataflow": {"nodes": [{"id": "n1", "type": "curio.builtin/data-loading", "content": ""}],
                         "edges": [], "agentAttachments": [finder]}}


class TestTheRecordOfAFinderThatFoundNothing:
    """``dataset_resolution.mark_found_nothing``, as a Solve's write runs it
    on the dataflow as it is now, after the Finder's run: what came while the
    Finder ran stands, and every chat that asked stays an asker."""

    @pytest.mark.parametrize("status", [dr.STATE_RESOLVED, dr.STATE_CANDIDATES_PENDING, dr.STATE_AWAITING_INSTALL])
    def test_a_pick_or_candidates_that_came_while_the_finder_ran_are_never_written_over(self, status):
        record = {"status": status, "discoveryId": "card-1", "askers": ["chat-a"], "askedBy": "chat-a"}
        spec = _a_finder_holding(json.loads(json.dumps(record)))
        assert dr.mark_found_nothing(spec, "finder", detail="nothing usable", listed=set(), asked_by="chat-b") is None
        finder = attachments.get_attachment(spec, "finder")
        assert (finder[dr.RECORD_KEY], finder["revision"]) == (record, 1)

    def test_a_card_the_record_named_before_the_ask_stays_named(self):
        spec = _a_finder_holding({"status": dr.STATE_NOT_NEEDED, "skippedBecause": "a path", "discoveryId": "older-card"})
        state = dr.mark_found_nothing(spec, "finder", detail="nothing usable", listed=set(), asked_by="chat-b")
        assert (state["status"], state["discoveryId"]) == (dr.STATE_FOUND_NOTHING, "older-card"), state

    def test_a_chat_that_asked_before_stays_an_asker_beside_the_one_that_asks_now(self):
        """Two chats' Solves reach the loader at once, and each Finder run
        finds nothing: the second write keeps the first chat among the
        askers, so the next card reaches both."""
        spec = _a_finder_holding({"status": dr.STATE_FOUND_NOTHING, "detail": "nothing usable",
                                  "askers": ["chat-a"], "askedBy": "chat-a"})
        state = dr.mark_found_nothing(spec, "finder", detail="nothing usable", listed=set(), asked_by="chat-b")
        assert dr.askers_of(state) == ["chat-a", "chat-b"], state

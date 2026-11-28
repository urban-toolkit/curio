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

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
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
#: A valid candidates block with no candidate in it.
EMPTY = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: The loader's code in each of the dev check's rounds: data written inline,
#: a new table each round, which no source gives.
INVENTED = [
    "import pandas as pd\n"
    f"return pd.DataFrame({{'gauge': ['river'], 'peak_depth_m': [{1 + round / 10:.1f}]}})"
    for round in range(40)
]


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
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-source"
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

    @pytest.mark.parametrize("reply", [
        "No source covers that.",
        EMPTY,
        "Here.\n```curio.v1\n" + EMPTY + "\n```",
        'An aside.\n```json\n{"answer": "no datasets"}\n```',
    ], ids=["prose", "bare-block", "fenced-block", "other-json"])
    def test_a_reply_whose_block_parses_or_that_holds_none_names_nothing(self, reply):
        """Prose, a block that parses, and JSON that names no candidates are
        no block that fails to parse: the Finder is not asked again for them."""
        from utk_curio.backend.app.agents.application.turns import delegates

        assert delegates._candidates_block_error(reply) is None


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
        assert _plan_session(h)["nodeStates"] == {"load": "awaiting-source", "stats": "created"}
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
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-source"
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
        a block that does not parse), and no pass writes a round. Every other
        model call is the dependent node's own, which a Solve writes in each
        pass while its upstream waits, as for any loader that waits."""
        user, token = user_and_token
        replies, asks = _finder_says(user, said)
        h = _Harness(client, user, token, monkeypatch, discover_replies=replies, dl_replies=INVENTED)
        before = len(h.model_calls)
        body = h.solve()
        load = body["results"][h.load]
        dependents = [call for call in h.model_calls[before:] if f'"nodeId": "{h.stats}"' in (call or "")]
        assert _asked(h, before) == (asks, 0, asks + len(dependents)), (_asked(h, before), len(dependents), load)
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
            "load_10": "awaiting-source", "load_50": "awaiting-source", "both": "created",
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
        assert (states["load_10"], states["load_50"]) == ("awaiting-source", "approved"), states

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


# ── 4. The way on the reason names ───────────────────────────────────────────


def _another_search_offers(h, card_id: str, dataset_id: str) -> None:
    """The user asks the loader's Dataset Finder for another search in its
    chat, and its reply offers the card *card_id* of *dataset_id* there, as a
    chat reply's card is offered (``turn_loop`` then ``offer_from_chat``)."""
    node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
    finder = h.finder_attachment_id()
    card = {"type": "datasetCandidates", "discoveryId": card_id, "lanes": {"external": [], "catalog": [{
        "datasetId": dataset_id, "name": "Peak depths", "sourceType": "catalog", "installed": False,
        "fit": {"score": 95, "rationale": "the gauge's peak depth"},
    }]}}
    dr._append_candidates_turn(h.ukey, h.pid, finder, node, card, 1)
    dr.offer_from_chat(h.ukey, h.pid, finder, card)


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

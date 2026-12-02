"""Step 5.24 of the agent chat plan, item 4: a pick names what it picked.

The batched dev check of 11-30 (ci-reports/batch-dev-1130/SUMMARY.md, side
finding 4) found that after a pick on a loader's card the loader's Data widget
and its goal still named the old id, while its code loaded the pick. A pick is
the loader's source (#1670's tie), so the pick now names the picked dataset on
the loader, in the same write that records the pick: one change, whose record
keeps what the loader holds with the pick on it.

What gives way to the pick is what sent the loader to its card: the ids it
names that the asker's listing holds none of (#1673's rule), or, when it names
none of those, the one id it names. A dataset of the listing it names beside
them stays, in its goal and in a widget of its own. The loader's one Data
widget takes the pick whatever it held, and several picks for as many widgets
go one to each.

A pick whose download outlasted the pick's wait names no dataset yet: its
landing names it in place of what the pick replaced
(``dataset_resolution.settle_acquisitions``), unless the user changed the
loader's code or widgets since, and an id the user wrote into its goal since
stays. Beside a catalog pick, for two widgets, each pick lands on its own
widget, the download once it lands (step 5.30).

Fewer picks than such widgets go one to each as well, in the order picked,
and a widget no pick is left for keeps what it holds, its goal word with it;
two widgets that hold the same id each take their own pick, and the goal's
one word for it names what both hold (step 5.33).

The picks no widget takes are named in the goal after the last widget's
dataset, as the loader's one widget's goal word names every pick, at the pick
and after a download fails alike; a goal that writes a shared id once for
each of its widgets names each widget's own pick in its place; and an id
reads one way with its version or without in every reading of a pick (step
5.36).

A widget takes a pick no other Data widget holds, at the pick as after a
download fails (step 5.39). Once there is none, a widget of several takes a
pick that a widget beside them holds before it keeps an id no listing holds
(step 5.41).

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _in_the_dataflow,
    _pick_on,
    _reads,
    _source_picks,
)
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _catalog_candidates
from utk_curio.backend.tests.test_agents.test_no_dataset_swap import INTENT, TYPO, _the_loader_names

#: The Discovery Catalog source a landed download's pick names.
CHICAGO = "source.cityofchicago.data-portal@1"
#: A dataset of the asker's listing.
LISTED = "imported.xc0c1c2c3c4c5"
#: The dataset a pick names.
PICK = "imported.xb1b2b3b4b5b6"
#: The dataset a pick's download lands as.
LANDED = "imported.xa1a2a3a4a5a6"
#: Another id no listing holds.
OTHER = "imported.x0a1b2c3d4e6f"


def _loader(spec: dict, node_id: str) -> dict:
    return next(n for n in spec["dataflow"]["nodes"] if n.get("id") == node_id)


def _writes_of(monkeypatch, node_id: str) -> list[dict]:
    """Every write of the dataflow from now on, as what it writes of the
    loader *node_id*: its goal and the ids its dataset widgets hold, and its
    Dataset Finder's record's status; filled as the writes come."""
    write = dataflow_docs.write
    seen: list[dict] = []

    def _write(user_key, project_id, spec, *args, **kwargs):
        node = next((n for n in (spec.get("dataflow") or {}).get("nodes") or [] if n.get("id") == node_id), {})
        record = dr.source_record(spec, node_id) or {}
        seen.append({"goal": node.get("goal"), "widgets": dataset_widget_ids(node), "status": record.get("status")})
        return write(user_key, project_id, spec, *args, **kwargs)

    monkeypatch.setattr(dataflow_docs, "write", _write)
    return seen


def _spec(goal: str, widgets=()) -> dict:
    """A dataflow of one loader, ``n1``, with *goal* and a dataset widget for
    each ``(name, id)`` of *widgets*, and its Dataset Finder, ``f1``, which
    has recorded no pick yet."""
    node: dict = {"id": "n1", "goal": goal}
    if widgets:
        node["metadata"] = {"widgets": [
            {"type": "dataset", "name": name, "label": name, "default": "", "value": value} for name, value in widgets
        ]}
    return {"dataflow": {"nodes": [node], "agentAttachments": [{
        "attachmentId": "f1", "coord": "agent.curio.dataset-finder@1", "target": {"kind": "node", "targetId": "n1"},
    }]}}


def _catalog_pick(dataset_id: str) -> dict:
    """A pick of the Data Catalog dataset *dataset_id*, which the dataflow holds."""
    return {"lane": "catalog", "datasetId": dataset_id, "name": dataset_id, "sourceType": "catalog", "installed": True}


def _downloading(resource: str) -> dict:
    """A pick of a portal's *resource*, whose download outlasted the pick's wait."""
    return dr.acquiring_pick({"name": resource, "sourceId": CHICAGO, "resourceId": resource}, f"job-{resource}")


class TestAPickNamesWhatItPicked:
    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    @pytest.mark.parametrize("where", ["widget", "goal", "both"])
    def test_the_pick_sets_the_widget_and_the_goals_id_to_the_picked_dataset_as_one_change(
        self, client, user_and_token, tmp_curio, monkeypatch, where
    ):
        """The loader's Data widget, its goal or both name an id no listing
        holds, the dataflow lists L, and the Finder's card offers L. The pick
        of L sets the widget to L and the id the goal writes to L, and leaves
        the goal's other words as they were, in the one write that records
        the pick. The record keeps what the loader holds with the pick on it,
        so nothing reads the widget as the user's change since the pick."""
        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch,
                     discover_replies=[_catalog_candidates((listed, "Bilby counts", 90))],
                     dl_replies=[_reads(listed)])
        _in_the_dataflow(h, listed)
        _the_loader_names(h, h.ukey, widget=TYPO if where != "goal" else None,
                          goal=INTENT.format(id=TYPO) if where != "widget" else None)
        h.simulate("auto")
        (card,) = _source_picks(h, h.att)
        writes = _writes_of(monkeypatch, h.load)
        picked = _pick_on(h, card["finderAttachmentId"], card.get("discoveryId"), [{"lane": "catalog", "key": listed}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        node = _loader(h.spec(), h.load)
        if where != "goal":
            assert dataset_widget_ids(node) == [listed], node.get("metadata")
        if where != "widget":
            assert node.get("goal") == INTENT.format(id=listed), node.get("goal")
        assert TYPO not in json.dumps(node), node
        # One change: the first write that records the pick is the first write
        # that names the pick on the loader, and no write before it changed
        # the loader.
        recorded = [at for at, written in enumerate(writes)
                    if written["status"] in (dr.STATE_RESOLVED, dr.STATE_AWAITING_INSTALL)]
        named = [at for at, written in enumerate(writes)
                 if TYPO not in json.dumps(written) and (written["widgets"] or written["goal"])]
        assert recorded and named and named[0] == recorded[0], writes
        assert all(TYPO in json.dumps(written) for written in writes[:named[0]]), writes
        record = dr.source_record(h.spec(), h.load) or {}
        assert (record.get("held") or {}).get("datasets") == dataset_widget_ids(node), record.get("held")

    def test_only_the_id_that_sent_the_loader_to_its_card_gives_way_each_as_a_whole_word(self):
        """The goal writes an id no listing holds at the end of a sentence, a
        dataset of the asker's listing whose id begins with that id, and a
        URL that holds it. The pick renames the first alone, keeping the
        sentence's period, and leaves the listed dataset and the URL as they
        were."""
        listed = f"{TYPO}9"
        url = f"https://data.example.org/{TYPO}/rows.csv"
        spec = _spec(f"Load {TYPO}. Compare with {listed}, not with {url}.")
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing={listed})
        assert _loader(spec, "n1")["goal"] == f"Load {PICK}. Compare with {listed}, not with {url}."

    def test_a_dataset_of_the_listing_the_loader_names_beside_it_stays_in_its_widget_and_its_goal(self):
        """The review's case: the loader names an id no listing holds and a
        dataset of the listing, each in a widget of its own and in its goal.
        Only the first gives way to the pick."""
        spec = _spec(f"Load {TYPO} and compare it with {LISTED}", widgets=[("data", TYPO), ("other", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing={LISTED})
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [PICK, LISTED], node["metadata"]
        assert node["goal"] == f"Load {PICK} and compare it with {LISTED}", node["goal"]

    def test_a_loader_naming_one_dataset_of_the_listing_takes_the_pick_in_its_place(self):
        """A card reached through the Finder's own chat, or rounds refused for
        their source, for a loader that names one dataset, which the listing
        holds: the pick takes its place."""
        spec = _spec(f"Load {LISTED}", widgets=[("data", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing={LISTED})
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [PICK] and node["goal"] == f"Load {PICK}", node

    def test_two_datasets_picked_for_two_widgets_go_one_to_each(self):
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(LANDED)], listing=set())
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [PICK, LANDED], node["metadata"]
        assert node["goal"] == f"Load {PICK} and {LANDED}", node["goal"]

    def test_a_pick_that_names_no_dataset_yet_changes_nothing(self):
        """A pick whose download still runs names no dataset, so the loader
        keeps what it names until its landing."""
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a")], listing=set())
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [TYPO] and node["goal"] == INTENT.format(id=TYPO), node


class TestADownloadThatLandsNamesItself:
    """A pick whose download outlasted the pick's wait names no dataset when it
    is recorded; when the download lands, the dataset it landed as is named
    on the loader in place of what the pick replaced, in the settle's one
    write, unless the user changed the loader since."""

    def test_the_landed_dataset_is_named_on_the_loader(self):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a")], listing=set())
        changed = dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        assert changed == ["f1"]
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [LANDED], node["metadata"]
        assert node["goal"] == INTENT.format(id=LANDED), node["goal"]

    def test_while_another_pick_still_waits_the_record_keeps_what_the_loader_holds_now(self):
        """The other pick still downloads, so the loader waits: what the
        record keeps of the loader holds the landed dataset, so the widget the
        landing set reads as no change of the user's since."""
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _downloading("b")], listing=set())
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        record = dr.source_record(spec, "n1")
        assert record["status"] == dr.STATE_AWAITING_INSTALL
        kept = dr.held_while_waiting(record) or {}
        assert kept.get("datasets") == [LANDED], record.get("held")
        assert dr.held_since(kept, _loader(spec, "n1")).datasets == frozenset()

    def test_a_loader_whose_widget_the_user_changed_since_the_pick_keeps_what_the_user_gave_it(self):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a")], listing=set())
        _loader(spec, "n1")["metadata"]["widgets"][0]["value"] = LISTED
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [LISTED], node["metadata"]
        assert node["goal"] == INTENT.format(id=TYPO), node["goal"]

    def test_an_id_the_user_wrote_into_the_goal_since_the_pick_stays(self):
        """The review's sequence: the user rewrote the goal to name another
        id while the download ran. The landing names its dataset on the
        widget, and leaves the goal as the user wrote it."""
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a")], listing=set())
        _loader(spec, "n1")["goal"] = INTENT.format(id=OTHER)
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [LANDED], node["metadata"]
        assert node["goal"] == INTENT.format(id=OTHER), node["goal"]


def _held(node: dict) -> list:
    """What each of *node*'s Data widgets holds, in their order."""
    return [widget.get("value") for widget in node["metadata"]["widgets"]]


class TestTwoWidgetsTwoPicks:
    """Step 5.30 of the agent chat plan, item 2: a loader whose two Data
    widgets each hold an id no listing holds, and two picks on its card, one
    of a dataset of the Data Catalog and one of a row whose download outlasted
    the pick's wait. The picks pair with the widgets in the order they were
    picked, the download among them: the catalog pick lands on its own widget
    at once, and the dataset the download lands as is named on the other once
    it lands, in the widget and in the goal."""

    @pytest.mark.parametrize("order", ["download first", "catalog first"])
    def test_the_catalog_pick_lands_on_its_own_widget_alone(self, order):
        """The widget the download pairs with keeps its id until the download
        lands, and so does the goal's word for it."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        picks = [_downloading("a"), _catalog_pick(PICK)]
        if order == "catalog first":
            picks.reverse()
        dr.record_selection(spec, "f1", picks, listing=set())
        node = _loader(spec, "n1")
        waits, takes = (TYPO, OTHER) if order == "download first" else (OTHER, TYPO)
        held = {TYPO: _held(node)[0], OTHER: _held(node)[1]}
        assert held == {waits: waits, takes: PICK}, held
        assert node["goal"] == f"Load {TYPO} and {OTHER}".replace(takes, PICK), node["goal"]

    @pytest.mark.parametrize("order", ["download first", "catalog first"])
    def test_the_download_names_the_dataset_it_landed_as_on_its_own_widget(self, order):
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        picks = [_downloading("a"), _catalog_pick(PICK)]
        if order == "catalog first":
            picks.reverse()
        dr.record_selection(spec, "f1", picks, listing=set())
        changed = dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        assert changed == ["f1"]
        node = _loader(spec, "n1")
        named = [LANDED, PICK] if order == "download first" else [PICK, LANDED]
        assert _held(node) == named, node["metadata"]
        assert node["goal"] == f"Load {named[0]} and {named[1]}", node["goal"]
        record = dr.source_record(spec, "n1")
        assert record["status"] == dr.STATE_RESOLVED, record
        assert (record.get("held") or {}).get("datasets") == named, record.get("held")


#: Two more datasets a pick names.
PICK2 = "imported.xd1d2d3d4d5d6"
PICK3 = "imported.xe1e2e3e4e5e6"
#: The dataset another pick's download lands as.
LANDED2 = "imported.xf1f2f3f4f5f6"
#: A third id no listing holds.
THIRD = "imported.x0f0e0d0c0b0a"


class TestMorePicksThanWidgets:
    """From the review of step 5.30: picks pair with the Data widgets that
    hold what sent the loader to its card in the order they were picked while
    there are picks enough, so a download among them names its own widget,
    and no widget takes another's pick. Step 5.36: the pick no widget takes is
    named in the goal after the last widget's dataset, once no download runs
    that, failing, would give it to the widget that waited for it."""

    def test_a_download_first_of_three_picks_for_two_widgets_lands_on_the_first(self):
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK), _catalog_pick(PICK2)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([TYPO, PICK], f"Load {TYPO} and {OTHER}"), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED, PICK], f"Load {LANDED} and {PICK} and {PICK2}"), node

    def test_three_datasets_picked_for_two_widgets_go_one_to_each_in_the_order_picked(self):
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK2), _catalog_pick(PICK), _catalog_pick(PICK3)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK2, PICK], f"Load {PICK2} and {PICK} and {PICK3}"), node

    def test_a_dataset_two_picks_name_counts_once(self):
        """From the delta review: a pick of a Data Catalog dataset, a pick of
        a row whose download had landed as that same dataset before the pick,
        and another dataset, for two widgets: the widgets take the two
        datasets, as on main, never the same one twice."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        landed_before = dr.acquired_pick({"name": "a", "sourceId": CHICAGO, "resourceId": "a"}, PICK)
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), landed_before, _catalog_pick(PICK2)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {PICK2}"), node


class TestADownloadThatFailsAfterThePick:
    """From the review of step 5.30: a pick whose download fails after the
    pick's wait is no pick of the loader any more, so what waited for it is
    named by the picks left: the loader's one Data widget takes the first of
    them; among several widgets, the one that waited for it takes one that
    no other widget holds or waits for, else keeps its id (step 5.33), and
    every other widget keeps its own; and the goal's word for what the pick
    replaced gives way to them once nothing downloads."""

    @pytest.mark.parametrize("order", ["download first", "catalog first"])
    def test_the_loaders_one_widget_and_its_goal_name_the_pick_left(self, order):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        picks = [_downloading("a"), _catalog_pick(PICK)]
        if order == "catalog first":
            picks.reverse()
        dr.record_selection(spec, "f1", picks, listing=set())
        assert dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"}) == ["f1"]
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK], INTENT.format(id=PICK)), node
        record = dr.source_record(spec, "n1")
        assert record["status"] == dr.STATE_RESOLVED, record
        assert (record.get("held") or {}).get("datasets") == [PICK], record.get("held")

    def test_a_goal_with_no_widget_names_the_pick_left(self):
        spec = _spec(INTENT.format(id=TYPO))
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        assert _loader(spec, "n1")["goal"] == INTENT.format(id=PICK)

    def test_one_download_landed_and_one_failed_name_the_landed_one(self):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _downloading("b")], listing=set())
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        dr.settle_failed_downloads(spec, {"job-b": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED], INTENT.format(id=LANDED)), node

    @pytest.mark.parametrize("order", ["download first", "download second"])
    def test_a_widget_whose_download_failed_takes_a_pick_no_widget_holds(self, order):
        """From the delta review: two widgets and three picks, a download
        among them, which fails. The widget the download paired with takes the
        pick left that neither widget holds, never the one the other widget
        took, and the goal names what each widget holds."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        picks = [_downloading("a"), _catalog_pick(PICK), _catalog_pick(PICK2)]
        if order == "download second":
            picks[0], picks[1] = picks[1], picks[0]
        dr.record_selection(spec, "f1", picks, listing=set())
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        held = _held(node)
        assert sorted(held) == sorted([PICK, PICK2]), node["metadata"]
        assert node["goal"] == f"Load {held[0]} and {held[1]}", node["goal"]

    @pytest.mark.parametrize("picks", ["three downloads", "a download, a dataset, a download"])
    def test_widgets_whose_picks_live_keep_them_when_another_download_fails(self, picks):
        """From the second delta review: three widgets, one pick each in the
        order picked, and the first pick's download fails while the others
        still run. Each widget whose own pick lives keeps it, its download's
        dataset once it lands; the widget whose download failed keeps its id,
        since every pick left is another widget's (step 5.33: a widget with
        no pick of its own keeps what it holds); and the goal's word for each
        widget names what it holds."""
        spec = _spec(f"Load {TYPO} and {OTHER} and {THIRD}",
                     widgets=[("data", TYPO), ("more", OTHER), ("third", THIRD)])
        second = _downloading("b") if picks == "three downloads" else _catalog_pick(PICK)
        third = _downloading("c") if picks == "three downloads" else _downloading("b")
        dr.record_selection(spec, "f1", [_downloading("a"), second, third], listing=set())
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        dr.settle_acquisitions(spec, {(CHICAGO, "b"): LANDED, (CHICAGO, "c"): LANDED2})
        held = _held(_loader(spec, "n1"))
        own = [LANDED, LANDED2] if picks == "three downloads" else [PICK, LANDED]
        assert held[1:] == own, held
        assert held[0] == TYPO, held
        assert _loader(spec, "n1")["goal"] == f"Load {held[0]} and {held[1]} and {held[2]}"

    def test_a_loader_the_user_changed_since_the_pick_keeps_what_the_user_gave_it(self):
        """Guard: as a landing does, a failure names nothing on a loader whose
        Data widget the user changed since the pick."""
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        _loader(spec, "n1")["metadata"]["widgets"][0]["value"] = LISTED
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert _held(node) == [LISTED], node["metadata"]


class TestFewerPicksThanWidgets:
    """Step 5.33 of the agent chat plan, from #1693's review: with fewer picks
    than the Data widgets that hold what sent the loader to its card, every
    such widget took the first pick, and each goal word for what they held
    named every pick. Each pick now lands on its own widget, in the order
    picked, as with picks enough; a widget no pick is left for keeps what it
    holds; and each goal word names what its own widget holds."""

    @pytest.mark.parametrize("case", ["one pick, two widgets", "two picks, three widgets"])
    def test_each_pick_lands_on_its_own_widget_and_the_rest_keep_theirs(self, case):
        ids = [TYPO, OTHER] if case == "one pick, two widgets" else [TYPO, OTHER, THIRD]
        picks = [PICK] if case == "one pick, two widgets" else [PICK, PICK2]
        spec = _spec("Load " + " and ".join(ids), widgets=list(zip(("data", "more", "third"), ids)))
        dr.record_selection(spec, "f1", [_catalog_pick(pick) for pick in picks], listing=set())
        node = _loader(spec, "n1")
        named = picks + ids[len(picks):]
        assert _held(node) == named, node["metadata"]
        assert node["goal"] == "Load " + " and ".join(named), node["goal"]

    def test_a_download_among_fewer_picks_names_its_own_widget_once_it_lands(self):
        """Two picks for three widgets, the first a download that outlasted
        the pick's wait: the catalog pick lands on the second widget at once,
        the first waits for its download, and the third keeps its id; each
        goal word follows its widget."""
        spec = _spec(f"Load {TYPO} and {OTHER} and {THIRD}",
                     widgets=[("data", TYPO), ("more", OTHER), ("third", THIRD)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([TYPO, PICK, THIRD], f"Load {TYPO} and {PICK} and {THIRD}"), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED, PICK, THIRD], f"Load {LANDED} and {PICK} and {THIRD}"), node

    @pytest.mark.parametrize("order", ["download first", "download second"])
    def test_a_widget_whose_download_failed_keeps_its_id_when_every_pick_left_is_anothers(self, order):
        """Two picks for two widgets, one a download that fails after the
        pick: the one pick left is the other widget's, so the widget that
        waited for the download keeps its id, and so does its goal word."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        picks = [_downloading("a"), _catalog_pick(PICK)]
        if order == "download second":
            picks.reverse()
        dr.record_selection(spec, "f1", picks, listing=set())
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        named = [TYPO, PICK] if order == "download first" else [PICK, OTHER]
        assert (_held(node), node["goal"]) == (named, f"Load {named[0]} and {named[1]}"), node


class TestTwoWidgetsHoldingOneId:
    """Step 5.33 of the agent chat plan, from #1693's review: two Data widgets
    that hold the same replaced id share its one goal word, which took the
    pick of the last of them alone. Each widget takes its own pick, and the
    word names what each of them holds, each dataset once, in the widgets'
    order, once neither waits for a download."""

    def test_the_shared_word_names_each_widgets_own_pick(self):
        spec = _spec(f"Load {TYPO}", widgets=[("data", TYPO), ("more", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {PICK2}"), node

    def test_the_shared_word_waits_for_a_download_then_names_both(self):
        """The first widget's pick is a download that outlasted the pick's
        wait: the word keeps the id until it lands, then names both widgets'
        datasets."""
        spec = _spec(f"Load {TYPO}", widgets=[("data", TYPO), ("more", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([TYPO, PICK], f"Load {TYPO}"), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED, PICK], f"Load {LANDED} and {PICK}"), node

    def test_one_pick_lands_on_the_first_and_the_word_keeps_the_id_the_other_still_holds(self):
        """One pick for two widgets that hold the same id: the first takes
        it, the second keeps the id, and the word names both."""
        spec = _spec(f"Load {TYPO}", widgets=[("data", TYPO), ("more", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, TYPO], f"Load {PICK} and {TYPO}"), node

    def test_a_word_a_widget_keeps_the_id_of_is_renamed_once(self):
        """From this step's review: the word for an id one widget took a pick
        for and another keeps still writes the id once renamed, so it waits
        until no download of the pick runs, and a later landing does not
        rename it again."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER), ("third", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _downloading("a")], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, OTHER, TYPO], f"Load {TYPO} and {OTHER}"), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, LANDED, TYPO], f"Load {PICK} and {TYPO} and {LANDED}"), node


class TestAVersionedId:
    """From this step's review: a Data widget may hold a replaced id with a
    version written after it (``@1``), which the goal writes so or bare. A
    pick read the widget's id as written and the goal's word as bare, so the
    goal's word gave way to every pick before the widget's own was read: on
    main with picks enough, each word named every pick, and with fewer picks
    a word whose widget kept its id named a pick. Each word now follows its
    widgets whichever way either writes the id."""

    @pytest.mark.parametrize("case", ["picks enough", "fewer picks", "a shared id, more picks"])
    @pytest.mark.parametrize("goal", ["versioned", "bare"])
    def test_each_word_follows_its_widgets(self, case, goal):
        shared = case == "a shared id, more picks"
        ids = [f"{TYPO}@1", f"{TYPO}@1"] if shared else [f"{TYPO}@1", f"{OTHER}@1"]
        written = list(dict.fromkeys(ids if goal == "versioned" else [value.removesuffix("@1") for value in ids]))
        picks = {"picks enough": [PICK, PICK2], "fewer picks": [PICK], "a shared id, more picks": [PICK, PICK2, PICK3]}[case]
        spec = _spec("Load " + " and ".join(written), widgets=list(zip(("data", "more"), ids)))
        dr.record_selection(spec, "f1", [_catalog_pick(pick) for pick in picks], listing=set())
        node = _loader(spec, "n1")
        held = (picks + ids[len(picks):])[:2]
        if case == "picks enough":
            words = [PICK, PICK2]
        elif case == "fewer picks":
            words = [PICK, written[1]]
        else:
            # The third pick, which neither widget takes, after them (step 5.36).
            words = [f"{PICK} and {PICK2} and {PICK3}"]
        assert (_held(node), node["goal"]) == (held, "Load " + " and ".join(words)), node

    def test_an_id_kept_in_two_spellings_is_named_once(self):
        """From the delta review: three widgets hold one id, two of them kept
        in its two spellings, with its version and without, beside one pick.
        The first widget takes the pick, the others keep what they hold, and
        the goal's word names the pick and the id once, as the first widget
        that keeps it writes it."""
        spec = _spec(f"Load {TYPO}", widgets=[("data", f"{TYPO}@1"), ("more", TYPO), ("third", f"{TYPO}@1")])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, TYPO, f"{TYPO}@1"], f"Load {PICK} and {TYPO}"), node


class TestTheOneIdItNamesInTwoSpellings:
    """Step 5.36 of the agent chat plan, from #1698's review: a loader that
    names one dataset, which the listing holds, has its pick take that id's
    place (a card its Finder's own chat offered). That rule counted the id's
    spellings apart: with its version in the Data widget and in the goal with
    it or without, the loader named two ids, so the widget took the pick and
    the goal kept the id, and two widgets that held it in its two spellings
    took nothing. Spellings of one id are one id."""

    @pytest.mark.parametrize("goal", ["versioned", "bare"])
    def test_the_widget_and_the_goal_both_name_the_pick(self, goal):
        written = f"{LISTED}@1" if goal == "versioned" else LISTED
        spec = _spec(f"Load {written}", widgets=[("data", f"{LISTED}@1")])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing={LISTED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK], f"Load {PICK}"), node

    def test_two_widgets_that_hold_it_in_its_two_spellings_take_a_pick_each(self):
        spec = _spec(f"Load {LISTED}", widgets=[("data", f"{LISTED}@1"), ("more", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2)], listing={LISTED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {PICK2}"), node

    def test_a_pick_of_that_very_dataset_changes_nothing(self):
        """Guard, green on main: the pick names the dataset the loader names,
        in its other spelling. Nothing gives way, as the goal's reading has
        read it since step 5.33: the widget that writes it with its version
        keeps it so, and so do the goal and the other widget. It fails when the
        widgets' reading of a pick (``pick_plan``) reads the id as written."""
        spec = _spec(f"Load {LISTED}", widgets=[("data", f"{LISTED}@1"), ("more", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(LISTED)], listing={LISTED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([f"{LISTED}@1", LISTED], f"Load {LISTED}"), node


#: A goal that writes one id twice, once for each of two widgets that hold it.
TWICE = "Compare {} in 2020 with {} in 2021"


class TestAGoalThatWritesASharedIdTwice:
    """Step 5.36 of the agent chat plan, from #1698's review: two Data widgets
    hold one replaced id, and the goal writes it once for each of them. Each
    place named what both widgets hold. Now the goal's places pair with the
    widgets in order, as the picks do, when the goal writes the id as many
    times as widgets hold it: each place names its own widget's dataset, once
    neither waits for a download, and a widget that keeps the id keeps its
    place as the widget writes it."""

    def test_each_place_names_its_own_widgets_pick(self):
        spec = _spec(TWICE.format(TYPO, TYPO), widgets=[("before", TYPO), ("after", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], TWICE.format(PICK, PICK2)), node

    def test_the_places_wait_for_a_download_then_each_names_its_own(self):
        spec = _spec(TWICE.format(TYPO, TYPO), widgets=[("before", TYPO), ("after", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([TYPO, PICK], TWICE.format(TYPO, TYPO)), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED, PICK], TWICE.format(LANDED, PICK)), node

    def test_a_widget_no_pick_is_left_for_keeps_its_place(self):
        spec = _spec(TWICE.format(TYPO, TYPO), widgets=[("before", TYPO), ("after", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, TYPO], TWICE.format(PICK, TYPO)), node

    def test_places_that_do_not_pair_with_the_widgets_each_name_them_all(self):
        """Guard, green on main: three widgets hold the id and the goal writes
        it twice, so no place is a widget's own: each names what all three
        hold, as a word the goal writes once does."""
        spec = _spec(TWICE.format(TYPO, TYPO), widgets=[("a", TYPO), ("b", TYPO), ("c", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2), _catalog_pick(PICK3)],
                            listing=set())
        node = _loader(spec, "n1")
        every = f"{PICK} and {PICK2} and {PICK3}"
        assert (_held(node), node["goal"]) == ([PICK, PICK2, PICK3], TWICE.format(every, every)), node


#: A loader that loads an id no listing holds beside a dataset of the listing.
BESIDE = "Load {} and compare it with {}"


class TestTheOneWidgetOfSeveralThatHeldTheId:
    """Step 5.36 of the agent chat plan, from #1698's review: of the loader's
    two Data widgets, one holds what sent it to its card and the other a
    dataset of the listing. The first takes the first pick, and its goal
    word named every pick at the pick, but only its own widget's after
    another download failed (#1693's re-plan read the pair as several
    widgets that the picks went one to each of). Both moments follow the rule
    of the loader's one Data widget: its word names every pick, its widget's
    first."""

    def test_its_word_names_every_pick_left_once_its_own_download_failed(self):
        spec = _spec(BESIDE.format(TYPO, LISTED), widgets=[("data", TYPO), ("other", LISTED)])
        picks = [_downloading("a"), _catalog_pick(PICK), _catalog_pick(PICK2)]
        dr.record_selection(spec, "f1", picks, listing={LISTED})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, LISTED], BESIDE.format(f"{PICK} and {PICK2}", LISTED)), node

    def test_its_word_names_every_pick_once_its_download_lands_after_another_failed(self):
        spec = _spec(BESIDE.format(TYPO, LISTED), widgets=[("data", TYPO), ("other", LISTED)])
        picks = [_downloading("a"), _catalog_pick(PICK), _downloading("b")]
        dr.record_selection(spec, "f1", picks, listing={LISTED})
        dr.settle_failed_downloads(spec, {"job-b": "the portal answered 404"})
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED, LISTED], BESIDE.format(f"{LANDED} and {PICK}", LISTED)), node

    def test_its_word_names_its_own_pick_first_once_every_download_settled(self):
        """From this PR's review: the picks are a download, the dataset the
        other widget holds, another dataset and a second download. The first
        download fails, so the widget takes the dataset no other widget holds;
        then the second fails too. Its word names its own pick first, then the
        rest. The review's branch let go of the widget once it waited for
        nothing and named the picks in the order picked; main named its own
        pick alone."""
        spec = _spec(BESIDE.format(TYPO, LISTED), widgets=[("data", TYPO), ("other", LISTED)])
        picks = [_downloading("a"), _catalog_pick(LISTED), _catalog_pick(PICK2), _downloading("c")]
        dr.record_selection(spec, "f1", picks, listing={LISTED})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        dr.settle_failed_downloads(spec, {"job-c": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK2, LISTED], BESIDE.format(f"{PICK2} and {LISTED}", LISTED)), node

    def test_at_the_pick_its_word_names_every_pick(self):
        """Guard, green on main: the rule both moments follow."""
        spec = _spec(BESIDE.format(TYPO, LISTED), widgets=[("data", TYPO), ("other", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2)], listing={LISTED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, LISTED], BESIDE.format(f"{PICK} and {PICK2}", LISTED)), node


class TestPicksBeyondTheWidgets:
    """Step 5.36 of the agent chat plan, from #1698's review: with more picks
    than the Data widgets that held what sent the loader to its card, the
    picks no widget takes were named nowhere on the loader, though its
    Dataset Finder's record keeps them as its source, the card's Recorded line
    names them, and its builder is handed them to load (``confirmed_source``).
    They are named in the goal now, after the dataset of the last of those
    widgets whose id the goal writes, as the loader's one Data widget's goal
    word names every pick: the loader names each dataset its builder is told
    to load."""

    def test_every_dataset_its_builder_is_handed_is_named_on_the_loader(self):
        from utk_curio.backend.app.agents.application import source_grounding

        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2), _catalog_pick(PICK3)],
                            listing=set())
        handed = [pick.get("datasetId") for pick in dr.confirmed_source(spec, "n1")["picks"]]
        node = _loader(spec, "n1")
        named = set(_held(node)) | source_grounding.written_dataset_ids([node["goal"]])
        assert handed == [PICK, PICK2, PICK3], handed
        assert [dataset_id for dataset_id in handed if dataset_id not in named] == [], (_held(node), node["goal"])

    def test_one_whose_download_outlasted_the_pick_is_named_once_it_lands(self):
        """The last widget's word waits for the download beyond the widgets,
        as the one widget's word waits for each of its picks, so it is renamed
        once."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2), _downloading("a")], listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {OTHER}"), node
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {PICK2} and {LANDED}"), node

    def test_a_goal_that_writes_only_the_first_widgets_id_names_them_there(self):
        spec = _spec(f"Load {TYPO}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(PICK2), _catalog_pick(PICK3)],
                            listing=set())
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK2], f"Load {PICK} and {PICK3}"), node


class TestAWidgetBesideThemHoldsAPicksDatasetInItsOtherSpelling:
    """Step 5.36 of the agent chat plan, from #1698's review: once a download
    fails, the widget that waited for it takes a pick no widget holds. That
    reading compared ids as written, so a pick of a dataset that a third
    widget holds with its version counted as held by none: the widget took
    it, and two widgets held one dataset. Ids read one way there too."""

    def test_the_widget_whose_download_failed_takes_the_pick_no_widget_holds(self):
        """The picks left after the download failed are the dataset the third
        widget holds with its version, then one no widget holds: the widget
        takes the second, read bare, and the goal names what each widget
        holds and, after them, the pick no widget took. Step 5.41 gives the
        widget the first only when no pick is left that no widget holds
        (``TestAWidgetNoFreePickIsLeftFor``)."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER), ("third", f"{PICK3}@1")])
        picks = [_catalog_pick(PICK), _downloading("a"), _catalog_pick(PICK3), _catalog_pick(PICK2)]
        dr.record_selection(spec, "f1", picks, listing={PICK3})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert _held(node) == [PICK, PICK2, f"{PICK3}@1"], node["metadata"]
        assert node["goal"] == f"Load {PICK} and {PICK2} and {PICK3}", node["goal"]

    @pytest.mark.parametrize("spelling", ["as picked", "with its version"])
    def test_a_widget_whose_download_failed_takes_the_dataset_it_held_when_no_other_widget_holds_it(self, spelling):
        """From this PR's review: the loader's one Data widget holds a dataset
        of the listing, and its goal names an id no listing holds, which sent
        it to its card. The picks are a download, that dataset and another;
        the download fails. The widget takes the first pick left that no other
        Data widget holds, the dataset it held, as the guides say. Read bare,
        the review's branch counted the widget's own hold as held and gave it
        the other dataset under a goal naming both; main did so for the id
        written as the pick writes it."""
        held = LISTED if spelling == "as picked" else f"{LISTED}@1"
        spec = _spec(f"Load {TYPO}", widgets=[("data", held)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(LISTED), _catalog_pick(PICK2)],
                            listing={LISTED})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LISTED], f"Load {LISTED} and {PICK2}"), node


class TestAPlanKeptBeforeTheWordBeyondTheWidgets:
    """From this PR's review: a pick whose download outlasts its wait keeps
    its plan in the Dataset Finder's record, and a record kept by a server
    before this change holds no word for the picks beyond the widgets
    (``beyond``). Settled by this one, a download that lands or fails (a
    restart settles the downloads of an earlier start as failed), the
    loader's one widget's word names every pick, as when the pick was made.
    The review's branch named the widget's own pick alone."""

    @staticmethod
    def _with_its_old_plan(spec: dict) -> None:
        state = spec["dataflow"]["agentAttachments"][0][dr.RECORD_KEY]
        state["plan"] = {"paired": False, "targets": state["plan"]["targets"]}

    def test_a_landing_names_every_pick(self):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK)], listing=set())
        self._with_its_old_plan(spec)
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([LANDED], INTENT.format(id=f"{LANDED} and {PICK}")), node

    def test_a_failure_names_every_pick_left(self):
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_downloading("a"), _catalog_pick(PICK), _catalog_pick(PICK2)],
                            listing=set())
        self._with_its_old_plan(spec)
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK], INTENT.format(id=f"{PICK} and {PICK2}")), node


class TestAPickOfADatasetAWidgetBesideHolds:
    """Step 5.39 of the agent chat plan, item 2, from #1700's Limits: at the
    pick, a widget that held what sent the loader to its card took the first
    pick whatever dataset it named, so a pick of the dataset a Data widget
    beside it holds went to it too, and two widgets held one dataset. After a
    download fails, the widget that waited for it takes a pick no other
    widget holds. The pick follows that rule now: each such widget takes, in
    the order picked, a pick no other Data widget holds, and the dataset the
    widget beside holds is named in the goal after its word, with the picks
    no widget takes."""

    @pytest.mark.parametrize("spelling", ["as picked", "with its version"])
    def test_the_widget_takes_the_first_pick_no_widget_beside_it_holds(self, spelling):
        beside = LISTED if spelling == "as picked" else f"{LISTED}@1"
        spec = _spec(BESIDE.format(TYPO, beside), widgets=[("data", TYPO), ("other", beside)])
        dr.record_selection(spec, "f1", [_catalog_pick(LISTED), _catalog_pick(PICK2)], listing={LISTED})
        node = _loader(spec, "n1")
        assert _held(node) == [PICK2, beside], node["metadata"]
        assert node["goal"] == BESIDE.format(f"{PICK2} and {LISTED}", beside), node["goal"]

    def test_several_widgets_take_the_picks_no_widget_beside_them_holds(self):
        spec = _spec(f"Load {TYPO} and {OTHER} beside {LISTED}",
                     widgets=[("data", TYPO), ("more", OTHER), ("other", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(LISTED), _catalog_pick(PICK), _catalog_pick(PICK2)],
                            listing={LISTED})
        node = _loader(spec, "n1")
        assert _held(node) == [PICK, PICK2, LISTED], node["metadata"]
        assert node["goal"] == f"Load {PICK} and {PICK2} and {LISTED} beside {LISTED}", node["goal"]

    @pytest.mark.parametrize("moment", ["at the pick", "after a download failed"])
    def test_when_every_pick_is_one_a_widget_beside_holds_the_one_widget_takes_the_first(self, moment):
        """Guard, green on main: the one rule's last step, for the loader's
        one widget that held what sent it to its card. When every pick left
        is a dataset another widget holds, it takes the first pick, at the
        pick as after a download fails."""
        spec = _spec(BESIDE.format(TYPO, LISTED), widgets=[("data", TYPO), ("other", LISTED)])
        picks = [_catalog_pick(LISTED)] if moment == "at the pick" else [_downloading("a"), _catalog_pick(LISTED)]
        dr.record_selection(spec, "f1", picks, listing={LISTED})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        assert _held(_loader(spec, "n1")) == [LISTED, LISTED], _loader(spec, "n1")["metadata"]


class TestAWidgetNoFreePickIsLeftFor:
    """Step 5.41 of the agent chat plan, item 2, from #1703's review: of the
    Data widgets that held what sent the loader to its card, an id no listing
    holds, one that no pick no widget holds is left for kept that id, when
    the only other pick was a dataset a widget beside them holds: the loader
    showed a widget that names no dataset. It takes that pick now, as the
    loader's one such widget does, at the pick as after a download fails:
    a widget that names a dataset another widget holds still loads, and one
    that names none never does. A widget for which no pick is left at all, as
    every pick is another such widget's, keeps what it holds (step 5.33)."""

    def test_at_the_pick_it_takes_the_pick_a_widget_beside_holds(self):
        spec = _spec(f"Load {TYPO} and {OTHER} beside {LISTED}",
                     widgets=[("data", TYPO), ("more", OTHER), ("other", LISTED)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _catalog_pick(LISTED)], listing={LISTED})
        node = _loader(spec, "n1")
        assert _held(node) == [PICK, LISTED, LISTED], node["metadata"]
        assert node["goal"] == f"Load {PICK} and {LISTED} beside {LISTED}", node["goal"]

    def test_after_its_download_failed_it_takes_the_pick_a_widget_beside_holds(self):
        """The case #1698's review left it keeping its id, as the dataset the
        third widget holds with its version is read bare."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER), ("third", f"{PICK3}@1")])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK), _downloading("a"), _catalog_pick(PICK3)], listing={PICK3})
        dr.settle_failed_downloads(spec, {"job-a": "the portal answered 404"})
        node = _loader(spec, "n1")
        assert (_held(node), node["goal"]) == ([PICK, PICK3, f"{PICK3}@1"], f"Load {PICK} and {PICK3}"), node

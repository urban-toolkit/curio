"""Step 5.28 of the agent chat plan, item 3: what a pick replaces on its
loader, from #1682's review.

- When the picker's Data Catalog listing could not be read
  (``dataset_selection._listing_ids`` answers None), #1682's pick read it as a
  listing that holds nothing: every id the loader names gave way to the pick,
  in its goal and in each of its Data widgets that held one. Not knowing what
  the listing holds, a pick cannot tell what sent the loader to its card: it
  names the picked dataset on the loader's one Data widget, which takes the
  pick whatever it held, and nothing else.
- A Data widget an input picks for (``options.pickedBy``) loads whichever of
  its choices the input's value picks. Its choices counted among the ids the
  loader names (``source_grounding.dataset_ids_named_by``), so a pick
  replaced those of them its listing does not hold, and one its listing holds
  hid the id the loader's own widget holds that the listing does not: the
  loader was not sent to its Dataset Finder. The choices are no id the loader
  names, and they still tie its rounds, its builder and its wait for another
  search, as on main, since it loads one of them.

The order picks pair with Data widgets in is the order they were picked, a
Jest test's (``picksInTheOrderPicked.test.tsx``).

From the review of step 5.28 (step 5.30): a loader whose one Data widget its
input picks for, while the listing holds none of its choices, is sent to its
Dataset Finder again, and the guard of such a loader's tie reads the refusal
itself. From #1693's review (step 5.33), a build of such a loader is driven
to its Finder too.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids
from utk_curio.backend.tests.test_agents.test_a_pick_names_its_source import (
    CHICAGO,
    LANDED,
    LISTED,
    OTHER,
    PICK,
    _catalog_pick,
    _downloading,
    _loader,
    _spec,
)
from utk_curio.backend.tests.test_agents.test_no_dataset_swap import INTENT, TYPO

#: A dataset of the listing no loader here names, as Curio ships one.
SHIPPED = "data.test.street-lights"


def _picked_by_an_input(spec: dict, *choices: str) -> dict:
    """*spec* whose loader has, after its other widgets, a Data widget its
    first input picks for among *choices*."""
    node = _loader(spec, "n1")
    widgets = node.setdefault("metadata", {}).setdefault("widgets", [])
    widgets.append({"type": "dataset", "name": "picked", "label": "Picked", "default": "",
                    "options": {"pickedBy": "input_0", "choices": {f"c{at}": value for at, value in enumerate(choices)}}})
    return spec


class TestNoListingRead:
    def test_a_pick_names_the_loaders_one_widget_and_leaves_its_goal(self):
        """The listing could not be read: the loader's one Data widget takes
        the pick, and its goal keeps every id it writes."""
        spec = _spec(f"{INTENT.format(id=TYPO)} Compare it with {OTHER}.", widgets=[("data", TYPO)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing=None)
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [PICK], node["metadata"]
        assert node["goal"] == f"{INTENT.format(id=TYPO)} Compare it with {OTHER}.", node["goal"]

    def test_a_pick_leaves_a_loader_of_several_widgets_as_it_was(self):
        """The listing could not be read and the loader has two Data widgets:
        nothing tells which of them the pick is for, so neither changes, and
        neither does its goal."""
        spec = _spec(f"Load {TYPO} and {OTHER}", widgets=[("data", TYPO), ("more", OTHER)])
        dr.record_selection(spec, "f1", [_catalog_pick(PICK)], listing=None)
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [TYPO, OTHER], node["metadata"]
        assert node["goal"] == f"Load {TYPO} and {OTHER}", node["goal"]

    def test_a_download_that_lands_names_the_one_widget_and_leaves_the_goal(self):
        """A pick whose download outlasted its wait, while the listing could
        not be read, keeps nothing it replaces: its landing names the landed
        dataset on the loader's one Data widget, and the goal stays."""
        spec = _spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)])
        state = dr.record_selection(spec, "f1", [_downloading("a")], listing=None)
        assert "replaces" not in state, state
        dr.settle_acquisitions(spec, {(CHICAGO, "a"): LANDED})
        node = _loader(spec, "n1")
        assert dataset_widget_ids(node) == [LANDED], node["metadata"]
        assert node["goal"] == INTENT.format(id=TYPO), node["goal"]


class TestAWidgetAnInputPicksFor:
    def test_its_choices_are_no_id_the_loader_names(self):
        """The loader's own Data widget holds an id; another, which its input
        picks for, holds two choices. The loader names the first alone."""
        from utk_curio.backend.app.agents.application import source_grounding

        spec = _picked_by_an_input(_spec("Load the rows", widgets=[("data", TYPO)]), OTHER, LISTED)
        assert source_grounding.dataset_ids_named_by(_loader(spec, "n1")) == {TYPO}

    def test_a_choice_the_listing_holds_does_not_hide_the_id_it_does_not(self):
        """Read against a listing that holds one of the choices, the loader
        names one id, which the listing does not hold: so #1673's rule sends
        it to its Dataset Finder, as it would with no such widget."""
        from utk_curio.backend.app.agents.application.turns import grounding

        spec = _picked_by_an_input(_spec("Load the rows", widgets=[("data", TYPO)]), OTHER, LISTED)
        held, unheld = grounding.datasets_named_by(_loader(spec, "n1"), {LISTED: None})
        assert (held, unheld) == (set(), {TYPO})

    def test_a_pick_replaces_none_of_its_choices(self):
        """A pick replaces the id the loader's own widget holds, and keeps
        none of the choices as what it replaces, those the listing does not
        hold among them."""
        spec = _picked_by_an_input(_spec(INTENT.format(id=TYPO), widgets=[("data", TYPO)]), OTHER, LISTED)
        assert dr.replaced_by_the_pick(_loader(spec, "n1"), {LISTED}) == {TYPO}
        state = dr.record_selection(spec, "f1", [_downloading("a")], listing={LISTED})
        assert state.get("replaces") == [TYPO], state

    def test_a_build_of_it_sends_it_to_its_finder_and_names_its_own_id_alone(self):
        """A build's round of the loader, read against a listing that holds
        one of the choices: #1673's rule reads what the loader names itself,
        so it is sent to its Dataset Finder, which is told of its own id
        alone. The choice the listing holds ties its rounds all the same."""
        from utk_curio.backend.app.agents.application import source_grounding
        from utk_curio.backend.app.agents.application.turns import grounding

        spec = _picked_by_an_input(_spec("Load the rows", widgets=[("data", TYPO)]), LISTED, OTHER)
        listed = source_grounding.CatalogRef(LISTED, "Listed rows", "csv", "")
        ctx = grounding._tie_to_what_it_names(
            source_grounding.GroundingContext(catalog_ids={LISTED: listed}), _loader(spec, "n1"))
        assert grounding._names_none_held(ctx)
        assert grounding.unlisted_named(ctx) == [TYPO]
        assert ctx.tied is not None and ctx.tied(listed)

    def test_a_loader_whose_only_widget_it_is_is_sent_to_its_finder_while_the_listing_holds_none_of_its_choices(self):
        """Step 5.30 of the agent chat plan, from #1687's review: a loader
        whose one Data widget its input picks for names no id itself, and it
        loads one of its choices. While the listing holds none of them, it is
        sent to its Dataset Finder before any round, as #1673's rule sent it
        before #1687, and its Finder is told of them; once the listing holds
        one, it is not."""
        from utk_curio.backend.app.agents.application import source_grounding
        from utk_curio.backend.app.agents.application.turns import grounding

        node = _loader(_picked_by_an_input(_spec("Load the rows"), OTHER, TYPO), "n1")
        listed = {LISTED: source_grounding.CatalogRef(LISTED, "Listed rows", "csv", "")}
        ctx = grounding._tie_to_what_it_names(source_grounding.GroundingContext(catalog_ids=listed), node)
        assert grounding._names_none_held(ctx), (ctx.named, ctx.named_itself)
        assert grounding.unlisted_named(ctx) == sorted([OTHER, TYPO])
        listed[OTHER] = source_grounding.CatalogRef(OTHER, "Other rows", "csv", "")
        ctx = grounding._tie_to_what_it_names(source_grounding.GroundingContext(catalog_ids=listed), node)
        assert not grounding._names_none_held(ctx) and grounding.unlisted_named(ctx) == []

    def test_a_build_of_a_loader_whose_only_widget_it_is_asks_its_finder_before_any_round(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Step 5.33 of the agent chat plan, from #1693's review: the case
        above, driven by a build. The loader's one Data widget is the one its
        input picks for, among two ids the listing holds none of, and the
        dataflow lists another dataset, which would ground a first round of a
        loader that named nothing. Build & validate asks the loader's Dataset
        Finder before any round, tells it of both choices, and builds and runs
        nothing."""
        from utk_curio.backend.app.agents.application.solve import budgets
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
            _a_dataset,
            _Asked,
            _Harness,
            _in_the_dataflow,
        )
        from utk_curio.backend.tests.test_agents.test_no_dataset_swap import NOTHING_FOUND
        from utk_curio.backend.tests.test_agents.test_what_the_finder_is_told import _inputs

        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)
        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[NOTHING_FOUND])
        _in_the_dataflow(h, listed)
        with projects_storage.spec_write_lock(h.ukey, h.pid):
            spec = dataflow_docs.live(h.ukey, h.pid)
            loader = next(n for n in spec["dataflow"]["nodes"] if n.get("id") == h.load)
            loader["metadata"] = {**(loader.get("metadata") or {}), "widgets": [
                {"type": "dataset", "name": "picked", "label": "Picked", "default": "",
                 "options": {"pickedBy": "input_0", "choices": {"c0": OTHER, "c1": TYPO}}}]}
            dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(h.ukey, "edit"))
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 1}, asked.counts()
        assert done.get("status") == "paused", done
        assert h.node_content(h.load) == "" and h.exec_payloads == []
        told = _inputs(h.discover_calls[-1]).get("namedNotListed") or {}
        assert told.get("ids") == sorted([OTHER, TYPO]), told

    def test_its_choices_still_tie_a_loader_whose_only_widget_it_is(self):
        """Guard, green on main (the review of step 5.28): a loader whose one
        Data widget its input picks for names no id, and its choices tie it.
        Its builder is handed the choices the listing holds and no other
        dataset of the listing, a read of another is refused, and its wait
        for another search ends only for a choice listed since."""
        from utk_curio.backend.app.agents.application import source_grounding
        from utk_curio.backend.app.agents.application.turns import grounding

        spec = _picked_by_an_input(_spec("Load the rows"), LISTED, OTHER)
        node = _loader(spec, "n1")
        refs = {dataset_id: source_grounding.CatalogRef(dataset_id, title, "csv", "")
                for dataset_id, title in ((LISTED, "Listed rows"), (SHIPPED, "Street lights"))}
        ctx = grounding._tie_to_what_it_names(source_grounding.GroundingContext(catalog_ids=refs), node)
        assert ctx.tied is not None and ctx.tied(refs[LISTED]) and not ctx.tied(refs[SHIPPED])
        handed = [row["datasetId"] for row in grounding._source_grounding_inputs(ctx)["catalogDatasets"]]
        assert handed == [LISTED], handed
        verdict = source_grounding.check_grounding(f'data = curio_load_data("{SHIPPED}")\nreturn data', "python", ctx)
        assert not verdict.ok, verdict
        # The refusal is the one of a dataset the loader is not tied to,
        # naming the choices that tie it.
        said = " ".join(verdict.violations)
        refused = f"loads {SHIPPED!r} (Street lights), a dataset of the Data Catalog that this loader does not name"
        assert refused in said, said
        assert all(repr(choice) in said for choice in (LISTED, OTHER)), said
        finder = spec["dataflow"]["agentAttachments"][0]
        finder[dr.RECORD_KEY] = {"status": dr.STATE_FOUND_NOTHING, "dataflowDatasets": []}
        assert not dr.search_ended(finder, [SHIPPED], spec=spec)
        assert dr.search_ended(finder, [LISTED], spec=spec)

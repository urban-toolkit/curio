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
  names; the widget's own id stays its tie to what it loads.

The order picks pair with Data widgets in is the order they were picked, a
Jest test's (``picksInTheOrderPicked.test.tsx``).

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

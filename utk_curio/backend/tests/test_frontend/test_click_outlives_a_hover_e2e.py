"""Playwright E2E: a click stays a Vega-Lite chart's selection once the pointer leaves its highlight (#1329).

Two charts of the same six units, once linked by an interaction edge and once
behind a Data Pool. The first has two selects, a click and a highlight of the
unit under the pointer; the second has a click alone. Both show the newest
selection made in either:

* a unit clicked in the first; the unit then under the pointer there; and, once
  the pointer leaves the bars, the clicked unit again;
* a unit clicked in the second; and then no older click of the first, once the
  pointer has crossed its bars and left them.

The first chart told only the select that changed last. A highlight the pointer
had left, which holds no unit, took the clicked unit off both charts.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_click_outlives_a_hover_e2e.py -v
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from .test_brush_stays_on_a_resize_e2e import CLICKED_CHART, LINKED_CHART, _open, _units
from .test_filtering_charts_linked_in_pairs_e2e import linked_charts
from .test_vega_fixed_size_e2e import _KEEP_VEGA_VIEWS_INIT
from .utils import INTERACTION_VIEWPORT, assert_in_view

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

FIRST, SECOND = CHARTS = ["outlives-first", "outlives-second"]

HIGHLIGHT = {"name": "highlight", "select": {
    "type": "point", "fields": ["unit"], "on": "pointerover", "clear": "pointerout",
}}
#: Each draws the units selected in red.
SPECS = {
    FIRST: {**LINKED_CHART, "params": [*CLICKED_CHART["params"], HIGHLIGHT]},
    SECOND: {**LINKED_CHART, "params": CLICKED_CHART["params"]},
}


def _bar(page, node_id: str, unit: str) -> dict:
    return next(mark for mark in _units(page, node_id) if mark["datum"]["unit"] == unit)


def _point_at(page, node_id: str, unit: str) -> None:
    """Move the pointer onto a unit's bar in one move, over no other on its way."""
    bar = _bar(page, node_id, unit)
    page.mouse.move(*assert_in_view(page, bar["x"], bar["y"], f"unit {unit}'s bar"))


def _click(page, node_id: str, unit: str) -> None:
    _point_at(page, node_id, unit)
    page.mouse.down()
    page.mouse.up()


def _leave_the_bars(page, node_id: str) -> None:
    """Move the pointer off the bars, inside the plot: above the shortest one, at half the tallest one's height."""
    bars = _units(page, node_id)
    shortest, tallest = (find(bars, key=lambda bar: bar["height"]) for find in (min, max))
    assert tallest["y"] < shortest["y"] - shortest["height"] / 2, f"no room above unit {shortest['datum']['unit']}'s bar"
    page.mouse.move(*assert_in_view(page, shortest["x"], tallest["y"], "the plot, above the shortest bar"))


def _shown(page) -> dict[str, list[str]]:
    """The units each chart shows selected."""
    return {
        node_id: [bar["datum"]["unit"] for bar in _units(page, node_id) if bar["datum"].get("interacted") == "1"]
        for node_id in CHARTS
    }


def _wait_until_shown(page, units: list[str], what: str) -> None:
    """Until both charts show just *units* selected."""
    expected, deadline = dict.fromkeys(CHARTS, units), time.monotonic() + 30
    while _shown(page) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    assert _shown(page) == expected, f"{what}: the charts show {_shown(page)}, not {units}"


@pytest.mark.parametrize("behind_a_pool", [False, True], ids=["linked-directly", "behind-a-data-pool"])
def test_a_clicked_unit_is_shown_again_once_the_pointer_leaves_the_highlight(
    app_frontend: "FrontendPage", current_server: str, page, behind_a_pool: bool,
):
    name = "A click and a highlight" + (" behind a Data Pool" if behind_a_pool else "")
    page.add_init_script(_KEEP_VEGA_VIEWS_INIT)
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _open(
        page, app_frontend, current_server, linked_charts(name, SPECS, behind_a_pool), CHARTS,
        f"click_outlives_{'pool' if behind_a_pool else 'direct'}",
    )
    _wait_until_shown(page, [], "Before any selection")

    _click(page, FIRST, "F")
    _wait_until_shown(page, ["F"], "After a click on unit F's bar in the first chart")

    _point_at(page, FIRST, "B")
    _wait_until_shown(page, ["B"], "With the pointer on unit B's bar in the first chart")

    _leave_the_bars(page, FIRST)
    _wait_until_shown(page, ["F"], "Once the pointer left the first chart's bars, with unit F clicked there")

    _click(page, SECOND, "D")
    _wait_until_shown(page, ["D"], "After a click on unit D's bar in the second chart")

    _point_at(page, FIRST, "B")
    _wait_until_shown(page, ["B"], "With the pointer on unit B's bar in the first chart again")

    _leave_the_bars(page, FIRST)
    _wait_until_shown(page, [], "Once the pointer left the first chart's bars, with a unit clicked since in the second")

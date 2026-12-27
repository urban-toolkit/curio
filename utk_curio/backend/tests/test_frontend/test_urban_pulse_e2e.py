"""Example 48 as a person uses it: which place in San Francisco keeps the rhythm of Rockefeller Center?

The example (``docs/examples/48-urban-pulse-city-rhythms.json``) finds the
places that stand out in the photos of two cities, its pulses, and sets them by
how far their beats are from those of the place asked about. Here a person does
what its walkthrough says:

- opens it and runs it: Similarity names the nearest places, Beats shows the
  reference over its five nearest, and each map draws its city's pulses;
- drags a brush in Ranks: Beats shows the brushed pulses alone, and both maps
  light them, with no run;
- points at a row of Beats: the map lights that pulse, and Beats keeps its rows;
- clicks Alcatraz in Similarity: its map lights it, and Beats shows it;
- draws a region on San Francisco's map and commits it: the pulses inside are
  references too;
- opens the dashboard as a visitor, with no sign-in, and asks about another place
  there, and another time.

The scenes share one dataflow of one account, run once. The numbers are held by
``test_packages/test_urban_pulse_example.py``. The maps are Autark's and need
WebGPU, so these run on a GPU runner (``runner_split.py``).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from .test_brush_stays_on_a_resize_e2e import _marks
from .test_dashboard_page_e2e import _enter, _runs_started, _serve_hosted, _Visitor
from .test_map_editor_layer_names_e2e import _wait_for_drawn
from .test_map_edits_e2e import _commit, _lit
from .test_map_edits_e2e import _open as _open_layer
from .utils import (
    INTERACTION_VIEWPORT,
    REPO_ROOT,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    at_fraction,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    park_pointer,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
)

pytestmark = pytest.mark.accounts

STEM = "urban-pulse"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "48-urban-pulse-city-rhythms.json")
SPEC = json.loads(EXAMPLE.read_text(encoding="utf-8"))
NEW_YORK, SAN_FRANCISCO = MAPS = ("new-york-map", "san-francisco-map")
RANKS, SIMILARITY, BEATS = CHARTS = ("rank-panes", "distance-chart", "beat-chart")
#: The reference and the five pulses nearest to it, as Beats opens on them.
OPENS_ON = ["Rockefeller Center", "Alcatraz", "Oracle Park", "City Hall", "Moscone Center", "Academy of Sciences"]
#: Each map's tables as it opens, and how many features each has. San Francisco asks about no place.
DRAWN = {NEW_YORK: {"input_1": 1, "regions": 1, "pulses": 95}, SAN_FRANCISCO: {"input_1": 1, "pulses": 95}}
#: The time, in milliseconds, for the example's one run, and for a view to show what a person did.
RUN_MS, SHOWN_MS = 300_000, 60_000

#: Each pulse of a chart's rows once: its id, name and area, and whether the chart shows it as picked.
_PULSES_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    const pulses = new Map();
    for (const row of view.data("input_0")) pulses.set(row.pulse_id, {id: row.pulse_id, name: row.name, area: row.area, picked: row.interacted === "1"});
    return [...pulses.values()];
}"""


def _until(page, read, expected, what: str) -> None:
    """Until *read* gives *expected*."""
    deadline = time.monotonic() + SHOWN_MS / 1000
    while (got := read()) != expected:
        if time.monotonic() >= deadline:
            raise AssertionError(f"{what}: {got}, not {expected}")
        page.wait_for_timeout(250)


def _picked(page, chart: str) -> list[str]:
    """The ids of the pulses a chart shows as picked, in order."""
    return sorted(pulse["id"] for pulse in page.evaluate(_PULSES_JS, chart) or [] if pulse["picked"])


def _rows(page) -> list[str]:
    """The names of the pulses that Beats draws, from the top: each has a circle for each step."""
    tops: dict = {}
    for mark in _marks(page, BEATS):
        if "pulse_id" in mark["datum"]:
            tops[mark["datum"]["pulse_id"]] = min(mark["y"], tops.get(mark["datum"]["pulse_id"], (float("inf"), ""))[0]), mark["datum"]["name"]
    return [name for _, name in sorted(tops.values())]


def _lit_on_the_maps(page) -> list[str]:
    """The ids of the pulses that both maps light, in order."""
    return sorted(pulse for each in MAPS for pulse in _lit(page, each, "pulses", "pulse_id") or [])


def _ids(page, names: list[str], area: str) -> list[str]:
    return sorted(pulse["id"] for pulse in page.evaluate(_PULSES_JS, RANKS) if pulse["name"] in names and pulse["area"] == area)


@pytest.fixture(scope="class")
def opened(workflow_page, workflow_frontend, current_server):
    """The example on the canvas of one account, run once."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    session = _enter(page, workflow_frontend, current_server, prefix="urban_pulse", spec=SPEC)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    for each in MAPS:
        assert_autark_map_drawn(page, each, timeout=SHOWN_MS, attach_as=each)
    for each in CHARTS:
        assert_vega_canvas_rendered(page, each, timeout=SHOWN_MS)
    return session


class TestUrbanPulse:
    def test_it_opens_on_the_places_nearest_to_rockefeller_center(self, opened, workflow_page):
        page = workflow_page
        _wait_for_drawn(page, DRAWN, "once the example ran")
        _until(page, lambda: _rows(page), OPENS_ON, "Beats opens on the reference and its five nearest")
        assert [len(page.evaluate(_PULSES_JS, chart)) for chart in CHARTS] == [190, 190, 190]
        assert _lit_on_the_maps(page) == [] and _picked(page, RANKS) == []
        for each in (*MAPS, *CHARTS):
            save_node_closeup(page, STEM, each, test_name=f"opens-{each}", still=True, sweep_toasts=True)

    def test_a_brush_in_ranks_shows_its_pulses_in_beats_and_on_both_maps(self, opened, workflow_page):
        page = workflow_page
        frame_nodes(page, [RANKS])
        dismiss_toasts(page)
        # The strongest pulses, in the pane of the weekdays: from above the strongest down to the fourth of either city.
        points = [mark for mark in _marks(page, RANKS) if "pulse_id" in mark["datum"]]
        panes = sorted({round(mark["x"] - mark["datum"]["rank_weekday"]) for mark in points})
        assert len(points) == 3 * 190, f"Ranks draws {len(points)} points in {len(panes)} places"
        middle = sorted(points, key=lambda mark: mark["x"])[190:380]
        held = {mark["datum"]["pulse_id"] for mark in middle if mark["datum"]["number"] < 4}
        inside = [mark for mark in middle if mark["datum"]["pulse_id"] in held]
        left, right = min(mark["x"] for mark in inside) - 4, max(mark["x"] for mark in inside) + 4
        top, bottom = min(mark["y"] for mark in inside) - 4, max(mark["y"] for mark in inside) + 4
        brushed = sorted({mark["datum"]["pulse_id"] for mark in middle if left < mark["x"] < right and top < mark["y"] < bottom})
        names = {pulse["id"]: pulse["name"] for pulse in page.evaluate(_PULSES_JS, RANKS)}

        page.mouse.move(*assert_in_view(page, left, bottom, "the brush's start"))
        page.mouse.down()
        page.mouse.move(*assert_in_view(page, right, top, "the brush's end"), steps=12)
        page.mouse.up()
        park_pointer(page, bare=True)
        _until(page, lambda: _picked(page, RANKS), brushed, "the brush picks the pulses under it")
        _until(page, lambda: sorted(_rows(page)), sorted(names[pulse] for pulse in brushed), "Beats shows the brushed pulses alone")
        _until(page, lambda: _lit_on_the_maps(page), brushed, "both maps light the brushed pulses")
        for each in (RANKS, BEATS, SAN_FRANCISCO):
            save_node_closeup(page, STEM, each, test_name=f"brushed-{each}", still=True, sweep_toasts=True)

    def test_the_row_under_the_pointer_lights_its_pulse_and_beats_keeps_its_rows(self, opened, workflow_page):
        page = workflow_page
        frame_nodes(page, [BEATS])
        rows = _rows(page)
        circle = next(mark for mark in _marks(page, BEATS) if mark["datum"].get("name") == rows[1] and mark["datum"].get("step") == 12)
        page.mouse.move(*assert_in_view(page, circle["x"], circle["y"], f"a circle of {rows[1]}"), steps=4)
        _until(page, lambda: _lit_on_the_maps(page), [circle["datum"]["pulse_id"]], "the map lights the pulse under the pointer")
        _until(page, lambda: _picked(page, RANKS), [circle["datum"]["pulse_id"]], "Ranks lights the pulse under the pointer")
        assert _rows(page) == rows, "Beats lost rows to its own pointer"
        park_pointer(page, bare=True)

    def test_a_click_in_similarity_finds_the_place_on_its_map(self, opened, workflow_page):
        page = workflow_page
        frame_nodes(page, [SIMILARITY])
        alcatraz = next(mark for mark in _marks(page, SIMILARITY) if mark["datum"].get("name") == "Alcatraz")
        page.mouse.click(*assert_in_view(page, alcatraz["x"], alcatraz["y"], "Alcatraz's point"))
        park_pointer(page, bare=True)
        _until(page, lambda: _lit_on_the_maps(page), [alcatraz["datum"]["pulse_id"]], "the map lights Alcatraz")
        _until(page, lambda: _rows(page), ["Alcatraz"], "Beats shows Alcatraz alone")
        # In its area's color, though no pulse of the other area shows.
        for each in (SIMILARITY, BEATS):
            save_node_closeup(page, STEM, each, test_name=f"clicked-{each}", still=True, sweep_toasts=True)

    def test_a_region_drawn_on_the_map_makes_the_pulses_inside_references(self, opened, workflow_page):
        page, editor = workflow_page, "san-francisco-regions"
        frame_nodes(page, [editor, SAN_FRANCISCO])
        dismiss_toasts(page)
        _open_layer(page, editor, "add", "drawn")
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{SAN_FRANCISCO}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        edit = node_locator(page, editor)
        for corner in ((0.42, 0.25), (0.78, 0.25), (0.78, 0.5), (0.42, 0.5)):
            page.mouse.click(*at_fraction(canvas, corner))
            page.wait_for_timeout(250)
        edit.get_by_test_id("interaction-finish").click()
        form = edit.get_by_test_id("interaction-property-form")
        if form.count():
            form.get_by_test_id("interaction-form-submit").click()
        _wait_for_drawn(page, {SAN_FRANCISCO: {**DRAWN[SAN_FRANCISCO], "drawn": 1}}, "with a region drawn")
        _commit(page, editor, [editor, "similar-rhythms", "beat-rows"], [SAN_FRANCISCO], below=6)
        references = lambda: sorted({mark["datum"]["area"] for mark in _marks(page, SIMILARITY) if mark["datum"].get("is_reference")})  # noqa: E731
        _until(page, references, ["New York", "San Francisco"], "the pulses inside the region are references too")

    def test_a_visitor_asks_about_another_place_and_another_time(self, opened, workflow_page, workflow_frontend, current_server, browser, monkeypatch):
        page, project = workflow_page, opened["project"]["id"]
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _Visitor(browser, current_server)
        visitor.page.set_viewport_size({"width": 1840, "height": 1360})
        from .utils import KEEP_VEGA_VIEWS_INIT

        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        try:
            visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
            visitor.waits_for("the owner's run", lambda: _until(visitor.page, lambda: len(_rows(visitor.page)) > 1, True, "Beats shows the owner's run"))
            for each in MAPS:
                visitor.waits_for(each, lambda each=each: assert_autark_map_drawn(visitor.page, each, timeout=SHOWN_MS, attach_as=f"a visitor's {each}"))
            assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
            save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)

            node_locator(visitor.page, "new-york-places").get_by_role("combobox").first.select_option("Times Square")
            visitor.waits_for_runs(1, timeout_ms=RUN_MS)
            visitor.waits_for("Times Square's rhythm", lambda: _until(visitor.page, lambda: "Times Square" in _rows(visitor.page), True, "Beats shows Times Square"))
            node_locator(visitor.page, "chosen-time").get_by_role("combobox").first.select_option("weekday Sat")
            visitor.waits_for_runs(2, timeout_ms=RUN_MS)
            steps = lambda: len({mark["datum"].get("label") for mark in _marks(visitor.page, BEATS) if "pulse_id" in mark["datum"]})  # noqa: E731
            visitor.waits_for("the weekdays", lambda: _until(visitor.page, steps, 7, "Beats turns to the weekdays"))
        finally:
            visitor.close()

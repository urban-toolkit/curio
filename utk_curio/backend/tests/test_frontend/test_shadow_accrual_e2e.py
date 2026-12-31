"""Example 47 as a person uses it: how much sun do seven towers take from Central Park?

The example (``docs/examples/47-central-park-tower-shadows.json``) measures the
shade on the park without the towers, with them, and with them half as tall, by
the nodes of the Shade package, on the browser's graphics card. Here is what its
walkthrough tells the reader to do:

- a run gives the answers it opens with: the hectares that the towers put in
  shade, the buildings that shade the park most, and its shade by month;
- a building clicked in **Top buildings** lights up on its map;
- two other scenarios, picked by their number, and summer in place of autumn give
  the other answers;
- another study area, drawn on the map of the shade, gets rows of its own;
- the dashboard, for a visitor with no sign-in: it shows what the owner ran, and
  what the visitor picks there is measured in the visitor's own browser.

The maps and the Shade nodes need WebGPU, so these run on a GPU runner
(``runner_split.py``). What the other nodes do, and the same answers by exact
rays, are ``tests/test_shadow_accrual_example.py``'s. The street map under the
maps is answered in the page (``street_tiles``).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from utk_curio.backend.tests._support.shadow_accrual import FLOW, GAINED, NEAR, NODES, PARK, STREETS
from .test_autark_tile_selection_e2e import _sign_in
from .test_dashboard_page_e2e import _runs_started, _serve_hosted, _steps_sent, _Visitor
from .test_map_edits_e2e import _commit
from .test_map_edits_e2e import _open as _open_layer
from .test_map_tiles_e2e import _new_dataflow
from .test_photo_tiles_map_e2e import RUN_MS, _open_and_run
from .test_scout_shadow_e2e import _below
from .test_tile2net_south_loop_e2e import _Example
from .test_widget_tags_e2e import _open_tab
from .test_workflows import _MAP_LIT_KEYS_JS, _ON_TOP_JS, _VEGA_LIT_KEYS_JS, _VEGA_MARK_MIDDLE_JS, _wait_until
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    at_fraction,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    run_all_and_wait,
    save_dataflow,
    save_workflow_test_screenshot,
    street_tiles,
    wait_for_run_guard_released,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "shadow-accrual"
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
CHARTS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/vis-vega"]
#: The maps of the canvas, and those of the dashboard, which leaves out the two whose cities one edits.
MAPS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/autk-grammar" and node_id != "city-ground"]
PINNED_MAPS = [node_id for node_id in MAPS if NODES[node_id].get("dashboardPinned")]
TOP, CASTERS_MAP, MONTHS, SHADE_MAP = "top-buildings", "casters-map", "shade-by-month", "shade-map"
TOTALS, DAYS, CHANGE, STUDY_AREA = "totals-table", "days-and-hours", "change-in-shade", "study-area"
NOVEMBER, JUNE = "2026-11-01", "2026-06-01"
BUILT, HALF = "As built", "Half as tall"
TABS = '[data-testid="simple-view-tabs"] .nav-link'

# A table's columns and rows, as they are written.
_TABLE_JS = """(table) => ({
    columns: [...table.querySelectorAll("thead th")].map((cell) => cell.innerText.trim()),
    rows: [...table.querySelectorAll("tbody tr")].map((row) => [...row.children].map((cell) => cell.innerText.trim())),
})"""

# The values of *keys* in each row of a chart's input; null before the chart has a view.
_ROWS_JS = """([id, keys]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    return view ? view.data("input_0").map((row) => keys.map((key) => row[key])) : null;
}"""


@pytest.fixture(scope="class")
def park(workflow_page, workflow_frontend: "FrontendPage", current_server: str) -> Iterator[_Example]:
    """The example as the dataflow of a new account, run once, which every scene goes on with."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(page, workflow_frontend.base_url, current_server, "park_reader")
    example = _Example(current_server, token, _new_dataflow(current_server, token, SPEC))
    with street_tiles(page) as asked:
        _open_and_run(page, workflow_frontend.base_url, example.dataflow, *MAPS)
        dismiss_toasts(page)
        _drew(page, MAPS)
        assert asked, "the maps asked for no street"
        yield example


def _drew(page, maps: list[str]) -> None:
    for chart in CHARTS:
        assert_vega_canvas_rendered(page, chart, timeout=RUN_MS)
    for node in maps:
        assert_autark_map_drawn(page, node, timeout=RUN_MS)


def _table(page, tab: int) -> list[dict]:
    """The rows of one tab of **Totals**, by their columns' names."""
    view = node_locator(page, TOTALS)
    view.locator(TABS).nth(tab).click()
    held = view.locator("table").first.evaluate(_TABLE_JS)
    names = [next((part for part in column.split() if part), column) for column in held["columns"]]
    return [dict(zip(names, row)) for row in held["rows"]]


def _gained(page) -> dict[str, tuple]:
    """What the second tab says of each area: which scenarios, and the hectares that gain more than 30 and 60 minutes."""
    try:
        return {row["area"]: (row["from"], row["to"], float(row["past_30_minutes_ha"]), float(row["past_60_minutes_ha"])) for row in _table(page, 1)}
    except (KeyError, ValueError):
        return {}


def _answers(page, first_day: str, where: str, scenario: str, *, canvas: bool = True) -> None:
    """**Totals** gives the walkthrough's hectares for *scenario* over the city without the towers. On the canvas it is
    brought into view first."""
    if canvas:
        frame_nodes(page, [TOTALS])
    told = GAINED[(first_day, where, scenario)]

    def near() -> bool:
        row = _gained(page).get(where)
        return bool(row) and row[:2] == ("Without the towers", scenario) and all(abs(got - want) <= NEAR for got, want in zip(row[2:], told))

    _wait_until(page, near, True, f"{scenario} from {first_day}: {told} ha of {where}", timeout_ms=RUN_MS)


def _set(page, node_id: str, label: str, value: str) -> None:
    """Set a control of a node: on its Widgets tab, which lists the widgets of a node's own code with Edit and Delete and
    a package's as its controls alone, or on its tile of the dashboard, which keeps that tab hidden behind its controls."""
    controls = node_locator(page, node_id).locator("[data-widgets-panel], [data-widget-controls]")
    control = controls.get_by_label(label, exact=True).locator("visible=true")
    control.fill(value)
    # A value is the node's once it has stood a moment, or as the control is left.
    control.press("Tab")


def _rows(page, chart: str, *keys: str) -> list[list]:
    return page.evaluate(_ROWS_JS, [chart, list(keys)]) or []


class TestTowersOnThePark:
    def test_a_run_gives_the_walkthroughs_answers(self, park: _Example, workflow_page):
        page = workflow_page
        _answers(page, NOVEMBER, PARK, BUILT)
        assert node_locator(page, TOTALS).locator(TABS).count() == 3, "the shade in each scenario, what changes, and the raster of the change"
        minutes = {row["scenario"]: float(row["mean_minutes"]) for row in _table(page, 0) if row["area"] == PARK}
        assert minutes == {"Without the towers": pytest.approx(117, abs=1), BUILT: pytest.approx(135, abs=1), HALF: pytest.approx(124, abs=1)}

        ranked = sorted(_rows(page, TOP, "rank", "name", "shade_minutes"))[:5]
        assert [name for _rank, name, _minutes in ranked] == ["Central Park Tower", "One57", "220 Central Park South", "Solow Building", "Deutsche Bank Center"]
        assert [value for _rank, _name, value in ranked[:3]] == [pytest.approx(told, abs=0.2) for told in (9.0, 8.2, 7.7)]
        months = dict(_rows(page, MONTHS, "name", "shade_ha"))
        assert (months["Dec"], months["Jun"]) == (pytest.approx(40, abs=0.5), pytest.approx(3, abs=0.3))
        assert max(months, key=months.get) == "Dec" and min(months, key=months.get) == "Jun"

    def test_a_building_clicked_in_the_ranking_lights_on_the_map(self, park: _Example, workflow_page):
        page = workflow_page
        building = next(building for rank, building in _rows(page, TOP, "rank", "building_id") if rank == 1)
        frame_nodes(page, [TOP])
        dismiss_toasts(page)
        middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, [TOP, "building_id", building])
        assert middle, f"{TOP} draws no bar for {building}"
        x, y = assert_in_view(page, *middle, "the first bar")
        assert page.evaluate(_ON_TOP_JS, [f"#vega{TOP} canvas", x, y]), "something covers the first bar"
        page.mouse.click(x, y)
        _wait_until(page, lambda: sorted(set(page.evaluate(_VEGA_LIT_KEYS_JS, [TOP, "building_id"]) or [])), [building], "the bar clicked is lit")
        _wait_until(page, lambda: sorted(set((page.evaluate(_MAP_LIT_KEYS_JS, [CASTERS_MAP, "building_id"]) or {}).get("lit") or [])), [building], "and its building on the map")

    def test_shorter_towers_and_summer_give_the_other_answers(self, park: _Example, workflow_page):
        page = workflow_page
        frame_nodes(page, [CHANGE])
        _open_tab(page, CHANGE, "widgets")
        _set(page, CHANGE, "To scenario", "3")
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, NOVEMBER, PARK, HALF)

        frame_nodes(page, [DAYS])
        _open_tab(page, DAYS, "widgets")
        _set(page, DAYS, "First day, or any of the year", JUNE)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, JUNE, STREETS, HALF)
        frame_nodes(page, [CHANGE])
        _open_tab(page, CHANGE, "widgets")
        _set(page, CHANGE, "To scenario", "2")
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, JUNE, STREETS, BUILT)

        # Back as it opens, for the scenes after this one.
        frame_nodes(page, [DAYS])
        _open_tab(page, DAYS, "widgets")
        _set(page, DAYS, "First day, or any of the year", NOVEMBER)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, NOVEMBER, PARK, BUILT)

    def test_a_study_area_drawn_on_the_map_gets_rows_of_its_own(self, park: _Example, workflow_page):
        page, edit = workflow_page, node_locator(workflow_page, STUDY_AREA)
        # The node stands among those that load, far from the map: one goes to it, and back.
        frame_nodes(page, [STUDY_AREA])
        dismiss_toasts(page)
        _open_layer(page, STUDY_AREA, "add", "study_area")
        frame_nodes(page, [SHADE_MAP])
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{SHADE_MAP}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        # A piece of the park's open middle, away from the buildings that stand in front of it.
        for points, corner in enumerate(((0.46, 0.40), (0.56, 0.40), (0.55, 0.48), (0.45, 0.48)), 1):
            page.mouse.click(*at_fraction(canvas, corner))
            expect(edit.get_by_test_id("interaction-drawn")).to_contain_text(f"{points} point", timeout=10000)
        frame_nodes(page, [STUDY_AREA])
        edit.get_by_test_id("interaction-finish").click()
        form = edit.get_by_test_id("interaction-property-form")
        form.get_by_test_id("interaction-field-name").fill("The meadow")
        form.get_by_test_id("interaction-form-submit").click()
        _commit(page, STUDY_AREA, [STUDY_AREA, "study-area-shade", CHANGE], [SHADE_MAP], below=len(_below(FLOW, STUDY_AREA)))
        frame_nodes(page, [TOTALS])
        _wait_until(page, lambda: list(_gained(page)), [PARK, "The meadow", STREETS], "each area has a row, and the rest of the ground", timeout_ms=RUN_MS)
        _answers(page, NOVEMBER, PARK, BUILT)

        # Taken back, the park is the one area again.
        frame_nodes(page, [STUDY_AREA])
        edit.get_by_test_id("interaction-undo").click()
        edit.get_by_test_id("interaction-update").click()
        frame_nodes(page, [TOTALS])
        _wait_until(page, lambda: list(_gained(page)), [PARK, STREETS], "the park alone is studied again", timeout_ms=RUN_MS)
        # The nodes further down run on after the table has its rows.
        wait_for_run_guard_released(page, timeout_ms=RUN_MS)

    def test_a_visitor_with_no_sign_in_compares_and_changes_the_season_on_the_dashboard(
        self, park: _Example, workflow_frontend: "FrontendPage", workflow_page, browser, monkeypatch, record_property,
    ):
        page = workflow_page
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, NOVEMBER, PARK, BUILT)
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _Visitor(browser, park.backend)
        # The window of a full screen of 1920 by 1080, or near it.
        visitor.page.set_viewport_size({"width": 1960, "height": 1080})
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        try:
            with street_tiles(visitor.page):
                visitor.opens(_serve_hosted(workflow_frontend, park.backend, monkeypatch), park.dataflow)
                visitor.waits_for("what the owner's run kept", lambda: _drew(visitor.page, PINNED_MAPS))
                visitor.waits_for("the owner's answers", lambda: _answers(visitor.page, NOVEMBER, PARK, BUILT, canvas=False))
                assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
                carried = visitor.page.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
                record_property("dashboard_page_mb", round(carried / 1e6, 2))
                assert carried < 25e6 * 0.75

                _set(visitor.page, CHANGE, "To scenario", "3")
                visitor.waits_for("the shorter towers", lambda: _answers(visitor.page, NOVEMBER, PARK, HALF, canvas=False))
                # What this control compares is saved with the dataflow and not on the page: the server reads it there.
                assert _steps_sent(visitor.asked) == [], "the page measured the shade again" + visitor.story()
                picked = time.monotonic()
                _set(visitor.page, DAYS, "First day, or any of the year", JUNE)
                visitor.waits_for("summer", lambda: _answers(visitor.page, JUNE, STREETS, HALF, canvas=False))
                record_property("another_season_seconds", round(time.monotonic() - picked, 1))
                visitor.waits_for("the maps of summer", lambda: _drew(visitor.page, PINNED_MAPS))
                sent = {line.rsplit("/steps/", 1)[1].split("?", 1)[0] for line in _steps_sent(visitor.asked)}
                assert {"without-shade", "built-shade", "half-shade", "who-casts-it"} <= sent, f"the visitor's page measured {sorted(sent)}{visitor.story()}"

                # What is compared next is of the season picked before it, and not of the owner's, whose shade is the saved one.
                _set(visitor.page, CHANGE, "To scenario", "2")
                visitor.waits_for("summer with the towers as built", lambda: _answers(visitor.page, JUNE, STREETS, BUILT, canvas=False))
                assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()

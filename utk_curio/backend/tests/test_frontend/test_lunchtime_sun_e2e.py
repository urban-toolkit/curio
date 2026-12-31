"""Example 54 as a person uses it: where it is sunny at lunchtime, in and around a park.

The example (``docs/examples/54-lunchtime-sun.json``) measures five kinds of
place with the nodes of the Shade package, on the browser's graphics card. Here
is what its walkthrough tells the reader to do:

- a run gives the answers that the walkthrough opens with, and each chart names
  its day and its hours. Every bench at each step and every street is held to
  exact rays through the same buildings (``_support/lunchtime_sun.py``);
- a street, a bench and a building clicked in their charts light up on their
  maps, and, once the click is taken back, a street picked on its map lights its
  bar alone;
- another day, set on the Widgets tab of **Day and hours**, reaches all five
  cases with one Run All;
- the dashboard, for a visitor with no sign-in: it shows what the owner ran, and
  another day picked on its tile is measured in the visitor's own browser.

The maps and the Shade nodes need WebGPU, so these run on a GPU runner
(``runner_split.py``). What its other nodes do is ``tests/test_lunchtime_sun.py``'s.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

from utk_curio.backend.tests._support.lunchtime_sun import FLOW, NODES, TOLD, benches_by_hand, made, streets_by_hand
from .test_autark_tile_selection_e2e import _sign_in, _standing
from .test_dashboard_page_e2e import _runs_started, _serve_hosted, _steps_sent, _Visitor
from .test_map_tiles_e2e import _new_dataflow
from .test_photo_tiles_map_e2e import RUN_MS, _open_and_run
from .test_tile2net_south_loop_e2e import _Example
from .test_widget_tags_e2e import _open_tab
from .test_workflows import _MAP_LIT_KEYS_JS, _ON_TOP_JS, _VEGA_LIT_KEYS_JS, _VEGA_MARK_MIDDLE_JS, _wait_until
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    run_all_and_wait,
    save_dataflow,
    save_workflow_test_screenshot,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "lunchtime-sun"
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
CHARTS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/vis-vega"]
MAPS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/autk-grammar"]
SHADE = [node_id for node_id, node in NODES.items() if node["type"] in ("curio.shade/measure-shade", "curio.shade/shade-casters")]
STREETS, BENCHES, CASTERS = "streets-chart", "benches-chart", "casters-chart"
STREETS_MAP, BENCHES_MAP, CASTERS_MAP, GROUND_MAP = "streets-map", "benches-map", "casters-map", "ground-map"
DAY = "day-and-hours"
MARCH, DECEMBER = "March equinox", "December solstice"
#: The day and the hours as a chart writes them above it.
WRITTEN = {MARCH: ("March equinox (March 20, 2027)", "11:00 AM EDT to 2:00 PM EDT"), DECEMBER: ("December solstice (December 21, 2027)", "11:00 AM EST to 2:00 PM EST")}
#: The fewest minutes in shade of a square of the park's ground, the low end of its map's scale. One square can be a step off.
LEAST, A_STEP = {MARCH: 0, DECEMBER: 45}, 15

# The values of *keys* in each row of the input *name* of a chart; null before the chart has a view.
_ROWS_JS = """([id, name, keys]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    return view ? view.data(name).map((row) => keys.map((key) => row[key])) : null;
}"""

# Every text a chart draws as a mark.
_WORDS_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    const words = [];
    const visit = (mark) => {
        if (mark.marktype === "group") for (const group of mark.items || []) (group.items || []).forEach(visit);
        else if (mark.marktype === "text" && mark.role === "mark") for (const item of mark.items || []) words.push(String(item.text));
    };
    visit(view.scenegraph().root);
    return words;
}"""


@pytest.fixture(scope="class")
def lunch(workflow_page, workflow_frontend: "FrontendPage", current_server: str) -> Iterator[_Example]:
    """The example as the dataflow of a new account, which both scenes open."""
    workflow_page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(workflow_page, workflow_frontend.base_url, current_server, "lunch_reader")
    yield _Example(current_server, token, _new_dataflow(current_server, token, SPEC))


def _open_as_it_ships(page, base: str, example: _Example) -> None:
    """Open the example as it ships and run it to the end of every view."""
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    api_json(f"{example.backend}/api/projects/{example.dataflow}", example.token, method="PUT", payload={"spec": SPEC})
    _open_and_run(page, base, example.dataflow, *MAPS)
    _drew(page)


def _drew(page) -> None:
    """Each chart drew its marks, and each map its features."""
    for chart in CHARTS:
        assert_vega_canvas_rendered(page, chart, timeout=RUN_MS)
    for node in MAPS:
        assert_autark_map_drawn(page, node, timeout=RUN_MS)


def _rows(page, chart: str, *keys: str, of: str = "input_0") -> list[list]:
    return page.evaluate(_ROWS_JS, [chart, of, list(keys)]) or []


def _by_bench(page) -> dict[str, list[float]]:
    """Each bench's minutes in the sun at each step, in the order of time."""
    steps: dict[str, list] = {}
    for bench, moment, sun in _rows(page, BENCHES, "bench", "time", "sun_minutes"):
        steps.setdefault(bench, []).append((moment, sun))
    return {bench: [sun for _moment, sun in sorted(of_it)] for bench, of_it in steps.items()}


def _days_drawn(page) -> set[str]:
    """The days that the three charts draw."""
    return {day for chart, of in ((STREETS, "input_0"), (BENCHES, "input_0"), (CASTERS, "input_1")) for day, in _rows(page, chart, "period", of=of)}


def _answers(page, day: str) -> None:
    """The charts and the park's map show *day*, and give the answers that the
    walkthrough has for it."""
    _wait_until(page, lambda: _days_drawn(page), {day}, "the day of the three charts", timeout_ms=RUN_MS)
    told, benches = TOLD[day], [sum(minutes) for minutes in _by_bench(page).values()]
    assert len(benches) == 47
    assert (sum(sun >= 180 for sun in benches), sum(sun >= 90 for sun in benches)) == (told["always"], told["half"])
    street, minutes = max(_rows(page, STREETS, "street", "sun_minutes"), key=lambda row: row[1])
    assert street == told["street"] and minutes == pytest.approx(told["minutes"], abs=1)
    # The buildings' chart reads its day from an input of its own, which can reach it before that day's buildings do.
    def first_building() -> list:
        return min(_rows(page, CASTERS, "name", "share", "rank"), key=lambda row: row[2], default=[None, None, None])

    _wait_until(page, lambda: first_building()[0], told["building"], "the building that shades the park most", timeout_ms=RUN_MS)
    assert first_building()[1] == pytest.approx(told["part"], abs=0.01)

    for chart in CHARTS:
        _wait_until(page, lambda chart=chart: set(WRITTEN[day]) <= set(page.evaluate(_WORDS_JS, chart) or []), True, f"{chart} writes {WRITTEN[day]}")
    assert f"In the sun all the time: {told['always']} of 47. At least half of it: {told['half']}." in page.evaluate(_WORDS_JS, BENCHES)
    # The one case with a map alone: the ends of its scale come from the ground as it was measured.
    def runs_over_the_ground() -> bool:
        ends = _ends_of_the_ground(page)
        return bool(ends) and abs(ends[0] - LEAST[day]) <= A_STEP and ends[1] == 180

    _wait_until(page, runs_over_the_ground, True, f"the scale of the park's ground runs from {LEAST[day]} to 180 minutes", timeout_ms=RUN_MS)


def _ends_of_the_ground(page) -> list[int]:
    """The two ends of the scale in the legend of the park's map, to a minute."""
    ends = re.search(r"Minutes in shade\. When: see Day and hours\s*(\d+\.\d\d)\s*(\d+\.\d\d)", node_locator(page, GROUND_MAP).text_content() or "")
    return [round(float(end)) for end in ends.groups()] if ends else []


def _lights(page, view: str, key: str, expected: str | None, when: str) -> None:
    """*view* lights the rows of *expected* alone, or none."""
    def lit():
        found = page.evaluate(_VEGA_LIT_KEYS_JS, [view, key]) if view in CHARTS else (page.evaluate(_MAP_LIT_KEYS_JS, [view, key]) or {}).get("lit")
        return None if found is None else sorted(set(found))

    _wait_until(page, lit, [] if expected is None else [expected], f"{when}, {view} lights")


def _click(page, chart: str, key: str, value: str) -> None:
    """Click the mark of *chart* whose row holds *value* in *key*."""
    frame_nodes(page, [chart])
    dismiss_toasts(page)
    middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, [chart, key, value])
    assert middle, f"{chart} draws nothing for {value!r}"
    x, y = assert_in_view(page, *middle, f"{value!r} in {chart}")
    assert page.evaluate(_ON_TOP_JS, [f"#vega{chart} canvas", x, y]), f"something covers {value!r} in {chart}"
    page.mouse.click(x, y)


def _pick_the_day(page, day: str) -> None:
    """Pick *day* in **Days** of **Day and hours**, whose Widgets tab holds its
    controls alone on the canvas, as its tile does on the dashboard."""
    control = node_locator(page, DAY).locator("[data-widget-controls]").get_by_label("Days", exact=True)
    control.select_option(day)
    # A value is the node's once it has stood a moment, or as the control is left.
    control.press("Tab")


def _take_the_click_back(page, chart: str, linked: str, key: str) -> None:
    """Double-click the corner of *chart*, beside its marks, which Vega-Lite
    takes as none picked. A pick on a map adds to what is lit there."""
    box = page.locator(f"#vega{chart} canvas").first.bounding_box()
    page.mouse.dblclick(*assert_in_view(page, box["x"] + box["width"] - 2, box["y"] + 2, f"the corner of {chart}"))
    for view in (chart, linked):
        _lights(page, view, key, None, "once the click is taken back")


def _pick_the_street(page, street: str) -> None:
    """Double-click *street* on its map, where no other street is near."""
    import shapely

    streets = made("nearby-streets").to_crs(3395).set_index("street").geometry
    others = streets.drop(street).union_all()
    line = max(shapely.get_parts(streets[street]), key=lambda part: part.length)
    spot = max((line.interpolate(at / 40, normalized=True) for at in range(4, 37)), key=lambda point: point.distance(others))
    frame_nodes(page, [STREETS_MAP])
    dismiss_toasts(page)
    seen, box = _standing(page, STREETS_MAP), page.locator(f"#autk-grammar-map-{STREETS_MAP}").bounding_box()
    page.mouse.dblclick(*assert_in_view(
        page, box["x"] + box["width"] * (0.5 + (spot.x - seen.x) / seen.metres / seen.width),
        box["y"] + box["height"] * (0.5 - (spot.y - seen.y) / seen.metres / seen.height), f"{street} on its map"))


class TestLunchtimeSun:
    def test_the_five_cases_answer_light_each_other_and_follow_another_day(
        self, lunch: _Example, workflow_frontend: "FrontendPage", workflow_page,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, lunch)

        # 1. The answers the walkthrough opens with, and the same by exact rays.
        _answers(page, MARCH)
        by_node, by_hand = _by_bench(page), benches_by_hand(MARCH)
        assert set(by_node) == set(by_hand)
        apart = [(bench, step, exact, node) for bench, minutes in by_hand.items() for step, (exact, node) in enumerate(zip(minutes, by_node[bench])) if exact != node]
        assert len(apart) <= 3, f"steps of the 564 where a bench is not as exact rays have it: {apart}"
        by_node, by_hand = dict(_rows(page, STREETS, "street", "sun_minutes")), streets_by_hand(MARCH)
        assert by_node == {street: pytest.approx(minutes, abs=2) for street, minutes in by_hand.items()}
        assert by_node["Chambers Street"] == pytest.approx(by_hand["Chambers Street"], abs=1)

        # 2. What is clicked in a chart lights on its map, and a street picked there lights its bar.
        _click(page, STREETS, "street", "Broadway")
        _lights(page, STREETS_MAP, "street", "Broadway", "after a click on its bar")
        _take_the_click_back(page, STREETS, STREETS_MAP, "street")
        _pick_the_street(page, "Centre Street")
        _lights(page, STREETS, "street", "Centre Street", "after a pick on the map")
        bench = next(iter(_by_bench(page)))
        _click(page, BENCHES, "bench", bench)
        _lights(page, BENCHES_MAP, "bench", bench, "after a click on its row")
        building_id = min(_rows(page, CASTERS, "building_id", "rank"), key=lambda row: row[1])[0]
        _click(page, CASTERS, "building_id", building_id)
        _lights(page, CASTERS_MAP, "building_id", building_id, "after a click on its bar")

        # 3. Another day, set once, reaches all five.
        frame_nodes(page, [DAY])
        _open_tab(page, DAY, "widgets")
        _pick_the_day(page, DECEMBER)
        page.wait_for_function(
            """([id, day]) => (window.__curio_reactFlow.getNodes().find((node) => node.id === id)?.data.widgets ?? [])
                .some((widget) => widget.name === "period" && widget.value === day)""",
            arg=[DAY, DECEMBER], timeout=15000,
        )
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _answers(page, DECEMBER)
        assert sum(not any(minutes) for minutes in _by_bench(page).values()) == 6, "benches that are never in the sun"
        _drew(page)

    def test_a_visitor_with_no_sign_in_picks_another_day_on_the_dashboard(
        self, lunch: _Example, workflow_frontend: "FrontendPage", workflow_page, browser, monkeypatch, record_property,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, lunch)
        save_dataflow(page)
        page.goto("about:blank")
        hosted = _serve_hosted(workflow_frontend, lunch.backend, monkeypatch)
        visitor = _Visitor(browser, lunch.backend)
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        try:
            visitor.opens(hosted, lunch.dataflow)
            visitor.waits_for("what the owner's run kept", lambda: _drew(visitor.page))
            visitor.waits_for("the answers of the owner's day", lambda: _answers(visitor.page, MARCH))
            assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
            save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
            carried = visitor.page.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
            record_property("dashboard_page_mb", round(carried / 1e6, 2))
            assert carried < 25e6 / 2

            picked = time.monotonic()
            _pick_the_day(visitor.page, DECEMBER)
            visitor.waits_for("the answers of the day picked", lambda: _answers(visitor.page, DECEMBER))
            record_property("another_day_seconds", round(time.monotonic() - picked, 1))
            visitor.waits_for("the maps of the day picked", lambda: _drew(visitor.page))
            sent = {line.rsplit("/steps/", 1)[1].split("?", 1)[0] for line in _steps_sent(visitor.asked)}
            assert set(SHADE) <= sent, f"the visitor's page measured {sorted(sent)}{visitor.story()}"
            assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()

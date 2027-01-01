"""Example 44 as a person uses it: what a new tower takes from the windows around it.

The example (``docs/examples/44-views-a-tower-takes.json``) looks out of each
window near a new tower, with it and without it. A run gives the walkthrough's
losses, a click on a bar lights the windows of its building, a building taken
away on the map is measured as the tower was, and a visitor of the dashboard
colors the map by another class, on a scale of its own.

The maps and the pass need WebGPU, so these run on a GPU runner
(``runner_split.py``).
"""

from __future__ import annotations

import json

import pytest

from .test_dashboard_page_e2e import _enter, _serve_hosted, _steps_sent
from .test_map_edits_e2e import _commit
from .test_map_edits_e2e import _open as _open_layer
from .test_view_field_e2e import EXAMPLES, RUN_MS, SHOWN_MS, _pixels, _set, _unlike, _visitor_of
from .test_workflows import _MAP_LIT_KEYS_JS, _VEGA_MARK_MIDDLE_JS, _stored_rows, _wait_until
from .utils import (
    INTERACTION_VIEWPORT,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_workflow_test_screenshot,
    wait_for_run_guard_released,
)

pytestmark = pytest.mark.accounts

TOWER = json.loads((EXAMPLES / "44-views-a-tower-takes.json").read_text(encoding="utf-8"))
BEEKMAN = "way/278087102"

# The class of each bar that a Vega-Lite chart draws, with the color it is painted in. A class of which no window loses has a bar
# of no width.
_BARS_JS = """(id) => {
    const bars = [];
    const walk = (held) => (held.items || []).forEach((item) => {
        if (held.marktype === 'rect' && item.width > 0 && item.datum && item.datum.class) bars.push([item.datum.class, item.fill || null]);
        walk(item);
    });
    walk(window.__curioVegaViews['vega' + id].scenegraph().root);
    return bars;
}"""


@pytest.fixture(scope="class")
def tower(workflow_page, workflow_frontend, current_server):
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    session = _enter(page, workflow_frontend, current_server, prefix="tower_views", spec=TOWER)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    yield session


def _losses(page) -> dict[str, int]:
    """How many windows lose more than a point of each class."""
    lost: dict[str, int] = {}
    for row in _stored_rows(page, "loss-by-class"):
        lost[row["class"]] = lost.get(row["class"], 0) + row["windows"]
    return lost


class TestTower:
    def test_a_run_gives_the_walkthroughs_losses(self, tower, workflow_page, record_property):
        page = workflow_page
        windows = _stored_rows(page, "window-changes")
        assert len(windows) == pytest.approx(4_963, abs=5) and len({row["building_id"] for row in windows}) == 52
        lost = _losses(page)
        record_property("windows_and_losses", json.dumps([len(windows), lost]))
        assert (lost["sky"], lost["tree"], lost["water"]) == (pytest.approx(529, abs=10), pytest.approx(426, abs=10), pytest.approx(90, abs=6)), lost
        rows = _stored_rows(page, "loss-by-class")
        assert rows[0]["building_id"] == BEEKMAN and rows[0]["name"] == "100 Beekman Street"
        assert min(row["change_sky"] for row in windows) == pytest.approx(-28, abs=1)

    def test_a_click_on_a_bar_lights_the_windows_of_its_building(self, tower, workflow_page):
        page = workflow_page
        frame_nodes(page, ["loss-chart", "lost-views"])
        dismiss_toasts(page)
        before = _pixels(page, "lost-views")
        middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, ["loss-chart", "building_id", BEEKMAN])
        assert middle, "the chart draws no bar for 100 Beekman Street"
        page.mouse.click(*assert_in_view(page, *middle, "the bar"))
        lit = lambda: (page.evaluate(_MAP_LIT_KEYS_JS, ["lost-views", "building_id"]) or {}).get("lit") or []  # noqa: E731
        own = sum(row["building_id"] == BEEKMAN for row in _stored_rows(page, "window-changes"))
        _wait_until(page, lambda: (len(lit()), set(lit())), (own, {BEEKMAN}), "the map lights the windows of its building", timeout_ms=SHOWN_MS)
        assert _unlike(before, _pixels(page, "lost-views")) > 0.002, "the lit windows do not show"

    def test_a_building_taken_away_is_measured_too(self, tower, workflow_page):
        """The tower switched off and a building of the city removed in its place: the windows around it gain sky."""
        page, editor, city = workflow_page, "tower-proposal", "proposal-map"
        frame_nodes(page, [editor])
        dismiss_toasts(page)
        edit = node_locator(page, editor)
        _open_layer(page, editor, "remove", "buildings")
        edit.get_by_label("Use edit 1", exact=True).uncheck()
        frame_nodes(page, [city])
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{city}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        remove = edit.get_by_test_id("interaction-remove-picked")
        for x, y in ((0.5, 0.45), (0.45, 0.4), (0.4, 0.45), (0.35, 0.4), (0.5, 0.35)):  # the first that is no street
            page.mouse.dblclick(*assert_in_view(page, canvas["x"] + x * canvas["width"], canvas["y"] + y * canvas["height"], "the map"))
            page.wait_for_timeout(1500)
            if remove.count() and remove.is_enabled():
                break
        frame_nodes(page, [editor])
        remove.click()
        measured = [editor, "near-the-proposal", "loss-by-class", "window-changes"]
        _commit(page, editor, measured, [city, "lost-views"], below=8)
        changes = _stored_rows(page, "window-changes")
        assert changes and max(row["change_sky"] for row in changes) > 1 and min(row["change_sky"] for row in changes) > -1
        # What they lose is the building, and the chart paints that too.
        assert _losses(page)["building"] > 0
        bars = lambda: page.evaluate(_BARS_JS, "loss-chart")  # noqa: E731
        _wait_until(page, lambda: "building" in {name for name, _ in bars()}, True, "the chart shows who no longer sees the building", timeout_ms=SHOWN_MS)
        assert all(color for _, color in bars()), bars()

        # The building back and the tower with it, as the dataflow opens, for the scene after this one.
        frame_nodes(page, [editor])
        edit.get_by_label("Delete edit 2", exact=True).click()
        edit.get_by_label("Use edit 1", exact=True).check()
        _commit(page, editor, measured, [city, "lost-views"], below=8)
        assert _losses(page)["sky"] == pytest.approx(529, abs=10)

    def test_a_visitor_colors_the_map_by_another_class_on_a_scale_of_its_own(self, tower, workflow_page, workflow_frontend, current_server, browser, monkeypatch, record_property):
        page, project = workflow_page, tower["project"]["id"]
        wait_for_run_guard_released(page, timeout_ms=RUN_MS)
        save_dataflow(page)
        page.goto("about:blank")
        visitor = _visitor_of(browser, current_server, (1760, 1080))
        seen = visitor.page
        try:
            visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
            visitor.waits_for("the map", lambda: assert_autark_map_drawn(seen, "lost-views", timeout=SHOWN_MS))
            visitor.waits_for("the chart", lambda: assert_vega_canvas_rendered(seen, "loss-chart", timeout=SHOWN_MS))
            save_workflow_test_screenshot(seen, "views-a-tower-takes", test_name="dashboard", sweep_toasts=True)
            carried = seen.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
            record_property("dashboard_page_mb", round(carried / 1e6, 2))
            assert carried < 25e6 * 0.75

            frames = seen.evaluate("() => window.__framesDrawn")
            middle = seen.evaluate(_VEGA_MARK_MIDDLE_JS, ["loss-chart", "building_id", BEEKMAN])
            seen.mouse.click(*middle)
            visitor.waits_for("the windows of the bar", lambda: _wait_until(
                seen, lambda: set((seen.evaluate(_MAP_LIT_KEYS_JS, ["lost-views", "building_id"]) or {}).get("lit") or []), {BEEKMAN}, "the map lights them", timeout_ms=SHOWN_MS))
            _wait_until(seen, lambda: seen.evaluate("() => window.__framesDrawn") > frames, True, "the click draws the map again")

            tile = node_locator(seen, "lost-views")
            _set(seen, "lost-views", "Class to show", "tree")
            visitor.waits_for("the losses of trees", lambda: _wait_until(seen, lambda: "Change of tree (points)" in tile.inner_text(), True, "the legend names the class", timeout_ms=SHOWN_MS))
            _set(seen, "lost-views", "Colors, from and to (points) from", "-10")
            _set(seen, "lost-views", "Colors, from and to (points) to", "10")
            visitor.waits_for("the scale of ten points", lambda: _wait_until(seen, lambda: "10.00" in tile.inner_text(), True, "the legend shows the scale", timeout_ms=SHOWN_MS))
            assert _steps_sent(visitor.asked) == [], "a color measured the windows again" + visitor.story()
            assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()

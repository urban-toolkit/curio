"""Example 43 as a person uses it: what can be seen from where.

The example (``docs/examples/43-view-field-lower-manhattan.json``) learns what is
seen from 22,701 places of Lower Manhattan and says it for any other. Here is
what its walkthrough tells the reader to do:

- a run gives the numbers it opens with: how far off the field is, what the
  windows of the tallest building see, and the places with a view of the river,
  which Autark looks from and mostly confirms;
- another class colors the same windows;
- a brush on the plot of the windows lights those inside it on the building;
- a building picked on the city map, and a run of what is below it, asks what
  its windows see;
- another place, height and direction are asked about at once;
- a brush on an axis of the views says what to look for;
- a row picked among the views found, and a run, puts a map where the eye was;
- the dashboard, for a visitor with no sign-in: another class, another place, and
  another search, which Autark checks in the visitor's own browser;
- a hosted guest runs every node in a copy of their own.

They run on one recorded training (``utils/stand_ins.py``), since no two machines
learn the same. The training itself, and the views it learns from, are
``test_view_field_learns_e2e.py``'s, and example 44's scenes
``test_tower_views_e2e.py``'s.

The maps and the passes need WebGPU, so these run on a GPU runner
(``runner_split.py``). What the other nodes do is
``test_packages/test_view_field_examples.py``'s.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from .test_dashboard_page_e2e import _enter, _runs_started, _serve_hosted, _steps_sent, _Visitor
from .test_hosted_guest_spatial_joins_e2e import _Sent
from .test_photo_tiles_map_e2e import _open as _open_canvas
from .test_widget_tags_e2e import _open_tab
from .test_workflows import _MAP_LIT_KEYS_JS, _stored_rows, _wait_until
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    close_after_routes,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    package_sources_planted,
    play_node_and_wait_for_its_run,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_workflow_test_screenshot,
    wait_for_node_done,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS, autark_view_element

pytestmark = pytest.mark.accounts

EXAMPLES = Path(REPO_ROOT, "docs", "examples")
FIELD = json.loads((EXAMPLES / "43-view-field-lower-manhattan.json").read_text(encoding="utf-8"))
PACKAGE = "curio.view-field@1"
CLASSES = ["building", "tree", "water", "road", "sidewalk", "surface", "beyond", "sky"]
#: How long one run may take, and a view to show what a person did.
RUN_MS, SHOWN_MS = 300_000, 60_000

# Where each axis of a node's parallel coordinates stands: its column, and the ends of its line.
_AXES_JS = """(id) => [...document.querySelectorAll(`.react-flow__node[data-id="${id}"] g.autk-pcoords-axis`)].map((axis) => {
    const line = (axis.querySelector('.domain') || axis).getBoundingClientRect();
    return {column: axis.getAttribute('autkBrushId'), x: line.x + line.width / 2, top: line.top, bottom: line.bottom};
})"""

# A node's parallel coordinates: how many lines it has, how many of them go anywhere, and the ticks of each axis, which are few on
# an axis of numbers and one for each value on an axis of names.
_LINES_JS = """(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const lines = [...node.querySelectorAll('path.autkMark')];
    return {lines: lines.length, drawn: lines.filter((line) => (line.getAttribute('d') || '').includes('L')).length,
            ticks: [...node.querySelectorAll('g.autk-pcoords-axis')].map((axis) => axis.querySelectorAll('.tick').length)};
}"""

# Counts the frames that the page's maps draw: a map takes its canvas's texture once for each.
_COUNT_FRAMES_INIT = """(() => {
    if (typeof GPUCanvasContext === 'undefined') return;
    const take = GPUCanvasContext.prototype.getCurrentTexture;
    window.__framesDrawn = 0;
    GPUCanvasContext.prototype.getCurrentTexture = function () { window.__framesDrawn += 1; return take.call(this); };
})()"""


def _set(page, node_id: str, label: str, value: str) -> None:
    """Set a control of a node, on its Widgets tab or on its tile of the dashboard: a menu's choice, or what a box holds."""
    controls = node_locator(page, node_id).locator("[data-widgets-panel], [data-widget-controls]")
    control = controls.get_by_label(label, exact=True).locator("visible=true")
    if control.evaluate("(element) => element.tagName") == "SELECT":
        control.select_option(value)
    else:
        control.fill(value)
    # A value is the node's once it has stood a moment, or as the control is left.
    control.press("Tab")


def _set_on_the_canvas(page, node_id: str, values: dict[str, str]) -> None:
    frame_nodes(page, [node_id])
    _open_tab(page, node_id, "widgets")
    for label, value in values.items():
        _set(page, node_id, label, value)


def _rows(page, chart: str) -> list[dict]:
    """The rows a Vega-Lite chart draws."""
    return page.evaluate("""(id) => ((window.__curioVegaViews || {})["vega" + id]?.data("input_0") ?? []).map((row) => ({...row}))""", chart)


def _seen_from_here(page) -> dict[str, float]:
    """What the field says of the one place asked about, by class, from the chart that shows it."""
    (row,) = _rows(page, "one-answer")[:1] or [{}]
    return {name: row.get(f"share_{name}") for name in CLASSES}


def _height(window: dict) -> float:
    """How high the middle of a window is, in metres."""
    middle = window["center"]
    return (json.loads(middle) if isinstance(middle, str) else middle)[2]


def _mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def _found(page) -> list[dict]:
    return _stored_rows(page, "estimate-and-truth", "found")


def _looked_for(page) -> dict:
    """The range that the search asked for of each class."""
    wanted = _stored_rows(page, "view-search")[0]["wanted"]
    return json.loads(wanted) if isinstance(wanted, str) else wanted


def _pixels(page, map_id: str) -> Image.Image:
    """A map as the frame that draws it holds it. An idle map's canvas can read as empty."""
    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, autark_view_element(map_id))
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")


def _unlike(one: Image.Image, other: Image.Image) -> float:
    """The share of the pixels of two pictures that differ."""
    pairs = list(zip(one.get_flattened_data(), other.resize(one.size).get_flattened_data()))
    return sum(max(abs(a - b) for a, b in zip(*pair)) > 12 for pair in pairs) / len(pairs)


def _shows_water_and_sky(page, map_id: str) -> bool:
    """Whether a map that stands at the river shows both, over a fifth of its picture each. Such a view can hold nothing else,
    where ``assert_autark_map_drawn`` asks for more than eight colors."""
    picture = _pixels(page, map_id)
    near = lambda one, other: max(abs(a - b) for a, b in zip(one, other)) <= 6  # noqa: E731
    pixels = list(picture.get_flattened_data())
    return all(sum(near(pixel, color) for pixel in pixels) > 0.2 * len(pixels) for color in ((0x4A, 0x90, 0xC2), (0xA9, 0xD3, 0xEE)))


def _run_from(page, *nodes: str) -> None:
    """Play each node in turn, as a person does down a branch."""
    for node_id in nodes:
        frame_nodes(page, [node_id])
        ended = play_node_and_wait_for_its_run(page, node_id, timeout_ms=RUN_MS)
        assert ended == "done", f"{node_id} ended {ended}"
    dismiss_toasts(page)


def _visitor_of(browser, current_server, size) -> _Visitor:
    visitor = _Visitor(browser, current_server)
    visitor.page.set_viewport_size({"width": size[0], "height": size[1]})
    visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    visitor.page.add_init_script(_COUNT_FRAMES_INIT)
    return visitor


@pytest.fixture(scope="class")
def field(workflow_page, workflow_frontend, current_server):
    """The example on the canvas of one account, run once, on the recorded training."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    with package_sources_planted(current_server, [PACKAGE]):
        session = _enter(page, workflow_frontend, current_server, prefix="view_field", spec=FIELD)
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        yield session


class TestViewField:
    def test_a_run_gives_the_walkthroughs_numbers(self, field, workflow_page, record_property):
        page = workflow_page
        errors = {(row["class"], row["who"]): row["error"] for row in _rows(page, "field-closeness")}
        assert (errors["all", "the field"], errors["all", "the nearest views"]) == (pytest.approx(0.0772, abs=5e-4), pytest.approx(0.0989, abs=5e-4))
        windows = _stored_rows(page, "window-estimates")
        assert len(windows) == 12_166 and len({row["building_id"] for row in windows}) == 1
        # Those on walls between two pieces of the tower have no share. What the others see of the sky, by how high they are.
        out = [row for row in windows if row["share_sky"] is not None]
        assert len(out) == 5_502 and all(row[f"share_{name}"] is None for row in windows if row["share_sky"] is None for name in CLASSES)
        sky = {name: _mean(row["share_sky"] for row in out if low <= _height(row) < high) for name, low, high in (("below 60 m", 0, 60), ("above 250 m", 250, 999))}
        found = _found(page)
        as_asked = [row for row in found if row["check"] == "as asked"]
        record_property("windows_see_sky", json.dumps(sky))
        record_property("river_places", json.dumps([[row[name] for name in ("view_id", "bearing", "field_water", "autark_water", "check")] for row in found]))
        assert sky == {"below 60 m": pytest.approx(0.076, abs=0.005), "above 250 m": pytest.approx(0.68, abs=0.005)}
        assert len(found) == 23 and len(as_asked) == pytest.approx(21, abs=1), f"Autark confirms {len(as_asked)} of {len(found)}"
        assert [row["rank"] for row in found] == list(range(1, 24)) and found[0]["check"] == "as asked"
        assert all(0.3 <= row["field_water"] <= 0.6 for row in found) and all(0.3 <= row["autark_water"] <= 0.6 for row in as_asked)
        said = _seen_from_here(page)
        assert max(said, key=said.get) == "sky" and sum(said.values()) == pytest.approx(1, abs=1e-3)

    def test_another_class_colors_the_same_windows(self, field, workflow_page):
        page = workflow_page
        frame_nodes(page, ["window-facades"])
        sky = _pixels(page, "window-facades")
        _set_on_the_canvas(page, "window-facades", {"Class to show": "water"})
        _run_from(page, "window-facades")
        frame_nodes(page, ["window-facades"])
        legend = node_locator(page, "window-facades")
        _wait_until(page, lambda: "Share of the view: water" in legend.inner_text(), True, "the legend names the class", timeout_ms=SHOWN_MS)
        assert _unlike(sky, _pixels(page, "window-facades")) > 0.01, "the windows kept their colors"
        _set_on_the_canvas(page, "window-facades", {"Class to show": "sky"})
        _run_from(page, "window-facades")

    def test_a_brush_on_the_facades_lights_the_windows_inside_it(self, field, workflow_page):
        """The plot has a line for each window with a view. A brush up to the top of its first axis lights those that see little but
        buildings, and no window between two pieces of the tower."""
        page, facades = workflow_page, "window-facades"
        frame_nodes(page, [facades])
        dismiss_toasts(page)
        plot = page.evaluate(_LINES_JS, facades)
        assert (plot["lines"], plot["drawn"]) == (5_502, 5_502) and len(plot["ticks"]) == 7 and max(plot["ticks"]) <= 12, plot
        first = page.evaluate(_AXES_JS, facades)[0]
        assert "building" in str(first["column"])
        at = lambda share: first["top"] + (1 - share) * (first["bottom"] - first["top"])  # noqa: E731
        page.mouse.move(*assert_in_view(page, first["x"], at(0.8), "the axis of the buildings"))
        page.mouse.down()
        for share in (0.85, 0.9, 0.95, 1, 1.05):
            page.mouse.move(first["x"], at(share))
        page.mouse.up()
        sees = {row["windowId"]: row["share_building"] for row in _stored_rows(page, "window-estimates")}
        lit = lambda: set((page.evaluate(_MAP_LIT_KEYS_JS, [facades, "windowId"]) or {}).get("lit") or [])  # noqa: E731
        surely = {window for window, share in sees.items() if share is not None and share > 0.82}
        assert len(surely) > 100
        _wait_until(page, lambda: surely <= lit(), True, "the map lights the windows that see little but buildings", timeout_ms=SHOWN_MS)
        beside = {window: sees[window] for window in lit() if sees[window] is None or sees[window] < 0.78}
        assert not beside, f"{len(beside)} windows outside the brush are lit: {dict(list(beside.items())[:3])}"
        page.mouse.click(*assert_in_view(page, first["x"], at(0.3), "the axis, beside the brush"))
        _wait_until(page, lambda: len(lit()), 0, "no window is lit once the brush is cleared", timeout_ms=SHOWN_MS)

    def test_a_building_picked_on_the_city_map_is_asked_about(self, field, workflow_page):
        page, city = workflow_page, "city-map"
        frame_nodes(page, [city])
        dismiss_toasts(page)
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{city}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        lit = lambda: sorted(set((page.evaluate(_MAP_LIT_KEYS_JS, [city, "building_id"]) or {}).get("lit") or []))  # noqa: E731
        for x, y in ((0.5, 0.5), (0.46, 0.46), (0.54, 0.54), (0.42, 0.52), (0.58, 0.46)):  # the first that is no street
            page.mouse.dblclick(*assert_in_view(page, canvas["x"] + x * canvas["width"], canvas["y"] + y * canvas["height"], "the map"))
            page.wait_for_timeout(1500)
            if lit():
                break
        (picked,) = lit()
        _run_from(page, "window-facades")
        assert {row["building_id"] for row in _stored_rows(page, "chosen-buildings", "picked")} == {picked}
        windows = _stored_rows(page, "window-estimates")
        sky = [row["share_sky"] for row in windows if row["share_sky"] is not None]
        assert {row["building_id"] for row in windows} == {picked} and sky and all(0 <= share <= 1 for share in sky)
        assert_autark_map_drawn(page, "window-facades", timeout=RUN_MS)

    def test_another_place_height_and_direction_are_asked_about(self, field, workflow_page):
        """From 30 m over Peck Slip, toward the East River and then back at the towers."""
        page, seen = workflow_page, {}
        for toward, bearing in (("the river", 135), ("the towers", 315)):
            _set_on_the_canvas(page, "one-place", {"Height": "30", "Looking toward": str(bearing)})
            _run_from(page, "one-answer")
            row = _stored_rows(page, "one-estimate")[0]
            assert row["bearing"] == bearing
            _wait_until(page, lambda: _seen_from_here(page), {name: row[f"share_{name}"] for name in CLASSES}, "the chart shows the answer", timeout_ms=SHOWN_MS)
            seen[toward] = _seen_from_here(page)
        assert seen["the river"]["sky"] > seen["the towers"]["sky"] and seen["the towers"]["building"] > seen["the river"]["building"] + 0.3, seen

    def test_a_brush_says_what_to_look_for(self, field, workflow_page):
        """From 60% down to 35% on the river's axis of Shares: Find Views looks for that and for nothing else."""
        page = workflow_page
        frame_nodes(page, ["view-shares"])
        dismiss_toasts(page)
        (river,) = [axis for axis in page.evaluate(_AXES_JS, "view-shares") if "water" in str(axis["column"])]
        at = lambda share: river["top"] + (1 - share) * (river["bottom"] - river["top"])  # noqa: E731
        page.mouse.move(*assert_in_view(page, river["x"], at(0.6), "the river's axis"))
        page.mouse.down()
        for share in (0.55, 0.5, 0.45, 0.4, 0.35):
            page.mouse.move(river["x"], at(share))
        page.mouse.up()
        _run_from(page, "view-search")
        wanted = _looked_for(page)
        assert list(wanted) == ["water"] and 0.34 <= wanted["water"][0] <= 0.4 and 0.52 <= wanted["water"][1] <= 0.61, wanted

        # With the brush cleared, the menu counts again.
        frame_nodes(page, ["view-shares"])
        page.mouse.click(*assert_in_view(page, river["x"], at(0.95), "the axis, beside the brush"))
        _run_from(page, "view-search")
        assert _looked_for(page) == {"water": [0.3, 0.6]}

    def test_a_row_picked_among_the_views_found_moves_the_map_there(self, field, workflow_page):
        page = workflow_page
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        frame_nodes(page, ["standing-view"])
        first = _pixels(page, "standing-view")
        frame_nodes(page, ["found-table"])
        row = node_locator(page, "found-table").locator("table.autk-table tbody tr").nth(11)
        row.scroll_into_view_if_needed()
        assert row.locator("td").first.inner_text().strip() == "12", "the table lists the best first"
        row.locator("td").first.click()
        _run_from(page, "standing-view")
        frame_nodes(page, ["standing-view"])
        _wait_until(page, lambda: _shows_water_and_sky(page, "standing-view"), True, "the map shows the river from there", timeout_ms=SHOWN_MS)
        assert _unlike(first, _pixels(page, "standing-view")) > 0.05, "the map still stands at the first place"

    def test_a_visitor_asks_for_another_view_from_another_place(self, field, workflow_page, workflow_frontend, current_server, browser, monkeypatch, record_property):
        page, project = workflow_page, field["project"]["id"]
        # The place and the building that the example opens on. The city map lost its pick as the scene before drew it again.
        opens = {widget["label"]: str(widget["default"]) for node in FIELD["dataflow"]["nodes"] if node["id"] == "one-place" for widget in node["metadata"]["widgets"]}
        _set_on_the_canvas(page, "one-place", {label: opens[label] for label in ("Height", "Looking toward")})
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        assert len(_stored_rows(page, "window-estimates")) == 12_166, "the windows of another building"
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _visitor_of(browser, current_server, (2420, 1560))
        seen = visitor.page
        try:
            visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
            for chart in ("field-closeness", "one-answer"):
                visitor.waits_for(chart, lambda chart=chart: assert_vega_canvas_rendered(seen, chart, timeout=SHOWN_MS))
            for map_id in ("window-facades", "found-places"):
                visitor.waits_for(map_id, lambda map_id=map_id: assert_autark_map_drawn(seen, map_id, timeout=SHOWN_MS))
            visitor.waits_for("the view from the first place", lambda: _wait_until(seen, lambda: _shows_water_and_sky(seen, "standing-view"), True, "the map shows the river", timeout_ms=SHOWN_MS))
            assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
            save_workflow_test_screenshot(seen, "view-field", test_name="dashboard", sweep_toasts=True)
            carried = seen.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
            record_property("dashboard_page_mb", round(carried / 1e6, 2))
            assert carried < 24e6

            # Another height, which the server's Python answers.
            before = _seen_from_here(seen)
            _set(seen, "one-place", "Height", "200")
            visitor.waits_for("the answer from 200 m up", lambda: _wait_until(seen, lambda: _seen_from_here(seen)["sky"] != before["sky"], True, "the chart changes", timeout_ms=SHOWN_MS))
            # The middle of One World Trade Center, as a search for its name gives it: what is seen out of its wall at that height,
            # where Autark sees 76% building and 24% sky.
            _set(seen, "one-place", "Place latitude", "40.713")
            _set(seen, "one-place", "Place longitude", "-74.01319")
            visitor.waits_for("the answer out of a building", lambda: _wait_until(
                seen, lambda: [round(_seen_from_here(seen)[name] or 0, 2) for name in ("building", "sky")], [0.77, 0.22], "the chart shows the view out of the wall", timeout_ms=SHOWN_MS))
            # Another class on the facades, which their map draws again by itself.
            _set(seen, "window-facades", "Class to show", "tree")
            visitor.waits_for("the facades by trees", lambda: _wait_until(
                seen, lambda: "Share of the view: tree" in node_locator(seen, "window-facades").inner_text(), True, "the legend names the class", timeout_ms=SHOWN_MS))
            # Another search: the menu lists what the field learned, and Autark looks from the places in the visitor's browser.
            menu = node_locator(seen, "view-search").locator("[data-widget-controls]").get_by_label("Look for", exact=True)
            assert [option for option in menu.locator("option").all_inner_texts() if option.strip()][-len(CLASSES):] == CLASSES
            _set(seen, "view-search", "Look for", "tree")
            table = node_locator(seen, "found-table")
            visitor.waits_for("the places with trees", lambda: _wait_until(seen, lambda: "autark_tree" in table.inner_text(), True, "the table shows trees", timeout_ms=RUN_MS))
            visitor.waits_for("the map of them", lambda: assert_autark_map_drawn(seen, "found-places", timeout=SHOWN_MS))
            assert any("/steps/search-check" in line for line in _steps_sent(visitor.asked)), "the visitor's browser looked from no place" + visitor.story()
            assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()


def test_a_hosted_guest_runs_every_node_in_a_copy_of_their_own(app_frontend, current_server, browser):
    """The guest's page sends each node to be run, the package's among them, and finds the places that the account finds."""
    flow = FIELD["dataflow"]
    guest = api_json(f"{current_server}/api/auth/signin/guest", "", method="POST", payload={})["user"]["username"]
    example = api_json(f"{current_server}/api/testing/stub-project", "", method="POST", payload={"username": guest, "name": flow["name"], "spec": FIELD})["id"]
    context = browser.new_context(viewport=INTERACTION_VIEWPORT)
    try:
        with package_sources_planted(current_server, [PACKAGE]):
            sent, page = _Sent(context), context.new_page()
            page.add_init_script(KEEP_VEGA_VIEWS_INIT)
            _open_canvas(page, app_frontend.base_url, example, "owner")
            run_all_and_wait(page, timeout_ms=RUN_MS)
            computed = [node["id"] for node in flow["nodes"] if not node["type"].endswith(("/note", "/vis-vega", "/autk-grammar"))]
            for each in (*computed, "search-check", "found-places", "window-facades"):
                wait_for_node_done(page, each, timeout_ms=RUN_MS)
            assert len(_found(page)) == 23
            assert_autark_map_drawn(page, "found-places", timeout=SHOWN_MS)
        assert set(computed) <= set(sent.played), f"the guest's page sent no run of {sorted(set(computed) - set(sent.played))}"
        assert not sent.followed, f"the guest's Run All followed a run on the server: {sent.followed[:5]}"
    finally:
        close_after_routes(context)

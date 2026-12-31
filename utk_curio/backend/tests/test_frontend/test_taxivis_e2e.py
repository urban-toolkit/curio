"""Example 51 as a person uses it: where do New York's taxis drop people off but rarely pick anyone up?

The example (``docs/examples/51-taxivis-new-york-trips.json``) asks for taxi trips by their two ends. Here a person does what
its walkthrough says:

- opens it and runs it: the charts show the four queries it asks about, and each map draws its layers, with the dots of the
  two maps of trip ends off;
- drags over the histogram of What trips are like from 20 to 32 minutes: the scatter plot keeps those trips, and both maps
  light them though their dots are off, until a double click lets go of them;
- shows the dots with the eye in a map's own menu, and hides them again;
- clicks a bar of Places compared, which lights its place on both maps of Place map, and double-clicks places on one of
  them, each of which joins those lit or leaves them, on the map and in the chart, which gives their numbers;
- moves a neighborhood into one of the four groups, draws a region that asks for nothing and an arrow into it, and commits
  them: the group has that neighborhood's trips too, and the arrow's are a fifth query in every view; undone and committed,
  the four are as they were;
- opens the dashboard as a visitor, with no sign-in: asks about another place, then for the nights on top of it, then shows
  another amount and drags over it, for which no node is computed again, and then asks for a range that no trip has, which
  empties the views and stops none of them;
- as a visitor asks about the trips that end in a place alone, then for a tip, for one day and for the places with the most trips:
  no view says that no trip starts there, no amount reads as thousandths, one day is a dot, and a place with too few trips has
  its row;
- runs it as a hosted guest, in a copy of their own.

The scenes share one dataflow of one account, run once. The numbers are held by ``test_packages/test_taxivis_example.py``.
The street map under the maps is answered in the page (``street_tiles``), so no request leaves the stack. The maps are
Autark's and need WebGPU, so these run on a GPU runner (``runner_split.py``).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect

from .test_dashboard_page_e2e import _enter, _runs_started, _serve_hosted, _step_outputs, _Visitor
from .test_hosted_guest_spatial_joins_e2e import _Sent
from .test_map_edits_e2e import _back_to_layers, _changed, _commit, _lit, _map_pixels
from .test_map_edits_e2e import _open as _open_layer
from .test_map_editor_layer_names_e2e import _wait_for_drawn
from .test_map_network_tools_e2e import _SCREEN_AT_JS
from .test_photo_tiles_map_e2e import _open as _open_canvas
from .test_workflows import _VEGA_MARK_MIDDLE_JS
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    autark_view_element,
    close_after_routes,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    park_pointer,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    street_tiles,
    wait_for_node_done,
    wait_for_run_guard_released,
)

pytestmark = pytest.mark.accounts

STEM = "taxivis"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "51-taxivis-new-york-trips.json")
SPEC = json.loads(EXAMPLE.read_text(encoding="utf-8"))
QUERY_MAP, PLACES, ENDS = MAPS = ("query-map", "place-maps", "end-maps")
HOURS, DAYS, RANKED, PANES, SMALL = CHARTS = ("hours-of-the-day", "through-the-days", "places-compared", "amount-panes", "small-maps")
EDITOR, ASK, WHICH = "drawn-queries", "asked-about", "trips-that-pass"
GROUPS = ["Harlem, East Harlem", "Midtown", "Upper East Side", "The Villages"]
#: Each map's tables as it opens, and how many features each has. A place outside the area that the maps show is on none.
DRAWN = {
    QUERY_MAP: {"area": 1, "places": 103, "input_1_2": 4},
    PLACES: {"area": 1, "input_1": 103, "input_1_1": 44, "input_1_2": 4},
    ENDS: {"area": 1, "density": 1, "queries": 4, "starts": 6000, "ends": 6000},
}
#: The histogram and the scatter plot of What trips are like, as Vega-Lite names them, each with its brush.
BARS, DOTS = ("concat_1_concat_0", "stretch"), ("concat_1_concat_1", "box")
#: The layer of dots in the menu of each map of trip ends.
DOTS_LAYER = "Dots: up to 1,500 trips of each query"
#: The time, in milliseconds, for the example's one run, and for a view to show what a person did.
RUN_MS, SHOWN_MS = 300_000, 60_000

#: Where a pane of a chart draws a value of its x and of its y, on the page; the middle of the pane for one left out.
_IN_PANE_JS = """([id, pane, x, y]) => {
    const view = (window.__curioVegaViews || {})["vega" + id], canvas = document.querySelector(`#vega${id} canvas`);
    if (!view || !canvas || !canvas.offsetWidth) return null;
    const box = canvas.getBoundingClientRect(), scale = [box.width / canvas.offsetWidth, box.height / canvas.offsetHeight];
    const pad = view.padding(), origin = view.origin();
    let held = null;
    const visit = (mark, dx, dy) => {
        if (mark.marktype !== "group") return;
        for (const group of mark.items || []) {
            const [gx, gy] = [dx + (group.x || 0), dy + (group.y || 0)];
            if (mark.name === pane + "_group") held = [gx, gy, group.width, group.height];
            for (const child of group.items || []) visit(child, gx, gy);
        }
    };
    visit(view.scenegraph().root, 0, 0);
    if (!held) return null;
    const px = x === null ? held[2] / 2 : view.scale(pane + "_x")(x), py = y === null ? held[3] / 2 : view.scale(pane + "_y")(y);
    return [box.left + (pad.left + origin[0] + held[0] + px) * scale[0], box.top + (pad.top + origin[1] + held[1] + py) * scale[1]];
}"""
#: What a brush of What trips are like holds, and the trips of the chart's own rows: each with its amounts, and whether the chart
#: shows it as picked.
_BRUSHED_JS = """([id, brush]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    const held = JSON.parse(JSON.stringify(view.signal(brush) || {}));
    return {held, trips: view.data("input_0").map(({match, number, interacted, ...amounts}) => ({match, number, picked: interacted === "1", amounts}))};
}"""
#: The queries that each chart with a color for each one shows, in their order.
_QUERIES_JS = """(charts) => charts.map((id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    try { return view.data("input_2").map((row) => row.query); } catch (error) { return null; }
})"""
#: Every text that a chart draws.
_TEXTS_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id], texts = [];
    const visit = (mark) => {
        if (mark.marktype === "text") texts.push(...(mark.items || []).map((item) => String(item.text)));
        if (mark.marktype === "group") for (const group of mark.items || []) (group.items || []).forEach(visit);
    };
    if (view) visit(view.scenegraph().root);
    return texts;
}"""
#: How many round dots a chart shows. The squares beside the queries' names are none.
_DOTS_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    let dots = 0;
    const visit = (mark) => {
        if (mark.marktype === "symbol") dots += (mark.items || []).filter((item) => (item.shape || "circle") === "circle" && item.opacity !== 0).length;
        if (mark.marktype === "group") for (const group of mark.items || []) (group.items || []).forEach(visit);
    };
    if (view) visit(view.scenegraph().root);
    return dots;
}"""
#: The tiles of a dashboard that hold more than they can show, and scroll. A map's own frame does by a few pixels.
_SCROLLING_JS = """() => [...document.querySelectorAll(".react-flow__node[data-id]")].filter((tile) => [...tile.querySelectorAll("*")].some(
    (part) => /auto|scroll/.test(getComputedStyle(part).overflowY) && part.scrollHeight - part.clientHeight > 8)).map((tile) => tile.dataset.id)"""
#: The places that a map of Place map lights, by the map's id.
_LIT_PLACES_JS = """async ([id, view]) => ((await window.__curio_mapState(id, view) || {}).input_1 || {lit: []}).lit.map((row) => row.place)"""
_PICKED_PLACES_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    return view ? view.data("input_0").filter((row) => row.interacted === "1").map((row) => row.place) : null;
}"""


def _until(page, read, expected, what: str) -> None:
    """Until *read* gives *expected*."""
    deadline = time.monotonic() + SHOWN_MS / 1000
    while (got := read()) != expected:
        if time.monotonic() >= deadline:
            raise AssertionError(f"{what}: {str(got)[:1500]}, not {str(expected)[:1500]}")
        page.wait_for_timeout(250)


def _queries(page) -> list | None:
    """The queries that the charts show, once all three that color by them show the same."""
    shown = page.evaluate(_QUERIES_JS, [HOURS, DAYS, PANES])
    return shown[0] if all(each == shown[0] for each in shown) else None


def _says(page, chart: str, text: str) -> bool:
    return any(text in said for said in page.evaluate(_TEXTS_JS, chart))


def _drew(page, maps=MAPS) -> None:
    """Every chart drew, and every map of *maps*, both of a node of two."""
    for each in maps:
        for view in range(1 if each == QUERY_MAP else 2):
            assert_autark_map_drawn(page, each, view=view, timeout=SHOWN_MS, attach_as=f"{each}-{view}")
    for each in CHARTS:
        assert_vega_canvas_rendered(page, each, timeout=SHOWN_MS)


def _drawn(page, node: str, table: str) -> int | None:
    """How many features of a table a node's maps draw. None while they are being drawn again: the old map gone is not the new
    one there."""
    return ((page.evaluate("(id) => window.__curio_mapState?.(id) ?? null", node) or {}).get(table) or {}).get("drawn")


def _seconds_until(page, changed: float, shows: dict) -> dict[str, float]:
    """How many seconds after *changed* each view of *shows* first shows what its check says, a map once its picture is there."""
    left, took = dict(shows), {}
    while left:
        for node, check in list(left.items()):
            if not check():
                continue
            if node in MAPS:
                for view in (0, 1):
                    assert_autark_map_drawn(page, node, view=view, timeout=SHOWN_MS)
            took[node] = round(time.monotonic() - changed, 1)
            left.pop(node)
        if left and time.monotonic() - changed > RUN_MS / 1000:
            raise AssertionError(f"{sorted(left)} did not show the change in {RUN_MS / 1000:.0f} s; the others took {took}")
        page.wait_for_timeout(100)
    return took


def _drag_over(page, pane: tuple[str, str], start: tuple, end: tuple) -> list[str]:
    """Drag over a pane of What trips are like from *start* to *end*, values of its axes, and give the trips it holds: the
    chart's own rows inside the range that its brush tells, by the brushed columns' names. Those are the trips it shows as
    picked, and the ones that both maps light."""
    name, brush = pane
    corners = [page.evaluate(_IN_PANE_JS, [PANES, name, *corner]) for corner in (start, end)]
    assert all(corners), f"the chart has no pane {name}"
    page.mouse.move(*assert_in_view(page, *corners[0], "the brush's start"))
    page.mouse.down()
    page.mouse.move(*assert_in_view(page, *corners[1], "the brush's end"), steps=12)
    page.mouse.up()
    park_pointer(page, bare=True)

    def now() -> tuple[list[str], list[str]]:
        told = page.evaluate(_BRUSHED_JS, [PANES, brush])
        ranges = {column: held for column, held in told["held"].items() if held}
        inside = [trip["match"] for trip in told["trips"]
                  if ranges and all(trip["amounts"][column] is not None and low <= trip["amounts"][column] <= high for column, (low, high) in ranges.items())]
        return sorted(inside), sorted(trip["match"] for trip in told["trips"] if trip["picked"])

    _until(page, lambda: bool(now()[0]) and now()[0] == now()[1], True, "the chart shows the trips under its brush as picked")
    held = now()[0]
    for table in ("starts", "ends"):
        _until(page, lambda table=table: _lit(page, ENDS, table, "match"), held, f"the map of {table} lights the trips under the brush")
    return held


def _let_go(page, pane: tuple[str, str]) -> None:
    """A double click on a pane lets go of its trips."""
    middle = page.evaluate(_IN_PANE_JS, [PANES, pane[0], None, None])
    page.mouse.dblclick(*assert_in_view(page, *middle, "the middle of the pane"))
    park_pointer(page, bare=True)
    for table in ("starts", "ends"):
        _until(page, lambda table=table: _lit(page, ENDS, table, "match"), [], f"the map of {table} lights nothing")


def _over(page, node: str, view: int, lon: float, lat: float) -> tuple[float, float]:
    """Where map number *view* of a node shows a place of the ground, on the page. The map looks straight down on World
    Mercator, through a lens of 45 degrees."""
    at = page.evaluate("([id, view]) => window.__curio_mapViews(id)?.[view] ?? null", [node, view])
    box = page.locator(f'canvas[id="autk-grammar-map-{autark_view_element(node, view)}"]').bounding_box()
    assert at and box and "crs" not in at, f"{node} shows no map of its own system: {at}, {box}"
    radius, eccentricity, sine = 6378137.0, 0.0818191908426215, math.sin(math.radians(lat))
    x = radius * math.radians(lon)
    y = radius * (math.atanh(sine) - eccentricity * math.atanh(eccentricity * sine))
    unit = 2 * at["eye"][2] * math.tan(math.radians(22.5)) / box["height"]
    return (box["x"] + box["width"] / 2 + (x - at["origin"][0] - at["eye"][0]) / unit,
            box["y"] + box["height"] / 2 - (y - at["origin"][1] - at["eye"][1]) / unit)


@pytest.fixture(scope="class")
def opened(workflow_page, workflow_frontend, current_server):
    """The example on the canvas of one account, run once."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    with street_tiles(page) as asked:
        session = _enter(page, workflow_frontend, current_server, prefix="taxivis", spec=SPEC)
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        _drew(page)
        assert asked, "the maps asked for no street"
        yield session


class TestTaxiVis:
    def test_it_opens_on_harlem_beside_three_other_groups(self, opened, workflow_page):
        page = workflow_page
        _until(page, lambda: _queries(page), GROUPS, "the charts show the four queries")
        _wait_for_drawn(page, DRAWN, "once the example ran")
        assert _says(page, HOURS, "91,000 start, 201,000 end") and _says(page, HOURS, "45 for every 100 that end")
        assert _says(page, SMALL, "Harlem, East Harlem: where the trips that start there end")
        assert _lit(page, ENDS, "starts", "match") == _lit(page, ENDS, "ends", "match") == []
        for each in (*MAPS, *CHARTS):
            save_node_closeup(page, STEM, each, test_name=f"opens-{each}", still=True, sweep_toasts=True)

    def test_a_drag_over_the_histogram_lights_its_trips_on_both_maps(self, opened, workflow_page):
        page = workflow_page
        frame_nodes(page, [PANES])
        dismiss_toasts(page)
        held = _drag_over(page, BARS, (20, None), (32, None))
        # As the walkthrough counts them, give or take those that lie on the brush's very ends.
        assert 480 < len(held) < 620, f"{len(held)} of the 6,000 trips take 20 to 32 minutes"
        for each in (PANES, ENDS):
            save_node_closeup(page, STEM, each, test_name=f"brushed-{each}", still=True, sweep_toasts=True)
        frame_nodes(page, [PANES])
        _let_go(page, BARS)

    def test_the_eye_in_a_maps_own_menu_shows_the_dots(self, opened, workflow_page):
        page, first = workflow_page, node_locator(workflow_page, ENDS).locator('[data-curio-autk-pane="map-0"]')
        frame_nodes(page, [ENDS])
        dismiss_toasts(page)
        first.locator('[id^="autkMapUi-"]').click()
        # The row of that layer: its eye comes first. The menu makes its rows anew at each press.
        eye = first.locator('[id^="layerListSection"] div').filter(has=page.get_by_text(DOTS_LAYER, exact=True)).last.get_by_role("button").first
        expect(eye).to_have_css("opacity", "0.25")
        off = _map_pixels(page, ENDS)
        eye.click()
        expect(eye).to_have_css("opacity", "1")
        _until(page, lambda: _changed(off, _map_pixels(page, ENDS)) > 0.005, True, "the map shows its dots")
        eye.click()
        expect(eye).to_have_css("opacity", "0.25")
        _until(page, lambda: _changed(off, _map_pixels(page, ENDS)) < 0.001, True, "the map hides its dots again")
        first.locator('[id^="autkMapUi-"]').click()

    def test_a_bar_and_a_place_on_the_map_find_each_other(self, opened, workflow_page):
        page = workflow_page
        lit = lambda: [page.evaluate(_LIT_PLACES_JS, [PLACES, view]) for view in ("balance", "measure")]  # noqa: E731
        frame_nodes(page, [RANKED])
        dismiss_toasts(page)
        page.mouse.click(*assert_in_view(page, *page.evaluate(_VEGA_MARK_MIDDLE_JS, [RANKED, "place", "Harlem"]), "Harlem's bar"))
        park_pointer(page, bare=True)
        _until(page, lit, [["Harlem"], ["Harlem"]], "both maps light the place of the bar")
        _until(page, lambda: _says(page, RANKED, "Harlem: 54,600 start, 128,500 end, 42 for every 100"), True, "the chart gives its numbers")

        # A double click on a map adds a place to those it has lit, here an airport, which is no row of this ranking. A second
        # one takes a place back, and one beside them all lets go of the rest. The line under the rows follows.
        for what, at, places, says in (
            ("JFK Airport", (-73.785, 40.643), ["Harlem", "JFK Airport"], "Harlem 42, JFK Airport 246 for every 100"),
            ("Harlem", (-73.945, 40.811), ["JFK Airport"], "JFK Airport: 220,400 start, 89,600 end, 246 for every 100"),
            ("no place", (-74.035, 40.77), [], "Click a bar, or double-click a map, to find a place."),
        ):
            frame_nodes(page, [PLACES])
            page.mouse.dblclick(*assert_in_view(page, *_over(page, PLACES, 0, *at), f"{what} on the first map"))
            park_pointer(page, bare=True)
            _until(page, lambda: sorted(page.evaluate(_LIT_PLACES_JS, [PLACES, "balance"])), places, f"the map lights these after a double click on {what}")
            _until(page, lambda: page.evaluate(_PICKED_PLACES_JS, RANKED), places, f"the chart marks these after a double click on {what}")
            _until(page, lambda says=says: _says(page, RANKED, says), True, f"the chart gives the numbers after a double click on {what}")

    def test_a_moved_neighborhood_and_an_arrow_into_a_region_change_what_is_asked(self, opened, workflow_page):
        page, edit = workflow_page, node_locator(workflow_page, EDITOR)

        def open_layer(action: str, layer: str) -> None:
            frame_nodes(page, [EDITOR])
            dismiss_toasts(page)
            _open_layer(page, EDITOR, action, layer)

        def click(*corners: tuple[float, float]) -> None:
            """Click the map at each corner, then go back to the Map Editor. A window that holds both shows them under 50%,
            where the Map Editor is a summary."""
            frame_nodes(page, [QUERY_MAP])
            for corner in corners:
                at = page.evaluate(_SCREEN_AT_JS, {"id": QUERY_MAP, "xy": list(corner), "by": [0, 0]})
                assert at, f"the map shows no {corner}"
                page.mouse.click(at["x"], at["y"])
                page.wait_for_timeout(250)
            frame_nodes(page, [EDITOR])

        # Chelsea moves into one of the four groups. The form offers their names, and nothing else.
        open_layer("edit", "places")
        click((-73.9989, 40.7473))
        query = edit.get_by_test_id("interaction-field-query")
        expect(query).to_be_visible(timeout=15000)
        assert sorted(query.locator("option").all_text_contents()) == sorted(["(empty)", *GROUPS])
        query.select_option("The Villages")
        edit.get_by_test_id("interaction-form-submit").click()
        expect(edit.locator('[data-edit-op="set"]')).to_contain_text("Chelsea")
        _back_to_layers(page, EDITOR)

        def draw(layer: str, corners: list[tuple[float, float]], query: str = "") -> None:
            open_layer("add", layer)
            click(*corners)
            edit.get_by_test_id("interaction-finish").click()
            form = edit.get_by_test_id("interaction-property-form")
            form.wait_for(state="visible", timeout=15000)
            if query:
                form.get_by_test_id("interaction-field-query").fill(query)
            form.get_by_test_id("interaction-form-submit").click()
            _back_to_layers(page, EDITOR)

        draw("regions", [(-74.02, 40.70), (-73.98, 40.70), (-73.98, 40.725), (-74.02, 40.725)])
        draw("arrows", [(-73.945, 40.811), (-74.0, 40.712)], "Harlem to the region")
        _wait_for_drawn(page, {QUERY_MAP: {**DRAWN[QUERY_MAP], "regions": 1, "arrows": 1}}, "with a region and an arrow drawn")
        _commit(page, EDITOR, [EDITOR, ASK, "matched-trips"], [QUERY_MAP, ENDS], below=16)
        _until(page, lambda: _queries(page), [*GROUPS, "Harlem to the region"], "the arrow is a fifth query")
        of_the_arrow = [trip for trip in page.evaluate(_BRUSHED_JS, [PANES, BARS[1]])["trips"] if trip["number"] == 5]
        assert len(of_the_arrow) == 12, f"the arrow takes {len(of_the_arrow)} trips"
        _until(page, lambda: _says(page, HOURS, "2,572,100 start, 2,230,400 end"), True, "Chelsea is one of The Villages")
        save_node_closeup(page, STEM, QUERY_MAP, test_name=f"arrow-{QUERY_MAP}", still=True, sweep_toasts=True)

        # Taken back, the four are as they were.
        frame_nodes(page, [EDITOR])
        for _ in range(3):
            edit.get_by_test_id("interaction-undo").click()
        edit.get_by_test_id("interaction-update").click()
        _until(page, lambda: _queries(page), GROUPS, "the four queries are alone again")
        _until(page, lambda: _says(page, HOURS, "1,589,200 start, 1,343,800 end"), True, "Chelsea is out of The Villages again")
        wait_for_run_guard_released(page, timeout_ms=RUN_MS)
        _wait_for_drawn(page, DRAWN, "with nothing drawn")

    def test_a_visitor_asks_about_another_place_then_for_the_nights_and_drags_over_another_amount(
        self, opened, workflow_page, workflow_frontend, current_server, browser, monkeypatch, record_property,
    ):
        page, project = workflow_page, opened["project"]["id"]
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _Visitor(browser, current_server)
        # The window of a full screen of 1920 by 1080, less the browser's own bars.
        visitor.page.set_viewport_size({"width": 1920, "height": 970})
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        shows = lambda *queries: lambda: _until(visitor.page, lambda: _queries(visitor.page), [*GROUPS, *queries], "the charts show the queries")  # noqa: E731

        def pick(node: str, widget: str, value: str) -> None:
            node_locator(visitor.page, node).locator(f'[data-widget-row="{widget}"]').get_by_role("combobox").first.select_option(value)

        try:
            with street_tiles(visitor.page) as asked:
                visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
                visitor.waits_for("the owner's run", shows())
                visitor.waits_for("every view", lambda: _drew(visitor.page, (PLACES, ENDS)))
                assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
                assert asked, "the visitor's maps asked for no street" + visitor.story()
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
                assert visitor.page.evaluate(_SCROLLING_JS) == [], "a tile is too small for what it holds" + visitor.story()
                carried = visitor.page.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
                record_property("dashboard_page_mb", round(carried / 1e6, 2))
                assert carried < 25e6 / 2

                # Another place: each query draws up to 1,500 of its trips, and the outline of the fifth is on both pairs of maps.
                def follow(what: str, change, checks: dict) -> None:
                    changed = time.monotonic()
                    change()
                    visitor.waits_for(what, lambda: record_property(f"seconds_until_{what.replace(' ', '_')}", json.dumps(_seconds_until(visitor.page, changed, checks))))

                follow("another place", lambda: pick(ASK, "place", "JFK Airport"), {
                    ENDS: lambda: [_drawn(visitor.page, ENDS, table) for table in ("queries", "starts", "ends")] == [5, 7500, 7500],
                    PLACES: lambda: _drawn(visitor.page, PLACES, "input_1_2") == 5,
                    HOURS: lambda: _says(visitor.page, HOURS, "246 for every 100 that end"),
                    SMALL: lambda: _says(visitor.page, SMALL, "JFK Airport: where the trips that start there end"),
                })
                visitor.waits_for_runs(1, timeout_ms=RUN_MS)
                visitor.waits_for("the charts of another place", shows("JFK Airport"))

                # A second change goes on from the first.
                follow("the nights", lambda: pick(WHICH, "hours", "nights"), {
                    ENDS: lambda: [_drawn(visitor.page, ENDS, table) for table in ("queries", "starts", "ends")] == [5, 5632, 5632],
                    HOURS: lambda: _says(visitor.page, HOURS, "822 for every 100 that end"),
                    SMALL: lambda: _says(visitor.page, SMALL, "1 to 31 January 2013, nights"),
                })
                visitor.waits_for_runs(2, timeout_ms=RUN_MS)
                visitor.waits_for("the place asked about before", shows("JFK Airport"))
                visitor.waits_for("the maps of the nights", lambda: _drew(visitor.page, (PLACES, ENDS)))

                # Another amount is the chart's own. The page asks the server, as for each change, which answers with what it
                # kept of the run before. A drag asks for nothing.
                pick(PANES, "amount", "fare")
                visitor.waits_for("the fares", lambda: _until(visitor.page, lambda: _says(visitor.page, PANES, "Money: US dollars."), True, "the histogram shows fares"))
                visitor.waits_for_runs(3, timeout_ms=RUN_MS)
                *_, nights, fares = _step_outputs(visitor)
                assert nights and fares.items() <= nights.items(), f"a menu of a chart had a node computed again: {fares}, after {nights}" + visitor.story()
                visitor.waits_for("the fares lit on both maps", lambda: _drag_over(visitor.page, BARS, (10, None), (20, None)))
                assert len(_runs_started(visitor.asked)) == 3, "a drag started a run" + visitor.story()

                # A range that no trip has, one change at a time: the views are empty and say so, and no node fails.
                def title(says: str) -> None:
                    visitor.waits_for(says, lambda: _until(visitor.page, lambda: [_says(visitor.page, each, says) for each in (HOURS, SMALL)], [True, True], "the titles say what passes"))

                ends = node_locator(visitor.page, WHICH).locator('[data-widget-row="range"] input')
                pick(WHICH, "amount", "minutes")
                title("minutes from 0 to 60")
                ends.nth(0).fill("-5")
                title("minutes from -5 to 60")
                ends.nth(1).fill("-1")
                title("no trip passes: choose more days or hours, or a wider range")
                visitor.waits_for("the empty ranking", lambda: _until(visitor.page, lambda: _says(visitor.page, RANKED, "No place has enough trips to say"), True, "no place has a number"))
                # Every place is one of those with too few trips, and the maps of trip ends have the outlines and no dot.
                visitor.waits_for("the empty map of places", lambda: _until(visitor.page, lambda: _drawn(visitor.page, PLACES, "input_1_1"), DRAWN[PLACES]["input_1"], "every place is gray"))
                visitor.waits_for("the empty maps of trip ends", lambda: _until(
                    visitor.page, lambda: [_drawn(visitor.page, ENDS, table) or 0 for table in ("queries", "starts", "ends")], [5, 0, 0], "the outlines and no dot"))
                visitor.waits_for("no failure", lambda: expect(visitor.page.get_by_text("failed", exact=False)).to_have_count(0))
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard-no-trip", sweep_toasts=True)
                assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()

    def test_a_visitor_sees_no_number_for_what_is_not_asked_and_each_value_that_there_is(
        self, opened, workflow_page, workflow_frontend, current_server, browser, monkeypatch,
    ):
        page, project = workflow_page, opened["project"]["id"]
        if page.url != "about:blank":
            save_dataflow(page)
            page.goto("about:blank")
        visitor = _Visitor(browser, current_server)
        visitor.page.set_viewport_size({"width": 1920, "height": 970})
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)

        def pick(node: str, widget: str, value: str) -> None:
            node_locator(visitor.page, node).locator(f'[data-widget-row="{widget}"]').get_by_role("combobox").first.select_option(value)

        def until(what: str, read, expected=True) -> None:
            visitor.waits_for(what, lambda: _until(visitor.page, read, expected, what))

        def says(chart: str, text: str) -> None:
            until(f"{chart} says {text}", lambda: _says(visitor.page, chart, text))

        try:
            with street_tiles(visitor.page):
                visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
                until("the owner's run", lambda: _queries(visitor.page), GROUPS)
                visitor.waits_for("every view", lambda: _drew(visitor.page, (PLACES, ENDS)))
                second = node_locator(visitor.page, PLACES).locator('[data-curio-autk-pane="map-1"] [id^="autkMapLegend"]')
                expect(second).to_contain_text("where trips from the place asked about go (%)")

                # By its ends alone. The second map then has no number to color by: it is gray, with no legend, and nothing fails.
                pick(ASK, "end", "end there")
                says(HOURS, "only its ends are asked for")
                says(SMALL, "To Harlem, East Harlem: only the trips that end there are asked for. Under Show, choose where its trips come from")
                texts = visitor.page.evaluate(_TEXTS_JS, HOURS) + visitor.page.evaluate(_TEXTS_JS, SMALL)
                assert "201,000 end" in texts and not {"0 start, 201,000 end", "0 for every 100 that end", "0 trips"} & set(texts), texts
                until("the outline of the fifth query", lambda: _drawn(visitor.page, PLACES, "input_1_2"), 5)
                visitor.waits_for("the gray map", lambda: assert_autark_map_drawn(visitor.page, PLACES, view=1, timeout=SHOWN_MS))
                visitor.waits_for("no legend of no number", lambda: expect(second).to_be_hidden())

                pick(DAYS, "show", "tip a trip")
                says(DAYS, "Tip a trip in each day")
                labels = visitor.page.evaluate(_TEXTS_JS, DAYS)
                assert "0.5" in labels and "500m" not in labels, labels

                # The first day alone: a value for each query and end that is asked for. A line does not show one.
                assert visitor.page.evaluate(_DOTS_JS, DAYS) == 0
                pick(WHICH, "span", "a day")
                says(HOURS, "Trips by the hour they start, 1 January 2013")
                until("a dot for each value", lambda: visitor.page.evaluate(_DOTS_JS, DAYS), 9)

                pick(RANKED, "order", "the most trips")
                says(RANKED, "The places with the most trips")
                says(RANKED, "too few")
                visitor.waits_for("no failure", lambda: expect(visitor.page.get_by_text("failed", exact=False)).to_have_count(0))
                assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()


def test_a_hosted_guest_runs_every_node_in_a_copy_of_their_own(app_frontend, current_server, browser):
    """The guest's page sends each node to be run, the package's among them: the guests' account has the packages of the dataflows Curio ships."""
    flow = SPEC["dataflow"]
    guest = api_json(f"{current_server}/api/auth/signin/guest", "", method="POST", payload={})["user"]["username"]
    example = api_json(f"{current_server}/api/testing/stub-project", "", method="POST", payload={"username": guest, "name": flow["name"], "spec": SPEC})["id"]
    context = browser.new_context(viewport=INTERACTION_VIEWPORT)
    try:
        sent, page = _Sent(context), context.new_page()
        page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        with street_tiles(page):
            _open_canvas(page, app_frontend.base_url, example, "owner")
            run_all_and_wait(page, timeout_ms=RUN_MS)
            computed = [node["id"] for node in flow["nodes"] if not node["type"].endswith(("/note", "/vis-vega", "/autk-grammar"))]
            for each in (*computed, *MAPS, *CHARTS):
                wait_for_node_done(page, each, timeout_ms=RUN_MS)
            _drew(page)
            _until(page, lambda: _queries(page), GROUPS, "the charts show the four queries")
        assert set(computed) <= set(sent.played), f"the guest's page sent no run of {sorted(set(computed) - set(sent.played))}"
        assert not sent.followed, f"the guest's Run All followed a run on the server: {sent.followed[:5]}"
    finally:
        close_after_routes(context)

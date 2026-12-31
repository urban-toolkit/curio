"""Example 49 as a person uses it: how likely was the heavy rain of 11 January 2011, by each scheme of a weather model?

The example (``docs/examples/49-x-weather-heavy-rain.json``) sets 160 runs of
one model side by side. Here a person does what its walkthrough says:

- opens it and runs it: two maps show the runs of two schemes and a third their
  difference, each with its scale, and the table lists every scheme;
- clicks a name in the legend of the lines: that line alone stays, until a click
  takes it back;
- draws another region on the map and commits it: the charts count its cells
  too. Undone and committed, they are as they were;
- shows the lens, which opens on the region, and drags it on the second map: it
  moves on all three. The region moved on its map and committed takes the
  outline of each map with it, and the lens too;
- opens the dashboard as a visitor, with no sign-in, and shows the lens: the
  region alone changes color on the maps. Dragged on the first map, the lens
  shows the second variable where it is now, on each map, with no run. Then
  picks another time, at which the lens stays there, another process, and a
  scheme by its name, from a menu that lists what the runs hold. Back at the
  first process, the menu says that the name is gone;
- runs it as a hosted guest, in a copy of their own, on a clock five hours from the
  storm's, which changes no hour.

The scenes share one dataflow of one account, run once. The numbers are held by
``test_packages/test_x_weather_example.py``, and the pictures of the maps and the
charts as they open by ``test_workflows.py``. The street map under the maps is
answered in the page (``street_tiles``), so no request leaves the stack. The maps
are Autark's and need WebGPU, so these run on a GPU runner (``runner_split.py``).
"""
from __future__ import annotations

import base64
import json
import time
from io import BytesIO
from pathlib import Path

import pytest

from .test_brush_stays_on_a_resize_e2e import _MARKS_JS
from .test_dashboard_page_e2e import _enter, _serve_hosted, _Visitor
from .test_hosted_guest_spatial_joins_e2e import _Sent
from .test_map_editor_layer_names_e2e import _wait_for_drawn
from .test_map_edits_e2e import _back_to_layers, _commit
from .test_map_edits_e2e import _open as _open_layer
from .test_map_edits_e2e import _wait_for_count_of_edits
from .test_photo_tiles_map_e2e import _open as _open_canvas
from .test_widget_tags_e2e import _open_tab
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    assert_map_legend,
    assert_vega_canvas_rendered,
    at_fraction,
    autark_panes,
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
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

pytestmark = pytest.mark.accounts

STEM = "x-weather"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "49-x-weather-heavy-rain.json")
SPEC = json.loads(EXAMPLE.read_text(encoding="utf-8"))
MAPS, REGION_MAP = "three-maps", "region-map"
SHOWN, MATRICES, LINES, VALUES, BARS = CHARTS = ("shown-now", "run-matrices", "scheme-lines", "time-values", "interval-bars")
#: The three maps as they open: the title of each one's legend, and the ends of its scale, with its middle on the last.
OPENS_ON = [("Map 1", [0, 30]), ("Map 2", [0, 30]), ("Map 1 less map 2", [-30, 0, 30])]
#: The table as it opens: each scheme, the map it is on, the share of its runs' cells with 10 mm and its runs that have it somewhere.
TABLE = [["WSM6", "map 1", "0.2%", "4 of 40"], ["Kessler", "map 2", "7.7%", "17 of 40"], ["Goddard", "0.0%", "0 of 40"], ["Eta (Ferrier)", "0.0%", "0 of 40"],
         ["All the runs", "2.0%", "21 of 160"]]
#: How wide the region is beside its height on the map, in Web Mercator.
REGION_SHAPE = 1.43
#: The time, in milliseconds, for the example's one run, and for a view to show what a person did.
RUN_MS, SHOWN_MS = 300_000, 60_000


def _until(page, read, expected, what: str) -> None:
    """Until *read* gives *expected*."""
    deadline = time.monotonic() + SHOWN_MS / 1000
    while (got := read()) != expected:
        if time.monotonic() >= deadline:
            raise AssertionError(f"{what}: {got}, not {expected}")
        page.wait_for_timeout(250)


def _texts(page, chart: str) -> list[dict]:
    """The words a chart writes with its marks, from the top and the left, each with its place."""
    marks = [mark for mark in page.evaluate(_MARKS_JS, [chart, "text"]) or [] if mark["datum"].get("text")]
    return sorted(marks, key=lambda mark: (round(mark["y"]), mark["x"]))


def _table(page) -> list[list[str]]:
    """The rows of Values at this time, below its headings, which are lines of text of their own."""
    rows: dict[int, list[str]] = {}
    for mark in _texts(page, VALUES):
        if "line" not in mark["datum"]:
            rows.setdefault(mark["datum"]["row"], []).append(mark["datum"]["text"])
    return [rows[row] for row in sorted(rows)]


def _says(page) -> list[str]:
    """What Shown now says: the scheme of each map, the time, and what each variable shows."""
    return [mark["datum"]["text"] for mark in _texts(page, SHOWN)]


def _cells(page) -> int:
    """How many cells of the grid the charts count in each run."""
    return page.evaluate("""(id) => {
        const row = ((window.__curioVegaViews || {})["vega" + id]?.data("input_0") || [])[0];
        return row ? row.cells / row.runs : null;
    }""", VALUES)


def _lines_on(page) -> list[str]:
    """The names picked in the legend of the lines."""
    return page.evaluate("""(id) => {
        const view = (window.__curioVegaViews || {})["vega" + id];
        return view ? view.data("on_store").map((one) => one.values[0]).sort() : null;
    }""", LINES)


def _drew(page) -> None:
    """The three maps, each with the region's edge on it, and the five charts drew."""
    _until(page, lambda: autark_panes(page, MAPS), ["map-0", "map-1", "map-2"], "the node of the maps has a pane for each")
    for view in range(3):
        assert_autark_map_drawn(page, MAPS, view=view, timeout=SHOWN_MS, attach_as=f"{MAPS} {view}")
        picture = _picture(page, view)
        left, top, right, bottom = _region_edge(picture) or (0, 0, 0, 1)
        assert (right - left) / (bottom - top) == pytest.approx(REGION_SHAPE, rel=0.06), f"map {view} draws no edge around the region: {(left, top, right, bottom)} of {picture.size}"
    for each in CHARTS:
        assert_vega_canvas_rendered(page, each, timeout=SHOWN_MS)


def _picture(page, view: int):
    """What one of the three maps draws, as its canvas holds it."""
    from PIL import Image

    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, autark_view_element(MAPS, view))
    assert url, f"map {view} has no canvas"
    return Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")


def _region_edge(picture) -> tuple[int, int, int, int] | None:
    """The box of the region's edge on a picture of a map: the outermost straight dark lines across it and down it. No border runs straight for so long."""
    dark = picture.convert("L").point(lambda value: 1 if value < 90 else 0)
    width, height = dark.size
    cells = dark.tobytes()
    longest = lambda line: max(map(len, line.split(b"\0")))  # noqa: E731
    across = [y for y in range(height) if longest(cells[y * width:(y + 1) * width]) > 0.3 * width]
    down = [x for x in range(width) if longest(cells[x::width]) > 0.15 * width]
    return (down[0], across[0], down[-1], across[-1]) if across and down else None


def _lenses(page) -> list[dict | None]:
    """The lens each of the three maps draws: its bounds on the ground, and its south-west and north-east corners in dots of its canvas."""
    lenses = [page.evaluate("([id, view]) => window.__curio_mapDrawing(id, view)?.lens ?? null", [MAPS, view]) for view in range(3)]
    sizes = [_picture(page, view).size for view in range(3)]
    return [lens and {"bounds": lens["bounds"], "corners": [[x * width, y * height] for x, y in lens["corners"]]} for lens, (width, height) in zip(lenses, sizes)]


def _one_lens(page, what: str) -> dict:
    """The lens of the three maps, which is in one place on all of them."""
    first, *others = _lenses(page)
    assert first and all(lens and lens["bounds"] == first["bounds"] for lens in others), f"{what}: the maps draw their lens at {[lens and lens['bounds'] for lens in (first, *others)]}"
    return first


def _drag_the_lens(page, view: int, across: float) -> tuple[dict, dict]:
    """Drags the lens by its inside on one map, *across* of the canvas's width to the east. The lens before, and after."""
    before = _one_lens(page, "before the drag")
    canvas = page.locator(f"#autk-grammar-map-{autark_view_element(MAPS, view)}").bounding_box()
    width, height = _picture(page, view).size
    middle = [sum(ends) / 2 for ends in zip(*before["corners"])]
    start = assert_in_view(page, *at_fraction(canvas, (middle[0] / width, middle[1] / height)), f"the lens on map {view}")
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + across * canvas["width"], start[1], steps=8)
    page.mouse.up()
    _until(page, lambda: abs(_one_lens(page, "after the drag")["corners"][0][0] - before["corners"][0][0] - across * width) < 3, True, f"the lens did not follow the pointer on map {view}")
    return before, _one_lens(page, "after the drag")


def _grays(picture) -> int:
    """How many dots of a map have the gray of a cell with no value in the lens."""
    return sum(count for count, color in picture.getcolors(1 << 24) if max(color) - min(color) <= 6 and 172 <= color[0] <= 190)


def _moved(before, after):
    """The box of what differs between two pictures of a map, by more than a shade."""
    from PIL import ImageChops

    channels = ImageChops.difference(before, after).split()
    most = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    return most.point(lambda value: 255 if value > 12 else 0).getbbox()


@pytest.fixture(scope="class")
def opened(workflow_page, workflow_frontend, current_server):
    """The example on the canvas of one account, run once."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    with street_tiles(page) as asked:
        session = _enter(page, workflow_frontend, current_server, prefix="x_weather", spec=SPEC)
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        _drew(page)
        assert asked, "the maps asked for no street"
        yield session


class TestHeavyRain:
    def test_it_opens_on_two_schemes_of_the_storm(self, opened, workflow_page):
        page = workflow_page
        _until(page, lambda: _table(page), TABLE, "the table lists every scheme at the storm")
        assert _says(page)[:4] == ["Map 1: WSM6, 40 runs", "Map 2: Kessler, 40 runs", "Map 1 less map 2, in points", "The storm in the mountains of Rio de Janeiro, Wed 12 Jan 2011, 01:00"]
        for view, (title, scale) in enumerate(OPENS_ON):
            assert_map_legend(page, MAPS, title, scale, view=view)
        _wait_for_drawn(page, {REGION_MAP: {"extent": 1, "borders": 21, "area": 1}}, "once the example ran")

    def test_a_name_in_the_legend_keeps_its_line_alone(self, opened, workflow_page):
        page = workflow_page
        frame_nodes(page, [LINES])
        names = {mark["datum"]["value"]: mark for mark in page.evaluate(_MARKS_JS.replace('mark.role === "mark"', 'mark.role === "legend-label"'), [LINES, "text"]) or []}
        assert list(names) == ["All the runs", "WSM6", "Kessler", "Goddard", "Eta (Ferrier)"]
        for picked in (["Kessler"], []):
            page.mouse.click(*assert_in_view(page, names["Kessler"]["x"], names["Kessler"]["y"], "Kessler's name"))
            _until(page, lambda: _lines_on(page), picked, "a click picks the name, and another takes it back")
            park_pointer(page, bare=True)
            if picked:
                save_node_closeup(page, STEM, LINES, test_name="kessler-alone", still=True, sweep_toasts=True)

    def test_a_region_drawn_on_the_map_counts_in_every_chart(self, opened, workflow_page):
        page, editor = workflow_page, "drawn-region"
        assert _cells(page) == 1120
        frame_nodes(page, [editor, REGION_MAP])
        dismiss_toasts(page)
        _open_layer(page, editor, "add", "area")
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{REGION_MAP}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        edit = node_locator(page, editor)
        for corner in ((0.12, 0.3), (0.26, 0.3), (0.26, 0.5), (0.12, 0.5)):
            page.mouse.click(*at_fraction(canvas, corner))
            page.wait_for_timeout(250)
        edit.get_by_test_id("interaction-finish").click()
        form = edit.get_by_test_id("interaction-property-form")
        if form.count():
            form.get_by_test_id("interaction-form-submit").click()
        _wait_for_drawn(page, {REGION_MAP: {"extent": 1, "borders": 21, "area": 2}}, "with a region drawn")
        _commit(page, editor, [editor, "by-scheme"], [MAPS], below=11)
        assert _cells(page) > 1120 + 100, f"the charts count {_cells(page)} cells, and no drawn region"

        # Taken back, the views are as they were, and with no edit left there is nothing to commit.
        frame_nodes(page, [editor])
        edit.get_by_test_id("interaction-undo").click()
        edit.get_by_test_id("interaction-update").click()
        _until(page, lambda: (_cells(page), _table(page)), (1120, TABLE), "the charts are as they were")
        _until(page, edit.get_by_test_id("interaction-commit").count, 0, "the Map Editor has nothing to commit")

    def test_a_lens_dragged_on_one_map_moves_on_all_and_goes_with_the_region_once_that_moves(self, opened, workflow_page):
        """The walkthrough's steps: the tick off, a drag on the second map, then in Drawn region Edit, a click on the region, Move whole area, a drag with Shift held, Commit edits."""
        page, editor = workflow_page, "drawn-region"
        read_edges = lambda: [_region_edge(_picture(page, view)) for view in range(3)]  # noqa: E731

        def assert_the_lens_is_on(edges: list) -> None:
            """The outline of the lens lies on the region's edge, on each map."""
            for view, (edge, lens) in enumerate(zip(edges, _lenses(page), strict=True)):
                (left, bottom), (right, top) = lens["corners"]
                assert edge and max(abs(a - b) for a, b in zip(edge, (left, top, right, bottom))) <= 4, f"map {view} draws the region at {edge} and its lens at {lens['corners']}"

        before = read_edges()
        self._show_the_lens(page, True)
        opens = _one_lens(page, "shown")
        assert_the_lens_is_on(before)
        _drag_the_lens(page, 1, -0.2)

        frame_nodes(page, [editor, REGION_MAP])
        dismiss_toasts(page)
        edit = node_locator(page, editor)
        # The region drawn before leaves the node in that layer's form.
        if not edit.get_by_test_id("interaction-layers").count():
            _back_to_layers(page, editor)
        _open_layer(page, editor, "edit", "area")
        canvas = page.locator(f'canvas[id^="autk-grammar-map-{REGION_MAP}"]').first.bounding_box()
        assert canvas, "the map is not on the page"
        start = at_fraction(canvas, (0.55, 0.5))
        page.mouse.click(*start)
        edit.get_by_test_id("interaction-selection").wait_for(state="visible", timeout=10000)
        edit.get_by_test_id("interaction-move").click()
        page.mouse.move(*start)
        page.keyboard.down("Shift")
        page.mouse.down()
        page.mouse.move(start[0] - 0.12 * canvas["width"], start[1], steps=8)
        page.mouse.up()
        page.keyboard.up("Shift")
        code, _ = _wait_for_count_of_edits(page, editor, 1, "the region's move")
        assert '"geometry"' in code or "'geometry'" in code, code
        _commit(page, editor, [editor, "by-scheme"], [MAPS], below=11)
        # The outline is where the region is now, and the lens with it, not where it was dragged. The lens's own outline is the thinner one.
        moved = read_edges()
        for view, (was, now) in enumerate(zip(before, moved, strict=True)):
            assert now and was[0] - now[0] > 15 and abs((was[0] - now[0]) - (was[2] - now[2])) <= 6, f"map {view} drew the region at {was} and draws it at {now}"
            assert abs(was[1] - now[1]) <= 4 and abs(was[3] - now[3]) <= 4, f"map {view} drew the region at {was} and draws it at {now}"
        assert_the_lens_is_on(moved)
        assert _table(page) != TABLE, "the charts count the region where it was"

        frame_nodes(page, [editor])
        edit.get_by_test_id("interaction-undo").click()
        edit.get_by_test_id("interaction-update").click()
        _until(page, lambda: (_cells(page), _table(page)), (1120, TABLE), "the charts are as they were")
        _until(page, lambda: [lens and lens["bounds"] for lens in _lenses(page)], [opens["bounds"]] * 3, "the lens is back at the region")
        self._show_the_lens(page, False)
        _until(page, read_edges, before, "the maps are as they were")

    @staticmethod
    def _show_the_lens(page, shown: bool) -> None:
        """Sets the tick of the maps' node on the canvas, and runs it."""
        frame_nodes(page, [MAPS])
        dismiss_toasts(page)
        _open_tab(page, MAPS, "widgets")
        node_locator(page, MAPS).get_by_role("checkbox", name="Hide the lens").set_checked(not shown)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _open_tab(page, MAPS, "output")
        dismiss_toasts(page)
        _until(page, lambda: [bool(lens) for lens in _lenses(page)], [shown] * 3, "the tick shows the lens, or hides it")
        _drew(page)

    def test_a_visitor_shows_the_lens_and_picks_a_time_a_process_and_a_scheme(self, opened, workflow_page, workflow_frontend, current_server, browser, monkeypatch):
        page, project = workflow_page, opened["project"]["id"]
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _Visitor(browser, current_server)
        seen = visitor.page
        seen.set_viewport_size({"width": 2560, "height": 1440})
        seen.add_init_script(KEEP_VEGA_VIEWS_INIT)
        try:
            with street_tiles(seen) as asked:
                visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), project)
                visitor.waits_for("the owner's run", lambda: _until(seen, lambda: _table(seen), TABLE, "the table shows the owner's run"))
                visitor.waits_for("every view", lambda: _drew(seen))
                assert asked, "the visitor's maps asked for no street" + visitor.story()
                save_workflow_test_screenshot(seen, STEM, test_name="dashboard", sweep_toasts=True)

                # The lens changes the region alone, on each map, and its scale takes the legend's place.
                before = [_picture(seen, view) for view in range(3)]
                node_locator(seen, MAPS).get_by_role("checkbox").uncheck()
                visitor.waits_for("the lens", lambda: assert_map_legend(seen, MAPS, "Lens on map 2", [0, 100], view=1))
                for view, was in enumerate(before):
                    left, top, right, bottom = _moved(was, _picture(seen, view)) or (0, 0, 0, 1)
                    assert (right - left) / (bottom - top) == pytest.approx(REGION_SHAPE, rel=0.06), f"map {view} changed in {(left, top, right, bottom)}"
                    assert 0.3 < (right - left) / was.size[0] < 0.5, f"map {view} changed in {(left, top, right, bottom)} of {was.size}"
                # In the middle of the region each of Kessler's runs has a K-index of 35: the darkest red. The ground is too high for it in 59 of the 1,120 cells: gray.
                lens = _picture(seen, 1)
                red, green, blue = lens.getpixel(((left + right) // 2, (top + bottom) // 2))
                assert red > blue + 40, f"the middle of the lens on map 2 is {(red, green, blue)}"
                gray = _grays(lens) - _grays(before[1])
                assert gray > 0.02 * (right - left) * (bottom - top), f"{gray} more dots of map 2 are gray, of the {(right - left) * (bottom - top)} of the region"
                # Dragged to the west on map 1, it leaves the region as it was, and shows the second variable where it is now, on each map.
                _, dragged = _drag_the_lens(seen, 0, -0.2)
                for view, was in enumerate(before):
                    now = _moved(was, _picture(seen, view)) or (0, 0, 0, 0)
                    wanted = (*(end[0] for end in dragged["corners"]), *(end[1] for end in reversed(dragged["corners"])))
                    assert max(abs(a - b) for a, b in zip((now[0], now[2], now[1], now[3]), wanted)) <= 8, f"map {view} changed in {now}, and its lens is at {dragged['corners']}"
                # The page asks the server what the tick changes, and nothing has to run.
                visitor.waits_for_runs(1)
                started = [json.loads(line.partition(" -> ")[2].partition(" ")[2])["runId"] for line in visitor.answered if "/dashboard/runs -> " in line]
                assert started == [None], "showing the lens, or dragging it, started a run" + visitor.story()
                save_workflow_test_screenshot(seen, STEM, test_name="dashboard-lens", sweep_toasts=True)

                menu = lambda node, name: node_locator(seen, node).get_by_role("combobox", name=name, exact=True)  # noqa: E731

                def picks(node: str, name: str, choice: str) -> None:
                    """Picks *choice* in a menu, and waits until the run it starts is over."""
                    over = visitor.runs_ended()
                    menu(node, name).select_option(choice)
                    visitor.waits_for_runs(over + 1, timeout_ms=RUN_MS)

                assert menu("chosen-time", "Time").locator("option").count() == 26
                at_the_storm = _picture(seen, 1)
                picks("chosen-time", "Time", "2011-01-11 22:00")
                visitor.waits_for("the time picked", lambda: _until(
                    seen, lambda: _says(seen)[3], "The storm in the mountains of Rio de Janeiro, Tue 11 Jan 2011, 22:00", "Shown now says the time"))
                visitor.waits_for("the maps of that time", lambda: _until(seen, lambda: _moved(at_the_storm, _picture(seen, 1)) is not None, True, "map 2 shows another rain"))
                visitor.waits_for("the lens where it was dragged", lambda: _until(
                    seen, lambda: [lens and lens["bounds"] for lens in _lenses(seen)], [dragged["bounds"]] * 3, "another time moved the lens"))
                picks("measure-settings", "Compare the runs by", "Planetary Boundary Layer")
                visitor.waits_for("the other process", lambda: _until(
                    seen, lambda: _says(seen)[:2], ["Map 1: MRF, 80 runs", "Map 2: MYNN3, 80 runs"], "each map opens on a scheme of the process"))
                assert menu("map-1-scheme", "Scheme").locator("option").all_text_contents() == ["the first", "the second", "MRF", "MYNN3"]
                picks("map-1-scheme", "Scheme", "MYNN3")
                visitor.waits_for("the scheme picked by its name", lambda: _until(seen, lambda: _says(seen)[0], "Map 1: MYNN3, 80 runs", "map 1 shows it"))
                # Back at the first process, which has no such scheme, the menu asks for another.
                picks("measure-settings", "Compare the runs by", "the first")
                asks = node_locator(seen, "map-1-scheme").get_by_text('Scheme: "MYNN3" is not in the list of Settings now. Pick another.').first
                visitor.waits_for("the menu to ask", lambda: asks.wait_for(state="visible", timeout=SHOWN_MS))
                picks("map-1-scheme", "Scheme", "the first")
                visitor.waits_for("both maps again", lambda: _until(seen, lambda: _says(seen)[:2], ["Map 1: WSM6, 40 runs", "Map 2: Kessler, 40 runs"], "the maps are as they were"))
        finally:
            visitor.close()


def test_a_hosted_guest_runs_every_node_in_a_copy_of_their_own(app_frontend, current_server, browser):
    """The guest's page sends each node to be run, the packages' among them: the guests' account has the packages of the dataflows Curio ships."""
    flow = SPEC["dataflow"]
    guest = api_json(f"{current_server}/api/auth/signin/guest", "", method="POST", payload={})["user"]["username"]
    example = api_json(f"{current_server}/api/testing/stub-project", "", method="POST", payload={"username": guest, "name": flow["name"], "spec": SPEC})["id"]
    context = browser.new_context(viewport=INTERACTION_VIEWPORT, timezone_id="Asia/Kolkata")
    try:
        sent, page = _Sent(context), context.new_page()
        page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        with street_tiles(page):
            _open_canvas(page, app_frontend.base_url, example, "owner")
            run_all_and_wait(page, timeout_ms=RUN_MS)
            computed = [node["id"] for node in flow["nodes"] if not node["type"].endswith(("/note", "/vis-vega", "/autk-grammar"))]
            for each in (*computed, MAPS, REGION_MAP, *CHARTS):
                wait_for_node_done(page, each, timeout_ms=RUN_MS)
            _drew(page)
            _until(page, lambda: _table(page), TABLE, "the table lists every scheme at the storm")
            assert _says(page)[3] == "The storm in the mountains of Rio de Janeiro, Wed 12 Jan 2011, 01:00"
        assert set(computed) <= set(sent.played), f"the guest's page sent no run of {sorted(set(computed) - set(sent.played))}"
        assert not sent.followed, f"the guest's Run All followed a run on the server: {sent.followed[:5]}"
    finally:
        close_after_routes(context)

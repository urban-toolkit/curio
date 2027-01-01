"""Example 46 as a person uses it: where would a new tower go in Manhattan, and what would it take from the city?

The example (``docs/examples/46-manhattan-new-towers.json``) scores the borough's
neighborhoods, then the buildings of one, and measures what two towers with the
same floor area would take from the views of a landmark and from the sky over the
streets. Here is what its walkthrough tells the reader to do:

- a run gives the numbers it opens with, for the neighborhoods and for both towers;
- a bar clicked in **Ranking** lights its neighborhood on the map, and a row of
  **Changes by row** lights its building on both maps of what changes;
- a drag along an axis of the plot lights its places on the map beside it and in
  the table;
- one measure picked for the map, and weights that count the subway alone;
- points of one's own, from a CSV file, as one more measure;
- a building picked on the map as a site too, and taken back;
- the dashboard, for a visitor with no sign-in, who picks another landmark and
  another tower there, measured in the visitor's own browser.

And the four designs that Autark's page of the paper was run on, through this
example's own *Impact*, against what that page gave (``_support/urbane.py``).

The maps and *Impact* need WebGPU, so these run on a GPU runner
(``runner_split.py``). What the other nodes do is ``tests/test_urbane_example.py``'s.
The street map under the maps is answered in the page (``street_tiles``).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
import requests
from playwright.sync_api import expect

from utk_curio.backend.tests._support.urbane import DESIGNS, FLOW, NODES, ORIGINAL, SITE, original
from .test_autark_tile_selection_e2e import _sign_in
from .test_autark_view_impact_e2e import _stored
from .test_autark_shade_e2e import _rows as _properties
from .test_dashboard_page_e2e import _runs_started, _serve_hosted, _steps_sent, _Visitor
from .test_map_edits_e2e import _SHOWN_JS, _commit, _lit, _map
from .test_map_edits_e2e import _open as _open_layer
from .test_map_tiles_e2e import _new_dataflow
from .test_photo_tiles_map_e2e import RUN_MS, _open_and_run
from .test_scout_shadow_e2e import _below
from .test_tile2net_south_loop_e2e import _Example
from .test_widget_tags_e2e import _open_tab
from .test_workflows import _ON_TOP_JS, _VEGA_LIT_KEYS_JS, _VEGA_MARK_MIDDLE_JS, _stored_rows, _wait_until
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    MapView,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_nodes,
    load_artifact_as_dict,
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

STEM = "urbane"
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
RANKING, NEIGHBORHOODS, NEIGHBORHOOD_SCORE, WEIGHTS = "neighborhood-ranking", "neighborhood-map", "neighborhood-score", "measure-weights"
NEIGHBORHOOD_TABLE = "neighborhood-table"
OWN, SITE_EDITOR, EXISTING, LANDMARK, WIDE = "own-points", "tower-site", "existing", "around-the-landmark", "wide-tower"
LOT = "way/278033596"
DESIGNS_CHART, BY_ROW, CHANGED = "designs-chart", "changes-by-row", ("wide-changes", "slender-changes")
CHARTS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/vis-vega"]
#: The nodes that draw a map: an Autark node's document says so.
MAPS = [node_id for node_id, node in NODES.items() if node["type"] == "curio.builtin/autk-grammar" and '"map"' in node["content"]]
PINNED_MAPS = [node_id for node_id in MAPS if NODES[node_id].get("dashboardPinned")]
FIDI, SOHO = "Financial District-Battery Park City", "SoHo-Little Italy-Hudson Square"
#: The walkthrough's numbers of each tower, and how far from them a graphics card may come.
TOLD = {
    "Wide": {"Height (m)": 73.2, "Buildings that lose view of the landmark": 1, "Of these, seen in fewer looks": 0, "Pieces of street that lose sky": 3, "Mean change of the sky over the streets (%)": -0.24},
    "Slender": {"Height (m)": 160.3, "Buildings that lose view of the landmark": 3, "Of these, seen in fewer looks": 0, "Pieces of street that lose sky": 11, "Mean change of the sky over the streets (%)": -0.46},
}
NEAR = {"Height (m)": 0.1, "Pieces of street that lose sky": 1, "Mean change of the sky over the streets (%)": 0.03}
#: What a tower stands on: 24 by 37 m, or 20 by 20, of a building's own ground. A narrower one would make it too tall.
WIDE_ENOUGH = 1600
WEIGHTS_LABEL = "Weights, in the order of Measures. Empty is equal"
SHOWN_MS = 60_000

# The rows of a chart's input, those of *keys* in each; null before the chart has a view.
_ROWS_JS = """([id, keys]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    return view ? view.data("input_0").map((row) => Object.fromEntries(keys.map((key) => [key, row[key]]))) : null;
}"""
# What the axes of an Autark node's parallel coordinates are of, from the left.
_AXES_JS = """(id) => [...document.querySelectorAll(`.react-flow__node[data-id="${id}"] g.autk-pcoords-axis`)].map((axis) => axis.getAttribute('autkBrushId'))"""
# The names in the rows that an Autark node's table lights, in the plots' own blue; the name is the second column.
_LIT_NAMES_JS = """(id) => [...document.querySelectorAll(`.react-flow__node[data-id="${id}"] table.autk-table tbody tr`)]
    .filter((row) => /29, 78, 216|#1d4ed8/i.test(row.getAttribute('style') || '')).map((row) => row.querySelectorAll('td')[1].textContent.trim())"""
# The rows of a table that an Autark node draws, each its cells.
_CELLS_JS = """(id) => [...document.querySelectorAll(`.react-flow__node[data-id="${id}"] table.autk-table tbody tr`)]
    .map((row) => [...row.querySelectorAll('td')].map((cell) => cell.textContent.trim()))"""


def _number(cell: str) -> float:
    """The number a table's cell shows, whose minus sign is no hyphen."""
    return float(cell.replace("\u2212", "-"))


@pytest.fixture(scope="class")
def city(workflow_page, workflow_frontend: "FrontendPage", current_server: str) -> Iterator[_Example]:
    """The example as the dataflow of a new account, run once, which every scene goes on with."""
    page = workflow_page
    page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(page, workflow_frontend.base_url, current_server, "manhattan_reader")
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


def _rows(page, chart: str, *keys: str) -> list[dict]:
    return page.evaluate(_ROWS_JS, [chart, list(keys)]) or []


def _ranked(page) -> list[str]:
    """The neighborhoods, from the first."""
    placed = [row for row in _rows(page, RANKING, "rank", "name") if row["rank"] is not None]
    return [row["name"] for row in sorted(placed, key=lambda row: row["rank"])]


def _of_the_towers(page) -> dict[str, dict]:
    """The numbers of each design that **Designs side by side** draws, by their names."""
    told: dict = {}
    for row in _rows(page, DESIGNS_CHART, "what", "design", "name", "after"):
        if row["what"] == "Design":
            told.setdefault(row["design"], {})[row["name"]] = row["after"]
    return told


def _over(page, node_id: str, place, what: str) -> tuple[float, float]:
    """The point of the page over *place*, a point in the city's meters, on a map that looks straight down, as one does while
    its layer is edited. The map draws in World Mercator."""
    from pyproj import Transformer

    canvas = page.locator(_map(node_id)).bounding_box()
    assert canvas, f"the map {node_id} is not on the page"
    (view,) = page.evaluate("(id) => window.__curio_mapViews(id)", node_id)
    shown = MapView.standing(view, canvas["width"], canvas["height"])
    east, north = Transformer.from_crs(32618, 3395, always_xy=True).transform(place.x, place.y)
    x, y = canvas["width"] / 2 + (east - shown.x) / shown.metres, canvas["height"] / 2 + (shown.y - north) / shown.metres
    return assert_in_view(page, canvas["x"] + x, canvas["y"] + y, f"{what} on the map {node_id}")


def _set(page, node_id: str, label: str, value: str) -> None:
    """Set a control of a node, on its Widgets tab or its tile of the dashboard: pick in its menu, or write in its field."""
    controls = node_locator(page, node_id).locator("[data-widgets-panel], [data-widget-controls]")
    control = controls.get_by_label(label, exact=True).locator("visible=true")
    if control.evaluate("(element) => element.tagName") == "SELECT":
        control.select_option(value)
        return
    control.fill(value)
    # A value is the node's once it has stood a moment, or as the control is left.
    control.press("Tab")


def _on_the_canvas(page, node_id: str, label: str, value: str) -> None:
    frame_nodes(page, [node_id])
    _open_tab(page, node_id, "widgets")
    _set(page, node_id, label, value)


class TestWhereToBuild:
    def test_a_run_gives_the_walkthroughs_numbers(self, city: _Example, workflow_page):
        page = workflow_page
        ranked = _ranked(page)
        assert (len(ranked), ranked[0], ranked.index(FIDI)) == (32, SOHO, 3), ranked[:5]
        towers = _of_the_towers(page)
        for design, told in TOLD.items():
            assert {name: towers[design][name] for name in told} == {name: pytest.approx(value, abs=NEAR.get(name, 0)) for name, value in told.items()}, design
        # Trinity Commons loses the most view, a third of its part behind the slender tower, and shows in as many looks as before.
        cells = page.evaluate(_CELLS_JS, BY_ROW)
        assert cells == sorted(cells, key=lambda row: (*row[:2], -abs(_number(row[5])))), "each tower's buildings and then its streets, the largest changes first"
        trinity = {cells_of[0]: cells_of for cells_of in cells if cells_of[2] == "Trinity Commons"}
        assert set(trinity) == {"Wide", "Slender"}, cells[:20]
        before, after, _change, looks_before, looks_after = map(_number, trinity["Slender"][3:])
        assert (before, after) == (pytest.approx(0.214, abs=0.003), pytest.approx(0.136, abs=0.003)) and looks_before == looks_after == pytest.approx(11.5, abs=0.4)

    def test_a_bar_and_a_row_light_their_places(self, city: _Example, workflow_page):
        page = workflow_page
        area = next(row["area_id"] for row in _rows(page, RANKING, "name", "area_id") if row["name"] == FIDI)
        frame_nodes(page, [RANKING])
        dismiss_toasts(page)
        middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, [RANKING, "area_id", area])
        assert middle, f"{RANKING} draws no bar for {area}"
        x, y = assert_in_view(page, *middle, "the bar of the Financial District")
        assert page.evaluate(_ON_TOP_JS, [f"#vega{RANKING} canvas", x, y]), "something covers the bar"
        page.mouse.click(x, y)
        _wait_until(page, lambda: sorted(set(page.evaluate(_VEGA_LIT_KEYS_JS, [RANKING, "area_id"]) or [])), [area], "the bar clicked is lit")
        _wait_until(page, lambda: _lit(page, NEIGHBORHOODS, "input_1", "area_id"), [area], "and its neighborhood on the map")

        frame_nodes(page, [BY_ROW])
        node_locator(page, BY_ROW).locator("table.autk-table tbody tr").filter(has_text="Trinity Commons").filter(has_text="Slender").first.click()
        for each in CHANGED:
            _wait_until(page, lambda each=each: set(_lit(page, each, "buildings", "place_id") or []), {"way/278033628"}, f"{each} lights the building of the row")

    def test_a_drag_along_an_axis_keeps_its_places_on_the_map_and_in_the_table(self, city: _Example, workflow_page):
        """The upper half of the subway's axis: the neighborhoods with at least half the stations per square kilometer of the one
        with the most. Where the drag ends decides those a hair above or below."""
        page = workflow_page
        frame_nodes(page, [NEIGHBORHOODS])
        dismiss_toasts(page)
        axis = page.locator(f'.react-flow__node[data-id="{NEIGHBORHOODS}"] g.autk-pcoords-axis[autkBrushId="measure_Subway"] rect.overlay').bounding_box()
        assert axis, "the plot has no axis of the subway to drag along"
        # Past the end of the axis, so that the neighborhood with the most stations, at its very top, is in too.
        x, low, high = axis["x"] + axis["width"] / 2, axis["y"] + axis["height"] / 2, axis["y"] - 12
        page.mouse.move(x, low)
        page.mouse.down()
        page.mouse.move(x, high, steps=8)
        page.mouse.up()
        rows = {row["area_id"]: row for row in _rows(page, RANKING, "area_id", "name", "measure_Subway") if row["name"] != "Average"}
        kept, near = ({area for area, row in rows.items() if row["measure_Subway"] >= least} for least in (0.53, 0.47))
        assert kept and near < set(rows), rows

        def lit() -> set[str]:
            return set(_lit(page, NEIGHBORHOODS, "input_1", "area_id") or []) - {"average"}

        _wait_until(page, lambda: kept <= lit() <= near, True, f"the map lights the places from half the axis up, {sorted(kept)}")
        names = sorted(rows[area]["name"] for area in lit())
        _wait_until(page, lambda: sorted(set(page.evaluate(_LIT_NAMES_JS, NEIGHBORHOOD_TABLE)) - {"Average"}), names, "and so does the table")

    def test_one_measure_on_the_map_and_weights_for_the_subway_alone(self, city: _Example, workflow_page):
        page = workflow_page
        _on_the_canvas(page, NEIGHBORHOOD_SCORE, "Color the map by", "Subway")
        _on_the_canvas(page, WEIGHTS, WEIGHTS_LABEL, "[0, 0, 0, 0, 1, 0, 0, 0, 0, 0]")
        run_all_and_wait(page, timeout_ms=RUN_MS)
        most = _rows(page, RANKING, "name", "score", "value_Subway", "shown")
        first = max((row for row in most if row["name"] != "Average"), key=lambda row: row["value_Subway"])
        assert _ranked(page)[0] == first["name"] and first["score"] == pytest.approx(1) and first["shown"] == first["value_Subway"]
        # The plot keeps the measure that counts and the two that are there to be read.
        frame_nodes(page, [NEIGHBORHOODS])
        _wait_until(page, lambda: page.evaluate(_AXES_JS, NEIGHBORHOODS), ["measure_Subway", "measure_Built", "measure_Year"], "the axes that are left", timeout_ms=SHOWN_MS)

        # Back as it opens, for the scenes after this one.
        _on_the_canvas(page, WEIGHTS, WEIGHTS_LABEL, "[]")
        _on_the_canvas(page, NEIGHBORHOOD_SCORE, "Color the map by", "The score")
        run_all_and_wait(page, timeout_ms=RUN_MS)
        assert _ranked(page)[0] == SOHO

    def test_points_of_ones_own_are_one_more_measure(self, city: _Example, workflow_page):
        page = workflow_page

        def give(rows: str) -> None:
            frame_nodes(page, [OWN])
            _open_tab(page, OWN, "widgets")
            node_locator(page, OWN).get_by_label("CSV file", exact=True).set_input_files({"name": "mine.csv", "mimeType": "text/csv", "buffer": rows.encode()})
            said = f"{len(rows)} characters loaded" if rows else "No file yet"
            expect(node_locator(page, OWN).get_by_text(said)).to_be_visible(timeout=SHOWN_MS)
            run_all_and_wait(page, timeout_ms=RUN_MS)

        # Three places by the East River, on the Lower East Side.
        give("name,longitude,latitude\none,-73.9790,40.7130\ntwo,-73.9785,40.7135\nthree,-73.9780,40.7140\n")
        held = {row["name"]: row["value_Own points"] for row in _rows(page, RANKING, "name", "value_Own points") if row["name"] != "Average"}
        assert [name for name, value in held.items() if value] == ["Lower East Side"], held
        assert "measure_Own points" in page.evaluate(_AXES_JS, NEIGHBORHOODS)

        # An empty file takes them back.
        give("")
        assert "measure_Own points" not in page.evaluate(_AXES_JS, NEIGHBORHOODS) and _ranked(page)[0] == SOHO

    def test_a_building_picked_on_the_map_becomes_a_site_too(self, city: _Example, workflow_page):
        """Each tower then stands on the lot and on it, by the edit that the Map Editor writes."""
        import geopandas as gpd

        page, edit = workflow_page, node_locator(workflow_page, SITE_EDITOR)
        before = _of_the_towers(page)
        stored = load_artifact_as_dict(page.evaluate(_OUTPUT_ARTIFACT_JS, SITE_EDITOR))["data"]
        around, landmark = (gpd.GeoDataFrame.from_features(stored[layer]["data"]["features"], crs=32618) for layer in ("around", "landmark"))
        # The building nearest to the landmark that has room for either tower.
        wide_enough = around.dissolve("building_id").loc[lambda whole: (whole.area > WIDE_ENOUGH) & (whole.index != LOT)]
        picked = wide_enough.distance(landmark.union_all()).idxmin()

        frame_nodes(page, [SITE_EDITOR, EXISTING])
        dismiss_toasts(page)
        _open_layer(page, SITE_EDITOR, "edit", "around")
        x, y = _over(page, EXISTING, wide_enough.loc[picked, "geometry"].representative_point(), picked)
        assert page.evaluate(_SHOWN_JS, [_map(EXISTING), x, y]), f"something covers {picked} on the map"
        page.mouse.click(x, y)
        expect(edit.get_by_test_id("interaction-selection")).to_be_visible(timeout=SHOWN_MS)
        _wait_until(page, lambda: set(_lit(page, EXISTING, "around", "building_id") or []), {picked}, "the building clicked is lit")
        edit.get_by_test_id("interaction-field-design").fill("1")
        edit.get_by_test_id("interaction-form-submit").click()
        _commit(page, SITE_EDITOR, [SITE_EDITOR, "view-cameras", WIDE], [EXISTING, *CHANGED], below=len(_below(FLOW, SITE_EDITOR)))
        assert {row["building_id"] for row in _stored_rows(page, WIDE) if row["design_block"] is not None} == {LOT, picked}
        assert _of_the_towers(page) != before

        # Taken back, the lot is the one site again.
        frame_nodes(page, [SITE_EDITOR])
        edit.get_by_test_id("interaction-undo").click()
        edit.get_by_test_id("interaction-update").click()
        _wait_until(page, lambda: _of_the_towers(page), before, "the lot alone is built on again", timeout_ms=RUN_MS)
        wait_for_run_guard_released(page, timeout_ms=RUN_MS)

    def test_a_visitor_with_no_sign_in_picks_another_landmark_and_another_tower_on_the_dashboard(
        self, city: _Example, workflow_frontend: "FrontendPage", workflow_page, browser, monkeypatch, record_property,
    ):
        page = workflow_page
        run_all_and_wait(page, timeout_ms=RUN_MS)
        kept = _of_the_towers(page)
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        visitor = _Visitor(browser, city.backend)
        # The window of a full screen of 1920 by 1080, or near it.
        visitor.page.set_viewport_size({"width": 1960, "height": 1080})
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        try:
            with street_tiles(visitor.page):
                visitor.opens(_serve_hosted(workflow_frontend, city.backend, monkeypatch), city.dataflow)
                visitor.waits_for("what the owner's run kept", lambda: _drew(visitor.page, PINNED_MAPS))
                assert _of_the_towers(visitor.page) == kept and _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
                carried = visitor.page.evaluate("() => document.querySelector('script#curio-dashboard-payload').textContent.length")
                record_property("dashboard_page_mb", round(carried / 1e6, 2))
                assert carried < 25e6 * 0.75

                # Neither the weights nor a measure on the map asks the visitor's own graphics card for anything but to draw.
                _set(visitor.page, NEIGHBORHOOD_SCORE, "Color the map by", "Noise")
                visitor.waits_for("the noise on the map", lambda: _wait_until(
                    visitor.page, lambda: {row["shown"] == row["value_Noise"] for row in _rows(visitor.page, RANKING, "shown", "value_Noise")}, {True}, "the measure picked", timeout_ms=RUN_MS))
                assert _steps_sent(visitor.asked) == [], "the page measured something for a color" + visitor.story()

                picked = time.monotonic()
                _set(visitor.page, WIDE, "Floor area wanted, 0 for any", "40000")
                visitor.waits_for("twice the floors", lambda: _wait_until(
                    visitor.page, lambda: _of_the_towers(visitor.page).get("Wide", {}).get("Floor area (m2)"), pytest.approx(40000, abs=1), "the wide tower as asked for", timeout_ms=RUN_MS))
                record_property("another_tower_seconds", round(time.monotonic() - picked, 1))
                towers = _of_the_towers(visitor.page)
                assert towers["Wide"]["Height (m)"] > 1.5 * kept["Wide"]["Height (m)"] and towers["Slender"] == kept["Slender"], (towers, kept)
                sent = {line.rsplit("/steps/", 1)[1].split("?", 1)[0] for line in _steps_sent(visitor.asked)}
                assert sent == {"wide-impact"}, f"the visitor's page measured {sorted(sent)}{visitor.story()}"

                _set(visitor.page, LANDMARK, "Landmark", "70 Pine Street")
                visitor.waits_for("the views of another landmark", lambda: _wait_until(
                    visitor.page, lambda: _of_the_towers(visitor.page).get("Slender") not in (None, kept["Slender"]), True, "the slender tower measured from there", timeout_ms=RUN_MS))
                visitor.waits_for("the maps from there", lambda: _drew(visitor.page, PINNED_MAPS))
                assert not visitor.page_errors, visitor.story()
        finally:
            visitor.close()


# ---------------------------------------------------------------------------
# Against the original
# ---------------------------------------------------------------------------

#: How the loading nodes hand on the original's scene: its layers, and for each design the rows with its blocks in place of the site.
LAYER = """\
import geopandas as gpd
import shapely

rows = curio_load_data("{dataset}")
rows = rows.set_crs(32618, allow_override=True)


def layer(name, kind):
    held = rows[rows["layer"] == name].drop(columns="layer").dropna(axis=1, how="all").reset_index(drop=True)
    if kind == "buildings":
        # The page leaves a piece with no height flat, where a pass of Curio's stands it 6 m tall.
        held = held[held["height"] > held["min_height"]].reset_index(drop=True)
    held.metadata = {{"layerType": kind}}
    return held


around = layer("around", "buildings").assign(design=lambda held: (held["building_id"] == "{site}").astype(int))
around.metadata = {{"layerType": "buildings"}}
"""
SCENE = LAYER + """\
landmark = layer("landmark", "buildings")
ground = gpd.GeoDataFrame(geometry=[shapely.box(*around.total_bounds).buffer(50)], crs=rows.crs)
ground.metadata = {{"layerType": "surface"}}
return {{"ground": ground, "around": around, "landmark": landmark}}
"""
CAMERAS = LAYER + """\
pieces = layer("pieces", "roads").rename(columns={{"piece": "piece_id"}}).assign(name=None)
places = layer("places", "points").rename(columns={{"piece": "piece_id"}}).assign(name=None)
eyes = layer("eyes", "points").rename(columns={{"piece": "eye"}})
pieces.metadata, places.metadata, eyes.metadata = {{"layerType": "roads"}}, {{"layerType": "points"}}, {{"layerType": "points"}}
return {{"eyes": eyes, "places": places, "pieces": pieces}}
"""
BUILT = LAYER + """\
import pandas as pd

rest = around[around["design"] == 0]
new = rows[rows["layer"] == "{design}"].drop(columns=["layer", "piece"])
new = new.assign(building_id="{site}", design=1, design_block=range(1, len(new) + 1))
built = gpd.GeoDataFrame(pd.concat([rest.assign(design_block=float("nan")), new], ignore_index=True), crs=rows.crs)
built.metadata = {{"layerType": "buildings"}}
return built
"""


#: How many buildings a design may show otherwise than the original, and by how many looks and pixels at most. An Autark node's database
#: keeps a place to a centimeter, so the eyes stand up to 5 mm beside those of the page, which works them out after it. A wall whose edge
#: runs along a column of pixels then falls on its other side. With the eyes rounded so, the original's own renderer gives these counts too.
#: That is 9 of some 500 buildings, alike on an H100 and an RTX 4080: by 18 of 104,734 pixels at most, and by 2 looks for one that shows
#: in a gap between others.
BESIDE = {"buildings": 10, "looks": 2, "pixels": 20}


def _the_original_through_this_impact(dataset: str) -> dict:
    """A dataflow of the example's own *Impact* for each of the original's designs."""
    python = "curio.builtin/python-computation"
    code = {"scene": SCENE, "views-from": CAMERAS, **{f"{design}-built": BUILT for design in DESIGNS}}
    nodes = [{"id": node_id, "type": python, "x": 0 if "-built" not in node_id else 700, "y": 500 * at, "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
              "content": text.format(dataset=dataset, site=SITE, design=node_id.removesuffix("-built"))} for at, (node_id, text) in enumerate(code.items())]
    nodes += [{**NODES["wide-impact"], "id": f"{design}-impact", "title": design, "x": 1400, "y": 500 * at, "saveOutputDataset": True}
              for at, design in enumerate(DESIGNS)]
    edges = [{"id": f"{source}-{design}-{circle}", "source": source, "sourceHandle": "out", "target": f"{design}-impact", "targetHandle": circle}
             for design in DESIGNS for source, circle in (("views-from", "in"), (f"{design}-built", "in_1"), ("scene", "in_2"))]
    name = "The original's four designs"
    return {"name": name, "dataflow": {"name": name, "task": "", "description": "", "packages": [], "datasets": [], "nodes": nodes, "edges": edges}}


def test_the_impact_of_the_originals_designs_is_what_its_page_gave(app_frontend: "FrontendPage", current_server: str, page):
    """The lot as the page opens on it, the wide tower, the slender one, and the lot cleared: each building's share of the 288
    looks and of their pixels, and the sky over each of 219 pieces of street, before and after. A building shows in the same looks
    and in as many pixels, within 2, but for a few that the eyes' last millimeters decide (``BESIDE``)."""
    page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(page, app_frontend.base_url, current_server, "original_reader")
    with (ORIGINAL / "scene.parquet").open("rb") as held:
        answer = requests.post(f"{current_server}/api/datasets/import", headers={"Authorization": f"Bearer {token}"}, files={"file": ("urbane-scene.parquet", held)}, timeout=120)
    assert answer.status_code == 201, answer.text[:600]
    spec = _the_original_through_this_impact(answer.json()["id"])
    dataflow = _new_dataflow(current_server, token, spec)
    _open_and_run(page, app_frontend.base_url, dataflow, *(f"{design}-impact" for design in DESIGNS))

    views, sky, apart = original("views"), original("sky"), []
    for design in DESIGNS:
        given, beside = _stored(page, current_server, token, dataflow, f"{design}-impact"), []
        mine = {row["building_id"]: row for row in _properties(given["buildings"])}
        for theirs in views[views["design"] == design].to_dict("records"):
            row = mine.get(theirs["building_id"])
            if row is None:
                # The page counts a building with no height, which draws nothing, and a site with nothing on it.
                if theirs["looks_before"] + theirs["looks_after"] and theirs["building_id"] != SITE:
                    apart.append(f"{design}: {theirs['building_id']} is not there")
                continue
            looks = [round(row[f"{when}_looks"] * 288) for when in ("before", "after")]
            pixels = [round(row[f"{when}_pixels"] * 288 * 96 * 96) for when in ("before", "after")]
            off = {what: max(abs(mine_is - theirs[f"{what}_{when}"]) for mine_is, when in zip(counted, ("before", "after"))) for what, counted in (("looks", looks), ("pixels", pixels))}
            if off["looks"] or off["pixels"] > 2:
                near = off["looks"] <= BESIDE["looks"] and off["pixels"] <= BESIDE["pixels"]
                (beside if near else apart).append(f"{design}: {theirs['building_id']} shows in {looks} looks and {pixels} pixels, and in the original {theirs}")
        if len(beside) > BESIDE["buildings"]:
            apart += beside
        over = {row["piece_id"]: row for row in _properties(given["streets"])}
        for theirs in sky[sky["design"] == design].to_dict("records"):
            seen = [over[theirs["piece"]][f"{when}_sky"] * 64 * 64 for when in ("before", "after")]
            if max(abs(seen[0] - theirs["before"]), abs(seen[1] - theirs["after"])) > 2:
                apart.append(f"{design}: the sky over {theirs['piece']} is {seen}, and in the original {theirs}")
    assert not apart, f"{len(apart)} apart: " + "\n".join(apart[:40])

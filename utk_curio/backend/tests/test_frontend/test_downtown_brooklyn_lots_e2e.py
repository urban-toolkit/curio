"""Example 52 as a person uses it: the lots of Downtown Brooklyn that split, merged and changed use.

The example (``docs/examples/52-downtown-brooklyn-lots.json``) links the lots of
two neighborhoods from one year to the next, and draws them in eight charts and
three maps. Here is what its walkthrough tells the reader to do:

- a block clicked in its matrix lights on the block map, and a run follows its
  lots in Lineages; a dot clicked there lights its whole lineage on the lot map
  and in the lots' matrix, and a run draws that lineage's shapes;
- a bar clicked and a box drawn light their lots on the map, and a run keeps the
  bar's lots alone in the totals and draws the others gray;
- another measure, which the title of every matrix then names, and a block
  picked on its map, which lights its row;
- the dashboard, for a visitor with no sign-in: a dot clicked in Lineages lights
  its lineage on the map and in the lots' matrix, and nothing runs;
- a hosted guest runs every node, the package's among them, on a copy of theirs.

What the views should then show is worked out from the shipped lots and from the
rows the charts draw. The street map under the maps is answered in the page
(``street_tiles``), so no request leaves the stack. The maps need WebGPU, so
these run on a GPU runner (``runner_split.py``). What the nodes compute is
``tests/test_downtown_brooklyn_lots.py``'s.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .test_autark_tile_selection_e2e import _sign_in, _standing
from .test_dashboard_page_e2e import _runs_started, _serve_hosted, _Visitor
from .test_hosted_guest_spatial_joins_e2e import _Sent
from .test_map_edits_e2e import _MAP_STATE_JS
from .test_map_tiles_e2e import _new_dataflow
from .test_photo_tiles_map_e2e import RUN_MS, _open, _open_and_run
from .test_tile2net_south_loop_e2e import _Example
from .test_widget_tags_e2e import _open_tab, _panel
from .test_workflows import _MAP_LIT_KEYS_JS, _ON_TOP_JS, _VEGA_LIT_KEYS_JS, _VEGA_MARK_MIDDLE_JS, _wait_until
from .utils import (
    INTERACTION_VIEWPORT,
    KEEP_VEGA_VIEWS_INIT,
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    assert_vega_canvas_rendered,
    at_fraction,
    brush_area,
    close_after_routes,
    dismiss_toasts,
    frame_nodes,
    play_node_and_wait_for_its_run,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    stand_ins_in_place,
    street_tiles,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "downtown-brooklyn-lots"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "52-downtown-brooklyn-lots.json")
LOTS_FILE = Path(REPO_ROOT, "datasets", "data.nyc.downtown-brooklyn-lots@1", "data", "lots.parquet")
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
VIEWS = {node["id"]: node["type"].split("/")[1] for node in FLOW["nodes"] if node["type"].endswith(("/vis-vega", "/autk-grammar"))}
PINNED = [node["id"] for node in FLOW["nodes"] if node.get("dashboardPinned")]

BLOCKS, BLOCK_MAP, LOT_MAP, LOTS = "block-history", "block-map", "lot-map", "lot-history"
LINEAGES, SHAPES, BARS, DOTS, SETTINGS = "lineage-chart", "shapes-over-time", "one-value", "two-values", "study-settings"
MATRICES = ["neighborhood-history", BLOCKS, LOTS]
#: A block of two lineages, each of lots that merged, and not the block that opens.
BLOCK = "145"

# The rows of a chart's table, each as its values of *keys*; null before the chart has a view.
_ROWS_JS = """([id, keys]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    return view ? view.data("input_0").map((row) => keys.map((key) => row[key])) : null;
}"""


@pytest.fixture(scope="module")
def lots():
    """The shipped lots, a row for each lot and year."""
    import geopandas as gpd

    return gpd.read_parquet(LOTS_FILE)


@pytest.fixture(scope="class")
def brooklyn(workflow_page, workflow_frontend: "FrontendPage", current_server: str) -> Iterator[_Example]:
    """The example as the dataflow of one account, which every scene opens."""
    workflow_page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(workflow_page, workflow_frontend.base_url, current_server, "lots_reader")
    with stand_ins_in_place(workflow_page, current_server, token, SPEC):
        yield _Example(current_server, token, _new_dataflow(current_server, token, SPEC))


def _open_as_it_ships(page, base: str, example: _Example) -> None:
    """Open the example with what it ships with, whatever the scene before left
    in it, and run it to the end of every view."""
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    api_json(f"{example.backend}/api/projects/{example.dataflow}", example.token, method="PUT", payload={"spec": SPEC})
    _open_and_run(page, base, example.dataflow, *(view for view, kind in VIEWS.items() if kind == "autk-grammar"))
    _drew(page, VIEWS)


def _drew(page, views) -> None:
    """Each of *views* drew its marks or its features."""
    for view in views:
        if VIEWS[view] == "vis-vega":
            assert_vega_canvas_rendered(page, view, timeout=RUN_MS)
        else:
            assert_autark_map_drawn(page, view, timeout=RUN_MS)


def _rows(page, chart: str, *keys: str) -> list[list]:
    """The values of *keys* in each row *chart* draws from."""
    rows = page.evaluate(_ROWS_JS, [chart, list(keys)])
    assert rows, f"{chart} draws no row"
    return rows


def _lit(page, view: str, key: str) -> list | None:
    """The values of *key* that *view* lights, each once, in order."""
    if VIEWS[view] == "vis-vega":
        lit = page.evaluate(_VEGA_LIT_KEYS_JS, [view, key])
    else:
        lit = (page.evaluate(_MAP_LIT_KEYS_JS, [view, key]) or {}).get("lit")
    return None if lit is None else sorted(set(lit))


def _lights(page, view: str, key: str, expected, when: str) -> None:
    _wait_until(page, lambda: _lit(page, view, key), sorted(expected), f"{when}, {view} lights")


def _click(page, chart: str, key: str, value, kind: str = "rect", *, framed: bool = True) -> None:
    """Click the mark of *chart*, of *kind*, whose row holds *value* in *key*."""
    if framed:
        frame_nodes(page, [chart])
    dismiss_toasts(page)
    middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, [chart, key, value, kind])
    assert middle, f"{chart} draws no {kind} for {value!r} in {key}"
    x, y = assert_in_view(page, *middle, f"{value!r} in {chart}")
    assert page.evaluate(_ON_TOP_JS, [f"#vega{chart} canvas", x, y]), f"something covers {value!r} in {chart}"
    page.mouse.click(x, y)


def _run(page, *views: str) -> None:
    """Play each of *views*, which runs what is out of date above it too."""
    for view in views:
        frame_nodes(page, [view])
        ended = play_node_and_wait_for_its_run(page, view, timeout_ms=RUN_MS)
        assert ended == "done", f"{view} ended in {ended}"


def _gray(page, node: str) -> int:
    """How many places the map of *node* draws gray, with no value."""
    return ((page.evaluate(_MAP_STATE_JS, node) or {}).get("input_2") or {}).get("drawn", 0)


def _lineage_of(page, dot: str) -> tuple[str, list[str], list[str]]:
    """The lineage of a *dot* that Lineages draws, a ``lot_year``: its id, its
    dots, and its lots of the last year."""
    rows = _rows(page, LINEAGES, "lineage", "lot_year", "lot", "year")
    lineage = next(row[0] for row in rows if row[1] == dot)
    held = [row for row in rows if row[0] == lineage]
    last = max(row[3] for row in rows)
    return lineage, [row[1] for row in held], [row[2] for row in held if row[3] == last]


class TestTheLotsOfDowntownBrooklyn:
    def test_a_block_and_then_its_lineage_are_followed_from_view_to_view(
        self, brooklyn: _Example, workflow_frontend: "FrontendPage", workflow_page,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, brooklyn)
        assert {block for block, in _rows(page, LINEAGES, "block")} == {"174"}

        # 1. A click on a cell of the block's row lights the block on its map.
        _click(page, BLOCKS, "cell", f"2020/{BLOCK}")
        _lights(page, BLOCKS, "block", [BLOCK], "after a click on a block's row")
        _lights(page, BLOCK_MAP, "block", [BLOCK], "after a click on a block's row")

        # 2. A run of Lineages takes the lots of that block, and one of Lot history shows them.
        _run(page, LINEAGES, LOTS)
        rows = _rows(page, LINEAGES, "block", "lot_year", "lineage")
        assert {block for block, *_ in rows} == {BLOCK} and len({lineage for *_, lineage in rows}) == 2

        # 3. A click on a dot lights its whole lineage there, on the lot map and in the lots' matrix.
        dot = rows[-1][1]
        lineage, held, now = _lineage_of(page, dot)
        assert 1 < len(held) < len(rows) and now
        _click(page, LINEAGES, "lot_year", dot, "symbol")
        _lights(page, LINEAGES, "lot_year", held, "after a click on a dot")
        _lights(page, LOT_MAP, "lot", now, "after a click on a dot")
        listed = {cell for cell, in _rows(page, LOTS, "cell")}
        _lights(page, LOTS, "cell", listed.intersection(held), "after a click on a dot")
        save_node_closeup(page, STEM, LINEAGES, test_name="lineage", still=True, sweep_toasts=True)

        # 4. A run of Shapes over time draws the shapes of that lineage alone.
        _run(page, SHAPES)
        assert {of for kind, of in _rows(page, SHAPES, "kind", "lineage") if kind == "shape"} == {lineage}
        save_node_closeup(page, STEM, SHAPES, test_name="lineage-shapes", still=True, sweep_toasts=True)

    def test_bars_and_a_box_light_their_lots_and_a_run_keeps_those_of_the_bars(
        self, brooklyn: _Example, workflow_frontend: "FrontendPage", workflow_page, lots,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, brooklyn)
        first, last = lots["year"].min(), lots["year"].max()
        vacant = lots[lots["use"] == "vacant"]

        # 1. A click on the bar of the vacant lots lights them on the map.
        _click(page, BARS, "bar", "vacant")
        _lights(page, LOT_MAP, "lot", vacant[vacant["year"] == last]["lot"], "after a click on the vacant lots' bar")

        # 2. A run totals them alone: gray is every place without one in the first year or in the last.
        _run(page, BLOCK_MAP, LOT_MAP)
        for node, place, everyone in ((BLOCK_MAP, "block", lots), (LOT_MAP, "lot", lots[lots["year"] == last])):
            both = set(vacant[vacant["year"] == first][place]) & set(vacant[vacant["year"] == last][place])
            _wait_until(page, lambda node=node: _gray(page, node), len(set(everyone[place]) - both), f"with the vacant lots alone, {node} draws gray")
        save_node_closeup(page, STEM, BLOCK_MAP, test_name="vacant", still=True, sweep_toasts=True)

        # 3. A box over some dots lights those lots, in the chart and on the map.
        frame_nodes(page, [DOTS])
        dismiss_toasts(page)
        area = brush_area(page, f"#vega{DOTS} canvas")
        assert area, "the dots have no area to draw a box over"
        page.mouse.move(*at_fraction(area, (0.6, 0.1)))
        page.mouse.down()
        page.mouse.move(*at_fraction(area, (0.9, 0.5)), steps=10)
        page.mouse.up()
        _wait_until(page, lambda: bool(_lit(page, DOTS, "lot")), True, "after a box, some dots are lit")
        _lights(page, LOT_MAP, "lot", _lit(page, DOTS, "lot"), "after a box over some dots")

    def test_another_measure_is_in_every_title_and_a_block_picked_on_its_map_lights_its_row(
        self, brooklyn: _Example, workflow_frontend: "FrontendPage", workflow_page, lots,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, brooklyn)
        assert all("floor area of homes (m²)" in _rows(page, chart, "title")[0][0] for chart in MATRICES)
        frame_nodes(page, [SETTINGS])
        _open_tab(page, SETTINGS, "widgets")
        _panel(page, SETTINGS).get_by_label("Measure", exact=True).select_option("land")
        run_all_and_wait(page, timeout_ms=RUN_MS)
        for chart, what in zip(MATRICES, ("Neighborhoods", "Blocks", "Lots of block 174")):
            _wait_until(page, lambda chart=chart: _rows(page, chart, "title")[0][0], f"{what}: land (m²), change since 2011", f"{chart}'s title")

        # The block at the top of the matrix, picked on the map by a point inside its largest lot.
        block = _rows(page, BLOCKS, "block")[0][0]
        now = lots[(lots["year"] == lots["year"].max()) & (lots["block"] == block)].to_crs(3395)
        inside = now.geometry[now.area.idxmax()].representative_point()
        frame_nodes(page, [BLOCK_MAP])
        dismiss_toasts(page)
        seen, box = _standing(page, BLOCK_MAP), page.locator(f"#autk-grammar-map-{BLOCK_MAP}").bounding_box()
        page.mouse.dblclick(*assert_in_view(
            page, box["x"] + box["width"] * (0.5 + (inside.x - seen.x) / seen.metres / seen.width),
            box["y"] + box["height"] * (0.5 - (inside.y - seen.y) / seen.metres / seen.height), f"block {block} on its map"))
        _lights(page, BLOCK_MAP, "block", [block], f"after a pick on block {block}")
        _lights(page, BLOCKS, "block", [block], f"after a pick on block {block}")

    def test_a_visitor_with_no_sign_in_clicks_a_lineage_and_nothing_runs(
        self, brooklyn: _Example, workflow_frontend: "FrontendPage", workflow_page, browser, monkeypatch,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, brooklyn)
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        hosted = _serve_hosted(workflow_frontend, brooklyn.backend, monkeypatch)
        visitor = _Visitor(browser, brooklyn.backend)
        visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)

        def clicks_a_dot() -> None:
            dot = _rows(visitor.page, LINEAGES, "lot_year")[-1][0]
            _lineage, held, now = _lineage_of(visitor.page, dot)
            _click(visitor.page, LINEAGES, "lot_year", dot, "symbol", framed=False)
            _lights(visitor.page, LINEAGES, "lot_year", held, "after a visitor's click")
            _lights(visitor.page, LOT_MAP, "lot", now, "after a visitor's click")
            _lights(visitor.page, LOTS, "cell", {cell for cell, in _rows(visitor.page, LOTS, "cell")}.intersection(held), "after a visitor's click")

        try:
            with street_tiles(visitor.page) as asked:
                visitor.opens(hosted, brooklyn.dataflow)
                visitor.waits_for("what the owner's run kept", lambda: _drew(visitor.page, PINNED))
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
                visitor.waits_for("a visitor's click", clicks_a_dot)
                assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
                assert asked, "the visitor's maps asked for no street" + visitor.story()
        finally:
            visitor.close()


def test_a_hosted_guest_runs_every_node_in_a_copy_of_their_own(app_frontend: "FrontendPage", current_server: str, browser):
    """The guest's page sends each node to be run, the package's among them:
    the guests' account has the packages of the dataflows Curio ships."""
    guest = api_json(f"{current_server}/api/auth/signin/guest", "", method="POST", payload={})["user"]["username"]
    example = api_json(f"{current_server}/api/testing/stub-project", "", method="POST",
                       payload={"username": guest, "name": FLOW["name"], "spec": {"dataflow": FLOW}})["id"]
    context = browser.new_context(viewport=INTERACTION_VIEWPORT)
    try:
        sent, page = _Sent(context), context.new_page()
        page.add_init_script(KEEP_VEGA_VIEWS_INIT)
        with street_tiles(page):
            _open(page, app_frontend.base_url, example, "owner")
            run_all_and_wait(page, timeout_ms=RUN_MS)
            for node in FLOW["nodes"]:
                wait_for_node_done(page, node["id"], timeout_ms=RUN_MS)
            _drew(page, VIEWS)
        computed = {node["id"] for node in FLOW["nodes"] if node["id"] not in VIEWS}
        assert computed <= set(sent.played), f"the guest's page sent no run of {sorted(computed - set(sent.played))}"
        assert not sent.followed, f"the guest's Run All followed a run on the server: {sent.followed[:5]}"
    finally:
        close_after_routes(context)

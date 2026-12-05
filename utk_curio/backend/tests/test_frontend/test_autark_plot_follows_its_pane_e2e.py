"""Playwright E2E: an Autark plot its document did not size follows its node's width, and only the last run's plot does.

An Autark node hands autk-grammar each plot its document did not size at
width ``'auto'`` (``utils/autkPlotSizing.ts``): autk-plot draws the plot at its
element's width and follows that width as the node is resized. Each run of the
node lets the run before it go, its grammar with its maps (``trackMaps``,
autk-grammar's ``destroy()``), so that run's plots stop following their
elements before the new run draws.

1. A resize after a rerun never brings the first run's plot back: the page
   holds one plot, the second run's, which follows the node to its new width,
   and the first run's plot stays off the page as it was drawn.
2. A brush on the plot survives a resize of the node: autk-plot scales the
   brush to the plot's new width, and the bars it lit stay lit, no others.

A Data Loading node feeds the plot six bars. An Autark node runs only on
WebGPU, so this needs a WebGPU adapter: CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_plot_follows_its_pane_e2e.py -v
"""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .test_selection_tags_e2e import _UNSCROLL_JS
from .test_widget_tags_e2e import _open_tab
from .utils import (
    INTERACTION_SHOWN_TIMEOUT_MS,
    INTERACTION_VIEWPORT,
    assert_in_view,
    bar_boxes,
    brush_area,
    brush_mismatches,
    dismiss_toasts,
    frame_node,
    lit_labels,
    node_locator,
    play_node,
    require_owner_view,
    require_project_page,
    require_user_auth,
    run_all_and_wait,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_node_run_to_end,
    wait_for_run_guard_released,
    watch_node_run,
    webgpu_adapter,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

DATA = "follow-data"
PLOT = "follow-plot"
#: The element the plot draws in: the node's one view fills the node.
PLOT_ELEMENT = f"#autk-grammar-plot-{PLOT}"
#: How long a run of this small dataflow may take.
RUN_MS = 240000
#: How far right the resize drags the node's corner, in pixels.
WIDER_PX = 240

LABELS = ["A", "B", "C", "D", "E", "F"]
HEIGHTS = [30, 24, 18, 12, 9, 18]
FIRST_TITLE = "First run"
SECOND_TITLE = "Second run"

DATA_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    f'    {{"label": {json.dumps(LABELS)}, "height": {json.dumps(HEIGHTS)}}},\n'
    f"    geometry=[Point(-87.63 + i * 0.001, 41.88) for i in range({len(LABELS)})],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)


def _plot(title: str) -> str:
    """A bar per row, brushed across, titled *title*. The document sets no
    size, so the node fits the plot to its element."""
    return json.dumps({"plot": {
        "dataRef": "input_0", "mark": "bar", "axis": ["label", "height"],
        "events": ["brushX"], "title": title,
    }}, indent=2)


def _node(node_id: str, node_type: str, x: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": 0, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _spec(name: str) -> dict:
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [
            _node(DATA, "curio.builtin/data-loading", 0, DATA_CODE),
            _node(PLOT, "curio.builtin/autk-grammar", 650, _plot(FIRST_TITLE)),
        ],
        "edges": [{"id": f"reactflow__edge-{DATA}out-{PLOT}in", "source": DATA, "target": PLOT}],
    }}


# The width autk-plot follows: its element's, less the element's padding
# (autk-plot's hostWidth).
_HOST_WIDTH_JS = """
    const hostWidth = (el) => {
        const style = getComputedStyle(el);
        const padding = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
        return Math.floor(el.clientWidth - padding);
    };"""

# Every Autark plot on the page, with its title, its width and whether it is
# in the plot's element; the width the element gives a plot; and the plot
# _KEEP_PLOT_JS kept, read the same way, with whether it is still on the page.
_PLOTS_JS = "(selector) => {" + _HOST_WIDTH_JS + """
    const el = document.querySelector(selector);
    const read = (svg) => {
        const heading = svg.querySelector('.plot-title');
        return { title: heading ? heading.textContent : null, width: Number(svg.getAttribute('width')),
                 inElement: !!el && el.contains(svg), onPage: svg.isConnected };
    };
    const kept = window.__curioKeptPlot;
    return { plots: [...document.querySelectorAll('svg.autk-plot')].map(read),
             element: el ? hostWidth(el) : null, kept: kept ? read(kept) : null };
}"""

# Keep the plot the element holds now on window, to read it after a rerun.
_KEEP_PLOT_JS = """(selector) => {
    const svg = document.querySelector(selector + ' svg.autk-plot');
    window.__curioKeptPlot = svg;
    return !!svg;
}"""

# Whether the element holds a plot of *count* bars titled *title*.
_PLOT_DRAWN_JS = """([selector, count, title]) => {
    const el = document.querySelector(selector);
    const svg = el && el.querySelector('svg.autk-plot');
    if (!svg) return false;
    const heading = svg.querySelector('.plot-title');
    return svg.querySelectorAll('.autkMark').length === count && !!heading && heading.textContent === title;
}"""

# The plot's width once it is the width its element gives it (see
# _HOST_WIDTH_JS) and at least *least*; false until then.
_FOLLOWED_JS = "([selector, least]) => {" + _HOST_WIDTH_JS + """
    const el = document.querySelector(selector);
    const svg = el && el.querySelector('svg.autk-plot');
    if (!svg || !el.clientWidth) return false;
    const width = Number(svg.getAttribute('width'));
    return width >= least && width === hostWidth(el) ? width : false;
}"""


def _open(page, app_frontend, current_server, *, username: str, name: str) -> None:
    """Open the dataflow, run it all, and wait for the first run's plot."""
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size(INTERACTION_VIEWPORT)
    spec = _spec(name)
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=username,
        project_name=name,
        project_spec=spec,
    )
    require_owner_view(page)
    for node in spec["dataflow"]["nodes"]:
        node_locator(page, node["id"]).wait_for(state="visible", timeout=45000)
    adapter = webgpu_adapter(page)
    assert adapter, f"this browser has no WebGPU adapter, and an Autark node runs on WebGPU: {adapter}"
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    _wait_for_plot(page, FIRST_TITLE)


def _wait_for_plot(page, title: str) -> None:
    try:
        page.wait_for_function(_PLOT_DRAWN_JS, arg=[PLOT_ELEMENT, len(LABELS), title], timeout=60000, polling=100)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the node drew no plot of {len(LABELS)} bars titled {title!r}: "
            f"{page.evaluate(_PLOTS_JS, PLOT_ELEMENT)['plots']}"
        ) from None


def _followed_width(page, *, least: int, what: str) -> int:
    """The plot's width, once it is its element's and at least *least*.

    autk-plot follows its element on animation frames, which a loaded GPU
    runner can withhold for long stretches: the wait is an Autark node's."""
    try:
        return page.wait_for_function(
            _FOLLOWED_JS, arg=[PLOT_ELEMENT, least], timeout=INTERACTION_SHOWN_TIMEOUT_MS, polling=100,
        ).json_value()
    except PlaywrightTimeoutError:
        plots = page.evaluate(_PLOTS_JS, PLOT_ELEMENT)
        raise AssertionError(
            f"{what}: the plot is not as wide as its element ({plots['element']} px) "
            f"and at least {least} px: {plots['plots']}"
        ) from None


def _assert_as_wide_as_its_element(plots: dict, least: int, what: str) -> None:
    """The one plot in *plots* is as wide as its element, at least *least*,
    both read in the same evaluate."""
    width = plots["plots"][0]["width"]
    assert width == plots["element"] and width >= least, (
        f"{what}: the plot is {width} px wide in an element that gives it {plots['element']} px, "
        f"and should be at least {least} px"
    )


def _widen(page) -> None:
    """Drag the plot node's corner handle WIDER_PX to the right, as a hand does."""
    handle = page.locator(f'[id="{PLOT}resizer"]')
    handle.wait_for(state="attached", timeout=10000)
    box = handle.bounding_box()
    assert box, "the plot node's resize handle is not drawn"
    x, y = assert_in_view(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, "the resize handle")
    assert page.evaluate(
        "([id, x, y]) => document.elementFromPoint(x, y) === document.getElementById(id)",
        [f"{PLOT}resizer", x, y],
    ), f"something covers the plot node's resize handle at ({x:.0f}, {y:.0f})"
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(*assert_in_view(page, x + WIDER_PX / 2, y, "the resize's middle"), steps=8)
    page.mouse.move(*assert_in_view(page, x + WIDER_PX, y, "the resize's end"), steps=8)
    page.mouse.up()


def _wait_for_lit(page, expected: list[str], what: str, *, timeout_ms: int = 15000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    lit = lit_labels(page, PLOT_ELEMENT)
    while lit != sorted(expected) and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        lit = lit_labels(page, PLOT_ELEMENT)
    assert lit == sorted(expected), f"{what}: the plot lights {lit!r}, not {sorted(expected)!r}"


def test_a_resize_after_a_rerun_never_brings_the_first_runs_plot_back(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, username="autark_plot_rerun_resize",
          name="Autark plot rerun then resize")
    assert page.evaluate(_KEEP_PLOT_JS, PLOT_ELEMENT), "the first run drew no plot"

    # A second run of the same plot, with another title.
    _open_tab(page, PLOT, "grammar")
    set_node_code(page, PLOT, _plot(SECOND_TITLE))
    watch_node_run(page, PLOT)
    play_node(page, PLOT)
    status = wait_for_node_run_to_end(page, PLOT, node_type="AUTK_GRAMMAR", timeout_ms=RUN_MS)
    wait_for_run_guard_released(page, timeout_ms=RUN_MS)
    assert status == "done", f"the plot node did not draw again: {status}"
    _open_tab(page, PLOT, "output")
    _wait_for_plot(page, SECOND_TITLE)
    dismiss_toasts(page)

    page.evaluate(_UNSCROLL_JS, PLOT)
    frame_node(page, PLOT)
    before = _followed_width(page, least=0, what="After the second run")
    first = page.evaluate(_PLOTS_JS, PLOT_ELEMENT)["kept"]
    assert first["title"] == FIRST_TITLE and not first["onPage"], (
        f"the second run left the first run's plot on the page: {first}"
    )
    _widen(page)
    _followed_width(page, least=before + WIDER_PX // 2, what="After the node was widened")
    # Room for a late frame of either run's plot to land.
    page.wait_for_timeout(1000)

    plots = page.evaluate(_PLOTS_JS, PLOT_ELEMENT)
    shown = [(plot["title"], plot["inElement"]) for plot in plots["plots"]]
    assert shown == [(SECOND_TITLE, True)], (
        f"after a rerun and a resize the page shows the plots {plots['plots']}, not the second run's alone"
    )
    _assert_as_wide_as_its_element(plots, before + WIDER_PX // 2, "After the node was widened")
    assert plots["kept"] == first, (
        f"the first run's plot changed when the node was resized: {first} became {plots['kept']}"
    )


def test_a_brush_on_the_plot_survives_a_resize_of_the_node(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, username="autark_plot_brush_resize",
          name="Autark plot brush then resize")
    page.evaluate(_UNSCROLL_JS, PLOT)
    frame_node(page, PLOT)
    before = _followed_width(page, least=0, what="Before the brush")
    bars = bar_boxes(page, PLOT_ELEMENT)
    labels = [bar["label"] for bar in bars]
    assert labels == LABELS, f"the plot draws its bars as {labels}"
    area = brush_area(page, PLOT_ELEMENT)
    assert area, "the plot has no brush to drag"

    # From inside the second bar to inside the fourth: those three bars and no
    # others, whether a brush takes a bar it reaches or only one whose middle
    # it covers.
    start, end = bars[1], bars[3]
    y = area["y"] + 0.5 * area["height"]
    page.mouse.move(*assert_in_view(page, start["left"] + 0.25 * (start["right"] - start["left"]), y, "bar B"))
    page.mouse.down()
    page.mouse.move(*assert_in_view(page, end["left"] + 0.75 * (end["right"] - end["left"]), y, "bar D"), steps=8)
    page.mouse.up()
    brushed = LABELS[1:4]
    _wait_for_lit(page, brushed, "After the brush")
    wrong = brush_mismatches(page, PLOT_ELEMENT)
    assert wrong is not None, "the brush was gone once the pointer let go"
    assert wrong == [], f"before the resize the brush and the lit bars disagree: {wrong}"

    _widen(page)
    _followed_width(page, least=before + WIDER_PX // 2, what="After the node was widened")
    # Room for the resize's last frame to land.
    page.wait_for_timeout(1000)
    _assert_as_wide_as_its_element(
        page.evaluate(_PLOTS_JS, PLOT_ELEMENT), before + WIDER_PX // 2, "After the node was widened",
    )

    # The bars took the new width, so a brush left where it was drawn would
    # cover other bars than the lit ones.
    wrong = brush_mismatches(page, PLOT_ELEMENT)
    assert wrong is not None, "the brush was gone once the node was widened"
    assert wrong == [], f"once the node was widened the brush and the lit bars disagree: {wrong}"
    lit = lit_labels(page, PLOT_ELEMENT)
    assert lit == brushed, f"once the node was widened the plot lights {lit}, not the bars brushed, {brushed}"

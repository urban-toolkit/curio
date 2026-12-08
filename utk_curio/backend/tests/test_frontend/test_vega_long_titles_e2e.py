"""Playwright E2E: a fitted chart whose titles are longer than its plot keeps its size under the pointer.

The owner's report: in a shipped example's scatter of Niterói's summer
temperature against the share of green, moving the mouse over the chart made it
shrink along y, move after move, until nothing was left.

A Vega-Lite chart that sets no size is fitted to its node
(``utils/vegaSpecSizing.ts``), and with ``resize: true`` Vega lays it out again
on every update. A hover is an update, and so is the ``view.resize()`` the
node's resize observer calls. Vega counts a title's whole length in the chart's
margins and centers an axis title on its axis. So a title longer than the plot
stuck out past both ends of it, the fit took that room from the plot, and the
shorter plot left more of the title sticking out: each layout made the plot
smaller. The scatter's y title, "Mean summer surface temperature, 2020 to 2024
(°C)", is taller than its plot in a node's default box, and its title is wider
than its plot in a narrow node. Now a fitted chart's titles are limited to its
plot, and a longer one is cut with an ellipsis.

The chart here is that scatter as the example ships it, typed again: its title,
axis titles, points and regression line. Its rows are made-up cells spread over
the plot, so that many points sit clear of the others. It is drawn in two
nodes:

* the default box, 525x350, the case reported, where the y title and the
  title run past the plot;
* a node 300 px wide, where the title and the x title run past it too.

In each node, with the real pointer:

* the pointer crosses the whole chart in a zigzag, 50 points over its points
  and the space between them, then visits 10 of its points, then leaves it;
* then 20 hovers, each onto one of its points clear of the others, until Vega
  holds that point under the pointer, and back off the chart until it holds
  none;
* then 20 resizes, the ``view.resize().runAsync()`` the node's resize observer
  makes.

After the sweep, and after each hover and each resize, the plot and its group
box must equal the first read, once the chart held still after its first draw;
and that plot fills at least half its mount each way, so a chart that shrank
before the pointer came cannot pass. A close-up of the narrow node shows the
titles cut.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_vega_long_titles_e2e.py -v
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from .test_vega_fixed_size_e2e import (
    Chart,
    _brief,
    _hover_once,
    _marks,
    _plot_after,
    _resize_once,
    _settled_plot,
    _size,
    _targets,
)
from .utils import (
    KEEP_VEGA_VIEWS_INIT,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_nodes,
    move_pointer_over_vega_chart,
    node_locator,
    read_node_error_text,
    require_owner_view,
    require_project_page,
    require_user_auth,
    run_all_and_wait,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

#: How many times the chart is hovered, and how many times it is resized.
HOVERS = 20
RESIZES = 20

LOADER_ID = "long-titles-cells"
CHART_ID = "long-titles-scatter"
TEMPERATURE = "summer temperature, 2020 to 2024 (\N{DEGREE SIGN}C)"

#: Made-up cells of a city: each one's row and column, its green share and its
#: mean summer temperature, cooler where greener as in the example, scattered
#: about the trend so that the points spread over the plot.
CELLS = [
    [k // 6, k % 6, round((k + 0.5) / 36, 3), round(34.5 - 4.0 * (k + 0.5) / 36 + ((k * 37) % 11 - 5) * 0.3, 2)]
    for k in range(36)
]

CELLS_LOADER = (
    "import pandas as pd\n"
    "\n"
    "# Made-up cells of a city: each one's green share and mean summer temperature.\n"
    f"cells = {json.dumps(CELLS)}\n"
    "return pd.DataFrame([\n"
    f'    {{"row": row, "column": column, "green share": green, {json.dumps(TEMPERATURE)}: heat}}\n'
    "    for row, column, green, heat in cells\n"
    "])\n"
)

#: The scatter as the example ships it: no size of its own, so its node fits it.
SCATTER = {
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "title": "Niter\N{LATIN SMALL LETTER O WITH ACUTE}i's land: summer temperature against the share of green",
    "layer": [
        {
            "mark": {"type": "point", "filled": True, "opacity": 0.6},
            "encoding": {
                "x": {"field": "green share", "type": "quantitative", "title": "Share of the cell that is green"},
                "y": {
                    "field": TEMPERATURE,
                    "type": "quantitative",
                    "scale": {"zero": False},
                    "title": "Mean summer surface temperature, 2020 to 2024 (\N{DEGREE SIGN}C)",
                },
            },
        },
        {
            "mark": {"type": "line", "color": "#d62728", "strokeWidth": 2},
            "transform": [{"regression": TEMPERATURE, "on": "green share"}],
            "encoding": {
                "x": {"field": "green share", "type": "quantitative"},
                "y": {"field": TEMPERATURE, "type": "quantitative"},
            },
        },
    ],
}

#: What the hovers read of the chart, in the shape test_vega_fixed_size_e2e.py's
#: hovers take: its points, each told from the others by its cell.
SCATTER_CHART = Chart(
    slug="scatter",
    title="Summer temperature against the share of green",
    loaders=((LOADER_ID, CELLS_LOADER),),
    node_id=CHART_ID,
    spec=SCATTER,
    box=(0, 0),
    hovered=("symbol",),
    marks={"symbol": len(CELLS)},
    keys={"symbol": ("row", "column")},
    says=None,
    colored={},
    legend=False,
)


@dataclass(frozen=True)
class Node:
    slug: str
    #: The chart node's box; None for the default box a new node gets.
    box: tuple[int, int] | None
    #: Where its titles run past the plot.
    past: str
    #: The close-up's name, for a node whose frame shows the titles cut.
    closeup: str | None = None


NODES = [
    Node(slug="default-box", box=None, past="the y title and the title run past the plot"),
    Node(slug="narrow-node", box=(300, 350), past="the title, the x title and the y title run past the plot",
         closeup="narrow-node"),
]


def _dataflow(node: Node) -> dict:
    name = f"Summer temperature against the share of green, {node.slug}"
    box = {} if node.box is None else {"width": node.box[0], "height": node.box[1]}
    return {"dataflow": {
        "name": name,
        "task": "",
        "timestamp": 1789193389280,
        "provenance_id": name,
        "nodes": [
            {"id": LOADER_ID, "type": "curio.builtin/data-loading", "x": 0, "y": 0, "content": CELLS_LOADER,
             "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}},
            {"id": CHART_ID, "type": "curio.builtin/vis-vega", "x": 620, "y": 0,
             "content": json.dumps(SCATTER, indent=2, ensure_ascii=False), "in": "DEFAULT", "out": "DEFAULT",
             "goal": "", "metadata": {"keywords": []}, **box},
        ],
        "edges": [
            {"id": f"reactflow__edge-{LOADER_ID}out-{CHART_ID}in", "source": LOADER_ID, "target": CHART_ID,
             "sourceHandle": "out", "targetHandle": "in"},
        ],
    }}


def _measured(node: Node, before: dict, unsettled: list[dict], clear: int, swept: dict, after_sweep: dict,
              hovers: list[dict], resizes: list[dict]) -> str:
    """What the test measured, one line per node for the CI log."""
    fields = ("plot", "group", "viewSize", "canvas", "mount")
    each_hover = [{k: h.get(k) for k in ("hover", "target") + fields + ("missed",)} for h in hovers]
    each_resize = [{k: r.get(k) for k in ("resize",) + fields} for r in resizes]
    return (
        f"[vega-long-titles] {node.slug}: box {node.box or 'default'}, autosize {before['autosize']}, "
        f"first draw plot {before['plot']} group {before['group']} view {before['viewSize']} "
        f"canvas {before['canvas']} mount {before['mount']} origin {before['origin']}"
        f"{' (still moving: ' + json.dumps([u['plot'] for u in unsettled]) + ')' if unsettled else ''}; "
        f"points clear enough to hover {clear}; sweep {json.dumps(swept)}, after it plot {after_sweep['plot']} "
        f"group {after_sweep['group']}; after hover {HOVERS} plot {hovers[-1]['plot']} group {hovers[-1]['group']}; "
        f"after resize {RESIZES} plot {resizes[-1]['plot']} group {resizes[-1]['group']}; "
        f"each hover: {json.dumps(each_hover)}; each resize: {json.dumps(each_resize)}"
    )


@pytest.mark.parametrize("node", NODES, ids=[node.slug for node in NODES])
def test_a_chart_whose_titles_outrun_its_plot_keeps_its_size_under_the_pointer(
    app_frontend: "FrontendPage", current_server: str, page, capsys, node: Node,
):
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    spec = _dataflow(node)
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Long Titles Chart",
        username=f"vega_long_titles_{node.slug.replace('-', '_')}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    for each in spec["dataflow"]["nodes"]:
        node_locator(page, each["id"]).wait_for(state="visible", timeout=45000)

    run_all_and_wait(page, timeout_ms=180000)
    status = wait_for_node_settled(page, CHART_ID, node_type="vis-vega", timeout_ms=120000)
    detail = read_node_error_text(node_locator(page, CHART_ID)) if status == "error" else ""
    assert status == "done", f"the scatter did not draw: {detail}"
    assert_vega_canvas_rendered(page, CHART_ID)
    dismiss_toasts(page)
    frame_nodes(page, [CHART_ID])

    # The chart once it holds still after its first draw, and its points.
    before, unsettled = _settled_plot(page, CHART_ID)
    drawn = _marks(page, CHART_ID, "symbol")
    clear = len(_targets(drawn, "symbol"))

    # The pointer waved across the chart, then hovers onto its points, then
    # the resizes of its node's resize observer.
    swept = move_pointer_over_vega_chart(page, CHART_ID)
    after_sweep = _plot_after(page, CHART_ID)
    hovers = [_hover_once(page, SCATTER_CHART, k) for k in range(HOVERS)]
    resizes = [_resize_once(page, CHART_ID, k) for k in range(RESIZES)]
    # Past pytest's capture, so a passing run's log holds the sizes too.
    with capsys.disabled():
        print("\n" + _measured(node, before, unsettled, clear, swept, after_sweep, hovers, resizes), flush=True)
    if node.closeup:
        save_node_closeup(page, "vega-long-titles", CHART_ID, test_name=node.closeup, sweep_toasts=True, still=True)

    first = (f"in the {node.slug} ({node.past}), the plot held still at {before['plot'][0]}x{before['plot'][1]} "
             f"(group {before['group'][0]}x{before['group'][1]}, mount {before['mount'][0]}x{before['mount'][1]})")
    assert _size(after_sweep) == _size(before), (
        f"{first}, and the pointer waved across it ({swept['sweep']} points, then {swept['marks']} of its "
        f"{swept['drawn']} points) left it at {after_sweep['plot'][0]}x{after_sweep['plot'][1]} "
        f"(group {after_sweep['group'][0]}x{after_sweep['group'][1]})"
    )
    changed = [h for h in hovers if _size(h) != _size(before)]
    assert not changed, (
        f"{first}, and it changed size under the pointer, after {len(changed)} of {HOVERS} hovers. After each hover: "
        + "; ".join(_brief(h) for h in hovers)
    )
    changed = [r for r in resizes if _size(r) != _size(before)]
    assert not changed, (
        f"{first}, and it changed size after {len(changed)} of {RESIZES} resizes: "
        + "; ".join(_brief(r, "resize") for r in resizes)
    )
    assert not unsettled, f"the scatter's plot never held still before the pointer came: {unsettled}"

    (width, height), (mount_w, mount_h) = before["plot"], before["mount"][:2]
    assert width >= mount_w / 2 and height >= mount_h / 2, (
        f"{first}: less than half its mount each way, so it shrank before the pointer came"
    )
    assert len(drawn) == len(CELLS), f"the scatter draws {len(drawn)} points, not one per cell ({len(CELLS)})"
    assert clear >= 4, f"the scatter draws fewer than four points clear enough to hover: {clear}"
    missed = [h for h in hovers if h.get("missed")]
    assert not missed, (
        f"{len(missed)} of {HOVERS} hovers did not reach their point: "
        + "; ".join(f"{h['hover']} ({h.get('target')}): {h['missed']}" for h in missed)
    )

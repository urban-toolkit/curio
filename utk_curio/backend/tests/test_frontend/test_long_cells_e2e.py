"""Playwright E2E: what a Data Pool's table shows of long values.

A Python node returns judgments as example 42's Map Editor keeps them: a
verdict, a sentence, a map tile's id, a time, a coordinate and a shape as WKT.
The Jest tests (``TabularPreviewTable.test.tsx``) say which words a cell gets;
only a browser lays them out:

- a sentence wraps in its cell, over at most three lines of 320 px, and its
  column reads from the left; a longer one ends with "…", and Curio's tooltip
  says it whole;
- the id, the time and the coordinate stay whole on one line, whatever their
  row's sentence takes;
- the shape stays one short line.

The same table is in a Simple View, a dashboard and the Data Catalog's
previews. One frame: the pool up close.

Run::

    CURIO_E2E_USE_EXISTING=1 pytest \\
        utk_curio/backend/tests/test_frontend/test_long_cells_e2e.py -v
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .utils import (
    connect_nodes,
    drag_builtin_to_canvas,
    hover_until_tooltip_says,
    node_locator,
    require_owner_view,
    run_node_and_wait,
    save_node_closeup,
    set_node_code,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PYTHON_TILE = "#tile-python-computation"
POOL_TILE = "#tile-data-pool"
POS_UP = (150, 150)
POS_DOWN = (760, 150)

#: A judgment that fits its cell, and one that does not.
FITS = "Lines zigzag across a paved courtyard between two buildings. From above I cannot tell where people walk."
LONGER = f"{FITS} The next tile shows the same yard from the other side."
TILES = ["19/134457/194863", "19/134488/194861", "19/134500/194847"]
TIMES = ["2025-08-09 12:00:00+00:00", "2025-08-09 12:04:31+00:00", "2025-08-09 12:09:07+00:00"]
LONGITUDES = [-87.65001234567892, -87.64987654321098, -87.64912345678901]
SHAPE = "POLYGON ((-87.6501 41.8843, -87.6498 41.8843, -87.6498 41.8846, -87.6501 41.8843))"

JUDGMENTS_CODE = (
    "import pandas as pd\n\n"
    "return pd.DataFrame({\n"
    "    'verdict': ['Unclear', 'Unclear', 'Mapping issue'],\n"
    f"    'observation': [{LONGER!r}, {FITS!r}, None],\n"
    f"    'tile_id': {TILES!r},\n"
    f"    'seen_at': {TIMES!r},\n"
    f"    'longitude': {LONGITUDES!r},\n"
    f"    'shape': [{SHAPE!r}] * 3,\n"
    "})\n"
)

#: Whether the pool's table holds the three judgments.
_THREE_ROWS_JS = r"""(nodeId) => {
    const table = document.querySelector(
        `.react-flow__node[data-id="${nodeId}"] table[aria-label="tabular preview"]`);
    return !!table && table.querySelectorAll("tbody tr").length === 3;
}"""

#: Each column of the pool's table by its name: how its header reads, and its
#: cells. A cell's `lines` are those its text is drawn on, at any zoom of the
#: canvas, `width` is its text's own width on the page, in the canvas's pixels,
#: and `fits` whether its cell holds it.
_COLUMNS_JS = r"""(nodeId) => {
    const table = document.querySelector(
        `.react-flow__node[data-id="${nodeId}"] table[aria-label="tabular preview"]`);
    const reads = (el) => getComputedStyle(el).textAlign;
    const cell = (td) => {
        const text = document.createTreeWalker(td, NodeFilter.SHOW_TEXT).nextNode();
        const range = document.createRange();
        range.selectNodeContents(text);
        const tops = Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => Math.round(r.top));
        return {
            text: td.textContent, tooltip: td.getAttribute("data-tooltip"), reads: reads(td),
            lines: new Set(tops).size, width: (td.firstElementChild || td).offsetWidth,
            fits: td.scrollWidth <= td.clientWidth,
        };
    };
    const rows = Array.from(table.querySelectorAll("tbody tr"));
    return Object.fromEntries(Array.from(table.querySelectorAll("thead th")).map((th, at) =>
        [th.textContent, { reads: reads(th), cells: rows.map((tr) => cell(tr.children[at])) }]));
}"""


def test_a_sentence_wraps_in_its_cell_and_ids_times_and_numbers_stay_whole_on_one_line(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Tile Judgments",
        username="long_cells",
        project_name="Tile judgments",
    )
    require_owner_view(page)

    python = drag_builtin_to_canvas(page, PYTHON_TILE, at=POS_UP)
    pool = drag_builtin_to_canvas(page, POOL_TILE, at=POS_DOWN)
    connect_nodes(page, python, pool)
    set_node_code(page, python, JUDGMENTS_CODE)
    run_node_and_wait(page, python)

    # The pool shows the server's preview of its input once that lands.
    page.wait_for_function(_THREE_ROWS_JS, arg=pool, timeout=30000)
    expect(node_locator(page, pool).get_by_text("Loading preview...")).to_have_count(0, timeout=30000)
    columns = page.evaluate(_COLUMNS_JS, pool)

    observation = columns["observation"]
    longer, fits, none = observation["cells"]
    assert (fits["text"], fits["tooltip"]) == (FITS, None), f"the sentence is not whole in its cell: {fits}"
    assert longer["text"].endswith("…") and LONGER.startswith(longer["text"][:-1]), (
        f"the longer text does not show its start: {longer}"
    )
    assert longer["tooltip"] == LONGER, f"the tooltip of the cut text is not the whole of it: {longer}"
    assert none["text"] == "null", none
    for cell in (fits, longer):
        assert 2 <= cell["lines"] <= 3 and cell["width"] <= 320, f"the text is not on two or three lines of 320 px: {cell}"
    assert [observation["reads"], *(cell["reads"] for cell in observation["cells"])] == ["left"] * 4, (
        f"the sentences' column does not read from the left: {observation}"
    )

    whole = {"verdict": ["Unclear", "Unclear", "Mapping issue"], "tile_id": TILES, "seen_at": TIMES,
             "longitude": [repr(x) for x in LONGITUDES]}
    for name, values in whole.items():
        cells = columns[name]["cells"]
        assert [(cell["text"], cell["tooltip"]) for cell in cells] == [(value, None) for value in values], (
            f"the column {name} does not show its values whole: {cells}"
        )
        assert columns[name]["reads"] == "right", f"the column {name} no longer reads from the right: {columns[name]}"
    for name in (*whole, "shape"):
        off = [cell for cell in columns[name]["cells"] if cell["lines"] != 1 or not cell["fits"]]
        assert not off, f"values of the column {name} are not on one line in their cells: {off}"
    assert [(cell["text"], cell["tooltip"]) for cell in columns["shape"]["cells"]] == [("POLYGON ((-87.6…", SHAPE)] * 3, (
        f"the shape is not one short line with its coordinates in the tooltip: {columns['shape']}"
    )

    save_node_closeup(page, "long-cells", pool, test_name="judgments", sweep_toasts=True, still=True)

    # In the first row, which the pool shows whole.
    cell = f'.react-flow__node[data-id="{pool}"] tbody tr:nth-child(1) td:nth-child(2)'
    tip = hover_until_tooltip_says(page, cell, "the judgment its cell cuts", [LONGER])
    assert tip["text"] == LONGER, tip

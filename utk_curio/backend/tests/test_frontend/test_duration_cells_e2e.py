"""Playwright E2E: a duration column reads in words in a Data Pool's table.

A Python node returns a trip table whose ``trip_time`` is dropoff minus
pickup: a pandas ``timedelta64[us]`` column, with a NaT for the trip that has
no dropoff. The column reaches the page as counts of microseconds, which its
schema names, and the Data Pool's table reads each in words, ``25 min 30 s``
and ``1 h 1 min``, with ``null`` for the NaT. Hovering a cell shows the count
it stores and its unit, ``1530000000 microseconds``, in the one Curio tooltip.
The int64 ``trip`` column stays numbers.

Two frames: the pool up close, and the tooltip with its cell.

Run::

    CURIO_E2E_USE_EXISTING=1 pytest \\
        utk_curio/backend/tests/test_frontend/test_duration_cells_e2e.py -v
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

from .utils import (
    CLOSEUP_MAX_DIFF_RATIO,
    CLOSEUP_PIXEL_THRESHOLD,
    connect_nodes,
    drag_builtin_to_canvas,
    end_routes,
    hover_until_tooltip_says,
    node_locator,
    require_owner_view,
    require_project_page,
    require_user_auth,
    run_node_and_wait,
    save_node_closeup,
    save_workflow_test_screenshot,
    set_node_code,
    stub_login_and_enter_workflow,
    tooltip_close_up,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

#: The stem of this module's frames.
STEM = "duration-cells"

PYTHON_TILE = "#tile-python-computation"
POOL_TILE = "#tile-data-pool"
POS_UP = (150, 150)
POS_DOWN = (760, 150)

#: The trip table: each trip's time is its dropoff minus its pickup, in
#: microseconds, and the third trip has no dropoff.
TRIPS_CODE = (
    "import pandas as pd\n\n"
    "pickup = pd.to_datetime(['2024-03-01 08:00:00', '2024-03-01 09:00:00', '2024-03-01 10:00:00']).as_unit('us')\n"
    "dropoff = pd.to_datetime(['2024-03-01 08:25:30', '2024-03-01 10:01:00', None]).as_unit('us')\n"
    "return pd.DataFrame({'trip': [1, 2, 3], 'trip_time': dropoff - pickup})\n"
)

#: The pool's table: its columns' names, and each row's cells as their text
#: and their tooltip. Null until the table is drawn.
_TABLE_JS = r"""(nodeId) => {
    const table = document.querySelector(
        `.react-flow__node[data-id="${nodeId}"] table[aria-label="tabular preview"]`);
    if (!table) return null;
    const heads = Array.from(table.querySelectorAll("thead th")).map((th) => th.textContent.trim());
    const rows = Array.from(table.querySelectorAll("tbody tr")).map((tr) =>
        Array.from(tr.children).map((td) => [td.textContent.trim(), td.getAttribute("data-tooltip")]));
    return { heads, rows };
}"""

#: Whether the pool's table holds the trip table's three rows.
_THREE_ROWS_JS = r"""(nodeId) => {
    const table = document.querySelector(
        `.react-flow__node[data-id="${nodeId}"] table[aria-label="tabular preview"]`);
    return !!table && table.querySelectorAll("tbody tr").length === 3;
}"""


def _column(table: dict, name: str) -> list:
    """The cells of the column *name*, each as ``[text, tooltip]``."""
    assert name in table["heads"], f"the pool's table has no column {name}: {table}"
    at = table["heads"].index(name)
    return [row[at] for row in table["rows"]]


def test_a_duration_column_reads_in_words_in_a_data_pool_and_a_cell_names_its_count_on_hover(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    require_project_page()
    require_user_auth()

    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Trip Times",
        username="duration_cells",
        project_name="Trip times",
    )
    require_owner_view(page)

    # The pool shows the server's preview of its input once that lands, and the
    # rows it holds, with their `interacted` flags, once it draws again
    # (DataPoolContent), so which of the two a frame catches turns on timing.
    # The preview is turned away here: the pool shows the rows it holds, and
    # the frames are the same on every run.
    page.route("**/get-preview?**", lambda route: route.abort())
    try:
        python = drag_builtin_to_canvas(page, PYTHON_TILE, at=POS_UP)
        pool = drag_builtin_to_canvas(page, POOL_TILE, at=POS_DOWN)
        connect_nodes(page, python, pool)
        set_node_code(page, python, TRIPS_CODE)
        run_node_and_wait(page, python)

        pool_el = node_locator(page, pool)
        page.wait_for_function(_THREE_ROWS_JS, arg=pool, timeout=30000)
        expect(pool_el.get_by_text("Loading preview...")).to_have_count(0, timeout=30000)

        table = page.evaluate(_TABLE_JS, pool)
        assert _column(table, "trip_time") == [
            ["25 min 30 s", "1530000000 microseconds"],
            ["1 h 1 min", "3660000000 microseconds"],
            ["null", None],
        ], f"the trip times do not read in words, each with its count on hover: {table}"
        assert _column(table, "trip") == [["1", None], ["2", None], ["3", None]], (
            f"the int64 column is not numbers: {table}"
        )

        save_node_closeup(page, STEM, pool, test_name="trip-times-in-words", sweep_toasts=True, still=True)

        cell = f'.react-flow__node[data-id="{pool}"] td[data-tooltip="1530000000 microseconds"]'
        tip = hover_until_tooltip_says(page, cell, "the trip time 25 min 30 s", ["1530000000 microseconds"])
        assert tip["text"] == "1530000000 microseconds", tip
        save_workflow_test_screenshot(
            page, STEM, test_name="trip-time-count-tooltip",
            fit_reactflow=False, keep_tooltip=True, clip_rect=tooltip_close_up(page, tip),
            pixel_threshold=CLOSEUP_PIXEL_THRESHOLD, max_diff_ratio=CLOSEUP_MAX_DIFF_RATIO, closeup=True,
        )
    finally:
        end_routes(page)

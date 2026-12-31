"""Playwright E2E: the preview of a result that holds a long table is small, and says how long it is.

Trips hands on a dict: a table of 200,000 rows under ``trips`` and three texts
under ``names``. Two nodes below it read the dict's preview:

- Export, by itself as its input comes, for its Part list, which offers both.
- Count, a Python node, once its Inputs are open: ``input_0`` has two columns,
  and its hover says 200,000 rows.

Each of their previews is under 1 MB. It held every row of the table before.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_preview_of_several_tables_e2e.py -v
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_dashboard_page_e2e import _enter
from .test_input_lines_e2e import _wait_for_counts
from .test_widget_tags_e2e import _open_tab
from .utils import (
    end_routes,
    frame_nodes,
    hover_until_tooltip_says,
    node_locator,
    open_strip_category,
    run_node_and_wait,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PYTHON, DATA_EXPORT = "curio.builtin/python-computation", "curio.builtin/data-export"
TRIPS, EXPORT, COUNT = "trips", "export", "count"
ROWS = 200_000
#: The most a preview may weigh, in bytes.
MOST = 1_000_000

CODE = {
    TRIPS: f"""import numpy as np
import pandas as pd

trip = np.arange({ROWS})
return {{"trips": pd.DataFrame({{"trip": trip, "fare": trip / 4}}), "names": ["Bronx", "Kings", "Queens"]}}
""",
    EXPORT: "return curio_export(input_0, [!! file_name !!], part=[!! part !!])\n",
    COUNT: 'return len(input_0["trips"])\n',
}


def _spec() -> dict:
    """Trips, and below it Export and Count."""
    widgets = [{"name": "file_name", "type": "text", "label": "File name", "default": ""},
               {"name": "part", "type": "text", "label": "Part", "default": ""}]
    nodes = [{
        "id": node_id, "type": DATA_EXPORT if node_id == EXPORT else PYTHON, "title": node_id.title(),
        "x": 0 if node_id == TRIPS else 760, "y": 520 if node_id == COUNT else 0,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "content": code,
        "metadata": {"keywords": [], **({"widgets": widgets} if node_id == EXPORT else {})},
    } for node_id, code in CODE.items()]
    edges = [{"id": f"reactflow__edge-{TRIPS}out-{below}in", "source": TRIPS, "target": below,
              "sourceHandle": "out", "targetHandle": "in"} for below in (EXPORT, COUNT)]
    return {"dataflow": {"name": "A long table in a dict", "task": "", "description": "", "packages": [],
                         "datasets": [], "nodes": nodes, "edges": edges}}


def test_the_nodes_below_a_dict_with_a_long_table_read_a_small_preview_and_say_how_long_it_is(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    _enter(page, app_frontend, current_server, prefix="several_tables", spec=_spec())
    weights: list[int] = []

    def weighed(route) -> None:
        answer = route.fetch()
        weights.append(len(answer.body()))
        route.fulfill(response=answer)

    page.route("**/get-preview?**", weighed)
    try:
        run_node_and_wait(page, TRIPS, node_type=PYTHON)

        # Export reads its input's parts by itself.
        part = node_locator(page, EXPORT).locator("[data-widget-controls]").get_by_label("Part", exact=True)
        expect(part.locator("option")).to_have_count(3, timeout=60000)
        assert [part.locator("option").nth(at).get_attribute("data-label") for at in (1, 2)] == ["trips", "names"]
        of_export = len(weights)
        assert of_export, "Export offers its input's parts and asked for no preview of it"

        # Count reads its input as its Inputs open, for its columns and its hover.
        frame_nodes(page, [COUNT])
        _open_tab(page, COUNT, "code")
        open_strip_category(page, COUNT, "inputs")
        assert _wait_for_counts(page, COUNT)[0][1] == "from Trips: 2 columns"
        hover_until_tooltip_says(
            page, f'.react-flow__node[data-id="{COUNT}"] [data-widget-strip] [data-input-tag="0"]',
            "Count's input_0 tag", [f"{ROWS:,} rows", "2 columns", "DataFrame"],
        )
        assert len(weights) > of_export, "Count says what its input holds and asked for no preview of it"
        assert max(weights) < MOST, f"the previews of a table of {ROWS:,} rows weighed {weights} bytes"
    finally:
        end_routes(page)

"""Playwright E2E: the View Analyst sees an Autark node's plot as the asker's tab draws it (view.picture).

Ana owns a dataflow whose loader feeds an Autark node that draws one plot,
"Heights plot", a bar per building, and the View Analyst is on her canvas.
Her tab draws the plot. She asks the View Analyst what it shows; on Curio's
scripted model, which calls tools natively and takes pictures, it calls
view.picture on the node, and her tab draws the plot from the SVG it shows
and sends that picture, once (``test_agent_map_picture_e2e.py`` has a map's
case). The model's next request holds it, as large as the plot's SVG, and
the call's result hands the chat the node's skills, ``autark-views`` among
them, as the chat had not reached the node before. Her chat's card shows the
same picture, which the server keeps for her: a drawn plot, its bars in the
colour her tab draws them, on white. The chat the server keeps holds the
picture's id, never its bytes.

An Autark node runs only on WebGPU, so this runs on a GPU runner
(``runner_split.py``).
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import (
    PictureRequests,
    Room,
    _node,
    askers_card,
    chat_holds_only_its_id,
    dataflow,
    kept_for_the_asker,
    look,
    pixels,
    send,
    the_picture_sent,
)
from .test_agent_view_select_e2e import AGENT, open_chat
from .utils import (
    api_json,
    captured_agent_prompts,
    node_locator,
    read_node_error_text,
    require_webgpu,
    run_all_and_wait,
    script_agent_replies,
    use_scripted_llm,
    wait_for_node_settled,
)

pytestmark = pytest.mark.accounts

OWNER, OWNER_NAME = "plot_picture_owner_e2e", "Plot Picture Owner"
PROJECT = "Agent plot picture"
LOADER, PLOT = "plot-picture-heights", "plot-picture-plot"
TITLE = "Heights plot"
#: The element the node's one plot draws in (autkViews ``viewElementId``).
PLOT_ELEMENT = f"#autk-grammar-plot-{PLOT}"
LABELS = ["A", "B", "C", "D", "E", "F"]
HEIGHTS = [30, 24, 18, 12, 9, 18]
LOADER_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    f'    {{"label": {json.dumps(LABELS)}, "height": {json.dumps(HEIGHTS)}}},\n'
    f"    geometry=[Point(-87.63 + i * 0.001, 41.88) for i in range({len(LABELS)})],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
#: A bar per building, as the other Autark plot tests draw one
#: (``test_autark_plot_follows_its_pane_e2e.py``).
PLOT_DOCUMENT = json.dumps({"plot": {
    "dataRef": "input_0", "mark": "bar", "axis": ["label", "height"], "title": "Heights",
}}, indent=2)
ASKED = "What does the plot show?"
REPLY = "Building A is the tallest, and F is as tall as C."
#: How much of the picture the bars must cover, at the least: they cover
#: about a third of the plot.
BARS_AT_LEAST = 0.05

# The plot as Ana's tab shows it: its SVG's size as a picture reads it
# (utils/viewPictures ``svgLength``), its bars, and the colour each bar is
# drawn in on white, from its fill and its opacities.
_PLOT_JS = r"""(selector) => {
    const svg = document.querySelector(selector + ' svg.autk-plot');
    if (!svg) return null;
    const side = (name, laid) => {
        const written = (svg.getAttribute(name) || '').trim();
        const pixels = /^\d+(\.\d+)?(px)?$/.test(written) ? parseFloat(written) : 0;
        return Math.round(pixels || laid);
    };
    const drawn = (mark) => {
        const style = getComputedStyle(mark);
        const rgb = (style.fill.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
        const alpha = Number(style.fillOpacity || 1) * Number(style.opacity || 1);
        return rgb.length === 3 ? rgb.map((c) => Math.round(c * alpha + 255 * (1 - alpha))) : null;
    };
    const bars = [...svg.querySelectorAll('.autkMark')];
    return {width: side('width', svg.clientWidth), height: side('height', svg.clientHeight),
            bars: bars.length, colours: bars.map(drawn)};
}"""
_PLOT_DRAWN_JS = """([selector, count]) => {
    const svg = document.querySelector(selector + ' svg.autk-plot');
    return !!svg && svg.querySelectorAll('.autkMark').length === count;
}"""


def _spec() -> dict:
    return dataflow(PROJECT, [
        _node(LOADER, "curio.builtin/data-loading", 0, LOADER_CODE),
        _node(PLOT, "curio.builtin/autk-grammar", 650, PLOT_DOCUMENT, title=TITLE),
    ], LOADER, PLOT)


class CanvasRoom(Room):
    """Ana's dataflow, with the View Analyst on its canvas."""

    def attach_the_view_analyst(self) -> None:
        """Ana adds the View Analyst to her dataflow and attaches it to the
        canvas; it answers on her scripted model."""
        token = self.tokens[self.owner]
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": AGENT})
        self.attachment_id = api_json(
            f"{base}/attachments", token, method="POST", payload={"coord": AGENT, "target": {"kind": "canvas"}},
        )["attachmentId"]


@pytest.fixture()
def room(app_frontend, current_server: str, browser):
    opened = CanvasRoom(app_frontend.base_url, current_server, browser, _spec())
    try:
        yield opened
    finally:
        opened.close()


def _the_plot(page) -> dict:
    """The plot, once Ana's tab drew a bar for each building."""
    try:
        page.wait_for_function(_PLOT_DRAWN_JS, arg=[PLOT_ELEMENT, len(LABELS)], timeout=60000, polling=100)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the node drew no plot of {len(LABELS)} bars: {page.evaluate(_PLOT_JS, PLOT_ELEMENT)}"
        ) from None
    return page.evaluate(_PLOT_JS, PLOT_ELEMENT)


def _the_result_holding_the_picture(room: Room) -> str:
    """What the call that took the picture answered the model, as the
    model's next request held it."""
    captured = captured_agent_prompts(room.backend, dataflow=room.project_id)
    held = [str(message.get("content") or "") for messages in captured for message in messages
            if isinstance(message, dict) and message.get("role") == "tool" and message.get("pictures")]
    assert len(held) == 1, f"{len(held)} results held a picture"
    return held[0]


def _near(pixel: tuple, colour: tuple, within: int = 12) -> bool:
    return all(abs(a - b) <= within for a, b in zip(pixel[:3], colour))


def test_the_view_analyst_sees_an_autark_plot_as_the_askers_tab_draws_it(room):
    owner = room.person(OWNER, OWNER_NAME, owns=True)
    room.attach_the_view_analyst()
    anas = PictureRequests(owner)

    # Ana's tab draws the plot.
    room.open(owner, "owner")
    require_webgpu(owner)
    run_all_and_wait(owner, timeout_ms=180000)
    status = wait_for_node_settled(owner, PLOT, node_type="autk-grammar", timeout_ms=120000)
    detail = read_node_error_text(node_locator(owner, PLOT)) if status == "error" else ""
    assert status == "done", f"the plot did not draw in Ana's tab: {detail}"
    plot = _the_plot(owner)
    bar_colours = {tuple(colour) for colour in plot["colours"] if colour}
    assert bar_colours, f"Ana's tab draws the plot's bars in no colour: {plot}"

    # Ana asks the View Analyst on her canvas, and the model looks at the node.
    script_agent_replies(room.backend, look(PLOT), REPLY, dataflow=room.project_id,
                         native_tools=True, pictures=True)
    panel = open_chat(owner)
    send(panel, ASKED)
    expect(panel.get_by_text(REPLY)).to_be_visible(timeout=90000)

    # The model's request after its call held the picture Ana's tab drew, as
    # large as the plot's SVG, sent once; the call's result handed the chat
    # the node's skills, which it did not hold.
    picture = the_picture_sent(room, anas.said)
    assert abs(plot["width"] - picture["width"]) <= 1 and abs(plot["height"] - picture["height"]) <= 1, (
        f"the picture is {picture['width']} x {picture['height']}, the plot's SVG {plot['width']} x {plot['height']}"
    )
    assert len(anas.answers()) == 1, f"Ana's tab answered {len(anas.answers())} times: {anas.seen}"
    result = _the_result_holding_the_picture(room)
    assert '<skill_content name="autark-views">' in result, f"the result handed no autark-views: {result[:400]}"
    assert '<skill_content name="vega-lite-views">' not in result, "the plot's result handed vega-lite-views"

    # Her chat shows that picture on its card, and the server keeps it for
    # her: a drawn plot, its bars in the colour her tab draws them, on a
    # light ground, with its axes and labels.
    picture_id = askers_card(panel, picture, TITLE)
    every = pixels(kept_for_the_asker(room, picture_id, picture, others=()))
    bars = sum(1 for pixel in every if any(_near(pixel, colour) for colour in bar_colours)) / max(1, len(every))
    light = sum(1 for pixel in every if min(pixel[:3]) >= 240) / max(1, len(every))
    dark = sum(1 for pixel in every if max(pixel[:3]) < 128)
    assert bars >= BARS_AT_LEAST and light > 0.3 and dark > 20, (
        f"the picture of the plot is {bars:.0%} its bars' colour {sorted(bar_colours)}, {light:.0%} light, "
        f"with {dark} dark pixels: no plot drawn"
    )
    chat_holds_only_its_id(room, picture_id, PLOT, TITLE, picture, OWNER_NAME)

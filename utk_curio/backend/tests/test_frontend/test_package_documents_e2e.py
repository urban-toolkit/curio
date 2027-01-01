"""Playwright E2E: a node that holds a document of its package's own grammar.

The test package ``test.garden-plans@1`` (``_support/garden_plans.py``) brings two
grammars. A Garden Plan node holds the plan of a garden, reads a table of how
long each bed is, and feeds a Vega-Lite chart; a Sowing Days node holds a
document of the other grammar.

1. In the editor, a person types a quote where a bed's crop goes, sees the
   crops with what each means, whole and on top of the node, and picks one. The
   Sowing Days node beside it suggests its own grammar's words, and the chart's
   editor is checked as JSON alone. A wrong crop is underlined in red, and its
   tooltip says which was meant, where the chips of an input and of a widget are
   not underlined. Run this node stops with the same words and no line of
   Python. With the crop mended it runs, and Run All draws the chart from its
   table. With Auto-run on, another season in the node's Widgets tab runs it
   again.
2. A visitor with no account opens its dashboard, picks another season on the
   node's tile, and the table below shows it.

What Monaco does with the rules can be seen in a browser alone; the rest of
each step has tests of its own (``test_runs/test_package_documents.py``,
``sandbox/tests/test_documents.py``, ``documentNode.test.tsx``).
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from playwright.sync_api import expect

from utk_curio.backend.tests._support import garden_plans

from .test_auto_run_e2e import _set_auto_run, _wait_for_output
from .test_dashboard_page_e2e import POOL, _a_cell_reads, _save, _serve_hosted, _Visitor
from .test_package_export_import import uninstall_packages  # noqa: F401 - a fixture of these tests
from .test_widget_tags_e2e import _open_tab
from .utils import (
    api_json,
    assert_vega_canvas_rendered,
    catalog_test_package,
    node_locator,
    open_strip_category,
    play_node,
    read_node_code,
    rest_pointer_on,
    run_all_and_wait,
    run_node_and_wait,
    set_node_code,
    stub_db_login,
    tooltip_saying,
    wait_for_node_settled,
    zoom_in_on,
)

pytestmark = pytest.mark.accounts

NAME = "A garden in its own words"
LENGTHS, GARDEN, CHART, SOWING = "garden-lengths", "garden-plan", "garden-chart", "garden-sowing"
LENGTHS_CODE = "import pandas as pd\n\nreturn pd.DataFrame({'name': ['north', 'south'], 'length': [6, 2.5]})\n"
DOCUMENT = """{
  "season": "[!! season !!]",
  "plots": "[!! input_0 !!]",
  "beds": [
    { "name": "north", "crop": "Maize", "rows": 3 },
    { "name": "south", "crop":  }
  ]
}"""
PICKED = DOCUMENT.replace('"crop":  }', '"crop": "Squash" }')
WRONG = DOCUMENT.replace('"crop":  }', '"crop": "Beens" }')
SEASON = {
    "name": "season", "type": "choice", "label": "Season", "default": "spring",
    "options": {"choices": ["spring", "summer", "fall"]},
}
SOWING_DOCUMENT = '{\n  "frostEnds": "2027-04-15",\n  "crops": []\n}'
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json", "mark": "bar",
    "encoding": {"x": {"field": "bed", "type": "nominal"}, "y": {"field": "plants", "type": "quantitative"}},
}, indent=2)
#: The crops and what each means, in the order of the rules, as the editor lists them.
CROPS = [
    ('"Beans"', "climb on maize, and feed the soil"),
    ('"Maize"', "tall, in the middle of a bed"),
    ('"Squash"', "shade the ground"),
    ('"Onions"', "keep the flies away, but not beside beans"),
]
MEANT = "'Beens' is not one of its choices. Did you mean Beans? It takes Beans, Maize, Squash, Onions"

#: A node's editor, as the scripts below find it.
_EDITOR_JS = """
  const node = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
  const editor = ((window.monaco && window.monaco.editor.getEditors()) || []).find((one) => node && node.contains(one.getDomNode()));
"""
#: The caret right after the first *after* in the editor, which has the focus
#: then, two frames later: what opens at the caret opens where the editor last
#: drew it.
_CARET_JS = """async ({ nodeId, after }) => {""" + _EDITOR_JS + """
  const model = editor && editor.getModel();
  const at = model ? model.getValue().indexOf(after) : -1;
  if (at < 0) return false;
  editor.setPosition(model.getPositionAt(at + after.length));
  editor.revealPositionInCenter(editor.getPosition());
  editor.focus();
  await new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)));
  return editor.hasTextFocus();
}"""
#: The suggestions on screen, from the top: each one's word, what stands beside
#: it, the first font that is in, the line under the word and where the word
#: begins, and whether the row is there to be seen, under nothing and cut by
#: nothing, with the whole of both.
_SUGGESTED_JS = """(nodeId) => {""" + _EDITOR_JS + """
  const list = editor && editor.getDomNode().querySelector(".suggest-widget.visible");
  if (!list) return [];
  return [...list.querySelectorAll(".monaco-list-row")]
    .map((row) => ({ row, box: row.getBoundingClientRect() }))
    .sort((a, b) => a.box.top - b.box.top)
    .map(({ row, box }) => {
      const [word, means] = [row.querySelector(".label-name"), row.querySelector(".details-label")];
      const ends = [box.left + 4, box.right - 12].map((x) => document.elementFromPoint(x, box.top + box.height / 2));
      const whole = [word.closest(".left"), means].every((part) => part.scrollWidth <= part.clientWidth);
      return {
        word: word.textContent.trim(), means: means.textContent.trim(), seen: whole && ends.every((el) => el && row.contains(el)),
        font: getComputedStyle(means).fontFamily.split(",")[0].replace(/["']/g, ""), line: getComputedStyle(word).textDecorationLine,
        left: word.getBoundingClientRect().left,
      };
    });
}"""
#: What the editor marks: each mark's message, the text under it, and its severity (8 is an error).
_MARKED_JS = """(nodeId) => {""" + _EDITOR_JS + """
  if (!editor) return null;
  const model = editor.getModel();
  return window.monaco.editor.getModelMarkers({ resource: model.uri }).map((mark) => ({
    message: mark.message, severity: mark.severity, text: model.getValueInRange(mark),
  }));
}"""
#: Whether the editor marks anything.
_CHECKED_JS = """(nodeId) => {""" + _EDITOR_JS + """
  return Boolean(editor) && window.monaco.editor.getModelMarkers({ resource: editor.getModel().uri }).length > 0;
}"""
#: The box on screen of *text* in the editor.
_TEXT_BOX_JS = """({ nodeId, text }) => {""" + _EDITOR_JS + """
  const model = editor.getModel();
  const at = model.getValue().indexOf(text);
  const start = model.getPositionAt(at), end = model.getPositionAt(at + text.length);
  const dom = editor.getDomNode(), box = dom.getBoundingClientRect(), scale = box.width / dom.offsetWidth;
  const [from, to] = [editor.getScrolledVisiblePosition(start), editor.getScrolledVisiblePosition(end)];
  const [left, right] = [from, to].map((place) => box.left + place.left * scale);
  const top = box.top + from.top * scale, bottom = top + from.height * scale;
  return { left, top, right, bottom, width: right - left, height: bottom - top };
}"""


def _edge(source: str, target: str) -> dict:
    return {"id": f"reactflow__edge-{source}out-{target}in", "source": source, "sourceHandle": "out",
            "target": target, "targetHandle": "in"}


def _node(node_id: str, node_type: str, x: int, y: int, content: str, title: str, **fields) -> dict:
    return {"id": node_id, "type": node_type, "x": x, "y": y, "title": title, "content": content, "in": "DEFAULT",
            "out": "DEFAULT", "goal": "", "metadata": {"keywords": [], "widgets": fields.pop("widgets", [])}, **fields}


def _spec(document: str, *below, **garden) -> dict:
    """The table of lengths, and the garden that reads it, holding *document*,
    with the nodes *below* it."""
    return {"dataflow": {
        "name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            _node(LENGTHS, "curio.builtin/python-computation", 0, 0, LENGTHS_CODE, "Lengths"),
            _node(GARDEN, garden_plans.PLAN, 700, 0, document, "Garden", widgets=[SEASON], **garden), *below,
        ],
        "edges": [_edge(LENGTHS, GARDEN), _edge(GARDEN, below[0]["id"])],
    }}


@pytest.fixture()
def garden(app_frontend, current_server: str, page, uninstall_packages):  # noqa: F811 - a fixture's name
    """Opens a dataflow in *page* as Ana's, with the package on it: its id and her token."""
    base, backend = app_frontend.base_url, current_server
    page.emulate_media(reduced_motion="reduce")

    def open_dataflow(spec: dict) -> tuple[str, str]:
        username = f"garden_{uuid.uuid4().hex[:8]}"
        token = stub_db_login(page, frontend_url=base, backend_url=backend, username=username, name="Ana")["token"]
        project = api_json(f"{backend}/api/testing/stub-project", token, method="POST",
                           payload={"username": username, "name": NAME, "spec": spec})["id"]
        uninstall_packages(token, garden_plans.GARDEN_PLANS, project)
        api_json(f"{backend}/api/packages/projects/{project}/install", token, method="POST",
                 payload={"dirName": garden_plans.GARDEN_PLANS})
        page.goto(f"{base}/dataflow/{project}", timeout=120000)
        for node in spec["dataflow"]["nodes"]:
            node_locator(page, node["id"]).wait_for(timeout=45000)
        page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
        return project, token

    with catalog_test_package(backend, garden_plans.GARDEN_PLANS):
        yield open_dataflow


#: How a typed character reaches Monaco, and whether its line's tokens are at hand.
_PROBE_JS = """({ nodeId, line }) => {""" + _EDITOR_JS + """
  const model = editor.getModel(), view = editor._modelData && editor._modelData.view;
  const tokens = model.tokenization, controller = view && view._viewController;
  window.__typed = window.__typed || [];
  if (controller && !controller.__probed) {
    controller.__probed = true;
    for (const name of ["type", "compositionType", "compositionStart", "compositionEnd"]) {
      const own = controller[name].bind(controller);
      controller[name] = (...a) => {
        const at = editor.getPosition();
        window.__typed.push({ name, a, at: [at.lineNumber, at.column], cheap: tokens.isCheapToTokenize(at.lineNumber), line: model.getLineContent(at.lineNumber) });
        own(...a);
        window.__typed.push({ after: model.getLineContent(at.lineNumber) });
      };
    }
  }
  return {
    language: model.getLanguageId(), found: Boolean(controller), cheap: tokens.isCheapToTokenize(line), accurate: tokens.hasAccurateTokensForLine(line),
    cheapLines: model.getLinesContent().map((_, index) => tokens.isCheapToTokenize(index + 1)), idle: typeof window.requestIdleCallback,
  };
}"""


_MOVING_JS = """async () => {
  let frames = 0, stop = false;
  const count = () => { frames += 1; if (!stop) requestAnimationFrame(count); };
  const began = performance.now();
  await new Promise((done) => setTimeout(done, 1000));
  requestAnimationFrame(count);
  await new Promise((done) => setTimeout(done, 2000));
  stop = true;
  return {
    framesIn2s: frames, tookMs: performance.now() - began,
    animations: document.getAnimations({ subtree: true }).slice(0, 20).map((one) => [one.animationName || one.transitionProperty || one.id, one.playState,
      String((one.effect && one.effect.target && one.effect.target.className && (one.effect.target.className.baseVal ?? one.effect.target.className)) || "").slice(0, 80)]),
  };
}"""


def _kept(name: str, value) -> None:
    import os

    folder = os.path.join(os.environ.get("CURIO_E2E_FAILURE_DIR", "ci-report/failures"), "pictures")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{name}.json"), "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=1)


def _type_at(page, node_id: str, after: str, keys: str) -> None:
    """Type *keys* right after the first *after* in the node's editor, zoomed in on the node."""
    zoom_in_on(page, node_id)
    page.wait_for_function(_CARET_JS, arg={"nodeId": node_id, "after": after}, timeout=30000)
    page.keyboard.type(keys)


def _suggested(page, node_id: str, words: list[str]) -> list[dict]:
    """The node's suggestions, once they are the *words*, each there to be seen."""
    states = [[]]
    for _ in range(100):
        shown = page.evaluate(_SUGGESTED_JS, node_id)
        if [row["word"] for row in shown] == words and all(row["seen"] for row in shown):
            return shown
        if shown != states[-1]:
            states.append(shown)
        page.wait_for_timeout(200)
    raise AssertionError(f"{node_id} does not suggest {words}. What it suggested, one after the other: {states}. "
                         f"Its editor holds {read_node_code(page, node_id)!r}")


def _wait_until_checked(page, node_id: str) -> None:
    """Wait until Monaco marks a mistake in the node's editor. It loads its JSON
    part once an editor holds some, and suggests and marks nothing before."""
    page.wait_for_function(_CHECKED_JS, arg=node_id, timeout=60000)


def _marked(page, node_id: str, *texts: str) -> list[dict]:
    """What the node's editor marks, once that is the *texts* alone. Monaco
    marks a text half a second after it changed, so what it marks counts once
    it holds for two seconds."""
    marks, held = None, 0
    for _ in range(100):
        marks = page.evaluate(_MARKED_JS, node_id)
        held = held + 1 if marks is not None and [mark["text"] for mark in marks] == list(texts) else 0
        if held == 10:
            return marks
        page.wait_for_timeout(200)
    raise AssertionError(f"{node_id}'s editor marks {marks}, not {list(texts)}")


def _picture(page, name: str, node_id: str, right: int = 0, below: int = 0) -> None:
    """A picture of a node and what is around it, drawn three times larger."""
    import base64
    import os

    folder = os.path.join(os.environ.get("CURIO_E2E_FAILURE_DIR", "ci-report/failures"), "pictures")
    os.makedirs(folder, exist_ok=True)
    box = node_locator(page, node_id).bounding_box()
    clip = {"x": box["x"] - 12, "y": box["y"] - 12, "width": box["width"] + 24 + right, "height": box["height"] + 24 + below, "scale": 2}
    shot = page.context.new_cdp_session(page).send("Page.captureScreenshot", {"format": "png", "clip": clip})
    with open(os.path.join(folder, f"{name}.png"), "wb") as handle:
        handle.write(base64.b64decode(shot["data"]))


def _output(page, node_id: str):
    return node_locator(page, node_id).locator("[data-curio-node-output]").first


def test_a_person_writes_a_document_that_its_editor_knows(garden, page):
    garden(_spec(
        DOCUMENT,
        _node(CHART, "curio.builtin/vis-vega", 1400, 0, CHART_SPEC, "Plants"),
        _node(SOWING, garden_plans.SOWING, 700, 700, SOWING_DOCUMENT, "Sowing"),
    ))

    # The strip above the document names the function that takes it.
    functions = open_strip_category(page, GARDEN, "functions")
    expect(functions.locator("[data-function-tag]")).to_have_text(["plan"])

    # A quote typed where the crop goes: the crops, each with what it means.
    _wait_until_checked(page, GARDEN)
    _kept("quote-before", {node: page.evaluate(_PROBE_JS, {"nodeId": node, "line": line}) for node, line in ((GARDEN, 6), (CHART, 6), (LENGTHS, 1))})
    _type_at(page, GARDEN, '"south", "crop": ', '"')
    _kept("quote-typed", page.evaluate("window.__typed"))
    shown = _suggested(page, GARDEN, [word for word, _means in CROPS])
    assert [(row["word"], row["means"]) for row in shown] == CROPS
    _picture(page, "1-suggestions", GARDEN, right=300, below=60)
    assert {(row["font"], row["line"]) for row in shown} == {("Rubik", "none")}
    # Each below the quote it begins with, within the width of five letters.
    before = '"south", "crop": "'
    typed = page.evaluate(_TEXT_BOX_JS, {"nodeId": GARDEN, "text": before})
    assert all(abs(row["left"] - typed["right"]) < 5 * typed["width"] / len(before) for row in shown), (
        [row["left"] for row in shown], typed)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert read_node_code(page, GARDEN) == PICKED
    # Neither the chip of an input nor a widget's is a mistake.
    _marked(page, GARDEN)

    # Each node has the words of its own grammar, and a chart's editor none.
    page.evaluate("() => new Promise((done) => { window.__idle = null; const since = performance.now(); requestIdleCallback((left) => { window.__idle = [performance.now() - since, left.timeRemaining()]; }); setTimeout(done, 3000); })")
    _kept("quote-before-the-second", {"idle": page.evaluate("window.__idle"), "moving": page.evaluate(_MOVING_JS), **{node: page.evaluate(_PROBE_JS, {"nodeId": node, "line": line}) for node, line in ((SOWING, 3), (CHART, 6), (LENGTHS, 1))}})
    _type_at(page, SOWING, '"crops": [', '"')
    _kept("quote-typed-in-the-second", page.evaluate("window.__typed"))
    _suggested(page, SOWING, ['"Carrots"', '"Peas"', '"Radishes"'])
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert '"Carrots"' in read_node_code(page, SOWING)
    _marked(page, SOWING)
    _marked(page, CHART)

    # A wrong crop: one red line, and a tooltip that says which was meant.
    set_node_code(page, GARDEN, WRONG)
    [mark] = _marked(page, GARDEN, '"Beens"')
    assert (mark["message"], mark["severity"]) == (MEANT, 8)
    expect(node_locator(page, GARDEN).locator(".squiggly-error")).to_have_count(1)
    box = page.evaluate(_TEXT_BOX_JS, {"nodeId": GARDEN, "text": "Beens"})
    rest_pointer_on(page, box, "the wrong crop")
    tooltip_saying(page, "the wrong crop", [MEANT])
    _picture(page, "2-a-wrong-word", GARDEN, right=300, below=60)

    # Run this node stops with the same words, and no line of Python.
    play_node(page, GARDEN)
    assert wait_for_node_settled(page, GARDEN) == "error"
    expect(_output(page, GARDEN)).to_contain_text(f"beds[1].crop: {MEANT}", timeout=30000)
    _picture(page, "3-the-run-says-the-same", GARDEN)
    for word in ("Traceback", "checked", "import"):
        expect(_output(page, GARDEN)).not_to_contain_text(word)

    # Mended, it runs, and its table draws the chart.
    set_node_code(page, GARDEN, WRONG.replace("Beens", "Beans"))
    _marked(page, GARDEN)
    assert "2 beds planned for spring: north, south." in run_node_and_wait(page, GARDEN)
    run_all_and_wait(page, timeout_ms=180000)
    assert_vega_canvas_rendered(page, CHART, timeout=60000)

    # Another season in its Widgets tab runs it again by itself.
    _set_auto_run(page, True)
    _open_tab(page, GARDEN, "widgets")
    node_locator(page, GARDEN).get_by_role("combobox", name="Season", exact=True).select_option("fall")
    _wait_for_output(page, GARDEN, "2 beds planned for fall: north, south.", "another season")


def test_a_visitor_picks_another_season_on_the_dashboard(garden, app_frontend, current_server, page, browser, monkeypatch):
    project, _token = garden(_spec(
        PICKED, {**_node(POOL, "curio.builtin/data-pool", 1400, 0, "", "Beds"), "dashboardPinned": True},
        dashboardPinned=True,
    ))
    run_all_and_wait(page, timeout_ms=180000)
    _a_cell_reads(page, "spring")
    _save(page)
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    hosted = _serve_hosted(app_frontend, current_server, monkeypatch)

    visitor = _Visitor(browser, current_server)
    try:
        visitor.opens(hosted, project)
        visitor.waits_for("the saved table", lambda: _a_cell_reads(visitor.page, "spring"))
        tile = node_locator(visitor.page, GARDEN)
        season = tile.get_by_role("combobox", name="Season", exact=True)
        visitor.waits_for("the node's Season on its tile", lambda: expect(season).to_be_enabled(timeout=10000))
        expect(tile.locator(".monaco-editor")).to_have_count(0)
        _picture(visitor.page, "4-the-tile-on-the-dashboard", GARDEN, right=400)
        season.select_option("fall")
        visitor.waits_for("the table of the fall", lambda: _a_cell_reads(visitor.page, "fall"))
        visitor.waits_for_runs(1)
    finally:
        visitor.close()

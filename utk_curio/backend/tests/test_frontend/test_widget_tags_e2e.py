"""Playwright E2E: a widget added as a tag drives the code it is dragged into (#662).

A node's widgets are declared in its Widgets tab. Each shows as a tag, which is
dragged into the code as a ``[!! name !!]`` reference; a run replaces the
reference with the widget's value. This drives the whole path in a browser:

1. Add a number widget in the panel, open Widgets in the header above the code
   editor, and drag its tag to the end of the first line. The reference lands
   where it is dropped, not at the cursor, and is drawn as a chip.
2. Run the node below it: the value reaches the sandbox.
3. Change the value and run the node below again. The widget's node runs again
   too, although its code text did not change: a changed value makes it stale.
4. Save and reopen: the widget, its value and the reference are all back.

Before, a widget was a ``[!! name$TYPE$default !!]`` marker typed into the
code, a new value did not re-run an ancestor, and a save kept no value at all.

A second test declares the controls SCOUT's widgets need and Curio lacked (a
slider with bounds and units, a checkbox group, a choice shown as radio
buttons, a date and time, and a location), sets each one in the panel, and
checks the values reach Python and come back after a reopen. The location is
typed: its place search asks Nominatim, which CI does not reach. Its
close-ups of the Widgets tab, the form and the code are baselines to review.

A third test checks a reference in the code is one chip: the brackets kept
in the text take no room, the name sits in one rounded box, one arrow key
steps over it, and one Backspace removes the whole reference. What is typed or
clicked in before a chip stays before it, with the caret right after it. A
reference typed whole by hand is the one that was typed.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_widget_tags_e2e.py -v
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from .utils import (
    api_json,
    connect_nodes,
    drag_builtin_to_canvas,
    node_execution_timeout_ms,
    node_locator,
    open_strip_category,
    play_node,
    read_node_code,
    read_node_output_text,
    require_owner_view,
    run_node_and_wait,
    save_dataflow,
    save_node_closeup,
    set_node_code,
    stub_login_and_enter_workflow,
    zoom_in_on,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

TILE = "#tile-python-computation"
NODE_TYPE = "curio.builtin/python-computation"

SOURCE_CODE = "factor = \nreturn factor * 10\n"
SOURCE_WITH_REFERENCE = "factor = [!! factor !!]\nreturn factor * 10\n"
READER_CODE = "print(f'<<{input_0}>>')\nreturn input_0\n"

# Where a drop lands just past the text of the editor's first line, from
# Monaco's own layout of that line (scaled to the editor's box on screen, so a
# zoomed canvas does not move it), and what the page shows at that point. Right
# after a tab switch the editor can still be laid out at no size, so the test
# polls this until the point is over the editor.
_LINE_END_POINT_JS = r"""(nodeId) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const editorEl = nodeEl && nodeEl.querySelector(".monaco-editor");
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl && editorEl.contains(e.getDomNode()));
    if (!editor) return { over: false, why: "no monaco instance owns this node's editor" };
    const dom = editor.getDomNode();
    const box = dom.getBoundingClientRect();
    if (!box.width || !box.height || !dom.offsetWidth) {
        return { over: false, why: `the editor is ${box.width}x${box.height} on screen` };
    }
    const line = editor.getScrolledVisiblePosition({
        lineNumber: 1, column: editor.getModel().getLineMaxColumn(1),
    });
    if (!line) return { over: false, why: "line 1 is not laid out" };
    const scale = box.width / dom.offsetWidth;
    const x = box.left + (line.left + 12) * scale;
    const y = box.top + (line.top + line.height / 2) * scale;
    const hit = document.elementFromPoint(x, y);
    return {
        over: !!hit && dom.contains(hit),
        x, y,
        why: `(${Math.round(x)}, ${Math.round(y)}) shows ${hit ? hit.tagName + "." + hit.className : "nothing"}; `
            + `editor box ${Math.round(box.left)},${Math.round(box.top)} ${Math.round(box.width)}x${Math.round(box.height)}`,
    };
}"""

# Drags the tag in the strip above a node's code editor and drops it at (x, y).
# The cursor is parked on line 2 first, so a reference that lands on line 1 was
# placed by the drop point. Synthetic events, like drag_to_canvas: the tag's own
# onDragStart fills the DataTransfer, and the editor's drop handler reads it.
_DRAG_TAG_TO_POINT_JS = r"""({ nodeId, name, x, y }) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    if (!nodeEl) return "node is not on the canvas";
    const tag = nodeEl.querySelector(`[data-widget-strip] [data-widget-tag="${name}"]`);
    if (!tag) return "no tag in the strip above the code";
    const editorEl = nodeEl.querySelector(".monaco-editor");
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl && editorEl.contains(e.getDomNode()));
    if (!editor) return "no monaco instance owns this node's editor";
    editor.setPosition({ lineNumber: 2, column: 1 });
    const target = document.elementFromPoint(x, y);
    if (!target || !editor.getDomNode().contains(target)) return "the drop point left the editor";

    const dt = new DataTransfer();
    const init = { bubbles: true, cancelable: true, composed: true, dataTransfer: dt };
    tag.dispatchEvent(new DragEvent("dragstart", init));
    if (!dt.types.includes("application/x-curio-widget")) return "the tag put nothing on the drag";
    const at = { ...init, clientX: x, clientY: y };
    target.dispatchEvent(new DragEvent("dragenter", at));
    target.dispatchEvent(new DragEvent("dragover", at));
    target.dispatchEvent(new DragEvent("drop", at));
    tag.dispatchEvent(new DragEvent("dragend", init));
    return "ok";
}"""


def _drag_tag_to_line_end(page, node_id: str, name: str, *, timeout: float = 15000) -> None:
    open_strip_category(page, node_id, "widgets")
    deadline = time.time() + timeout / 1000
    point = page.evaluate(_LINE_END_POINT_JS, node_id)
    while not point["over"] and time.time() < deadline:
        page.wait_for_timeout(250)
        point = page.evaluate(_LINE_END_POINT_JS, node_id)
    assert point["over"], f"no point past line 1 lies over the code editor: {point['why']}"
    result = page.evaluate(
        _DRAG_TAG_TO_POINT_JS, {"nodeId": node_id, "name": name, "x": point["x"], "y": point["y"]}
    )
    assert result == "ok", f"could not drag the tag into the code: {result}"


def _open_tab(page, node_id: str, key: str) -> None:
    zoom_in_on(page, node_id)
    tab = node_locator(page, node_id).locator(f'.nav-link[data-rr-ui-event-key="{key}"]').first
    tab.wait_for(state="visible", timeout=15000)
    if "active" not in (tab.get_attribute("class") or ""):
        tab.dispatch_event("click")
    page.wait_for_function(
        """([nodeId, key]) => {
            const el = document.querySelector(
                `.react-flow__node[data-id="${nodeId}"] .nav-link[data-rr-ui-event-key="${key}"]`);
            return !!el && el.classList.contains("active");
        }""",
        arg=[node_id, key],
        timeout=10000,
    )


def _panel(page, node_id: str):
    return node_locator(page, node_id).locator("[data-widgets-panel]").first


def _add_number_widget(page, node_id: str, *, name: str, label: str, default: int) -> None:
    _open_tab(page, node_id, "widgets")
    panel = _panel(page, node_id)
    panel.get_by_role("button", name="Add widget").click()
    panel.get_by_label("Widget name").fill(name)
    panel.get_by_label("Widget type").select_option("number")
    panel.get_by_label("Widget label").fill(label)
    panel.get_by_label("Widget default").fill(str(default))
    panel.get_by_role("button", name="Add widget").click()
    panel.locator(f'[data-widget-row="{name}"]').wait_for(state="visible", timeout=10000)


def _set_number(page, node_id: str, label: str, value: int) -> None:
    _open_tab(page, node_id, "widgets")
    _panel(page, node_id).get_by_label(label, exact=True).fill(str(value))


def _wait_for_code_containing(page, node_id: str, text: str, *, timeout: float = 10000) -> None:
    page.wait_for_function(
        """([nodeId, text]) => {
            const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"] .monaco-editor`);
            const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
            const ed = editors.find((e) => el && el.contains(e.getDomNode()));
            return !!ed && ed.getValue().includes(text);
        }""",
        arg=[node_id, text],
        timeout=timeout,
    )


def _wait_for_output(page, node_id: str, needle: str, what: str) -> None:
    try:
        page.wait_for_function(
            """([nodeId, needle]) => {
                const box = document.querySelector(
                    `.react-flow__node[data-id="${nodeId}"] [data-curio-node-output]`);
                return !!box && (box.textContent || "").includes(needle);
            }""",
            arg=[node_id, needle],
            timeout=node_execution_timeout_ms(NODE_TYPE),
        )
    except Exception:
        raise AssertionError(
            f"{what}: the node below never printed {needle!r}; its output reads "
            f"{read_node_output_text(page, node_id)!r}"
        ) from None


def test_a_widget_tag_drives_the_code_and_survives_a_reopen(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Widget Tags",
        username="widget_tags_e2e",
        project_name="Widget tags",
    )
    require_owner_view(page)
    project_id = session["project"]["id"]

    source = drag_builtin_to_canvas(page, TILE, at=(150, 150))
    reader = drag_builtin_to_canvas(page, TILE, at=(760, 150))
    connect_nodes(page, source, reader)
    set_node_code(page, source, SOURCE_CODE)
    set_node_code(page, reader, READER_CODE)

    # 1. The widget is added in the panel, and its tag dragged into the code.
    _add_number_widget(page, source, name="factor", label="Factor", default=2)
    _open_tab(page, source, "code")
    open_strip_category(page, source, "widgets")
    strip_tag = node_locator(page, source).locator('[data-widget-strip] [data-widget-tag="factor"]')
    strip_tag.wait_for(state="visible", timeout=10000)
    _drag_tag_to_line_end(page, source, "factor")
    _wait_for_code_containing(page, source, "[!! factor !!]")
    assert read_node_code(page, source) == SOURCE_WITH_REFERENCE, (
        "the dropped tag did not land where it was dropped (the end of line 1): "
        f"{read_node_code(page, source)!r}"
    )
    chip = node_locator(page, source).locator(".monaco-editor .curio-widget-ref")
    chip.first.wait_for(state="attached", timeout=10000)
    assert node_locator(page, source).locator(".monaco-editor .curio-widget-ref-problem").count() == 0

    # 2. A run uses the widget's value.
    run_node_and_wait(page, reader, node_type=NODE_TYPE)
    _wait_for_output(page, reader, "<<20>>", "With the widget at 2")

    # 3. A new value makes the widget's node stale: running the node below
    # runs it again, so the new value reaches the node below.
    _set_number(page, source, "Factor", 5)
    play_node(page, reader)
    _wait_for_output(page, reader, "<<50>>", "After setting the widget to 5")

    # 4. The widget, its value and the reference are saved...
    save_dataflow(page)
    saved = api_json(f"{current_server}/api/projects/{project_id}", session["token"])["spec"]
    by_id = {n["id"]: n for n in saved["dataflow"]["nodes"]}
    assert by_id[source]["metadata"].get("widgets") == [
        {"name": "factor", "type": "number", "label": "Factor", "default": 2, "value": 5}
    ], by_id[source]["metadata"]
    assert "[!! factor !!]" in by_id[source]["content"]
    assert "widgets" not in by_id[reader].get("metadata", {})

    # ...and back after a reopen. Left and reopened rather than reloaded in
    # place, so nothing survives in component state.
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
    node_locator(page, source).wait_for(state="visible", timeout=45000)
    _wait_for_code_containing(page, source, "[!! factor !!]", timeout=45000)
    _open_tab(page, source, "widgets")
    control = _panel(page, source).get_by_label("Factor", exact=True)
    control.wait_for(state="visible", timeout=15000)
    assert control.input_value() == "5", (
        f"the reopened widget reads {control.input_value()!r}, not the 5 that was saved"
    )


#: The close-ups' baselines are ``screenshot_widget-controls_<name>.png``.
CLOSEUP_STEM = "widget-controls"

CONTROLS_CODE = (
    "rain = [!! rain !!]\n"
    "classes = [!! classes !!]\n"
    "season = [!! season !!]\n"
    "when = [!! when !!]\n"
    "origin = [!! origin !!]\n"
    "return f\"{rain}|{'+'.join(classes)}|{season}|{when}|{origin['lat']},{origin['lon']}\"\n"
)


def _add_widget(page, node_id: str, *, name: str, kind: str, label: str, fill=None, before_add=None) -> None:
    """Declare a widget in the panel's form; *fill* sets its options and
    default, and *before_add* sees the filled form before it is saved."""
    _open_tab(page, node_id, "widgets")
    panel = _panel(page, node_id)
    panel.get_by_role("button", name="Add widget").click()
    form = panel.locator("[data-widget-form]")
    form.get_by_label("Widget name").fill(name)
    form.get_by_label("Widget type").select_option(kind)
    form.get_by_label("Widget label").fill(label)
    if fill is not None:
        fill(form)
    if before_add is not None:
        before_add(form)
    form.get_by_role("button", name="Add widget").click()
    panel.locator(f'[data-widget-row="{name}"]').wait_for(state="visible", timeout=10000)


def _slider_options(form) -> None:
    # The type starts a slider at 0 to 100; its default stays at 0.
    form.get_by_label("Widget maximum").fill("50")
    form.get_by_label("Widget step").fill("0.5")
    form.get_by_label("Widget units").fill("mm")


def _classes_options(form) -> None:
    form.get_by_label("Widget choices").fill("water, forest, grass")
    form.get_by_role("group", name="Widget default").get_by_label("forest").check()


def _season_options(form) -> None:
    form.get_by_label("Widget choices").fill("summer, winter")
    form.get_by_label("Widget display").select_option("radio")


def _when_default(form) -> None:
    form.get_by_label("Widget default", exact=True).fill("2026-06-21T12:00")


def _origin_default(form) -> None:
    form.get_by_label("Widget default latitude").fill("41.8781")
    form.get_by_label("Widget default longitude").fill("-87.6298")


def test_scout_controls_reach_python_and_survive_a_reopen(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Widget Controls",
        username="widget_controls_e2e",
        project_name="Widget controls",
    )
    require_owner_view(page)
    project_id = session["project"]["id"]

    source = drag_builtin_to_canvas(page, TILE, at=(150, 150))
    reader = drag_builtin_to_canvas(page, TILE, at=(760, 150))
    connect_nodes(page, source, reader)
    set_node_code(page, reader, READER_CODE)

    # 1. Each control is declared in the panel's form, with its options.
    def form_closeup(form) -> None:
        # Its buttons in view, and no field holding the focus ring.
        _panel(page, source).evaluate(
            "el => { document.activeElement && document.activeElement.blur(); el.scrollTop = el.scrollHeight; }"
        )
        save_node_closeup(page, CLOSEUP_STEM, source, test_name="add_widget_form")

    _add_widget(
        page, source, name="rain", kind="slider", label="Rain", fill=_slider_options, before_add=form_closeup,
    )
    _add_widget(page, source, name="classes", kind="checkbox-group", label="Classes", fill=_classes_options)
    _add_widget(page, source, name="season", kind="choice", label="Season", fill=_season_options)
    _add_widget(page, source, name="when", kind="datetime", label="When", fill=_when_default)
    _add_widget(page, source, name="origin", kind="location", label="Origin", fill=_origin_default)
    set_node_code(page, source, CONTROLS_CODE)

    # The tab, its form and the chips in the code, as close-ups to review:
    # each row's tag, control and buttons on one line, buttons in Curio's
    # style, and each reference drawn as one rounded box with its name.
    _open_tab(page, source, "widgets")
    _panel(page, source).evaluate("el => { el.scrollTop = 0; }")
    save_node_closeup(page, CLOSEUP_STEM, source, test_name="widgets_tab")
    _open_tab(page, source, "code")
    node_locator(page, source).locator(".monaco-editor .curio-widget-ref").first.wait_for(
        state="attached", timeout=10000
    )
    save_node_closeup(page, CLOSEUP_STEM, source, test_name="code_chips")

    # 2. A run writes each default as a Python value.
    run_node_and_wait(page, reader, node_type=NODE_TYPE)
    _wait_for_output(page, reader, "<<0|forest|summer|2026-06-21T12:00:00|41.8781,-87.6298>>", "With the defaults")

    # 3. Each control is set the way a user sets it, and the next run uses it.
    _open_tab(page, source, "widgets")
    panel = _panel(page, source)
    panel.get_by_label("Rain", exact=True).focus()
    page.keyboard.press("End")
    panel.locator('[data-widget-row="classes"]').get_by_label("water").check()
    panel.locator('[data-widget-row="season"]').get_by_label("winter").check()
    panel.get_by_label("When", exact=True).fill("2026-12-21T08:30")
    panel.get_by_label("Origin latitude", exact=True).fill("40.7128")
    panel.get_by_label("Origin longitude", exact=True).fill("-74.006")
    play_node(page, reader)
    _wait_for_output(page, reader, "<<50|water+forest|winter|2026-12-21T08:30:00|40.7128,-74.006>>", "After setting each control")

    # 4. The options and the values are saved...
    save_dataflow(page)
    saved = api_json(f"{current_server}/api/projects/{project_id}", session["token"])["spec"]
    by_id = {n["id"]: n for n in saved["dataflow"]["nodes"]}
    assert by_id[source]["metadata"].get("widgets") == [
        {"name": "rain", "type": "slider", "label": "Rain", "default": 0, "value": 50,
         "options": {"min": 0, "max": 50, "step": 0.5, "units": "mm"}},
        {"name": "classes", "type": "checkbox-group", "label": "Classes", "default": ["forest"],
         "value": ["water", "forest"], "options": {"choices": ["water", "forest", "grass"]}},
        {"name": "season", "type": "choice", "label": "Season", "default": "summer", "value": "winter",
         "options": {"choices": ["summer", "winter"], "display": "radio"}},
        {"name": "when", "type": "datetime", "label": "When", "default": "2026-06-21T12:00:00",
         "value": "2026-12-21T08:30:00"},
        {"name": "origin", "type": "location", "label": "Origin", "default": {"lat": 41.8781, "lon": -87.6298},
         "value": {"lat": 40.7128, "lon": -74.006}},
    ], by_id[source]["metadata"]

    # ...and the controls show them after a reopen, with the slider's bounds.
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
    node_locator(page, source).wait_for(state="visible", timeout=45000)
    _wait_for_code_containing(page, source, "[!! origin !!]", timeout=45000)
    _open_tab(page, source, "widgets")
    panel = _panel(page, source)
    slider = panel.get_by_label("Rain", exact=True)
    slider.wait_for(state="visible", timeout=15000)
    reopened = {
        "slider": [slider.input_value(), slider.get_attribute("min"), slider.get_attribute("max"),
                   slider.get_attribute("step")],
        "slider shows": panel.locator('[data-widget-row="rain"] output').inner_text().strip(),
        "water": panel.locator('[data-widget-row="classes"]').get_by_label("water").is_checked(),
        "winter": panel.locator('[data-widget-row="season"]').get_by_label("winter").is_checked(),
        "when": panel.get_by_label("When", exact=True).input_value()[:16],
        "latitude": panel.get_by_label("Origin latitude", exact=True).input_value(),
    }
    assert reopened == {
        "slider": ["50", "0", "50", "0.5"],
        "slider shows": "50 mm",
        "water": True,
        "winter": True,
        "when": "2026-12-21T08:30",
        "latitude": "40.7128",
    }, reopened


CHIP_CODE = "factor = [!! factor !!]\nreturn factor\n"
# "factor = " puts the reference at columns 10 to 24 of line 1.
CHIP_START, CHIP_END = 10, 24

# What the code editor draws for the node's references: the drawn width of the
# brackets kept in the text, and the chip's text, ends and look.
_CHIP_GEOMETRY_JS = r"""(nodeId) => {
    const ed = document.querySelector(`.react-flow__node[data-id="${nodeId}"] .monaco-editor`);
    if (!ed) return { why: "no code editor" };
    const hidden = [...ed.querySelectorAll(".curio-widget-ref-hidden")];
    const chip = [...ed.querySelectorAll(".curio-widget-ref")];
    const first = ed.querySelector(".curio-widget-ref-first");
    const style = first ? getComputedStyle(first) : null;
    return {
        hiddenSpans: hidden.length,
        hiddenWidth: Math.round(hidden.reduce((w, e) => w + e.getBoundingClientRect().width, 0) * 10) / 10,
        chipText: chip.map((e) => e.textContent).join(""),
        ends: [ed.querySelectorAll(".curio-widget-ref-first").length, ed.querySelectorAll(".curio-widget-ref-last").length],
        rounded: style ? parseFloat(style.borderTopLeftRadius) > 0 : false,
        filled: style ? style.backgroundColor !== "rgba(0, 0, 0, 0)" : false,
    };
}"""

# Focus the node's editor and put the caret at (line, column); or, with no
# column, read where the caret is.
_CARET_JS = r"""({ nodeId, column }) => {
    const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"] .monaco-editor`);
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const ed = editors.find((e) => el && el.contains(e.getDomNode()));
    if (!ed) return null;
    if (column) {
        ed.focus();
        ed.setPosition({ lineNumber: 1, column });
    }
    return ed.getPosition().column;
}"""


def _caret(page, node_id: str, column: int | None = None) -> int | None:
    return page.evaluate(_CARET_JS, {"nodeId": node_id, "column": column})


def test_a_reference_is_one_chip_that_edits_as_one(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Widget Chips",
        username="widget_chips_e2e",
        project_name="Widget chips",
    )
    require_owner_view(page)

    node = drag_builtin_to_canvas(page, TILE, at=(300, 150))
    _add_number_widget(page, node, name="factor", label="Factor", default=2)
    set_node_code(page, node, CHIP_CODE)
    node_locator(page, node).locator(".monaco-editor .curio-widget-ref").first.wait_for(
        state="attached", timeout=10000
    )

    # 1. The name in one rounded box; the brackets stay in the text but take
    # no room.
    geometry = page.evaluate(_CHIP_GEOMETRY_JS, node)
    assert (
        geometry.get("chipText"),
        geometry.get("ends"),
        geometry.get("rounded"),
        geometry.get("filled"),
        geometry.get("hiddenSpans", 0) >= 2,
        geometry.get("hiddenWidth", 99) < 1,
    ) == ("factor", [1, 1], True, True, True, True), (
        f"the reference is not drawn as one chip with its name: {geometry}"
    )
    assert read_node_code(page, node) == CHIP_CODE

    # 2. One arrow key steps over the chip, either way.
    assert _caret(page, node, CHIP_START) == CHIP_START
    page.keyboard.press("ArrowRight")
    after_right = _caret(page, node)
    page.keyboard.press("ArrowLeft")
    after_left = _caret(page, node)
    assert (after_right, after_left) == (CHIP_END, CHIP_START), (
        f"from column {CHIP_START}, ArrowRight left the caret at {after_right} and "
        f"ArrowLeft then at {after_left}; a chip spans columns {CHIP_START} to {CHIP_END}"
    )

    # 3. One Backspace after the chip removes the whole reference.
    assert _caret(page, node, CHIP_END) == CHIP_END
    page.keyboard.press("Backspace")
    assert read_node_code(page, node) == "factor = \nreturn factor\n", (
        f"one Backspace after the chip left {read_node_code(page, node)!r}"
    )

    # 4. What is typed right before the chip stays before it.
    set_node_code(page, node, CHIP_CODE)
    assert _caret(page, node, CHIP_START) == CHIP_START
    page.keyboard.type("2 * ")
    typed = read_node_code(page, node)
    assert typed == "factor = 2 * [!! factor !!]\nreturn factor\n", f"typed before the chip, '2 * ' left {typed!r}"

    # 5. A tag clicked in before another chip of the line leaves the caret
    # right after it, where the next words go.
    set_node_code(page, node, "factor = max(, [!! factor !!])\nreturn factor\n")
    assert _caret(page, node, 14) == 14
    open_strip_category(page, node, "widgets").locator('[data-widget-tag="factor"]').click()
    page.keyboard.type(" + 1")
    clicked = read_node_code(page, node)
    assert clicked == "factor = max([!! factor !!] + 1, [!! factor !!])\nreturn factor\n", (
        f"' + 1' typed after the tag was clicked in left {clicked!r}"
    )

    # 6. A reference typed whole by hand: the editor adds the closing bracket
    # with the first "[", and the one typed at the end goes over it.
    set_node_code(page, node, "factor = \nreturn factor\n")
    assert _caret(page, node, CHIP_START) == CHIP_START
    page.keyboard.type("[!! factor !!] * 2")
    by_hand = read_node_code(page, node)
    assert by_hand == "factor = [!! factor !!] * 2\nreturn factor\n", f"a reference typed by hand left {by_hand!r}"

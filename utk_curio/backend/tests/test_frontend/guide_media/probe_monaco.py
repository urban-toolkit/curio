"""Probe: typing into a code node's Monaco editor with the real keyboard.

A dataflow of one empty Python Computation node, made through the API and
opened off camera, the node framed at zoom 1. On camera the real pointer
glides to the node's code editor and rests there, where the cursor must be
the I-beam, as the page's CSS says and the recording shows; a click puts the
caret in, and XTest types TEXT, a line and then a block, at 12 characters a
second, two ways (WAYS): as it reads (naive), then with nothing typed after
a line break but the line's text (adjusted), since Monaco indents a line
after one that ends in a colon itself (its Python onEnterRules). Either way
types each closing bracket and quote: Monaco puts one in as its opener is
typed (autoClosingBrackets "always" in CodeEditor.tsx, quotes by the
language) and types over it when the closer is typed. Each way's text is
read off camera from the editor's model and compared with TEXT, line by
line; Ctrl+A and BackSpace clear the editor between them. Which way gives
TEXT exactly says how an action file holds typed code.
"""

from __future__ import annotations

import time
from pathlib import Path

from .probing import (CSS_CURSOR_JS, TYPE_RATE, Probe, common_lines, common_numbers, execute)

NAME = "monaco"
USERNAME = "guideprobe_monaco"
NODE_ID = "5d0c2b7e-6f4a-4c1e-9d3b-2a7f1e8c4b60"
NODE_TYPE = "curio.builtin/python-computation"
#: What is typed: a line, then a block.
TEXT = 'df = data[data["count"] > 3]\ndef f(x):\n    return {"a": [x, (x + 1)]}'
#: Where the pointer rests and clicks, from the top-left of the editor's
#: text area, in CSS pixels.
INTO_EDITOR = (90.0, 30.0)
#: The I-beam as the recording shows it: taller than this, narrower than
#: that, and at least this many times as tall as it is wide (Breeze's at 48
#: is about 10 by 34 screen pixels).
IBEAM_MIN_HEIGHT, IBEAM_MAX_WIDTH, IBEAM_RATIO = 24, 20, 1.8

SPEC = {"dataflow": {
    "nodes": [{"id": NODE_ID, "type": NODE_TYPE, "x": 0, "y": 0, "content": "", "out": "DEFAULT",
               "in": "DEFAULT", "goal": "", "metadata": {"keywords": []}}],
    "edges": [], "name": "Monaco typing", "task": "", "timestamp": 1764720000000,
    "provenance_id": "guide-probe-monaco",
}}

#: ``({nodeId, op, value}) => {...}``: the node's editor, set to *value* when
#: *op* is set: its text, whether it has the keyboard, its line ends and
#: indentation.
EDITOR_JS = r"""({nodeId, op, value}) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const editorEl = nodeEl && nodeEl.querySelector('.monaco-editor');
    if (!editorEl) return {error: 'the node has no code editor'};
    const editors = (window.monaco && window.monaco.editor && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl.contains(e.getDomNode()));
    if (!editor) return {error: "no Monaco instance owns the node's editor"};
    if (op === 'set') editor.setValue(value);
    const model = editor.getModel();
    const options = model ? model.getOptions() : null;
    const active = document.activeElement;
    return {
        value: editor.getValue(),
        focus: editor.hasTextFocus(),
        activeInEditor: !!(active && editorEl.contains(active)),
        eol: model ? JSON.stringify(model.getEOL()) : null,
        options: options ? {tabSize: options.tabSize, insertSpaces: options.insertSpaces} : null,
    };
}"""

RESULT: dict = {}


def naive(text: str) -> str:
    """The keys of *text* as it reads."""
    return text


def adjusted(text: str) -> str:
    """The keys of *text* with no indentation after a line break, which
    Monaco's auto-indent gives."""
    first, *rest = text.split("\n")
    return "\n".join([first, *(line.lstrip(" ") for line in rest)])


WAYS = (("naive", naive), ("adjusted", adjusted))


def differs(want: str, got: str | None) -> list[dict]:
    """The lines of *got* that are not *want*'s, each with what differs."""
    if got is None:
        return [{"line": None, "want": want, "got": None, "note": "nothing read"}]
    a, b = want.split("\n"), got.split("\n")
    out = []
    for k in range(max(len(a), len(b))):
        w = a[k] if k < len(a) else None
        g = b[k] if k < len(b) else None
        if w == g:
            continue
        note = None
        if w is not None and g is not None:
            if w.strip() == g.strip():
                note = f"indented {len(g) - len(g.lstrip(' '))} spaces, meant {len(w) - len(w.lstrip(' '))}"
            elif g.startswith(w):
                note = f"more after the line: {g[len(w):]!r}"
            elif w.startswith(g):
                note = f"the line ends early, without {w[len(g):]!r}"
        out.append({"line": k + 1, "want": w, "got": g, "note": note})
    return out


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url))


def _editor(page, op: str = "read", value: str = "") -> dict:
    return page.evaluate(EDITOR_JS, {"nodeId": NODE_ID, "op": op, "value": value})


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import frame_node, node_locator, stub_login_and_enter_workflow, wait_for_dataflow_open

    R = probe.result
    R["text"] = TEXT
    page = probe.launch(pw, backend_url=backend_url)
    login = stub_login_and_enter_workflow(page, frontend_url, backend_url, username=USERNAME, name="Guide Probe",
                                          project_name="Monaco typing", project_spec=SPEC)
    R["dataflow"] = (login.get("project") or {}).get("id")
    wait_for_dataflow_open(page)
    node = node_locator(page, NODE_ID)
    node.wait_for(state="visible", timeout=45000)
    probe.fill_screen()
    # The code tab, which the editor is in, off camera.
    tab = node.locator('.nav-link[data-rr-ui-event-key="code"]').first
    if tab.count() and "active" not in (tab.get_attribute("class") or ""):
        tab.dispatch_event("click")
    node.locator(".monaco-editor").first.wait_for(state="visible", timeout=30000)
    frame_node(page, NODE_ID, zoom=1.0)
    R["editor_at_open"] = _editor(page)
    if R["editor_at_open"].get("value"):
        _editor(page, "set", "")
        page.wait_for_timeout(500)
    R["editor_before_typing"] = _editor(page)
    box = node.locator(".monaco-editor .view-lines").first.bounding_box()
    R["editor_lines_box"] = box
    target = (box["x"] + min(INTO_EDITOR[0], box["width"] / 2), box["y"] + min(INTO_EDITOR[1], box["height"] / 2))
    R["target_css"] = list(target)
    R["css_cursor_before"] = page.evaluate(CSS_CURSOR_JS, list(target))

    probe.record()
    probe.glide(probe.screen(target), 1.2, "to the code editor")
    time.sleep(1.0)
    R["css_cursor_at_rest"] = page.evaluate(CSS_CURSOR_JS, list(target))
    probe.shoot("editor")
    probe.still("ibeam-at-rest")
    time.sleep(0.3)
    R["click"] = probe.click()
    time.sleep(0.8)
    R["after_click"] = _editor(page)
    R["ways"] = {}
    for n, (name, keys_of) in enumerate(WAYS):
        if n:
            # The way before cleared as a person clears it.
            probe.keys.chord("Control_L", "a")
            time.sleep(0.3)
            probe.keys.chord("BackSpace")
            time.sleep(0.8)
            R["ways"][WAYS[n - 1][0]]["cleared"] = _editor(page).get("value") == ""
        keys = keys_of(TEXT)
        t0, t1 = probe.keys.type(keys, rate=TYPE_RATE)
        time.sleep(1.2)
        read = _editor(page)
        value = read.get("value")
        probe.still(f"typed-{name}")
        R["ways"][name] = {"keys": keys, "typed": [t0, t1], "seconds": round(t1 - t0, 2), "value": value,
                           "exact": value == TEXT, "differs": differs(TEXT, value), "focus": read.get("focus"),
                           "error": read.get("error")}
    time.sleep(1.0)
    probe.stop_recording()


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    css = (result.get("css_cursor_at_rest") or {}).get("cursor")
    box = ((result.get("cursor_at_rest") or {}).get("editor") or {}).get("box")
    ibeam = bool(box) and box[3] >= IBEAM_MIN_HEIGHT and box[2] <= IBEAM_MAX_WIDTH and box[3] >= IBEAM_RATIO * box[2]
    after = result.get("after_click") or {}
    ways = result.get("ways") or {}
    return {
        **common_lines(result),
        "ibeam_over_editor": css == "text" and ibeam,
        "click_puts_the_caret_in": bool(after.get("focus") or after.get("activeInEditor")),
        "typed_text_exact": any(way.get("exact") for way in ways.values()),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    ways = result.get("ways") or {}
    rest = (result.get("cursor_at_rest") or {}).get("editor") or {}
    opened = result.get("editor_at_open") or {}
    return {
        **common_numbers(result),
        "text": result.get("text"),
        "exact_by": [name for name, way in ways.items() if way.get("exact")],
        "ways": {name: {key: way.get(key) for key in ("keys", "value", "exact", "differs", "seconds", "cleared", "error")}
                 for name, way in ways.items()},
        "css_cursor_at_rest": result.get("css_cursor_at_rest"),
        "cursor_box_at_rest": rest.get("box"),
        "cursor_at_rest_file": rest.get("file"),
        "editor_at_open": {key: opened.get(key) for key in ("value", "eol", "options", "error")},
        "after_click": {key: (result.get("after_click") or {}).get(key) for key in ("focus", "activeInEditor", "error")},
    }

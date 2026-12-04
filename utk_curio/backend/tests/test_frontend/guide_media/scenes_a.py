"""Batch A of the guide's 2x re-record, runs 2 to 6: first drafts of eleven
scenes, written against today's app for the dry run, which collects every
problem in one pass. scenes.py registers them in its last lines; nothing else
imports this module, which imports from that one.

* Run 2: signup, projects, jupyter.
* Run 3: notebook.
* Run 4: nodecatalog, saveload, libraries (stills only).
* Run 5: linkedviews, dashboard, interaction.
* Run 6: quickstart.

STAND-INs, each named so in its step's name, so the dry run exercises what
comes after them:

* File dialogs (jupyter's Import Jupyter notebook, saveload's Load dataflow):
  Playwright answers the page's file chooser (answer_file_dialogs), so no
  native dialog shows. The native follow-up reads GTK's dialog with
  probe_dialog.py's new_window, read_dialog and wait_gone.
* The CSV drop (quickstart): letters.csv arrives as a page drop event on the
  canvas (DROP_FILE_JS, as test_data_loading_drop_e2e.py drops a file), not
  carried from a file window. The native follow-up carries it from PCManFM as
  probe_file_window.py does (file_manager_env, changed_part); the file is
  already that probe's CSV_NAME and CSV_TEXT.
* Open dashboard in the same tab (dashboard): the Share menu's link opens a
  new tab, which a take cannot follow (its Driver holds one page), so an init
  script takes the link's target off as it is clicked (SAME_TAB_SCRIPT).

Every top-bar menu item is found with scenes.menu_item(label), read when the
step is made.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import scenes as base
from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, NotYet, TakeFailed
from .driver import target as T
from .scenes import (BUTTONS_JS, EDGES_JS, FRAME_JS, HANDLES_JS, LOADER_TYPE, MENU, MENU_JS, MODAL, NEW_DATAFLOW,
                     NODES_JS, OPEN_MENUS_JS, PANE, PLAY, PROJECT_CARDS, SCREEN_CSS, SHOWN_JS, STATUS_JS, TRIGGER,
                     Scene, account, node, node_box, open_dataflow, project_id, run_all, saved_versions, steady_count,
                     warm_sandbox)

VEGA_TYPE = "curio.builtin/vis-vega"
VEGA_TILE = "#tile-vis-vega"
VEGA_PKG = "curio.vega-lite@1"
RUN_ALL = '#tools-menu button[aria-label="Run all nodes"]'
#: A node's tab (Code, Widgets, Grammar, Provenance, Output), an icon-only link.
TAB = '.nav-link[data-rr-ui-event-key="{}"]'
TITLE = '[data-curio-canvas-title="true"]'
TITLE_H1 = f"{TITLE} h1"
TITLE_INPUT = f'{TITLE} input[type="text"]'
#: Where a scene frames an example's nodes: clear of the rail and the
#: dataflow's title (as autark frames its nodes).
FRAME_BOX = (180, 110, 1265, 735)
PROJECTS_SCROLL = '[data-curio-projects-scroll="true"]'
SECTION_LINK = 'nav[aria-label="Main sections"] a[aria-label="{}"]'
PROJECT_SEARCH = 'main input[type="search"][placeholder^="Search projects"]'
MAIN_BUTTON = 'main button:text-is("{}")'
VIEW_SWITCH = 'button[data-curio-canvas-view="{}"]'
NOTEBOOK_SCROLLER = '.curio-flow-scroller[data-curio-notebook="true"]'
NODE_DRAWER = '[data-curio-node-catalog-drawer="true"]'
VEGA_CARD = f'{NODE_DRAWER} article[data-pkg-dir="{VEGA_PKG}"]'
VEGA_ROW = f'#packages-palette [data-pkg-palette-coords~="{VEGA_PKG}"]'
PACKAGES_REGION = "Package templates"
REVIEW_ADD = '[data-curio-add-review="true"] button:text-is("Add to project")'
SHARE_PANEL = 'button[aria-label="Share menu"] + div'
OPEN_DATAFLOW_LINK = 'a[data-testid="open-dataflow-link"]'
#: The one interaction connection of interaction-vega-simple.json, by the
#: edge type the canvas gives an Interaction edge (codeNodes.ts).
INTERACTION_EDGE = ".react-flow__edge-BIDIRECTIONAL_EDGE"
#: The node a dropped file makes, by its Data box (a still's box, which no
#: take fills a role in).
DATA_NODE = ".react-flow__node:has([data-widget-controls] [data-dataset-drop])"
CANVAS_DROP_TARGET = ".curio-canvas-drop-target"

#: Example 01, Vega-Lite chained transforms: a loader, three Python nodes and
#: two charts. An account's copy keeps the example's node ids.
CHAINED = "Vega-Lite chained transforms"
CHAINED_NODES = ("cd3b6afc-900d-417c-8064-375ed01a912f", "a0c5d21f-ce16-4318-95fe-598451859de1",
                 "6475234e-0288-49cd-b03f-19852717c980", "44286732-11aa-4495-8706-cb4a9ba2e6a5",
                 "90282349-bde0-4b34-a0ab-e9a32f48032a", "44609c8e-87dd-4373-ab6e-59839e8f9406")
#: Example 03, Vega-Lite linked temporal charts: a loader, a Python node and
#: the two charts that draw from its one table.
LINKED = "Vega-Lite linked temporal charts"
LINKED_NODES = ("e1a123c1-8837-47a5-9b63-038e5ebcb530", "cb340f83-0a4d-457a-be66-691672f330d3",
                "c2ba6e0e-e239-4167-a382-ffd1993cb3d1", "c2ba6e0e-e239-4167-a382-ffd1993cb3d2")
LINKED_CHARTS = LINKED_NODES[2:]

#: ``(ids) => [[x, y, w, h] | null]``: each node's box on screen.
NODE_BOXES_JS = r"""(ids) => ids.map((id) => {
    const el = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const r = el ? el.getBoundingClientRect() : null;
    const k = (v) => Math.round(v * 10) / 10;
    return r && r.width ? [k(r.x), k(r.y), k(r.width), k(r.height)] : null;
})"""

#: ``(sel) => [[x, y, w, h]]``: the box of every element *sel* finds, in order.
ALL_BOXES_JS = r"""(sel) => [...document.querySelectorAll(sel)].map((el) => {
    const r = el.getBoundingClientRect();
    const k = (v) => Math.round(v * 10) / 10;
    return [k(r.x), k(r.y), k(r.width), k(r.height)];
})"""

#: ``() => {...}``: where the page is, its canvas's nodes, its title and the
#: words of a dialog that is open.
PAGE_JS = r"""() => {
    const rf = window.__curio_reactFlow;
    const h1 = document.querySelector('[data-curio-canvas-title="true"] h1');
    const shell = document.querySelector('[data-curio-modal-shell="true"]');
    return {path: location.pathname, rail: !!document.querySelector('#tools-menu'),
            nodes: rf ? rf.getNodes().map((n) => n.id) : null,
            title: h1 ? (h1.textContent || '').trim() : null,
            dialog: shell ? (shell.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 200) : null};
}"""

#: ``() => {path, cards, empty}``: the Projects page: how many cards it lists
#: and whether it says it has none.
PROJECTS_JS = r"""() => ({path: location.pathname,
    cards: document.querySelectorAll('[data-curio-projects-scroll="true"] [data-project-id]').length,
    empty: /No projects yet|No projects match/.test((document.querySelector('main') || document.body).innerText || '')})"""

#: ``(id) => {pressed, open} | null``: a project's card, whether it is the
#: selected one, and the box of the details drawer's Open dataflow.
CARD_JS = r"""(id) => {
    const card = document.querySelector(`[data-curio-projects-scroll="true"] [data-project-id="${id}"]`);
    if (!card) return null;
    const open = [...document.querySelectorAll('button')].find((b) => (b.innerText || '').trim() === 'Open dataflow');
    const r = open ? open.getBoundingClientRect() : null;
    return {pressed: card.getAttribute('aria-pressed') === 'true',
            open: r && r.width ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null};
}"""

#: ``(sel) => value | null``: what the field *sel* holds.
VALUE_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.value : null; }"""

#: ``({nodeId, tab}) => {active} | null``: the node's tab *tab*.
TAB_JS = r"""({nodeId, tab}) => {
    const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"] .nav-link[data-rr-ui-event-key="${tab}"]`);
    return el ? {active: el.classList.contains('active')} : null;
}"""

#: ``(sel) => {...} | null``: the dataflow's name field: its text, where its
#: text is drawn from the field's left (measured with the field's own font),
#: its selection and whether it has the keyboard.
TITLE_FIELD_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const cs = getComputedStyle(el);
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const width = ctx.measureText(el.value).width;
    const r = el.getBoundingClientRect();
    const px = (v) => parseFloat(v) || 0;
    const inner = r.width - px(cs.paddingLeft) - px(cs.paddingRight) - px(cs.borderLeftWidth) - px(cs.borderRightWidth);
    let start = px(cs.paddingLeft) + px(cs.borderLeftWidth);
    if (cs.textAlign === 'center') start += Math.max((inner - width) / 2, 0);
    else if (cs.textAlign === 'right' || cs.textAlign === 'end') start += Math.max(inner - width, 0);
    return {value: el.value, width, start, inner, align: cs.textAlign, scroll: el.scrollLeft,
            box: [r.x, r.y, r.width, r.height], selection: [el.selectionStart, el.selectionEnd],
            focus: document.activeElement === el};
}"""

#: ``({selector, name, text, type, at}) => "taken" | "refused" | why``: a file
#: named *name* holding *text* dropped on *selector* at *at* from its top-left,
#: with dragenter, dragover and drop, as a drop from the desktop arrives
#: (test_data_loading_drop_e2e.py's _DROP_FILE_JS). The CSV drop's STAND-IN.
DROP_FILE_JS = r"""({ selector, name, text, type, at }) => {
    const target = document.querySelector(selector);
    if (!target) return `no element ${selector}`;
    const box = target.getBoundingClientRect();
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], name, { type }));
    const [x, y] = at || [box.width / 2, box.height / 2];
    const init = {
        bubbles: true, cancelable: true, composed: true, dataTransfer: transfer,
        clientX: box.x + x, clientY: box.y + y,
    };
    target.dispatchEvent(new DragEvent("dragenter", init));
    const over = new DragEvent("dragover", init);
    target.dispatchEvent(over);
    target.dispatchEvent(new DragEvent("drop", init));
    return over.defaultPrevented ? "taken" : "refused";
}"""

#: ``(nodeId) => {state, text} | null``: the node's Data box: empty or set,
#: and what it says.
DATA_BOX_JS = r"""(nodeId) => {
    const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"] [data-widget-controls] [data-dataset-drop]`);
    return el ? {state: el.getAttribute('data-dataset-drop'),
                 text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 200)} : null;
}"""

#: ``(nodeId) => {...} | null``: the node's spec editor (the one in its open
#: tab): its text, whether it has the keyboard, the caret, and where the
#: point between "{" and "}" of an empty spec is drawn (line 1, column 2;
#: column 1 when the editor is empty), from the editor's top-left.
GRAMMAR_EDITOR_JS = r"""(nodeId) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    if (!nodeEl) return null;
    const inPane = nodeEl.querySelector('.tab-pane.active .monaco-editor');
    const editorEl = inPane || nodeEl.querySelector('.monaco-editor');
    if (!editorEl) return null;
    const editors = (window.monaco && window.monaco.editor && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl.contains(e.getDomNode()));
    if (!editor) return null;
    const value = editor.getValue();
    const column = value.startsWith('{') ? 2 : 1;
    const at = editor.getScrolledVisiblePosition({lineNumber: 1, column});
    const dom = editor.getDomNode().getBoundingClientRect();
    const box = editorEl.getBoundingClientRect();
    const pos = editor.getPosition();
    return {value, focus: editor.hasTextFocus(), line: pos ? pos.lineNumber : null, column: pos ? pos.column : null,
            aim: at ? {x: dom.x - box.x + at.left, y: dom.y - box.y + at.top + at.height / 2, column} : null,
            inPane: !!inPane, editors: nodeEl.querySelectorAll('.monaco-editor').length};
}"""

#: ``(id) => {bars, row} | null``: the bars of a chart drawn in Vega-Lite's
#: default blue (#4c78a8), counted along the lowest canvas row that crosses
#: five or more of them.
BAR_COUNT_JS = r"""(id) => {
    const c = document.querySelector('#vega' + id + ' canvas');
    if (!c || !c.width || !c.height) return null;
    const w = c.width, h = c.height;
    const px = c.getContext('2d').getImageData(0, 0, w, h).data;
    const bar = (x, y) => {
        const i = (y * w + x) * 4;
        return px[i + 3] >= 200 && Math.abs(px[i] - 76) < 40 && Math.abs(px[i + 1] - 120) < 40
            && Math.abs(px[i + 2] - 168) < 40;
    };
    let most = 0;
    for (let y = h - 1; y >= 0; y--) {
        let runs = 0, len = 0;
        for (let x = 0; x <= w; x++) {
            if (x < w && bar(x, y)) { len += 1; continue; }
            if (len >= 3) runs += 1;
            len = 0;
        }
        most = Math.max(most, runs);
        if (runs >= 5) return {bars: runs, row: y};
    }
    return {bars: most, row: null};
}"""

#: ``(id) => {...} | null``: the five blue bars of interaction-vega-simple's
#: chart, read before the sweep: each bar's columns in canvas pixels along
#: the lowest row that crosses all five, a row three pixels above it (inside
#: every bar, clear of their black stroke), and the canvas's size and box.
BAR_RUNS_JS = r"""(id) => {
    const c = document.querySelector('#vega' + id + ' canvas');
    if (!c || !c.width || !c.height) return null;
    const w = c.width, h = c.height;
    const px = c.getContext('2d').getImageData(0, 0, w, h).data;
    const blue = (x, y) => {
        const i = (y * w + x) * 4;
        return px[i + 3] >= 200 && px[i + 2] > 200 && px[i] < 60 && px[i + 1] < 60;
    };
    const box = c.getBoundingClientRect();
    for (let y = h - 1; y >= 4; y--) {
        const runs = [];
        let run = null;
        for (let x = 0; x < w; x++) {
            if (blue(x, y)) {
                if (run) run.x1 = x; else { run = {x0: x, x1: x}; runs.push(run); }
            } else {
                run = null;
            }
        }
        const bars = runs.filter((r) => r.x1 - r.x0 >= 3);
        if (bars.length === 5) {
            return {y: y - 3, w, h, css: {x: box.left, y: box.top, w: box.width, h: box.height},
                    bars: bars.map((r) => [r.x0, r.x1])};
        }
    }
    return null;
}"""

#: ``({id, bars, y}) => [share] | null``: for each bar of *bars* (columns in
#: canvas pixels), the share of its pixels on canvas row *y* that are red,
#: the chart's mark for a row the Data Pool marks interacted.
BAR_MARKS_JS = r"""({id, bars, y}) => {
    const c = document.querySelector('#vega' + id + ' canvas');
    if (!c || !c.width || !c.height || y >= c.height) return null;
    const row = c.getContext('2d').getImageData(0, y, c.width, 1).data;
    return bars.map(([x0, x1]) => {
        let red = 0, all = 0;
        for (let x = x0 + 2; x <= x1 - 2; x++) {
            const i = x * 4;
            all += 1;
            if (row[i + 3] >= 200 && row[i] > 200 && row[i + 1] < 60 && row[i + 2] < 60) red += 1;
        }
        return all ? Math.round((red / all) * 100) / 100 : 0;
    });
}"""

#: ``(dir) => {open, templates: [{id, label, shown}]} | null``: a package's
#: row in the Node Catalog palette: whether its list is open, and its
#: templates in order.
TEMPLATES_JS = r"""(dir) => {
    const row = [...document.querySelectorAll('#packages-palette [data-pkg-palette-coords]')]
        .find((el) => (el.getAttribute('data-pkg-palette-coords') || '').split(' ').includes(dir));
    if (!row) return null;
    const details = row.querySelector('details');
    return {open: !!(details && details.open), templates: [...row.querySelectorAll('[data-pkg-template-id]')].map((el) => {
        const meta = el.nextElementSibling;
        const label = meta ? ((meta.querySelector('span') || meta).textContent || '').trim() : '';
        const r = (meta || el).getBoundingClientRect();
        return {id: el.getAttribute('data-pkg-template-id'), label, shown: r.width > 0 && r.height > 0};
    })};
}"""

#: ``() => {box, ready, title} | null``: the Node Catalog's review before an
#: add (InstallPermissionsDialog), and whether its Add to project is ready.
REVIEW_JS = r"""() => {
    const review = document.querySelector('[data-curio-add-review="true"]');
    if (!review) return null;
    const button = [...review.querySelectorAll('button')].find((b) => (b.innerText || '').trim() === 'Add to project');
    const r = review.getBoundingClientRect();
    return {box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
            ready: !!button && !button.disabled, title: (review.querySelector('h2') || {}).textContent || null};
}"""

#: ``() => {...} | null``: the Installed libraries window: still loading,
#: empty, or its table's rows, and its box.
LIBRARIES_JS = r"""() => {
    const title = document.getElementById('installed-libraries-title');
    const shell = title && title.closest('[data-curio-modal-shell="true"]');
    if (!shell) return null;
    const text = shell.innerText || '';
    const r = shell.getBoundingClientRect();
    return {loading: text.includes('Loading'), empty: text.includes('No libraries installed'),
            rows: shell.querySelectorAll('table tbody tr').length,
            box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]};
}"""

#: ``() => {text, box} | null``: the Share menu's open panel.
SHARE_JS = r"""() => {
    const panel = document.querySelector('button[aria-label="Share menu"] + div');
    if (!panel) return null;
    const r = panel.getBoundingClientRect();
    return {text: (panel.innerText || '').replace(/\s+/g, ' ').trim(),
            box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]};
}"""

#: STAND-IN: Share > Open dashboard followed in this tab. The menu's link
#: opens a new tab (target="_blank"), and a take's Driver holds one page, so
#: a listener in the capture phase takes the target off as the link is
#: clicked, before the browser follows it. An init script, so every page the
#: take opens has it.
SAME_TAB_SCRIPT = r"""document.addEventListener('click', (event) => {
    const link = event.target && event.target.closest
        ? event.target.closest('a[data-testid="open-dashboard-link"]') : null;
    if (link) link.removeAttribute('target');
}, true);"""


def frame(page, ctx, ids, box=FRAME_BOX, max_zoom: float = 1.0) -> None:
    """The canvas panned and zoomed at once, off camera, so *ids* fill *box*,
    zoomed no further than *max_zoom*."""
    from ..utils import settled_viewport

    framed = page.evaluate(FRAME_JS, {"ids": list(ids), "box": list(box), "maxZoom": max_zoom})
    assert not framed.get("error"), f"the nodes could not be framed: {framed}"
    ctx.notes["zoom"] = framed.get("zoom")
    settled_viewport(page)


def projects_page(page, ctx) -> None:
    """A fresh account on its Projects page, the cards it lists settled (as
    canvas's setup does)."""
    from ..utils import wait_for_projects_page
    from ..utils.capture_waits import _wait_for_webfont

    account(page, ctx)
    page.goto(f"{ctx.frontend}/projects", wait_until="load")
    wait_for_projects_page(page, timeout=60000)
    _wait_for_webfont(page)
    page.locator(NEW_DATAFLOW).wait_for(state="visible", timeout=30000)
    ctx.notes["cards"] = steady_count(page, PROJECT_CARDS)


def answer_file_dialogs(page, scene, choose) -> None:
    """STAND-IN for the native file dialog: Playwright answers every file
    chooser the page opens with the file *choose()* names, and notes it. With
    a listener on, Chrome shows no dialog of its own."""

    def answered(chooser):
        path = str(choose())
        seen = {"path": path, "multiple": chooser.is_multiple()}
        try:
            chooser.set_files(path)
        except Exception as exc:  # noted; the step's wait then says what did not come
            seen["error"] = repr(exc)[:300]
        scene.notes.setdefault("file_dialogs", []).append(seen)

    page.on("filechooser", answered)


def keep_downloads(page, scene) -> None:
    """Every download the page starts, kept for check_downloaded."""
    page.on("download", lambda download: scene.state.setdefault("downloads", []).append(download))


def accept_dialogs(page, scene) -> None:
    """A browser dialog (a question before leaving) noted and accepted, so
    it never holds a take; a take that meets one says so in its notes."""

    def accepted(dialog):
        scene.notes.setdefault("browser_dialogs", []).append({"type": dialog.type, "message": dialog.message[:200]})
        dialog.accept()

    page.on("dialog", accepted)


class Common(Scene):
    """What batch A's scenes share: a top-bar menu's item clicked through its
    menu, and the checks more than one scene reads."""

    # Run 1's own checks, the same code: the canvas page ready (canvas), a
    # node dropped where it was let go, a node's run done and a version saved
    # (build).
    check_canvas_ready = base.Canvas.check_canvas_ready
    check_node_dropped = base.Build.check_node_dropped
    check_node_done = base.Build.check_node_done
    check_saved_version = base.Build.check_saved_version

    def menu(self, d, label: str, item: str, *, name: str | None = None, wait=None, hold: float = HOLD_RESULT):
        """*item* of the top bar's *label* menu, with two clicks (as build
        opens its File menu)."""
        d.click(T(MENU.format(label), f"{label} menu"), name=f"open the {label} menu",
                wait=("menu_open", {"label": label}), hold=HOLD_OPENED)
        return d.click(T(base.menu_item(item), item), name=name or f"{label} > {item}", wait=wait, hold=hold)

    def settled(self, key: str, value, *, held: float = 0.0):
        """True once *value* has read the same on reads a poll apart for
        *held* seconds (two reads at least), else a NotYet saying how it
        stands: Scene.steady for any value."""
        t = time.monotonic()
        last = self.state.get(f"value:{key}")
        same = last is not None and last[0] == value and t - last[2] < 0.3
        since = last[1] if same else t
        self.state[f"value:{key}"] = (value, since, t)
        if same and t - since >= held:
            return True
        if not same:
            return NotYet(f"{key} reads {value!r}" + ("" if last is None else f", {last[0]!r} the read before"))
        return NotYet(f"{key} held {t - since:.2f} s of {held:g}: {value!r}")

    def charts_drawn(self, page, charts, *, key: str):
        """Each chart of *charts* drawn (marks on its canvas, as
        assert_vega_canvas_rendered reads them), the canvases still."""
        from ..utils.node_drawings import VEGA_CANVAS_PROBE_JS

        seen = {}
        for chart in charts:
            info = page.evaluate(VEGA_CANVAS_PROBE_JS, f"vega{chart}")
            seen[chart] = info
            if not (info and info.get("width") and info.get("height") and info.get("nonBlank")):
                return NotYet(f"the chart {chart} reads {info}")
        boxes = [page.evaluate(ALL_BOXES_JS, f"#vega{chart} canvas") for chart in charts]
        settled = self.settled(key, boxes, held=0.5)
        return {"charts": seen} if settled else settled

    def check_nodes_done(self, page, args):
        """Every node of *nodes* done (one that failed ends the take), their
        boxes still."""
        for node_id in args["nodes"]:
            got = page.evaluate(STATUS_JS, node_id) or {}
            if got.get("status") == "error":
                raise TakeFailed(f"node {node_id}'s run ended in an error: {(got.get('error') or '')[:600]}")
            if got.get("status") != "done":
                return NotYet(f"node {node_id}'s status reads {got}")
        settled = self.settled("nodes", page.evaluate(NODE_BOXES_JS, list(args["nodes"])), held=0.6)
        return {"nodes": len(args["nodes"])} if settled else settled

    def check_charts_drawn(self, page, args):
        return self.charts_drawn(page, args["charts"], key="charts")

    def check_wired(self, page, args):
        """One wire from the node of role *source* to the node of role
        *target*, both nodes still."""
        source, target = self.ids.get(args["source"]), self.ids.get(args["target"])
        edges = [e for e in page.evaluate(EDGES_JS) if e["source"] == source and e["target"] == target]
        if len(edges) != 1:
            return NotYet(f"wires from {args['source']} to {args['target']}: {edges}")
        self.ids["edge"] = edges[0]["id"]
        settled = self.settled("wired", page.evaluate(NODE_BOXES_JS, [source, target]), held=0.3)
        return edges[0] if settled else settled

    def check_tab_active(self, page, args):
        """The node of *role* on its *tab* tab, the tab's pane still."""
        tab = page.evaluate(TAB_JS, {"nodeId": self.ids[args["role"]], "tab": args["tab"]})
        if not (tab and tab["active"]):
            return NotYet(f"its {args['tab']} tab reads {tab}")
        return self.steady(page, f"pane {args['role']}", node(args["role"], ".tab-pane.active"), held=0.3)

    def check_downloaded(self, page, args):
        """The page's next download came, a file ending in *suffix*, and is
        whole: saved into state["folder"] when the scene names one (where a
        later file dialog finds it), else read where Playwright keeps it."""
        seen = self.state.get("downloads") or []
        used = self.state.get("downloads_used", 0)
        if len(seen) <= used:
            return NotYet(f"{len(seen)} downloads, {used} of them counted already")
        download = seen[used]
        name = download.suggested_filename
        if not name.endswith(args["suffix"]):
            raise TakeFailed(f"the download is {name!r}, not a {args['suffix']} file")
        folder = self.state.get("folder")
        if folder is not None:
            kept = Path(folder) / name
            kept.parent.mkdir(parents=True, exist_ok=True)
            download.save_as(str(kept))
            self.state["saved_file"] = kept
        else:
            kept = Path(download.path())
        self.state["downloads_used"] = used + 1
        got = {"file": name, "bytes": kept.stat().st_size, "kept": str(kept)}
        self.notes.setdefault("downloads", []).append(got)
        return got


class Signup(Common):
    """The Create an account form filled in with real keys, the username's
    rule in its tooltip; Create account; the Projects page."""

    name = "signup"
    take_seconds = 360.0
    windows = (("quick-start/signup", 14.0),)
    NAME, USERNAME, PASSWORD = "Ada Urbanist", "ada_urbanist", "curio-tour-2026"

    def setup(self, page, ctx) -> None:
        from ..fixtures import _reset_db_via_http
        from ..utils.capture_waits import _wait_for_webfont

        # The username typed on camera is the same in both takes, so the second
        # needs the first one's account gone: the harness's own reset.
        _reset_db_via_http(ctx.backend)
        ctx.notes["reset_db"] = True
        page.goto(f"{ctx.frontend}/auth/signup", wait_until="load")
        page.locator("#signup-name").wait_for(state="visible", timeout=30000)
        _wait_for_webfont(page)

    def record(self, d) -> None:
        fields = (("#signup-name", "Name", self.NAME, 12.0, "type a name"),
                  ("#signup-username", "Username", self.USERNAME, 12.0, "type a username"),
                  ("#signup-password", "Password", self.PASSWORD, 20.0, "type a password"),
                  ("#signup-confirm-password", "Confirm Password", self.PASSWORD, 20.0, "type it again"))
        for selector, label, text, rate, typed in fields:
            # Username is a field with a tooltip and no text of its own: the
            # driver waits for its tooltip, the rule a username follows.
            d.click(T(selector, label), name=f"click into {label}", hold=REST)
            d.type(text, name=typed, rate=rate, wait=("field_is", {"field": selector, "value": text}), hold=REST)
        d.click(T('button[type="submit"]:text-is("Create account")', "Create account"), name="Create account",
                wait={"check": "projects_listed", "args": {}, "limit": 120}, hold=HOLD_RESULT)
        # The cards come in under the pointer, which rested on the button.
        d.move(BARE, name="rest off the cards", hold=HOLD_OPENED)
        d.wait("no_toast", name="the toasts gone")

    def check_field_is(self, page, args):
        value = page.evaluate(VALUE_JS, args["field"])
        return value == args["value"] or NotYet(f"{args['field']} holds {len(value or '')} characters, not "
                                                 f"{len(args['value'])}")

    def check_projects_listed(self, page, args):
        """The Projects page, its list in (cards, or the words that say there
        are none) and its count still for 1.5 s. It lists once, so copies of
        the examples still being made when it asks are not on it."""
        got = page.evaluate(PROJECTS_JS)
        if got["path"] != "/projects" or not (got["cards"] or got["empty"]):
            return NotYet(f"the page reads {got}")
        settled = self.settled("listed", got, held=1.5)
        if not settled:
            return settled
        self.notes["cards_after_signup"] = got["cards"]
        return got


class Projects(Common):
    """The Projects page: the example copies (a still), the section links in
    the top bar, the search, List then Grid, and Import Jupyter notebook."""

    name = "projects"
    take_seconds = 300.0
    FIRST = "rest on the Node Catalog link, named by its tooltip"
    windows = (("projects-and-files/projects", 12.0, FIRST, None),)

    def setup(self, page, ctx) -> None:
        projects_page(page, ctx)
        self.state["cards_before"] = ctx.notes["cards"]

    def record(self, d) -> None:
        d.still("projects-and-files/examples", {"cards": PROJECTS_SCROLL}, name="still of the example copies",
                wait="no_toast")
        d.move(T(SECTION_LINK.format("Node Catalog"), "Node Catalog"), name=self.FIRST, tooltip=True, hold=HOLD_RESULT)
        d.click(T(PROJECT_SEARCH, "the projects' search"), name="click into the search", hold=REST)
        d.type("vega", name="search for vega", wait=("cards_settled", {"least": 1}), hold=HOLD_RESULT)
        d.click(T(MAIN_BUTTON.format("List"), "List"), name="List",
                wait=("cards_laid_out", {"view": "list", "after": "searched"}), hold=HOLD_RESULT)
        d.click(T(MAIN_BUTTON.format("Grid"), "Grid"), name="Grid",
                wait=("cards_laid_out", {"view": "grid", "after": "list"}), hold=HOLD_RESULT)
        d.move(T(MAIN_BUTTON.format("Import Jupyter notebook"), "Import Jupyter notebook"),
               name="rest on Import Jupyter notebook", hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_cards_settled(self, page, args):
        """At least *least* cards listed and fewer than before the search,
        the cards still: a search's answer in."""
        boxes = page.evaluate(ALL_BOXES_JS, PROJECT_CARDS)
        before = self.state.get("cards_before") or 0
        if len(boxes) < args.get("least", 1) or len(boxes) >= before:
            return NotYet(f"{len(boxes)} cards listed, {before} before the search")
        settled = self.settled("cards", boxes, held=0.6)
        if not settled:
            return settled
        self.state["layout:searched"] = boxes
        return {"cards": len(boxes)}

    def check_cards_laid_out(self, page, args):
        """The cards laid out anew after the *after* layout, and still: a view
        button's answer in. Whether the first two sit side by side or one
        under the other is noted, not asked."""
        boxes = page.evaluate(ALL_BOXES_JS, PROJECT_CARDS)
        if boxes == self.state.get(f"layout:{args['after']}"):
            return NotYet(f"the cards are laid out as they were {args['after']}")
        settled = self.settled(f"cards {args['view']}", boxes, held=0.6)
        if not settled:
            return settled
        self.state[f"layout:{args['view']}"] = boxes
        first = boxes[:2]
        side_by_side = len(first) == 2 and abs(first[0][1] - first[1][1]) < 2
        self.notes[f"{args['view']}_side_by_side"] = side_by_side
        return {"cards": len(boxes), "side_by_side": side_by_side}


class Jupyter(Common):
    """Import Jupyter notebook (STAND-IN for the file dialog: Playwright
    answers it with test_notebook.ipynb); the new card selected; Open
    dataflow, a Python Computation node per cell; File > Export as notebook."""

    name = "jupyter"
    take_seconds = 420.0
    windows = (("projects-and-files/jupyter", 20.0),)
    NOTEBOOK = "test_notebook"

    def setup(self, page, ctx) -> None:
        from ..utils import REPO_ROOT

        notebook = Path(REPO_ROOT) / "docs" / "examples" / "dataflows" / f"{self.NOTEBOOK}.ipynb"
        answer_file_dialogs(page, self, lambda: notebook)
        keep_downloads(page, self)
        projects_page(page, ctx)
        self.state["api"] = (ctx.backend, ctx.token)

    def record(self, d) -> None:
        d.click(T(MAIN_BUTTON.format("Import Jupyter notebook"), "Import Jupyter notebook"),
                name="STAND-IN file dialog: Import Jupyter notebook, test_notebook.ipynb chosen",
                wait={"check": "notebook_imported", "args": {"name": self.NOTEBOOK}, "limit": 180}, hold=HOLD_RESULT)
        d.click(T(f'{PROJECTS_SCROLL} [data-project-id="%%notebook%%"]', f"{self.NOTEBOOK}'s card"),
                name=f"select {self.NOTEBOOK}'s card", at=(0.5, 0.3), wait=("card_selected", {"role": "notebook"}),
                hold=HOLD_OPENED)
        d.click(T('button:text-is("Open dataflow")', "Open dataflow"), name="Open dataflow",
                wait={"check": "notebook_open", "args": {}, "limit": 120}, hold=HOLD_OPENED)
        self.menu(d, "File", "Export as notebook", name="File > Export as notebook",
                  wait={"check": "downloaded", "args": {"suffix": ".ipynb"}, "limit": 60})
        d.wait("no_toast", name="the toasts gone")

    def check_notebook_imported(self, page, args):
        """The dataflow the import made, named after the file, and its card
        listed, the cards still. The listing is asked once a second."""
        from ..utils import api_json

        found = self.ids.get("notebook")
        if not found:
            if time.monotonic() - self.state.get("asked", 0.0) < 1.0:
                return NotYet(f"no dataflow named {args['name']!r} at the last listing")
            self.state["asked"] = time.monotonic()
            backend, token = self.state["api"]
            named = [p["id"] for p in api_json(f"{backend}/api/projects", token, timeout=60)
                     if p.get("name") == args["name"]]
            if not named:
                return NotYet(f"no dataflow named {args['name']!r} yet")
            found = self.ids["notebook"] = named[0]
        if not page.evaluate(SHOWN_JS, f'{PROJECTS_SCROLL} [data-project-id="{found}"]'):
            return NotYet(f"its card ({found}) is not listed yet")
        settled = self.settled("cards", page.evaluate(ALL_BOXES_JS, PROJECT_CARDS), held=0.6)
        return {"id": found} if settled else settled

    def check_card_selected(self, page, args):
        got = page.evaluate(CARD_JS, self.ids[args["role"]])
        if not got or not got["pressed"] or not got["open"]:
            return NotYet(f"its card reads {got}")
        settled = self.settled("selected", got["open"], held=0.5)
        return got if settled else settled

    def check_notebook_open(self, page, args):
        """The imported dataflow's canvas, its nodes still."""
        got = page.evaluate(PAGE_JS)
        if got["path"] != f"/dataflow/{self.ids['notebook']}" or not got["rail"] or not got["nodes"]:
            return NotYet(f"the page reads {got}")
        settled = self.settled("opened", page.evaluate(NODE_BOXES_JS, got["nodes"]), held=0.8)
        if not settled:
            return settled
        self.notes["opened"] = {"nodes": len(got["nodes"]), "title": got["title"]}
        return {"nodes": len(got["nodes"]), "title": got["title"]}


class Notebook(Common):
    """Example 01 run (the run cut); the Canvas to Notebook view switch; the
    page wheeled down to the last chart; back to the canvas."""

    name = "notebook"
    take_seconds = 480.0
    windows = (("dataflows/notebook-view", 22.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        account(page, ctx)
        project = project_id(ctx, CHAINED)
        open_dataflow(page, ctx, project, CHAINED_NODES)
        frame(page, ctx, CHAINED_NODES)
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(RUN_ALL, "Run all"), name="Run all nodes", hold=REST)
        # Off the rail, whose tooltip would stay over the canvas while it runs.
        d.move(BARE, name="rest on the empty canvas while it runs", hold=REST)
        d.cut("nodes_done", name="the run, cut", args={"nodes": list(CHAINED_NODES)}, limit=300, hold=HOLD_OPENED)
        d.click(T(VIEW_SWITCH.format("notebook"), "Notebook view"), name="switch to the Notebook view", tooltip=True,
                wait="notebook_shown", hold=HOLD_OPENED)
        last = self.last_chart(d.page)
        self.notes["last_chart"] = last
        cell = T(node_box(last), "the last chart's cell")
        box = d.page.evaluate(NODE_BOXES_JS, [last])[0]
        height = d.page.evaluate("() => innerHeight")
        if box and box[1] + box[3] / 2 > height - 24:
            d.reveal(cell, name="wheel down to the last chart", hold=HOLD_OPENED)
        else:
            self.notes["last_chart_already_in_view"] = box
            d.move(cell, name="rest on the last chart", hold=HOLD_OPENED)
        d.click(T(VIEW_SWITCH.format("canvas"), "Canvas view"), name="back to the Canvas view", tooltip=True,
                wait="canvas_shown", hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    @staticmethod
    def last_chart(page) -> str:
        """The chart whose cell sits lowest in the notebook."""
        got = page.evaluate(NODES_JS, VEGA_TYPE) or {}
        charts = [n for n in got.get("nodes") or [] if n.get("box")]
        if not charts:
            raise TakeFailed(f"the notebook shows no chart's cell: {got}")
        return max(charts, key=lambda n: n["box"][1])["id"]

    def check_notebook_shown(self, page, args):
        if not page.evaluate(SHOWN_JS, NOTEBOOK_SCROLLER):
            return NotYet("the canvas is not in the Notebook view")
        settled = self.settled("cells", page.evaluate(NODE_BOXES_JS, list(CHAINED_NODES)), held=0.8)
        return {"cells": len(CHAINED_NODES)} if settled else settled

    def check_canvas_shown(self, page, args):
        if page.evaluate(SHOWN_JS, NOTEBOOK_SCROLLER):
            return NotYet("the canvas is still in the Notebook view")
        settled = self.settled("canvas", page.evaluate(NODE_BOXES_JS, list(CHAINED_NODES)), held=0.8)
        return {"nodes": len(CHAINED_NODES)} if settled else settled


class NodeCatalog(Common):
    """The Node Catalog drawer from the Node Catalog palette: search vega,
    Vega-Lite's card, Add to project, confirmed; its charts in the palette,
    each named by its tooltip."""

    name = "nodecatalog"
    take_seconds = 360.0
    windows = (("node-catalog/nodecatalog", 24.0),)
    DATAFLOW = "Charts"

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts

        project = account(page, ctx, dataflow=self.DATAFLOW)
        packages = (api_json(f"{ctx.backend}/api/packages/projects/{project}", ctx.token) or {}).get("packages") or []
        ctx.notes["packages_before"] = packages
        if VEGA_PKG in packages:
            # A dataflow may start with it; the scene adds it on camera.
            api_json(f"{ctx.backend}/api/packages/projects/{project}/{VEGA_PKG}", ctx.token, method="DELETE",
                     timeout=120)
            ctx.notes["vega_lite_taken_off_first"] = True
        self.state["api"] = (ctx.backend, ctx.token, project)
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        trigger = T(TRIGGER.format("packages"), "Node Catalog palette")
        d.click(trigger, name="open the Node Catalog palette", wait=("region_open", {"region": PACKAGES_REGION}),
                hold=HOLD_OPENED)
        d.click(T('#packages-palette button[aria-label^="Browse Node Catalog"]', "Browse Node Catalog +"),
                name="Browse Node Catalog", wait=("drawer_open", {"root": NODE_DRAWER}), hold=HOLD_OPENED)
        d.click(T(f'{NODE_DRAWER} input[type="search"]', "the Node Catalog's search"), name="click into the search",
                hold=REST)
        d.type("vega", name="search for vega", wait=("card_listed", {"root": NODE_DRAWER, "card": VEGA_CARD}),
               hold=HOLD_RESULT)
        d.move(T(VEGA_CARD, "Vega-Lite's card"), name="Vega-Lite's card", at=(0.55, 0.3), hold=HOLD_RESULT)
        d.click(T(f'{VEGA_CARD} button:text-is("Add to project")', "Add to project"), name="Add to project",
                wait="review_open", hold=HOLD_OPENED)
        d.click(T(REVIEW_ADD, "the review's Add to project"), name="confirm Add to project",
                wait={"check": "package_added", "args": {}, "limit": 120}, hold=HOLD_RESULT)
        # The card changes under the pointer: rest on the drawer's title first.
        d.move(T("#node-catalog-drawer-title", "the drawer's title"), name="rest on the drawer's title", hold=REST)
        d.click(T(f'{NODE_DRAWER} aside button[aria-label="Close Node Catalog drawer"]', "close the Node Catalog"),
                name="close the Node Catalog", wait=("drawer_closed", {"root": NODE_DRAWER}), hold=HOLD_RESULT)
        if not d.page.evaluate(SHOWN_JS, f'[role="region"][aria-label="{PACKAGES_REGION}"]'):
            self.notes["palette_closed_with_the_drawer"] = True
            d.click(trigger, name="open the Node Catalog palette again",
                    wait=("region_open", {"region": PACKAGES_REGION, "has": VEGA_ROW}), hold=HOLD_RESULT)
        rows = d.page.evaluate(TEMPLATES_JS, VEGA_PKG)
        if not rows:
            raise TakeFailed(f"the Node Catalog palette lists no {VEGA_PKG}")
        if not rows["open"]:
            d.click(T(f"{VEGA_ROW} summary span[data-tooltip]", "Vega-Lite in the palette", nth=0),
                    name="open Vega-Lite's charts in the palette", wait="templates_shown", hold=HOLD_RESULT)
            rows = d.page.evaluate(TEMPLATES_JS, VEGA_PKG)
        self.notes["templates"] = rows
        for template in rows["templates"][:3]:
            d.move(T(f'#packages-palette [data-pkg-template-id="{template["id"]}"] + button', template["label"]),
                   name=f"rest on {template['label']}", tooltip=template["label"], hold=HOLD_RESULT)
        d.click(trigger, name="close the Node Catalog palette", wait=("region_closed", {"region": PACKAGES_REGION}),
                hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_review_open(self, page, args):
        """The review before the add, still, its Add to project ready."""
        got = page.evaluate(REVIEW_JS)
        if not got or not got["ready"]:
            return NotYet(f"the review reads {got}")
        settled = self.settled("review", got["box"], held=0.3)
        return got if settled else settled

    def check_package_added(self, page, args):
        """Vega-Lite in the dataflow: the review gone, its card offering
        Remove from project, the dataflow's packages naming it."""
        from ..utils import api_json

        review, buttons = page.evaluate(REVIEW_JS), page.evaluate(BUTTONS_JS, VEGA_CARD) or []
        if review or "Remove from project" not in buttons:
            return NotYet(f"the review reads {review}; the card's buttons: {buttons}")
        backend, token, project = self.state["api"]
        packages = (api_json(f"{backend}/api/packages/projects/{project}", token) or {}).get("packages") or []
        if VEGA_PKG not in packages:
            return NotYet(f"the dataflow's packages: {packages}")
        return self.steady(page, "card", VEGA_CARD, held=0.3)

    def check_templates_shown(self, page, args):
        got = page.evaluate(TEMPLATES_JS, VEGA_PKG)
        if not got or not got["open"] or not got["templates"] or not all(t["shown"] for t in got["templates"]):
            return NotYet(f"Vega-Lite's row reads {got}")
        return self.steady(page, "palette", f'[role="region"][aria-label="{PACKAGES_REGION}"]', held=0.3)


class SaveLoad(Common):
    """Example 01: File > Save dataflow as (a file downloaded); File > New
    dataflow; File > Load dataflow (STAND-IN for the file dialog: Playwright
    answers it with the file just saved), the example back on the canvas."""

    name = "saveload"
    take_seconds = 360.0
    windows = (("projects-and-files/saveload", 22.0),)
    LOAD = "STAND-IN file dialog: File > Load dataflow, the saved file chosen"

    def setup(self, page, ctx) -> None:
        from ..utils import REPO_ROOT, dismiss_toasts
        from . import chrome

        # The saved file goes where the native dialog will find it, the home's
        # Downloads; the shipped example when no download came.
        self.state["folder"] = chrome.HOME / "Downloads"
        shipped = Path(REPO_ROOT) / "docs" / "examples" / "01-vega-lite-chained-transforms.json"
        keep_downloads(page, self)
        answer_file_dialogs(page, self, lambda: self.state.get("saved_file") or shipped)
        accept_dialogs(page, self)
        account(page, ctx)
        project = project_id(ctx, CHAINED)
        open_dataflow(page, ctx, project, CHAINED_NODES)
        frame(page, ctx, CHAINED_NODES)
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.menu(d, "File", "Save dataflow as", name="File > Save dataflow as, a file downloaded",
                  wait={"check": "downloaded", "args": {"suffix": ".json"}, "limit": 60})
        self.menu(d, "File", "New dataflow", name="File > New dataflow",
                  wait={"check": "new_dataflow_open", "args": {}, "limit": 60}, hold=HOLD_OPENED)
        self.menu(d, "File", "Load dataflow", name=self.LOAD,
                  wait={"check": "file_loaded", "args": {"nodes": list(CHAINED_NODES)}, "limit": 90}, hold=HOLD_OPENED)
        d.wait("no_toast", name="the toasts gone")

    def check_new_dataflow_open(self, page, args):
        """An empty new dataflow, no menu or dialog open (a question before
        leaving would be a finding)."""
        got = page.evaluate(PAGE_JS)
        if got["dialog"]:
            return NotYet(f"a dialog asks: {got['dialog']}")
        if got["path"] != "/dataflow/new" or not got["rail"] or got["nodes"] != [] or page.evaluate(OPEN_MENUS_JS):
            return NotYet(f"the page reads {got}")
        settled = self.settled("new", got, held=0.5)
        return got if settled else settled

    def check_file_loaded(self, page, args):
        """The file's nodes on the canvas, still; whether they kept the
        example's ids is noted."""
        got = page.evaluate(PAGE_JS)
        if got["dialog"]:
            return NotYet(f"a dialog asks: {got['dialog']}")
        nodes = got["nodes"] or []
        if len(nodes) < len(args["nodes"]):
            return NotYet(f"the canvas holds {len(nodes)} nodes, the file {len(args['nodes'])}, at {got['path']}")
        settled = self.settled("loaded", page.evaluate(NODE_BOXES_JS, nodes), held=0.6)
        if not settled:
            return settled
        loaded = {"nodes": len(nodes), "same_ids": sorted(nodes) == sorted(args["nodes"]), "path": got["path"]}
        self.notes["loaded"] = loaded
        return loaded


class Libraries(Common):
    """Stills only: File > Installed libraries."""

    name = "libraries"
    css = SCREEN_CSS
    video = False
    take_seconds = 240.0
    DATAFLOW = "Libraries"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        project = account(page, ctx, dataflow=self.DATAFLOW)
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.menu(d, "File", "Installed libraries", name="File > Installed libraries",
                  wait={"check": "libraries_listed", "args": {}, "limit": 60})
        d.still("node-catalog/libraries", {"window": MODAL}, name="still of the Installed libraries window",
                wait="no_toast")

    def check_libraries_listed(self, page, args):
        """The window's list in (rows, or the words that say there are
        none), the window still."""
        got = page.evaluate(LIBRARIES_JS)
        if not got or got["loading"] or not (got["rows"] or got["empty"]):
            return NotYet(f"the Installed libraries window reads {got}")
        settled = self.settled("window", got, held=0.5)
        if not settled:
            return settled
        self.notes["libraries"] = {"rows": got["rows"], "empty": got["empty"]}
        return got


class LinkedViews(Common):
    """Example 03: Run all nodes (the run cut); a stacked bar chart and a
    line chart drawn from the one table."""

    name = "linkedviews"
    take_seconds = 480.0
    windows = (("visualization/linked-charts", 14.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        account(page, ctx)
        project = project_id(ctx, LINKED)
        open_dataflow(page, ctx, project, LINKED_NODES)
        frame(page, ctx, LINKED_NODES)
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(RUN_ALL, "Run all"), name="Run all nodes", hold=REST)
        d.move(BARE, name="rest on the empty canvas while it runs", hold=REST)
        d.cut("nodes_done", name="the run, cut", args={"nodes": list(LINKED_NODES)}, limit=300)
        d.wait("charts_drawn", name="both charts drawn from the one table", args={"charts": list(LINKED_CHARTS)},
               hold=HOLD_OPENED + HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")


class Dashboard(Common):
    """Example 03, run off camera: both charts pinned; File > Save dataflow;
    Share (a still, Invite editors in it) > Open dashboard (STAND-IN: in the
    same tab); both charts drawn there; Open dataflow."""

    name = "dashboard"
    take_seconds = 540.0
    windows = (("dashboards/dashboard", 20.0),)
    OPEN = "STAND-IN same tab: Share > Open dashboard"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        page.add_init_script(script=SAME_TAB_SCRIPT)
        accept_dialogs(page, self)
        account(page, ctx)
        project = project_id(ctx, LINKED)
        open_dataflow(page, ctx, project, LINKED_NODES)
        run_all(page, [(chart, VEGA_TYPE) for chart in LINKED_CHARTS], timeout_ms=300000)
        frame(page, ctx, LINKED_NODES)
        self.state["api"] = (ctx.backend, ctx.token, project)
        self.state["saved_before"] = saved_versions(ctx.backend, ctx.token, project)
        dismiss_toasts(page)

    def record(self, d) -> None:
        for k, chart in enumerate(LINKED_CHARTS, start=1):
            # Icon-only, shown while the pointer is over its node: the driver
            # waits for its tooltip.
            d.click(T(f'{node_box(chart)} button[aria-label="Pin to dashboard"]', f"chart {k}'s Pin to dashboard"),
                    name=f"pin chart {k} to the dashboard", wait=("pinned", {"node": chart}), hold=HOLD_RESULT)
        # The dashboard draws what the saved dataflow holds.
        self.menu(d, "File", "Save dataflow", name="File > Save dataflow",
                  wait={"check": "saved_version", "args": {}, "limit": 60})
        d.click(T(MENU.format("Share"), "Share menu"), name="open the Share menu", wait="share_menu_ready", hold=REST)
        d.still("dashboards/share-menu", {"menu": SHARE_PANEL}, name="still of the Share menu, Invite editors in it",
                wait="no_toast", hold=HOLD_RESULT)
        d.click(T(base.menu_item("Open dashboard"), "Open dashboard"), name=self.OPEN,
                wait={"check": "dashboard_drawn", "args": {"charts": list(LINKED_CHARTS)}, "limit": 180},
                hold=HOLD_OPENED)
        d.click(T(OPEN_DATAFLOW_LINK, "Open dataflow"), name="Open dataflow",
                wait={"check": "dataflow_back", "args": {"nodes": list(LINKED_NODES)}, "limit": 120}, hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_pinned(self, page, args):
        unpin = f'{node_box(args["node"])} button[aria-label="Unpin from dashboard"]'
        if not page.evaluate(SHOWN_JS, unpin):
            return NotYet(f"{args['node']} offers no Unpin from dashboard")
        return self.steady(page, f"pin {args['node']}", unpin, held=0.2)

    def check_share_menu_ready(self, page, args):
        """The Share menu open alone, Open dashboard and Invite editors in
        it, its panel still."""
        got = page.evaluate(SHARE_JS) or {}
        text = got.get("text") or ""
        if not page.evaluate(MENU_JS, "Share") or "Open dashboard" not in text or "Invite editors" not in text:
            return NotYet(f"the Share menu reads {got}")
        settled = self.settled("share", got["box"], held=0.3)
        return got if settled else settled

    def check_dashboard_drawn(self, page, args):
        path = page.evaluate("() => location.pathname")
        if not path.startswith("/dashboard/"):
            return NotYet(f"the page is {path}")
        if not page.evaluate(SHOWN_JS, OPEN_DATAFLOW_LINK):
            return NotYet("the dashboard's Open dataflow shows no box")
        return self.charts_drawn(page, args["charts"], key="dashboard")

    def check_dataflow_back(self, page, args):
        got = page.evaluate(PAGE_JS)
        project = self.state["api"][2]
        if (got["path"] != f"/dataflow/{project}" or not got["rail"] or not got["nodes"]
                or set(args["nodes"]) - set(got["nodes"])):
            return NotYet(f"the page reads {got}")
        settled = self.settled("back", page.evaluate(NODE_BOXES_JS, list(args["nodes"])), held=0.6)
        return {"nodes": len(got["nodes"])} if settled else settled


class Interaction(Common):
    """interaction-vega-simple.json, run off camera: a still of its
    interaction connection; the pointer sweeps the chart's bars, and each
    turns red (the Data Pool marks its row) as it is hovered."""

    name = "interaction"
    take_seconds = 420.0
    DATAFLOW = "Hover the bars"
    NODES = ("loader", "pool", "vega")
    #: The bars left to right: the spec sorts them by value.
    BARS = ("Bob", "Dave", "Alice", "Eve", "Charlie")
    FIRST = "hover Bob's bar"
    windows = (("interactions/interaction-hover", 13.0, FIRST, None),)
    CHART = "#vegavega canvas"
    #: How far right of where the example puts it the chart goes, so the
    #: connections between the pool and the chart have room in the still.
    SPREAD_X = 150.0

    def setup(self, page, ctx) -> None:
        from ..utils import REPO_ROOT, api_json, dismiss_toasts
        from ..utils.node_drawings import VEGA_CANVAS_PROBE_JS

        account(page, ctx)
        path = Path(REPO_ROOT) / "docs" / "examples" / "dataflows" / "interaction-vega-simple.json"
        spec = json.loads(path.read_text(encoding="utf-8"))
        for one in spec["dataflow"]["nodes"]:
            if one["id"] == "vega":
                one["x"] = float(one["x"]) + self.SPREAD_X
        made = api_json(f"{ctx.backend}/api/testing/stub-project", ctx.token, method="POST",
                        payload={"username": ctx.username, "name": self.DATAFLOW, "spec": spec})
        ctx.notes["project"] = made["id"]
        open_dataflow(page, ctx, made["id"], self.NODES)
        run_all(page, [("loader", LOADER_TYPE), ("vega", VEGA_TYPE)], timeout_ms=180000)
        deadline = time.monotonic() + 60
        while True:
            info = page.evaluate(VEGA_CANVAS_PROBE_JS, "vegavega")
            if info and info.get("nonBlank"):
                break
            assert time.monotonic() < deadline, f"the bar chart drew nothing within 60 s: {info}"
            time.sleep(0.5)
        frame(page, ctx, ("pool", "vega"))
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.still("interactions/interaction-edge",
                {"edge": INTERACTION_EDGE, "pool": node_box("pool"), "chart": node_box("vega")},
                name="still of the interaction connection from the Data Pool to the chart", wait="no_toast")
        layout = d.page.evaluate(BAR_RUNS_JS, "vega")
        self.notes["bars"] = layout
        if not layout or len(layout["bars"]) != len(self.BARS):
            raise TakeFailed(f"the chart does not show five blue bars on one row: {layout}")
        kx, ky = layout["css"]["w"] / layout["w"], layout["css"]["h"] / layout["h"]
        for k, (x0, x1) in enumerate(layout["bars"]):
            at = (0, 0, round((x0 + x1 + 1) / 2 * kx, 1), round(layout["y"] * ky, 1))
            d.move(T(self.CHART, "the bar chart"), name=f"hover {self.BARS[k]}'s bar", at=at,
                   wait={"check": "bar_marked", "args": {"index": k, "bars": layout["bars"], "y": layout["y"]},
                         "limit": 20}, hold=HOLD_RESULT)

    def check_bar_marked(self, page, args):
        """The hovered bar red and no other, as two reads agree."""
        shares = page.evaluate(BAR_MARKS_JS, {"id": "vega", "bars": args["bars"], "y": args["y"]})
        if not shares:
            return NotYet("the chart shows no canvas")
        k = args["index"]
        others = [share for j, share in enumerate(shares) if j != k]
        if shares[k] < 0.6 or any(share >= 0.2 for share in others):
            return NotYet(f"the bars' red shares {shares}, bar {k + 1} hovered")
        settled = self.settled("marks", shares, held=0.2)
        return {"red": shares} if settled else settled


class Quickstart(Common):
    """A new dataflow, renamed with a drag and real keys; letters.csv dropped
    on the canvas (STAND-IN: a page drop event), a Data Loading node holding
    it on its Data box (a still); Play; its Code tab; a Vega-Lite tile dragged
    beside it, its spec typed as one line; a wire; Play draws a bar per
    letter. The spec is typed before the wire, which would fill an empty
    spec with the starter the chart offers its data."""

    name = "quickstart"
    take_seconds = 540.0
    NAME = "My first dataflow"
    DROP = "STAND-IN drop: letters.csv dropped on the canvas by a page event, not carried from a file window"
    PLAY_LOADER = "play the Data Loading node"
    windows = (("quick-start/file-drop", 17.0, None, DROP), ("quick-start/quickstart-chart", 18.0, PLAY_LOADER, None))
    SPEC = {"mark": "bar", "encoding": {"x": {"field": "letter", "type": "nominal"},
                                        "y": {"field": "count", "type": "quantitative"}}}
    #: The spec's inside, typed between the "{" and "}" an empty spec holds.
    #: Each quote and bracket Monaco closes by itself is typed over, so the
    #: text comes out as typed.
    SPEC_TEXT = ('"mark": "bar", "encoding": {"x": {"field": "letter", "type": "nominal"}, '
                 '"y": {"field": "count", "type": "quantitative"}}')
    #: The least and most room between the two nodes, in CSS pixels.
    GAP = (48.0, 120.0)

    def setup(self, page, ctx) -> None:
        projects_page(page, ctx)
        ctx.notes["warm_up"] = warm_sandbox(ctx)

    def record(self, d) -> None:
        d.click(T(NEW_DATAFLOW, "+ New Dataflow"), name="+ New Dataflow", wait="canvas_ready", hold=HOLD_OPENED)
        self.rename(d)
        at, expect = self.drop_point(d.page)
        d.wait("csv_dropped", name=self.DROP, args={"at": at, "expect": expect}, limit=90, hold=HOLD_OPENED)
        d.still("quick-start/data-loading", {"node": DATA_NODE}, name="still of the Data Loading node holding letters.csv",
                wait="no_toast")
        d.click(T(node("loader", PLAY), "the Data Loading node's Play"), name=self.PLAY_LOADER,
                wait={"check": "node_done", "args": {"role": "loader"}, "limit": 180}, hold=HOLD_OPENED)
        d.click(T(node("loader", TAB.format("code")), "its Code tab"), name="its Code tab",
                wait=("tab_active", {"role": "loader", "tab": "code"}), hold=HOLD_OPENED)
        self.chart_beside(d)
        self.type_spec(d)
        handles = d.page.evaluate(HANDLES_JS, {"source": self.ids["loader"], "target": self.ids["vega"]})
        self.notes["handles"] = handles
        if not handles["out"] or not handles["in"] or abs(handles["out"]["y"] - handles["in"]["y"]) > 6:
            raise TakeFailed(f"the Data Loading node's output and the chart's input are not on one row: {handles}")
        d.drag(T(node("loader", '.react-flow__handle[data-handleid="out"]'), "the Data Loading node's output"),
               T(node("vega", '.react-flow__handle[data-handleid="in"]'), "the chart's input"),
               name="draw a wire from the Data Loading node to the chart", how="pointer",
               wait=("wired", {"source": "loader", "target": "vega"}), hold=HOLD_RESULT)
        d.click(T(node("vega", PLAY), "the chart's Play"), name="play the chart",
                wait={"check": "chart_bars", "args": {"role": "vega", "bars": 5}, "limit": 120}, hold=HOLD_OPENED)
        d.wait("no_toast", name="the toasts gone")

    def rename(self, d) -> None:
        """The name clicked; the old name selected with a pointer drag along
        its text, right to left (no key selects it: the field opens with no
        selection); the new name typed; a click on the canvas keeps it."""
        d.click(T(TITLE_H1, "the dataflow's name"), name="click the dataflow's name", wait="title_editing", hold=REST)
        field = d.page.evaluate(TITLE_FIELD_JS, TITLE_INPUT)
        self.notes["name_field"] = field
        if not field or not field["value"]:
            raise TakeFailed(f"the name field reads {field}")
        if field["scroll"] or field["width"] > field["inner"]:
            self.notes["name_overflows_its_field"] = True
        mid = round(field["box"][3] / 2, 1)
        end = round(min(field["start"] + field["width"] + 3, field["box"][2] - 2), 1)
        start = round(max(field["start"] - 2, 1), 1)
        name_field = T(TITLE_INPUT, "the name field")
        d.drag(name_field, name_field, name="select the old name with a drag", at=(0, 0, end, mid),
               drop_at=(0, 0, start, mid), how="pointer", wait="title_selected", hold=REST)
        d.type(self.NAME, name="type the new name", wait=("title_typed", {"value": self.NAME}), hold=REST)
        d.click(BARE, name="click the empty canvas to keep the name", wait=("title_is", {"value": self.NAME}),
                hold=HOLD_RESULT)

    def drop_point(self, page):
        """Where the file is dropped, in the drop target's own pixels, and
        where that is on the page: right of the rail, under the title."""
        rail, title = page.evaluate(base.BOX_OF_JS, "#tools-menu"), page.evaluate(base.BOX_OF_JS, TITLE)
        target = page.evaluate(base.BOX_OF_JS, CANVAS_DROP_TARGET)
        if not (rail and title and target):
            raise TakeFailed(f"no rail, title or drop target to place the drop by: {rail}, {title}, {target}")
        left, top = rail[0] + rail[2] + 24, title[1] + title[3] + 24
        return [round(left - target[0], 1), round(top - target[1], 1)], [left, top]

    def chart_beside(self, d) -> None:
        """A Vega-Lite tile dragged from the Built-in palette to the right of
        the Data Loading node, at its top, as much room between them as the
        window gives (GAP); the palette closed; the chart's Grammar tab."""
        d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="open the Built-in palette", at=(0.5, 0.3),
                wait=("region_open", {"region": "Built-in palette", "has": VEGA_TILE}), hold=HOLD_RESULT)
        loader = d.page.evaluate(NODE_BOXES_JS, [self.ids["loader"]])[0]
        width = d.page.evaluate("() => innerWidth")
        room = width - 8 - (loader[0] + loader[2]) - loader[2]
        gap = max(self.GAP[0], min(self.GAP[1], room))
        if room < self.GAP[0]:
            self.notes["chart_runs_past_the_window"] = {"loader": loader, "room": room}
        drop = [round(loader[0] + loader[2] + gap, 1), loader[1]]
        pane = d.page.evaluate(base.BOX_OF_JS, PANE)
        d.drag(T(VEGA_TILE, "the Vega-Lite tile"), T(PANE, "the canvas"), name="drag a Vega-Lite chart beside it",
               drop_at=(0, 0, drop[0] - pane[0], drop[1] - pane[1]), how="dnd",
               wait={"check": "node_dropped", "limit": 30, "args": {"type": VEGA_TYPE, "role": "vega", "at": drop}})
        if d.page.evaluate(SHOWN_JS, '[role="region"][aria-label="Built-in palette"]'):
            d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="close the Built-in palette",
                    wait=("region_closed", {"region": "Built-in palette"}), hold=REST)
        tab = d.page.evaluate(TAB_JS, {"nodeId": self.ids["vega"], "tab": "grammar"})
        self.notes["chart_opens_on_grammar"] = bool(tab and tab["active"])
        if tab and not tab["active"]:
            d.click(T(node("vega", TAB.format("grammar")), "its Grammar tab"), name="its Grammar tab",
                    wait=("tab_active", {"role": "vega", "tab": "grammar"}), hold=REST)

    def type_spec(self, d) -> None:
        """A click between the braces of the chart's empty spec, then the
        spec typed as one line."""
        editor = d.page.evaluate(GRAMMAR_EDITOR_JS, self.ids["vega"])
        self.notes["spec_editor"] = editor
        if not editor or not editor["aim"] or editor["value"] not in ("{}", ""):
            raise TakeFailed(f"the chart's spec editor reads {editor}, not an empty spec")
        if not editor["inPane"] and editor["editors"] != 1:
            raise TakeFailed(f"the chart holds {editor['editors']} editors and none in its open tab")
        where = node("vega", ".tab-pane.active .monaco-editor" if editor["inPane"] else ".monaco-editor")
        text = self.SPEC_TEXT if editor["value"] == "{}" else "{" + self.SPEC_TEXT + "}"
        aim = editor["aim"]
        d.click(T(where, "its spec editor"), at=(0, 0, round(aim["x"], 1), round(aim["y"], 1)),
                name="click into its spec", hold=REST,
                wait=("spec_caret", {"role": "vega", "value": editor["value"], "column": aim["column"]}))
        d.type(text, rate=16.0, name="type its spec",
               wait={"check": "spec_is", "args": {"role": "vega", "spec": self.SPEC}, "limit": 20}, hold=HOLD_RESULT)

    def check_title_editing(self, page, args):
        got = page.evaluate(TITLE_FIELD_JS, TITLE_INPUT)
        if not got or not got["focus"]:
            return NotYet(f"the name field reads {got}")
        settled = self.settled("field", got["box"], held=0.2)
        return got if settled else settled

    def check_title_selected(self, page, args):
        got = page.evaluate(TITLE_FIELD_JS, TITLE_INPUT)
        if not got or not got["focus"] or got["selection"] != [0, len(got["value"])]:
            return NotYet(f"the name field reads {got}")
        return got

    def check_title_typed(self, page, args):
        value = page.evaluate(VALUE_JS, TITLE_INPUT)
        return value == args["value"] or NotYet(f"the name field holds {value!r}")

    def check_title_is(self, page, args):
        got = page.evaluate(PAGE_JS)
        if page.evaluate(SHOWN_JS, TITLE_INPUT) or got["title"] != args["value"]:
            return NotYet(f"the title reads {got['title']!r}")
        return {"title": got["title"]}

    def check_csv_dropped(self, page, args):
        """STAND-IN: letters.csv dropped once, as a page event, at *at* on the
        drop target; then the one Data Loading node it makes, its Data box
        holding Letters, still."""
        from .probe_file_window import CSV_NAME, CSV_TEXT

        if not self.state.get("dropped"):
            said = page.evaluate(DROP_FILE_JS, {"selector": CANVAS_DROP_TARGET, "name": CSV_NAME, "text": CSV_TEXT,
                                                "type": "text/csv", "at": args["at"]})
            self.state["dropped"] = said
            self.notes["stand_in_drop"] = said
            if said != "taken":
                raise TakeFailed(f"the canvas did not take the drop of {CSV_NAME}: {said}")
        got = page.evaluate(NODES_JS, LOADER_TYPE) or {}
        nodes = got.get("nodes") or []
        if len(nodes) != 1 or not nodes[0]["box"]:
            return NotYet(f"Data Loading nodes: {nodes}; the canvas's node types: {got.get('types')}")
        self.ids["loader"] = nodes[0]["id"]
        held = page.evaluate(DATA_BOX_JS, nodes[0]["id"])
        if not held or held["state"] != "set" or "Letters" not in held["text"]:
            return NotYet(f"its Data box reads {held}")
        box = self.steady(page, "loader", node("loader"), held=0.5)
        if not box:
            return box
        self.notes["loader_landed"] = {"box": box, "dropped_at": args.get("expect")}
        return {"id": nodes[0]["id"], "box": box}

    def check_spec_caret(self, page, args):
        got = page.evaluate(GRAMMAR_EDITOR_JS, self.ids[args["role"]])
        if not got or not got["focus"] or got["value"] != args["value"] or [got["line"], got["column"]] != [1, args["column"]]:
            return NotYet(f"its spec editor reads {got}")
        return {"line": got["line"], "column": got["column"]}

    def check_spec_is(self, page, args):
        """The spec as typed: the editor's text reads as JSON equal to it
        (Monaco may lay it out anew)."""
        got = page.evaluate(GRAMMAR_EDITOR_JS, self.ids[args["role"]]) or {}
        value = got.get("value")
        try:
            spec = json.loads(value or "")
        except ValueError:
            return NotYet(f"the editor holds {value!r}")
        if spec != args["spec"]:
            return NotYet(f"the editor holds {value!r}")
        return {"chars": len(value)}

    def check_chart_bars(self, page, args):
        """The chart drawn with a bar per letter, its canvas still."""
        node_id = self.ids[args["role"]]
        status = page.evaluate(STATUS_JS, node_id) or {}
        if status.get("status") == "error":
            raise TakeFailed(f"the chart's run ended in an error: {(status.get('error') or '')[:600]}")
        bars = page.evaluate(BAR_COUNT_JS, node_id)
        if not bars or bars["bars"] != args["bars"]:
            return NotYet(f"the chart shows {bars}; its status {status}")
        box = self.steady(page, "chart", f"#vega{node_id} canvas", held=0.3)
        return {"bars": bars, "box": box} if box else box


SCENES_A = {scene.name: scene for scene in (Signup, Projects, Jupyter, Notebook, NodeCatalog, SaveLoad, Libraries,
                                            LinkedViews, Dashboard, Interaction, Quickstart)}

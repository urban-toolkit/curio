"""The guide's scenes: for each, a setup off camera, the steps the camera
sees (through driver.Driver, each a real X event) and the named checks their
waits read, off camera.

* canvas (1280x752 CSS pixels): + New Dataflow; down the Tools panel, each
  button named by its tooltip; the Built-in palette, resting on each tile;
  the Agents palette, with the account's four agents already there; the
  File, View and Share menus, opened and closed with clicks.
* autark (1280x752): example 11 opened and run off camera, its load cut; the
  lowest bars of its height histogram brushed with a real pointer drag, and
  the map lighting those buildings.
* shadows (stills only, 1920x1200): example 24 opened and run off camera;
  each of its three maps (SCOUT's 3D buildings, the height mosaic and the
  summer shadow) framed by the app's own animated fit and taken as a 2x
  still with the box of its node.

Run 1, the pilot (1280x752 each, on a fresh account's saved dataflow):

* datacatalog: the Data Catalog palette's Browse Data Catalog; ACS
  Neighborhood Profile's card, found with the search; Add to project,
  confirmed; the dataset in the palette.
* build: the dataset dragged onto the canvas, a Data Loading node; a Python
  Computation tile dragged beside it, a wire drawn; its Functions list
  opened and its code typed with real keys; Play on each node; File > Save
  dataflow.
* lineage: build's dataflow made and saved off camera; the dataset's
  details on their Lineage tab, the Python node its consumer.
* agentcatalog: the Agent Catalog's In project tab with the four agents; one
  agent's details, down to its skills; Remove from project, then Add to
  project from Browse all.
* agentattach: build's dataflow made off camera; from the Agents palette,
  one agent dropped on the Python node, one on the wire, one on the canvas.

A node made on camera is named in a target by its role (``%%loader%%``),
which each take fills in with the id its own checks found.

What main's scenes did to open each example is kept (test_feature_tour_video.py:
the account's copy found through /api/projects, the dataflow's page opened,
Run All); every on-camera action goes through the driver.

The batch modules (scenes_a.py to scenes_d.py) import what they share from
here: the helpers, ``T``, menu_item and Scene. This module imports none of
them; registry.py registers every scene, these eight (OWN_SCENES) first.
"""

from __future__ import annotations

import json
import math
import re
import time
from io import BytesIO
from types import SimpleNamespace

from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, ROLE, TOASTS_JS, NotYet, TakeFailed, said
from .driver import target as T

SCREEN_CSS = (1280, 752)
STILL_CSS = (1920, 1200)

NEW_DATAFLOW = 'button:has-text("+ New Dataflow")'
TRIGGER = '#{}-palette button[aria-haspopup="true"]'
MENU = 'button[aria-label="{} menu"]'
#: The top bar's open menu's panel, which follows its button (HeaderMenu).
OPEN_MENU = 'button[aria-label$=" menu"][aria-expanded="true"] + div'
PROJECT_CARDS = '[data-curio-projects-scroll="true"] [data-project-id]'

#: ``() => [{id, label}]``: the Built-in palette's tiles a pointer can reach,
#: in the palette's order.
TILES_JS = r"""() => [...document.querySelectorAll('#builtin-palette [id^="tile-"]')].filter((el) => {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!hit && (hit === el || el.contains(hit));
}).map((el) => ({id: el.id, label: el.getAttribute('aria-label') || el.id}))"""

#: ``() => [{coord, name}]``: the Agents palette's rows, in its order.
AGENTS_JS = r"""() => [...document.querySelectorAll('#agents-palette [data-agent-coord]')].map((row) => {
    const meta = row.querySelector('button');
    const first = meta ? (meta.innerText || '').split('\n')[0].trim() : '';
    return {coord: row.getAttribute('data-agent-coord'), name: first || row.getAttribute('data-agent-coord')};
})"""

#: ``() => {...}``: what the canvas has once a new dataflow is up.
CANVAS_JS = r"""() => {
    const count = (sel) => {
        const el = document.querySelector(sel);
        return el ? parseInt(((el.textContent || '').match(/\d+/) || ['-1'])[0], 10) : -1;
    };
    return {path: location.pathname, rail: !!document.querySelector('#tools-menu'), flow: !!window.__curio_reactFlow,
            builtin: count('#builtin-palette button[aria-haspopup="true"]'),
            agents: count('#agents-palette button[aria-haspopup="true"]')};
}"""

#: ``(region) => {tiles, agents} | null``: the open palette named *region*.
PALETTE_JS = r"""(region) => {
    const panel = [...document.querySelectorAll('[role="region"]')].find((el) => el.getAttribute('aria-label') === region);
    if (!panel || !panel.getClientRects().length) return null;
    return {tiles: panel.querySelectorAll('[id^="tile-"]').length, agents: panel.querySelectorAll('[data-agent-coord]').length};
}"""

#: ``(label) => bool``: the top bar's menu *label* is open, its panel shown.
MENU_JS = r"""(label) => {
    const button = document.querySelector(`button[aria-label="${label} menu"]`);
    if (!button || button.getAttribute('aria-expanded') !== 'true') return false;
    const panel = document.getElementById(button.getAttribute('aria-controls') || '');
    return !!panel && panel.getClientRects().length > 0;
}"""

#: ``() => [labels]``: the top bar's menus that are open.
OPEN_MENUS_JS = r"""() => [...document.querySelectorAll('button[aria-expanded="true"]')]
    .map((b) => b.getAttribute('aria-label') || '').filter((label) => label.endsWith(' menu'))"""

#: ``({ids, box, maxZoom}) => {zoom} | {error}``: the canvas panned and
#: zoomed at once, off camera, so *ids* fill *box* (left, top, right, bottom
#: in CSS pixels), zoomed no further than *maxZoom*.
FRAME_JS = r"""({ids, box, maxZoom}) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return {error: 'no canvas'};
    const nodes = rf.getNodes().filter((n) => ids.includes(n.id));
    if (nodes.length !== ids.length) return {error: 'missing nodes', found: nodes.map((n) => n.id)};
    const w = (n) => n.width || (n.measured && n.measured.width) || 525;
    const h = (n) => n.height || (n.measured && n.measured.height) || 350;
    const x0 = Math.min(...nodes.map((n) => n.position.x)), y0 = Math.min(...nodes.map((n) => n.position.y));
    const x1 = Math.max(...nodes.map((n) => n.position.x + w(n))), y1 = Math.max(...nodes.map((n) => n.position.y + h(n)));
    const [left, top, right, bottom] = box;
    const zoom = Math.min((right - left) / (x1 - x0), (bottom - top) / (y1 - y0), maxZoom ?? Infinity);
    const pane = document.querySelector('.react-flow').getBoundingClientRect();
    rf.setViewport({
        x: left - pane.left + ((right - left) - (x1 - x0) * zoom) / 2 - x0 * zoom,
        y: top - pane.top + ((bottom - top) - (y1 - y0) * zoom) / 2 - y0 * zoom,
        zoom,
    }, {duration: 0});
    return {zoom};
}"""


#: ``(sel) => [x, y, w, h] | null``: the box of the first element *sel*
#: finds, to a tenth of a CSS pixel; null when it shows none.
BOX_OF_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const k = (v) => Math.round(v * 10) / 10;
    return [k(r.x), k(r.y), k(r.width), k(r.height)];
}"""

#: ``(sel) => bool``: the first element *sel* finds shows a box.
SHOWN_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
}"""

#: ``(type) => {nodes: [{id, box}], types}``: the canvas's nodes of *type*,
#: each with its box on screen, and the type of every node on the canvas.
#: Types are compared without their ``@<major>``, as the app's
#: ``unversionedNodeType`` compares them: a node dropped from a palette tile
#: carries it (``curio.builtin/python-computation@1``), one a dataset drop
#: makes does not.
NODES_JS = r"""(type) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return null;
    const bare = (t) => String(t || '').replace(/@\d+$/, '');
    const all = rf.getNodes();
    return {types: all.map((n) => (n.data && n.data.nodeType) || null),
            nodes: all.filter((n) => bare(n.data && n.data.nodeType) === bare(type)).map((n) => {
                const el = document.querySelector(`.react-flow__node[data-id="${n.id}"]`);
                const r = el ? el.getBoundingClientRect() : null;
                return {id: n.id, box: r && r.width ? [r.x, r.y, r.width, r.height] : null};
            })};
}"""

#: ``() => [{id, source, target, sourceHandle, targetHandle}]``: the
#: canvas's connections.
EDGES_JS = r"""() => (window.__curio_reactFlow ? window.__curio_reactFlow.getEdges() : [])
    .map((e) => ({id: e.id, source: e.source, target: e.target,
                  sourceHandle: e.sourceHandle || null, targetHandle: e.targetHandle || null}))"""

#: The wide, unseen path React Flow draws along connection *id*
#: (``.react-flow__edge-interaction``, BaseEdge in @reactflow/core 11), the
#: one a drop on the connection lands on (pickEdgeAtPoint).
WIRE_PATH = '.react-flow__edge[data-testid="rf__edge-{id}"] .react-flow__edge-interaction'

#: ``({id, path}) => {...} | {error}``: connection *id* as drawn, in CSS
#: pixels, read off its own *path* (WIRE_PATH): its two ends, its middle by length,
#: the midpoint of its ends, the centre of its box, the centres of the two
#: handles it joins, and the node whose box holds that centre, as a drop
#: tests a node before a connection (pickNodeAtPoint, in flow coordinates).
#: A bezier between a right and a left handle is symmetric about its middle,
#: so the four middles are one point.
WIRE_JS = r"""({id, path: selector}) => {
    const rf = window.__curio_reactFlow;
    const path = document.querySelector(selector);
    if (!rf || !path) return {error: 'no path', canvas: !!rf, selector};
    const total = path.getTotalLength(), ctm = path.getScreenCTM();
    if (!total || !ctm) return {error: 'an empty path', total};
    const k = (v) => Math.round(v * 10) / 10;
    const at = (length) => {
        const p = path.getPointAtLength(length);
        const s = new DOMPoint(p.x, p.y).matrixTransform(ctm);
        return {x: k(s.x), y: k(s.y)};
    };
    const start = at(0), end = at(total), middle = at(total / 2);
    const b = path.getBoundingClientRect();
    const centre = {x: k(b.x + b.width / 2), y: k(b.y + b.height / 2)};
    const flow = rf.screenToFlowPosition(centre);
    const holder = [...rf.getNodes()].reverse().find((n) => {
        const o = n.positionAbsolute ?? n.position;
        return o && flow.x >= o.x && flow.x <= o.x + (n.width ?? 0) && flow.y >= o.y && flow.y <= o.y + (n.height ?? 0);
    });
    const e = rf.getEdges().find((one) => one.id === id) || {};
    const handle = (node, handleId) => {
        const el = document.querySelector(`.react-flow__node[data-id="${node}"] .react-flow__handle[data-handleid="${handleId}"]`);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {id: handleId, x: k(r.x + r.width / 2), y: k(r.y + r.height / 2)};
    };
    return {start, end, middle, endsMiddle: {x: k((start.x + end.x) / 2), y: k((start.y + end.y) / 2)},
            centre, box: [k(b.x), k(b.y), k(b.width), k(b.height)], inNode: holder ? holder.id : null,
            handles: {out: handle(e.source, e.sourceHandle || 'out'), in: handle(e.target, e.targetHandle || 'in')}};
}"""

#: ``({nodeId, name}) => value``: what the node's dataset widget *name* holds.
WIDGET_JS = r"""({nodeId, name}) => {
    const node = (window.__curio_reactFlow ? window.__curio_reactFlow.getNodes() : []).find((n) => n.id === nodeId);
    if (!node) return null;
    const widget = (node.data.widgets || []).find((w) => w && w.name === name);
    return widget ? (widget.value ?? widget.default ?? null) : null;
}"""

#: ``(nodeId) => {value, focus} | null``: the node's code editor, its text
#: and whether it has the keyboard.
EDITOR_JS = r"""(nodeId) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const editorEl = nodeEl && nodeEl.querySelector('.monaco-editor');
    if (!editorEl) return null;
    const editors = (window.monaco && window.monaco.editor && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl.contains(e.getDomNode()));
    return editor ? {value: editor.getValue(), focus: editor.hasTextFocus()} : null;
}"""

#: ``(nodeId) => {status, error} | null``: idle, running, done or error, and
#: the failure's text when it failed.
STATUS_JS = r"""(nodeId) => {
    const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"] [data-curio-node-status]`);
    return el ? {status: el.getAttribute('data-curio-node-status'), error: el.getAttribute('data-curio-node-error')} : null;
}"""

#: ``(nodeId) => {code, active} | null``: the node's Code tab, if it has tabs.
CODE_TAB_JS = r"""(nodeId) => {
    const tab = document.querySelector(`.react-flow__node[data-id="${nodeId}"] .nav-link[data-rr-ui-event-key="code"]`);
    return tab ? {active: tab.classList.contains('active')} : null;
}"""

#: ``({source, target}) => {out, in}``: the centres of *source*'s output
#: handle and *target*'s input handle.
HANDLES_JS = r"""({source, target}) => {
    const centre = (id, handle) => {
        const el = document.querySelector(`.react-flow__node[data-id="${id}"] .react-flow__handle[data-handleid="${handle}"]`);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {x: r.x + r.width / 2, y: r.y + r.height / 2};
    };
    return {out: centre(source, 'out'), in: centre(target, 'in')};
}"""

#: ``(nodeId) => {dx, dy, there} | {none} | null``: of the points on a grid
#: over the node, the one nearest its middle where nothing inside the node
#: takes a drop or a press of its own (its code editor, a field, a button, a
#: handle), as an offset from the node's top-left; else what the grid met.
#: The node's own wrapper does not count: React Flow gives a focusable node
#: ``role="button"`` (NodeWrapper in @reactflow/core 11).
QUIET_POINT_JS = r"""(nodeId) => {
    const node = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    if (!node) return null;
    const r = node.getBoundingClientRect();
    const loud = '.monaco-editor, input, textarea, select, button, a, [contenteditable="true"], [role="button"], .react-flow__handle';
    const name = (e) => e.tagName.toLowerCase() + '.' + [...e.classList].join('.');
    let best = null, points = 0, elsewhere = 0;
    const met = {};
    for (let y = r.top + 8; y <= r.bottom - 8; y += 6) {
        for (let x = r.left + 8; x <= r.right - 8; x += 6) {
            points += 1;
            const el = document.elementFromPoint(x, y);
            if (!el || el.closest('.react-flow__node') !== node) { elsewhere += 1; continue; }
            const own = el.closest(loud);
            if (own && own !== node && node.contains(own)) {
                const key = name(own).slice(0, 60);
                met[key] = (met[key] || 0) + 1;
                continue;
            }
            const d = Math.hypot(x - (r.left + r.width / 2), y - (r.top + r.height / 2));
            if (!best || d < best.d) best = {x, y, d, there: name(el)};
        }
    }
    if (!best) return {none: {box: [r.x, r.y, r.width, r.height], points, elsewhere, loud: met}};
    return {dx: best.x - r.left, dy: best.y - r.top, there: best.there};
}"""

#: ``({zoom}) => viewport``: the canvas zoomed to *zoom* at once, off camera.
ZOOM_JS = r"""({zoom}) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return {error: 'no canvas'};
    rf.setViewport({x: 0, y: 0, zoom}, {duration: 0});
    return rf.getViewport();
}"""

#: ``(root) => {...} | null``: a catalog drawer: whether it is hidden or
#: presented, its panel's box and how many cards it lists.
DRAWER_JS = r"""(root) => {
    const el = document.querySelector(root);
    if (!el) return null;
    const aside = el.querySelector('aside');
    const r = aside ? aside.getBoundingClientRect() : null;
    return {hidden: el.getAttribute('aria-hidden') === 'true',
            presented: !!(aside && aside.hasAttribute('data-curio-open-drawer')),
            box: r ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null,
            cards: el.querySelectorAll('article:not([role="status"])').length};
}"""

#: ``(label) => {box, disabled} | null``: the dialog whose button says
#: *label*, never the drawer's button of that name behind it.
CONFIRM_JS = r"""(label) => {
    for (const shell of document.querySelectorAll('[data-curio-modal-shell="true"]')) {
        const button = [...shell.querySelectorAll('button')].find((b) => (b.innerText || '').trim() === label);
        if (button) {
            const r = shell.getBoundingClientRect();
            return {box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)], disabled: button.disabled};
        }
    }
    return null;
}"""

#: ``() => n``: the dialogs open.
MODALS_JS = r"""() => document.querySelectorAll('[data-curio-modal-shell="true"]').length"""

#: ``(sel) => [text] | null``: the trimmed text of each button inside the
#: first element *sel* finds.
BUTTONS_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    return el ? [...el.querySelectorAll('button')].map((b) => (b.innerText || '').trim()) : null;
}"""

#: ``(root) => {scope, coords}``: an Agent Catalog drawer's pressed scope tab
#: and the agents its cards list, in order.
AGENT_CARDS_JS = r"""(root) => {
    const el = document.querySelector(root);
    if (!el) return null;
    const pressed = el.querySelector('nav[aria-label="Agent catalog scopes"] button[aria-pressed="true"]');
    return {scope: pressed ? (pressed.innerText || '').replace(/\d+/g, '').trim() : null,
            coords: [...el.querySelectorAll('article[data-agent-coord]')].map((a) => a.getAttribute('data-agent-coord'))};
}"""

#: ``() => {modal, skills} | null``: the agent details' box and its Skills
#: section's.
SKILLS_JS = r"""() => {
    const skills = document.querySelector('[data-curio-modal-shell="true"] [data-curio-agent-skills="true"]');
    if (!skills) return null;
    const modal = skills.closest('[data-curio-modal-shell="true"]');
    const box = (el) => { const r = el.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height}; };
    return {modal: box(modal), skills: box(skills)};
}"""

#: ``() => {...} | null``: a dataset's Lineage tab: its text, its "Consumed
#: by (n)" label's count (read from its words as written: innerText follows
#: the label's text-transform, uppercase) and the rows under it, each an
#: article (DownstreamUsageCards), by its node's name, its words and the
#: status pill it shows beside them (none while the node is current); its
#: box, and the boxes of what shows a path on this machine (blurred in the
#: clip).
LINEAGE_JS = r"""() => {
    const section = document.querySelector('section[aria-label="Dataset content"]');
    if (!section) return null;
    const r = section.getBoundingClientRect();
    const words = (el) => (el ? el.textContent || '' : '').replace(/\s+/g, ' ').trim();
    const label = [...section.querySelectorAll('p')].find((p) => /^consumed by \(\d+\)$/i.test(words(p)));
    const rows = [];
    for (let el = label ? label.nextElementSibling : null; el && el.tagName === 'ARTICLE'; el = el.nextElementSibling) {
        rows.push({name: words(el.querySelector('strong')), text: words(el),
                   pills: [...el.querySelectorAll(':scope > span')].map(words)});
    }
    const info = document.querySelector('aside[aria-label="Dataset info"]');
    const path = /(^|\s)(\/|~\/|[A-Za-z]:\\)\S+/;
    const shown = info ? [...info.querySelectorAll('p[data-tooltip], p, dd, span, code')].filter((el) =>
        el.matches('p[data-tooltip]') || (el.children.length === 0 && path.test(el.textContent || ''))) : [];
    const paths = [...new Set(shown)].map((el) => el.getBoundingClientRect()).filter((b) => b.width > 0 && b.height > 0)
        .map((b) => ({x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height)}));
    return {text: (section.innerText || '').slice(0, 3000), box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
            label: label ? words(label) : null, count: label ? Number(words(label).match(/\d+/)[0]) : null,
            consumers: rows, paths};
}"""

#: ``({x, y}) => testid | element``: the connection at the point, by its
#: data-testid (``rf__edge-<id>``), or what is there instead.
EDGE_AT_JS = r"""({x, y}) => {
    const el = document.elementFromPoint(x, y);
    const edge = el && el.closest('.react-flow__edge');
    return edge ? edge.getAttribute('data-testid') : (el ? el.tagName.toLowerCase() + '.' + [...el.classList].join('.') : null);
}"""

#: ``() => state | null``: what the top bar's save icon reads.
SAVE_STATE_JS = r"""() => {
    const el = document.querySelector('[data-curio-save-state]');
    return el ? el.getAttribute('data-curio-save-state') : null;
}"""

#: ``(text) => bool``: a toast saying *text* is on screen.
TOAST_SAYS_JS = r"""(text) => [...document.querySelectorAll('[aria-label="Notifications"] .toast')]
    .some((el) => el.getClientRects().length > 0 && (el.innerText || '').includes(text))"""


def fill(selector: str, ids: dict) -> str:
    """*selector* with each ``%%role%%`` the id of that role's node."""
    return ROLE.sub(lambda m: str(ids.get(m.group(1), m.group(0))), selector)


def node_box(node_id: str) -> str:
    return f'.react-flow__node[data-id="{node_id}"]'


def sign_in(page, ctx, *, name: str = "Ada Urbanist") -> None:
    """A fresh account, signed in through the harness's stub login."""
    from ..utils import stub_db_login

    login = stub_db_login(page, ctx.frontend, ctx.backend, username=ctx.username, name=name)
    ctx.token = login["token"]
    ctx.notes["user"] = (login.get("user") or {}).get("username")


def listing(ctx, *, need: str | None = None, limit: float = 180.0) -> list:
    """The account's dataflows once two listings 3 s apart agree (and name
    *need*): the first listing seeds the example copies, which come in over
    the next ones."""
    from ..utils import api_json

    deadline = time.monotonic() + limit
    previous = None
    while True:
        listed = api_json(f"{ctx.backend}/api/projects", ctx.token, timeout=120)
        names = sorted(p.get("name") or "" for p in listed)
        if names == previous and (need is None or need in names):
            return listed
        if time.monotonic() > deadline:
            raise AssertionError(f"the account's dataflows did not settle within {limit:.0f} s"
                                 + (f" with {need!r}" if need else "") + f": {names}")
        previous = names
        time.sleep(3)


def project_id(ctx, name: str) -> str:
    found = [p["id"] for p in listing(ctx, need=name) if p.get("name") == name]
    ctx.notes["project"] = found[0]
    return found[0]


def open_dataflow(page, ctx, project: str, node_ids) -> None:
    """The dataflow's page, its nodes there and its dataflow open."""
    from ..utils import node_locator
    from ..utils.capture_waits import _wait_for_webfont, wait_for_dataflow_open

    page.goto(f"{ctx.frontend}/dataflow/{project}", wait_until="load")
    page.locator("#tools-menu").wait_for(state="visible", timeout=60000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=60000)
    for node_id in node_ids:
        node_locator(page, node_id).wait_for(state="attached", timeout=60000)
    wait_for_dataflow_open(page)
    _wait_for_webfont(page)


def run_all(page, settle, *, timeout_ms: int) -> None:
    """Run All, off camera, and each of *settle* ((node, type)) done."""
    from ..utils import run_all_and_wait, wait_for_node_done

    run_all_and_wait(page, timeout_ms=timeout_ms)
    for node_id, node_type in settle:
        wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=timeout_ms)


def steady_count(page, selector: str, *, seconds: float = 1.5, limit: float = 30.0) -> int:
    """How many elements *selector* finds, once that has held *seconds*."""
    deadline = time.monotonic() + limit
    count, since = page.locator(selector).count(), time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.25)
        now = page.locator(selector).count()
        if now != count:
            count, since = now, time.monotonic()
        elif time.monotonic() - since >= seconds:
            break
    return count


# --- what the batch modules share ---------------------------------------------


def safe_username(ctx) -> None:
    """The take's account name made one the backend takes: letters, digits
    and underscores, 32 at most, the take's number kept last so that two
    takes never share an account. A take's account is named after its scene
    (takes.py: ``guide<scene><take>``), which a scene name with hyphens makes
    too long and gives characters an account's name may not hold."""
    name = re.sub(r"[^A-Za-z0-9_]", "", ctx.username)
    ctx.username = name if len(name) <= 32 else name[:31] + name[-1]


def frame(page, ids, box, *, max_zoom: float = 1.0) -> dict:
    """Off camera: the canvas panned and zoomed at once so *ids* fill *box*
    (left, top, right, bottom in CSS pixels), zoomed no further than
    *max_zoom*, as autark frames its nodes. FRAME_JS's answer, its zoom in
    ``zoom``."""
    from ..utils import settled_viewport

    framed = page.evaluate(FRAME_JS, {"ids": list(ids), "box": list(box), "maxZoom": max_zoom})
    assert not framed.get("error"), f"the nodes could not be framed: {framed}"
    settled_viewport(page)
    return framed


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

DEV = "https://dev.urbantk.org"
#: The take points every page of its browser at the job's backend
#: (``window.__CURIO_BACKEND_URL__``, which the page reads first); dev's own
#: page must read dev's. An init script for a scene that opens dev.
DEV_READS_DEV = """\
if (location.hostname === 'dev.urbantk.org') {
    try { delete window.__CURIO_BACKEND_URL__; } catch (e) { window.__CURIO_BACKEND_URL__ = undefined; }
}"""


# --- run 1: the Data Catalog, a dataflow built, its lineage, the agents ------

DATASET = "data.utk.acs-neighborhood-profile"
DATASET_TITLE = "ACS Neighborhood Profile"
DATAFLOW = "Neighborhood income"
LOADER_TYPE = "curio.builtin/data-loading"
PYTHON_TYPE = "curio.builtin/python-computation"
#: What build types into its Python node, and what the scenes that start from
#: build's dataflow give that node off camera. A Return ends a line only after
#: a bracket, where Monaco's word suggestions, which a Return would take, are
#: closed.
CODE = 'df = input_0.copy()\ndf["income_k"] = (df["median_income"] / 1000)\nreturn df.round(1)'
#: How long a node played off camera may run: a cold sandbox's first run.
PLAY_LIMIT_MS = 120000
PANE = ".react-flow__pane"
DATASET_ROW = f'#datasets-palette [data-dataset-id="{DATASET}"]'
DATASET_GRIP = f'{DATASET_ROW} > div[draggable="true"]'
PYTHON_TILE = "#tile-python-computation"
DATA_DRAWER = '[data-curio-dataset-catalog-drawer="true"]'
DATASET_CARD = f'{DATA_DRAWER} article[data-dataset-id="{DATASET}"]:not([role="status"])'
AGENT_DRAWER = '[data-curio-agent-catalog-drawer="true"]'
MODAL = '[data-curio-modal-shell="true"]'
CATALOGS = '[role="group"][aria-label="Catalogs"] button[aria-label="{}"]'
PLAY = 'svg[aria-label^="Run this node"]'
#: Build's two nodes: their size at zoom 1, the room between them, the
#: largest zoom they are shown at, and how far from where it was let go a
#: dropped node may land (a grid's snap).
NODE_W, NODE_H, GAP, MAX_ZOOM, DROP_SLACK = 525.0, 350.0, 150.0, 0.92, 24.0
#: The agents agentattach drops, by where, each the first of its list that
#: attaches there (the catalog's hooks), as the 1x tour chose them.
ATTACH_PREFERENCES = (("node", ("agent.curio.researcher@1",)),
                      ("connection", ("agent.curio.node-builder@1",)),
                      ("canvas", ("agent.curio.dataflow-builder@1",)))


def node(role: str, inside: str = "") -> str:
    """The node of *role* (its id filled in by each take), or *inside* it."""
    return f'.react-flow__node[data-id="%%{role}%%"]' + (f" {inside}" if inside else "")


def confirm(label: str) -> str:
    """The open dialog's button *label*: ConfirmDialog's buttons hold their
    label as their own text, which ``:text-is`` reads."""
    return f'{MODAL} button:text-is("{label}")'


def menu_item(label: str) -> str:
    """The open top-bar menu's item (File, View, Share) whose accessible name
    is *label* exactly: a button, as ``page.get_by_role("button", name=label,
    exact=True)`` finds it, or a link, as Share > Open dashboard is. An item
    holds its label in a span beside its icon, so ``button:text-is``, which
    reads an element's own text, misses it. The two are joined as
    ``Locator.or_`` joins two locators, whose second selector is read from
    the page, so each names the open menu. A step's target is
    ``T(menu_item(label), label)``."""
    name = label.replace("\\", "\\\\").replace('"', '\\"')
    button = f'{OPEN_MENU} >> internal:role=button[name="{name}"s]'
    link = f'{OPEN_MENU} >> internal:role=link[name="{name}"s]'
    return f"{button} >> internal:or={json.dumps(link)}"


def menu(d, label: str, item: str, *, name: str | None = None, wait=None, hold: float = HOLD_RESULT):
    """*item* of the top bar's *label* menu, with two clicks, as build opens
    its File menu: the menu, then the item menu_item finds."""
    d.click(T(MENU.format(label), f"{label} menu"), name=f"open the {label} menu",
            wait=("menu_open", {"label": label}), hold=HOLD_OPENED)
    return d.click(T(menu_item(item), item), name=name or f"{label} > {item}", wait=wait, hold=hold)


def account(page, ctx, *, dataflow: str | None = None, dataset: bool = False) -> str | None:
    """A fresh account signed in, the copies of the examples its first sign-in
    seeds settled (they load the server while they come in), and its four
    agents there; with *dataflow*, a saved empty dataflow of that name, the
    agents in it as every save puts them, and its id; with *dataset*, ACS
    Neighborhood Profile added to it."""
    from ..utils import api_json

    sign_in(page, ctx)
    ctx.notes["dataflows"] = len(listing(ctx))
    deadline = time.monotonic() + 60
    while True:
        agents = (api_json(f"{ctx.backend}/api/agents/imports", ctx.token) or {}).get("agents") or []
        if len(agents) >= 4:
            break
        assert time.monotonic() < deadline, f"the account has {len(agents)} agents, not the four every account starts with"
        time.sleep(1)
    if dataflow is None:
        return None
    made = api_json(f"{ctx.backend}/api/testing/stub-project", ctx.token, method="POST",
                    payload={"username": ctx.username, "name": dataflow})
    project = made["id"]
    ctx.notes["project"] = project
    if dataset:
        api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                 payload={"datasetId": DATASET}, timeout=120)
    return project


def warm_sandbox(ctx) -> dict:
    """One small run of node code through the backend, off camera, so the
    first Play on camera does not pay for the sandbox's first run."""
    from ..utils import api_json

    t0 = time.monotonic()
    try:
        api_json(f"{ctx.backend}/processPythonCode", ctx.token, method="POST",
                 payload={"code": "return 1\n", "nodeType": PYTHON_TYPE, "nodeId": "guide-warm-up"}, timeout=180)
        return {"seconds": round(time.monotonic() - t0, 1)}
    except Exception as exc:  # a warm-up that fails only leaves the sandbox cold
        return {"seconds": round(time.monotonic() - t0, 1), "error": repr(exc)[:300]}


def still_box(page, selector: str, *, limit: float = 10.0) -> dict:
    """*selector*'s box once two reads 0.2 s apart agree."""
    deadline = time.monotonic() + limit
    last = None
    while True:
        box = page.evaluate(BOX_OF_JS, selector)
        if box is not None and box == last:
            return {"x": box[0], "y": box[1], "width": box[2], "height": box[3]}
        assert time.monotonic() < deadline, f"{selector} did not hold still within {limit:.0f} s: {box}"
        last = box
        time.sleep(0.2)


def lay_out(page) -> dict:
    """Where build's two nodes go, read off camera on the open dataflow, in
    CSS pixels: the loader just below the Data Catalog palette's panel
    (opened, measured and closed again), the Python node GAP to its right,
    both as large as the window holds, and the canvas zoomed to that size, at
    once. Lineage and agentattach make build's dataflow at the same places."""
    from ..utils import close_tools_palette, open_tools_palette, settled_viewport

    open_tools_palette(page, "datasets")
    page.locator(DATASET_ROW).wait_for(state="visible", timeout=30000)
    panel = still_box(page, '[role="region"][aria-label="Dataset palette"]')
    close_tools_palette(page, "datasets")
    pane = still_box(page, PANE)
    left, top = panel["x"] + 14, panel["y"] + panel["height"] + 24
    right, bottom = pane["x"] + pane["width"] - 16, pane["y"] + pane["height"] - 12
    zoom = round(min(MAX_ZOOM, (right - left - GAP) / (2 * NODE_W), (bottom - top) / NODE_H), 3)
    assert zoom >= 0.55, f"build's two nodes would be shown at zoom {zoom}: panel {panel}, pane {pane}"
    viewport = page.evaluate(ZOOM_JS, {"zoom": zoom})
    assert not viewport.get("error"), f"the canvas could not be zoomed: {viewport}"
    settled_viewport(page)
    return {"zoom": zoom, "pane": [pane["x"], pane["y"]], "panel": panel, "loader": [left, top],
            "python": [round(left + NODE_W * zoom + GAP, 1), top]}


def build_off_camera(page, scene, layout: dict, *, played: bool = False) -> None:
    """Build's dataflow made off camera where build makes it on camera: ACS
    Neighborhood Profile's loader and a Python Computation at build's two
    places, wired, the Python node holding CODE, and saved; their ids in
    scene.ids. *played*: the loader, then the Python node, played once it is
    saved, so neither is stale (a code change marks a node stale, and the
    Data Catalog's lineage, which reads the canvas, shows a Stale pill on
    its row until it runs); after the save, so nothing the save brings back
    marks it stale again. Through the e2e suite's helpers, as setup may."""
    from ..utils import (close_tools_palette, connect_nodes, dismiss_toasts, drag_builtin_to_canvas, drag_to_canvas,
                         open_tools_palette, run_node_and_wait, save_dataflow, set_node_code)
    from ..utils.canvas_authoring import CANVAS_DROP_TARGET

    drop = page.locator(CANVAS_DROP_TARGET).bounding_box()

    def at(point):
        return (point[0] - drop["x"], point[1] - drop["y"])

    open_tools_palette(page, "datasets")
    loader = drag_to_canvas(page, page.locator(DATASET_GRIP), at=at(layout["loader"]))
    close_tools_palette(page, "datasets")
    python = drag_builtin_to_canvas(page, PYTHON_TILE, at=at(layout["python"]))
    connect_nodes(page, loader, python)
    edges = [e for e in page.evaluate(EDGES_JS) if e["source"] == loader and e["target"] == python]
    assert len(edges) == 1, f"the loader and the Python node are wired by {edges}"
    set_node_code(page, python, CODE)
    save_dataflow(page)
    if played:
        run_node_and_wait(page, loader, node_type=LOADER_TYPE, timeout_ms=PLAY_LIMIT_MS)
        run_node_and_wait(page, python, node_type=PYTHON_TYPE, timeout_ms=PLAY_LIMIT_MS)
    dismiss_toasts(page)
    scene.ids.update(loader=loader, python=python, edge=edges[0]["id"])


class Scene:
    """One scene. A fresh instance serves each take, so what its checks keep
    (``self.state``) is that take's."""

    name = ""
    css = SCREEN_CSS
    video = True
    #: The least time a take needs, setup and scores included: a take is not
    #: begun with less left of the run's time.
    take_seconds = 300.0
    start = BARE
    #: The guide's clips cut from a take, as the plan's "Cut into" column
    #: names them: (clip, planned seconds) for the whole take, or (clip,
    #: seconds, the step it starts at, the step it ends with). take.json
    #: gives each as measured (takes.windows).
    windows: tuple = ()
    #: Whether the scene's setup resets the stack's database, every account
    #: (signup): such a scene runs after every other scene of its run
    #: (registry.py orders it last).
    resets_stack = False

    def __init__(self):
        self.state: dict = {}
        self.notes: dict = {}
        #: The nodes this take made, by role: what ``%%role%%`` in a target's
        #: selector stands for (driver.Driver.selector_of).
        self.ids: dict = {}

    def steady(self, page, key: str, selector: str, *, held: float = 0.0):
        """*selector*'s box once reads a poll apart have agreed for *held*
        seconds (two reads at least), else a NotYet saying how it stands: a
        drawer that slides in or a node that grows is not aimed at yet."""
        box = page.evaluate(BOX_OF_JS, fill(selector, self.ids))
        t = time.monotonic()
        last = self.state.get(f"box:{key}")
        same = last is not None and box is not None and last[0] == box and t - last[2] < 0.3
        since = last[1] if same else t
        self.state[f"box:{key}"] = (box, since, t)
        if same and t - since >= held:
            return box
        if box is None:
            why = "shows no box"
        elif last is None:
            why = f"box {box} at its first read"
        elif last[0] != box:
            why = f"box {box}, {last[0]} at the read {t - last[2]:.2f} s before"
        elif not same:
            why = f"box {box}, its read before {t - last[2]:.2f} s ago"
        else:
            why = f"box {box} held {t - since:.2f} s of {held:g}"
        return NotYet(f"{key} ({selector}): {why}")

    def setup(self, page, ctx) -> None:
        raise NotImplementedError

    def record(self, d) -> None:
        raise NotImplementedError

    def check(self, name: str, page, args: dict):
        fn = getattr(self, f"check_{name}", None)
        if fn is None:
            raise TakeFailed(f"the {self.name} scene has no check {name!r}")
        return fn(page, args or {})

    # Checks the scenes share, each truthy once its state holds and is still,
    # else a NotYet saying what it saw.

    def check_region_open(self, page, args):
        """The tool palette *region* shows, still, with *has* in it."""
        if args.get("has") and not page.evaluate(SHOWN_JS, fill(args["has"], self.ids)):
            return NotYet(f"{args['has']} shows no box")
        return self.steady(page, f"region {args['region']}", f'[role="region"][aria-label="{args["region"]}"]')

    def check_region_closed(self, page, args):
        return not page.evaluate(SHOWN_JS, f'[role="region"][aria-label="{args["region"]}"]') or NotYet(
            f"the {args['region']} still shows")

    def check_drawer_open(self, page, args):
        """The catalog drawer *root* presented, its panel still, listing at
        least *cards* cards."""
        got = page.evaluate(DRAWER_JS, args["root"])
        if not got or got["hidden"] or not got["presented"] or got["cards"] < args.get("cards", 1):
            return NotYet(f"the drawer reads {got}, not presented with {args.get('cards', 1)} cards or more")
        last, self.state["drawer"] = self.state.get("drawer"), (got["box"], time.monotonic())
        if last and last[0] == got["box"] and time.monotonic() - last[1] < 0.3:
            return got
        return NotYet(f"the drawer's panel at {got['box']}, {last and last[0]} the read before")

    def check_drawer_closed(self, page, args):
        """The catalog drawer *root* gone, its panel still where it went, and
        *then* still on screen."""
        got = page.evaluate(DRAWER_JS, args["root"])
        if got and (not got["hidden"] or got["presented"]):
            return NotYet(f"the drawer reads {got}, not hidden")
        if got and got["box"]:
            last, self.state["drawer"] = self.state.get("drawer"), (got["box"], time.monotonic())
            if not (last and last[0] == got["box"] and time.monotonic() - last[1] < 0.3):
                return NotYet(f"the drawer's panel at {got['box']}, {last and last[0]} the read before")
        return self.steady(page, "then", args["then"]) if args.get("then") else True

    def check_confirm_open(self, page, args):
        """The dialog that asks to confirm with *label*, still and ready."""
        got = page.evaluate(CONFIRM_JS, args["label"])
        if not got or got["disabled"]:
            return NotYet(f"no dialog with a ready {args['label']!r} button: {got}")
        last, self.state["confirm"] = self.state.get("confirm"), (got["box"], time.monotonic())
        if last and last[0] == got["box"] and time.monotonic() - last[1] < 0.3:
            return got
        return NotYet(f"the dialog at {got['box']}, {last and last[0]} the read before")

    def check_menu_open(self, page, args):
        opened = page.evaluate(OPEN_MENUS_JS)
        return (page.evaluate(MENU_JS, args["label"]) and opened == [f"{args['label']} menu"]) or NotYet(
            f"the {args['label']} menu's panel not shown alone; open: {opened}")

    def check_card_listed(self, page, args):
        """The card *card* listed and still in the drawer *root*, which lists
        as many cards as the read before (a search's answer in)."""
        got = page.evaluate(DRAWER_JS, args["root"])
        count = got["cards"] if got else -1
        last, self.state["cards"] = self.state.get("cards"), count
        box = self.steady(page, "card", args["card"])
        if not box:
            return NotYet(f"{said(box)}; the drawer lists {count} cards")
        if last != count:
            return NotYet(f"the drawer lists {count} cards, {last} the read before")
        return {"box": box, "cards": count}


class Canvas(Scene):
    name = "canvas"
    take_seconds = 420.0
    #: The Tools panel, top to bottom.
    RAIL = ((TRIGGER.format("builtin"), "Built-in palette"),
            (TRIGGER.format("packages"), "Node package palette"),
            (TRIGGER.format("datasets"), "Dataset palette"),
            (TRIGGER.format("agents"), "Agent palette"),
            (TRIGGER.format("models"), "Model palette"),
            ('#tools-menu button[aria-label="Run all nodes"]', "Run all"))

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, wait_for_projects_page
        from ..utils.capture_waits import _wait_for_webfont

        sign_in(page, ctx)
        ctx.notes["dataflows"] = len(listing(ctx))
        agents = (api_json(f"{ctx.backend}/api/agents/imports", ctx.token) or {}).get("agents") or []
        ctx.notes["agents"] = [a.get("dirName") for a in agents]
        assert len(agents) >= 4, f"the account has {len(agents)} agents, not the four every account starts with"
        page.goto(f"{ctx.frontend}/projects", wait_until="load")
        wait_for_projects_page(page, timeout=60000)
        _wait_for_webfont(page)
        page.locator(NEW_DATAFLOW).wait_for(state="visible", timeout=30000)
        ctx.notes["cards"] = steady_count(page, PROJECT_CARDS)

    def record(self, d) -> None:
        d.click(T(NEW_DATAFLOW, "+ New Dataflow"), name="+ New Dataflow", wait="canvas_ready", hold=HOLD_OPENED)
        for selector, name in self.RAIL:
            d.move(T(selector, name), name=f"{name}, named by its tooltip", tooltip=True, hold=HOLD_RESULT)
        # On its icon: the pointer comes up the rail from Run all, and the
        # Node package button's tooltip, which sits above that button, covers
        # the lower half of this one and takes the pointer.
        d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="open the Built-in palette", at=(0.5, 0.3),
                wait=("palette_open", {"region": "Built-in palette", "tiles": 1}), hold=HOLD_OPENED)
        tiles = d.page.evaluate(TILES_JS)
        self.notes["tiles"] = [tile["id"] for tile in tiles]
        for tile in tiles:
            d.move(T(f"#{tile['id']}", tile["label"]), name=f"rest on {tile['label']}", tooltip=True,
                   hold=HOLD_RESULT)
        d.click(T(TRIGGER.format("agents"), "Agent palette"), name="open the Agents palette",
                wait=("palette_open", {"region": "Agent palette", "agents": 4}), hold=HOLD_OPENED)
        agents = d.page.evaluate(AGENTS_JS)
        self.notes["agents"] = [agent["coord"] for agent in agents]
        for agent in agents:
            d.move(T(f'[data-agent-coord="{agent["coord"]}"] > button:first-of-type', agent["name"]),
                   name=f"rest on {agent['name']}", tooltip=True, hold=HOLD_RESULT)
        d.click(T(TRIGGER.format("agents"), "Agent palette"), name="close the Agents palette",
                wait=("palette_closed", {"region": "Agent palette"}), hold=HOLD_RESULT)
        for label in ("File", "View", "Share"):
            d.click(T(MENU.format(label), f"{label} menu"), name=f"open the {label} menu",
                    wait=("menu_open", {"label": label}), hold=HOLD_OPENED)
        d.click(T(MENU.format("Share"), "Share menu"), name="close the Share menu", wait="menus_closed",
                hold=HOLD_RESULT)
        d.move(BARE, name="rest on the canvas", hold=0.0)

    def check_canvas_ready(self, page, args):
        got = page.evaluate(CANVAS_JS)
        ready = (got["path"].startswith("/dataflow/") and got["rail"] and got["flow"] and got["builtin"] > 0
                 and got["agents"] >= 4)
        return got if ready else NotYet(f"the canvas reads {got}")

    def check_palette_open(self, page, args):
        got = page.evaluate(PALETTE_JS, args["region"])
        if got and got["tiles"] >= args.get("tiles", 0) and got["agents"] >= args.get("agents", 0):
            return got
        return NotYet(f"the {args['region']} reads {got}")

    def check_palette_closed(self, page, args):
        got = page.evaluate(PALETTE_JS, args["region"])
        return got is None or NotYet(f"the {args['region']} still shows: {got}")

    def check_menus_closed(self, page, args):
        opened = page.evaluate(OPEN_MENUS_JS)
        return opened == [] or NotYet(f"menus open: {opened}")


class Autark(Scene):
    name = "autark"
    take_seconds = 540.0
    EXAMPLE = "Autark PBF loading"
    LOAD, PLOT, MAP = "pbf-load", "pbf-plot", "pbf-map"
    PLOT_VIEW = "#autk-grammar-plot-pbf-plot"
    MAP_VIEW = "#autk-grammar-map-pbf-map"
    #: Where the three nodes go, in CSS pixels: clear of the rail and the
    #: dataflow's title, zoomed no further than 1, where a map is not stretched.
    FRAME = (180, 110, 1265, 735)

    def setup(self, page, ctx) -> None:
        from ..utils import brush_area, dismiss_toasts, settled_viewport

        sign_in(page, ctx)
        project = project_id(ctx, self.EXAMPLE)
        nodes = [self.LOAD, self.PLOT, self.MAP]
        open_dataflow(page, ctx, project, nodes)
        run_all(page, [(n, "autk-grammar") for n in nodes], timeout_ms=300000)
        assert brush_area(page, self.PLOT_VIEW), "the histogram drew no brush area"
        deadline = time.monotonic() + 60
        while not self.map_drawn(page):
            assert time.monotonic() < deadline, "the map shows nothing drawn in its middle within 60 s"
            time.sleep(0.5)
        framed = page.evaluate(FRAME_JS, {"ids": nodes, "box": list(self.FRAME), "maxZoom": 1.0})
        assert not framed.get("error"), f"the nodes could not be framed: {framed}"
        ctx.notes["zoom"] = framed.get("zoom")
        settled_viewport(page)
        dismiss_toasts(page)
        self.state["map_before"] = self.map_picture(page)

    def record(self, d) -> None:
        area = T(f"{self.PLOT_VIEW} rect.overlay", "the height histogram's brush area")
        # The span the interaction test brushes on this example: the lowest
        # bars, where most of the buildings are.
        d.drag(area, area, name="brush the lowest bars of the height histogram", at=(0.02, 0.5),
               drop_at=(0.3, 0.5), how="pointer", wait="brushed_and_lit", hold=HOLD_RESULT)
        # Off the plot, which shows its header's buttons while hovered.
        d.move(BARE, name="leave the plot for the empty canvas", hold=HOLD_RESULT)

    def map_picture(self, page):
        from PIL import Image

        box = page.locator(self.MAP_VIEW).bounding_box()
        assert box, "the map shows no box"
        return Image.open(BytesIO(page.screenshot(clip=box, scale="css", caret="initial"))).convert("RGB")

    def map_drawn(self, page) -> bool:
        """Whether the map shows drawn, read off the screen as Chrome captures
        it. A read of the WebGPU canvas's own pixels (assert_autark_map_drawn)
        comes back empty in headed Chrome on arcade's GPUs while the map shows.
        The middle of the map's box, clear of its legend and its menu, is one
        or two colours of background until the buildings are drawn there."""
        picture = self.map_picture(page)
        width, height = picture.size
        middle = picture.crop((int(width * 0.3), int(height * 0.25), int(width * 0.7), int(height * 0.6)))
        colours = middle.getcolors(maxcolors=4096)
        return colours is None or len(colours) > 24

    def check_brushed_and_lit(self, page, args):
        from ..utils import brush_mismatches, changed_pixels, lit_marks
        from ..utils.interactions import INTERACTION_MIN_CHANGED_PIXELS

        wrong = brush_mismatches(page, self.PLOT_VIEW, timeout_ms=0)
        if wrong is None or wrong:
            return NotYet(f"the brush and the bars disagree: {wrong}")
        lit = lit_marks(page, self.PLOT_VIEW, at_least=0.01, timeout_ms=0)
        if not (lit and lit["total"] and lit["lit"] and lit["lit"] >= 0.01 * lit["total"]):
            return NotYet(f"the bars lit: {lit}")
        changed = changed_pixels(self.state["map_before"], self.map_picture(page))
        if changed <= INTERACTION_MIN_CHANGED_PIXELS:
            return NotYet(f"the map changed {changed} pixels, not over {INTERACTION_MIN_CHANGED_PIXELS}")
        return {"bars": lit, "map_pixels_changed": changed}


class Shadows(Scene):
    name = "shadows"
    css = STILL_CSS
    video = False
    take_seconds = 900.0
    EXAMPLE = "SCOUT shadow model on Chicago Loop buildings"
    #: Each still's name (the guide's scout/<name>) and its map node.
    MAPS = (("buildings-3d", "e1b607c4-51b5-5b82-bf4a-0227284def51"),
            ("height-mosaic", "ebac4811-abcc-50fe-a61a-cc9c9ac8c011"),
            ("summer-shadow", "6cef8611-e3ec-52d4-9caf-aa5d6cff3d6a"))
    STATS = "8a914e39-4cb1-535d-9a8b-19b45f6be288"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        project = project_id(ctx, self.EXAMPLE)
        maps = [node for _, node in self.MAPS]
        open_dataflow(page, ctx, project, maps)
        run_all(page, [(node, "autk-grammar") for node in maps] + [(self.STATS, "raster-calculator")],
                timeout_ms=600000)
        dismiss_toasts(page)

    def record(self, d) -> None:
        for still, node in self.MAPS:
            d.fit({"center": node, "zoom": 1.0}, name=f"frame the {still} map", hold=0.8)
            # Without a press, a pointer over a map does not pan it.
            d.move(BARE, name=f"rest off the {still} map", hold=1.5)
            d.still(still, {"node": node_box(node)}, name=f"still of the {still} map")


def saved_versions(backend: str, token: str, project: str) -> int:
    """How many saved versions the dataflow's history holds."""
    from ..utils import api_json

    got = api_json(f"{backend}/api/projects/{project}/history", token)
    versions = got.get("versions") if isinstance(got, dict) else got
    return sum(1 for v in versions or [] if isinstance(v, dict) and v.get("kind") == "saved")


def agents_in(ctx, project: str) -> list[str]:
    """The agents the dataflow holds."""
    from ..utils import api_json

    got = api_json(f"{ctx.backend}/api/agents/projects/{project}", ctx.token) or {}
    return [a.get("dirName") for a in got.get("agents") or []]


class DataCatalog(Scene):
    """Browse Data Catalog from the Tools panel's Data Catalog palette; ACS
    Neighborhood Profile's card, found with the search; Add to project,
    confirmed; the dataset in the palette, named by its tooltip."""

    name = "datacatalog"
    take_seconds = 240.0
    windows = (("data-catalog/datacatalog", 17.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        project = account(page, ctx, dataflow=DATAFLOW)
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(TRIGGER.format("datasets"), "Data Catalog palette"), name="open the Data Catalog palette",
                wait=("region_open", {"region": "Dataset palette"}), hold=HOLD_OPENED)
        d.click(T('#datasets-palette button:has-text("Browse Data Catalog")', "Browse Data Catalog +"),
                name="Browse Data Catalog", wait=("drawer_open", {"root": DATA_DRAWER}), hold=HOLD_OPENED)
        d.click(T(f'{DATA_DRAWER} input[type="search"]', "the Data Catalog's search"), name="click into the search",
                hold=REST)
        d.type("acs", name="search for acs", wait=("card_listed", {"root": DATA_DRAWER, "card": DATASET_CARD}),
               hold=HOLD_RESULT)
        d.move(T(DATASET_CARD, f"{DATASET_TITLE}'s card"), name=f"{DATASET_TITLE}'s card", at=(0.55, 0.3),
               hold=HOLD_RESULT)
        d.click(T(f'{DATASET_CARD} button:has-text("Add to project")', "Add to project"), name="Add to project",
                wait=("confirm_open", {"label": "Add to project"}), hold=HOLD_OPENED)
        d.click(T(confirm("Add to project"), "the dialog's Add to project"), name="confirm Add to project",
                wait="dataset_added", hold=HOLD_RESULT)
        d.click(T(f'{DATA_DRAWER} button[aria-label="Close Data Catalog drawer"]', "close the Data Catalog"),
                name="close the Data Catalog", wait=("drawer_closed", {"root": DATA_DRAWER, "then": DATASET_ROW}),
                hold=HOLD_RESULT)
        d.move(T(DATASET_ROW, f"{DATASET_TITLE} in the palette"), name="the dataset in the Tools panel",
               tooltip=DATASET_TITLE, hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_dataset_added(self, page, args):
        """ACS Neighborhood Profile in the project: its card offers Remove
        from project, and the dialog is gone."""
        modals, buttons = page.evaluate(MODALS_JS), page.evaluate(BUTTONS_JS, DATASET_CARD) or []
        if modals or "Remove from project" not in buttons:
            return NotYet(f"{modals} dialogs open; the card's buttons: {buttons}")
        return self.steady(page, "card", DATASET_CARD)


class Build(Scene):
    """A dataflow built: ACS Neighborhood Profile dragged from the Data
    Catalog palette onto the canvas becomes a Data Loading node, open on its
    Data box; a Python Computation tile dragged beside it and a wire drawn;
    its Functions list opened and its code typed under it with real keys;
    Play on each node; File > Save dataflow saves a version."""

    name = "build"
    take_seconds = 360.0
    windows = (("dataflows/build", 45.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        project = account(page, ctx, dataflow=DATAFLOW, dataset=True)
        ctx.notes["warm_up"] = warm_sandbox(ctx)
        open_dataflow(page, ctx, project, [])
        self.state["layout"] = ctx.notes["layout"] = lay_out(page)
        self.state["api"] = (ctx.backend, ctx.token, project)
        self.state["saved_before"] = saved_versions(ctx.backend, ctx.token, project)
        dismiss_toasts(page)

    def record(self, d) -> None:
        lay = self.state["layout"]
        px, py = lay["pane"]
        canvas = T(PANE, "the canvas")
        d.click(T(TRIGGER.format("datasets"), "Data Catalog palette"), name="open the Data Catalog palette",
                wait=("region_open", {"region": "Dataset palette", "has": DATASET_GRIP}), hold=HOLD_OPENED)
        d.drag(T(DATASET_GRIP, f"{DATASET_TITLE}'s handle"), canvas, name="drag the dataset onto the canvas",
               drop_at=(0, 0, lay["loader"][0] - px, lay["loader"][1] - py), how="dnd",
               wait={"check": "node_dropped", "limit": 30,
                     "args": {"type": LOADER_TYPE, "role": "loader", "at": lay["loader"], "dataset": DATASET}})
        d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="open the Built-in palette",
                wait=("region_open", {"region": "Built-in palette", "has": PYTHON_TILE}), hold=HOLD_OPENED)
        d.drag(T(PYTHON_TILE, "the Python Computation tile"), canvas, name="drag a Python Computation beside it",
               drop_at=(0, 0, lay["python"][0] - px, lay["python"][1] - py), how="dnd",
               wait={"check": "node_dropped", "limit": 30,
                     "args": {"type": PYTHON_TYPE, "role": "python", "at": lay["python"]}})
        d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="close the Built-in palette",
                wait=("region_closed", {"region": "Built-in palette"}), hold=HOLD_RESULT)
        # The wire is scored along the row of the pointer: the two handles
        # must share it.
        handles = d.page.evaluate(HANDLES_JS, {"source": self.ids["loader"], "target": self.ids["python"]})
        self.notes["handles"] = handles
        if not handles["out"] or not handles["in"] or abs(handles["out"]["y"] - handles["in"]["y"]) > 6:
            raise TakeFailed(f"the loader's output and the Python node's input are not on one row: {handles}")
        d.drag(T(node("loader", '.react-flow__handle[data-handleid="out"]'), "the loader's output"),
               T(node("python", '.react-flow__handle[data-handleid="in"]'), "the Python node's input"),
               name="draw a wire from the loader to the Python node", how="pointer", wait="wired", hold=HOLD_RESULT)
        tab = d.page.evaluate(CODE_TAB_JS, self.ids["python"])
        if tab and not tab["active"]:
            d.click(T(node("python", '.nav-link[data-rr-ui-event-key="code"]'), "the Python node's Code tab"),
                    name="its Code tab", wait=("tab_active", {"role": "python"}), hold=HOLD_RESULT)
        d.click(T(node("python", '[data-widget-strip] [data-strip-category="functions"]'), "its Functions"),
                name="open its Functions list", wait=("strip_open", {"role": "python", "category": "functions"}),
                hold=HOLD_OPENED)
        d.click(T(node("python", ".monaco-editor .view-lines"), "its code editor"), at=(0.4, 0, 0, 8),
                name="click into its code", wait=("editor_focused", {"role": "python"}), hold=REST)
        d.type(CODE, code=True, name="type its code",
               wait={"check": "code_is", "args": {"role": "python", "code": CODE}, "limit": 15}, hold=HOLD_RESULT)
        d.click(T(node("loader", PLAY), "the loader's Play"), name="play the loader",
                wait={"check": "node_done", "args": {"role": "loader"}, "limit": 180}, hold=HOLD_OPENED)
        d.click(T(node("python", PLAY), "the Python node's Play"), name="play the Python node",
                wait={"check": "node_done", "args": {"role": "python"}, "limit": 180}, hold=HOLD_OPENED)
        d.click(T(MENU.format("File"), "File menu"), name="open the File menu", wait=("menu_open", {"label": "File"}),
                hold=HOLD_OPENED)
        d.click(T(menu_item("Save dataflow"), "Save dataflow"), name="File > Save dataflow",
                wait={"check": "saved_version", "args": {}, "limit": 60}, hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_node_dropped(self, page, args):
        """The one node of *type* (either form, NODES_JS), still, at the
        point it was let go (within DROP_SLACK), its id kept as *role*'s; a
        loader's widget holding *dataset*; *ready* shown in it."""
        got = page.evaluate(NODES_JS, args["type"]) or {}
        nodes = got.get("nodes") or []
        if len(nodes) != 1 or not nodes[0]["box"]:
            return NotYet(f"nodes of type {args['type']}: {nodes}; the canvas's node types: {got.get('types')}")
        found = nodes[0]
        self.ids[args["role"]] = found["id"]
        x, y = found["box"][0], found["box"][1]
        if abs(x - args["at"][0]) > DROP_SLACK or abs(y - args["at"][1]) > DROP_SLACK:
            raise AssertionError(f"the node landed at ({x:.0f}, {y:.0f}), not where it was let go, "
                                 f"({args['at'][0]:.0f}, {args['at'][1]:.0f})")
        if args.get("dataset"):
            held = page.evaluate(WIDGET_JS, {"nodeId": found["id"], "name": "data"})
            if held != args["dataset"]:
                return NotYet(f"its data widget holds {held!r}")
        if args.get("ready") and not page.evaluate(SHOWN_JS, fill(args["ready"], self.ids)):
            return NotYet(f"{args['ready']} shows no box")
        box = self.steady(page, args["role"], node(args["role"]), held=0.3)
        return {"id": found["id"], "box": box} if box else box

    def check_wired(self, page, args):
        """The wire from the loader to the Python node, and the Python node's
        chip categories still: an input puts its own before Functions."""
        edges = [e for e in page.evaluate(EDGES_JS)
                 if e["source"] == self.ids.get("loader") and e["target"] == self.ids.get("python")]
        if len(edges) != 1:
            return NotYet(f"wires from the loader to the Python node: {edges}")
        self.ids["edge"] = edges[0]["id"]
        strip = node("python", '[data-widget-strip] [data-strip-category="functions"]')
        if page.evaluate(SHOWN_JS, fill(strip, self.ids)):
            still = self.steady(page, "strip", strip, held=0.6)
            if not still:
                return still
        return edges[0]

    def check_tab_active(self, page, args):
        tab = page.evaluate(CODE_TAB_JS, self.ids[args["role"]])
        if not (tab and tab["active"]):
            return NotYet(f"its Code tab reads {tab}")
        return self.steady(page, "editor", node(args["role"], ".monaco-editor"))

    def check_strip_open(self, page, args):
        """The node's chips of *category* shown, and its code editor still
        below them."""
        if not page.evaluate(SHOWN_JS, fill(node(args["role"], f'[data-strip-chips="{args["category"]}"]'), self.ids)):
            return NotYet(f"its {args['category']} chips show no box")
        return self.steady(page, "editor", node(args["role"], ".monaco-editor .view-lines"), held=0.3)

    def check_editor_focused(self, page, args):
        got = page.evaluate(EDITOR_JS, self.ids[args["role"]])
        return got if got and got["focus"] and got["value"] == "" else NotYet(f"its editor reads {got}")

    def check_code_is(self, page, args):
        got = page.evaluate(EDITOR_JS, self.ids[args["role"]]) or {}
        value = got.get("value")
        if value == args["code"]:
            return {"lines": value.count("\n") + 1}
        if value is not None and not args["code"].startswith(value):
            raise AssertionError(f"the editor holds {value!r}")
        return NotYet(f"the editor holds {value!r}")

    def check_node_done(self, page, args):
        """The node's run done, its output still."""
        got = page.evaluate(STATUS_JS, self.ids[args["role"]]) or {}
        if got.get("status") == "error":
            raise TakeFailed(f"the {args['role']} node's run ended in an error: {(got.get('error') or '')[:600]}")
        if got.get("status") != "done":
            return NotYet(f"the {args['role']} node's status reads {got}")
        output = node(args["role"], '[data-curio-node-output="true"]')
        shown = output if page.evaluate(SHOWN_JS, fill(output, self.ids)) else node(args["role"])
        return self.steady(page, f"output {args['role']}", shown)

    def check_saved_version(self, page, args):
        """A version saved: the history holds one saved version more, the
        save icon reads saved, and the File menu is closed."""
        opened, state = page.evaluate(OPEN_MENUS_JS), page.evaluate(SAVE_STATE_JS)
        if opened or state != "saved":
            return NotYet(f"menus open: {opened}; the save icon reads {state!r}")
        backend, token, project = self.state["api"]
        count = saved_versions(backend, token, project)
        if count > self.state["saved_before"]:
            return {"saved_versions": count}
        return NotYet(f"the history holds {count} saved versions, {self.state['saved_before']} before")


class Lineage(Scene):
    """The dataset's details on its Lineage tab, from the top bar's Data
    Catalog: the saved dataflow's Python node, which reads it, listed as its
    consumer, current (played off camera, so no Stale pill). What shows a
    path on this machine is blurred in the clip."""

    name = "lineage"
    take_seconds = 240.0
    windows = (("data-catalog/lineage", 12.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts

        project = account(page, ctx, dataflow=DATAFLOW, dataset=True)
        open_dataflow(page, ctx, project, [])
        ctx.notes["layout"] = layout = lay_out(page)
        build_off_camera(page, self, layout, played=True)
        ctx.notes["ids"] = dict(self.ids)
        # The server's usage of the dataset, read from the saved dataflow,
        # names the Python node, as the tab's dataflow list will.
        deadline = time.monotonic() + 60
        while True:
            usage = api_json(f"{ctx.backend}/api/datasets/{DATASET}/usage", ctx.token) or {}
            named = [n.get("nodeId") for flow in usage.get("dataflows") or [] for n in flow.get("nodes") or []]
            if self.ids["python"] in named:
                break
            assert time.monotonic() < deadline, f"the dataset's usage does not name the saved Python node: {usage}"
            time.sleep(1)
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(CATALOGS.format("Data Catalog"), "Data Catalog"), name="open the Data Catalog",
                wait=("drawer_open", {"root": DATA_DRAWER}), hold=HOLD_OPENED)
        d.click(T(f'{DATA_DRAWER} nav[aria-label="Data Catalog sections"] button:has-text("In project")', "In project"),
                name="its In project tab", wait=("card_listed", {"root": DATA_DRAWER, "card": DATASET_CARD}),
                hold=HOLD_RESULT)
        d.click(T(f'{DATASET_CARD} button[aria-label^="View {DATASET_TITLE} ("]', f"{DATASET_TITLE}'s details"),
                name="open the dataset's details", wait="details_open", hold=HOLD_OPENED)
        d.click(T('nav[aria-label="Dataset detail sections"] button:has-text("Lineage")', "Lineage"),
                name="its Lineage tab", wait="lineage_shown", hold=HOLD_OPENED)
        d.wait("no_toast", name="the toasts gone")

    def check_details_open(self, page, args):
        if not page.evaluate(SHOWN_JS, 'nav[aria-label="Dataset detail sections"]'):
            return NotYet("the dataset's detail sections show no box")
        return self.steady(page, "details", 'section[aria-label="Dataset content"]')

    def check_lineage_shown(self, page, args):
        """The Lineage tab's "Consumed by (1)" lists one row, the Python
        node's, with no status pill (setup ran it, so it is current), and
        holds still; the boxes of what shows a path go to the clip's blur.
        Words are compared in any case: the label is set in capitals."""
        got = page.evaluate(LINEAGE_JS)
        if not got:
            return NotYet("no Lineage tab content shows")
        if got["count"] is None:
            return NotYet(f"the tab shows no 'Consumed by (n)' label; its text {got['text'][:300]!r}")
        rows = got["consumers"]
        if got["count"] != 1 or len(rows) != 1:
            return NotYet(f"{got['label']!r} lists {len(rows)} rows, not the Python node alone: {rows}")
        if "python computation" not in rows[0]["name"].casefold():
            return NotYet(f"the one consumer is {rows[0]['name']!r}, not the Python node: {rows[0]}")
        if rows[0]["pills"]:
            return NotYet(f"the Python node's row shows {rows[0]['pills']}, not a current node: {rows[0]}")
        still = self.steady(page, "lineage", 'section[aria-label="Dataset content"]')
        if not still:
            return still
        return {"consumers": got["consumers"], "blur": got["paths"]}


class AgentCatalog(Scene):
    """The Agent Catalog drawer on a new dataflow lists, under In project,
    the four agents already in it; one agent's details show its tools and
    skills; Remove from project, then Add to project brings it back. A card
    below the drawer's fold, and the details' skills, are wheeled into view
    first (the driver's reveal)."""

    name = "agentcatalog"
    take_seconds = 300.0
    windows = (("ai-agents/agentcatalog", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts

        project = account(page, ctx, dataflow=DATAFLOW)
        inside = agents_in(ctx, project)
        assert len(inside) >= 4, f"the new dataflow holds {inside}, not the account's four agents"
        cards = api_json(f"{ctx.backend}/api/agents/catalog", ctx.token)["items"]
        # One that no other agent requires: Remove takes it out alone.
        required = {r["coord"] for card in cards for r in card.get("requiresAgents") or []}
        free = [c for c in cards if c.get("dirName") in inside and c["dirName"] not in required]
        assert free, f"every agent in the dataflow is one another requires: {inside}"
        chosen = next((c for c in free if c["dirName"] == "agent.curio.researcher@1"), free[0])
        self.state["agent"] = ctx.notes["agent"] = {"coord": chosen["dirName"], "name": chosen.get("name")}
        self.state["api"] = (ctx.backend, ctx.token, project)
        ctx.notes["in_dataflow"] = inside
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        coord, name = self.state["agent"]["coord"], self.state["agent"]["name"]
        card = f'{AGENT_DRAWER} article[data-agent-coord="{coord}"]'
        scopes = f'{AGENT_DRAWER} nav[aria-label="Agent catalog scopes"]'
        d.click(T(CATALOGS.format("Agent Catalog"), "Agent Catalog"), name="open the Agent Catalog",
                wait=("drawer_open", {"root": AGENT_DRAWER}), hold=HOLD_OPENED)
        d.click(T(f'{scopes} button:has-text("In project")', "In project"), name="its In project tab",
                wait=("agents_listed", {"scope": "In project", "count": 4}), hold=HOLD_OPENED)
        d.click(T(f'{card} button[aria-label="View {name} details"]', f"{name}'s details"),
                name=f"open {name}'s details", wait="agent_details_open", hold=HOLD_OPENED)
        # Down to its skills, past its tools, when they are below the fold:
        # the details wheeled until the top of the Skills section is in view.
        got = d.page.evaluate(SKILLS_JS)
        self.notes["details"] = got
        if got and got["skills"]["y"] + 60 > got["modal"]["y"] + got["modal"]["h"]:
            d.reveal(T(f'{MODAL} [data-curio-agent-skills="true"]', f"{name}'s skills"), at=(0.5, 0, 0, 16),
                     name="scroll down to its skills")
            d.wait("skills_in_view", name="its skills in view", hold=HOLD_OPENED)
        d.click(T(f'{MODAL} > button[aria-label="Close"]', "close the details"), name="close the details",
                wait="agent_details_closed", hold=HOLD_RESULT)
        d.click(T(f'{card} button:has-text("Remove from project")', "Remove from project"),
                name=f"Remove {name} from project", wait=("confirm_open", {"label": "Remove"}), hold=HOLD_OPENED)
        d.click(T(confirm("Remove"), "the dialog's Remove"), name="confirm Remove",
                wait=("agents_listed", {"scope": "In project", "count": 3, "without": coord}), hold=HOLD_RESULT)
        d.click(T(f'{scopes} button:has-text("Browse all")', "Browse all"), name="its Browse all tab",
                wait=("agent_offers_add", {"coord": coord}), hold=HOLD_RESULT)
        d.click(T(f'{card} button:has-text("Add to project")', "Add to project"), name=f"Add {name} to project",
                wait=("confirm_open", {"label": "Add to project"}), hold=HOLD_OPENED)
        d.click(T(confirm("Add to project"), "the dialog's Add to project"), name="confirm Add to project",
                wait=("agent_in_project", {"coord": coord}), hold=HOLD_RESULT)
        d.click(T(f'{scopes} button:has-text("In project")', "In project"), name="back to In project",
                wait=("agents_listed", {"scope": "In project", "count": 4}), hold=HOLD_OPENED)
        d.wait("no_toast", name="the toasts gone")

    def check_agents_listed(self, page, args):
        """The drawer's *scope* tab pressed, listing *count* agents (without
        *without*), the same ones as the read before, the list still."""
        got = page.evaluate(AGENT_CARDS_JS, AGENT_DRAWER)
        if not got or got["scope"] != args["scope"] or len(got["coords"]) != args["count"]:
            return NotYet(f"the drawer reads {got}, not {args['count']} agents under {args['scope']}")
        modals = page.evaluate(MODALS_JS)
        if args.get("without") in got["coords"] or modals:
            return NotYet(f"{modals} dialogs open; it lists {got['coords']}")
        last, self.state["coords"] = self.state.get("coords"), got["coords"]
        if last != got["coords"]:
            return NotYet(f"it lists {got['coords']}, {last} the read before")
        still = self.steady(page, "list", f"{AGENT_DRAWER} aside")
        return got if still else still

    def check_agent_details_open(self, page, args):
        if not page.evaluate(SKILLS_JS):
            return NotYet("no dialog shows an agent's Skills section")
        return self.steady(page, "details", f'{MODAL}:has([data-curio-agent-skills="true"])')

    def check_skills_in_view(self, page, args):
        got = page.evaluate(SKILLS_JS)
        if not got or not (got["modal"]["y"] <= got["skills"]["y"] <= got["modal"]["y"] + got["modal"]["h"] - 60):
            return NotYet(f"the details and their skills at {got}")
        return self.steady(page, "skills", f'{MODAL} [data-curio-agent-skills="true"]')

    def check_agent_details_closed(self, page, args):
        modals = page.evaluate(MODALS_JS)
        return not modals or NotYet(f"{modals} dialogs open")

    def check_agent_offers_add(self, page, args):
        got = page.evaluate(AGENT_CARDS_JS, AGENT_DRAWER)
        card = f'{AGENT_DRAWER} article[data-agent-coord="{args["coord"]}"]'
        if not got or got["scope"] != "Browse all":
            return NotYet(f"the drawer reads {got}, not its Browse all tab")
        buttons = page.evaluate(BUTTONS_JS, card)
        if not any(text.startswith("Add to project") for text in buttons or []):
            return NotYet(f"{args['coord']}'s card shows the buttons {buttons}")
        return self.steady(page, "card", card)

    def check_agent_in_project(self, page, args):
        card = f'{AGENT_DRAWER} article[data-agent-coord="{args["coord"]}"]'
        modals, buttons = page.evaluate(MODALS_JS), page.evaluate(BUTTONS_JS, card) or []
        if modals or "Remove from project" not in buttons:
            return NotYet(f"{modals} dialogs open; {args['coord']}'s card shows the buttons {buttons}")
        backend, token, project = self.state["api"]
        inside = agents_in(SimpleNamespace(backend=backend, token=token), project)
        if args["coord"] not in inside:
            return NotYet(f"the dataflow holds {inside}")
        return self.steady(page, "card", card)


class AgentAttach(Scene):
    """From the Agents palette, one agent dragged onto the Python node, one
    onto the wire and one onto the empty canvas, each attach confirmed, on
    build's dataflow made off camera."""

    name = "agentattach"
    take_seconds = 300.0
    windows = (("ai-agents/agentattach", 32.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json

        project = account(page, ctx, dataflow=DATAFLOW, dataset=True)
        inside = agents_in(ctx, project)
        assert len(inside) >= 4, f"the new dataflow holds {inside}, not the account's four agents"
        cards = {c["dirName"]: c for c in api_json(f"{ctx.backend}/api/agents/catalog", ctx.token)["items"]}
        # Each place's agent: the first of its list that attaches there, the
        # connection's chosen first since the fewest agents take it.
        plan, used = {}, set()
        for kind, preferred in sorted(ATTACH_PREFERENCES, key=lambda entry: entry[0] != "connection"):
            fits = [c for c in dict.fromkeys((*preferred, *inside))
                    if c in inside and c not in used and kind in ((cards.get(c) or {}).get("hooks") or [])]
            assert fits, f"no agent in the dataflow attaches to a {kind}: " + str(
                {c: (cards.get(c) or {}).get("hooks") for c in inside})
            used.add(fits[0])
            plan[kind] = {"kind": kind, "coord": fits[0], "name": (cards.get(fits[0]) or {}).get("name") or fits[0]}
        self.state["plan"] = ctx.notes["plan"] = [plan[kind] for kind, _ in ATTACH_PREFERENCES]
        self.state["api"] = (ctx.backend, ctx.token, project)
        open_dataflow(page, ctx, project, [])
        ctx.notes["layout"] = layout = lay_out(page)
        build_off_camera(page, self, layout)
        ctx.notes["ids"] = dict(self.ids)

    def record(self, d) -> None:
        d.click(T(TRIGGER.format("agents"), "Agents palette"), name="open the Agents palette",
                wait=("region_open", {"region": "Agent palette", "has": "#agents-palette [data-agent-coord]"}),
                hold=HOLD_OPENED)
        # Where each drop goes, read off camera: on the node, a point that
        # takes no drop of its own (its code editor would); on the wire, its
        # middle, read off the wire's own path, which the drop aims at anew
        # (the centre of the path's box) when it starts.
        quiet = d.page.evaluate(QUIET_POINT_JS, self.ids["python"])
        wire = d.page.evaluate(WIRE_JS, {"id": self.ids["edge"], "path": WIRE_PATH.format(id=self.ids["edge"])})
        self.notes.update(node_point=quiet, wire=wire)
        if not quiet or quiet.get("dx") is None:
            raise TakeFailed(f"the Python node shows no point that would hand a drop to the canvas: {quiet}")
        if not wire or wire.get("error"):
            raise TakeFailed(f"the wire {self.ids['edge']} shows no path to aim at: {wire}")
        # The drop aims at the centre of the path's box; its middle by length,
        # read through the path's screen matrix under the canvas's zoom, is
        # noted beside it, the same point by the curve's symmetry.
        centre, middle = wire["centre"], wire["middle"]
        self.notes["wire_centre_to_middle_px"] = round(math.hypot(centre["x"] - middle["x"],
                                                                  centre["y"] - middle["y"]), 1)
        if wire.get("inNode"):
            raise TakeFailed(f"the wire's middle {centre} is inside node {wire['inNode']}, which takes the drop first")
        there = d.page.evaluate(EDGE_AT_JS, centre)
        self.notes["wire_there"] = there
        if there != f"rf__edge-{self.ids['edge']}":
            raise TakeFailed(f"the wire's middle {centre} is under {there}, not the wire rf__edge-{self.ids['edge']}")
        drops = {"node": (T(node("python"), "the Python node"), (0, 0, quiet["dx"], quiet["dy"])),
                 "connection": (T(WIRE_PATH.format(id="%%edge%%"), "the wire"), (0.5, 0.5)),
                 "canvas": (BARE, (0.5, 0.5))}
        for agent in self.state["plan"]:
            drop, drop_at = drops[agent["kind"]]
            d.drag(T(f'#agents-palette [data-agent-coord="{agent["coord"]}"] > div[draggable="true"]',
                     f"{agent['name']}'s handle"), drop,
                   name=f"drag {agent['name']} onto the {'wire' if agent['kind'] == 'connection' else agent['kind']}",
                   drop_at=drop_at, how="dnd",
                   wait={"check": "attached", "args": {"coord": agent["coord"], "kind": agent["kind"]}, "limit": 30})
        d.click(T(TRIGGER.format("agents"), "Agents palette"), name="close the Agents palette",
                wait=("region_closed", {"region": "Agent palette"}), hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")

    def check_attached(self, page, args):
        """The agent attached where it was let go: Curio says so, and the
        dataflow's attachments hold it on that node, connection or canvas."""
        from ..utils import api_json

        where = {"node": "the node", "connection": "the connection", "canvas": "the canvas"}[args["kind"]]
        if not page.evaluate(TOAST_SAYS_JS, f"Agent attached to {where}."):
            return NotYet(f"no toast says 'Agent attached to {where}.'; toasts: {page.evaluate(TOASTS_JS)}")
        backend, token, project = self.state["api"]
        want = {"node": self.ids.get("python"), "connection": self.ids.get("edge")}.get(args["kind"])
        listed = (api_json(f"{backend}/api/agents/projects/{project}/attachments", token) or {}).get("attachments") or []
        mine = [a for a in listed if a.get("coord") == args["coord"]]
        for a in mine:
            target = a.get("target") or {}
            if target.get("kind") == args["kind"] and (want is None or target.get("targetId") == want):
                return {"attachment": a.get("id"), "target": target}
        if mine:
            # Each agent of the plan is attached once, so its attachment is
            # this drop's: one on another target stays there.
            raise TakeFailed(f"{args['coord']} attached to {[a.get('target') for a in mine]}, not the {args['kind']} "
                             f"{want or ''}")
        return NotYet(f"the dataflow's attachments hold no {args['coord']}: "
                      f"{[(a.get('coord'), a.get('target')) for a in listed]}")


#: This module's own scenes, which registry.py registers first.
OWN_SCENES = (Canvas, Autark, Shadows, DataCatalog, Build, Lineage, AgentCatalog, AgentAttach)

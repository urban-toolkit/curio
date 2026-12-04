"""Run 12 of the guide's 2x re-record, close-ups at 2x: still scenes at
1280x752 CSS and device scale 2, each still what a CI frame gives today (the
plan's run 12, batch E of status row 6.2). Every on-camera step is a real X
event through the driver; setup, off camera, opens or seeds the dataflow,
runs it, and sets what only a native select can set.

A node's close-up is framed as save_node_closeup frames it (frame_nodes, at
most 100%): the scripted fit centres the node at zoom 1 and the pointer
rests on the bare pane; a click there lets go of a node that a click inside
it selected (the routing test's _release_nodes, so its header tools hide);
no tooltip or toast shows; the still keeps the node's box beside it. Each
still is named <guide page>/<id>, the path of its WebP under media/.

* nodesettings: example 01's first node's gear; the Node settings dialog
  (authoring-nodes/node-settings, the authoring-nodes page's card).
* simpleview: Simple View images, its producer run off camera; the Simple
  View's three cards (visualization/simple-view).
* widgets: Widget controls, two Python nodes seeded as the widget tags test
  makes them; the reader's Add widget form filled for a slider
  (widgets/add-widget); the source's five widgets (widgets/widgets-tab, the
  widgets page's card) and its code's chips (widgets/code-chips).
* chips: interaction-vega run off camera; its chart's input_0 tag hovered
  (scenarios/chip-preview) and its columns opened (scenarios/input-lines);
  then, from the projects page, the Chicago Loop shadow's Bars chart with
  Scenarios open, nothing run (scenarios/chart-header).
* functions: example 24's Accumulated Shadow with Functions open and
  season_factor hovered (scenarios/node-functions).
* mapedits: the Map Editor test's dataflow, seeded and run off camera; a
  building picked on the linked map in Remove (scenarios/map-edits-pick); a
  height set in Edit, applied and committed (scenarios/map-edits).
* comparisoncharts: Nine ways to chart scenario comparisons run off camera;
  the carbon chart (scenarios/charts-carbon).
* scoutshadow: the Chicago Loop shadow run off camera and the towers lever's
  rule begun there; both shadow maps (scout/shadow-existing, shadow-towers);
  the rule's value typed, Remove and Commit edits (scout/towers-lever).
* parkshade: Lower Manhattan park shade run off camera; the park change map
  (scout/park-change).
* scoutflood: the Quad Cities flood dataflow run off camera; the depth change
  map (scout/flood-change, the scout page's card), the median depth, the
  vulnerability map and the depth by period (scout/flood-median,
  flood-vulnerability, flood-period).
* scoutrouting: the rain and wind routing run off camera; the routes map
  (scout/routes-map) and the duration chart (scout/routing-duration).

Waits on Autark maps hold on main and on Autark 5.0.0-rc.2 alike: a map is
read off the screen, its camera tour through window.__curio_mapTourEnded,
and a pick through window.__curio_mapState, whose pick and lit both branches
give (rc.2 reads pick from autk-map's isClick). A map is clicked at zoom 1,
where main's interaction zoom fix and rc.2, which drops it, agree.
"""

from __future__ import annotations

import json
import re
import time
from io import BytesIO

from . import scenes as base
from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, WHEEL_NOTCH_CSS, NotYet, TakeFailed
from .driver import target as T
from .scenes import (LOADER_TYPE, MENU, MODAL, PROJECT_CARDS, PYTHON_TYPE, SCREEN_CSS, SHOWN_JS, Scene, fill,
                     listing, node_box, open_dataflow, project_id, run_all, sign_in)

#: Curio's one tooltip (TooltipLayer), as a still's box.
TIP = '[role="tooltip"][data-curio-tooltip]'
#: The projects page's list, one of its cards by the id a check found, and
#: the details drawer's Open dataflow.
PROJECTS_SCROLL = '[data-curio-projects-scroll="true"]'
CARD = f'{PROJECTS_SCROLL} [data-project-id="%%card%%"]'
OPEN_DATAFLOW = 'button:text-is("Open dataflow")'
#: How long a Run All of a shipped dataflow may take, off camera, in ms.
RUN_MS = 600000
EDIT_TYPE = "curio.builtin/edit-features"
MAP_TYPE = "curio.builtin/autk-grammar"
#: The line a header tag's preview ends with (test_chip_previews_e2e).
TAG_HOW = "Drag into the code, or click to insert it at the cursor"


def in_node(node_id: str, inner: str) -> str:
    return f"{node_box(node_id)} {inner}"


def pane_of(node_id: str) -> str:
    """The node's open tab: a node keeps every tab's pane, and only the open
    one shows, so a strip, a tag or an editor is read inside it."""
    return f"{node_box(node_id)} .tab-pane.active"


def in_pane(node_id: str, inner: str) -> str:
    return f"{pane_of(node_id)} {inner}"


def tab_of(node_id: str, key: str) -> str:
    """The node's tab pill *key* (code, widgets, grammar, output): an icon its
    tooltip names, one per node."""
    return in_node(node_id, f'.nav-link[data-rr-ui-event-key="{key}"]')


def category_of(node_id: str, category: str) -> str:
    return in_pane(node_id, f'[data-widget-strip] [data-strip-category="{category}"]')


def chips_of(node_id: str, category: str) -> str:
    return in_pane(node_id, f'[data-widget-strip] [data-strip-chips="{category}"]')


def by_test_id(node_id: str, test_id: str) -> str:
    return in_node(node_id, f'[data-testid="{test_id}"]')


def map_canvas(node_id: str) -> str:
    """An Autark node's map canvas (a draw makes a new one, of the same id)."""
    return in_node(node_id, '[id^="autk-grammar-map-"]')


#: ``({node, key}) => bool``: whether the node's tab *key* is the open one.
TAB_ACTIVE_JS = r"""({node, key}) => {
    const tab = document.querySelector(`.react-flow__node[data-id="${node}"] .nav-link[data-rr-ui-event-key="${key}"]`);
    return !!tab && tab.classList.contains('active');
}"""

#: ``(sel) => value | null``: the first element *sel* finds's aria-expanded.
EXPANDED_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.getAttribute('aria-expanded') : null; }"""

#: ``(id) => [opacity] | null``: the node's header tools, which Node.css
#: shows on hover, focus within the node or its selection (the routing test's
#: _TOOLS_OPACITY_JS).
TOOLS_JS = r"""(id) => {
    const card = document.getElementById(`${id}resizable`);
    return card ? [...card.querySelectorAll('.curio-node-tools')].map((el) => Number(getComputedStyle(el).opacity)) : null;
}"""

#: ``(id) => text | null``: the node's text, as shown.
TEXT_JS = r"""(id) => {
    const el = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    return el ? el.innerText : null;
}"""

#: ``(id) => text | null``: the text of the code or spec editor in the node's
#: open tab.
PANE_EDITOR_JS = r"""(id) => {
    const pane = document.querySelector(`.react-flow__node[data-id="${id}"] .tab-pane.active`);
    const editorEl = pane && pane.querySelector('.monaco-editor');
    if (!editorEl) return null;
    const editors = (window.monaco && window.monaco.editor && window.monaco.editor.getEditors()) || [];
    const editor = editors.find((e) => editorEl.contains(e.getDomNode()));
    return editor ? editor.getValue() : null;
}"""

#: ``(sel) => scrollTop | null``.
SCROLL_TOP_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.scrollTop : null; }"""

#: ``(sel) => [{label, open}]``: the categories above a code or spec editor
#: (*sel*, the node's open pane), each as drawn: its name and count.
STRIP_ROW_JS = r"""(sel) => [...document.querySelectorAll(`${sel} [data-widget-strip] [data-strip-category]`)].map((b) => ({
    label: `${(b.querySelector('[data-strip-name]') || {}).textContent || ''} ${(b.querySelector('[data-strip-count]') || {}).textContent || ''}`.trim(),
    open: b.getAttribute('aria-expanded') === 'true'}))"""

#: ``(id) => {...} | null``: what node *id* shows: its run status and error,
#: its charts, its images loaded and not yet, Simple View's cards, and
#: whether it holds an Autark map.
VIEW_JS = r"""(id) => {
    const el = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    if (!el) return null;
    const s = el.querySelector('[data-curio-node-status]');
    const sized = (e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4; };
    const imgs = [...el.querySelectorAll('img')].filter(sized);
    return {status: s ? s.getAttribute('data-curio-node-status') : null,
            error: s ? (s.getAttribute('data-curio-node-error') || '').slice(0, 300) : '',
            charts: [...el.querySelectorAll('canvas, svg.marks')].filter(sized).length,
            images: imgs.filter((i) => i.complete && i.naturalWidth > 0).length,
            pending: imgs.filter((i) => !(i.complete && i.naturalWidth > 0)).length,
            cards: el.querySelectorAll(`[id^="imageBox_content_${id}_"]`).length,
            map: !!el.querySelector('[id^="autk-grammar-map-"]')};
}"""

#: ``(id) => 'touring' | 'still'``: whether the map's camera tour still plays.
#: window.__curio_mapTourEnded (main and rc.2) settles once the tour ends, at
#: once when the map plays none.
TOUR_JS = r"""async (id) => {
    const ended = window.__curio_mapTourEnded;
    if (!ended) return 'still';
    const late = new Promise((resolve) => setTimeout(() => resolve('touring'), 300));
    return Promise.race([Promise.resolve(ended(id)).then(() => 'still', () => 'still'), late]);
}"""

#: ``(id) => {table: {pick, lit, ...}} | null``: what an Autark node's map
#: shows, as autk-map holds it (main and rc.2): for each table, whether its
#: layer is the one a click picks on, and the rows it lights.
MAP_STATE_JS = r"""(id) => (window.__curio_mapState ? window.__curio_mapState(id) : null)"""

#: ``(sel) => text | null``: the first element *sel* finds's text, its white
#: space as one space.
TEXT_OF_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').replace(/\s+/g, ' ').trim() : null;
}"""

#: ``(id) => {...} | null``: what Map Editor node *id* shows: which view of
#: its workbench (its layers, a layer's actions, an action), the layer worked
#: on, the map it is linked to, its commit foot, its list of edits, each field
#: with its value and focus, the notes of fields its parts differ in, its
#: buttons, and its text.
EDITOR_JS = r"""(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const body = node && node.querySelector('[data-edit-body]');
    if (!body) return null;
    const one = (testId) => body.querySelector(`[data-testid="${testId}"]`);
    const text = (el) => el ? (el.innerText || '').replace(/\s+/g, ' ').trim() : null;
    const active = one('interaction-active-layer');
    const fields = {}, notes = {};
    for (const el of body.querySelectorAll('[data-testid^="interaction-field-"], [data-testid^="interaction-rule-value-"]')) {
        fields[el.getAttribute('data-testid')] = {value: 'value' in el ? el.value : null, focused: el === document.activeElement};
    }
    for (const el of body.querySelectorAll('[data-testid^="interaction-mixed-"]')) notes[el.getAttribute('data-testid')] = text(el);
    const button = (testId) => { const el = one(testId); return el ? {text: text(el), disabled: !!el.disabled} : null; };
    const commit = one('interaction-commit');
    const list = body.querySelector('[data-edit-list]');
    return {view: one('interaction-layers') ? 'layers' : active ? (one('interaction-back') ? 'action' : 'actions') : null,
            active: active ? active.getAttribute('data-layer') : null, map: body.getAttribute('data-edit-map'),
            connected: text(one('interaction-connected')),
            commit: commit ? commit.getAttribute('data-commit-state') : null, commitText: text(commit),
            counts: text(one('interaction-counts')), matching: text(one('interaction-matching')),
            list: list ? list.getAttribute('data-edit-list') : null,
            edits: [...body.querySelectorAll('[data-edit-op]')].map((li) => [li.getAttribute('data-edit-op'), text(li)]),
            fields, notes, submit: button('interaction-form-submit'), remove: button('interaction-remove-picked'),
            text: text(body)};
}"""

#: ``(name) => [id]``: the project cards whose title is *name*.
CARD_IDS_JS = r"""(name) => [...document.querySelectorAll('[data-curio-projects-scroll="true"] [data-project-id]')]
    .filter((card) => [...card.querySelectorAll('span')].some((s) => (s.textContent || '').trim() === name))
    .map((card) => card.getAttribute('data-project-id'))"""

#: ``(el, [fx, fy]) => bool``: the point of *el* a step aims at (*fx*, *fy*
#: of its box) shows it, not what a list it scrolls in hides it under.
IN_VIEW_JS = r"""(el, [fx, fy]) => {
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width * fx, r.top + r.height * fy);
    return !!hit && (hit === el || el.contains(hit));
}"""

#: ``(sel) => value | null``: the first element *sel* finds's aria-pressed.
PRESSED_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.getAttribute('aria-pressed') : null; }"""

#: ``(ids) => {...}``: what the canvas shows of the dataflow it opens.
CANVAS_OPEN_JS = r"""(ids) => {
    const title = document.querySelector('[data-curio-canvas-title] h1');
    const text = title ? (title.textContent || '').trim() : null;
    return {path: location.pathname, rail: !!document.querySelector('#tools-menu'), flow: !!window.__curio_reactFlow,
            title: text, opening: !text || /^Opening dataflow/.test(text),
            nodes: ids.filter((id) => document.querySelector(`.react-flow__node[data-id="${id}"]`)).length,
            want: ids.length, runAll: !!document.querySelector('#tools-menu button[aria-label="Run all nodes"]')};
}"""

#: ``() => {...}``: which nodes run, and which failed.
STATUSES_JS = r"""() => {
    const out = {running: [], failed: {}};
    for (const el of document.querySelectorAll('.react-flow__node')) {
        const s = el.querySelector('[data-curio-node-status]');
        const status = s ? s.getAttribute('data-curio-node-status') : null;
        if (status === 'running') out.running.push(el.getAttribute('data-id'));
        if (status === 'error') out.failed[el.getAttribute('data-id')] = (s.getAttribute('data-curio-node-error') || '').slice(0, 300);
    }
    return out;
}"""


def seed_dataflow(ctx, spec: dict) -> str:
    """Off camera: *spec* as the account's dataflow of its name (the testing
    route's stub project, with its spec), the packages it declares installed
    as a load's auto-install installs them, its datasets added to it. Its id."""
    from ..utils import api_json

    name = spec["dataflow"]["name"]
    made = api_json(f"{ctx.backend}/api/testing/stub-project", ctx.token, method="POST",
                    payload={"username": ctx.username, "name": name, "spec": spec}, timeout=120)
    project = made["id"]
    seeded = {"id": project, "installed": [], "dataset_errors": []}
    packages = list(spec["dataflow"].get("packages") or [])
    if packages:
        need = api_json(f"{ctx.backend}/api/packages/workflow-deps/check", ctx.token, method="POST",
                        payload={"packages": packages}, timeout=120) or {}
        wanted = [p if isinstance(p, str) else (p or {}).get("dirName")
                  for p in list(need.get("packages") or []) + list(need.get("broken") or [])]
        seeded["installed"] = [p for p in wanted if p]
        if seeded["installed"]:
            api_json(f"{ctx.backend}/api/packages/workflow-deps/install", ctx.token, method="POST",
                     payload={"packages": seeded["installed"]}, timeout=900)
    for ref in spec["dataflow"].get("datasets") or []:
        try:
            api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                     payload={"datasetId": ref["datasetId"]}, timeout=180, dataflow=project)
        except Exception as exc:  # one already in it answers too; the run says whether it reads
            seeded["dataset_errors"].append(f"{ref.get('datasetId')}: {exc!r}"[:240])
    ctx.notes.setdefault("seeded", {})[name] = seeded
    return project


def picture(page, selector: str):
    """*selector*'s first element as Chrome draws it, at CSS scale, or None
    while it is off the window."""
    from PIL import Image

    box = page.locator(selector).first.bounding_box()
    if not box or box["width"] < 8 or box["height"] < 8:
        return None
    width, height = page.evaluate("() => [innerWidth, innerHeight]")
    if box["x"] < 0 or box["y"] < 0 or box["x"] + box["width"] > width or box["y"] + box["height"] > height:
        return None
    return Image.open(BytesIO(page.screenshot(clip=box, scale="css"))).convert("RGB")


def same_picture(before, after) -> bool:
    """Whether two pictures of one box agree: at most 0.1% of their pixels
    more than 16 apart in any channel (wait_for_node_still's two captures)."""
    from PIL import ImageChops

    if before is None or after is None or before.size != after.size:
        return False
    red, green, blue = ImageChops.difference(before, after).split()
    most = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    changed = most.point(lambda v: 255 if v > 16 else 0).histogram()[255]
    return changed <= before.size[0] * before.size[1] * 0.001


def map_drawn(page, node_id: str):
    """Whether node *node_id*'s Autark map shows drawn, read off the screen
    (a read of the WebGPU canvas comes back empty in headed Chrome): the
    middle of its canvas holds more than 8 colours, as
    assert_autark_map_drawn asks of the canvas. None while it is off the
    window."""
    seen = picture(page, in_node(node_id, '[id^="autk-grammar-map-"]'))
    if seen is None:
        return None
    width, height = seen.size
    middle = seen.crop((int(width * 0.3), int(height * 0.25), int(width * 0.7), int(height * 0.6)))
    colours = middle.getcolors(maxcolors=4096)
    return colours is None or len(colours) > 8


def open_tab_off_camera(page, node_id: str, key: str) -> None:
    """Setup's way to a node's tab: a dispatched click, as the e2e tests'
    _open_tab, then the tab active."""
    from ..utils import node_locator

    tab = node_locator(page, node_id).locator(f'.nav-link[data-rr-ui-event-key="{key}"]').first
    tab.wait_for(state="visible", timeout=15000)
    if "active" not in (tab.get_attribute("class") or ""):
        tab.dispatch_event("click")
    page.wait_for_function(TAB_ACTIVE_JS, arg={"node": node_id, "key": key}, timeout=10000)


def release_off_camera(page) -> None:
    """Setup's last step where it clicked inside a node: a click on the bare
    pane, so no node keeps the selection or the focus (and its header tools)."""
    from ..utils import park_pointer

    park_pointer(page, bare=True)
    page.mouse.down()
    page.mouse.up()


class CloseUps(Scene):
    """What run 12's scenes share: stills only, at 1280x752 CSS; a node
    framed as save_node_closeup frames it, its tabs and chip categories
    opened with clicks, the projects page. Not a scene."""

    css = SCREEN_CSS
    video = False

    def held(self, page, key: str, selector: str, seconds: float = 0.3):
        """*selector*'s box (a Playwright selector), once reads have found it
        the same for *seconds*, however far apart the reads are; else a
        NotYet. A check that also takes pictures reads slower than
        Scene.steady allows between two reads."""
        loc = page.locator(fill(selector, self.ids)).first
        box = loc.bounding_box() if loc.count() else None
        t = time.monotonic()
        if box is None:
            self.state.pop(f"held {key}", None)
            return NotYet(f"{key} ({selector}) shows no box")
        box = tuple(round(box[k], 1) for k in ("x", "y", "width", "height"))
        last = self.state.get(f"held {key}")
        since = last[1] if last is not None and last[0] == box else t
        self.state[f"held {key}"] = (box, since)
        if last is None or t - since < seconds:
            return NotYet(f"{key} ({selector}): box {box} held {t - since:.2f} s of {seconds:g}")
        return {"box": list(box)}

    def settled_picture(self, page, node_id: str, key: str):
        """True once two pictures of the node in a row agree, read by this
        check (*key*) one after the other; else a NotYet."""
        now = picture(page, node_box(node_id))
        before = self.state.get(f"picture {key}")
        self.state[f"picture {key}"] = now
        if now is None:
            return NotYet(f"{node_id} is off the window")
        if not same_picture(before, now):
            return NotYet(f"{node_id} still changes on the screen")
        return True

    def quiet(self, page):
        """True once no node has run for a second; a failed node ends the
        take."""
        got = page.evaluate(STATUSES_JS)
        if got["failed"]:
            raise TakeFailed(f"nodes failed: {got['failed']}")
        if got["running"]:
            self.state.pop("quiet", None)
            return NotYet(f"running: {got['running'][:6]}")
        since = self.state.setdefault("quiet", time.monotonic())
        if time.monotonic() - since < 1.0:
            return NotYet("no node running, for less than a second")
        return True

    # --- checks --------------------------------------------------------------

    def check_tab_open(self, page, args):
        """The node's tab *key* active, its pane still."""
        if not page.evaluate(TAB_ACTIVE_JS, {"node": args["node"], "key": args["key"]}):
            return NotYet(f"{args['node']}'s {args['key']} tab is not open")
        return self.held(page, f"pane {args['node']}", pane_of(args["node"]))

    def check_category_shown(self, page, args):
        """The node's chip category *category* in the row above its editor
        (Functions shows once the node's functions are read)."""
        if not page.evaluate(SHOWN_JS, category_of(args["node"], args["category"])):
            return NotYet(f"{args['node']} shows no {args['category']} category")
        return self.held(page, f"category {args['node']}", category_of(args["node"], args["category"]))

    def check_category_open(self, page, args):
        """The node's chips of *category* shown, and *has* among them."""
        node, category = args["node"], args["category"]
        if not page.evaluate(SHOWN_JS, chips_of(node, category)):
            return NotYet(f"{node}'s {category} chips show no box")
        if args.get("has") and not page.evaluate(SHOWN_JS, args["has"]):
            return NotYet(f"{args['has']} shows no box")
        return self.held(page, f"chips {node} {category}", chips_of(node, category), 0.4)

    def check_strip_reads(self, page, args):
        """The row above the node's editor reads *row* (each category's name
        and count, in order), with *open* the one open category, or none."""
        row = page.evaluate(STRIP_ROW_JS, pane_of(args["node"]))
        labels = [item["label"] for item in row]
        opened = [item["label"].split(" ")[0].lower() for item in row if item["open"]]
        want = [args["open"]] if args.get("open") else []
        if labels != args["row"] or opened != want:
            return NotYet(f"the row reads {labels}, open {opened}")
        return {"row": labels}

    def check_view_drawn(self, page, args):
        """After a fit: node *node* not running, its *kind* drawn where it
        now shows (a map read off the screen, its camera tour over; a chart;
        Simple View's cards with their images), and two pictures of the node
        in a row the same. A view a run fed may read idle, never having run
        itself: what it draws is the test."""
        node, kind = args["node"], args.get("kind", "chart")
        view = page.evaluate(VIEW_JS, node)
        if not view:
            return NotYet(f"no node {node} on the canvas")
        if view["status"] == "error":
            raise TakeFailed(f"{node} shows an error: {view['error']}")
        if view["status"] == "running":
            return NotYet(f"{node} is running")
        if kind == "map":
            if not view["map"]:
                return NotYet(f"{node} shows no map canvas")
            drawn = map_drawn(page, node)
            if drawn is None:
                return NotYet(f"{node}'s map is off the window")
            if not drawn:
                return NotYet(f"{node}'s map shows nothing drawn in its middle")
            if page.evaluate(TOUR_JS, node) == "touring":
                return NotYet(f"{node}'s map plays its camera tour")
        elif kind == "chart" and not view["charts"]:
            return NotYet(f"{node} shows no chart yet")
        elif kind == "cards":
            want = int(args.get("cards") or 1)
            if view["cards"] != want or view["images"] < want or view["pending"]:
                return NotYet(f"{node} shows {view['cards']} cards, {view['images']} images, {view['pending']} loading")
        box = self.held(page, f"view {node}", node_box(node), 0.5)
        if not box:
            return box
        settled = self.settled_picture(page, node, f"view {node}")
        return {"view": view, **box} if settled is True else settled

    def check_tools_hidden(self, page, args):
        """The node's header tools hidden: no hover, focus or selection."""
        tools = page.evaluate(TOOLS_JS, args["node"])
        if tools is None:
            return NotYet(f"no card {args['node']}resizable")
        if any(opacity > 0 for opacity in tools):
            return NotYet(f"{args['node']}'s header tools show: {tools}")
        return {"tools": len(tools)}

    def check_tooltip_reads(self, page, args):
        """The one Curio tooltip on screen, on *target*, says every one of
        *parts* and none of *absent*: a preview that has read what it shows
        (tooltip_saying's test)."""
        from ..utils import tooltips_on_screen

        tips = tooltips_on_screen(page, args["target"])
        if len(tips) != 1:
            return NotYet(f"{len(tips)} tooltips on screen: {[t.get('text') for t in tips]}")
        text = " ".join((tips[0].get("text") or "").split())
        missing = [part for part in args["parts"] if part not in text]
        present = [part for part in args.get("absent") or [] if part in text]
        if missing or present or not tips[0].get("target"):
            return NotYet(f"the tooltip (on its target: {bool(tips[0].get('target'))}) lacks {missing}, "
                          f"holds {present}: {text[:300]}")
        return {"tooltip": text[:600]}

    def check_node_says(self, page, args):
        """Node *node* says each of *parts*, and holds still."""
        text = page.evaluate(TEXT_JS, args["node"]) or ""
        missing = [part for part in args["parts"] if part not in text]
        if missing:
            return NotYet(f"{args['node']} does not say {missing}")
        return self.held(page, f"says {args['node']}", node_box(args["node"]))

    def check_pane_holds(self, page, args):
        """The editor in the node's open tab holds *text*: a spec written in
        after the node shows (it holds "{}" until then)."""
        value = page.evaluate(PANE_EDITOR_JS, args["node"])
        if value is None or args["text"] not in value:
            return NotYet(f"its editor holds {(value or '')[:160]!r}")
        return {"chars": len(value)}

    # The projects page and the canvas it opens.

    def check_projects_page(self, page, args):
        if not page.url.rstrip("/").endswith("/projects") or not page.locator(PROJECT_CARDS).count():
            return NotYet(f"not on the projects page with its cards: {page.url}")
        return self.held(page, "projects", PROJECTS_SCROLL, 0.5)

    def check_card_found(self, page, args):
        """On the projects page, the one card titled *name*, its id kept as
        *role*'s, as many cards listed as the read before."""
        if not page.url.rstrip("/").endswith("/projects"):
            return NotYet(f"not on the projects page: {page.url}")
        count = page.locator(PROJECT_CARDS).count()
        last, self.state["cards"] = self.state.get("cards"), count
        found = page.evaluate(CARD_IDS_JS, args["name"])
        if len(found) != 1:
            return NotYet(f"{len(found)} cards titled {args['name']!r} of {count}")
        if last != count:
            return NotYet(f"{count} cards, {last} the read before")
        self.ids[args.get("role", "card")] = found[0]
        return {"id": found[0], "cards": count}

    def check_selected(self, page, args):
        """The card of *role* pressed, and the details drawer's Open dataflow
        still (read through Playwright: ``:text-is`` is not CSS)."""
        card = f'{PROJECTS_SCROLL} [data-project-id="{self.ids.get(args.get("role", "card"))}"]'
        if page.evaluate(PRESSED_JS, card) != "true":
            return NotYet(f"{args.get('name')}'s card is not pressed")
        return self.held(page, "open dataflow", OPEN_DATAFLOW)

    def check_canvas_open(self, page, args):
        """The canvas of the dataflow just opened: its title read, its nodes
        *nodes* there, Run all shown, the canvas still."""
        got = page.evaluate(CANVAS_OPEN_JS, list(args.get("nodes") or []))
        if not (got["path"].startswith("/dataflow/") and got["rail"] and got["flow"] and not got["opening"]
                and got["nodes"] == got["want"] and got["runAll"]):
            return NotYet(f"the canvas reads {got}")
        box = self.held(page, "canvas", ".react-flow", 0.5)
        return got if box else box

    # --- steps the scenes share ------------------------------------------------

    def within_reach(self, d, selector: str, label: str, at=(0.5, 0.5)) -> dict:
        """*selector*'s target (a Playwright selector), brought into view
        first when a list it scrolls in hides the point a step aims at (read
        as take 1 records). With no element, the step that aims at it fails."""
        tgt = T(selector, label)
        found = d.page.locator(fill(selector, self.ids)).first
        if found.count() and not found.evaluate(IN_VIEW_JS, list(at)):
            d.reveal(tgt, at=at, name=f"bring {label} into view")
        return tgt

    def rest(self, d, label: str) -> None:
        """The pointer on a bare spot of the pane until no tooltip shows: a
        tooltip card left by a click can cover the next target."""
        d.move(BARE, name=f"rest on a bare spot ({label})", hold=REST)
        d.wait("no_tooltip", name=f"no tooltip ({label})")

    def frame(self, d, node: str, label: str, *, zoom: float = 1.0, drawn: str | None = None) -> None:
        """Stills only: *node* centred at *zoom* by the scripted animated fit,
        the pointer then on a bare spot; with *drawn* (map, chart, cards),
        drawn where it then shows (cut: a map or a chart can take a while to
        draw again)."""
        d.fit({"center": node, "zoom": zoom}, name=f"frame {label}", hold=0.8)
        d.move(BARE, name=f"rest off {label}", hold=REST)
        if drawn:
            d.cut("view_drawn", args={"node": node, "kind": drawn}, name=f"{label} drawn in the frame", limit=90)

    def open_tab(self, d, node: str, key: str, label: str) -> None:
        """The node's tab *key* clicked, unless it is open (read as take 1
        records; a play does what take 1 did), then the pointer at rest."""
        if d.page.evaluate(TAB_ACTIVE_JS, {"node": node, "key": key}):
            return
        d.click(T(tab_of(node, key), f"{label}'s {key} tab"), name=f"open {label}'s {key} tab",
                wait=("tab_open", {"node": node, "key": key}), hold=HOLD_RESULT)
        self.rest(d, f"{label}'s {key} tab open")

    def open_category(self, d, node: str, category: str, label: str, *, has: str | None = None,
                      cut: bool = False) -> None:
        """The node's chip category *category* clicked open, unless it is,
        then the pointer at rest."""
        if d.page.evaluate(EXPANDED_JS, category_of(node, category)) == "true":
            return
        wait = {"check": "category_open", "args": {"node": node, "category": category, "has": has}, "limit": 45}
        if cut:
            wait["cut"] = True
        d.click(T(category_of(node, category), f"{label}'s {category} chips"), name=f"open {label}'s {category} chips",
                wait=wait, hold=HOLD_OPENED)
        self.rest(d, f"{label}'s {category} chips open")

    def shoot(self, d, still: str, boxes: dict, *, node: str, release: bool = True, settle=None) -> None:
        """The pointer on a bare spot; with *release*, a click there when the
        node still shows its header tools (a click inside it selected it or
        holds its focus, which the CI frame's dispatched clicks did not);
        *settle*, a wait spec, again with the pointer away; no tooltip or
        toast; the 2x still."""
        d.move(BARE, name=f"rest on a bare spot ({still})", hold=REST)
        if release and any(opacity > 0 for opacity in d.page.evaluate(TOOLS_JS, node) or []):
            d.click(BARE, name=f"click the bare pane, so the node lets go ({still})",
                    wait=("tools_hidden", {"node": node}), hold=REST)
        if settle is not None:
            check, args = settle
            d.wait(check, args=args, name=f"{node} settled with the pointer away ({still})", limit=30)
        d.wait("no_tooltip", name=f"no tooltip ({still})")
        d.cut("no_toast", name=f"no toast ({still})", limit=30)
        d.still(still, boxes, name=f"still {still}")

    def back_to_projects(self, d, name: str) -> None:
        """File > Go to projects. A dataflow bound to its doc has nothing
        unsaved, so the leave asks nothing (UpMenu's leaveWithGuard): a
        question would fail the wait, and say so."""
        d.click(T(MENU.format("File"), "File menu"), name=f"open the File menu ({name})",
                wait=("menu_open", {"label": "File"}), hold=HOLD_OPENED)
        d.click(T(base.menu_item("Go to projects"), "Go to projects"), name=f"File > Go to projects ({name})",
                wait={"check": "projects_page", "args": {}, "limit": 60, "cut": True}, hold=HOLD_OPENED)

    def open_from_projects(self, d, name: str, nodes: list[str]) -> None:
        """On the projects page: *name*'s card, brought into view if its list
        hides it, then Open dataflow."""
        d.wait("card_found", args={"name": name, "role": "card"}, name=f"{name}'s card listed", limit=60)
        card = self.within_reach(d, CARD, f"{name}'s card", at=(0.5, 0.3))
        d.click(card, at=(0.5, 0.3), name=f"select {name}", wait=("selected", {"name": name, "role": "card"}),
                hold=HOLD_RESULT)
        d.click(T(OPEN_DATAFLOW, "Open dataflow"), name=f"open {name}",
                wait={"check": "canvas_open", "args": {"nodes": nodes}, "limit": 120, "cut": True}, hold=HOLD_OPENED)


# --- nodesettings ------------------------------------------------------------------

#: ``() => {words, port} | null``: the Node settings dialog: which of its
#: capability names it shows, and whether its first output port's type row is
#: there (visual_claims.node_settings_reads_plainly's claims).
SETTINGS_JS = r"""() => {
    for (const shell of document.querySelectorAll('[data-curio-modal-shell="true"]')) {
        const heads = [...shell.querySelectorAll('h1, h2, h3, h4, [role="heading"]')];
        if (!heads.some((h) => (h.textContent || '').trim() === 'Node settings')) continue;
        const text = shell.innerText || '';
        return {words: ['Code', 'Widgets', 'Grammar'].filter((w) => text.includes(w)),
                port: !!shell.querySelector('[aria-label="Output ports port 1 type 1"]')};
    }
    return null;
}"""


class NodeSettings(CloseUps):
    """authoring-nodes/node-settings, the authoring-nodes page's card. Setup:
    a fresh account, example 01's copy opened. On camera: the dataflow fitted;
    the first node's gear clicked (it acts on its press and release, which a
    real click gives, useHeaderIconDragClick), its tooltip waited for first;
    the Node settings dialog, its capability boxes named Code, Widgets and
    Grammar and its port rows; a 2x still of the page with the dialog's box.

    Replaces walk1's frame of walkthrough node-settings-reads-plainly at
    8.5 s; that walkthrough's CI frame, capability-labels, is the dialog
    alone, which the dialog's box gives."""

    name = "nodesettings"
    take_seconds = 240.0
    EXAMPLE = "Vega-Lite chained transforms"
    #: The first node on the canvas, whose gear the walkthrough clicks.
    NODE = "cd3b6afc-900d-417c-8064-375ed01a912f"
    STILL = "authoring-nodes/node-settings"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.EXAMPLE), [self.NODE])
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.fit({"all": True}, name="the whole dataflow in view", hold=0.8)
        d.click(T(in_node(self.NODE, 'button[aria-label^="Node settings for"]'), "the first node's gear"),
                name="open the first node's settings", wait="settings_open", hold=HOLD_OPENED)
        # Off the dialog, with no click: a click outside a dialog can close it.
        d.move(BARE, name="rest off the dialog", hold=REST)
        d.wait("no_tooltip", name="no tooltip")
        d.cut("no_toast", name="no toast", limit=30)
        d.still(self.STILL, {"dialog": MODAL, "node": node_box(self.NODE)}, name=f"still {self.STILL}")

    def check_settings_open(self, page, args):
        got = page.evaluate(SETTINGS_JS)
        if not got:
            return NotYet("no Node settings dialog")
        if len(got["words"]) != 3 or not got["port"]:
            return NotYet(f"the dialog shows {got['words']}, its output port row {got['port']}")
        box = self.held(page, "dialog", MODAL, 0.5)
        return {**got, **box} if box else box


# --- simpleview ------------------------------------------------------------------


class SimpleView(CloseUps):
    """visualization/simple-view. Setup: a fresh account, Simple View images'
    copy opened and its producer played off camera (the walkthrough's
    run_node_and_wait). On camera: the Simple View framed at zoom 1.1, as the
    walkthrough frames it; its three cards drawn, each image loaded; a 2x
    still of the page with the node's box.

    Replaces walk1's frame of walkthrough simple-view-shows-a-frames-images
    at 10.5 s (its CI frame is cards-rendered, the same view)."""

    name = "simpleview"
    take_seconds = 300.0
    EXAMPLE = "Simple View images"
    PRODUCER, VIEWER = "images-1", "simple-view-1"
    STILL = "visualization/simple-view"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, run_node_and_wait

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.EXAMPLE), [self.PRODUCER, self.VIEWER])
        ctx.notes["producer"] = run_node_and_wait(page, self.PRODUCER, node_type=PYTHON_TYPE,
                                                  timeout_ms=180000)[:300]
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.frame(d, self.VIEWER, "the Simple View", zoom=1.1, drawn=None)
        d.cut("view_drawn", args={"node": self.VIEWER, "kind": "cards", "cards": 3},
              name="its three cards drawn, each image loaded", limit=90)
        self.shoot(d, self.STILL, {"node": node_box(self.VIEWER)}, node=self.VIEWER)


# --- widgets ------------------------------------------------------------------

#: The widget tags test's reader code and its five controls' code.
READER_CODE = "print(f'<<{input_0}>>')\nreturn input_0\n"
CONTROLS_CODE = (
    "rain = [!! rain !!]\n"
    "classes = [!! classes !!]\n"
    "season = [!! season !!]\n"
    "when = [!! when !!]\n"
    "origin = [!! origin !!]\n"
    "return f\"{rain}|{'+'.join(classes)}|{season}|{when}|{origin['lat']},{origin['lon']}\"\n"
)
WIDGETS_PANEL = "[data-widgets-panel]"


def slider_options(form) -> None:
    # The type starts a slider at 0 to 100; its default stays at 0.
    form.get_by_label("Widget maximum").fill("50")
    form.get_by_label("Widget step").fill("0.5")
    form.get_by_label("Widget units").fill("mm")


def classes_options(form) -> None:
    form.get_by_label("Widget choices").fill("water, forest, grass")
    form.get_by_role("group", name="Widget default").get_by_label("forest").check()


def season_options(form) -> None:
    form.get_by_label("Widget choices").fill("summer, winter")
    form.get_by_label("Widget display").select_option("radio")


def when_default(form) -> None:
    form.get_by_label("Widget default", exact=True).fill("2026-06-21T12:00")


def origin_default(form) -> None:
    form.get_by_label("Widget default latitude").fill("41.8781")
    form.get_by_label("Widget default longitude").fill("-87.6298")


#: The five widgets of test_scout_controls_reach_python_and_survive_a_reopen,
#: in its order.
WIDGETS = (
    {"name": "rain", "kind": "slider", "label": "Rain", "fill": slider_options},
    {"name": "classes", "kind": "checkbox-group", "label": "Classes", "fill": classes_options},
    {"name": "season", "kind": "choice", "label": "Season", "fill": season_options},
    {"name": "when", "kind": "datetime", "label": "When", "fill": when_default},
    {"name": "origin", "kind": "location", "label": "Origin", "fill": origin_default},
)
#: What the Add widget form holds for the slider, by its fields' names.
SLIDER_FORM = {"Widget name": "rain", "Widget type": "slider", "Widget label": "Rain", "Widget minimum": "0",
               "Widget maximum": "50", "Widget step": "0.5", "Widget units": "mm"}


def widget_form(page, node_id: str, *, name: str, kind: str, label: str, fill=None):
    """Setup's Add widget form on *node_id*, filled with Playwright as the
    widget tags test's _add_widget fills it, not yet added: its panel and
    form."""
    from ..utils import node_locator

    open_tab_off_camera(page, node_id, "widgets")
    panel = node_locator(page, node_id).locator(WIDGETS_PANEL).first
    panel.get_by_role("button", name="Add widget").click()
    form = panel.locator("[data-widget-form]")
    form.get_by_label("Widget name").fill(name)
    form.get_by_label("Widget type").select_option(kind)
    form.get_by_label("Widget label").fill(label)
    if fill is not None:
        fill(form)
    return panel, form


def add_widget(page, node_id: str, **widget) -> None:
    """Setup's widget, declared in the node's form and added."""
    panel, form = widget_form(page, node_id, **widget)
    form.get_by_role("button", name="Add widget").click()
    panel.locator(f'[data-widget-row="{widget["name"]}"]').wait_for(state="visible", timeout=10000)


def widgets_spec(source: str, reader: str) -> dict:
    """Widget controls as test_scout_controls_reach_python_and_survive_a_reopen
    builds it: two new Python nodes, the source's output into the reader,
    which prints what it reads. Its node ids are fixed, so the stills' boxes
    find them in every take."""
    def node(node_id: str, x: int, content: str) -> dict:
        return {"id": node_id, "type": PYTHON_TYPE, "x": x, "y": 0, "content": content,
                "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}}

    return {"dataflow": {
        "name": "Widget controls", "task": "", "timestamp": 1789193389280, "provenance_id": "Widget controls",
        "nodes": [node(source, 0, ""), node(reader, 700, READER_CODE)],
        "edges": [{"id": f"e-{source}-{reader}", "source": source, "target": reader,
                   "sourceHandle": "out", "targetHandle": "in"}],
    }}


#: ``(sel) => {rows, top, form} | null``: a Widgets tab's panel: its rows'
#: names, how far it is scrolled, whether a form is open in it.
PANEL_JS = r"""(sel) => {
    const panel = document.querySelector(sel);
    if (!panel) return null;
    return {rows: [...panel.querySelectorAll('[data-widget-row]')].map((r) => r.getAttribute('data-widget-row')),
            top: panel.scrollTop, form: !!panel.querySelector('[data-widget-form]')};
}"""

#: ``(sel) => {values, focused, buttons} | null``: the Add widget form *sel*:
#: each field's value by its name, whether a field holds the focus, and
#: whether its buttons show in its panel.
WIDGET_FORM_JS = r"""(sel) => {
    const form = document.querySelector(sel);
    if (!form) return null;
    const values = {};
    for (const el of form.querySelectorAll('[aria-label^="Widget "]')) {
        if ('value' in el) values[el.getAttribute('aria-label')] = el.value;
    }
    const panel = form.closest('[data-widgets-panel]');
    const buttons = [...form.querySelectorAll('button')];
    const last = buttons[buttons.length - 1];
    let shown = false;
    if (last && panel) {
        const a = last.getBoundingClientRect(), p = panel.getBoundingClientRect();
        shown = a.height > 0 && a.top >= p.top - 1 && a.bottom <= p.bottom + 1;
    }
    return {values, focused: form.contains(document.activeElement), buttons: shown};
}"""

#: ``(sel) => {chips, problems, open} | null``: the code editor in the pane
#: *sel*: its chips, those that name no widget, and the open categories.
CODE_CHIPS_JS = r"""(sel) => {
    const pane = document.querySelector(sel);
    if (!pane) return null;
    return {chips: pane.querySelectorAll('.monaco-editor .view-line .curio-widget-ref-first').length,
            problems: pane.querySelectorAll('.monaco-editor .view-line .curio-widget-ref-problem').length,
            open: [...pane.querySelectorAll('[data-widget-strip] [data-strip-category][aria-expanded="true"]')]
                .map((b) => b.getAttribute('data-strip-category'))};
}"""


class Widgets(CloseUps):
    """widgets/add-widget, widgets/widgets-tab (the widgets page's card) and
    widgets/code-chips. Setup: a fresh account; Widget controls seeded with
    two Python nodes (the widget tags test's dragged pair, with fixed ids);
    with Playwright, as the test does, the source's five widgets added
    (rain, a slider of 0 to 50 mm by 0.5; classes; season, radio buttons;
    when; origin), its panel at the top and its code set to the five chips;
    the reader's Add widget form filled for the same slider, its focus let
    go and its buttons in view. On camera: the reader framed, the form
    filled, a still; the source framed, its Widgets tab clicked, the five
    rows from the top, a still; its Code tab clicked, five chips under the
    closed categories, a still.

    Replaces main-3ca164c's add-widget and widgets-tab frames and
    pr1054-3c08f6d's code-chips (526x350 crops of the close-ups
    widget-controls add_widget_form, widgets_tab and code_chips). The form's
    close-up there is the source's, taken before its first widget: here it
    is the reader's, a Python node with no widgets as the source then was,
    so the source keeps its rows in the test's order."""

    name = "widgets"
    take_seconds = 360.0
    SOURCE, READER = "widget-source", "widget-reader"
    ADD, TAB, CHIPS = "widgets/add-widget", "widgets/widgets-tab", "widgets/code-chips"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, frame_nodes, node_locator, set_node_code

        sign_in(page, ctx)
        listing(ctx)
        project = seed_dataflow(ctx, widgets_spec(self.SOURCE, self.READER))
        open_dataflow(page, ctx, project, [self.SOURCE, self.READER])
        frame_nodes(page, [self.SOURCE])
        for widget in WIDGETS:
            add_widget(page, self.SOURCE, **widget)
        node_locator(page, self.SOURCE).locator(WIDGETS_PANEL).first.evaluate("el => { el.scrollTop = 0; }")
        set_node_code(page, self.SOURCE, CONTROLS_CODE)
        frame_nodes(page, [self.READER])
        panel, _form = widget_form(page, self.READER, **WIDGETS[0])
        # Its buttons in view, and no field holding the focus ring (the test's form_closeup).
        panel.evaluate("el => { document.activeElement && document.activeElement.blur(); el.scrollTop = el.scrollHeight; }")
        release_off_camera(page)
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.frame(d, self.READER, "the reader")
        d.wait("form_open", args={"node": self.READER, "values": SLIDER_FORM},
               name="the reader's Add widget form, filled for a slider", limit=30)
        self.shoot(d, self.ADD, {"node": node_box(self.READER), "form": in_pane(self.READER, "[data-widget-form]")},
                   node=self.READER)

        self.frame(d, self.SOURCE, "the source")
        self.open_tab(d, self.SOURCE, "widgets", "the source")
        panel = in_pane(self.SOURCE, WIDGETS_PANEL)
        rows = {"node": self.SOURCE, "rows": [w["name"] for w in WIDGETS]}
        top = d.page.evaluate(SCROLL_TOP_JS, panel) or 0
        if top > 0:
            d.scroll(T(panel, "the source's widgets"), int(top // WHEEL_NOTCH_CSS) + 2, direction="up",
                     name="scroll the widgets to the top", wait=("panel_listed", rows))
        else:
            d.wait("panel_listed", args=rows, name="the five widgets listed from the top")
        self.shoot(d, self.TAB, {"node": node_box(self.SOURCE)}, node=self.SOURCE)

        self.open_tab(d, self.SOURCE, "code", "the source")
        d.wait("chips_drawn", args={"node": self.SOURCE, "count": len(WIDGETS)},
               name="the five chips in the code, under closed categories", limit=30)
        self.shoot(d, self.CHIPS, {"node": node_box(self.SOURCE)}, node=self.SOURCE)

    def check_form_open(self, page, args):
        """The node's Add widget form open, holding *values*, no field
        focused, its buttons in view."""
        sel = in_pane(args["node"], "[data-widget-form]")
        got = page.evaluate(WIDGET_FORM_JS, sel)
        if not got:
            return NotYet(f"{args['node']} shows no Add widget form")
        wrong = {k: got["values"].get(k) for k, v in args["values"].items() if got["values"].get(k) != v}
        if wrong:
            return NotYet(f"the form holds {wrong}")
        if got["focused"] or not got["buttons"]:
            return NotYet(f"a field holds the focus ({got['focused']}) or its buttons are out of view ({got['buttons']})")
        return self.held(page, f"form {args['node']}", sel)

    def check_panel_listed(self, page, args):
        """The node's Widgets tab lists *rows* in order, from its top."""
        sel = in_pane(args["node"], WIDGETS_PANEL)
        got = page.evaluate(PANEL_JS, sel)
        if not got or got["rows"] != args["rows"] or got["form"]:
            return NotYet(f"the panel reads {got}")
        if got["top"] > 0:
            return NotYet(f"the panel is scrolled {got['top']} px down")
        return self.held(page, f"panel {args['node']}", sel)

    def check_chips_drawn(self, page, args):
        """The node's code shows *count* chips, each naming a widget, under
        closed categories."""
        got = page.evaluate(CODE_CHIPS_JS, pane_of(args["node"]))
        if not got or got["chips"] < args["count"] or got["problems"] or got["open"]:
            return NotYet(f"the code pane reads {got}")
        return self.held(page, f"code {args['node']}", pane_of(args["node"]))


# --- chips ------------------------------------------------------------------

#: ``({pane, slot}) => {columns, about, expanded} | null``: input *slot*'s
#: line under Inputs in the pane *pane*: the columns its open list shows,
#: what the line says of its input, and its expander's state.
COLUMNS_JS = r"""({pane, slot}) => {
    const root = document.querySelector(pane);
    if (!root) return null;
    const line = root.querySelector(`[data-widget-strip] [data-input-line="${slot}"]`);
    const list = root.querySelector(`[data-widget-strip] [data-input-columns="${slot}"]`);
    const about = line && line.querySelector('[data-input-about]');
    const expand = line && line.querySelector(':scope > button');
    return {columns: list ? [...list.querySelectorAll('[data-column-tag]')].map((t) => t.getAttribute('data-column-tag')) : [],
            about: about ? (about.textContent || '').trim() : null,
            expanded: expand ? expand.getAttribute('aria-expanded') : null};
}"""


class Chips(CloseUps):
    """scenarios/chip-preview, scenarios/input-lines and
    scenarios/chart-header. Setup: a fresh account, interaction-vega's copy
    opened and run off camera (its pool's rows, its chart drawn). On camera:
    the chart framed; its Grammar tab, Inputs opened; the pointer on
    input_0's tag until its preview has read the pool (79 rows, 3 columns,
    a GeoDataFrame in EPSG:3395), a still with the tooltip's box; input_0's
    expander clicked, its columns listed, a still. Then File > Go to
    projects; the Chicago Loop shadow's card, Open dataflow; its Bars chart
    framed, not run, as the chart header test reads it; its Grammar tab, the
    spec written in, Scenarios opened, the row reading Inputs 3, Scenarios 5,
    Widgets 3; a still.

    Replaces main-d0c26b4's chip-preview (343x296, the tooltip close-up
    interaction-vega-input-0-tag of test_chip_previews_e2e) and
    pr1054-3c08f6d's inputs-lines and chart-header (526x350 crops of the
    close-ups interaction-vega-chart-header of test_input_lines_e2e and
    chicago-loop-shadow-towers-chart-header of test_chart_header_e2e)."""

    name = "chips"
    take_seconds = 480.0
    VEGA = "interaction-vega"
    CHART, POOL = "node12", "3a98c743-bee9-492a-b1ce-dbc17be97f14"
    LOOP = "Chicago Loop shadow with towers removed or edited"
    #: The Vega-Lite package's Bars, "Mean accumulated shadow".
    LOOP_CHART = "d0e547ba-e7d6-52e1-9c0e-f047443b715c"
    PREVIEW, LINES, HEADER = "scenarios/chip-preview", "scenarios/input-lines", "scenarios/chart-header"
    #: What the input_0 tag's preview says once it has read the pool.
    SAYS = ["from Data Pool", "79 rows", "3 columns", "GeoDataFrame", "EPSG:3395", "MultiPolygon", "Adams", TAG_HOW]

    def tag(self) -> str:
        return in_pane(self.CHART, '[data-widget-strip] [data-input-tag="0"]')

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.VEGA), [self.CHART, self.POOL])
        run_all(page, [(self.POOL, "curio.builtin/data-pool"), (self.CHART, "curio.builtin/vis-vega")],
                timeout_ms=180000)
        dismiss_toasts(page)

    def record(self, d) -> None:
        chart, tag = self.CHART, self.tag()
        # No drawn wait: the Grammar tab takes the chart's place.
        self.frame(d, chart, "the chart")
        self.open_tab(d, chart, "grammar", "the chart")
        self.open_category(d, chart, "inputs", "the chart", has=tag)
        d.move(T(tag, "input_0's tag"), name="rest on input_0's tag until its preview reads the pool",
               wait={"check": "tooltip_reads", "args": {"target": tag, "parts": self.SAYS}, "limit": 20, "cut": True},
               hold=REST)
        d.cut("no_toast", name="no toast (chip preview)", limit=30)
        d.still(self.PREVIEW, {"node": node_box(chart), "tag": tag, "tooltip": TIP}, name=f"still {self.PREVIEW}")

        self.rest(d, "off input_0's tag")
        expand = in_pane(chart, '[data-widget-strip] [data-input-line="0"] > button')
        d.click(T(expand, "input_0's expander"), name="open input_0's columns",
                wait=("columns_open", {"node": chart, "slot": 0, "about": r"from Data Pool: \d+ columns?",
                                       "has": ["geometry", "accessibility", "neighborhood_name"]}),
                hold=HOLD_OPENED)
        d.wait("pane_holds", args={"node": chart, "text": '"neighborhood_name"'}, name="the chart's spec written in")
        self.shoot(d, self.LINES, {"node": node_box(chart)}, node=chart)

        self.back_to_projects(d, self.LOOP)
        self.open_from_projects(d, self.LOOP, [self.LOOP_CHART])
        loop = self.LOOP_CHART
        self.frame(d, loop, "the Bars chart")
        self.open_tab(d, loop, "grammar", "the Bars chart")
        d.cut("pane_holds", args={"node": loop, "text": '"[!! inputs !!]"'}, name="the Bars chart's spec written in",
              limit=45)
        self.open_category(d, loop, "scenarios", "the Bars chart",
                           has=in_pane(loop, '[data-widget-strip] [data-strip-chips="scenarios"] [data-scenario-input="1"]'))
        d.wait("strip_reads", args={"node": loop, "row": ["Inputs 3", "Scenarios 5", "Widgets 3"], "open": "scenarios"},
               name="the row reads Inputs 3, Scenarios 5, Widgets 3")
        self.shoot(d, self.HEADER, {"node": node_box(loop)}, node=loop)

    def check_columns_open(self, page, args):
        """Input *slot*'s list open under its line: its columns, *has* among
        them, the line saying *about* (a pattern)."""
        node, slot = args["node"], args.get("slot", 0)
        got = page.evaluate(COLUMNS_JS, {"pane": pane_of(node), "slot": str(slot)})
        if not got or got["expanded"] != "true":
            return NotYet(f"input_{slot}'s line reads {got}")
        missing = [c for c in args.get("has") or [] if c not in got["columns"]]
        if missing or not got["columns"]:
            return NotYet(f"its list shows {got['columns']}, not {missing}")
        if args.get("about") and not re.fullmatch(args["about"], got["about"] or ""):
            return NotYet(f"its line says {got['about']!r}")
        return self.held(page, f"columns {node}", in_pane(node, f'[data-widget-strip] [data-input-columns="{slot}"]'))


# --- functions ------------------------------------------------------------------


class Functions(CloseUps):
    """scenarios/node-functions. Setup: a fresh account, example 24's copy
    opened, nothing run (test_node_functions_e2e reads it unrun). On camera:
    the Accumulated Shadow framed; its Code tab clicked unless it is open;
    Functions, once the node's functions are read, clicked open; the pointer
    on season_factor's tag until its preview says its call, its module and
    the first paragraph of its docstring, its reST marks setting its words,
    never written out; a 2x still with the tag's and the tooltip's boxes.

    Replaces the node-functions frame: test_node_functions_e2e's
    season-factor-tag, the tooltip's close-up (tooltip_close_up)."""

    name = "functions"
    take_seconds = 240.0
    EXAMPLE = "SCOUT shadow model on Chicago Loop buildings"
    #: Deep Umbra's Accumulated Shadow.
    SHADOW = "45abcfa2-7705-50d4-adf2-db8f556a59c6"
    STILL = "scenarios/node-functions"
    #: What the preview says once it has read the function, and the marks it
    #: never writes out (test_node_functions_e2e's hover).
    SAYS = ["season_factor", "from deep_umbra", "season_factor(season)", "Minutes of shadow a pixel at 1 stands for",
            "in season (SCOUT's run_shadow_model)"]
    MARKS = ["``", "*season*"]

    def tag(self) -> str:
        return in_pane(self.SHADOW, '[data-widget-strip] [data-function-tag="season_factor"]')

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.EXAMPLE), [self.SHADOW])
        dismiss_toasts(page)

    def record(self, d) -> None:
        node, tag = self.SHADOW, self.tag()
        self.frame(d, node, "the Accumulated Shadow")
        self.open_tab(d, node, "code", "the Accumulated Shadow")
        d.cut("category_shown", args={"node": node, "category": "functions"},
              name="Functions read for the Accumulated Shadow's code", limit=60)
        self.open_category(d, node, "functions", "the Accumulated Shadow", has=tag)
        d.move(T(tag, "season_factor's tag"), name="rest on season_factor's tag until its preview reads it",
               wait={"check": "tooltip_reads", "args": {"target": tag, "parts": self.SAYS, "absent": self.MARKS},
                     "limit": 30, "cut": True}, hold=REST)
        d.cut("no_toast", name="no toast (season_factor's preview)", limit=30)
        d.still(self.STILL, {"node": node_box(node), "tag": tag, "tooltip": TIP}, name=f"still {self.STILL}")


# --- what the scenes that edit on a map share ---------------------------------------


def as_text(value) -> str:
    """A key's value as text, a whole number without its point: a map's rows
    and a scene's ids compare alike, whatever type each holds them in."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number.is_integer() else str(number)


class MapEditing(CloseUps):
    """What the scenes that edit on a map share: a Map Editor node read, the
    rows a map lights, the way back to the node's layers, Commit edits. Not a
    scene."""

    def check_editor_reads(self, page, args):
        """Map Editor node *node* shows *view* (layers, actions or action) of
        layer *active*, says *says*, is linked as *connected* says, lists
        *edits* (each an op and text its row holds) in *list*, its counts
        and its rule's matching as the patterns *counts* and *matching*, its
        field *field* (test id, value, focused or None for either), the notes
        *notes* under fields its parts differ in, its buttons *submit* and
        *remove* (text, disabled); then holds still."""
        got = page.evaluate(EDITOR_JS, args["node"])
        if not got:
            return NotYet(f"{args['node']} shows no Map Editor body")
        wrong = [f"{key} {got.get(key)!r}" for key in ("view", "active", "connected", "list")
                 if key in args and got.get(key) != args[key]]
        if args.get("says") and args["says"] not in (got.get("text") or ""):
            wrong.append(f"no {args['says']!r} in {(got.get('text') or '')[:200]!r}")
        wrong += [f"{key} {got.get(key)!r}" for key in ("counts", "matching")
                  if key in args and not re.fullmatch(args[key], got.get(key) or "")]
        if "edits" in args:
            rows = got.get("edits") or []
            if len(rows) != len(args["edits"]) or any(
                    op != want_op or want not in (text or "") for (op, text), (want_op, want) in zip(rows, args["edits"])):
                wrong.append(f"edits {rows}")
        if "field" in args:
            test_id, value, focused = args["field"]
            field = (got.get("fields") or {}).get(test_id)
            if not field or field["value"] != value or (focused is not None and field["focused"] != focused):
                wrong.append(f"{test_id} {field}")
        wrong += [f"{test_id} {(got.get('notes') or {}).get(test_id)!r}" for test_id, text in (args.get("notes") or {}).items()
                  if (got.get("notes") or {}).get(test_id) != text]
        for key in ("submit", "remove"):
            if key in args and (not got.get(key) or [got[key]["text"], got[key]["disabled"]] != list(args[key])):
                wrong.append(f"{key} {got.get(key)}")
        if wrong:
            return NotYet(f"{args['node']} reads: {'; '.join(wrong)}")
        return self.held(page, f"editor {args['node']}", node_box(args["node"]))

    def check_lit(self, page, args):
        """Map *map* lights on *table* the rows whose *key* is each of *ids*
        (one per lit row), its picking layer's; Map Editor *edit* says *says*;
        the map's tip says *tip*; two pictures of the map in a row the same
        (*phase* keeps a read after the pointer moved apart)."""
        table, key = args.get("table", "input_0"), args.get("key", "building_id")
        state = page.evaluate(MAP_STATE_JS, args["map"]) or {}
        layer = state.get(table)
        if not layer:
            return NotYet(f"the map {args['map']} reports no {table}: {sorted(state)}")
        lit = sorted(as_text(row.get(key)) for row in layer.get("lit") or [] if isinstance(row, dict)) \
            if layer.get("pick") else []
        if lit != sorted(as_text(i) for i in args["ids"]):
            return NotYet(f"the map lights {key} {lit} on {table} (picks: {layer.get('pick')}), not {args['ids']}")
        if args.get("says"):
            text = " ".join((page.evaluate(TEXT_JS, args["edit"]) or "").split())
            if args["says"] not in text:
                return NotYet(f"{args['edit']} does not say {args['says']!r}")
        if args.get("tip"):
            tip = page.evaluate(TEXT_OF_JS, in_node(args["map"], '[data-testid="map-edit-tip"]')) or ""
            if args["tip"] not in tip:
                return NotYet(f"the map's tip says {tip!r}")
        settled = self.settled_picture(page, args["map"], f"lit {args['map']} {args.get('phase', '')}")
        return {"lit": lit} if settled is True else settled

    def check_rule_lit(self, page, args):
        """Map Editor node *edit*'s rule matches some features, and map *map*
        lights as many rows on *table*, its picking layer's (one row a
        feature, as the towers lever's test reads them)."""
        got = page.evaluate(EDITOR_JS, args["edit"]) or {}
        found = re.fullmatch(r"Matches (\d+) (?:area|areas) of [\d,]+", got.get("matching") or "")
        if not found or int(found.group(1)) == 0:
            return NotYet(f"the rule reads {got.get('matching')!r}")
        layer = (page.evaluate(MAP_STATE_JS, args["map"]) or {}).get(args.get("table", "input_0")) or {}
        lit = len(layer.get("lit") or []) if layer.get("pick") else 0
        if lit != int(found.group(1)):
            return NotYet(f"the map lights {lit} rows, the rule matches {found.group(1)}")
        return self.held(page, f"rule {args['edit']}", node_box(args["edit"]))

    def check_committed(self, page, args):
        """Map Editor node *node*'s foot says its edits are committed, no node
        runs, and the node holds still."""
        got = page.evaluate(EDITOR_JS, args["node"]) or {}
        if got.get("commit") != "done" or "Edits committed" not in (got.get("commitText") or ""):
            return NotYet(f"its commit foot is {got.get('commit')!r}: {got.get('commitText')!r}")
        quiet = self.quiet(page)
        if quiet is not True:
            return quiet
        return self.held(page, f"committed {args['node']}", node_box(args["node"]), 0.5)

    def back_to_layers(self, d, node: str, label: str) -> None:
        """Back to the node's list of layers, as _back_to_layers goes: from an
        action to the layer's actions, then to every layer."""
        back = by_test_id(node, "interaction-back")
        if d.page.evaluate(SHOWN_JS, back):
            d.click(self.within_reach(d, back, f"{label}'s way back"), name=f"back to the layer's actions ({label})",
                    wait=("editor_reads", {"node": node, "view": "actions"}), hold=HOLD_RESULT)
        d.click(self.within_reach(d, in_node(node, 'button:has-text("All layers")'), "All layers"),
                name=f"back to every layer ({label})", wait=("editor_reads", {"node": node, "view": "layers"}),
                hold=HOLD_RESULT)

    def commit(self, d, node: str, label: str, *, limit: float = 600) -> None:
        """Commit edits, from the foot of the node's list: the node and the
        nodes below it run (cut), and the foot says the edits are committed."""
        d.click(self.within_reach(d, by_test_id(node, "interaction-update"), f"{label}'s Commit edits"),
                name=f"Commit edits ({label})",
                wait={"check": "committed", "args": {"node": node}, "limit": limit, "cut": True}, hold=HOLD_RESULT)


# --- mapedits ------------------------------------------------------------------

#: test_map_edits_e2e's dataflow, with the total height below each map:
#: Buildings, then for each scenario a Map Editor node feeding its Buildings
#: map and linked to it, and the total height below the map.
ME_LOAD, ME_EDIT, ME_MAP, ME_TOTAL = "me-load", "me-edit", "me-map", "me-count"
ME_EDIT_2, ME_MAP_2, ME_TOTAL_2 = "me-edit-2", "me-map-2", "me-count-2"
#: Building 1 in two parts, side by side on the left; building 2, one part
#: as wide as both, on the right.
ME_LOAD_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "x, y, w, h = -71.1000, 42.3400, 0.0120, 0.0250\n"
    "return gpd.GeoDataFrame(\n"
    '    {"building_id": [1, 1, 2], "height": [20.0, 35.0, 50.0], "name": ["North", "North", "South"]},\n'
    "    geometry=[box(x, y, x + w, y + h), box(x + w, y, x + 2 * w, y + h), box(x + 2 * w, y, x + 4 * w, y + h)],\n"
    "    crs=4326,\n"
    ")\n"
)
#: The map's document: the layer, coloured by height on a fixed range, and
#: picked by building_id.
ME_MAP_SPEC = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0",
    "isPick": True,
    "selectFields": ["building_id"],
    "isColorMap": True,
    "getFnv": "height",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis",
    "colorMapRange": [0, 100],
    "title": "Building height (m)",
}]}}, indent=2)
#: A new Map Editor node's code: no edits yet.
ME_NO_EDITS = (
    "# Map Editor writes this code from its edit list: each edit, in the\n"
    "# order it was made, on the features whose key is one of its ids. It is\n"
    "# written again when the list changes.\n"
    "return curio_edit_features(input_0, [])\n"
)
ME_TOTAL_CODE = 'return float(input_0["height"].sum())\n'
#: Where building 1 is clicked on a map framed on the layer: left of the
#: middle, in the layer's left half, which building 1 fills.
BUILDING_ONE = (0.38, 0.5)


def map_editor_spec() -> dict:
    """test_map_edits_e2e's _spec(TOTAL_CODE, "Total height"), its ids, names
    and places as the test has them (the CI frames name its nodes)."""
    def node(node_id, node_type, x, y, content, title, metadata=None):
        return {"id": node_id, "type": node_type, "x": x, "y": y, "content": content, "title": title,
                "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": [], **(metadata or {})}}

    def edge(source, target):
        return {"id": f"e-{source}-{target}", "source": source, "target": target, "sourceHandle": "out",
                "targetHandle": "in"}

    def link(source, target):
        return {"id": f"i-{source}-{target}", "source": source, "target": target, "sourceHandle": "in/out",
                "targetHandle": "in/out", "type": "Interaction"}

    return {"dataflow": {
        "name": "Map Editor", "task": "", "timestamp": 1789193389280, "provenance_id": "Map Editor",
        "nodes": [
            node(ME_LOAD, LOADER_TYPE, 0, 300, ME_LOAD_CODE, "Buildings"),
            node(ME_EDIT, EDIT_TYPE, 700, 0, ME_NO_EDITS, "Map Editor"),
            node(ME_MAP, MAP_TYPE, 1400, 0, ME_MAP_SPEC, "Buildings map"),
            node(ME_TOTAL, PYTHON_TYPE, 2050, 0, ME_TOTAL_CODE, "Total height"),
            node(ME_EDIT_2, EDIT_TYPE, 700, 700, ME_NO_EDITS, "Map Editor", {"copiedFrom": [ME_EDIT]}),
            node(ME_MAP_2, MAP_TYPE, 1400, 700, ME_MAP_SPEC, "Buildings map", {"copiedFrom": [ME_MAP]}),
            node(ME_TOTAL_2, PYTHON_TYPE, 2050, 700, ME_TOTAL_CODE, "Total height", {"copiedFrom": [ME_TOTAL]}),
        ],
        "edges": [
            edge(ME_LOAD, ME_EDIT), edge(ME_EDIT, ME_MAP), edge(ME_MAP, ME_TOTAL), link(ME_EDIT, ME_MAP),
            edge(ME_LOAD, ME_EDIT_2), edge(ME_EDIT_2, ME_MAP_2), edge(ME_MAP_2, ME_TOTAL_2), link(ME_EDIT_2, ME_MAP_2),
        ],
        "scenarios": [
            {"id": "s-every", "name": "Every building", "color": "#3567c7", "nodes": [ME_EDIT, ME_MAP, ME_TOTAL]},
            {"id": "s-less", "name": "One removed", "color": "#2f8f4a", "nodes": [ME_EDIT_2, ME_MAP_2, ME_TOTAL_2]},
        ],
    }}


class MapEdits(MapEditing):
    """scenarios/map-edits-pick and scenarios/map-edits. Setup: a fresh
    account; the Map Editor test's dataflow seeded with its ids and run off
    camera. On camera, One removed's Map Editor framed: its Output tab
    unless it is open, the Buildings layer, Remove areas; its map framed and
    building 1 clicked there, both its parts lit, a still of the map. Then on
    the node, back to the layer's actions and Edit areas; building 1 clicked
    on the map again; on the node, its form for both parts (the height empty,
    both heights listed under it), the height field clicked, 99 typed, Apply
    changes, the edit listed; back to the Buildings layer's actions; Commit
    edits, the node and the two below it run; a still of the node on the
    layer's actions.

    Replaces main-2dff584's map-pick-lit (a 515x343 crop of the frame
    map-pick_after_me-map-2, in
    test_a_building_picked_on_the_linked_map_is_removed_at_once_and_committed_and_kept)
    and main-52c719c's map-edits (a 560x460 crop of the Map Editor's close-up
    after Commit edits, on its list of layers, in
    test_a_height_set_on_a_zoomed_map_keeps_the_view_and_commit_edits_hands_it_on).
    The guide's caption names the layer's actions, where that frame shows the
    list of layers: the still follows the caption."""

    name = "mapedits"
    take_seconds = 420.0
    PICK, EDITS = "scenarios/map-edits-pick", "scenarios/map-edits"
    NODES = (ME_LOAD, ME_EDIT, ME_MAP, ME_TOTAL, ME_EDIT_2, ME_MAP_2, ME_TOTAL_2)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        listing(ctx)
        project = seed_dataflow(ctx, map_editor_spec())
        open_dataflow(page, ctx, project, list(self.NODES))
        run_all(page, [(ME_LOAD, LOADER_TYPE), (ME_EDIT, EDIT_TYPE), (ME_EDIT_2, EDIT_TYPE), (ME_MAP, MAP_TYPE),
                       (ME_MAP_2, MAP_TYPE), (ME_TOTAL, PYTHON_TYPE), (ME_TOTAL_2, PYTHON_TYPE)], timeout_ms=300000)
        dismiss_toasts(page)

    def record(self, d) -> None:
        edit, map_, label = ME_EDIT_2, ME_MAP_2, "One removed's Map Editor"
        self.frame(d, edit, label)
        self.open_tab(d, edit, "output", label)
        d.wait("editor_reads", args={"node": edit, "view": "layers", "connected": "Linked to Buildings map",
                                     "says": "3 areas"},
               name="the Map Editor lists its Buildings layer, linked to its map", limit=30)
        d.click(self.within_reach(d, by_test_id(edit, "interaction-layer-input_0"), "the Buildings layer"),
                name="pick the Buildings layer", wait=("editor_reads", {"node": edit, "view": "actions", "active": "input_0"}),
                hold=HOLD_RESULT)
        d.click(self.within_reach(d, by_test_id(edit, "interaction-action-remove"), "Remove areas"),
                name="choose Remove areas",
                wait=("editor_reads", {"node": edit, "view": "action", "says": "Click areas on the map to pick them."}),
                hold=HOLD_RESULT)

        # Building 1 picked on the map: both its parts lit, in the map's own highlight.
        self.frame(d, map_, "One removed's map", drawn="map")
        picked = {"map": map_, "ids": [1, 1], "edit": edit, "says": "1 area picked.", "tip": "Click an area to pick it"}
        d.click(T(map_canvas(map_), "building 1 on the map"), at=BUILDING_ONE, name="click building 1 on the map",
                wait={"check": "lit", "args": picked, "limit": 30}, hold=HOLD_RESULT)
        # Kept selected, as the CI frame has it: a click on the pane is not part of the pick.
        self.shoot(d, self.PICK, {"node": node_box(map_)}, node=map_, release=False,
                   settle=("lit", {**picked, "phase": "away"}))

        # Edit: building 1 again, its height set to 99 for both its parts.
        self.frame(d, edit, label)
        d.click(self.within_reach(d, by_test_id(edit, "interaction-back"), "the way back to the Buildings layer"),
                name="back to the Buildings layer's actions", wait=("editor_reads", {"node": edit, "view": "actions"}),
                hold=HOLD_RESULT)
        d.click(self.within_reach(d, by_test_id(edit, "interaction-action-edit"), "Edit areas"), name="choose Edit areas",
                wait=("editor_reads", {"node": edit, "view": "action", "says": "on the map to select it."}),
                hold=HOLD_RESULT)
        self.frame(d, map_, "One removed's map", drawn="map")
        d.click(T(map_canvas(map_), "building 1 on the map"), at=BUILDING_ONE, name="click building 1 on the map again",
                wait=("lit", {"map": map_, "ids": [1, 1], "edit": edit, "says": "1 selected"}), hold=HOLD_RESULT)
        self.frame(d, edit, label)
        form = {"node": edit, "view": "action", "says": "North", "notes": {"interaction-mixed-height": "2 values: 20, 35"}}
        d.wait("editor_reads", args={**form, "field": ["interaction-field-height", "", None]},
               name="the form for both of building 1's parts, its height empty")
        d.click(self.within_reach(d, by_test_id(edit, "interaction-field-height"), "the height field"),
                name="click the height field", wait=("editor_reads", {**form, "field": ["interaction-field-height", "", True]}),
                hold=REST)
        d.type("99", name="type the height 99",
               wait=("editor_reads", {**form, "field": ["interaction-field-height", "99", True],
                                      "submit": ["Apply changes", False]}), hold=HOLD_RESULT)
        set_99 = [["set", "Set height to 99 on building_id 1"]]
        d.click(self.within_reach(d, by_test_id(edit, "interaction-form-submit"), "Apply changes"),
                name="apply the height to both parts",
                wait=("editor_reads", {"node": edit, "edits": set_99, "list": "1", "counts": r"0 removed, \d+ changed"}),
                hold=HOLD_RESULT)
        # Edit areas keeps its form after an Apply: its way back leads to the
        # layer's actions, where the still stops, as the guide's caption has it.
        actions = {"node": edit, "view": "actions", "active": "input_0"}
        d.click(self.within_reach(d, by_test_id(edit, "interaction-back"), "the way back to the Buildings layer"),
                name="back to the Buildings layer's actions after the edit", wait=("editor_reads", actions),
                hold=HOLD_RESULT)
        self.commit(d, edit, label)
        d.wait("editor_reads", args={**actions, "edits": set_99},
               name="the Buildings layer's actions, and the one edit committed")
        self.shoot(d, self.EDITS, {"node": node_box(edit)}, node=edit)


# --- run, then stills of what it drew ---------------------------------------------


class RunStills(CloseUps):
    """A seeded dataflow's copy opened and run off camera (Run All, then each
    of SETTLE done); on camera, each still's node framed at zoom 1, drawn
    where it then shows, let go of, and a still of it. Not a scene."""

    EXAMPLE = ""
    #: What Run All must end done before the take: (node, type).
    SETTLE: tuple = ()
    #: Each still: its name, its node, what it draws (map or chart), a label.
    SHOTS: tuple = ()

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.EXAMPLE), [node for node, _type in self.SETTLE])
        run_all(page, list(self.SETTLE), timeout_ms=RUN_MS)
        dismiss_toasts(page)

    def record(self, d) -> None:
        for still, node, kind, label in self.SHOTS:
            self.frame(d, node, label, drawn=kind)
            self.shoot(d, still, {"node": node_box(node)}, node=node)


class ComparisonCharts(RunStills):
    """scenarios/charts-carbon. Setup: a fresh account, Nine ways to chart
    scenario comparisons' copy opened and run off camera. On camera: the
    stacked bars with totals of a building's carbon framed, drawn, a still.

    Replaces main-4969472's charts-building-carbon, a 680x440 crop of the
    close-up scenario-charts-<the carbon dataset> of
    test_the_nine_charts_draw_their_scenarios_with_no_network (which refuses
    the network; this run does not)."""

    name = "comparisoncharts"
    take_seconds = 420.0
    EXAMPLE = "Nine ways to chart scenario comparisons"
    CARBON = "e4752aac-78c0-59c5-b95f-2f350fdc06dc"
    SETTLE = ((CARBON, "curio.vega-lite/stacked-bars-with-totals"),)
    SHOTS = (("scenarios/charts-carbon", CARBON, "chart", "the carbon chart"),)


# --- scoutshadow ------------------------------------------------------------------


class ScoutShadow(MapEditing):
    """scout/shadow-existing, scout/shadow-towers and scout/towers-lever.
    Setup: a fresh account, the Chicago Loop shadow's copy opened and run off
    camera; on the towers lever (Towers removed's Map Editor node, SCOUT's 15
    removed buildings in its code), as test_scout_shadow_e2e begins its rule:
    its Output tab, the Buildings layer, Remove areas, By a rule, and the
    rule's property height and test ">", which are native selects. On camera:
    each scenario's shadow map framed, drawn, a still; the lever framed, its
    rule's value clicked and 200 typed, the map lighting every building the
    rule matches; Remove; Commit edits, the lever and the nodes below it run;
    back to every layer; a still of the lever.

    Replaces main-9712294's shadow-map-existing and shadow-map-towers (526x350
    crops of the close-ups scout-shadow-map-existing and
    scout-shadow-map-towers-removed of
    test_two_building_sets_are_shadowed_charted_and_mapped) and main-52c719c's
    shadow-towers-lever (a 560x460 crop of scout-shadow-towers-lever, of
    test_an_edit_in_the_towers_lever_reaches_the_shadow_with_commit_edits)."""

    name = "scoutshadow"
    take_seconds = 660.0
    EXAMPLE = "Chicago Loop shadow with towers removed or edited"
    #: Each scenario's accumulated shadow map, both "Shadow map".
    EXISTING, TOWERS = "83fc7c29-f196-5f7d-9fe0-a412936dc4b8", "4d8f9df6-6320-538d-9d58-ec45cb2af5f4"
    #: The towers lever ("Remove towers"), the buildings map it feeds and is
    #: linked to, and the Bars chart of both means.
    LEVER, LEVER_MAP = "acfa08e6-b472-5174-9ff0-8e469d04c901", "549969fc-8e6a-574d-b9dc-aa38487f51c8"
    CHART = "d0e547ba-e7d6-52e1-9c0e-f047443b715c"
    MAPS = (("scout/shadow-existing", EXISTING, "Existing's shadow map"),
            ("scout/shadow-towers", TOWERS, "Towers removed's shadow map"))
    LEVER_STILL = "scout/towers-lever"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, frame_nodes, node_locator

        sign_in(page, ctx)
        open_dataflow(page, ctx, project_id(ctx, self.EXAMPLE),
                      [self.EXISTING, self.TOWERS, self.LEVER, self.LEVER_MAP, self.CHART])
        run_all(page, [(self.EXISTING, MAP_TYPE), (self.TOWERS, MAP_TYPE), (self.LEVER, EDIT_TYPE),
                       (self.LEVER_MAP, MAP_TYPE), (self.CHART, "curio.vega-lite/bars")], timeout_ms=RUN_MS)
        frame_nodes(page, [self.LEVER])
        open_tab_off_camera(page, self.LEVER, "output")
        lever = node_locator(page, self.LEVER)
        lever.get_by_test_id("interaction-layer-input_0").click()
        lever.get_by_test_id("interaction-action-remove").click()
        lever.get_by_test_id("interaction-remove-by-rule").click()
        row = lever.get_by_test_id("interaction-rule-0")
        row.get_by_label("Property", exact=True).select_option("height")
        row.get_by_label("Test", exact=True).select_option(">")
        release_off_camera(page)
        dismiss_toasts(page)

    def record(self, d) -> None:
        for still, node, label in self.MAPS:
            self.frame(d, node, label, drawn="map")
            self.shoot(d, still, {"node": node_box(node)}, node=node)

        lever, label = self.LEVER, "the towers lever"
        scouts = ["remove", "Remove building_id"]
        rule = {"node": lever, "view": "action", "says": "Remove areas where"}
        self.frame(d, lever, label)
        d.wait("editor_reads", args={**rule, "field": ["interaction-rule-value-0", "", None], "edits": [scouts]},
               name="the lever's rule on height, its value empty, SCOUT's removal listed", limit=30)
        d.click(self.within_reach(d, by_test_id(lever, "interaction-rule-value-0"), "the rule's value"),
                name="click the rule's value",
                wait=("editor_reads", {**rule, "field": ["interaction-rule-value-0", "", True]}), hold=REST)
        d.type("200", name="type 200",
               wait=("editor_reads", {**rule, "field": ["interaction-rule-value-0", "200", True],
                                      "matching": r"Matches [1-9]\d* areas? of [\d,]+"}), hold=HOLD_RESULT)
        d.wait("rule_lit", args={"edit": lever, "map": self.LEVER_MAP},
               name="the buildings map lights every building the rule matches")
        removed = [scouts, ["remove", "Remove where height > 200"]]
        d.click(self.within_reach(d, by_test_id(lever, "interaction-remove-picked"), "Remove"),
                name="remove the buildings taller than 200 m",
                wait=("editor_reads", {"node": lever, "edits": removed, "list": "2", "counts": r"\d+ removed, 0 changed"}),
                hold=HOLD_RESULT)
        self.commit(d, lever, label)
        self.back_to_layers(d, lever, label)
        d.wait("editor_reads", args={"node": lever, "view": "layers", "edits": removed},
               name="the lever's layers and its two removals, committed")
        self.shoot(d, self.LEVER_STILL, {"node": node_box(lever)}, node=lever)


# --- parkshade and scoutflood --------------------------------------------------------


class ParkShade(RunStills):
    """scout/park-change. Setup: a fresh account, Lower Manhattan park
    shade's copy opened and run off camera. On camera: Towers removed's map
    of each park's change in mean shadow framed, drawn, a still.

    Replaces main-9712294's park-change-towers, a 526x350 crop of the
    close-up park-shade-park-change-map-towers-removed of
    test_lower_manhattan_park_shade_e2e, which frames the map beside the node
    that feeds it; this frames the map alone, at zoom 1."""

    name = "parkshade"
    take_seconds = 540.0
    EXAMPLE = "Lower Manhattan park shade with towers removed or capped"
    PARK_MAP = "park-shade-removed-park-change-map"
    SETTLE = ((PARK_MAP, MAP_TYPE),)
    SHOTS = (("scout/park-change", PARK_MAP, "map", "Towers removed's park change map"),)


class ScoutFlood(RunStills):
    """scout/flood-change (the scout page's card), scout/flood-median,
    scout/flood-vulnerability and scout/flood-period. Setup: a fresh
    account, the Quad Cities flood dataflow's copy opened and run off camera.
    On camera, each framed at zoom 1, drawn, a still: the map of the change in
    flood depth, the Bars chart of the median depth, the map of social
    vulnerability, and the Grouped bars of the depth by period.

    Replaces main-9712294's flood-change-map and flood-vulnerability-map and
    main-03343c5's flood-median and flood-depth-period (526x350 crops of the
    close-ups scout-flood-depth-change-map, scout-flood-vulnerability-map,
    scout-flood-median-depth and scout-flood-depth-by-period of
    test_scout_flood_e2e)."""

    name = "scoutflood"
    take_seconds = 540.0
    EXAMPLE = "Quad Cities flood depth, nature-based solutions and vulnerability"
    CHANGE_MAP, MEDIAN = "d4e6f8a0-3b5c-4d7e-9f1a-2b4c6d8e0f13", "9c5f1b3e-7d80-4a2c-8f6a-2b3d7c9e5f84"
    VULNERABILITY, PERIOD = "28fa00cc-5faf-42cb-9671-afa3d95ddbb4", "bb62c9a0-42ab-47c8-b839-d173aa545017"
    SETTLE = ((CHANGE_MAP, MAP_TYPE), (MEDIAN, "curio.vega-lite/bars"), (VULNERABILITY, MAP_TYPE),
              (PERIOD, "curio.vega-lite/grouped-bars"))
    SHOTS = (("scout/flood-change", CHANGE_MAP, "map", "the depth change map"),
             ("scout/flood-median", MEDIAN, "chart", "the median depth chart"),
             ("scout/flood-vulnerability", VULNERABILITY, "map", "the vulnerability map"),
             ("scout/flood-period", PERIOD, "chart", "the depth by period chart"))


# --- scoutrouting ------------------------------------------------------------------


class ScoutRouting(RunStills):
    """scout/routes-map and scout/routing-duration. Setup: a fresh account,
    the rain and wind routing's copy opened and run off camera. On camera,
    each framed at zoom 1, drawn, let go of, a still: the Autark map of both
    routes over the roads of SCOUT's box, and the Bars chart of their
    durations.

    routing-duration replaces main-03343c5's routing-duration, a 526x350 crop
    of the close-up scout-routing-duration of
    test_two_routing_scenarios_are_mapped_and_charted. routes-map has no
    clips.json entry yet (its WebP came with the guide's commit 052651c):
    this still is its first, the counterpart of that test's close-up
    scout-routing-routes-map."""

    name = "scoutrouting"
    take_seconds = 420.0
    EXAMPLE = "Routing around rain and wind in downtown Chicago"
    ROUTES_MAP, DURATION = "6c0e8a4d-3b9f-4d21-a7e5-9f2b6d1c8e40", "1f8b6d2c-4e9a-4b53-9c7f-2a5e8d0b3f16"
    SETTLE = ((ROUTES_MAP, MAP_TYPE), (DURATION, "curio.vega-lite/bars"))
    SHOTS = (("scout/routes-map", ROUTES_MAP, "map", "the routes map"),
             ("scout/routing-duration", DURATION, "chart", "the duration chart"))


#: Batch E's scenes, which registry.py registers.
SCENES_E = (NodeSettings, SimpleView, Widgets, Chips, Functions, MapEdits, ComparisonCharts, ScoutShadow, ParkShade,
            ScoutFlood, ScoutRouting)

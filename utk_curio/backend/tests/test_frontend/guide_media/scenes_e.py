"""Run 12 of the guide's 2x re-record, close-ups at 2x: still scenes at
1280x752 CSS and device scale 2, each still what a CI frame gives today (the
plan's run 12, batch E of status row 6.2). Every on-camera step is a real X
event through the driver; setup, off camera, opens or seeds the dataflow,
runs it, and sets what only a native select can set.

A node's close-up is framed as save_node_closeup frames it (frame_nodes, at
most 100%): the scripted fit centres the node at zoom 1, the pointer rests on
the bare pane, a click there lets go of a node that a click inside it
selected (the routing test's _release_nodes, so its header tools hide), no
tooltip or toast shows, and the still keeps the node's box beside it.

* nodesettings: example 01's first node's gear; the Node settings dialog
  (authoring-nodes/node-settings, the authoring-nodes page's card).
* simpleview: Simple View images, its producer run off camera; the Simple
  View's three cards (visualization/simple-view).
* widgets: Widget controls, seeded with two Python nodes; on the reader, the
  Add widget form filled for a slider (widgets/add-widget); on the source,
  its five widgets on the Widgets tab (widgets/widgets-tab, the widgets
  page's card) and its code's chips (widgets/code-chips).
* chips: interaction-vega run off camera; the chart's input_0 tag hovered
  (scenarios/chip-preview) and its columns opened (scenarios/input-lines);
  then the Chicago Loop shadow's Bars chart with Scenarios open
  (scenarios/chart-header).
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
from pathlib import Path

from . import scenes as base
from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, NotYet, TakeFailed
from .driver import target as T
from .scenes import (MENU, MODAL, PROJECT_CARDS, SCREEN_CSS, SHOWN_JS, Scene, fill, listing, node_box,
                     open_dataflow, project_id, run_all, sign_in)

#: Curio's one tooltip (TooltipLayer), as a still's box.
TIP = '[role="tooltip"][data-curio-tooltip]'
#: The projects page's list, one of its cards by the id a check found, and
#: the details drawer's Open dataflow.
PROJECTS_SCROLL = '[data-curio-projects-scroll="true"]'
CARD = f'{PROJECTS_SCROLL} [data-project-id="%%card%%"]'
OPEN_DATAFLOW = 'button:text-is("Open dataflow")'
RUN_ALL = '#tools-menu button[aria-label="Run all nodes"]'
#: How long a Run All of a shipped dataflow may take, off camera, in ms.
RUN_MS = 600000
MAP_TYPE = "curio.builtin/autk-grammar"
PYTHON_TYPE = "curio.builtin/python-computation"
LOADER_TYPE = "curio.builtin/data-loading"
EDIT_TYPE = "curio.builtin/edit-features"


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


def by_test_id(node_id: str, name: str) -> str:
    return in_node(node_id, f'[data-testid="{name}"]')


#: ``({node, key}) => {active} | null``: the node's tab *key*.
TAB_JS = r"""({node, key}) => {
    const tab = document.querySelector(`.react-flow__node[data-id="${node}"] .nav-link[data-rr-ui-event-key="${key}"]`);
    return tab ? {active: tab.classList.contains('active')} : null;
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

#: ``(sel) => n``: how many elements *sel* finds that show a box.
SHOWN_COUNT_JS = r"""(sel) => [...document.querySelectorAll(sel)].filter((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
}).length"""

#: ``(sel) => scrollTop | null``.
SCROLL_TOP_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.scrollTop : null; }"""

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
            cards: el.querySelectorAll('[id^="imageBox_content_"]').length,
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

#: ``(id) => state | null``: what an Autark node's map draws and lights, per
#: table (window.__curio_mapState: pick, lit, positions, drawn, rows).
MAP_STATE_JS = r"""(id) => (window.__curio_mapState ? window.__curio_mapState(id) : null)"""

#: ``(name) => [id]``: the project cards whose title is *name*.
CARD_IDS_JS = r"""(name) => [...document.querySelectorAll('[data-curio-projects-scroll="true"] [data-project-id]')]
    .filter((card) => [...card.querySelectorAll('span')].some((s) => (s.textContent || '').trim() === name))
    .map((card) => card.getAttribute('data-project-id'))"""

#: ``(sel) => bool``: the point a card is clicked at (its middle, 30% down)
#: shows the card, not what its list hides it under.
IN_VIEW_JS = r"""(sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height * 0.3);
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

#: ``() => {...}``: each node's run status, and how many are running.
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


def repo_root() -> Path:
    from ..utils import REPO_ROOT

    return Path(REPO_ROOT)


def example_spec(file: str) -> dict:
    """A shipped dataflow, by its path under docs/examples/."""
    return json.loads((repo_root() / "docs" / "examples" / file).read_text(encoding="utf-8"))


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
    page.wait_for_function("(args) => { const el = document.querySelector(`.react-flow__node[data-id=\"${args[0]}\"] "
                           ".nav-link[data-rr-ui-event-key=\"${args[1]}\"]`); return !!el && el.classList.contains('active'); }",
                           arg=[node_id, key], timeout=10000)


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
    opened with clicks, the projects page and Run All. Not a scene."""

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

    # --- checks --------------------------------------------------------------

    def check_tab_open(self, page, args):
        """The node's tab *key* active, its pane still."""
        tab = page.evaluate(TAB_JS, {"node": args["node"], "key": args["key"]})
        if not (tab and tab["active"]):
            return NotYet(f"{args['node']}'s {args['key']} tab reads {tab}")
        return self.held(page, f"pane {args['node']}", pane_of(args["node"]))

    def check_category_open(self, page, args):
        """The node's chips of *category* shown, and *has* among them."""
        node, category = args["node"], args["category"]
        if not page.evaluate(SHOWN_JS, chips_of(node, category)):
            return NotYet(f"{node}'s {category} chips show no box")
        if args.get("has") and not page.evaluate(SHOWN_JS, args["has"]):
            return NotYet(f"{args['has']} shows no box")
        return self.held(page, f"chips {node} {category}", chips_of(node, category), 0.4)

    def check_view_drawn(self, page, args):
        """After a fit: node *node* done, its *kind* drawn where it now shows
        (a map read off the screen, its camera tour over; a chart; Simple
        View's cards with their images), and two pictures of the node in a
        row the same."""
        node, kind = args["node"], args.get("kind", "chart")
        view = page.evaluate(VIEW_JS, node)
        if not view:
            return NotYet(f"no node {node} on the canvas")
        if view["status"] == "error":
            raise TakeFailed(f"{node} shows an error: {view['error']}")
        if view["status"] not in (None, "done"):
            return NotYet(f"{node} is {view['status']}")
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
            if view["cards"] < want or view["images"] < want or view["pending"]:
                return NotYet(f"{node} shows {view['cards']} cards, {view['images']} images, {view['pending']} loading")
        box = self.held(page, f"view {node}", node_box(node), 0.5)
        if not box:
            return box
        now = picture(page, node_box(node))
        before = self.state.get(f"picture {node}")
        self.state[f"picture {node}"] = now
        if not same_picture(before, now):
            return NotYet(f"{node} still changes on the screen")
        return {"view": view, **box}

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
        *parts*: a preview that has read what it shows."""
        from ..utils import tooltips_on_screen

        tips = tooltips_on_screen(page, args["target"])
        if len(tips) != 1:
            return NotYet(f"{len(tips)} tooltips on screen: {[t.get('text') for t in tips]}")
        text = " ".join((tips[0].get("text") or "").split())
        missing = [part for part in args["parts"] if part not in text]
        if missing or not tips[0].get("target"):
            return NotYet(f"the tooltip (on its target: {bool(tips[0].get('target'))}) lacks {missing}: {text[:300]}")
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

    # The projects page, the canvas it opens, and Run All.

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

    def check_run_over(self, page, args):
        """No node running and none failed (a failure ends the take), held
        for a second: a run that has not started yet shows the same, so the
        step before it waits for its own sign."""
        got = page.evaluate(STATUSES_JS)
        if got["failed"]:
            raise TakeFailed(f"nodes failed: {got['failed']}")
        if got["running"]:
            self.state.pop("run over", None)
            return NotYet(f"running: {got['running'][:6]}")
        since = self.state.setdefault("run over", time.monotonic())
        if time.monotonic() - since < 1.0:
            return NotYet("no node running, for less than a second")
        return {"over": True}

    # --- steps the scenes share ------------------------------------------------

    def frame(self, d, node: str, label: str, *, zoom: float = 1.0, drawn: str | None = None) -> None:
        """Stills only: *node* centred at *zoom* by the scripted animated fit;
        with *drawn* (map, chart, cards), drawn where it then shows (cut: a
        map or a chart can take a while to draw again)."""
        d.fit({"center": node, "zoom": zoom}, name=f"frame {label}", hold=0.8)
        if drawn:
            d.cut("view_drawn", args={"node": node, "kind": drawn}, name=f"{label} drawn in the frame", limit=90)

    def open_tab(self, d, node: str, key: str, label: str) -> None:
        """The node's tab *key* clicked, unless it is open (read as take 1
        records; a play does what take 1 did)."""
        tab = d.page.evaluate(TAB_JS, {"node": node, "key": key})
        if tab and tab.get("active"):
            return
        d.click(T(tab_of(node, key), f"{label}'s {key} tab"), name=f"open {label}'s {key} tab",
                wait=("tab_open", {"node": node, "key": key}), hold=HOLD_RESULT)

    def open_category(self, d, node: str, category: str, label: str, *, has: str | None = None,
                      cut: bool = False) -> None:
        """The node's chip category *category* clicked open, unless it is."""
        if d.page.evaluate(EXPANDED_JS, category_of(node, category)) == "true":
            return
        wait = {"check": "category_open", "args": {"node": node, "category": category, "has": has}, "limit": 45}
        if cut:
            wait["cut"] = True
        d.click(T(category_of(node, category), f"{label}'s {category} chips"), name=f"open {label}'s {category} chips",
                wait=wait, hold=HOLD_OPENED)

    def shoot(self, d, still: str, boxes: dict, *, node: str, release: bool = True) -> None:
        """The pointer on a bare spot; with *release*, a click there when the
        node still shows its header tools (a click inside it selected it or
        holds its focus, which the CI frame's dispatched clicks did not); no
        tooltip or toast; the 2x still."""
        d.move(BARE, name=f"rest on a bare spot ({still})", hold=REST)
        if release and any(opacity > 0 for opacity in d.page.evaluate(TOOLS_JS, node) or []):
            d.click(BARE, name=f"click the bare pane, so the node lets go ({still})",
                    wait=("tools_hidden", {"node": node}), hold=REST)
        d.wait("no_tooltip", name=f"no tooltip ({still})")
        d.wait("no_toast", name=f"no toast ({still})", limit=30)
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
        card = T(CARD, f"{name}'s card")
        if not d.page.evaluate(IN_VIEW_JS, fill(CARD, self.ids)):
            d.reveal(card, at=(0.5, 0.3), name=f"bring {name}'s card into view")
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
        d.wait("no_toast", name="no toast", limit=30)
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
        d.fit({"center": self.VIEWER, "zoom": 1.1}, name="frame the Simple View", hold=0.8)
        d.cut("view_drawn", args={"node": self.VIEWER, "kind": "cards", "cards": 3},
              name="its three cards drawn, each image loaded", limit=90)
        self.shoot(d, self.STILL, {"node": node_box(self.VIEWER)}, node=self.VIEWER)


SCENES_E = {scene.name: scene for scene in (NodeSettings, SimpleView)}

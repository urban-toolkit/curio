"""Batch D's drafts: runs 15 to 17 of the guide's 2x re-record (status row
6.2), first drafts for the dry run, which collects every problem in one pass.

Run 15, video and camera examples, on dev.urbantk.org from the runner's
Chrome (1280x752, a hosted guest; the take's backend address script undone
for dev's page, as batch B's monitor scene does it, DEV_READS_DEV):

* sideseeingobjects: the projects page's Computer vision tag; example 31
  opened from its card and run (Track Objects' wait cut); fit view; Simple
  View plays the walk, the swimlane and the map following it. Window
  video-examples/objects-along-a-walk; still video-examples/walk-dataflow
  after it.
* sideseeingblocks: example 33, opened off camera, run (the wait cut); fit
  view; a block plays in Simple View, the map following it. Window
  video-examples/frames-and-blocks.
* idotcrossings: example 32's canvas, opened off camera; Share > Open
  dashboard; its eight tiles (their first run cut); the camera set to W065;
  Frames from clicked (a recorder gap, below); the tiles it reaches run again
  (cut); the Frames tile. Window video-examples/rail-crossings; still
  video-examples/idot-cells after it.

Run 16, more examples, stills only (1920x1200, the job's stack): each example
opened from the projects page (its card, Open dataflow), Run all, framed on
its main view by the app's animated fit, a 2x still, File > Go to projects.

* examplesstorage: examples 18 to 23, data-catalog/.
* examplespytorch: examples 27 to 30, model-catalog/.
* examplesautark: examples 34 to 39, visualization/.

Run 17, what the catalogs ship, stills only (1920x1200). Each loop's list is
read from the running catalog in record() and written into its first wait's
args; that wait reads the catalog again in every take and fails naming any
item new or gone since. record() writes catalogs/<kind>/items.json beside the
stills, each item's title and one line as the catalog gives them; the same
list lands in take.json under the wait's ``checked`` in both takes.

* catalogscenarios: the scenario sets of example 06, Crown Heights, the
  comparison charts and Building heights (the test dataflows seeded off
  camera), each project opened and run once, each set's outcome chart or
  map framed with its Scenarios chips open.
* catalogscenariosscout: the same for SCOUT's four dataflows.
* catalogmodels: DDRNet23-Slim, Deep Umbra and the weather GNN at work (their
  example or dataflow run, the model's node and its view framed); a model no
  example runs, its details; then the Urban Heat Vulnerability Index's
  details from the Node Catalog.
* catalogdatasets: each dataset the Data Catalog drawer lists, but the
  bucket collections, its details with the preview it shows.
* catalogdev, on dev as a guest: SAM 3 at work on example 31, and the
  bucket collections' details.

Recorder gaps these drafts name rather than fake: Share > Open dashboard
opens a tab, which a play take does not follow (record() moves the driver to
it); Frames from is a native select, whose list Chrome draws outside the
page; a play take has no handle on its stills folder, so items.json is
take 1's.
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
from .scenes import MENU, MODAL, PROJECT_CARDS, STILL_CSS, Scene, node_box, steady_count

DEV = "https://dev.urbantk.org"
#: The take points every page of its browser at the job's backend
#: (``window.__CURIO_BACKEND_URL__``, which the page reads first); dev's own
#: page must read dev's. The same script as batch B's monitor scene.
DEV_READS_DEV = """\
if (location.hostname === 'dev.urbantk.org') {
    try { delete window.__CURIO_BACKEND_URL__; } catch (e) { window.__CURIO_BACKEND_URL__ = undefined; }
}"""
GUEST = re.compile(r"continue as guest", re.I)
#: The repository secrets a dev scene would sign in with if dev stopped
#: offering a guest, or a guest could not run the example. The account does
#: not exist: no scene reads them yet.
ACCOUNT_SECRETS = ("CURIO_GUIDE_DEV_USERNAME", "CURIO_GUIDE_DEV_PASSWORD")

PROJECTS_SCROLL = '[data-curio-projects-scroll="true"]'
#: The project card a check found by its title, under the role ``card``.
CARD = f'{PROJECTS_SCROLL} [data-project-id="%%card%%"]'
OPEN_DATAFLOW = 'button:text-is("Open dataflow")'
RAIL_TAG = 'aside[aria-label="Filter dataflows"] button[data-curio-rail-section="tags"][data-curio-rail-value="{}"]'
RUN_ALL = '#tools-menu button[aria-label="Run all nodes"]'
FIT_VIEW = "button.react-flow__controls-fitview"
#: Share > Open dashboard is a link (``a``), which scenes.menu_item, a
#: button's role, does not find.
OPEN_DASHBOARD = 'a[data-testid="open-dashboard-link"]'
DATA_DRAWER = '[data-curio-dataset-catalog-drawer="true"]'
DATASETS_TRIGGER = '#datasets-palette button[aria-haspopup="true"]'
BROWSE_DATA = '#datasets-palette button:has-text("Browse Data Catalog")'
#: The open dialog's own X (ModalShell's Close), as batch B closes a
#: skill's details. It has no tooltip, so no tooltip wait comes before it.
CLOSE_DIALOG = f'{MODAL} > button[aria-label="Close"]'
#: How long a Run All of a shipped example may take, off camera or cut.
RUN_LIMIT = 900.0


def play_button(node_id: str, card: int = 0) -> str:
    """Simple View's Play on card *card* of node *node_id* (ImageCardGrid)."""
    return f'#imageBox_content_{node_id}_{card} button'


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def one_line(text) -> str:
    """The first line of *text*, as the catalog gives it."""
    lines = [line.strip() for line in str(text or "").strip().splitlines() if line.strip()]
    return lines[0] if lines else ""


def repo_root() -> Path:
    from ..utils import REPO_ROOT

    return Path(REPO_ROOT)


def example_spec(file: str) -> dict:
    """A shipped dataflow, by its path under docs/examples/."""
    return json.loads((repo_root() / "docs" / "examples" / file).read_text(encoding="utf-8"))


def node_ids(spec: dict) -> list[str]:
    return [n["id"] for n in (spec.get("dataflow") or {}).get("nodes") or []]


def site_of(spec: dict) -> list[str]:
    """What of *spec* CI runs on a stand-in (utils/stand_ins.py): a scene on
    the job's stack refuses such a dataflow, which is taken on dev."""
    from ..utils.stand_ins import declared_bucket_collections, declared_stand_ins

    return declared_stand_ins(spec) + declared_bucket_collections(spec)


#: ``(path) => {status, body}``: a GET of the backend the page talks to, with
#: the page's own sign-in, off camera.
PAGE_GET_JS = r"""async (path) => {
    const injected = window.__CURIO_BACKEND_URL__;
    const meta = document.querySelector('meta[name="curio-backend-url"]');
    const base = (typeof injected === 'string' && injected) || (meta && meta.getAttribute('content')) || '';
    const found = document.cookie.match(/(?:^|;\s*)session_token[^=]*=([^;]*)/);
    const headers = found ? {Authorization: 'Bearer ' + decodeURIComponent(found[1])} : {};
    const answer = await fetch(base.replace(/\/+$/, '') + path, {headers});
    const text = await answer.text();
    let body = null;
    try { body = JSON.parse(text); } catch (e) { body = text.slice(0, 400); }
    return {status: answer.status, body};
}"""


def page_get(page, path: str):
    got = page.evaluate(PAGE_GET_JS, path)
    if got["status"] != 200:
        raise TakeFailed(f"GET {path} answered {got['status']}: {str(got['body'])[:300]}")
    return got["body"]


#: ``(name) => [id]``: the project cards whose title is *name*.
CARD_IDS_JS = r"""(name) => [...document.querySelectorAll('[data-curio-projects-scroll="true"] [data-project-id]')]
    .filter((card) => [...card.querySelectorAll('span')].some((s) => (s.textContent || '').trim() === name))
    .map((card) => card.getAttribute('data-project-id'))"""

#: ``() => [title]``: the titles of the project cards listed, in order.
CARD_TITLES_JS = r"""() => [...document.querySelectorAll('[data-curio-projects-scroll="true"] [data-project-id]')]
    .map((card) => {
        const body = card.children[1];
        const first = body ? body.querySelector('span') : null;
        return first ? (first.textContent || '').trim() : '';
    })"""

#: ``(ids) => {...}``: what the canvas shows of the dataflow it opens.
CANVAS_OPEN_JS = r"""(ids) => {
    const title = document.querySelector('[data-curio-canvas-title] h1');
    const text = title ? (title.textContent || '').trim() : null;
    return {path: location.pathname, rail: !!document.querySelector('#tools-menu'), flow: !!window.__curio_reactFlow,
            title: text, opening: !text || /^Opening dataflow/.test(text),
            nodes: ids.filter((id) => document.querySelector(`.react-flow__node[data-id="${id}"]`)).length,
            want: ids.length, runAll: !!document.querySelector('#tools-menu button[aria-label="Run all nodes"]')};
}"""

#: ``() => true``: Run All's guard watched from now on (utils/run_all.py's
#: watch, which reads the button's ``data-run-active``): a run that started
#: and ended between two reads is still seen.
RUN_WATCH_JS = r"""() => {
    const root = document.querySelector('#tools-menu');
    if (!root) return false;
    if (window.__guideRunWatch) window.__guideRunWatch.observer.disconnect();
    const watch = {started: 0, ended: 0};
    watch.observer = new MutationObserver((records) => {
        for (const record of records) {
            if (record.attributeName !== 'data-run-active') continue;
            if (record.oldValue === 'true') watch.ended += 1;
            else watch.started += 1;
        }
    });
    watch.observer.observe(root, {subtree: true, attributes: true, attributeFilter: ['data-run-active'],
                                  attributeOldValue: true});
    window.__guideRunWatch = watch;
    return true;
}"""

#: ``() => {started, ended, active, watched}``: Run All's guard.
RUN_READ_JS = r"""() => {
    const b = document.querySelector('#tools-menu button[aria-label="Run all nodes"], #tools-menu button[aria-label="Cancel run"]');
    const w = window.__guideRunWatch;
    return {started: w ? w.started : 0, ended: w ? w.ended : 0, watched: !!w,
            active: !!b && b.getAttribute('data-run-active') === 'true'};
}"""

#: ``() => {id: [status, error] | null}``: each node's run status.
STATUSES_JS = r"""() => Object.fromEntries([...document.querySelectorAll('.react-flow__node')].map((el) => {
    const s = el.querySelector('[data-curio-node-status]');
    return [el.getAttribute('data-id'),
            s ? [s.getAttribute('data-curio-node-status'), (s.getAttribute('data-curio-node-error') || '').slice(0, 300)] : null];
}))"""

#: ``(ids) => [{...}]``: what each node shows: its status, its drawn charts,
#: its images loaded and not yet, Simple View's cards and text, and whether
#: it holds an Autark view (read off the screen, map_drawn).
VIEWS_JS = r"""(ids) => ids.map((id) => {
    const el = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    if (!el) return {id, there: false};
    const s = el.querySelector('[data-curio-node-status]');
    const sized = (e) => { const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4; };
    const imgs = [...el.querySelectorAll('img')];
    const text = el.querySelector('[data-curio-node-text="true"]');
    return {id, there: true, status: s ? s.getAttribute('data-curio-node-status') : null,
            charts: [...el.querySelectorAll('canvas, svg.marks')].filter(sized).length,
            images: imgs.filter((i) => i.complete && i.naturalWidth > 0).length,
            pending: imgs.filter((i) => !(i.complete && i.naturalWidth > 0)).length,
            cards: el.querySelectorAll('[id^="imageBox_content_"]').length,
            text: text ? (text.textContent || '').trim().length : 0,
            autk: !!el.querySelector('[id^="autk-grammar-map-"], [id^="autk-grammar-plot-"]')};
})"""

#: ``(id) => {...} | null``: the first player in node *id*.
VIDEO_JS = r"""(id) => {
    const v = document.querySelector(`.react-flow__node[data-id="${id}"] video`);
    return v ? {paused: v.paused, at: v.currentTime, ready: v.readyState, error: v.error ? v.error.code : null,
                ended: v.ended} : null;
}"""

#: ``(label) => bool``: a dialog asks to confirm with *label*.
ASKS_JS = r"""(label) => [...document.querySelectorAll('[data-curio-modal-shell="true"] button')]
    .some((b) => (b.innerText || '').trim() === label && !b.disabled)"""

#: ``(sel) => value | null``: the first element *sel* finds's aria-pressed.
PRESSED_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.getAttribute('aria-pressed') : null; }"""

#: ``([sel, value]) => bool | null``: whether the radio of *value* inside
#: *sel* is checked.
RADIO_JS = r"""([sel, value]) => {
    const radio = [...document.querySelectorAll(sel + ' input[type="radio"]')].find((i) => i.value === value);
    return radio ? radio.checked : null;
}"""

#: ``(sel) => value | null``: a select's value.
VALUE_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.value : null; }"""

#: ``(sel) => value | null``: the first element *sel* finds's aria-expanded.
EXPANDED_JS = r"""(sel) => { const el = document.querySelector(sel); return el ? el.getAttribute('aria-expanded') : null; }"""


def picture(page, selector: str):
    """*selector*'s first element as Chrome draws it, or None off screen."""
    from PIL import Image

    box = page.locator(selector).first.bounding_box()
    if not box or box["width"] < 8 or box["height"] < 8:
        return None
    width, height = page.evaluate("() => [innerWidth, innerHeight]")
    if box["x"] < 0 or box["y"] < 0 or box["x"] + box["width"] > width or box["y"] + box["height"] > height:
        return None
    return Image.open(BytesIO(page.screenshot(clip=box, scale="css", caret="initial"))).convert("RGB")


def map_drawn(page, node_id: str):
    """Whether node *node_id*'s Autark map shows drawn, read off the screen
    as scenes.Autark.map_drawn reads it (a read of the WebGPU canvas comes
    back empty in headed Chrome): True with no map in the node (a plot, or a
    node that only computes), None while the map is off screen."""
    sel = f'.react-flow__node[data-id="{node_id}"] [id^="autk-grammar-map-"]'
    if page.locator(sel).count() == 0:
        return True
    seen = picture(page, sel)
    if seen is None:
        return None
    width, height = seen.size
    middle = seen.crop((int(width * 0.3), int(height * 0.25), int(width * 0.7), int(height * 0.6)))
    colours = middle.getcolors(maxcolors=4096)
    return colours is None or len(colours) > 24


def dev_guest(page, ctx) -> None:
    """Off camera: dev's page reading dev's backend, Continue as Guest (on
    dev's first page, else on its sign-in page), and the projects page with
    its cards. A dev with no guest fails the take naming the secrets a
    recording account would read (ACCOUNT_SECRETS)."""
    from ..utils.capture_waits import _wait_for_webfont

    page.context.add_init_script(DEV_READS_DEV)
    page.goto(DEV, wait_until="load", timeout=120000)
    guest = page.get_by_role("button", name=GUEST)

    def offered() -> bool:
        try:
            guest.first.wait_for(state="visible", timeout=15000)
            return True
        except Exception:
            return False

    if not offered():
        page.goto(f"{DEV}/auth/signin", wait_until="load", timeout=120000)
        if not offered():
            raise TakeFailed(f"dev offers no Continue as Guest ({page.url}); a recording account would sign in with "
                             f"the repository secrets {' and '.join(ACCOUNT_SECRETS)}, which do not exist yet")
    guest.first.click()
    page.wait_for_url(re.compile(r"/projects"), timeout=60000)
    page.get_by_role("link", name="Projects", exact=True).wait_for(timeout=60000)
    page.locator(PROJECT_CARDS).first.wait_for(state="visible", timeout=60000)
    _wait_for_webfont(page)
    ctx.notes["dev"] = {"url": page.url, "cards": steady_count(page, PROJECT_CARDS)}


def open_dev_example(page, ctx, name: str, nodes: list[str]) -> str:
    """Off camera, on dev's projects page: the example *name*'s canvas, as its
    card's Open dataflow navigates (``/dataflow/<id>``), its nodes there."""
    from ..utils.capture_waits import _wait_for_webfont, wait_for_dataflow_open

    found = page.evaluate(CARD_IDS_JS, name)
    if len(found) != 1:
        raise TakeFailed(f"dev's projects page lists {len(found)} cards titled {name!r}")
    page.goto(f"{DEV}/dataflow/{found[0]}", wait_until="load", timeout=120000)
    page.locator("#tools-menu").wait_for(state="visible", timeout=60000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=60000)
    for node_id in nodes:
        page.locator(node_box(node_id)).wait_for(state="attached", timeout=60000)
    wait_for_dataflow_open(page)
    _wait_for_webfont(page)
    page.evaluate(RUN_WATCH_JS)
    ctx.notes["example"] = {"name": name, "id": found[0], "url": page.url}
    return found[0]


class Flows(Scene):
    """What the batch's scenes share: the projects page, a canvas opened, Run
    All and its end, players, catalogs and their items. Not a scene."""

    # --- the projects page and the canvas ------------------------------------

    def check_card_found(self, page, args):
        """On the projects page, the one card titled *name*, its id kept as
        *role*'s, the cards listed as many as the read before."""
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
        ready."""
        card = f'{PROJECTS_SCROLL} [data-project-id="{self.ids.get(args.get("role", "card"))}"]'
        if page.evaluate(PRESSED_JS, card) != "true":
            return NotYet(f"{args.get('name')}'s card is not pressed")
        return self.steady(page, "open", OPEN_DATAFLOW, held=0.3)

    def check_canvas_open(self, page, args):
        """The canvas of the dataflow just opened: its title read, its nodes
        *nodes* there, Run all shown, the canvas still; Run All's guard
        watched from then on (run_started, run_ended)."""
        got = page.evaluate(CANVAS_OPEN_JS, list(args.get("nodes") or []))
        if not (got["path"].startswith("/dataflow/") and got["rail"] and got["flow"] and not got["opening"]
                and got["nodes"] == got["want"] and got["runAll"]):
            return NotYet(f"the canvas reads {got}")
        box = self.steady(page, "canvas", ".react-flow", held=0.5)
        if not box:
            return box
        page.evaluate(RUN_WATCH_JS)
        return got

    def check_run_started(self, page, args):
        got = page.evaluate(RUN_READ_JS)
        if not got["watched"]:
            page.evaluate(RUN_WATCH_JS)
        return got if (got["started"] > 0 or got["active"]) else NotYet(f"Run All has not started: {got}")

    def check_run_ended(self, page, args):
        """The run over: Run All's guard released after it started, no node
        running, none failed (a failure ends the take), and each of *views*
        done and drawn (VIEWS_JS; an Autark map off the screen, map_drawn)."""
        guard = page.evaluate(RUN_READ_JS)
        statuses = page.evaluate(STATUSES_JS) or {}
        failed = {node: s[1] for node, s in statuses.items() if s and s[0] == "error"}
        if failed:
            raise TakeFailed(f"nodes failed: {failed}")
        running = sorted(node for node, s in statuses.items() if s and s[0] == "running")
        if guard["active"] or running or (guard["started"] and guard["ended"] < guard["started"]):
            return NotYet(f"the run is on: guard {guard}, running {running[:6]}")
        views = self.views_drawn(page, args.get("views") or [])
        if not isinstance(views, dict):
            return views
        return {"guard": guard, "views": views,
                "statuses": {status: sum(1 for s in statuses.values() if s and s[0] == status)
                             for status in ("idle", "done")}}

    def views_drawn(self, page, ids):
        """Each of *ids* done and drawn, else a NotYet saying which is not."""
        out = {}
        for view in page.evaluate(VIEWS_JS, list(ids)):
            if not view["there"]:
                return NotYet(f"no node {view['id']}")
            if view["status"] not in (None, "done"):
                return NotYet(f"{view['id']} is {view['status']}")
            if view["pending"]:
                return NotYet(f"{view['id']} has {view['pending']} images loading")
            drawn = map_drawn(page, view["id"]) if view["autk"] else True
            if drawn is False:
                return NotYet(f"{view['id']}'s map shows nothing drawn in its middle")
            if not (view["autk"] or view["charts"] or view["images"] or view["cards"] or view["text"]):
                return NotYet(f"{view['id']} shows nothing yet: {view}")
            out[view["id"]] = {"charts": view["charts"], "images": view["images"], "cards": view["cards"],
                               "map": drawn}
        return out

    def check_view_drawn(self, page, args):
        """After a fit: node *node* drawn where it now shows, and still."""
        views = self.views_drawn(page, [args["node"]])
        if not isinstance(views, dict):
            return views
        if views[args["node"]]["map"] is None:
            return NotYet(f"{args['node']}'s map is off the screen")
        box = self.steady(page, f"view {args['node']}", node_box(args["node"]), held=0.5)
        return views if box else box

    def check_left_canvas(self, page, args):
        """After File > Go to projects: the projects page, or the question
        about unsaved changes."""
        if page.evaluate(ASKS_JS, "Discard and continue"):
            return {"question": True}
        return self.check_projects_page(page, args)

    def check_projects_page(self, page, args):
        if not page.url.rstrip("/").endswith("/projects") or not page.locator(PROJECT_CARDS).count():
            return NotYet(f"not on the projects page with its cards: {page.url}")
        box = self.steady(page, "projects", PROJECTS_SCROLL, held=0.5)
        return {"projects": True} if box else box

    # --- players -----------------------------------------------------------

    def check_video_playing(self, page, args):
        """Node *node*'s player plays: not paused, past its first frames; the
        pictures of *follow* (selectors) kept, for followed."""
        got = page.evaluate(VIDEO_JS, args["node"])
        if not got:
            return NotYet(f"no player in {args['node']}")
        if got["error"] is not None:
            raise TakeFailed(f"{args['node']}'s player failed: {got}")
        if got["paused"] or got["at"] < 0.3:
            return NotYet(f"{args['node']}'s player stands at {got['at']:.2f} s, paused {got['paused']} (a "
                          f"start the browser refused stays paused)")
        self.state["before"] = {sel: picture(page, sel) for sel in args.get("follow") or []}
        return got

    def check_followed(self, page, args):
        """Each picture kept by video_playing changed while the player played."""
        from ..utils import changed_pixels
        from ..utils.interactions import INTERACTION_MIN_CHANGED_PIXELS

        out = {}
        for sel, before in (self.state.get("before") or {}).items():
            now = picture(page, sel)
            if before is None or now is None or before.size != now.size:
                return NotYet(f"{sel} was or is off the screen, or moved")
            changed = changed_pixels(before, now)
            if changed <= INTERACTION_MIN_CHANGED_PIXELS:
                return NotYet(f"{sel} changed {changed} pixels while the video played")
            out[sel] = changed
        return out or NotYet("nothing kept to compare")

    # --- catalogs ----------------------------------------------------------

    def live_items(self, page, kind: str) -> list[dict]:
        """The running catalog's items of *kind*, each {id, title, line}."""
        raise NotImplementedError

    def shipped(self, kind: str) -> list[str] | None:
        """The ids of *kind* the checkout ships, read from its files in
        setup, when the scene knows them."""
        return self.state.get(f"shipped:{kind}")

    def check_catalog_is(self, page, args):
        """The running catalog lists the items take 1 read (*items*), no more
        and no fewer; their titles and lines, for take.json, and how the list
        differs from what the checkout ships."""
        live = self.live_items(page, args["kind"])
        ids = [item["id"] for item in live]
        new = sorted(set(ids) - set(args["items"]))
        gone = sorted(set(args["items"]) - set(ids))
        if new or gone:
            raise TakeFailed(f"the {args['kind']} catalog changed since take 1: new {new}, gone {gone}")
        got = {"items": live, "count": len(live)}
        shipped = self.shipped(args["kind"])
        if shipped is not None:
            got["unlike_the_checkout"] = {"not_shipped": sorted(set(ids) - set(shipped)),
                                          "not_listed": sorted(set(shipped) - set(ids))}
            self.notes[f"{args['kind']} unlike the checkout"] = got["unlike_the_checkout"]
        return got

    def write_items(self, d, folder: str, items: list[dict], *, file: str = "items.json") -> None:
        """catalogs/<folder>/items.json (or *file*) beside the stills: take
        1's (a play take has no handle on its stills folder)."""
        path = d.stills / "catalogs" / folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"items": items}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # --- steps the scenes share --------------------------------------------

    def open_from_projects(self, d, name: str, nodes: list[str], *, limit: float = 120.0) -> None:
        """On the projects page: *name*'s card, then Open dataflow."""
        d.wait("card_found", args={"name": name, "role": "card"}, name=f"{name}'s card listed")
        d.click(T(CARD, f"{name}'s card"), at=(0.5, 0.3), name=f"select {name}",
                wait=("selected", {"name": name, "role": "card"}), hold=HOLD_RESULT)
        d.click(T(OPEN_DATAFLOW, "Open dataflow"), name=f"open {name}",
                wait={"check": "canvas_open", "args": {"nodes": nodes}, "limit": limit}, hold=HOLD_OPENED)

    def run_all(self, d, views: list[str], *, name: str, limit: float = RUN_LIMIT) -> None:
        d.click(T(RUN_ALL, "Run all nodes"), name=f"Run all ({name})",
                wait={"check": "run_started", "args": {}, "limit": 30}, hold=REST)
        d.cut("run_ended", args={"views": views}, name=f"{name} runs (cut)", limit=limit)

    def back_to_projects(self, d, name: str) -> None:
        """File > Go to projects, and Discard and continue when the canvas
        asks (read in the recording: a play take replays what it met)."""
        d.click(T(MENU.format("File"), "File menu"), name=f"open the File menu ({name})",
                wait=("menu_open", {"label": "File"}), hold=HOLD_OPENED)
        rec = d.click(T(base.menu_item("Go to projects"), "Go to projects"), name=f"File > Go to projects ({name})",
                      wait="left_canvas", hold=HOLD_RESULT)
        if (rec.get("checked") or {}).get("question"):
            d.click(T(base.confirm("Discard and continue"), "Discard and continue"),
                    name=f"Discard and continue ({name})", wait="projects_page", hold=HOLD_OPENED)

    def frame(self, d, still: str, nodes: list[str], *, maxzoom: float = 1.0, drawn: list[str] | None = None) -> None:
        """Stills only: *nodes* framed by the app's animated fit (one node
        centred at *maxzoom*), each of *drawn* (all of them by default; a
        code node draws no view) drawn where it then shows."""
        spec = {"center": nodes[0], "zoom": maxzoom} if len(nodes) == 1 else {"nodes": nodes, "maxZoom": maxzoom}
        d.fit(spec, name=f"frame {still}", hold=0.8)
        for node in nodes if drawn is None else drawn:
            d.wait("view_drawn", args={"node": node}, name=f"{node} drawn in the frame ({still})", limit=60)

    def take_still(self, d, still: str, boxes: dict) -> None:
        """The pointer on a bare spot, no tooltip or toast, the 2x still."""
        d.move(BARE, name=f"rest on a bare spot ({still})", hold=REST)
        d.wait("no_tooltip", name=f"no tooltip ({still})")
        d.wait("no_toast", name=f"no toast ({still})", limit=30)
        d.still(still, boxes, name=f"still {still}")

    def frame_still(self, d, still: str, nodes: list[str], *, maxzoom: float = 1.0,
                    drawn: list[str] | None = None) -> None:
        self.frame(d, still, nodes, maxzoom=maxzoom, drawn=drawn)
        self.take_still(d, still, {f"node{k}": node_box(n) for k, n in enumerate(nodes)})


# --- run 15: video and camera examples, on dev ---------------------------------

EX31 = "SideSeeing: objects tracked along a walk"
EX31_FILE = "31-sideseeing-objects-along-a-walk.json"
EX31_OVERLAY, EX31_SWIMLANE, EX31_MAP = "walk-overlay", "walk-swimlane", "walk-map"
EX31_TRACKING = "walk-tracking"
EX32 = "SAGE-IDOT rail crossings"
EX32_FILE = "32-sage-idot-rail-crossings.json"
EX33 = "SideSeeing: frames, segments and blocks"
EX33_FILE = "33-sideseeing-frames-segments-blocks.json"
CV_TAG = "Computer vision"


class SideSeeingObjects(Flows):
    """Example 31 on dev, as a guest.

    Setup: dev's page reading dev's backend; Continue as Guest; the
    projects page.

    Steps: the Computer vision tag (the cards it lists kept, the plan says
    31 and 33); example 31's card; Open dataflow; Run all; Track Objects'
    wait cut; fit view; Play on the walk's overlay; the pointer off it while
    the walk plays 12 s; the swimlane's and the map's pictures changed;
    after the window, the still of the canvas; then SAM 3 at work is
    catalogdev's.

    Window video-examples/objects-along-a-walk, from the tag to the walk
    playing. Still video-examples/walk-dataflow.
    """

    name = "sideseeingobjects"
    take_seconds = 900.0
    FILTER = "filter by Computer vision"
    PLAYS = "the walk plays"
    windows = (("video-examples/objects-along-a-walk", 25.0, FILTER, PLAYS),)

    def setup(self, page, ctx) -> None:
        dev_guest(page, ctx)
        self.state["nodes"] = node_ids(example_spec(EX31_FILE))

    def record(self, d) -> None:
        nodes = self.state["nodes"]
        d.click(T(RAIL_TAG.format(CV_TAG), "the Computer vision tag"), name=self.FILTER,
                wait=("tag_lists", {"tag": CV_TAG, "want": [EX31, EX33], "pick": EX31, "role": "card"}),
                hold=HOLD_OPENED)
        d.click(T(CARD, f"{EX31}'s card"), at=(0.5, 0.3), name="select example 31",
                wait=("selected", {"name": EX31, "role": "card"}), hold=HOLD_RESULT)
        d.click(T(OPEN_DATAFLOW, "Open dataflow"), name="open example 31",
                wait={"check": "canvas_open", "args": {"nodes": nodes}, "limit": 120}, hold=HOLD_OPENED)
        self.run_all(d, [EX31_OVERLAY, EX31_SWIMLANE, EX31_MAP], name="example 31")
        d.click(T(FIT_VIEW, "fit view"), name="fit the view", wait="viewport_settled", hold=HOLD_RESULT)
        d.click(T(play_button(EX31_OVERLAY), "the walk's Play"), name="play the walk",
                wait=("video_playing", {"node": EX31_OVERLAY, "follow": [node_box(EX31_SWIMLANE), node_box(EX31_MAP)]}),
                hold=REST)
        # Off the player, whose controls show while it is hovered.
        d.move(BARE, name=self.PLAYS, hold=12.0)
        d.wait("followed", name="the swimlane and the map followed the walk", limit=20)
        d.wait("no_tooltip", name="no tooltip before the dataflow's still")
        d.still("video-examples/walk-dataflow", {"canvas": ".react-flow"}, name="still of the walk's dataflow")

    def check_tag_lists(self, page, args):
        """The tag pressed and the cards it lists still; *pick*'s card's id
        kept as *role*'s; the titles listed, beside the plan's *want*."""
        pressed = page.evaluate(PRESSED_JS, RAIL_TAG.format(args["tag"]))
        if pressed != "true":
            return NotYet(f"the {args['tag']} tag reads aria-pressed {pressed}")
        titles = page.evaluate(CARD_TITLES_JS)
        last, self.state["titles"] = self.state.get("titles"), titles
        if titles != last:
            return NotYet(f"the cards listed: {titles}, {last} the read before")
        found = page.evaluate(CARD_IDS_JS, args["pick"])
        if len(found) != 1:
            return NotYet(f"{len(found)} cards titled {args['pick']!r}: {titles}")
        self.ids[args["role"]] = found[0]
        return {"listed": titles, "want": args["want"], "as_planned": sorted(titles) == sorted(args["want"])}


class SideSeeingBlocks(Flows):
    """Example 33 on dev, as a guest.

    Setup: as sideseeingobjects, then example 33's canvas, as its card's
    Open dataflow navigates.

    Steps: Run all; the wait cut; fit view, held on the frames beside their
    overlays, the chart of each label's share and the frames on the map;
    Play on the first block; the pointer off it while the block plays 10 s;
    the map's picture changed.

    Window video-examples/frames-and-blocks, from Run all to the block
    playing.
    """

    name = "sideseeingblocks"
    take_seconds = 900.0
    VIEWS = ("frame-cards", "label-shares", "frames-map", "block-cards", "block-chart")
    RUN = "Run all (example 33)"
    PLAYS = "the block plays, the map following"
    windows = (("video-examples/frames-and-blocks", 25.0, RUN, PLAYS),)

    def setup(self, page, ctx) -> None:
        dev_guest(page, ctx)
        open_dev_example(page, ctx, EX33, node_ids(example_spec(EX33_FILE)))

    def record(self, d) -> None:
        self.run_all(d, list(self.VIEWS), name="example 33")
        d.click(T(FIT_VIEW, "fit view"), name="fit the view", wait="viewport_settled", hold=2.5)
        d.click(T(play_button("block-cards"), "the first block's Play"), name="play a block",
                wait=("video_playing", {"node": "block-cards", "follow": [node_box("frames-map")]}), hold=REST)
        d.move(BARE, name=self.PLAYS, hold=10.0)
        d.wait("followed", name="the map followed the block", limit=20)


IDOT_SETTINGS, IDOT_FRAMES, IDOT_GROUND = "idot-settings", "idot-frames-view", "idot-ground-map"
IDOT_CHARTS = ("idot-zone-occupancy-chart", "idot-per-hour-chart", "idot-confidence-chart", "idot-by-model-chart",
               "idot-agreement-chart")
IDOT_TILES = (IDOT_SETTINGS, IDOT_FRAMES, IDOT_GROUND, *IDOT_CHARTS)
W065 = "W065 \N{MIDDLE DOT} Aug 17, 2025"
#: ``(id) => [[line]]``: each Frames card's caption, a line per column.
CAPTIONS_JS = r"""(id) => [...document.querySelectorAll('[id^="imageBox_content_' + id + '_"]')].map(
    (card) => [...card.querySelectorAll('span')].map((line) => (line.textContent || '').trim()))"""


class IdotCrossings(Flows):
    """Example 32's dashboard on dev, as a guest.

    Setup: as sideseeingobjects, then example 32's canvas, as its card's
    Open dataflow navigates.

    Steps: Share; Open dashboard, a link to a new tab (record() moves the
    driver to it: a play take cannot, a recorder gap); the tiles' first run
    cut; the eight tiles held; the camera set to W065; Frames from clicked,
    whose list Chrome draws outside the page, so no half hour is picked (a
    recorder gap: the wait says so after 10 s); the tiles that choice
    reaches run again (cut, their Frames captions changed); the Frames
    tile's snapshots held; after the window, the still of the Ground map's
    confidence cells and zones.

    Window video-examples/rail-crossings, from Share to the Frames tile.
    Still video-examples/idot-cells.
    """

    name = "idotcrossings"
    take_seconds = 1200.0
    SHARE = "open the Share menu"
    FRAMES = "the Frames tile's snapshots"
    windows = (("video-examples/rail-crossings", 25.0, SHARE, FRAMES),)

    def setup(self, page, ctx) -> None:
        dev_guest(page, ctx)
        open_dev_example(page, ctx, EX32, node_ids(example_spec(EX32_FILE)))

    def record(self, d) -> None:
        settings = node_box(IDOT_SETTINGS)
        d.click(T(MENU.format("Share"), "Share menu"), name=self.SHARE, wait=("menu_open", {"label": "Share"}),
                hold=HOLD_OPENED)
        d.click(T(OPEN_DASHBOARD, "Open dashboard"), name="Share > Open dashboard",
                wait={"check": "dashboard_tab", "args": {}, "limit": 60}, hold=REST)
        if d.mode == "record" and self.state.get("tab") is not None:
            d.page = self.state["tab"]
        d.cut("dashboard_ready", args={}, name="the dashboard's tiles fill (cut)", limit=RUN_LIMIT)
        d.move(BARE, name="the eight tiles", hold=2.5)
        d.click(T(f'{settings} label:has(input[type="radio"][value="{W065}"])', "W065"), name="the camera set to W065",
                wait=("radio_checked", {"value": W065}), hold=HOLD_RESULT)
        d.click(T(f'{settings} select[aria-label="Frames from"]', "Frames from"), name="open Frames from",
                wait={"check": "frames_from_changed", "args": {"was": "Busiest"}, "limit": 10}, hold=HOLD_RESULT)
        d.cut("tiles_rerun", args={}, name="the tiles it reaches run again (cut)", limit=RUN_LIMIT)
        d.move(T(node_box(IDOT_FRAMES), "the Frames tile"), at=(0.5, 0.15), name=self.FRAMES, hold=3.0)
        d.move(BARE, name="rest before the Ground map's still", hold=REST)
        d.wait("no_tooltip", name="no tooltip before the cells' still")
        d.still("video-examples/idot-cells", {"map": node_box(IDOT_GROUND)}, name="still of the confidence cells")

    def tab(self, page):
        return self.state.get("tab") or page

    def check_dashboard_tab(self, page, args):
        """The tab Open dashboard opened, on the dashboard's page and loaded."""
        tabs = [p for p in page.context.pages if "/dashboard/" in (p.url or "")]
        if not tabs:
            return NotYet(f"no tab on a dashboard: {[p.url for p in page.context.pages]}")
        tab = tabs[-1]
        if tab.evaluate("() => document.readyState") != "complete":
            return NotYet("the dashboard's tab is loading")
        self.state["tab"] = tab
        return {"url": tab.url, "tabs": len(page.context.pages)}

    def tiles(self, page):
        """The eight tiles there, the seven views drawn and none running,
        else a NotYet; their Frames captions."""
        tab = self.tab(page)
        missing = [tile for tile in IDOT_TILES if not tab.locator(node_box(tile)).count()]
        if missing:
            return NotYet(f"no tile for {missing}")
        statuses = tab.evaluate(STATUSES_JS) or {}
        failed = {n: s[1] for n, s in statuses.items() if s and s[0] == "error"}
        if failed:
            raise TakeFailed(f"tiles failed: {failed}")
        running = sorted(n for n, s in statuses.items() if s and s[0] == "running")
        if running:
            return NotYet(f"tiles running: {running}")
        views = self.views_drawn(tab, [tile for tile in IDOT_TILES if tile != IDOT_SETTINGS])
        if not isinstance(views, dict):
            return views
        captions = tab.evaluate(CAPTIONS_JS, IDOT_FRAMES)
        if not captions:
            return NotYet("the Frames tile shows no card")
        return {"views": views, "captions": captions}

    def check_dashboard_ready(self, page, args):
        got = self.tiles(page)
        if isinstance(got, dict):
            self.state["captions"] = got["captions"]
        return got

    def check_radio_checked(self, page, args):
        checked = self.tab(page).evaluate(RADIO_JS, [node_box(IDOT_SETTINGS), args["value"]])
        return checked is True or NotYet(f"the {args['value']} radio reads checked {checked}")

    def check_frames_from_changed(self, page, args):
        value = self.tab(page).evaluate(VALUE_JS, f'{node_box(IDOT_SETTINGS)} select[aria-label="Frames from"]')
        if value is None or value == args["was"]:
            return NotYet(f"Frames from reads {value!r}: Chrome draws a native select's list outside the page, "
                          f"where the driver cannot aim, and a take presses no Enter (a recorder gap)")
        return {"frames_from": value}

    def check_tiles_rerun(self, page, args):
        got = self.tiles(page)
        if not isinstance(got, dict):
            return got
        if got["captions"] == self.state.get("captions"):
            return NotYet(f"the Frames captions are W042's still: {got['captions'][:2]}")
        return got


# --- run 16: more examples, stills on the job's stack ---------------------------


def on_projects_page(page, ctx) -> None:
    """Off camera: the projects page, its cards listed."""
    from ..utils import wait_for_projects_page
    from ..utils.capture_waits import _wait_for_webfont

    page.goto(f"{ctx.frontend}/projects", wait_until="load")
    wait_for_projects_page(page, timeout=60000)
    _wait_for_webfont(page)
    page.locator(PROJECT_CARDS).first.wait_for(state="visible", timeout=60000)
    ctx.notes["cards"] = steady_count(page, PROJECT_CARDS)


class ExampleStills(Flows):
    """Run 16's stills: each example of EXAMPLES opened from the projects
    page (its card, Open dataflow), Run all (cut), its main view framed by
    the app's animated fit at zoom 1, a 2x still with the node's box, and
    File > Go to projects for the next.

    Setup: a fresh account, its examples seeded; each example checked to run
    in CI on nothing of a stand-in's (utils/stand_ins.py; one that does is
    dev's, and fails the take naming it); the projects page."""

    css = STILL_CSS
    video = False
    take_seconds = 1200.0
    #: (still, example file, main view), in the order the stills are taken.
    EXAMPLES: tuple = ()

    def setup(self, page, ctx) -> None:
        plan = []
        for still, file, main in self.EXAMPLES:
            spec = example_spec(file)
            lacks = site_of(spec)
            if lacks:
                raise TakeFailed(f"{file} runs on a stand-in in CI ({lacks}): {still} is to be taken on dev")
            if main not in node_ids(spec):
                raise TakeFailed(f"{file} has no node {main}")
            plan.append({"still": still, "name": spec["dataflow"]["name"], "nodes": node_ids(spec), "main": main})
        base.sign_in(page, ctx)
        listed = {p.get("name") for p in base.listing(ctx)}
        missing = [item["name"] for item in plan if item["name"] not in listed]
        if missing:
            raise TakeFailed(f"the account's examples lack {missing}")
        on_projects_page(page, ctx)
        self.state["plan"] = plan

    def record(self, d) -> None:
        plan = self.state["plan"]
        for k, item in enumerate(plan):
            self.open_from_projects(d, item["name"], item["nodes"])
            self.run_all(d, [item["main"]], name=item["name"])
            self.frame_still(d, item["still"], [item["main"]])
            if k + 1 < len(plan):
                self.back_to_projects(d, item["name"])


class ExamplesStorage(ExampleStills):
    """Examples 18 to 23, for data-catalog/: each one's main view, picked
    from its views (the guide may prefer another)."""

    name = "examplesstorage"
    EXAMPLES = (("data-catalog/orthorectified-imagery", "18-storage-orthorectified-imagery.json", "orthos-view"),
                ("data-catalog/video-frames", "19-storage-video-frames.json", "dashcam-frames"),
                ("data-catalog/csv-folder", "20-storage-folder-of-csv-files.json", "aq-line"),
                ("data-catalog/photos-and-videos", "21-storage-photos-and-videos.json", "survey-gallery"),
                ("data-catalog/audio-recordings", "22-storage-audio-recordings.json", "noise-cards"),
                ("data-catalog/mixed-folder", "23-storage-folder-of-different-files.json", "city-map"))


class ExamplesPytorch(ExampleStills):
    """Examples 27 to 30, for model-catalog/. Example 28 trains on the GPU:
    the job's stack must reach one."""

    name = "examplespytorch"
    EXAMPLES = (("model-catalog/shape-classifier", "27-pytorch-shape-classifier.json", "shape-cards"),
                ("model-catalog/training-on-the-gpu", "28-pytorch-training-on-the-gpu.json", "training-curves"),
                ("model-catalog/street-photos", "29-pytorch-street-photos.json", "photo-cards"),
                ("model-catalog/sidewalk-clusters", "30-pytorch-sidewalk-clusters.json", "cluster-map"))


class ExamplesAutark(ExampleStills):
    """Examples 34 to 39, for visualization/: each one's map, drawn on the
    runner's GPU and read off the screen (map_drawn)."""

    name = "examplesautark"
    EXAMPLES = (("visualization/park-access-heatmap", "34-autark-park-access-heatmap.json", "park-access-map"),
                ("visualization/sky-from-the-street", "35-autark-sky-seen-from-the-street.json", "sky-map"),
                ("visualization/green-share-summer-heat", "36-autark-green-share-summer-heat.json", "green-heat-map"),
                ("visualization/park-area-summer-heat", "37-autark-park-area-summer-heat.json", "park-area-map"),
                ("visualization/solstice-sun-two-cities", "38-autark-solstice-sun-two-cities.json", "two-cities-sun"),
                ("visualization/sidewalk-problems-heatmap", "39-autark-sidewalk-problems-heatmap.json",
                 "problem-heatmap"))


# --- run 17: what the catalogs ship ---------------------------------------------


def seed_dataflow(ctx, spec: dict) -> str:
    """Off camera, on the job's stack: a test dataflow of docs/examples/
    dataflows/ as the account's project of its name (the testing route's
    stub project with its spec), the packages it declares installed as a
    load's auto-install installs them, its datasets added to it."""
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


#: ``(ids) => [{id, type}]``: the node type of each of *ids* on the canvas.
TYPES_JS = r"""(ids) => {
    const nodes = window.__curio_reactFlow ? window.__curio_reactFlow.getNodes() : [];
    return ids.map((id) => {
        const n = nodes.find((m) => m.id === id);
        return {id, type: n && n.data ? n.data.nodeType || null : null};
    });
}"""


def scenario_sets(spec: dict) -> dict:
    """The checkout's scenario sets of *spec*: set id to its scenarios'
    names and outcomes, in their order."""
    sets: dict = {}
    for s in (spec.get("dataflow") or {}).get("scenarios") or []:
        if not isinstance(s, dict) or not s.get("set"):
            continue
        item = sets.setdefault(s["set"], {"scenarios": [], "outcomes": []})
        item["scenarios"].append(s.get("name"))
        item["outcomes"] += [o for o in s.get("outcomes") or [] if o not in item["outcomes"]]
    return sets


class ScenarioStills(Flows):
    """Run 17's Scenario Catalog stills: each scenario set of FLOWS's
    dataflows as the running catalog lists it, its outcome chart (else map)
    framed after its project's run, its Scenarios chips open.

    Setup: a fresh account; each test dataflow of FLOWS seeded off camera
    (seed_dataflow); each checked to need nothing of a stand-in's; the
    checkout's sets kept, which the catalog's are compared with; the
    projects page.

    Steps: the catalog's sets (catalog_is, items.json); for each dataflow,
    its card and Open dataflow, Run all (cut); for each of its sets, its
    outcome framed at zoom 1, its Scenarios category clicked when the node
    shows one, the still with the node's box (and the set's outline); File >
    Go to projects for the next dataflow."""

    css = STILL_CSS
    video = False
    take_seconds = 1500.0
    #: (file under docs/examples/, seeded off camera), in the order taken.
    FLOWS: tuple = ()
    KIND = "scenario sets"

    def setup(self, page, ctx) -> None:
        base.sign_in(page, ctx)
        base.listing(ctx)
        flows, shipped = [], []
        for file, seeded in self.FLOWS:
            spec = example_spec(file)
            lacks = site_of(spec)
            if lacks:
                raise TakeFailed(f"{file} runs on a stand-in in CI ({lacks}): its sets are to be taken on dev")
            name = spec["dataflow"]["name"]
            if seeded:
                seed_dataflow(ctx, spec)
            sets = scenario_sets(spec)
            flows.append({"name": name, "nodes": node_ids(spec), "sets": sets})
            shipped += [f"{slug(name)}--{set_id}" for set_id in sets]
        listed = {p.get("name") for p in base.listing(ctx, need=flows[-1]["name"])}
        missing = [f["name"] for f in flows if f["name"] not in listed]
        if missing:
            raise TakeFailed(f"the account's dataflows lack {missing}")
        on_projects_page(page, ctx)
        self.state["flows"] = flows
        self.state[f"shipped:{self.KIND}"] = shipped

    def live_items(self, page, kind):
        flows = {f["name"]: f for f in self.state["flows"]}
        rows = (page_get(page, "/api/scenarios/catalog") or {}).get("items") or []
        sets: dict = {}
        for row in rows:
            project = (row.get("project") or {}).get("name")
            if project not in flows or not row.get("set"):
                continue
            key = f"{slug(project)}--{row['set']['id']}"
            item = sets.setdefault(key, {"id": key, "title": row["set"].get("name"), "project": project,
                                         "set": row["set"]["id"], "scenarios": [], "outcomes": []})
            item["scenarios"].append(row.get("name"))
            marks = (row.get("marks") or {}).get("outcomes")
            if marks is None:
                marks = (flows[project]["sets"].get(row["set"]["id"]) or {}).get("outcomes") or []
            item["outcomes"] += [o for o in marks if o not in item["outcomes"]]
        for item in sets.values():
            item["line"] = f"{item['project']}: {', '.join(str(s) for s in item['scenarios'])}"
        return sorted(sets.values(), key=lambda i: i["id"])

    def record(self, d) -> None:
        items = self.live_items(d.page, self.KIND)
        d.wait("catalog_is", args={"kind": self.KIND, "items": [i["id"] for i in items]},
               name="the Scenario Catalog's sets")
        self.write_items(d, "scenario-sets", [{"id": i["id"], "title": i["title"], "line": i["line"],
                                               "still": f"catalogs/scenario-sets/{i['id']}"} for i in items])
        flows = [f for f in self.state["flows"] if any(i["project"] == f["name"] for i in items)]
        for k, flow in enumerate(flows):
            mine = [i for i in items if i["project"] == flow["name"]]
            self.open_from_projects(d, flow["name"], flow["nodes"])
            picked = {i["id"]: self.outcome_of(d.page, i) for i in mine}
            self.notes.setdefault("outcomes", {}).update(picked)
            self.run_all(d, sorted({p for p in picked.values() if p}), name=flow["name"])
            for item in mine:
                still = f"catalogs/scenario-sets/{item['id']}"
                outcome = picked[item["id"]]
                if not outcome:
                    self.notes.setdefault("no outcome", []).append(item["id"])
                    continue
                self.frame(d, still, [outcome])
                chips = f'{node_box(outcome)} [data-widget-strip] [data-strip-category="scenarios"]'
                if d.page.locator(chips).count() and d.page.locator(chips).first.is_visible():
                    if d.page.evaluate(EXPANDED_JS, chips) != "true":
                        d.click(T(chips, "its Scenarios chips"), name=f"open its Scenarios chips ({item['id']})",
                                wait=("chips_open", {"sel": chips}), hold=HOLD_RESULT)
                else:
                    self.notes.setdefault("no Scenarios chips shown", []).append(item["id"])
                boxes = {"outcome": node_box(outcome)}
                outline = f'[data-scenario-set-outline="{item["set"]}"]'
                if d.page.locator(outline).count():
                    boxes["set"] = outline
                self.take_still(d, still, boxes)
            if k + 1 < len(flows):
                self.back_to_projects(d, flow["name"])

    def outcome_of(self, page, item) -> str | None:
        """The set's outcome to show: its first chart, else its first map,
        else its first outcome on the canvas."""
        typed = [t for t in page.evaluate(TYPES_JS, item["outcomes"]) if t["type"]]
        for want in ("vega", "autk-grammar"):
            for t in typed:
                if want in t["type"]:
                    return t["id"]
        return typed[0]["id"] if typed else None

    def check_chips_open(self, page, args):
        expanded = page.evaluate(EXPANDED_JS, args["sel"])
        if expanded != "true":
            return NotYet(f"the Scenarios category reads aria-expanded {expanded}")
        return self.steady(page, "chips", args["sel"], held=0.3)


class CatalogScenarios(ScenarioStills):
    """Example 06's set, Crown Heights', the comparison charts' eight and
    Building heights: 11 of the 15."""

    name = "catalogscenarios"
    FLOWS = (("06-back-bay-road-sunlight.json", False),
             ("dataflows/crown-heights-1550-bedford-shadow.json", True),
             ("dataflows/scenario-comparison-charts.json", True),
             ("dataflows/scenarios.json", True))


class CatalogScenariosScout(ScenarioStills):
    """SCOUT's four dataflows' sets (they declare SCOUT's models or the
    rasterization package, and run longest): 4 of the 15."""

    name = "catalogscenariosscout"
    take_seconds = 1600.0
    FLOWS = (("dataflows/chicago-loop-shadow-towers.json", True),
             ("dataflows/chicago-rain-wind-routing.json", True),
             ("dataflows/lower-manhattan-park-shade.json", True),
             ("dataflows/quad-cities-flood-vulnerability.json", True))


#: Each model package's work in a shipped example or dataflow: (file under
#: docs/examples/, seeded off camera, the model's node, the view of its
#: work). A model the catalog lists with no entry here shows its details.
MODEL_WORK = {
    "model.curio.ddrnet23-slim@1": ("10-street-vision-cv-analysis.json", False,
                                    "4067fb98-3ed5-497a-97a5-41a98ce1085b", "5d2ac264-58a5-431d-83cd-d6785c6fd176"),
    "model.scout.deep-umbra@1": ("24-scout-shadow-model-chicago-loop.json", False,
                                 "45abcfa2-7705-50d4-adf2-db8f556a59c6", "6cef8611-e3ec-52d4-9caf-aa5d6cff3d6a"),
    "model.scout.weather-gnn@1": ("dataflows/chicago-rain-wind-routing.json", True,
                                  "2e7c4a9d-6b1f-4d58-8a3e-7f0b2c5d9e61", "6c0e8a4d-3b9f-4d21-a7e5-9f2b6d1c8e40"),
    "model.curio.sam3@1": (EX31_FILE, False, EX31_TRACKING, EX31_OVERLAY),
}
#: The Urban Heat Vulnerability Index, which the plan counts among the five
#: models: a node package (no ``"kind": "model"``), in the Node Catalog.
UHVI = "ai.utk.uhvi@1"

#: ``() => {...} | null``: the open dialog: its text, whether its preview
#: still loads, its collection's strip and the images not loaded yet.
DETAILS_JS = r"""() => {
    const modal = document.querySelector('[data-curio-modal-shell="true"]');
    if (!modal) return null;
    const content = modal.querySelector('section[aria-label="Dataset content"]');
    const strip = modal.querySelector('[role="group"][aria-label="Files in this collection"]');
    const thumbs = strip ? [...strip.children] : [];
    const imgs = [...modal.querySelectorAll('img')];
    return {text: (modal.innerText || '').slice(0, 4000), content: !!content,
            loading: !!content && /Loading preview/.test(content.innerText || ''),
            busy: modal.querySelectorAll('[aria-busy="true"]').length,
            strip: !!strip, thumbs: thumbs.length,
            thumbsPending: thumbs.filter((t) => t.tagName !== 'IMG' && !/has no preview$/.test(t.getAttribute('aria-label') || '')).length,
            imgsPending: imgs.filter((i) => !(i.complete && i.naturalWidth > 0)).length};
}"""


def section_link(path: str) -> str:
    """A section page's top-bar link to *path* (Main sections), as batch B
    names it, by the end of its address."""
    return f'nav[aria-label="Main sections"] a[href$="{path}"]'


def shipped_datasets() -> list[dict]:
    """Every dataset manifest of datasets/: its id and folder."""
    out = []
    for manifest in sorted((repo_root() / "datasets").glob("*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        out.append({"datasetId": data.get("id"), "dirName": manifest.parent.name})
    return out


def bucket_datasets() -> list[str]:
    """The committed collections whose files are in a bucket, which only dev
    reads (dataset_catalog_coverage's list, which utils/stand_ins.py reads)."""
    from utk_curio.backend.tests.dataset_catalog_coverage import bucket_collections

    return sorted(dataset.dataset_id for dataset in bucket_collections())


def shipped_models() -> list[str]:
    """The model packages of packages/ (kind model)."""
    found = []
    for manifest in sorted((repo_root() / "packages").glob("*/manifest.json")):
        if json.loads(manifest.read_text(encoding="utf-8")).get("kind") == "model":
            found.append(manifest.parent.name)
    return found


class CatalogItems(Flows):
    """Run 17's Model and Data Catalog stills: the lists, the details and
    the work the scenes below share. Not a scene."""

    css = STILL_CSS
    video = False

    def live_items(self, page, kind):
        if kind in ("models", "dev models"):
            rows = (page_get(page, "/api/packages/catalog?kind=model") or {}).get("packages") or []
            items = [{"id": r.get("dirName"), "title": r.get("name"), "line": one_line(r.get("description"))}
                     for r in rows]
            if kind == "dev models":
                items = [i for i in items if i["id"] in self.state["stand_ins"]]
            return sorted(items, key=lambda i: i["id"])
        if kind in ("datasets", "dev datasets"):
            rows = (page_get(page, "/api/datasets/catalog?includeHub=true&groupOsm=true") or {}).get("items") or []
            items = [{"id": r.get("id"), "title": r.get("title"), "line": one_line(r.get("description")),
                      "collection": r.get("format") == "collection"} for r in rows if r.get("origin") == "hub"]
            if kind == "dev datasets":
                items = [i for i in items if i["id"] in self.state["buckets"]]
            return sorted(items, key=lambda i: i["id"])
        raise TakeFailed(f"no catalog of {kind!r}")

    def listed(self, d, kind: str, folder: str, *, file: str = "items.json") -> list[dict]:
        """The running catalog's items of *kind*: the wait that holds the
        list in every take, and items.json (or *file*)."""
        items = self.live_items(d.page, kind)
        d.wait("catalog_is", args={"kind": kind, "items": [i["id"] for i in items]}, name=f"the {kind} listed")
        self.write_items(d, folder, [{"id": i["id"], "title": i["title"], "line": i["line"],
                                      "still": f"catalogs/{folder}/{slug(i['id'])}"} for i in items], file=file)
        return items

    def at_work(self, d, item: dict, work: dict, *, folder: str = "models") -> None:
        """A model at work: its example or dataflow opened from the projects
        page and run, the model's node and its work's view framed."""
        self.open_from_projects(d, work["name"], work["nodes"])
        self.run_all(d, [work["view"]], name=work["name"])
        self.frame_still(d, f"catalogs/{folder}/{slug(item['id'])}", [work["node"], work["view"]],
                         drawn=[work["view"]])

    def package_details(self, d, item: dict, *, folder: str = "models") -> None:
        """On a catalog page, the package's card's View details; the dialog;
        the still; the dialog's X."""
        card = f'article[data-pkg-dir="{item["id"]}"]'
        d.click(T(f'{card} button:text-is("View details")', f"{item['title']}'s View details"),
                name=f"details of {item['id']}",
                wait={"check": "details_open", "args": {"title": item["title"]}, "limit": 60}, hold=HOLD_OPENED)
        self.take_still(d, f"catalogs/{folder}/{slug(item['id'])}", {"details": MODAL})
        d.click(T(CLOSE_DIALOG, "close the details"), name=f"close the details of {item['id']}",
                wait="details_closed", hold=REST)

    def open_data_catalog(self, d) -> None:
        d.click(T(DATASETS_TRIGGER, "Data Catalog palette"), name="open the Data Catalog palette",
                wait=("region_open", {"region": "Dataset palette"}), hold=HOLD_OPENED)
        d.click(T(BROWSE_DATA, "Browse Data Catalog"), name="Browse Data Catalog",
                wait=("drawer_open", {"root": DATA_DRAWER}), hold=HOLD_OPENED)

    def dataset_details(self, d, item: dict) -> None:
        """In the Data Catalog drawer, the dataset's card's View details
        (brought into the list's view by the driver); its details with the
        preview; the still; the dialog's X."""
        card = f'{DATA_DRAWER} article[data-dataset-id="{item["id"]}"]:not([role="status"])'
        d.click(T(f'{card} button:text-is("View details")', f"{item['title']}'s View details"),
                name=f"details of {item['id']}",
                wait={"check": "dataset_details", "args": {"title": item["title"], "collection": item["collection"]},
                      "limit": 180}, hold=HOLD_OPENED)
        self.take_still(d, f"catalogs/datasets/{slug(item['id'])}", {"details": MODAL})
        d.click(T(CLOSE_DIALOG, "close the details"), name=f"close the details of {item['id']}",
                wait="details_closed", hold=REST)

    def check_details_open(self, page, args):
        got = page.evaluate(DETAILS_JS)
        if not got or args["title"] not in got["text"] or got["busy"] or got["imgsPending"]:
            return NotYet(f"the dialog reads {str(got)[:400]}")
        return self.steady(page, "details", MODAL, held=0.5)

    def check_dataset_details(self, page, args):
        """The dataset's details: its title, its preview read (Loading
        preview... gone), its images loaded; a collection's strip of files
        loaded, or none shown 8 s after the rest was ready (noted)."""
        got = page.evaluate(DETAILS_JS)
        ready = f"ready:{args['title']}"
        if not got or args["title"] not in got["text"] or not got["content"]:
            return NotYet(f"the dialog reads {str(got)[:400]}")
        if got["loading"] or got["busy"] or got["imgsPending"] or got["thumbsPending"]:
            self.state.pop(ready, None)
            loads = {k: got[k] for k in ("loading", "busy", "imgsPending", "thumbsPending")}
            return NotYet(f"the details still load: {loads}")
        since = self.state.setdefault(ready, time.monotonic())
        if args.get("collection") and not got["strip"] and time.monotonic() - since < 8.0:
            return NotYet("a collection's strip of files not shown yet")
        box = self.steady(page, "details", MODAL, held=0.5)
        if not box:
            return box
        self.state.pop(ready, None)
        return {"strip": got["strip"], "thumbs": got["thumbs"]}

    def check_details_closed(self, page, args):
        return page.evaluate(base.MODALS_JS) == 0 or NotYet("a dialog is still open")

    def check_catalog_page(self, page, args):
        if not page.url.split("?")[0].rstrip("/").endswith(args["path"]):
            return NotYet(f"not on {args['path']}: {page.url}")
        count = page.locator("article[data-pkg-dir]").count()
        last, self.state["pkg_cards"] = self.state.get("pkg_cards"), count
        if not count or count != last:
            return NotYet(f"{count} package cards, {last} the read before")
        return {"cards": count}


class CatalogModels(CatalogItems):
    """The Model Catalog's models on the job's stack.

    Setup: a fresh account; the dataflows of MODEL_WORK's models that need
    no stand-in (SAM 3 is dev's), the test ones seeded off camera; the
    checkout's models kept; the projects page.

    Steps: the models listed (catalog_is, items.json, with UHVI from the Node
    Catalog's list); each model of MODEL_WORK at work: its example or
    dataflow opened, run (cut), the model's node and its view framed, the
    still, back to the projects; each model with no work, its details on
    the Model Catalog page; UHVI's details on the Node Catalog page."""

    name = "catalogmodels"
    take_seconds = 1200.0

    def setup(self, page, ctx) -> None:
        from ..utils.stand_ins import STAND_INS

        base.sign_in(page, ctx)
        base.listing(ctx)
        self.state["stand_ins"] = sorted(STAND_INS)
        work = {}
        for dir_name, (file, seeded, node, view) in MODEL_WORK.items():
            if dir_name in STAND_INS:
                continue
            spec = example_spec(file)
            lacks = site_of(spec)
            if lacks:
                raise TakeFailed(f"{file} runs on a stand-in in CI ({lacks}): {dir_name} at work is dev's")
            if seeded:
                seed_dataflow(ctx, spec)
            work[dir_name] = {"name": spec["dataflow"]["name"], "nodes": node_ids(spec), "node": node, "view": view}
        listed = {p.get("name") for p in base.listing(ctx)}
        missing = [w["name"] for w in work.values() if w["name"] not in listed]
        if missing:
            raise TakeFailed(f"the account's dataflows lack {missing}")
        self.state["work"] = work
        self.state["shipped:models"] = shipped_models()
        on_projects_page(page, ctx)

    def record(self, d) -> None:
        items = self.listed(d, "models", "models")
        nodes = (page_get(d.page, "/api/packages/catalog?kind=node") or {}).get("packages") or []
        uhvi = [{"id": r.get("dirName"), "title": r.get("name"), "line": one_line(r.get("description"))}
                for r in nodes if r.get("dirName") == UHVI]
        if uhvi:
            self.write_items(d, "models", [{"id": i["id"], "title": i["title"], "line": i["line"],
                                            "still": f"catalogs/models/{slug(i['id'])}"} for i in items + uhvi])
        else:
            self.notes["uhvi"] = "the Node Catalog lists no Urban Heat Vulnerability Index"
        work = [i for i in items if i["id"] in self.state["work"]]
        details = [i for i in items if i["id"] not in self.state["work"] and i["id"] not in self.state["stand_ins"]]
        for item in work:
            self.at_work(d, item, self.state["work"][item["id"]])
            self.back_to_projects(d, self.state["work"][item["id"]]["name"])
        if details:
            d.click(T(section_link("/catalog/models"), "Model Catalog"), name="the Model Catalog",
                    wait=("catalog_page", {"path": "/catalog/models"}), hold=HOLD_OPENED)
            for item in details:
                self.package_details(d, item)
        if uhvi:
            d.click(T(section_link("/catalog/nodes"), "Node Catalog"), name="the Node Catalog",
                    wait=("catalog_page", {"path": "/catalog/nodes"}), hold=HOLD_OPENED)
            self.package_details(d, uhvi[0])


class CatalogDatasets(CatalogItems):
    """The Data Catalog's datasets on the job's stack, but the bucket
    collections (catalogdev's).

    Setup: a fresh account with a saved empty dataflow (scenes.account),
    open; the checkout's datasets and its bucket collections kept.

    Steps: the datasets listed (catalog_is, items.json, every dataset);
    the Data Catalog palette; Browse Data Catalog; for each dataset, its
    card's View details, the details with their preview, the still, the
    dialog's X."""

    name = "catalogdatasets"
    take_seconds = 1200.0

    def setup(self, page, ctx) -> None:
        project = base.account(page, ctx, dataflow="Catalog datasets")
        self.state["buckets"] = bucket_datasets()
        self.state["shipped:datasets"] = [d["datasetId"] for d in shipped_datasets()]
        base.open_dataflow(page, ctx, project, [])

    def record(self, d) -> None:
        items = self.listed(d, "datasets", "datasets")
        self.open_data_catalog(d)
        for item in items:
            if item["id"] not in self.state["buckets"]:
                self.dataset_details(d, item)


class CatalogDev(CatalogItems):
    """What run 17 takes on dev, as a guest: each model whose weights CI
    stands in for (SAM 3) at work, and the bucket collections' details.

    Setup: dev's page reading dev's backend; Continue as Guest; the
    projects page; the stand-ins and bucket collections of the checkout.

    Steps: the dev models and dev datasets listed (catalog_is, each into its
    kind's items.dev.json in this scene's stills); example 31 opened from the
    projects page and run (cut), Track Objects' node and its overlay
    framed, the still; on that canvas, the Data Catalog palette, Browse Data
    Catalog, and each bucket collection's details, as catalogdatasets."""

    name = "catalogdev"
    take_seconds = 1500.0

    def setup(self, page, ctx) -> None:
        from ..utils.stand_ins import STAND_INS

        dev_guest(page, ctx)
        self.state["stand_ins"] = sorted(STAND_INS)
        self.state["buckets"] = bucket_datasets()
        self.state["shipped:dev models"] = [m for m in shipped_models() if m in STAND_INS]
        self.state["shipped:dev datasets"] = list(self.state["buckets"])
        sam3 = MODEL_WORK["model.curio.sam3@1"]
        spec = example_spec(sam3[0])
        self.state["ex31"] = {"name": spec["dataflow"]["name"], "nodes": node_ids(spec), "node": sam3[2],
                              "view": sam3[3]}

    def record(self, d) -> None:
        # items.dev.json: the job's scenes write the full items.json, which
        # names these stills too; a merge of the folders keeps both.
        models = self.listed(d, "dev models", "models", file="items.dev.json")
        datasets = self.listed(d, "dev datasets", "datasets", file="items.dev.json")
        ex31 = self.state["ex31"]
        opened = False
        for item in models:
            if item["id"] in MODEL_WORK and MODEL_WORK[item["id"]][0] == EX31_FILE:
                self.at_work(d, item, ex31)
                opened = True
            else:
                self.notes.setdefault("dev models with no work", []).append(item["id"])
        if datasets:
            if not opened:
                self.open_from_projects(d, ex31["name"], ex31["nodes"])
            self.open_data_catalog(d)
            for item in datasets:
                self.dataset_details(d, item)


SCENES_D = {scene.name: scene for scene in (SideSeeingObjects, SideSeeingBlocks, IdotCrossings, ExamplesStorage,
                                            ExamplesPytorch, ExamplesAutark, CatalogScenarios, CatalogScenariosScout,
                                            CatalogModels, CatalogDatasets, CatalogDev)}

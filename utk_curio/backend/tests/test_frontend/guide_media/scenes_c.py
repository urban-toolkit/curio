"""The guide's scenes of runs 10, 11 and 13, first drafts for a dry run: each
a setup off camera, the steps the camera sees (driver.Driver) and the named
checks their waits read, as scenes.py writes its own. Importing this module
adds them to scenes.SCENES.

Run 10, provenance (1280x752, on a fresh account's copy of example 01, whose
first open gives it twelve versions: the empty dataflow, one a node, one a
connection):

* provenance-graph-navigation: View > Provenance opens the drawer on the
  newest version; it opens to its thumbnail; the list wheels back to the
  first version.
* provenance-reverting-to-a-previous-version: version 6, then version 5,
  each opened and put on the canvas from its own button, a node fewer each
  time; after each, the drawer closed, File > Save and the app's fit.
* provenancestills (stills only): the entries of example 01's first Python
  node, run 1's code put back after run 2 (provenance/node-runs), and
  version 8 put back after version 12, its branch open (provenance/branch).

Run 11, stills only (1920x1200 CSS), each made in setup as the 1x tour made
it: heat (example 09's results), catalogs (example 17 cut, its agents
attached), scenarios (example 06's frames, change map, a collapsed box and
the drawer's In project tab), scenariocatalog (the Scenario Catalog page and
a scenario's details), scenariodrawer (Browse all searched for Elm Grove),
selectiontag (a ZIP code picked through a selection tag) and
nodefromfunction (New node from a Python function).

Run 13, the Crown Heights build (1280x752, scripted agents), each a
walkthroughs/crown_heights.py clip done with real events: its first version
(Dataflow Builder's plan, solved), its two scenarios by hand (with the most
STAND-INs), the Map Editor's tower (Node Builder), the plot and the added
map (a second plan), and the dashboard's two seasons.

Each scene's docstring says its steps, its clip windows and stills, and what
the draft is unsure of: the dry run's questions. A step whose name starts
with STAND-IN does in its check, off camera, what the driver cannot do with
real events yet (a key held through a drag, a key pressed, a color picked):
each is a capability the driver lacks, named in the scene's docstring.

The scene names are the plan's raw videos'. A take's account is named after
its scene (takes.py: ``guide<scene><take>``), which a name with hyphens
makes longer than an account's name may be and with characters it may not
hold, so each setup first makes it one (safe_username).
"""

from __future__ import annotations

import re
import time

from . import scenes as base
from .driver import HOLD_OPENED, HOLD_RESULT, REST, NotYet, TakeFailed
from .driver import target as T
from .scenes import (FRAME_JS, MENU, OPEN_MENUS_JS, SAVE_STATE_JS, SCENES, SHOWN_JS, Scene, node_box, open_dataflow,
                     project_id, saved_versions, sign_in)


def safe_username(ctx) -> None:
    """The take's account name made one the backend takes: letters, digits
    and underscores, 32 at most, the take's number kept last so that two
    takes never share an account."""
    name = re.sub(r"[^A-Za-z0-9_]", "", ctx.username)
    ctx.username = name if len(name) <= 32 else name[:31] + name[-1]


def menu(d, label: str, choice: str, *, name: str | None = None, wait=None, hold: float = HOLD_RESULT):
    """*choice* of the top bar's *label* menu, with two clicks, as build opens
    its File menu. The item's selector is scenes.menu_item's, read when the
    step is made: that helper comes with another branch."""
    d.click(T(MENU.format(label), f"{label} menu"), name=f"open the {label} menu",
            wait=("menu_open", {"label": label}), hold=HOLD_OPENED)
    return d.click(T(base.menu_item(choice), choice), name=name or f"{label} > {choice}", wait=wait, hold=hold)


def api(scene):
    """The take's backend, token and dataflow, as setup kept them."""
    return scene.state["api"]


def history_of(backend: str, token: str, project: str) -> dict:
    """The dataflow's history as the drawer reads it: ``{versions, head}``,
    oldest first."""
    from ..utils import api_json

    return api_json(f"{backend}/api/projects/{project}/history", token) or {}


def node_history_of(backend: str, token: str, project: str, node_id: str) -> dict:
    """A node's runs and edits as its drawer reads them: ``{entries, current}``."""
    from ..utils import api_json

    return api_json(f"{backend}/api/projects/{project}/history/nodes/{node_id}", token) or {}


def versions_once(backend: str, token: str, project: str, count: int, *, limit: float = 60.0) -> list:
    """The dataflow's versions once it holds *count* of them."""
    deadline = time.monotonic() + limit
    while True:
        versions = history_of(backend, token, project).get("versions") or []
        if len(versions) >= count:
            return versions
        assert time.monotonic() < deadline, f"the dataflow's history holds {len(versions)} versions, not {count}"
        time.sleep(1)


def frame(page, ids, box, *, max_zoom: float = 1.0) -> dict:
    """Off camera: the canvas panned and zoomed at once so *ids* fill *box*
    (left, top, right, bottom in CSS pixels), as autark frames its nodes."""
    from ..utils import settled_viewport

    framed = page.evaluate(FRAME_JS, {"ids": list(ids), "box": list(box), "maxZoom": max_zoom})
    assert not framed.get("error"), f"the nodes could not be framed: {framed}"
    settled_viewport(page)
    return framed


class Common(Scene):
    """What the drafts of runs 10, 11 and 13 share: the provenance drawer's
    checks, a version saved, the canvas fitted, and a value read the same on
    reads a poll apart."""

    take_seconds = 360.0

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

    def total_of(self, args):
        """*total* as a check names it: a count, or the name of a count setup
        kept in self.state, *added* more."""
        total = args.get("total")
        if isinstance(total, str):
            total = self.state[total] + args.get("added", 0)
        return total

    def check_shown(self, page, args):
        """*sel* shown and still; with *gone*, once that shows no more."""
        sel = base.fill(args["sel"], self.ids)
        if args.get("gone") and page.evaluate(SHOWN_JS, base.fill(args["gone"], self.ids)):
            return NotYet(f"{args['gone']} still shows")
        if not page.evaluate(SHOWN_JS, sel):
            return NotYet(f"{sel} shows nothing")
        return self.steady(page, args["sel"], args["sel"], held=args.get("held", 0.0))

    def check_visible(self, page, args):
        """*sel* (any Playwright selector, ``%%role%%`` filled) visible, with
        *says* in its words when given, its box the same on two reads."""
        loc = page.locator(base.fill(args["sel"], self.ids)).first
        if not loc.count() or not loc.is_visible():
            return NotYet(f"{args['sel']} is not visible")
        if args.get("says") and args["says"] not in (loc.inner_text() or ""):
            return NotYet(f"{args['sel']} does not say {args['says']!r}")
        box = loc.bounding_box()
        settled = self.settled(f"visible {args['sel']}", box and [round(v) for v in box.values()],
                               held=args.get("held", 0.0))
        return box if settled else settled

    def check_scenario_drawer_open(self, page, args):
        """The Scenario Catalog drawer open, at least *cards* scenario cards
        listed, its panel still."""
        cards = page.locator(f'{OPEN_SCENARIO_DRAWER} [data-testid^="scenario-card-"], '
                             f'{OPEN_SCENARIO_DRAWER} article[data-scenario-key]').count()
        if cards < args.get("cards", 1):
            return NotYet(f"the Scenario Catalog drawer lists {cards} scenario cards")
        return self.steady(page, "scenario drawer", f"{OPEN_SCENARIO_DRAWER} aside")

    def check_in_project(self, page, args):
        """The Scenario Catalog drawer on its In project tab, listing *cards*
        of the open dataflow's scenarios, its panel still."""
        tab = page.locator(f'{OPEN_SCENARIO_DRAWER} button:has-text("In project")')
        if not tab.count() or tab.first.get_attribute("aria-pressed") != "true":
            return NotYet("the In project tab is not the one shown")
        cards = page.locator(f'{OPEN_SCENARIO_DRAWER} [data-testid^="scenario-card-"]').count()
        if cards != args["cards"]:
            return NotYet(f"the In project tab lists {cards} scenarios, not {args['cards']}")
        return self.steady(page, "scenario drawer", f"{OPEN_SCENARIO_DRAWER} aside", held=0.2)

    def check_typed(self, page, args):
        """The field *sel* holds *text*, typed in full (React keeps no value
        attribute to select by), the same on reads a poll apart."""
        got = page.locator(base.fill(args["sel"], self.ids)).input_value()
        if got != args["text"]:
            return NotYet(f"{args['sel']} holds {got!r}, not {args['text']!r}")
        return self.settled(f"typed {args['sel']}", got, held=args.get("held", 0.0))

    def check_cleared(self, page, args):
        """STAND-IN: the field *sel* emptied, as the walkthroughs' fill("")
        empties it: the driver selects no text to type over (no Ctrl+A, no
        triple click)."""
        field = page.locator(base.fill(args["sel"], self.ids))
        if field.input_value():
            field.fill("")
        return field.input_value() == "" or NotYet(f"{args['sel']} still holds {field.input_value()!r}")

    def check_saved(self, page, args):
        """File > Save done: the menus closed, the save icon reads saved, and
        the history holds *saves* saved versions more than when the take
        began."""
        opened, state = page.evaluate(OPEN_MENUS_JS), page.evaluate(SAVE_STATE_JS)
        if opened or state != "saved":
            return NotYet(f"menus open: {opened}; the save icon reads {state!r}")
        backend, token, project = api(self)
        count = saved_versions(backend, token, project)
        want = self.state["saved_before"] + args["saves"]
        return {"saved_versions": count} if count >= want else NotYet(
            f"the history holds {count} saved versions, not {want}")

    def check_fitted(self, page, args):
        """The canvas fitted: every node inside the canvas's box, and the
        view the same on two reads."""
        got = page.evaluate(ALL_IN_VIEW_JS)
        if not got or got["out"]:
            return NotYet(f"nodes outside the canvas: {got}")
        settled = self.settled("viewport", got["viewport"])
        return {"viewport": got["viewport"]} if settled else settled

    # The provenance drawer.

    def check_provenance_open(self, page, args):
        """The provenance drawer presented, at rest against the window's
        right edge, titled *title*, its history read and holding *total*
        versions or entries (total_of), the item of role *shows* in view,
        its panel still."""
        got = page.evaluate(PROVENANCE_JS, PROVENANCE)
        if not got or got["hidden"] or not got["presented"] or not got["atRest"] or got["reading"]:
            return NotYet(f"the provenance drawer reads {got}")
        if args.get("title") and got["title"] != args["title"]:
            return NotYet(f"the drawer is titled {got['title']!r}, not {args['title']!r}")
        total = self.total_of(args)
        if total is not None and got["total"] != total:
            return NotYet(f"the drawer holds {got['total']} items, not {total}: {got['ids']}, folds {got['folds']}")
        if args.get("shows"):
            seen = page.evaluate(IN_BODY_JS, {"sel": base.fill(item(args["shows"]), self.ids)})
            if not seen or not seen["inView"]:
                return NotYet(f"the item {args['shows']} is not in view: {seen}")
        still = self.steady(page, "provenance", PROVENANCE_PANEL)
        return got if still else still

    def check_version_open(self, page, args):
        """The drawer's item of role *role* open: its details shown, with
        its thumbnail drawn unless *thumbnail* is false, saying *says*; its
        box still. The thumbnail's marks (a background, two rects a node, a
        line a connection) are kept as what the version holds."""
        role = args["role"]
        seen = page.evaluate(ITEM_JS, {"root": PROVENANCE, "id": self.ids[role]})
        if not seen or not seen["open"]:
            return NotYet(f"the item {role} is not open: {seen}")
        marks = seen.get("marks")
        if args.get("thumbnail", True):
            if not marks or marks["rects"] < 1:
                return NotYet(f"the item {role} shows no thumbnail drawn: {seen}")
            self.state[f"graph:{role}"] = {"nodes": max(0, (marks["rects"] - 1) // 2), "edges": marks["lines"]}
        if args.get("says") and args["says"] not in seen["text"]:
            return NotYet(f"the item {role} does not say {args['says']!r}: {seen['text'][:200]!r}")
        return self.steady(page, f"item {role}", item(role))

    def check_fold_open(self, page, args):
        """The branch whose first item is of role *role* unfolded: its fold
        open and that item listed, the panel still."""
        got = page.evaluate(PROVENANCE_JS, PROVENANCE) or {}
        first = self.ids[args["role"]]
        folds = [f for f in got.get("folds") or [] if f["first"] == first]
        if not folds or not folds[0]["open"] or first not in (got.get("ids") or []):
            return NotYet(f"the branch from {args['role']} is not open: folds {got.get('folds')}, items {got.get('ids')}")
        still = self.steady(page, "provenance", PROVENANCE_PANEL)
        return got if still else still

    def check_put_back(self, page, args):
        """Version *version* (of role *role*) put back: the drawer holds
        *total* versions (total_of), the one in use made by the put-back, a
        version of its own; the canvas holds what that version's thumbnail
        drew, every node and connection drawn. The new version's id is kept
        as put<version>."""
        got = page.evaluate(PROVENANCE_JS, PROVENANCE)
        if not got:
            return NotYet("no provenance drawer")
        total = self.total_of(args)
        if got["total"] != total:
            return NotYet(f"the drawer holds {got['total']} versions, not {total}")
        if f"Put back version {args['version']}" not in (got["currentText"] or ""):
            return NotYet(f"the version in use reads {got['currentText']!r}")
        if got["current"] in self.state.get("load_ids", ()):
            raise TakeFailed(f"putting version {args['version']} back made no version of its own: {got['current']}")
        want = self.state.get(f"graph:{args['role']}")
        canvas = page.evaluate(CANVAS_GRAPH_JS)
        if want and not (canvas["nodes"] == want["nodes"] and not canvas["hidden"]
                         and canvas["edges"] == want["edges"] and canvas["held"] == want["edges"]):
            return NotYet(f"the canvas holds {canvas}, not version {args['version']}'s {want}")
        self.ids[f"put{args['version']}"] = got["current"]
        settled = self.settled("canvas", canvas, held=0.3)
        return {"version": got["current"], "canvas": canvas} if settled else settled


# --- run 10: provenance ----------------------------------------------------------

EX01 = "Vega-Lite chained transforms"
EX01_FILE = "01-vega-lite-chained-transforms.json"
EX01_LOADER = "cd3b6afc-900d-417c-8064-375ed01a912f"
EX01_PYTHON = "a0c5d21f-ce16-4318-95fe-598451859de1"
EX01_NODES = (EX01_LOADER, EX01_PYTHON, "6475234e-0288-49cd-b03f-19852717c980",
              "44286732-11aa-4495-8706-cb4a9ba2e6a5", "90282349-bde0-4b34-a0ab-e9a32f48032a",
              "44609c8e-87dd-4373-ab6e-59839e8f9406")
#: The versions example 01's first open gives it: the empty dataflow, then a
#: version a node and one a connection (collaboration/history.py, _loaded).
EX01_VERSIONS = 1 + 6 + 5
#: The first Python node's code changed for its second run: the severity bins
#: moved, the code otherwise example 01's.
EX01_BINS, EX01_BINS_2 = "severity_bins = [0, 1, 2, 3, 5]", "severity_bins = [0, 1, 2, 4, 5]"
PROVENANCE = '[data-curio-provenance-drawer="true"]'
PROVENANCE_PANEL = f"{PROVENANCE} aside"
PROVENANCE_TITLE = f"{PROVENANCE} #provenance-drawer-title"
#: The drawer's scrim, over the canvas beside the drawer: a click there would
#: close it, a pointer resting there only leaves the rows unshaded.
SCRIM = f'{PROVENANCE} > button[aria-label^="Dismiss "]'
FIT_VIEW = ".react-flow__controls-fitview"
IN_USE_VERSION = "On the canvas now"
PUT_BACK_VERSION = "Put this version on the canvas"
PUT_BACK_CODE = "Put this code back in the node"
NODE_PROVENANCE_PILL = '.nav-link[data-rr-ui-event-key="provenance"]'


def close_provenance(title: str) -> str:
    """The drawer's close button: icon-only, with no Curio tooltip."""
    return f'{PROVENANCE} button[aria-label="Close {title}"]'


def item(role: str) -> str:
    """The provenance drawer's version or entry of *role*, its id filled in
    by each take."""
    return f'{PROVENANCE} [data-provenance-item="%%{role}%%"]'


def head(role: str) -> str:
    """The button that opens and closes that item."""
    return f"{item(role)} > button"


def fold(role: str) -> str:
    """The fold of the branch whose first item is of *role*."""
    return f'{PROVENANCE} [data-provenance-fold="%%{role}%%"]'


#: ``(root) => {...} | null``: the provenance drawer as it stands: hidden or
#: presented, its panel's box and whether it rests against the window's right
#: edge, its title, the items it lists (top to bottom), the one in use and its
#: words, how many it holds (each folded branch counted from its fold's
#: words, as steps._PROVENANCE_TOTAL_JS counts them), its folds, and whether
#: it is still reading its history.
PROVENANCE_JS = r"""(root) => {
    const el = document.querySelector(root);
    if (!el) return null;
    const panel = el.querySelector('aside');
    const r = panel ? panel.getBoundingClientRect() : null;
    const items = [...el.querySelectorAll('[data-provenance-item]')];
    const current = el.querySelector('[data-provenance-current="true"]');
    let total = items.length;
    const folds = [...el.querySelectorAll('[data-provenance-fold]')].map((f) => {
        const open = f.getAttribute('aria-expanded') === 'true';
        const size = Number((/^(\d+) /.exec((f.textContent || '').trim()) || [0, 0])[1]);
        if (!open) total += size;
        return {first: f.getAttribute('data-provenance-fold'), open, size};
    });
    const title = el.querySelector('#provenance-drawer-title');
    return {
        hidden: el.getAttribute('aria-hidden') === 'true',
        presented: !!(panel && panel.hasAttribute('data-curio-open-drawer')),
        box: r ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null,
        atRest: !!r && r.width > 0 && Math.abs(r.right - window.innerWidth) < 1,
        title: title ? (title.textContent || '').trim() : null,
        ids: items.map((i) => i.getAttribute('data-provenance-item')),
        current: current ? current.getAttribute('data-provenance-item') : null,
        currentText: current ? (current.innerText || '').replace(/\s+/g, ' ').trim() : null,
        total, folds,
        reading: /Reading the history/.test(panel ? panel.innerText || '' : ''),
    };
}"""

#: ``({root, id}) => {...} | null``: the drawer's item *id*: whether it is
#: open, its box, its thumbnail's marks and its words.
ITEM_JS = r"""({root, id}) => {
    const el = document.querySelector(`${root} [data-provenance-item="${id}"]`);
    if (!el) return null;
    const headEl = el.querySelector(':scope > button');
    const svg = el.querySelector('svg');
    const a = el.getBoundingClientRect();
    return {
        open: !!headEl && headEl.getAttribute('aria-expanded') === 'true',
        box: [Math.round(a.x), Math.round(a.y), Math.round(a.width), Math.round(a.height)],
        marks: svg ? {lines: svg.querySelectorAll('line').length, rects: svg.querySelectorAll('rect').length} : null,
        text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 600),
    };
}"""

#: ``({sel, text}) => {whole, inView, centre} | null``: the first element
#: *sel* finds (whose words are *text*, given) against the part of its drawer
#: that scrolls: whether it lies whole in it, shows in it at all, and whether
#: its centre does, where a reveal aims.
IN_BODY_JS = r"""({sel, text}) => {
    const el = [...document.querySelectorAll(sel)].find((one) => !text || (one.textContent || '').trim() === text);
    const panel = el && el.closest('aside');
    const body = panel ? [...panel.children].find((child) => child.contains(el)) : null;
    if (!el || !body) return null;
    const a = el.getBoundingClientRect(), b = body.getBoundingClientRect();
    const middle = a.top + a.height / 2;
    return {whole: a.top >= b.top - 1 && a.bottom <= b.bottom + 1,
            inView: a.bottom > b.top + 4 && a.top < b.bottom - 4,
            centre: middle > b.top && middle < b.bottom};
}"""

#: ``() => {nodes, hidden, edges, held}``: the canvas's nodes and drawn
#: connections, outside any dialog (steps._CANVAS_IS_JS), the nodes React Flow
#: keeps hidden until it measures them, and the connections it holds.
CANVAS_GRAPH_JS = r"""() => {
    const outside = (el) => !el.closest('[data-curio-modal-shell="true"]');
    const nodes = [...document.querySelectorAll('.react-flow__node')].filter(outside);
    const rf = window.__curio_reactFlow;
    return {nodes: nodes.length, hidden: nodes.filter((el) => el.style.visibility === 'hidden').length,
            edges: [...document.querySelectorAll('.react-flow__edge')].filter(outside).length,
            held: rf ? rf.getEdges().filter((e) => !e.hidden).length : -1};
}"""

#: ``() => {out, viewport} | null``: the canvas's nodes whose box leaves the
#: canvas's, and the view.
ALL_IN_VIEW_JS = r"""() => {
    const flow = document.querySelector('.react-flow');
    const rf = window.__curio_reactFlow;
    if (!flow || !rf) return null;
    const p = flow.getBoundingClientRect();
    const out = [...document.querySelectorAll('.react-flow__node')]
        .filter((el) => !el.closest('[data-curio-modal-shell="true"]'))
        .filter((el) => {
            const r = el.getBoundingClientRect();
            return r.left < p.left - 1 || r.top < p.top - 1 || r.right > p.right + 1 || r.bottom > p.bottom + 1;
        }).map((el) => el.getAttribute('data-id'));
    const v = rf.getViewport();
    const k = (x) => Math.round(x * 100) / 100;
    return {out, viewport: [k(v.x), k(v.y), Math.round(v.zoom * 1000) / 1000]};
}"""


def example_01(page, ctx, scene) -> str:
    """A fresh account's copy of example 01, opened, its history made (its
    first open's twelve versions); its id. The load's versions are kept by
    role (v1 to v12) and their ids in load_ids."""
    from ..utils import dismiss_toasts

    safe_username(ctx)
    sign_in(page, ctx)
    project = project_id(ctx, EX01)
    open_dataflow(page, ctx, project, EX01_NODES)
    versions = versions_once(ctx.backend, ctx.token, project, EX01_VERSIONS)
    scene.state["api"] = (ctx.backend, ctx.token, project)
    scene.state["load_ids"] = [v["id"] for v in versions[:EX01_VERSIONS]]
    scene.ids.update({f"v{k}": v["id"] for k, v in enumerate(versions[:EX01_VERSIONS], start=1)})
    ctx.notes["versions"] = [{"kind": v.get("kind"), "what": v.get("what")} for v in versions]
    dismiss_toasts(page)
    return project


class ProvenanceGraphNavigation(Common):
    """View > Provenance opens the drawer on the newest version; a click opens
    it to its thumbnail; the list wheels back up to the first version.

    Setup: a fresh account's copy of example 01, opened, its history made (12
    versions).

    Steps: View menu, Provenance (the drawer lists 12, the newest in view);
    the newest's head clicked open, its thumbnail drawn; when its details
    run past the drawer's bottom, the list wheeled down to its "On the
    canvas now"; the pointer rests on the thumbnail; the list wheeled back
    up to the first version (a reveal, which fails the take when the first
    version's head shows already: the history fits the drawer and shows no
    scroll); the pointer rests on the scrim, beside the drawer, so no row
    shows its hover.

    Windows: provenance/provenance-history (~15 s, the whole take).
    Stills: none.

    Open questions: whether 12 versions and one open thumbnail overflow the
    drawer at 1280x752 (the walkthrough checked it at the old size); whether
    the newest version's head tooltip shows while the pointer crosses it.
    """

    name = "provenance-graph-navigation"
    take_seconds = 300.0
    windows = (("provenance/provenance-history", 15.0),)

    def setup(self, page, ctx) -> None:
        example_01(page, ctx, self)
        self.ids.update(first=self.ids["v1"], newest=self.ids[f"v{EX01_VERSIONS}"])

    def record(self, d) -> None:
        menu(d, "View", "Provenance", name="View > Provenance",
             wait=("provenance_open", {"title": "Dataflow provenance", "total": EX01_VERSIONS, "shows": "newest"}),
             hold=HOLD_OPENED)
        d.click(T(head("newest"), "the newest version"), name="open the newest version",
                wait=("version_open", {"role": "newest", "says": IN_USE_VERSION}), hold=HOLD_OPENED)
        details = d.page.evaluate(IN_BODY_JS, {"sel": f"{base.fill(item('newest'), self.ids)} p",
                                               "text": IN_USE_VERSION})
        self.notes["newest_details"] = details
        if details and not details["whole"]:
            d.reveal(T(f'{item("newest")} p:text-is("{IN_USE_VERSION}")', IN_USE_VERSION),
                     name="down to the newest version's details")
        d.move(T(f"{item('newest')} svg", "its thumbnail"), name="rest on its thumbnail", hold=HOLD_RESULT)
        first = d.page.evaluate(IN_BODY_JS, {"sel": base.fill(head("first"), self.ids)})
        self.notes["first_version"] = first
        if not first or first["centre"]:
            raise TakeFailed(f"the first version's head shows already ({first}): the history fits the drawer, so "
                             "the scene shows no scroll back")
        d.reveal(T(head("first"), "the first version"), name="back up to the first version", hold=HOLD_OPENED)
        d.move(T(SCRIM, "the canvas beside the drawer"), at=(0.08, 0.5), name="rest beside the drawer",
               hold=HOLD_RESULT)


class ProvenanceRevert(Common):
    """Version 6, then version 5, put back from the drawer: each opened to its
    thumbnail and put on the canvas from its own button, a version of its
    own, the canvas a node fewer each time; after each, the drawer closed,
    File > Save (a version too) and the canvas fitted by the app's fit
    control, clicked.

    Setup: a fresh account's copy of example 01, opened, its history made (12
    versions: version 6 holds five nodes and no connection, version 5 four).

    Steps, for version 6 and then 5: View menu, Provenance (the drawer lists
    12, then 14); the version's head clicked open, its thumbnail drawn; the
    pointer rests on the thumbnail, off the head's tooltip; Put this version
    on the canvas (the drawer holds one version more, "Put back version N"
    in use, the canvas what the thumbnail drew); the drawer's close button;
    File menu, Save dataflow (a saved version more); the fit control.

    Windows: provenance/provenance-revert (~18 s planned, the whole take).
    Stills: none.

    Open questions: the take runs about 35 to 45 s with the pacing defaults
    (two reverts, each closed, saved, fitted and the drawer opened again),
    against ~18 s planned: a shorter cut, or one revert in the clip; the fit
    control sets the view at once (fitViewWithMenuOffset, no duration), not
    the plan's 0.6 s animated fit; the drawer's close button has no Curio
    tooltip (an icon-only control); a toast after the save may sit over the
    fit control.
    """

    name = "provenance-reverting-to-a-previous-version"
    take_seconds = 420.0
    windows = (("provenance/provenance-revert", 18.0),)
    #: The versions put back, in turn, each a node fewer than the one before.
    REVERTS = (6, 5)

    def setup(self, page, ctx) -> None:
        project = example_01(page, ctx, self)
        self.state["saved_before"] = saved_versions(ctx.backend, ctx.token, project)

    def record(self, d) -> None:
        total = EX01_VERSIONS
        for k, number in enumerate(self.REVERTS, start=1):
            role = f"v{number}"
            menu(d, "View", "Provenance", name="View > Provenance",
                 wait=("provenance_open", {"title": "Dataflow provenance", "total": total}), hold=HOLD_OPENED)
            d.click(T(head(role), f"version {number}"), name=f"open version {number}",
                    wait=("version_open", {"role": role, "says": PUT_BACK_VERSION}), hold=HOLD_OPENED)
            d.move(T(f"{item(role)} svg", f"version {number}'s thumbnail"),
                   name=f"rest on version {number}'s thumbnail", hold=REST)
            total += 1
            d.click(T(f'{item(role)} button:text-is("{PUT_BACK_VERSION}")', PUT_BACK_VERSION),
                    name=f"put version {number} on the canvas",
                    wait={"check": "put_back", "args": {"version": number, "role": role, "total": total}, "limit": 30},
                    hold=HOLD_RESULT)
            d.click(T(close_provenance("Dataflow provenance"), "close the drawer"), name="close the drawer",
                    wait=("drawer_closed", {"root": PROVENANCE}), hold=REST)
            menu(d, "File", "Save dataflow", name="File > Save dataflow",
                 wait={"check": "saved", "args": {"saves": k}, "limit": 60})
            total += 1
            d.click(T(FIT_VIEW, "fit view"), name="fit the canvas", wait="fitted", hold=HOLD_RESULT)
        d.wait("no_toast", name="the toasts gone")


class ProvenanceStills(Common):
    """Stills only: a node's entries with a branch under run 1, and the
    dataflow's versions with a branch open.

    Setup, on a fresh account's copy of example 01 (12 versions): version 8
    put back over the route the drawer's button calls (version 13, from
    version 8, so versions 9 to 12 go on another branch); the canvas framed
    on the loader and the first Python node, left of where the drawer
    opens; the loader played, then the Python node (run 1); its severity
    bins changed in its editor (a person's typing) and the node played (run
    2); run 1's code put back from the node's drawer and the node played
    (run 3, from run 1). The shapes both drawers read are read back over the
    API and noted, and the folds named by their first items: the one under
    run 1 by the first entry on it, the one under version 8 by version 9.

    Steps: the Python node's Provenance pill (its entries, run 3 in use);
    run 3 opened, its code and its put-back button shown; the fold under run
    1 opened; the pointer rests on the drawer's title; still
    provenance/node-runs; the drawer's close button; View > Provenance; the
    fold under version 8 opened, wheeled into view first when the list opens
    with it out of view; the pointer rests on the title; still
    provenance/branch.

    Windows: none. Stills: provenance/node-runs, provenance/branch (the
    drawer's panel boxed).

    Open questions: the guide's captions name runs alone and a line that
    ends at version 13. Today the typed change is an entry of the node's
    (an edit, so the drawer counts entries and the fold reads "2 entries on
    another branch": the edit, then run 2), and the typing and the code put
    back are versions 14 and 15, after version 13 (history.py: a typing
    point and a code point are listed, a run is not): the captions or the
    way the code changes is the owner's call. Whether run 3's code, open,
    fits the drawer with the fold open above it.
    """

    name = "provenancestills"
    video = False
    take_seconds = 600.0

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts, run_node_and_wait, set_node_code, wait_for_drawer_closed
        from ..walkthroughs.steps import load_example_spec

        project = example_01(page, ctx, self)
        backend, token = ctx.backend, ctx.token
        api_json(f"{backend}/api/projects/{project}/history/{self.ids['v8']}/put-back", token, method="POST")
        deadline = time.monotonic() + 30
        while True:
            canvas = page.evaluate(CANVAS_GRAPH_JS)
            if canvas["nodes"] == len(EX01_NODES) and canvas["edges"] == 1 and not canvas["hidden"]:
                break
            assert time.monotonic() < deadline, f"version 8 did not come back on the canvas: {canvas}"
            time.sleep(0.5)
        wires = [(e["source"], e["target"]) for e in page.evaluate(base.EDGES_JS)]
        assert wires == [(EX01_LOADER, EX01_PYTHON)], (
            f"version 8 does not wire the loader into the first Python node alone: {wires}")
        frame(page, [EX01_LOADER, EX01_PYTHON], (70, 130, 740, 730), max_zoom=0.8)
        code = next(n["content"] for n in load_example_spec(EX01_FILE)["dataflow"]["nodes"] if n["id"] == EX01_PYTHON)
        assert EX01_BINS in code, f"example 01's first Python node no longer holds {EX01_BINS!r}"
        run_node_and_wait(page, EX01_LOADER, node_type=base.LOADER_TYPE, timeout_ms=base.PLAY_LIMIT_MS)
        run_node_and_wait(page, EX01_PYTHON, node_type=base.PYTHON_TYPE, timeout_ms=base.PLAY_LIMIT_MS)
        set_node_code(page, EX01_PYTHON, code.replace(EX01_BINS, EX01_BINS_2))
        run_node_and_wait(page, EX01_PYTHON, node_type=base.PYTHON_TYPE, timeout_ms=base.PLAY_LIMIT_MS)
        entries = node_history_of(backend, token, project, EX01_PYTHON).get("entries") or []
        assert len(entries) >= 2, f"the Python node's history holds {entries}, not its two runs"
        first = str(entries[0]["id"])
        run1 = f'{PROVENANCE} [data-provenance-item="{first}"]'
        page.locator(f"{node_box(EX01_PYTHON)} {NODE_PROVENANCE_PILL}").click()
        page.locator(f"{run1} > button").click()
        page.locator(f'{run1} button:text-is("{PUT_BACK_CODE}")').click()
        deadline = time.monotonic() + 30
        while str(node_history_of(backend, token, project, EX01_PYTHON).get("current")) != first:
            assert time.monotonic() < deadline, "run 1's code did not come back in the Python node"
            time.sleep(1)
        page.locator(close_provenance("Node provenance")).click()
        wait_for_drawer_closed(page, PROVENANCE)
        run_node_and_wait(page, EX01_PYTHON, node_type=base.PYTHON_TYPE, timeout_ms=base.PLAY_LIMIT_MS)
        # The shapes the stills show, as the drawers read them.
        runs = node_history_of(backend, token, project, EX01_PYTHON)
        entries, current = runs.get("entries") or [], runs.get("current")
        ctx.notes["entries"] = [{"id": e["id"], "parent": e.get("parentId"), "kind": e.get("kind", "run"),
                                 "label": e.get("label")} for e in entries]
        ctx.notes["entry_in_use"] = current
        under = [str(e["id"]) for e in entries if str(e.get("parentId")) == first and e["id"] != current]
        assert current is not None and str(current) != first and under, (
            f"the Python node's entries hold no branch under run 1: {ctx.notes['entries']}, in use {current}")
        self.ids.update(entry_now=str(current), entry_branch=under[0])
        self.state["entries_total"] = len(entries)
        versions = history_of(backend, token, project).get("versions") or []
        self.state["history_total"] = len(versions)
        ctx.notes["after_the_load"] = [{"kind": v.get("kind"), "what": v.get("what"), "parent": v.get("parent")}
                                       for v in versions[EX01_VERSIONS:]]
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(f"{node_box(EX01_PYTHON)} {NODE_PROVENANCE_PILL}", "the Python node's Provenance"),
                name="open the Python node's entries",
                wait=("provenance_open", {"title": "Node provenance", "total": "entries_total"}), hold=HOLD_OPENED)
        d.click(T(head("entry_now"), "run 3"), name="open run 3",
                wait=("version_open", {"role": "entry_now", "thumbnail": False, "says": PUT_BACK_CODE}),
                hold=HOLD_OPENED)
        d.click(T(fold("entry_branch"), "the branch under run 1"), name="open the branch under run 1",
                wait=("fold_open", {"role": "entry_branch"}), hold=HOLD_RESULT)
        d.move(T(PROVENANCE_TITLE, "the drawer's title"), name="rest on the drawer's title", hold=HOLD_RESULT)
        d.still("provenance/node-runs", {"drawer": PROVENANCE_PANEL}, name="still of the node's entries")
        d.click(T(close_provenance("Node provenance"), "close the drawer"), name="close the drawer",
                wait=("drawer_closed", {"root": PROVENANCE}), hold=REST)
        menu(d, "View", "Provenance", name="View > Provenance",
             wait=("provenance_open", {"title": "Dataflow provenance", "total": "history_total"}), hold=HOLD_OPENED)
        seen = d.page.evaluate(IN_BODY_JS, {"sel": base.fill(fold("v9"), self.ids)})
        self.notes["branch_fold"] = seen
        if not seen or not seen["whole"]:
            d.reveal(T(fold("v9"), "the branch under version 8"), name="up to the branch under version 8")
        d.click(T(fold("v9"), "the branch under version 8"), name="open the branch versions 9 to 12 are on",
                wait=("fold_open", {"role": "v9"}), hold=HOLD_RESULT)
        d.move(T(PROVENANCE_TITLE, "the drawer's title"), name="rest on the drawer's title", hold=HOLD_RESULT)
        d.still("provenance/branch", {"drawer": PROVENANCE_PANEL}, name="still of the branch open")


# --- run 13: the Crown Heights walkthroughs -----------------------------------------

def crown():
    """The Crown Heights walkthrough's module, whose example, scripted
    replies and helpers the drafts reuse, imported when a take needs it."""
    from ..walkthroughs import crown_heights

    return crown_heights


CHAT = '[role="dialog"][aria-label^="Chat with"]'
SEND = f'{CHAT} button[aria-label="Send"]'
CLOSE_CHAT = f'{CHAT} button[aria-label="Close chat"]'
CHANGE_CARD = f'{CHAT} [role="group"][aria-label^="Change: "]'
PLAN_CARD = f'{CHAT} [role="group"][aria-label^="Change: Plan"]'
AGENTS_TRIGGER = base.TRIGGER.format("agents")
AGENT_ROWS = "#agents-palette [data-agent-coord]"
SCENARIO_DRAWER = '[data-curio-scenario-catalog-drawer="true"]'
OPEN_SCENARIO_DRAWER = f'{SCENARIO_DRAWER}[aria-hidden="false"]'
DEFINE = '[data-testid="scenario-define-panel"]'
SHARE_MENU = MENU.format("Share")
#: The room the chat panel keeps on the window's right (probe_agent's), and
#: the margin a framing leaves.
CHAT_W, PAD = 560, 24
#: What the person and the agents say, beyond what the walkthrough names: the
#: Dataflow Builder's goal and words for the first version, the Node
#: Builder's for the tower, the Dataflow Builder's for the plot and the map
#: (crown_heights.py's scene bodies, word for word).
FIRST_GOAL = ("Compare the shade on Block 1259 without and with the tower proposed at 1550 Bedford "
              "Avenue: first the data, the sun's steps, the open ground and one scenario's GPU steps.")
FIRST_TEXT = ("Here is a first version. Three loaders read the buildings, Block 1259 and the "
              "streets from the Crown Heights dataset. Two nodes list the sun's steps, on the "
              "day you pick and on every day of 2027. The open ground is cut into 3 m cells, "
              "and the buildings are drawn into a heights grid that three GPU steps march the "
              "sun's rays across. A table shows the grid's cells, to check them.")
TOWER_TEXT = ("I add the proposed building on the vacant lot in two parts: its base to 135 ft "
              "(41.1 m), 30 ft back from Eastern Parkway, and its upper floors to 185 ft "
              "(56.4 m), set back above the base.")
TOWER_FOLLOW_UP = "The two parts are in the Map Editor."
PLOT_GOAL = "Plot the block's share in shadow through the day and map the shade the tower adds."
PLOT_TEXT = ("A Vega-Lite plot draws the share of Block 1259's open ground in shadow at each "
             "step of the day, a line per scenario in its color, over the day's window. An "
             "Autark map draws the shade the tower adds, over the buildings, the block and "
             "the streets.")


def badge(name: str, inside: str = "") -> str:
    """The badge that opens *name*'s chat: on the node *inside* names, or in
    the dock."""
    return f'{inside} button[aria-label^="Open chat with {name}"]'.strip()


def composer(name: str) -> str:
    return f'{CHAT} textarea[aria-label="Message {name}"]'


def plan_line(name: str) -> str:
    """*name*'s plan line in its chat (AgentBuilderStrip), where Solve is."""
    return f'{CHAT} [role="group"][aria-label="{name}"]'


def agent_handle(coord: str) -> str:
    return f'#agents-palette [data-agent-coord="{coord}"] > div[draggable="true"]'


def role_of(key: str) -> str:
    """A builder key as a role a selector can name (``%%role%%``)."""
    return key.replace("-", "_")


#: ``({sel, text}) => bool``: an element *sel* finds holds *text*.
TEXT_JS = r"""({sel, text}) => [...document.querySelectorAll(sel)].some((el) => (el.innerText || '').includes(text))"""

#: ``() => {nodes, edges} | null``: how many the canvas holds.
COUNTS_JS = r"""() => {
    const rf = window.__curio_reactFlow;
    return rf ? {nodes: rf.getNodes().length, edges: rf.getEdges().length} : null;
}"""

#: ``(id) => code | null``: the code or spec the canvas's node *id* holds,
#: as crown_heights._wait_for_code reads it.
NODE_CODE_JS = r"""(id) => {
    const n = window.__curio_reactFlow ? window.__curio_reactFlow.getNodes().find((x) => x.id === id) : null;
    const held = n && n.data ? (n.data.code ?? n.data.defaultCode) : null;
    return typeof held === 'string' ? held : null;
}"""

#: ``() => [ids]``: the canvas's nodes.
NODE_IDS_JS = "() => window.__curio_reactFlow ? window.__curio_reactFlow.getNodes().map((n) => n.id) : []"

#: ``({chat, pad}) => [left, top, right, bottom]``: the canvas between the
#: tool rail and *chat* pixels from the window's right, under the top bar
#: and the dataflow's title, *pad* in from each side.
CHAT_AREA_JS = r"""({chat, pad}) => {
    const pane = document.querySelector('.react-flow').getBoundingClientRect();
    const rail = document.getElementById('tools-palette-dock');
    const tops = [...document.querySelectorAll('[data-curio-menu-bar], [data-curio-canvas-title]')]
        .map((el) => el.getBoundingClientRect().bottom);
    return [(rail ? rail.getBoundingClientRect().right : pane.left) + pad, Math.max(pane.top, ...tops) + pad,
            Math.min(pane.right, window.innerWidth - chat) - pad, pane.bottom - pad];
}"""

#: ``(root) => step | null``: the step Define scenario's panel is at.
DEFINE_STEP_JS = r"""(root) => {
    const step = document.querySelector(`${root} li[aria-current="step"]`);
    return step ? (step.innerText || '').replace(/\s+/g, ' ').trim() : null;
}"""


def frame_beside(page, ids, *, chat: int = CHAT_W, max_zoom: float = 1.0) -> dict:
    """Off camera: *ids* framed between the tool rail and where the chat
    opens (*chat* pixels kept on the right), under the top bar."""
    box = page.evaluate(CHAT_AREA_JS, {"chat": chat, "pad": PAD})
    return frame(page, ids, box, max_zoom=max_zoom)


def crown_heights(page, ctx, scene, start=None) -> str:
    """A fresh account and the Crown Heights example as a dataflow of its
    own, cut back by *start* (one of the walkthrough's), not opened yet; the
    scripted model the stack's LLM; its id."""
    from ..utils import stub_db_login, use_scripted_llm

    ch = crown()
    safe_username(ctx)
    spec = ch._example()
    login = stub_db_login(page, ctx.frontend, ctx.backend, username=ctx.username, name="Ada Urbanist",
                          project_name=ch.NAME, project_spec=start(spec) if start else spec)
    ctx.token = login["token"]
    project = login["project"]["id"]
    use_scripted_llm(ctx.backend, ctx.token)
    scene.state["api"] = (ctx.backend, ctx.token, project)
    ctx.notes["project"] = project
    return project


class CrownHeights(Common):
    """What the Crown Heights drafts share: the agent's drop, its chat, its
    plan or change landing, Solve, the nodes' runs and draws. A check fails
    the take at once when the chat shows the scripted model's fallback
    reply (a call no reply was scripted for). The draws are read by the
    walkthrough's own waits, which block: each is a cut's."""

    take_seconds = 600.0

    def scripted_only(self, page) -> None:
        from utk_curio.backend.app.agents.infrastructure.testing_provider import FALLBACK_REPLY

        if page.evaluate(TEXT_JS, {"sel": CHAT, "text": FALLBACK_REPLY}):
            raise TakeFailed(f"the chat shows the scripted model's fallback reply ({FALLBACK_REPLY!r}): a call came "
                             "that no reply was scripted for")

    def open_palette(self, d) -> None:
        d.click(T(AGENTS_TRIGGER, "Agents palette"), name="open the Agents palette",
                wait=("region_open", {"region": "Agent palette", "has": AGENT_ROWS}), hold=HOLD_OPENED)

    def close_palette(self, d) -> None:
        d.click(T(AGENTS_TRIGGER, "Agents palette"), name="close the Agents palette",
                wait=("region_closed", {"region": "Agent palette"}), hold=REST)

    def open_chat(self, d, name: str, inside: str = "") -> None:
        """*name*'s chat, from its badge, unless the drop opened it."""
        if d.page.evaluate(SHOWN_JS, f'{CHAT} textarea[aria-label^="Message "]'):
            return
        d.click(T(badge(name, inside), f"{name}'s badge"), name=f"open {name}'s chat from its badge",
                wait=("chat_open", {"agent": name}), hold=HOLD_OPENED)

    def ask(self, d, name: str, text: str, *, wait) -> None:
        d.click(T(composer(name), f"Message {name}"), name=f"click into Message {name}", hold=REST)
        d.prompt(text, T(SEND, "Send"), name="send it", wait=wait)

    def check_attached(self, page, args):
        """The agent *coord* attached where it was let go: Curio's toast says
        so, and the dataflow's attachments hold it on the canvas, or on the
        node of role *role*."""
        from ..utils import api_json

        want = self.ids.get(args["role"]) if args.get("role") else None
        where = "the node" if want else "the canvas"
        if not page.evaluate(base.TOAST_SAYS_JS, f"Agent attached to {where}."):
            return NotYet(f"no toast says 'Agent attached to {where}.'")
        backend, token, project = api(self)
        listed = (api_json(f"{backend}/api/agents/projects/{project}/attachments", token) or {}).get("attachments") or []
        for a in listed:
            target = a.get("target") or {}
            if (a.get("coord") == args["coord"] and target.get("kind") == ("node" if want else "canvas")
                    and (want is None or target.get("targetId") == want)):
                return {"attachment": a.get("id"), "target": target}
        return NotYet(f"the attachments hold {[(a.get('coord'), a.get('target')) for a in listed]}")

    def check_chat_open(self, page, args):
        sel = f'[role="dialog"][aria-label^="Chat with {args["agent"]}"]'
        if not page.evaluate(SHOWN_JS, f'{sel} textarea[aria-label^="Message "]'):
            return NotYet(f"no chat with {args['agent']} and its composer shows")
        return self.steady(page, "chat", sel)

    def check_chat_closed(self, page, args):
        return not page.evaluate(SHOWN_JS, CHAT) or NotYet("the chat still shows")

    def check_counts(self, page, args):
        """The canvas holds at least *nodes* nodes and *edges* connections."""
        self.scripted_only(page)
        got = page.evaluate(COUNTS_JS) or {}
        if got.get("nodes", 0) < args.get("nodes", 0) or got.get("edges", 0) < args.get("edges", 0):
            return NotYet(f"the canvas holds {got}")
        return got

    def check_plan_landed(self, page, args):
        """The plan's card says its *nodes* nodes, with its Undo, still."""
        self.scripted_only(page)
        if not page.evaluate(TEXT_JS, {"sel": PLAN_CARD, "text": f"{args['nodes']} nodes"}):
            return NotYet(f"no plan card says {args['nodes']} nodes")
        if page.locator(f'{PLAN_CARD} button:text-is("Undo")').count() == 0:
            return NotYet("the plan card shows no Undo")
        return self.steady(page, "plan card", PLAN_CARD, held=0.3)

    def check_change_landed(self, page, args):
        """The agent's change card with its Undo, and the node of role
        *role* holding what setup expects it to."""
        self.scripted_only(page)
        cards = page.locator(CHANGE_CARD)
        if cards.count() == 0 or cards.last.locator('button:text-is("Undo")').count() == 0:
            return NotYet("no change card with its Undo")
        held = page.evaluate(NODE_CODE_JS, self.ids[args["role"]]) or ""
        if held.strip() != self.state["contents"][args["role"]].strip():
            return NotYet(f"the node holds {held[:200]!r}")
        return self.steady(page, "change", CHANGE_CARD, held=0.3)

    def check_reply_done(self, page, args):
        """The turn over: the chat says *says*, shows no Stop, and is titled
        *title*."""
        self.scripted_only(page)
        if not page.evaluate(TEXT_JS, {"sel": CHAT, "text": args["says"]}):
            return NotYet(f"the chat does not say {args['says']!r} yet")
        if page.evaluate(SHOWN_JS, f"{CHAT} [data-agent-turn-stop]"):
            return NotYet("the turn goes on: its Stop shows")
        label = page.evaluate("(sel) => (document.querySelector(sel) || {getAttribute: () => ''})"
                              ".getAttribute('aria-label') || ''", CHAT)
        if args.get("title") and args["title"] not in label:
            return NotYet(f"the chat is labelled {label!r}, not titled {args['title']!r}")
        return self.steady(page, "chat", CHAT, held=0.3)

    def check_solved(self, page, args):
        """Solve over, each planned node (state's planned: role, title)
        solved and holding its content in the saved dataflow, read over the
        API once a second at most; each node's id kept by its role, and its
        content. A Solve that ended with a node not solved fails the take."""
        from ..utils import api_json

        t = time.monotonic()
        if t - self.state.get("solve_read", 0.0) < 1.0:
            return NotYet(self.state.get("solve_said", "Solve not read yet"))
        self.state["solve_read"] = t
        backend, token, project = api(self)
        cards = (api_json(f"{backend}/api/agents/projects/{project}/attachments", token) or {}).get("attachments") or []
        session = next((c.get("builderSession") or {} for c in cards if c.get("coord") == self.state["builder"]), {})
        runs = session.get("nodeRuns") or {}
        saved = api_json(f"{backend}/api/projects/{project}", token)["spec"]["dataflow"]
        found = {}
        for role, title in self.state["planned"].items():
            nodes = [n for n in saved["nodes"] if n.get("title") == title]
            if len(nodes) != 1:
                self.state["solve_said"] = f"{len(nodes)} saved nodes are titled {title!r}"
                return NotYet(self.state["solve_said"])
            found[role] = nodes[0]
        outcomes = {role: runs.get(n["id"]) for role, n in found.items()}
        empty = sorted(role for role, n in found.items() if not (n.get("content") or "").strip())
        ended = session.get("phase") != "solving" and not session.get("solveExecutionId")
        if ended and all(outcome == "solved" for outcome in outcomes.values()) and not empty:
            self.ids.update({role: n["id"] for role, n in found.items()})
            self.state["contents"] = {role: n.get("content") or "" for role, n in found.items()}
            return {"outcomes": outcomes}
        if ended and any(outcome not in (None, "solved") for outcome in outcomes.values()):
            raise TakeFailed(f"Solve ended with the outcomes {outcomes}, and {empty or 'no node'} empty")
        self.state["solve_said"] = f"Solve's phase {session.get('phase')!r}, outcomes {outcomes}, empty {empty}"
        return NotYet(self.state["solve_said"])

    def check_canvas_code(self, page, args):
        """The canvas's node of role *role* holds the content kept for it."""
        held = page.evaluate(NODE_CODE_JS, self.ids[args["role"]])
        want = self.state["contents"][args["role"]]
        if held is None or held.strip() != want.strip():
            return NotYet(f"the node holds {(held or '')[:120]!r}")
        return True

    def check_node_ran(self, page, args):
        """The node of role *role* ran again after the click: it left done,
        or reads done 4 s on (a run too quick to see leave it)."""
        node_id = self.ids[args["role"]]
        began = self.state.setdefault(f"ran:{node_id}", time.monotonic())
        got = page.evaluate(base.STATUS_JS, node_id) or {}
        if got.get("status") == "error":
            raise TakeFailed(f"node {node_id}'s run ended in an error: {(got.get('error') or '')[:600]}")
        if got.get("status") != "done":
            self.state[f"left:{node_id}"] = True
            return NotYet(f"node {node_id} reads {got}")
        if not self.state.get(f"left:{node_id}") and time.monotonic() - began < 4.0:
            return NotYet(f"node {node_id} still reads the run before's done")
        return True

    def check_map_drawn(self, page, args):
        """The Autark map of role *role* drawn once its node ran (blocking:
        the walkthrough's wait)."""
        from ..test_map_edits_e2e import _wait_for_map_drawn

        ran = self.check_node_ran(page, args)
        if not ran:
            return ran
        try:
            _wait_for_map_drawn(page, self.ids[args["role"]], args.get("what", "it ran"))
        except AssertionError as exc:
            return NotYet(str(exc)[:300])
        return True

    def check_plot_drew(self, page, args):
        """The day's plot of role *role* drew both scenarios' lines (blocking:
        the walkthrough's wait)."""
        from ..test_crown_heights_dashboard_e2e import _colors, _plot_drew

        ran = self.check_node_ran(page, args)
        if not ran:
            return ran
        try:
            _plot_drew(page, self.ids[args["role"]], _colors())
        except AssertionError as exc:
            return NotYet(str(exc)[:300])
        return True

    def check_define_at(self, page, args):
        """Define scenario's panel at its step *step*, the Scenario Catalog
        drawer gone, the panel still."""
        step = page.evaluate(DEFINE_STEP_JS, DEFINE)
        if not step or args["step"] not in step:
            return NotYet(f"Define scenario is at {step!r}, not {args['step']!r}")
        if page.locator(OPEN_SCENARIO_DRAWER).count():
            return NotYet("the Scenario Catalog drawer still shows")
        return self.steady(page, "define", DEFINE, held=0.2)

    def check_define_closed(self, page, args):
        return not page.evaluate(SHOWN_JS, DEFINE) or NotYet("Define scenario's panel still shows")

    def open_in_project(self, d, cards: int) -> None:
        """The Scenario Catalog drawer from the top bar, on its In project
        tab (a click on the tab when the drawer opens on Browse all), which
        lists *cards* scenarios. Browse all may list none yet: it reads the
        saved projects, and an account the stub login made has no examples
        until its first listing."""
        d.click(T(base.CATALOGS.format("Scenario Catalog"), "Scenario Catalog"), name="open the Scenario Catalog",
                wait=("scenario_drawer_open", {"cards": 0}), hold=HOLD_OPENED)
        tab = f'{OPEN_SCENARIO_DRAWER} button:has-text("In project")'
        if d.page.locator(tab).count() and d.page.locator(tab).first.get_attribute("aria-pressed") != "true":
            d.click(T(tab, "In project"), name="the In project tab", wait=("in_project", {"cards": cards}),
                    hold=HOLD_RESULT)
        else:
            d.wait("in_project", name=f"the In project tab lists {cards}", args={"cards": cards})

    def edit_as_curio_finds(self, d, scenario_id: str, name: str) -> None:
        """Edit scenario on *scenario_id*'s card (In project tab of the
        Scenario Catalog drawer), its shared context and outcomes found
        again by Curio from its own nodes, and saved, as
        crown_heights._as_curio_finds does."""
        self.open_in_project(d, 2)
        card = f'{OPEN_SCENARIO_DRAWER} [data-testid="scenario-card-{scenario_id}"]'
        d.click(T(f'{card} button:text-is("Edit scenario")', f"{name}'s Edit scenario"),
                name=f"Edit scenario on {name}'s card", wait=("define_at", {"step": "Scenario-specific nodes"}),
                hold=HOLD_OPENED)
        d.click(T(f'{DEFINE} button:text-is("Next: shared context & outcomes")', "Next: shared context & outcomes"),
                name="Next: shared context & outcomes", wait=("define_at", {"step": "Shared context & outcomes"}),
                hold=HOLD_RESULT)
        d.click(T(f'{DEFINE} button:text-is("Start again from what Curio found")', "Start again from what Curio found"),
                name="Start again from what Curio found", wait=("shown", {"sel": DEFINE, "held": 0.3}), hold=HOLD_RESULT)
        d.click(T(f'{DEFINE} [data-testid="scenario-define-save"]', "Save"), name=f"save {name}",
                wait="define_closed", hold=HOLD_RESULT)


class CrownHeightsFirstVersion(CrownHeights):
    """The Dataflow Builder, dropped on the empty canvas, plans the first
    version from a short prompt; the plan lands as the agent drags its nodes
    in, with its card and plan line; Solve on the plan line writes their
    code (the wait is cut).

    Setup: a fresh account's dataflow named after the example and empty
    (crown_heights._empty), the Crown Heights dataset added, the Dataflow
    Builder in it; the scripted model answers the plan (the first version
    and the check table), the chat's title and each Solve call with the
    example's code (crown_heights.py's own replies).

    Steps: Agents palette; the Dataflow Builder's handle dragged onto the
    empty canvas (attached to the canvas); the palette closed; its chat from
    its badge, unless the drop opened it; the prompt typed in full and sent;
    the canvas's nodes counted in as the agent drags each one (a wait a
    node, so none is cut); the plan's card with its 12 nodes and Undo;
    Solve on the plan line; cut while Solve writes; the tower's GPU step
    holds its code on the canvas; Close chat; the fit control.

    Windows: crown-heights/crown-heights-build-first-version (~30 s, the
    whole take; its clip name a guess). Stills: none.

    Open questions: the prompt typed in full takes about 10 s at the typing
    rate (the walkthrough typed it too); the take runs about 40 s, Solve's
    wait cut; whether the drop opens the chat by itself; whether the dock's
    badge is the one badge of that name.
    """

    name = "crown-heights-build-first-version"
    take_seconds = 600.0
    windows = (("crown-heights/crown-heights-build-first-version", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts, script_agent_replies

        ch = crown()
        project = crown_heights(page, ctx, self, ch._empty)
        api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                 payload={"datasetId": ch.DATASET}, timeout=120)
        builder = ch._agent("agent.curio.dataflow-builder")
        ch._install(ctx, ctx.token, project, builder)
        spec = ch._example()
        refs = {key: ch.nid(key) for key in ch.FIRST_VERSION}
        table = ({"ref": "check-table", "nodeType": ch.TABLE_TYPE, "title": ch.TABLE_TITLE, "intent": ch.TABLE_GOAL},
                 [{"from": "ground", "to": "check-table", "toHandle": "in"}])
        plan = ch._plan(spec, refs, FIRST_GOAL, extra=(table,))
        script_agent_replies(ctx.backend, ch._plan_reply(FIRST_TEXT, plan), ch.FIRST_TITLE,
                             by_intent=ch._solve_replies(spec, refs), dataflow=project)
        nodes = ch._nodes(spec)
        self.state.update(builder=builder.dir_name, builder_name=builder.name, nodes=len(plan["nodes"]),
                          planned={role_of(key): nodes[node_id]["title"] for key, node_id in refs.items()})
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        ch = crown()
        coord, name, count = self.state["builder"], self.state["builder_name"], self.state["nodes"]
        self.open_palette(d)
        d.drag(T(agent_handle(coord), f"{name}'s handle"), base.BARE, name=f"drag {name} onto the empty canvas",
               how="dnd", wait={"check": "attached", "args": {"coord": coord}, "limit": 30})
        self.close_palette(d)
        self.open_chat(d, name)
        self.ask(d, name, ch.FIRST_PROMPT, wait={"check": "counts", "args": {"nodes": 1}, "limit": 90})
        for k in range(2, count + 1):
            d.wait("counts", name=f"the agent drags node {k} in", args={"nodes": k}, limit=30)
        d.wait("plan_landed", name="the plan's card", args={"nodes": count}, hold=HOLD_OPENED, limit=30)
        d.click(T(f'{plan_line(name)} button:text-is("Solve")', "Solve"), name="Solve on the plan line", hold=REST)
        d.cut("solved", name="cut while Solve writes the code", limit=ch.SOLVE_S)
        d.wait("canvas_code", name="the GPU tower step holds its code", args={"role": "base_tower"}, limit=60)
        d.click(T(CLOSE_CHAT, "Close chat"), name="close the chat", wait="chat_closed", hold=REST)
        d.click(T(FIT_VIEW, "fit view"), name="fit the canvas", wait="fitted", hold=HOLD_RESULT)
        d.hold(HOLD_RESULT)


class CrownHeightsMapEditor(CrownHeights):
    """The Node Builder, dropped on the Map Editor, adds the tower proposed at
    1550 Bedford Avenue in two parts; its change lands with its reply, the
    node played, both parts on the map with the proposed building (its
    redraw cut).

    Setup: a fresh account's copy of the example, its Map Editor holding no
    edit (crown_heights._without_edits), the Node Builder in it, the
    scripted model answering its write of the example's two edits, its
    follow-up and the chat's title; opened, Run All, the Map Editor and the
    map with the proposed building framed left of where the chat opens, the
    map drawn and its drawing kept, so its redraw is told.

    Steps: Agents palette; the Node Builder's handle dragged onto a quiet
    point of the Map Editor (attached to the node); the palette closed; its
    chat from the node's badge, unless the drop opened it; the prompt typed
    in full and sent; the change card with its Undo and the edits in the
    node; the follow-up said, the chat titled; Close chat; the Map Editor's
    Run; cut while the steps below it run again and the map redraws; held.

    Windows: crown-heights/crown-heights-build-map-editor (~30 s, the whole
    take; its clip name a guess). Stills: none.

    Open questions: the prompt typed in full takes about 14 s at the typing
    rate (the walkthrough showed 48 characters and cut to the whole); the
    map is framed beside the editor from the start, where the walkthrough
    moved the camera between them; Autark 5's basemap may let a drawn check
    pass before the layers draw.
    """

    name = "crown-heights-build-map-editor"
    take_seconds = 600.0
    windows = (("crown-heights/crown-heights-build-map-editor", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..test_map_edits_e2e import _wait_for_map_drawn
        from ..utils import dismiss_toasts, keep_drawing, require_webgpu, run_all_and_wait, script_agent_replies

        ch = crown()
        project = crown_heights(page, ctx, self, ch._without_edits)
        builder = ch._agent("agent.curio.node-builder")
        editor, with_map = ch.nid("add-building"), ch.nid("shadow-map")
        edits = ch._nodes(ch._example())[editor]["content"]
        ch._install(ctx, ctx.token, project, builder)
        script_agent_replies(ctx.backend, ch._write_reply(TOWER_TEXT, editor, edits), TOWER_FOLLOW_UP, ch.TOWER_TITLE,
                             dataflow=project)
        self.ids.update(editor=editor, map=with_map)
        self.state.update(builder=builder.dir_name, builder_name=builder.name, contents={"editor": edits})
        open_dataflow(page, ctx, project, [editor, with_map])
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=ch.RUN_ALL_MS)
        frame_beside(page, [editor, with_map])
        _wait_for_map_drawn(page, with_map, "the Run All before the tower")
        keep_drawing(page, f"#autk-grammar-map-{with_map}")
        dismiss_toasts(page)

    def record(self, d) -> None:
        ch = crown()
        coord, name = self.state["builder"], self.state["builder_name"]
        self.open_palette(d)
        quiet = d.page.evaluate(base.QUIET_POINT_JS, self.ids["editor"])
        self.notes["editor_point"] = quiet
        if not quiet or quiet.get("dx") is None:
            raise TakeFailed(f"the Map Editor shows no point that would hand a drop to the canvas: {quiet}")
        d.drag(T(agent_handle(coord), f"{name}'s handle"), T(base.node("editor"), "the Map Editor"),
               name=f"drag {name} onto the Map Editor", drop_at=(0, 0, quiet["dx"], quiet["dy"]), how="dnd",
               wait={"check": "attached", "args": {"coord": coord, "role": "editor"}, "limit": 30})
        self.close_palette(d)
        self.open_chat(d, name, base.node("editor"))
        self.ask(d, name, ch.TOWER_PROMPT, wait={"check": "change_landed", "args": {"role": "editor"}, "limit": 60})
        d.wait("reply_done", name="the follow-up said", args={"says": TOWER_FOLLOW_UP, "title": ch.TOWER_TITLE},
               hold=HOLD_RESULT, limit=60)
        d.click(T(CLOSE_CHAT, "Close chat"), name="close the chat", wait="chat_closed", hold=REST)
        d.click(T(base.node("editor", base.PLAY), "the Map Editor's Run"), name="play the Map Editor", hold=REST)
        d.cut("tower_drawn", name="cut while the map redraws with the tower", limit=ch.RUN_ALL_MS / 1000)
        d.hold(HOLD_RESULT)

    def check_tower_drawn(self, page, args):
        """Played, the Map Editor done with its two edits listed, and the map
        drew again with them once the steps below ran (blocking: the
        walkthrough's waits)."""
        from ..test_map_edits_e2e import _wait_for_map_drawn, _wait_for_redraw
        from ..utils.capture_waits import _wait_for_no_node_running

        ran = self.check_node_ran(page, {"role": "editor"})
        if not ran:
            return ran
        adds = page.locator(f'{base.fill(base.node("editor"), self.ids)} li[data-edit-op="add"]').count()
        if adds != 2:
            return NotYet(f"the Map Editor lists {adds} added features, not 2")
        try:
            _wait_for_redraw(page, self.ids["map"], "the tower was added")
            _wait_for_no_node_running(page, timeout_ms=crown().RUN_ALL_MS)
            _wait_for_map_drawn(page, self.ids["map"], "the steps below the Map Editor ran again")
        except AssertionError as exc:
            return NotYet(str(exc)[:300])
        return True


class CrownHeightsPlotAndMap(CrownHeights):
    """In the Dataflow Builder's chat, a two node plan lands (the day's plot
    and the map of the shade the tower adds); Solve on its plan line writes
    their specs (cut); Edit scenario on both cards takes them among each
    scenario's shared outcomes; the plot and the map play (their draws
    cut).

    Setup: a fresh account's copy of the example without the plot and the
    map (crown_heights._without_plot_and_map), the Dataflow Builder attached
    to the canvas, the scripted model answering the plan, the chat's title
    and each Solve call; opened, Run All, every node framed left of where
    the chat opens.

    Steps: the chat from the dock's badge; the prompt typed in full and
    sent; the two nodes counted in; the plan's card with its 2 nodes and
    Undo; Solve on the plan line; cut while Solve writes; both nodes hold
    their specs; Close chat; for each scenario, the Scenario Catalog button,
    the In project tab when it is not the one shown, Edit scenario on its
    card, Next: shared context & outcomes, Start again from what Curio
    found, Save; the fit control; the plot's Run, its draw cut; the map's
    Run, its draw cut; held.

    Windows: crown-heights/crown-heights-build-plot-and-map (~30 s, the
    whole take; its clip name a guess). Stills: none.

    Open questions: the take runs past a minute with two scenario edits on
    camera (the walkthrough cut them); after the app's fit the plot and the
    map play small among 33 nodes, where the walkthrough moved the camera
    to them; the prompt typed in full takes about 9 s.
    """

    name = "crown-heights-build-plot-and-map"
    take_seconds = 780.0
    windows = (("crown-heights/crown-heights-build-plot-and-map", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, require_webgpu, run_all_and_wait, script_agent_replies

        ch = crown()
        project = crown_heights(page, ctx, self, ch._without_plot_and_map)
        builder = ch._agent("agent.curio.dataflow-builder")
        spec = ch._example()
        refs = {key: ch.nid(key) for key in ch.PLOT_AND_MAP}
        plan = ch._plan(spec, refs, PLOT_GOAL)
        ch._install(ctx, ctx.token, project, builder, target={"kind": "canvas"})
        script_agent_replies(ctx.backend, ch._plan_reply(PLOT_TEXT, plan), ch.PLOT_AND_MAP_TITLE,
                             by_intent=ch._solve_replies(spec, refs), dataflow=project)
        nodes = ch._nodes(spec)
        self.state.update(builder=builder.dir_name, builder_name=builder.name,
                          planned={role_of(key): nodes[node_id]["title"] for key, node_id in refs.items()},
                          scenarios=[(s["id"], s["name"]) for s in spec["dataflow"]["scenarios"]])
        open_dataflow(page, ctx, project, [ch.nid("shadow-map")])
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=ch.RUN_ALL_MS)
        ids = page.evaluate(NODE_IDS_JS)
        self.state["before"] = len(ids)
        frame_beside(page, ids)
        dismiss_toasts(page)

    def record(self, d) -> None:
        ch = crown()
        name, before = self.state["builder_name"], self.state["before"]
        self.open_chat(d, name)
        self.ask(d, name, ch.PLOT_AND_MAP_PROMPT, wait={"check": "counts", "args": {"nodes": before + 1}, "limit": 90})
        d.wait("counts", name="the agent drags the second node in", args={"nodes": before + 2}, limit=30)
        d.wait("plan_landed", name="the plan's card", args={"nodes": 2}, hold=HOLD_OPENED, limit=30)
        d.click(T(f'{plan_line(name)} button:text-is("Solve")', "Solve"), name="Solve on the plan line", hold=REST)
        d.cut("solved", name="cut while Solve writes the specs", limit=ch.SOLVE_S)
        for role in ("plot", "added_map"):
            d.wait("canvas_code", name=f"the {role} holds its spec", args={"role": role}, limit=60)
        d.click(T(CLOSE_CHAT, "Close chat"), name="close the chat", wait="chat_closed", hold=REST)
        for scenario_id, scenario in self.state["scenarios"]:
            self.edit_as_curio_finds(d, scenario_id, scenario)
        d.click(T(FIT_VIEW, "fit view"), name="fit the canvas", wait="fitted", hold=HOLD_RESULT)
        d.click(T(base.node("plot", base.PLAY), "the plot's Run"), name="play the day's plot", hold=REST)
        d.cut("plot_drew", name="cut while the plot draws", args={"role": "plot"}, limit=120)
        d.click(T(base.node("added_map", base.PLAY), "the map's Run"), name="play the map of the added shade",
                hold=REST)
        d.cut("map_drawn", name="cut while the map draws", args={"role": "added_map", "what": "Solve wrote its spec"},
              limit=120)
        d.hold(HOLD_RESULT)


class CrownHeightsDashboard(CrownHeights):
    """Run and saved, the Crown Heights study opens as its dashboard from
    Share > Open dashboard: the winter tiles, then the summer Day radio and
    the redraw (its wait cut).

    Setup: Open dashboard's link made to open in this tab (an init script,
    batch A's same stand-in); a fresh account's copy of the whole example,
    opened, Run All, the winter solstice drawn on the canvas, File > Save
    (off camera: a save keeps the outputs the tiles read), every node
    framed.

    Steps: Share menu; STAND-IN same tab: Open dashboard; cut while the
    dashboard draws the winter tiles, then held on them; each map's drawing
    kept and the winter plot read, off camera, so the redraw is told; the
    Day radio's Summer solstice; cut while the maps and the plot redraw;
    held.

    Windows: crown-heights/crown-heights-build-dashboard (~30 s, the whole
    take; its clip name a guess). Stills: none.

    Open questions: the new tab's stand-in duplicates batch A's dashboard
    scene's (one to keep at merge); the Day radio is MUI's, its input over
    its dot, which the click aims at.
    """

    name = "crown-heights-build-dashboard"
    take_seconds = 600.0
    windows = (("crown-heights/crown-heights-build-dashboard", 30.0),)
    OPEN = "STAND-IN same tab: Share > Open dashboard"

    def setup(self, page, ctx) -> None:
        from ..test_crown_heights_dashboard_e2e import _colors, _ids, _shows_winter
        from ..utils import dismiss_toasts, require_webgpu, run_all_and_wait, save_dataflow

        ch = crown()
        page.add_init_script(script=SAME_TAB_SCRIPT)
        project = crown_heights(page, ctx, self)
        ids = _ids()
        self.ids.update(steps=ids["steps"])
        open_dataflow(page, ctx, project, [ids["steps"]])
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=ch.RUN_ALL_MS)
        _shows_winter(page, ids, _colors(), "the owner's Run All", on_canvas=True)
        save_dataflow(page)
        frame_beside(page, page.evaluate(NODE_IDS_JS), chat=0)
        dismiss_toasts(page)

    def record(self, d) -> None:
        from utk_curio.backend.tests._support.crown_heights import SUMMER

        d.click(T(SHARE_MENU, "Share menu"), name="open the Share menu", wait=("menu_open", {"label": "Share"}),
                hold=HOLD_OPENED)
        d.click(T(base.menu_item("Open dashboard"), "Open dashboard"), name=self.OPEN, hold=REST)
        d.cut("dashboard_winter", name="cut while the dashboard draws", limit=180, hold=HOLD_OPENED)
        d.wait("redraw_watched", name="the maps' drawings kept, off camera")
        d.click(T(f'{base.node("steps")} input[type="radio"][value="{SUMMER["Day"]}"]', SUMMER["Day"]),
                name=f"pick the {SUMMER['Day']}", hold=REST)
        d.cut("dashboard_summer", name="cut while the maps and the plot redraw", limit=180, hold=HOLD_OPENED)

    def check_dashboard_winter(self, page, args):
        """The dashboard's page, the winter solstice drawn on every tile and
        its radio checked (blocking: the walkthrough's waits)."""
        from utk_curio.backend.tests._support.crown_heights import WINTER

        from ..test_crown_heights_dashboard_e2e import _colors, _ids, _shows_winter

        path = page.evaluate("() => location.pathname")
        if not path.startswith("/dashboard/"):
            return NotYet(f"the page is {path}")
        winter = f'{base.fill(base.node("steps"), self.ids)} input[type="radio"][value="{WINTER["Day"]}"]'
        if not page.locator(winter).count() or not page.locator(winter).is_checked():
            return NotYet(f"the {WINTER['Day']} is not checked")
        try:
            _shows_winter(page, _ids(), _colors(), "the dashboard opened")
        except AssertionError as exc:
            return NotYet(str(exc)[:300])
        return True

    def check_redraw_watched(self, page, args):
        """Each map's drawing kept and the winter plot read, so their redraws
        are told; the summer radio ready."""
        from utk_curio.backend.tests._support.crown_heights import SUMMER

        from ..test_crown_heights_dashboard_e2e import _PLOT_PIXELS_JS, _ids, _keep_drawing_maps

        summer = f'{base.fill(base.node("steps"), self.ids)} input[type="radio"][value="{SUMMER["Day"]}"]'
        if not page.locator(summer).count() or page.locator(summer).is_disabled():
            return NotYet(f"the {SUMMER['Day']} is not ready")
        ids = _ids()
        self.state["winter_plot"] = page.evaluate(_PLOT_PIXELS_JS, ids["plot"])
        _keep_drawing_maps(page, ids)
        return True

    def check_dashboard_summer(self, page, args):
        """The maps and the day's plot drew again for the summer solstice,
        its radio checked (blocking: the walkthrough's waits)."""
        from utk_curio.backend.tests._support.crown_heights import SUMMER

        from ..test_crown_heights_dashboard_e2e import _ids, _maps_redrew, _plot_redrew

        ids = _ids()
        try:
            _maps_redrew(page, ids, "the summer solstice was picked")
            _plot_redrew(page, ids["plot"], self.state["winter_plot"])
        except AssertionError as exc:
            return NotYet(str(exc)[:300])
        summer = f'{base.fill(base.node("steps"), self.ids)} input[type="radio"][value="{SUMMER["Day"]}"]'
        return page.locator(summer).is_checked() or NotYet(f"the {SUMMER['Day']} is not checked")


#: STAND-IN: Share > Open dashboard followed in this tab, as batch A's
#: dashboard scene does it (its words): the menu's link opens a new tab
#: (target="_blank"), and a take's Driver holds one page, so a listener in
#: the capture phase takes the target off as the link is clicked. An init
#: script, so every page the take opens has it.
SAME_TAB_SCRIPT = r"""document.addEventListener('click', (event) => {
    const link = event.target && event.target.closest
        ? event.target.closest('a[data-testid="open-dashboard-link"]') : null;
    if (link) link.removeAttribute('target');
}, true);"""


#: Define scenario's room on the window's right: the narrow drawer's width
#: (CatalogDrawerShell.module.css), which the opening framing keeps clear.
DEFINE_W = 520
SCENARIO_NAME = f'{DEFINE} [data-testid="scenario-define-name"]'
SCENARIO_COLOR = f'{DEFINE} [data-testid="scenario-define-color"]'
SET_NAME = f'{DEFINE} [data-testid="scenario-define-set-name"]'
DEFINE_SAVE = f'{DEFINE} [data-testid="scenario-define-save"]'
EDIT_FEATURES_TILE = "#tile-edit-features"
EDIT_FEATURES_TYPE = "curio.builtin/edit-features"

#: ``({root, part}) => [ids]``: the nodes Define scenario's list *part*
#: holds (nodes, context or outcomes).
DEFINE_LIST_JS = r"""({root, part}) => [...document.querySelectorAll(
    `${root} [data-testid="scenario-define-${part}"] [data-node]`)].map((el) => el.getAttribute('data-node'))"""

#: ``() => [ids]``: the canvas's selected nodes.
SELECTED_JS = "() => window.__curio_reactFlow.getNodes().filter((n) => n.selected).map((n) => n.id)"

#: ``() => {original: copy}``: the nodes Duplicate scenario made, by the
#: node each copies (crown_heights' read of copiedFrom).
COPIES_JS = r"""() => Object.fromEntries(window.__curio_reactFlow.getNodes()
    .filter((n) => n.data && Array.isArray(n.data.copiedFrom) && n.data.copiedFrom.length)
    .map((n) => [n.data.copiedFrom[n.data.copiedFrom.length - 1], n.id]))"""

#: ``() => {name: id}``: the scenarios framed on the canvas, by the name
#: their header's chip shows.
SCENARIO_HEADERS_JS = r"""() => Object.fromEntries([...document.querySelectorAll('[data-scenario-header]')]
    .map((h) => [((h.querySelector('span') || {}).textContent || '').trim(), h.getAttribute('data-scenario-header')]))"""


class CrownHeightsScenarios(CrownHeights):
    """Two scenarios by hand, as walkthroughs/crown_heights.py's
    crown_heights_scenarios builds them: the first version's GPU chain
    defined as a scenario in a set of its own, with the shared context Curio
    finds; duplicated as a second; a Map Editor node put into the second
    between the buildings and its chain; the agent's check table taken out.

    Setup: a fresh account and the walkthrough's first version (the chain a
    column right, the check table beside the grid), opened; the open ground,
    the chain and the table framed left of where Define scenario opens.

    Steps: STAND-IN Shift-drag: the chain selected by a box with Shift held
    (Playwright's own pointer, as the walkthrough's); View > Define
    scenario (its nodes list the chain); Next: shared context & outcomes
    (the context Curio finds, no outcome); Next: name & set; STAND-IN
    clear, then the name clicked and typed; STAND-IN color; STAND-IN clear,
    then the new set's name clicked and typed; Save scenario. The Scenario
    Catalog's In project tab; Duplicate scenario on the one card; cut, as
    the walkthrough cuts it: STAND-IN name, color and Save of the copy
    (the copies' ids, the two scenarios' and the copy's two connections'
    kept by role). Cut while Define scenario's toast fades; the fit control
    (every node, the copies below the chain); each of the copy's two
    connections clicked, then STAND-IN key: Delete; the Built-in palette,
    the Map Editor tile dragged a column left of the copy, the palette
    closed; three wires drawn (buildings to the Map Editor, the Map Editor
    to the copy's first circle, the open ground to its second); the Map
    Editor selected by its header strip; In project again, Edit scenario on
    the second card (its nodes list the copies); + Add selected node; Next;
    Save; the table's Delete node (its tooltip); the fit control; held.

    Windows: crown-heights/crown-heights-build-scenarios (planned ~30 s;
    this take runs far longer: the whole of the walkthrough's clip, with
    its one cut). Stills: none.

    Open questions: five kinds of STAND-IN (a key held through a drag, a
    key pressed, a color picked, a field's text selected to type over, and
    the copy's naming in a cut); the walkthrough reframes before nearly
    every step, which on camera only the fit control may do, so the steps
    after the duplicate run at fit-all's zoom (small handles for the
    wires); the Map Editor is selected before Edit scenario opens, not
    after, since the panel may cover it on the canvas; the drop and the
    Shift-drag's corner are checked on the empty canvas and fail the take
    when the palette or a node is there.
    """

    name = "crown-heights-build-scenarios"
    take_seconds = 600.0
    windows = (("crown-heights/crown-heights-build-scenarios", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        ch = crown()
        project = crown_heights(page, ctx, self, ch._first_version)
        example = ch._example()["dataflow"]
        without, with_ = example["scenarios"]
        [scenario_set] = example["scenarioSets"]
        chain = [ch.nid(key) for key in ch.TO_THE_GPU]
        reads = ch._reads(ch._first_version(ch._example())["dataflow"], chain, set(chain))
        self.state.update(chain=chain, found=[n for n in without["context"] if n in reads], without=without,
                          with_=with_, set_name=scenario_set["name"])
        self.ids.update(ground=ch.nid("ground"), buildings=ch.nid("buildings"), table=ch.TABLE)
        open_dataflow(page, ctx, project, [*chain, ch.TABLE])
        frame_beside(page, [ch.nid("ground"), *chain, ch.TABLE], chat=DEFINE_W)
        dismiss_toasts(page)

    def record(self, d) -> None:
        st = self.state
        without, with_ = st["without"], st["with_"]
        d.wait("chain_selected", name="STAND-IN Shift-drag: a box around the chain, Shift held", limit=30)
        menu(d, "View", "Define scenario", name="View > Define scenario",
             wait=("define_lists", {"step": "Scenario-specific nodes", "part": "nodes", "ids": st["chain"]}),
             hold=HOLD_OPENED)
        d.click(T(f'{DEFINE} button:text-is("Next: shared context & outcomes")', "Next: shared context & outcomes"),
                name="Next: shared context & outcomes",
                wait=("define_lists", {"step": "Shared context & outcomes", "part": "context", "ids": st["found"],
                                       "none": "outcomes"}), hold=HOLD_OPENED)
        d.click(T(f'{DEFINE} button:text-is("Next: name & set")', "Next: name & set"), name="Next: name & set",
                wait=("define_at", {"step": "Name & set"}), hold=HOLD_RESULT)
        d.wait("cleared", name="STAND-IN clear: the scenario's name", args={"sel": SCENARIO_NAME})
        d.click(T(SCENARIO_NAME, "Scenario name"), name="click into the scenario's name", hold=REST)
        d.type(without["name"], name=f"type {without['name']}",
               wait=("typed", {"sel": SCENARIO_NAME, "text": without["name"], "held": 0.2}))
        d.wait("color_set", name=f"STAND-IN color: {without['color']}", args={"color": without["color"]})
        d.wait("cleared", name="STAND-IN clear: the new set's name", args={"sel": SET_NAME})
        d.click(T(SET_NAME, "New scenario set name"), name="click into the new set's name", hold=REST)
        d.type(st["set_name"], name=f"type {st['set_name']}",
               wait=("typed", {"sel": SET_NAME, "text": st["set_name"], "held": 0.2}))
        d.click(T(DEFINE_SAVE, "Save scenario"), name="Save scenario", wait="define_closed", hold=HOLD_RESULT)

        self.open_in_project(d, 1)
        d.click(T(f'{OPEN_SCENARIO_DRAWER} [data-testid^="scenario-card-"] button:text-is("Duplicate scenario")',
                  "Duplicate scenario"), name="Duplicate scenario on its card",
                wait=("define_at", {"step": "Name & set"}), hold=HOLD_OPENED)
        d.cut("copy_named", name="STAND-IN, cut as the walkthrough cuts it: the copy named, its color, saved",
              args={"name": with_["name"], "color": with_["color"], "first": without["name"]}, limit=60)
        d.cut("no_toast", name="cut while Define scenario's toast fades", limit=30)
        d.click(T(FIT_VIEW, "Fit view"), name="fit the canvas to every node", wait="fitted", hold=HOLD_RESULT)

        for source in ("ground", "buildings"):
            edge = f'.react-flow__edge[data-testid="rf__edge-%%{source}_edge%%"]'
            point = d.page.evaluate(crown()._EDGE_POINT_JS, self.ids[f"{source}_edge"])
            box = d.page.locator(base.fill(edge, self.ids)).bounding_box()
            if not point or not box:
                raise TakeFailed(f"no point of the connection from the {source} to the copy is in view: {point}, {box}")
            at = ((point[0] - box["x"]) / box["width"], (point[1] - box["y"]) / box["height"])
            self.notes[f"{source}_edge_at"] = at
            d.click(T(edge, f"the connection from the {source} to the copy"), at=at,
                    name=f"click the connection from the {source} to the copy",
                    wait=("edge_selected", {"role": f"{source}_edge"}), hold=REST)
            d.wait("edge_deleted", name="STAND-IN key: Delete", args={"role": f"{source}_edge"}, hold=HOLD_RESULT)

        builtin = T(base.TRIGGER.format("builtin"), "Built-in palette")
        d.click(builtin, name="open the Built-in palette",
                wait=("region_open", {"region": "Built-in palette", "has": EDIT_FEATURES_TILE}), hold=HOLD_OPENED)
        zoom = d.page.evaluate("() => window.__curio_reactFlow.getViewport().zoom")
        tower = d.page.locator(base.fill(base.node("tower_copy"), self.ids)).bounding_box()
        pane = d.page.locator(base.PANE).bounding_box()
        drop = (tower["x"] - crown().CHAIN_SHIFT * zoom, tower["y"])
        self.notes["editor_drop"] = drop
        if not d.page.evaluate(crown()._ON_PANE_JS, list(drop)):
            raise TakeFailed(f"the Map Editor's drop point {drop} is not on the empty canvas (the palette's panel?)")
        d.drag(T(EDIT_FEATURES_TILE, "the Map Editor tile"), T(base.PANE, "the canvas"),
               name="drag a Map Editor a column left of the copy",
               drop_at=(0, 0, drop[0] - pane["x"], drop[1] - pane["y"]), how="dnd",
               wait={"check": "editor_dropped", "limit": 30})
        d.click(builtin, name="close the Built-in palette", wait=("region_closed", {"region": "Built-in palette"}),
                hold=HOLD_RESULT)
        for source, target, handle in (("buildings", "editor", "in"), ("editor", "tower_copy", "in"),
                                       ("ground", "tower_copy", "in_1")):
            d.drag(T(base.node(source, '.react-flow__handle[data-handleid="out"]'), f"the {source}'s output"),
                   T(base.node(target, f'.react-flow__handle[data-handleid="{handle}"]'), f"the {target}'s {handle}"),
                   name=f"a wire from the {source} to the {target}'s {handle}", how="pointer",
                   wait=("wire_made", {"source": source, "target": target, "handle": handle}), hold=HOLD_RESULT)

        zoom = d.page.evaluate("() => window.__curio_reactFlow.getViewport().zoom")
        d.click(T(base.node("editor"), "the Map Editor's header"), at=(0, 0, 300 * zoom, max(4.0, 8 * zoom)),
                name="select the Map Editor by its header", wait=("node_selected", {"role": "editor"}), hold=REST)
        self.open_in_project(d, 2)
        d.click(T(f'{OPEN_SCENARIO_DRAWER} [data-testid="scenario-card-%%second%%"] button:text-is("Edit scenario")',
                  f"{with_['name']}'s Edit scenario"), name=f"Edit scenario on {with_['name']}'s card",
                wait=("define_lists", {"step": "Scenario-specific nodes", "part": "nodes", "roles": self.copy_roles()}),
                hold=HOLD_OPENED)
        d.click(T(f'{DEFINE} [data-testid="scenario-define-nodes"] button:text-is("+ Add selected node")',
                  "+ Add selected node"), name="+ Add selected node",
                wait=("define_lists", {"step": "Scenario-specific nodes", "part": "nodes",
                                       "roles": ["editor", *self.copy_roles()]}), hold=HOLD_RESULT)
        d.click(T(f'{DEFINE} button:text-is("Next: shared context & outcomes")', "Next: shared context & outcomes"),
                name="Next: shared context & outcomes",
                wait=("define_lists", {"step": "Shared context & outcomes", "part": "context", "ids": st["found"],
                                       "none": "outcomes"}), hold=HOLD_OPENED)
        d.click(T(DEFINE_SAVE, "Save"), name=f"save {with_['name']}", wait="define_closed", hold=HOLD_RESULT)
        d.click(T(base.node("table", 'button[aria-label="Delete node"]'), "the table's Delete node"),
                name="take the check table out", wait=("node_gone", {"role": "table"}), hold=HOLD_RESULT)
        d.click(T(FIT_VIEW, "Fit view"), name="fit the canvas to every node", wait="fitted", hold=HOLD_RESULT)
        d.hold(1.5)

    def copy_roles(self) -> list:
        """The roles of the copies Duplicate scenario made (check_copy_named
        keeps them), one for each node of the chain."""
        return [f"copy_{i}" for i in range(len(self.state["chain"]))]

    def check_chain_selected(self, page, args):
        """STAND-IN: the chain selected as crown_heights._shift_drag_around
        selects it, Shift held through a box dragged from below right of the
        chain to above left of it on the empty canvas: Playwright's own
        pointer and keys, as the driver holds no key."""
        chain = self.state["chain"]
        selected = page.evaluate(SELECTED_JS)
        if sorted(selected) == sorted(chain):
            return self.settled("selection", sorted(selected), held=0.3)
        dragged = self.state.get("shift_dragged")
        if dragged:
            if time.monotonic() - dragged > 2.0:
                raise TakeFailed(f"the Shift-drag selected {selected}, not the chain {chain}")
            return NotYet(f"the selection reads {selected}")
        boxes = [page.locator(node_box(n)).bounding_box() for n in chain]
        if not all(boxes):
            return NotYet("a node of the chain shows no box")
        left, top = min(b["x"] for b in boxes) - 12, min(b["y"] for b in boxes) - 12
        right = max(b["x"] + b["width"] for b in boxes) + 12
        bottom = max(b["y"] + b["height"] for b in boxes) + 12
        if not page.evaluate(crown()._ON_PANE_JS, [right, bottom]):
            raise TakeFailed(f"the Shift-drag's corner ({right:.0f}, {bottom:.0f}) is not on the empty canvas")
        page.mouse.move(right, bottom)
        page.keyboard.down("Shift")
        page.mouse.down()
        page.mouse.move(left, top, steps=20)
        page.mouse.up()
        page.keyboard.up("Shift")
        self.state["shift_dragged"] = time.monotonic()
        return NotYet("the Shift-drag is done; the selection is read next")

    def check_define_lists(self, page, args):
        """Define scenario at *step*, its list *part* holding the nodes *ids*
        (or those of *roles*), and the list *none*, when named, empty."""
        at = self.check_define_at(page, args)
        if not at:
            return at
        want = sorted(args.get("ids") or [self.ids[role] for role in args.get("roles", [])])
        listed = sorted(page.evaluate(DEFINE_LIST_JS, {"root": DEFINE, "part": args["part"]}))
        if listed != want:
            return NotYet(f"Define scenario's {args['part']} lists {listed}, not {want}")
        if args.get("none") and page.evaluate(DEFINE_LIST_JS, {"root": DEFINE, "part": args["none"]}):
            return NotYet(f"Define scenario's {args['none']} is not empty")
        return at

    def check_color_set(self, page, args):
        """STAND-IN: the scenario's color, which only the system's color
        picker sets (the driver opens none), filled in as the walkthrough's
        _name_and_set fills it."""
        field = page.locator(SCENARIO_COLOR)
        if field.input_value().lower() != args["color"].lower():
            field.fill(args["color"])
        got = field.input_value().lower()
        return got == args["color"].lower() or NotYet(f"the color reads {got}")

    def check_copy_named(self, page, args):
        """STAND-IN, in a cut as the walkthrough's: the copy named and its
        color set as _name_and_set does, then Save; once Define scenario has
        closed, the copies kept by role (copy_0 for the chain's first node,
        tower_copy for its buildings for the GPU), the two scenarios' ids
        (first, second) and the copy's connections from the open ground and
        the buildings (ground_edge, buildings_edge)."""
        if page.evaluate(SHOWN_JS, DEFINE):
            if not self.state.get("copy_saved"):
                page.locator(SCENARIO_NAME).fill(args["name"])
                page.locator(SCENARIO_COLOR).fill(args["color"])
                page.locator(DEFINE_SAVE).click()
                self.state["copy_saved"] = True
            return NotYet("Define scenario's panel still shows")
        chain = self.state["chain"]
        copies = page.evaluate(COPIES_JS)
        if sorted(copies) != sorted(chain):
            return NotYet(f"the copies name {sorted(copies)} as their originals, not the chain")
        headers = page.evaluate(SCENARIO_HEADERS_JS)
        if args["name"] not in headers or args["first"] not in headers:
            return NotYet(f"the canvas frames the scenarios {sorted(headers)}")
        tower = copies[crown().nid("base-tower")]
        edges = {e["source"]: e["id"] for e in page.evaluate(base.EDGES_JS) if e["target"] == tower}
        if self.ids["ground"] not in edges or self.ids["buildings"] not in edges:
            return NotYet(f"the copy's connections come from {sorted(edges)}")
        self.ids.update({role: copies[original] for role, original in zip(self.copy_roles(), chain)})
        self.ids.update(tower_copy=tower, first=headers[args["first"]], second=headers[args["name"]],
                        ground_edge=edges[self.ids["ground"]], buildings_edge=edges[self.ids["buildings"]])
        return copies

    def check_edge_selected(self, page, args):
        sel = f'.react-flow__edge.selected[data-testid="rf__edge-{self.ids[args["role"]]}"]'
        return page.locator(sel).count() == 1 or NotYet(f"the connection {self.ids[args['role']]} is not selected")

    def check_edge_deleted(self, page, args):
        """STAND-IN: Delete pressed (Playwright's key: the driver presses
        none) with the connection *role* selected; true once it is gone."""
        edge_id = self.ids[args["role"]]
        if not any(e["id"] == edge_id for e in page.evaluate(base.EDGES_JS)):
            return True
        if not self.state.get(f"pressed {edge_id}"):
            page.keyboard.press("Delete")
            self.state[f"pressed {edge_id}"] = True
        return NotYet(f"the connection {edge_id} is still there")

    def check_editor_dropped(self, page, args):
        """The one Map Editor node, still where it landed; its id kept as
        editor's."""
        nodes = (page.evaluate(base.NODES_JS, EDIT_FEATURES_TYPE) or {}).get("nodes") or []
        if len(nodes) != 1 or not nodes[0]["box"]:
            return NotYet(f"Map Editor nodes: {nodes}")
        self.ids["editor"] = nodes[0]["id"]
        return self.steady(page, "editor", base.node("editor"), held=0.3)

    def check_wire_made(self, page, args):
        """A connection from the node *source* to *target*'s *handle*."""
        source, target = self.ids[args["source"]], self.ids[args["target"]]
        made = [e for e in page.evaluate(base.EDGES_JS) if e["source"] == source and e["target"] == target
                and (e["targetHandle"] or "in") == args["handle"]]
        return made[0] if len(made) == 1 else NotYet(f"connections from {source} to {target}'s {args['handle']}: {made}")

    def check_node_selected(self, page, args):
        sel = f'.react-flow__node.selected[data-id="{self.ids[args["role"]]}"]'
        if page.locator(sel).count() != 1:
            return NotYet(f"node {self.ids[args['role']]} is not selected")
        if page.locator(f'{sel} input[aria-label="Node title"]').count():
            raise TakeFailed("the click on the Map Editor's header opened its title for editing")
        return True

    def check_node_gone(self, page, args):
        node_id = self.ids[args["role"]]
        return not page.evaluate("(id) => window.__curio_reactFlow.getNodes().some((n) => n.id === id)",
                                 node_id) or NotYet(f"node {node_id} is still on the canvas")


# --- run 11: home, SCOUT and scenario stills (1920x1200 CSS) ---------------------------

EX09 = "Heterogeneous data + linked views"
EX09_MAP = "6c4aa6a8-45eb-480e-bb3d-3fd54d13325b"
#: Example 09's results, right of its Weather nodes: the share over 65, the
#: map, the boxplot and the scatter.
EX09_RESULTS = ("35bd75ce-005e-40e1-9172-7caef9ccf046", EX09_MAP, "3334485c-50ad-4adf-9574-45f8a9704860",
                "bcded943-0536-4d5b-adeb-e51dfc28afba")
EX17 = "Autark GeoDataFrame maps"
EX17_FILE = "17-autark-geodataframe-maps.json"
EX17_LOADER, EX17_TRANSFORM = "b4bf489f-0c68-5c14-9461-ba8bfa2bb5c0", "7651188c-d864-5de0-acde-54376c0be3a0"
EX17_MAP, EX17_CHART = "82f3f32b-33f8-5ead-abdf-d3fc43edd0cc", "b5bf05fa-42ff-577f-9b2e-ca62a0e625cc"
EX17_ZIPS_MAP = "eb39411d-d742-52c8-93aa-1424997ead25"
#: The 1x tour's cut of example 17 for home/catalogs: four nodes where it put
#: them, under its name, and the agents it attached.
CATALOGS_FLOW = "Downtown Chicago ZIPs"
CATALOGS_AT = {EX17_LOADER: (0, 260), EX17_TRANSFORM: (640, 260), EX17_MAP: (1280, 0), EX17_CHART: (1280, 520)}
CATALOGS_AGENTS = (("agent.curio.dataset-finder@1", "node", EX17_LOADER),
                   ("agent.curio.node-builder@1", "node", EX17_TRANSFORM),
                   ("agent.curio.researcher@1", "node", EX17_MAP),
                   ("agent.curio.node-builder@1", "connection", None),
                   ("agent.curio.dataflow-builder@1", "canvas", None),
                   ("agent.curio.researcher@1", "canvas", None))
EX06 = "Back Bay road sunlight when buildings change"
EX06_SCENARIOS = {"s-baseline": ("whatif-baseline-compute", "whatif-baseline-map", "whatif-baseline-roads"),
                  "s-twice": ("whatif-modified-compute", "whatif-modified-map", "whatif-modified-roads"),
                  "s-towers": ("whatif-towers-edit", "whatif-towers-buildings", "whatif-towers-compute",
                               "whatif-towers-map", "whatif-towers-roads")}
EX06_MAPS = ("whatif-baseline-map", "whatif-modified-map", "whatif-towers-map", "whatif-difference-map")
#: The box the stills frame their nodes in, as the 1x tour framed them.
STILL_BOX = (230, 140, 1870, 1160)
#: The Scenario Catalog drawer's scrim, over the canvas beside it: where a
#: pointer rests off the drawer's cards (ScenarioCatalogDrawer.tsx names it
#: so, not Dismiss as HeaderDrawer names its own).
SCENARIO_SCRIM = f'{OPEN_SCENARIO_DRAWER} > button[aria-label="Close scenario catalog"]'
#: The 1x tour's dataflows for the drawer's Browse all, as
#: test_scenario_catalog_drawer_e2e.py seeds them.
ELM_GROVE = {"Elm Grove heat": [("Cool roofs", "#3567c7"), ("Street trees", "#2f8f4a")],
             "Elm Grove flood": [("Levee", "#e86a3c")]}
#: The selection tag's reader, as the 1x tour wrote it.
PICKED_CODE = ('picked = \nzips = input_0[input_0["zip"].isin(picked)]\nprint("Picked:", ", ".join(zips["zip"]))\n'
               "return zips\n")
#: The reader, found in a still's box by its tag's state, the same in both
#: takes (its id is not).
READER = '.react-flow__node:has([data-selection-state="zips"])'
FUNCTION_CHOICE = "model.scout.deep-umbra@1|deep_umbra|season_factor"
FROM_FUNCTION = "[data-node-from-function]"
SEASON = f'{FROM_FUNCTION} [data-function-parameter="season"]'
PACKAGE_NAME = f"{FROM_FUNCTION} #node-from-function-new-package-name"


def elm_grove_spec(name: str, scenarios: list) -> dict:
    """test_scenario_catalog_drawer_e2e._spec: a chain of code nodes, a step
    a scenario, each scenario holding its step, in one set named after the
    dataflow."""
    steps = [f"step{i}" for i in range(len(scenarios))]
    chain = ["load", *steps]
    node = {"type": "curio.builtin/python-computation", "y": 0, "content": "return 1", "in": "DEFAULT",
            "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}}
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [{**node, "id": node_id, "x": 400 * i} for i, node_id in enumerate(chain)],
        "edges": [{"id": f"e-{a}-{b}", "source": a, "target": b, "sourceHandle": "out", "targetHandle": "in"}
                  for a, b in zip(chain, chain[1:])],
        "scenarioSets": [{"id": "set", "name": name}],
        "scenarios": [{"id": f"s{i}", "name": scenario, "color": color, "nodes": [steps[i]], "set": "set"}
                      for i, (scenario, color) in enumerate(scenarios)],
    }}


class Stills(Common):
    """Run 11's scenes: stills at 1920x1200 CSS, their content made in setup
    off camera, as the 1x tour made it; their steps the clicks a still needs
    and a pointer resting where it shows no hover."""

    css = base.STILL_CSS
    video = False
    take_seconds = 600.0

    def example(self, page, ctx, name: str, nodes) -> str:
        """A fresh account's copy of the example *name*, opened; its id."""
        safe_username(ctx)
        sign_in(page, ctx)
        project = project_id(ctx, name)
        self.state["api"] = (ctx.backend, ctx.token, project)
        open_dataflow(page, ctx, project, nodes)
        return project

    def run_and_draw(self, page, maps, *, timeout_ms: int = 600000) -> None:
        """Run All, off camera, and each Autark map of *maps* drawn."""
        from ..test_map_edits_e2e import _wait_for_map_drawn
        from ..utils import require_webgpu

        require_webgpu(page)
        base.run_all(page, (), timeout_ms=timeout_ms)
        for map_id in maps:
            _wait_for_map_drawn(page, map_id, "the Run All")

    def rest(self, d, tgt=None, at=(0.5, 0.5)) -> None:
        """The pointer where it shows no hover: the page's bare spot (on a
        canvas its empty pane), or *tgt*."""
        d.move(tgt or base.BARE, at=at, name="the pointer where it shows no hover", hold=HOLD_RESULT)


class Heat(Stills):
    """Example 09 run, its results framed: the share over 65, the map, the
    boxplot and the scatter, right of its Weather nodes (home/weather).

    Setup: a fresh account's copy of example 09, opened, Run All, its map
    drawn, the four result nodes framed in the 1x tour's box.

    Steps: the pointer on the bare canvas; still home/weather (each result
    node boxed).

    Open questions: the 1x tour moved the scatter beside the map first; the
    plan says "on its Weather nodes", which may mean the whole dataflow.
    """

    name = "heat"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        self.example(page, ctx, EX09, EX09_RESULTS)
        self.run_and_draw(page, (EX09_MAP,))
        frame(page, EX09_RESULTS, STILL_BOX)
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.rest(d)
        d.still("home/weather", {f"node{k}": node_box(n) for k, n in enumerate(EX09_RESULTS, start=1)},
                name="still of example 09's results")


class CatalogsStill(Stills):
    """Example 17 cut to four nodes (the loader, the ZIP codes' sizes, their
    map and chart), the agents attached as the 1x tour attached them: on
    three nodes, the connection into the chart and the canvas (home/catalogs).

    Setup: a fresh account with its four agents; the cut made a dataflow of
    its own (the testing stub-project route), the agents attached over the
    API, opened, Run All, the map drawn, the four nodes framed.

    Steps: the pointer on the bare canvas; still home/catalogs (each node
    boxed).

    Open questions: the 1x tour's chart spec was its own (area by ZIP code);
    this cut keeps example 17's.
    """

    name = "catalogs"

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts
        from ..walkthroughs.steps import load_example_spec

        safe_username(ctx)
        base.account(page, ctx)
        spec = load_example_spec(EX17_FILE)
        flow = spec["dataflow"]
        flow["name"] = CATALOGS_FLOW
        flow["nodes"] = [{**n, "x": CATALOGS_AT[n["id"]][0], "y": CATALOGS_AT[n["id"]][1]}
                         for n in flow["nodes"] if n["id"] in CATALOGS_AT]
        flow["edges"] = [e for e in flow["edges"] if e["source"] in CATALOGS_AT and e["target"] in CATALOGS_AT]
        made = api_json(f"{ctx.backend}/api/testing/stub-project", ctx.token, method="POST",
                        payload={"username": ctx.username, "name": CATALOGS_FLOW, "spec": spec})
        project = made["id"]
        wires = [e["id"] for e in flow["edges"] if e["source"] == EX17_TRANSFORM and e["target"] == EX17_CHART]
        assert wires, "example 17 has no connection from its transform to its chart"
        for coord, kind, node_id in CATALOGS_AGENTS:
            target = {"kind": kind, **({"targetId": node_id or wires[0]} if kind != "canvas" else {})}
            api_json(f"{ctx.backend}/api/agents/projects/{project}/attachments", ctx.token, method="POST",
                     payload={"coord": coord, "target": target})
        self.state["api"] = (ctx.backend, ctx.token, project)
        open_dataflow(page, ctx, project, list(CATALOGS_AT))
        self.run_and_draw(page, (EX17_MAP,), timeout_ms=300000)
        frame(page, list(CATALOGS_AT), (230, 190, 1870, 1110))
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.rest(d)
        d.still("home/catalogs", {f"node{k}": node_box(n) for k, n in enumerate(CATALOGS_AT, start=1)},
                name="still of the cut, its agents attached")


class ScenariosStills(Stills):
    """Example 06 with its scenario set: its three scenarios' frames
    (scenarios/shadow-study), the map of the sunlight change
    (scenarios/sunlight-change), Baseline collapsed into its box
    (scenarios/collapsed) and the Scenario Catalog drawer's In project tab
    on Twice as tall's card (scenarios/in-project).

    Setup: a fresh account's copy of example 06, opened, Run All, its four
    maps drawn, every node framed.

    Steps: the pointer on the bare canvas; still shadow-study (the three
    frames boxed); a fit onto the change map; still sunlight-change; a fit
    onto Baseline's nodes; Baseline's Collapse; still collapsed (its box);
    the Scenario Catalog button; the In project tab when it is not the one
    shown; the pointer on the drawer's scrim; still in-project (Twice as
    tall's card).

    Open questions: the collapsed box at the fit's zoom may be small for
    its 1260x960 crop; framing every node of example 06 in the 1x tour's
    box may draw its frames small for shadow-study.
    """

    name = "scenarios"
    take_seconds = 900.0

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        nodes = [n for members in EX06_SCENARIOS.values() for n in members]
        self.example(page, ctx, EX06, EX06_MAPS)
        self.run_and_draw(page, EX06_MAPS, timeout_ms=900000)
        frame(page, page.evaluate(NODE_IDS_JS) or nodes, STILL_BOX)
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.rest(d)
        d.still("scenarios/shadow-study", {s: f'[data-scenario-frame="{s}"]' for s in EX06_SCENARIOS},
                name="still of the three scenarios' frames")
        d.fit({"nodes": ["whatif-difference-map"], "maxZoom": 1.0, "padding": 0.1}, name="frame the change map")
        self.rest(d)
        d.still("scenarios/sunlight-change", {"node": node_box("whatif-difference-map")},
                name="still of the sunlight change map")
        d.fit({"nodes": list(EX06_SCENARIOS["s-baseline"]), "maxZoom": 1.0, "padding": 0.3},
              name="frame Baseline's nodes")
        d.click(T('[data-testid="scenario-collapse-s-baseline"]', "Baseline's Collapse"), name="collapse Baseline",
                wait=("shown", {"sel": '[data-testid="scenario-box-s-baseline"]', "held": 0.3}), hold=HOLD_RESULT)
        self.rest(d)
        d.still("scenarios/collapsed", {"box": '[data-testid="scenario-box-s-baseline"]'},
                name="still of Baseline collapsed")
        d.click(T(base.CATALOGS.format("Scenario Catalog"), "Scenario Catalog"), name="open the Scenario Catalog",
                wait=("scenario_drawer_open", {"cards": 3}), hold=HOLD_OPENED)
        tab = f'{OPEN_SCENARIO_DRAWER} button:has-text("In project")'
        if d.page.locator(tab).count() and d.page.locator(tab).first.get_attribute("aria-pressed") != "true":
            d.click(T(tab, "In project"), name="the In project tab", wait=("scenario_drawer_open", {"cards": 3}),
                    hold=HOLD_RESULT)
        self.rest(d, T(SCENARIO_SCRIM, "beside the drawer"), at=(0.05, 0.9))
        d.still("scenarios/in-project", {"card": f'{OPEN_SCENARIO_DRAWER} [data-testid="scenario-card-s-twice"]'},
                name="still of Twice as tall's card")


class ScenarioCatalogStills(Stills):
    """The Scenario Catalog page with example 06's Baseline selected
    (scenario-catalog/browse), then its details (scenario-catalog/details).

    Setup: a fresh account (its examples seeded, example 06's scenarios
    among them); the Scenario Catalog page (/catalog/scenarios), Baseline's
    card listed.

    Steps: Baseline's card clicked; the pointer on the page's bare spot;
    still browse (the card boxed); its View details; the pointer on the
    bare spot; still details (the dialog).

    Open questions: a selected card shows only by its CSS module's class,
    so the click's wait reads the card shown, not selected; the page's
    other cards are the account's examples', in the page's order.
    """

    name = "scenariocatalog"

    def setup(self, page, ctx) -> None:
        safe_username(ctx)
        sign_in(page, ctx)
        project = project_id(ctx, EX06)
        self.ids["ex06"] = project
        page.goto(f"{ctx.frontend}/catalog/scenarios", wait_until="load")
        page.locator(f'article[data-scenario-key="{project}/s-baseline"]').wait_for(state="visible", timeout=60000)

    def record(self, d) -> None:
        card = 'article[data-scenario-key="%%ex06%%/s-baseline"]'
        d.click(T(card, "Baseline's card"), name="select Baseline", wait=("visible", {"sel": card, "held": 0.3}),
                hold=HOLD_RESULT)
        self.rest(d)
        # A still's boxes are not filled in by role, and each take's copy of
        # example 06 has an id of its own: only example 06 has an s-baseline.
        d.still("scenario-catalog/browse", {"card": 'article[data-scenario-key$="/s-baseline"]'},
                name="still of the catalog, Baseline selected")
        d.click(T(f'{card} button:text-is("View details")', "View details"), name="View details",
                wait=("visible", {"sel": base.MODAL, "held": 0.3}), hold=HOLD_OPENED)
        self.rest(d)
        d.still("scenario-catalog/details", {"dialog": base.MODAL}, name="still of Baseline's details")


class ScenarioDrawerStill(Stills):
    """The Scenario Catalog drawer's Browse all tab, searched for Elm Grove:
    two scenarios under Elm Grove heat and one under Elm Grove flood
    (scenario-catalog/drawer).

    Setup: a fresh account; the two Elm Grove dataflows made as
    test_scenario_catalog_drawer_e2e.py makes them; Elm Grove heat opened.

    Steps: the Scenario Catalog button; Browse all; the search field
    clicked and Elm Grove typed (three cards); Levee's card wheeled into
    view when it is not whole; the pointer on the drawer's scrim; still
    drawer (the drawer's panel).

    Open questions: the e2e test also sorts by name, a native select the
    driver cannot open; grouped by dataflow, the cards need no sort.
    """

    name = "scenariodrawer"

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts

        safe_username(ctx)
        sign_in(page, ctx)
        made = {name: api_json(f"{ctx.backend}/api/projects", ctx.token, method="POST",
                               payload={"name": name, "spec": elm_grove_spec(name, scenarios), "outputs": []})["id"]
                for name, scenarios in ELM_GROVE.items()}
        self.ids.update(heat=made["Elm Grove heat"], flood=made["Elm Grove flood"])
        open_dataflow(page, ctx, made["Elm Grove heat"], ["load"])
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(base.CATALOGS.format("Scenario Catalog"), "Scenario Catalog"), name="open the Scenario Catalog",
                wait=("scenario_drawer_open", {"cards": 1}), hold=HOLD_OPENED)
        d.click(T(f'{OPEN_SCENARIO_DRAWER} button:text-is("Browse all")', "Browse all"), name="Browse all",
                wait=("visible", {"sel": f'{OPEN_SCENARIO_DRAWER} button[aria-pressed="true"]:text-is("Browse all")'}),
                hold=HOLD_RESULT)
        d.click(T(f'{OPEN_SCENARIO_DRAWER} input[placeholder^="Search scenarios"]', "Search scenarios"),
                name="click into the search", hold=REST)
        d.type("Elm Grove", name="type Elm Grove", wait=("cards_listed", {"count": 3}))
        levee = f'{OPEN_SCENARIO_DRAWER} article[data-scenario-key="%%flood%%/s0"]'
        seen = d.page.evaluate(IN_BODY_JS, {"sel": base.fill(levee, self.ids)})
        self.notes["levee"] = seen
        if seen and not seen["whole"]:
            # Aimed at its foot: a reveal of a point already in view scrolls
            # no farther and fails.
            d.reveal(T(levee, "Levee's card"), at=(0.5, 0.92), name="down to Levee's card")
        self.rest(d, T(SCENARIO_SCRIM, "beside the drawer"), at=(0.05, 0.9))
        d.still("scenario-catalog/drawer", {"drawer": f"{OPEN_SCENARIO_DRAWER} aside"},
                name="still of Browse all, searched for Elm Grove")

    def check_cards_listed(self, page, args):
        """The drawer lists *count* cards, the same on reads a poll apart."""
        count = page.locator(f"{OPEN_SCENARIO_DRAWER} article[data-scenario-key]").count()
        if count != args["count"]:
            return NotYet(f"the drawer lists {count} cards, not {args['count']}")
        return self.steady(page, "cards", f"{OPEN_SCENARIO_DRAWER} aside", held=0.3)


class SelectionTag(Stills):
    """A Python node reading example 17's ZIP codes, a selection tag on its
    map by ZIP code in its code, one ZIP code picked on the map and the node
    run (widgets/selection-tag).

    Setup, as the 1x tour made it (its own helpers): a fresh account's copy
    of example 17, run; a Python node dropped above the map, wired from the
    loader, holding the picking code; Add selection on its Widgets tab
    (view, id column and tag name), the tag dragged to its code's first
    line; the map and the node framed; a ZIP code double-clicked on the map;
    the node run.

    Steps: the pointer on the bare canvas; still widgets/selection-tag (the
    map and the reader boxed, the reader by its tag's state).

    Open questions: Autark 5's picking (isClick) may take the double-click
    otherwise; the 1x tour's helpers come from test_feature_tour_video.py
    and test_selection_tags_e2e.py; the 1x tour placed the node at 1280x752
    and this setup places it at 1920x1200, by the same numbers.
    """

    name = "selectiontag"
    take_seconds = 720.0

    def setup(self, page, ctx) -> None:
        from ..test_feature_tour_video import _fit_nodes, _frame_nodes, _maps_ignore_the_pointer, _node_positions
        from ..test_selection_tags_e2e import _drag_selection_tag_to_line_end, _open_tab, _panel
        from ..utils import (connect_nodes, dismiss_toasts, drag_builtin_to_canvas, frame_node, mark_point,
                             node_locator, run_node_and_wait, set_node_code)

        self.example(page, ctx, EX17, (EX17_LOADER, EX17_ZIPS_MAP))
        self.run_and_draw(page, (EX17_ZIPS_MAP,), timeout_ms=300000)
        at = _node_positions(page)[EX17_ZIPS_MAP]
        page.evaluate("([x, y]) => window.__curio_reactFlow.setViewport({ x: 300 - x, y: 650 - y, zoom: 1 })",
                      [at[0], at[1]])
        page.wait_for_timeout(800)
        reader = drag_builtin_to_canvas(page, "#tile-python-computation", at=(300 + 645, 650 - 415))
        _fit_nodes(page, [EX17_LOADER, reader])
        dismiss_toasts(page)
        with _maps_ignore_the_pointer(page):
            connect_nodes(page, EX17_LOADER, reader)
        frame_node(page, reader, zoom=1.0)
        set_node_code(page, reader, PICKED_CODE)
        _open_tab(page, reader, "widgets")
        panel = _panel(page, reader)
        panel.get_by_role("button", name="Add selection", exact=True).click()
        panel.get_by_label("Selection view").select_option(EX17_ZIPS_MAP)
        column = panel.get_by_label("Selection id column")
        column.wait_for(state="visible", timeout=15000)
        column.select_option("zip")
        panel.get_by_label("Selection tag name").fill("zips")
        panel.get_by_role("button", name="Add selection tag").click()
        panel.locator('[data-selection-row="zips"]').wait_for(state="visible", timeout=10000)
        _open_tab(page, reader, "code")
        node_locator(page, reader).locator('[data-widget-strip] [data-strip-category="selections"]').dispatch_event(
            "click")
        _drag_selection_tag_to_line_end(page, reader, "zips")
        page.wait_for_function(
            "(id) => { const el = document.querySelector(`.react-flow__node[data-id=\"${id}\"] .monaco-editor`);"
            " const eds = (window.monaco && window.monaco.editor.getEditors()) || [];"
            " const ed = eds.find((e) => el && el.contains(e.getDomNode()));"
            " return !!ed && ed.getValue().includes('[!! selection zips !!]'); }",
            arg=reader, timeout=10000)
        _frame_nodes(page, [EX17_ZIPS_MAP, reader], STILL_BOX, max_zoom=1.0)
        point = mark_point(page, f"#autk-grammar-map-{EX17_ZIPS_MAP}", at=(0.3, 0.7))
        assert point, "the map drew nothing to pick"
        page.mouse.dblclick(point["x"], point["y"])
        page.wait_for_function(
            "(id) => { const el = document.querySelector(`.react-flow__node[data-id=\"${id}\"] "
            "[data-selection-state=\"zips\"]`); return !!el && /^[0-9,]+ selected$/.test(el.textContent); }",
            arg=reader, timeout=15000)
        run_node_and_wait(page, reader, node_type=base.PYTHON_TYPE)
        self.ids["reader"] = reader
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.rest(d)
        d.still("widgets/selection-tag", {"map": node_box(EX17_ZIPS_MAP), "reader": READER},
                name="still of the selection tag, a ZIP code picked")


class NodeFromFunction(Stills):
    """The Node Catalog drawer's New node from a Python function, for SCOUT
    Shadow's season_factor, its season given by a text widget starting at
    winter, into a new package (authoring-nodes/node-from-function).

    Setup: a fresh account's empty dataflow named Shadow functions, opened.

    Steps: the Node Catalog button; New node from a Python function;
    STAND-IN select: the function (a native select); STAND-IN select: the
    season given by a widget; Edit widget; STAND-IN clear: the Widget
    default, when it holds anything (a new widget's is empty); the field
    clicked and winter typed; Save widget (its row says Text, starting at
    winter); STAND-IN clear: the new package's name, which picking the
    function set to Season factor package; the field clicked and Shadow
    functions typed; when the dialog's body has scrolled, the wheel back up
    to the Function list; the pointer on the page's bare spot; still
    node-from-function (the dialog).

    Open questions: the driver opens no native select and selects no text
    to type over, so the two choices and the two clears are stand-ins;
    whether the dialog's body scrolls at 1920x1200 (the 1x tour sized its
    still to show it whole).
    """

    name = "nodefromfunction"

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts

        safe_username(ctx)
        sign_in(page, ctx)
        made = api_json(f"{ctx.backend}/api/testing/stub-project", ctx.token, method="POST",
                        payload={"username": ctx.username, "name": "Shadow functions"})
        open_dataflow(page, ctx, made["id"], [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        new = 'button:text-is("New node from a Python function")'
        d.click(T(base.CATALOGS.format("Node Catalog"), "Node Catalog"), name="open the Node Catalog",
                wait=("visible", {"sel": new, "held": 0.3}), hold=HOLD_OPENED)
        d.click(T(new, "New node from a Python function"), name="New node from a Python function",
                wait=("visible", {"sel": FROM_FUNCTION, "held": 0.3}), hold=HOLD_OPENED)
        d.wait("pick_function", name="STAND-IN select: SCOUT Shadow's season_factor", limit=60)
        d.wait("season_by_widget", name="STAND-IN select: the season given by a widget", limit=30)
        d.click(T(f'{SEASON} button:text-is("Edit widget")', "Edit widget"), name="Edit widget",
                wait=("visible", {"sel": f"{SEASON} [data-widget-form]", "held": 0.3}), hold=HOLD_RESULT)
        widget_default = f'{SEASON} [data-widget-form] [aria-label="Widget default"]'
        d.wait("cleared", name="STAND-IN clear: the widget's default, if it holds any", args={"sel": widget_default})
        d.click(T(widget_default, "Widget default"), name="click into Widget default", hold=REST)
        d.type("winter", name="type winter")
        d.click(T(f'{SEASON} [data-widget-form] button:text-is("Save widget")', "Save widget"), name="Save widget",
                wait=("visible", {"sel": SEASON, "says": "Text, starting at winter"}), hold=HOLD_RESULT)
        # Picking the function named the new package after it ("Season factor
        # package", NodeFromFunctionModal's pick).
        d.wait("cleared", name="STAND-IN clear: the new package's name", args={"sel": PACKAGE_NAME})
        d.click(T(PACKAGE_NAME, "New package name"), name="click into the new package's name", hold=REST)
        d.type("Shadow functions", name="type Shadow functions",
               wait=("typed", {"sel": PACKAGE_NAME, "text": "Shadow functions", "held": 0.2}))
        scrolled = d.page.locator(f"{FROM_FUNCTION} [data-node-from-function-body]").evaluate("(el) => el.scrollTop")
        self.notes["body_scrolled"] = scrolled
        if scrolled:
            d.reveal(T(f"{FROM_FUNCTION} #node-from-function-choice", "the Function list"), at=(0.5, 0.1),
                     name="back up to the Function list")
        self.rest(d)
        d.still("authoring-nodes/node-from-function", {"dialog": FROM_FUNCTION}, name="still of the dialog")

    def check_pick_function(self, page, args):
        """STAND-IN: season_factor picked in the dialog's native select, and
        its season's row shown."""
        choice = page.locator(f"{FROM_FUNCTION} #node-from-function-choice")
        if choice.locator(f'option[value="{FUNCTION_CHOICE}"]').count() == 0:
            return NotYet("the function list holds no season_factor yet")
        if choice.input_value() != FUNCTION_CHOICE:
            choice.select_option(FUNCTION_CHOICE)
        return self.check_visible(page, {"sel": SEASON})

    def check_season_by_widget(self, page, args):
        """STAND-IN: the season given by a widget, in its row's native
        select; its Edit widget shown."""
        use = page.locator(SEASON).get_by_label("What season is given")
        if use.input_value() != "widget":
            use.select_option("widget")
        return self.check_visible(page, {"sel": f'{SEASON} button:text-is("Edit widget")'})



SCENES.update({scene.name: scene for scene in (ProvenanceGraphNavigation, ProvenanceRevert, ProvenanceStills,
                                               CrownHeightsFirstVersion, CrownHeightsScenarios, CrownHeightsMapEditor,
                                               CrownHeightsPlotAndMap, CrownHeightsDashboard,
                                               Heat, CatalogsStill, ScenariosStills, ScenarioCatalogStills,
                                               ScenarioDrawerStill, SelectionTag, NodeFromFunction)})

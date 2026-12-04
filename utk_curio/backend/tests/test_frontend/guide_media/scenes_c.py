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


SCENES.update({scene.name: scene for scene in (ProvenanceGraphNavigation, ProvenanceRevert, ProvenanceStills)})

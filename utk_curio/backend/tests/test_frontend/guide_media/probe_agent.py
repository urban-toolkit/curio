"""Probe: the Dataflow Builder's cursor carrying each node of its plan.

The walkthrough crown-heights-build-first-version run as it is, in headed
kiosk Chrome with no reduced motion (the video runner emulates it, under
which an agent's drag waits at its drop point instead of moving), as the
video runner runs it: its opening dataflow made through the API, a silent
narrator at full beats. The plan its scripted reply holds is kept as the
walkthrough scripts it. At its ("clip", "start") mark, off camera, the toasts
are closed and the canvas is framed through React Flow's own viewport so the
plan's whole drop area (its nodes laid out as the backend lays a plan out,
``plans._plan_positions``, each at the default node size) is in sight left
of the chat panel, below the top bar and above the version strip; then the
recording starts. Its first ("cut", "start"), Solve's wait once the plan has
landed, ends it and the walkthrough, which this probe needs no further.

A script the page runs before its own logs, on every frame the page draws
while an agent's drag is on it (``[data-agent-drag]``, AgentDrags.tsx), the
drag's place on the page and on the dataflow (its element's left and top on
the pan-and-zoom plane), the view it is drawn in (the canvas's top-left and
React Flow's translate and zoom), where it started (rail, tile, card, node or
drop), its ghost's kind and box, its cursor's box (its arrow's and name's:
the cursor's own element is 0 by 0) and the cursor's tint as sRGB; and, as
each drag appears, goes and settles, the canvas's nodes on the dataflow and
on the page, and what covers the canvas (the dock, the top bar, the chat).

Each drag of the recording is read frame by frame, from its first paint (the
first frame that shows its cursor, which the screen shows after the page logs
the drag) to its last logged frame, at each of its places of the 0.15 s
before: the frame must hold new pixels of the cursor's tint in its cursor's
box, and its ghost must show (its box, outside the cursor's, changed from the
frame before the drag). Each drag that adds a node must paint its cursor
within FIRST_PAINT_S_MAX of its logged start, start on the rail, a tile or a
card, carry a ghost, show its cursor and ghost in its frames from its first
paint but at most one, and end within END_DISTANCE_MAX CSS pixels of the
top-left of a node that was not on the canvas before it, measured on the
dataflow at the view's zoom; there must be as many such drags as nodes the
plan added, and each drop point must have been in sight. A drag is Curio's
own animation, not a glide of the recorder's pointer: its pace from its first
paint, with where its longest still falls, is a number to review, no line.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np

from . import frames as fr
from .chrome import SCALE
from .probing import Probe, common_lines, common_numbers, execute, frame_at

NAME = "agent"
USERNAME = "guideprobe_agent"
SLUG = "crown-heights-build-first-version"
#: The drags that add a node, and where such a drag may start.
ADD = "add"
STARTS = ("rail", "tile", "card")
#: A frame shows the cursor where at least this many pixels of its box are
#: of its tint (within TINT_TOLERANCE in each channel) and were not in the
#: frame before the drag.
TINT_PIXELS_MIN, TINT_TOLERANCE = 200, 16
#: Around the cursor's box, in screen pixels.
BOX_MARGIN = 6
#: A frame shows the ghost where at least GHOST_SHARE of its box, outside the
#: cursor's, differs from the frame before the drag by more than GHOST_LEVEL
#: in a channel (an outline's fill is its tint at 8%, a copy the tile at 85%).
#: A ghost with less than GHOST_AREA_MIN screen pixels outside the cursor's
#: box is not read in that frame.
GHOST_LEVEL, GHOST_SHARE, GHOST_AREA_MIN = 6, 0.4, 400
#: Where a drag's frames are read: from its first paint, the first frame from
#: FIRST_PAINT_FROM_S before its logged start on that shows its cursor (the
#: page logs a drag as it puts it on the page, and the screen shows it later),
#: which must come within FIRST_PAINT_S_MAX of that start, to READ_TO_S before
#: its last logged frame; each frame at the drag's places of SHOWN_WITHIN_S
#: before it (the page draws a frame before the screen shows it) to just after.
FIRST_PAINT_FROM_S, FIRST_PAINT_S_MAX, READ_TO_S, SHOWN_WITHIN_S = 0.05, 0.25, 0.02, 0.15
#: The fewest frames read in a drag, for its cursor and for its ghost, the
#: most it may miss, and how far from a new node's top-left it may end, in
#: CSS pixels at the view's zoom.
FRAMES_READ_MIN, MISSES_MAX, END_DISTANCE_MAX = 6, 1, 4.0
#: The chat panel's width (AgentChatPanel.module.css's .panel, at most 92% of
#: the window), the version strip the cutter drops, and the room kept around
#: the drop area when it is framed, in CSS pixels; the farthest out and in
#: the framing zooms.
CHAT_PANEL_CSS, STRIP_CSS, FRAME_PAD_CSS = 560, 32, 24
MIN_ZOOM, MAX_ZOOM = 0.05, 1.0
#: The plan's drop area on the dataflow when the plan cannot be laid out
#: here: where round 1's drags dropped, with a node's size past the last.
PLAN_AREA_FALLBACK = (0.0, 0.0, 2540.0, 2150.0)

#: Run in every page before its own script: the agents' drags as the page
#: draws them, in ``window.__guideAgentDrags``. Times are the page's clock in
#: ms since the epoch; boxes are CSS pixels of the viewport; ``flow`` is a
#: point of the dataflow; ``view`` is [canvas left, canvas top, translate x,
#: translate y, zoom], so a point of the dataflow is at canvas + translate +
#: point * zoom on the page.
AGENT_LOG_JS = r"""(() => {
    if (window.top !== window) return;
    const log = [];
    window.__guideAgentDrags = log;
    const ids = new WeakMap();
    let next = 0;
    let shown = false;
    const colors = new Map();
    const rgb = (css) => {
        if (!colors.has(css)) {
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 1;
            const g = canvas.getContext('2d');
            g.fillStyle = '#000';
            g.fillStyle = css;
            g.fillRect(0, 0, 1, 1);
            const d = g.getImageData(0, 0, 1, 1).data;
            colors.set(css, [d[0], d[1], d[2]]);
        }
        return colors.get(css);
    };
    const box = (el) => {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return [r.x, r.y, r.width, r.height];
    };
    // A cursor's own element is 0 by 0 (ScenarioLayers.module.css), its
    // arrow and name placed absolutely from it: the box of all its parts.
    const drawn = (el) => {
        if (!el) return null;
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        for (const part of [el, ...el.querySelectorAll('*')]) {
            const r = part.getBoundingClientRect();
            if (!(r.width > 0 && r.height > 0)) continue;
            x0 = Math.min(x0, r.left);
            y0 = Math.min(y0, r.top);
            x1 = Math.max(x1, r.right);
            y1 = Math.max(y1, r.bottom);
        }
        return x1 > x0 ? [x0, y0, x1 - x0, y1 - y0] : box(el);
    };
    const now = () => performance.timeOrigin + performance.now();
    const view = () => {
        const canvas = document.querySelector('.react-flow');
        const rf = window.__curio_reactFlow;
        if (!canvas || !rf) return null;
        const r = canvas.getBoundingClientRect();
        const v = rf.getViewport();
        return [r.left, r.top, v.x, v.y, v.zoom];
    };
    // What covers the canvas, as the app's fit measures it
    // (fitViewWithMenuOffset.ts), and the chat panel.
    const sight = () => {
        const dock = document.getElementById('tools-palette-dock');
        let dockRight = null;
        if (dock) {
            dockRight = dock.getBoundingClientRect().right;
            dock.querySelectorAll('[data-curio-tools-palette-panel]').forEach((panel) => {
                dockRight = Math.max(dockRight, panel.getBoundingClientRect().right);
            });
        }
        const tops = Array.from(document.querySelectorAll(
            '[data-curio-menu-bar], [data-curio-canvas-title], [data-curio-canvas-title] [data-curio-category-chips]',
        )).map((el) => el.getBoundingClientRect().bottom);
        return {pane: box(document.querySelector('.react-flow')), dockRight, top: tops.length ? Math.max(...tops) : null,
                chat: box(document.querySelector('[role="dialog"][aria-label^="Chat with"]')),
                inner: [innerWidth, innerHeight]};
    };
    const nodes = () => {
        const rf = window.__curio_reactFlow;
        const els = new Map(Array.from(document.querySelectorAll('.react-flow__node'))
            .map((n) => [n.getAttribute('data-id'), n]));
        const out = [];
        for (const n of rf ? rf.getNodes() : []) {
            const at = n.positionAbsolute || n.position || {};
            out.push({id: n.id, flow: [at.x ?? null, at.y ?? null, n.width || 0, n.height || 0],
                      box: box(els.get(n.id))});
            els.delete(n.id);
        }
        for (const [id, el] of els) out.push({id, flow: null, box: box(el)});
        return out;
    };
    const tick = () => {
        try {
            const drags = document.querySelectorAll('[data-agent-drag]');
            if (drags.length && log.length < 50000) {
                if (!shown) log.push({t: now(), appeared: true, nodes: nodes(), view: view(), sight: sight()});
                shown = true;
                const v = view();
                for (const el of drags) {
                    if (!ids.has(el)) ids.set(el, ++next);
                    const cursor = el.querySelector('[data-agent-cursor]');
                    const ghost = el.querySelector('[data-agent-ghost]');
                    log.push({
                        t: now(), el: ids.get(el), client: el.getAttribute('data-agent-drag'),
                        from: el.getAttribute('data-drag-start'), kind: el.getAttribute('data-drag-kind'),
                        tip: box(el).slice(0, 2), flow: [parseFloat(el.style.left), parseFloat(el.style.top)],
                        view: v, cursor: drawn(cursor),
                        ghost: ghost ? ghost.getAttribute('data-agent-ghost') : null, ghostBox: drawn(ghost),
                        color: cursor ? rgb(getComputedStyle(cursor).color) : null,
                    });
                }
            } else if (!drags.length && shown) {
                shown = false;
                log.push({t: now(), gone: true, nodes: nodes(), view: view()});
                setTimeout(() => log.push({t: now(), settled: true, nodes: nodes(), view: view()}), 500);
            }
        } catch (error) {
            if (log.length < 50000) log.push({t: now(), error: String(error)});
        }
        requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
})();"""

DRAG_LOG_JS = "() => window.__guideAgentDrags || null"
REDUCED_MOTION_JS = "() => window.matchMedia('(prefers-reduced-motion: reduce)').matches"
NODE_IDS_JS = "() => Array.from(document.querySelectorAll('.react-flow__node')).map((n) => n.getAttribute('data-id'))"
VIEWPORT_JS = "() => window.__curio_reactFlow ? window.__curio_reactFlow.getViewport() : null"
#: ``() => [{id, x, y, width, height}]``: the canvas's nodes on the dataflow.
FLOW_NODES_JS = r"""() => {
    const rf = window.__curio_reactFlow;
    if (!rf) return null;
    return rf.getNodes().map((n) => {
        const at = n.positionAbsolute || n.position || {};
        return {id: n.id, x: at.x ?? null, y: at.y ?? null, width: n.width || 0, height: n.height || 0};
    });
}"""
#: ``(spec) => {...}``: the view that puts *spec.area* (x0, y0, x1, y1 of the
#: dataflow) in the middle of the part of the canvas in sight, as the app's
#: fit measures it (the dock and its open panel on the left, the top bar and
#: the dataflow's title and chips on top), left of the chat panel
#: (*spec.chat* wide) and above the version strip (*spec.strip*), *spec.pad*
#: in from each, set through React Flow's own setViewport. Returns the canvas,
#: the part in sight and the view asked for.
FRAME_JS = r"""(spec) => {
    const rf = window.__curio_reactFlow;
    const canvas = document.querySelector('.react-flow');
    if (!rf || !canvas) return {error: 'no canvas'};
    const r = canvas.getBoundingClientRect();
    let left = r.left, top = r.top, right = r.right, bottom = r.bottom;
    const dock = document.getElementById('tools-palette-dock');
    if (dock) {
        let edge = dock.getBoundingClientRect().right;
        dock.querySelectorAll('[data-curio-tools-palette-panel]').forEach((panel) => {
            edge = Math.max(edge, panel.getBoundingClientRect().right);
        });
        left = Math.max(left, edge);
    }
    const tops = Array.from(document.querySelectorAll(
        '[data-curio-menu-bar], [data-curio-canvas-title], [data-curio-canvas-title] [data-curio-category-chips]',
    )).map((el) => el.getBoundingClientRect().bottom);
    if (tops.length) top = Math.max(top, ...tops);
    right = Math.min(right, innerWidth - Math.min(spec.chat, 0.92 * innerWidth));
    bottom = Math.min(bottom, innerHeight - spec.strip);
    const sight = {left: left + spec.pad, top: top + spec.pad, right: right - spec.pad, bottom: bottom - spec.pad};
    const [x0, y0, x1, y1] = spec.area;
    const zoom = Math.max(spec.minZoom, Math.min(spec.maxZoom,
        (sight.right - sight.left) / (x1 - x0), (sight.bottom - sight.top) / (y1 - y0)));
    const x = sight.left - r.left + ((sight.right - sight.left) - (x1 - x0) * zoom) / 2 - x0 * zoom;
    const y = sight.top - r.top + ((sight.bottom - sight.top) - (y1 - y0) * zoom) / 2 - y0 * zoom;
    rf.setViewport({x, y, zoom});
    return {canvas: [r.left, r.top, r.width, r.height], sight, asked: {x, y, zoom}};
}"""

RESULT: dict = {}


class PlanLanded(Exception):
    """Solve's first wait: the plan has landed and the recording is over."""


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url), AgentCursorCheck)


def plan_of(reply) -> dict | None:
    """The dataflow plan a scripted reply holds (its ``curio.v1`` block's
    ``dataflowPlan``), or None."""
    for text in (reply if isinstance(reply, (list, tuple)) else [reply]):
        if not isinstance(text, str):
            continue
        for block in re.findall(r"```curio\.v1\s*\n(.*?)\n```", text, re.S):
            try:
                plan = (json.loads(block) or {}).get("dataflowPlan")
            except (ValueError, AttributeError):
                continue
            if isinstance(plan, dict) and plan.get("nodes"):
                return plan
    return None


def plan_area(plan: dict | None, existing: list[dict]) -> dict:
    """The part of the dataflow the plan's nodes land in: each node's place as
    the backend lays a plan out beside the nodes *existing* on the canvas
    (``plans._plan_positions``), to its default size past the last. Round 1's
    area when the plan cannot be laid out here."""
    if not plan:
        return {"area": list(PLAN_AREA_FALLBACK), "how": "round 1's drop area: no plan was scripted"}
    try:
        from utk_curio.backend.app.agents.application.proposals import plans

        placed = {n["id"]: {"x": n["x"], "y": n["y"], **({"width": n["width"]} if n.get("width") else {})}
                  for n in existing if isinstance(n.get("x"), (int, float)) and isinstance(n.get("y"), (int, float))}
        positions = plans._plan_positions(plan, placed)
        size = (float(plans._NODE_WIDTH), float(plans._NODE_HEIGHT))
    except Exception as exc:
        return {"area": list(PLAN_AREA_FALLBACK), "how": f"round 1's drop area: the plan was not laid out ({exc!r})"[:400]}
    xs = [p["x"] for p in positions.values()]
    ys = [p["y"] for p in positions.values()]
    return {"area": [min(xs), min(ys), max(xs) + size[0], max(ys) + size[1]], "positions": positions,
            "node_size": list(size), "how": "the scripted plan, laid out by plans._plan_positions"}


def _frame_plan(probe: Probe, page) -> dict:
    """Off camera: the toasts closed, and the canvas framed on the plan's drop
    area (FRAME_JS), once the view has landed; framed again if the canvas
    moved in the second after."""
    from ..utils import dismiss_toasts, settled_viewport

    R = probe.result
    out: dict = {"toasts_closed": dismiss_toasts(page)}
    existing = page.evaluate(FLOW_NODES_JS) or []
    out["nodes_before"] = len(existing)
    out.update(plan_area(R.get("plan"), existing))
    spec = {"area": out["area"], "chat": CHAT_PANEL_CSS, "strip": STRIP_CSS, "pad": FRAME_PAD_CSS,
            "minZoom": MIN_ZOOM, "maxZoom": MAX_ZOOM}
    out["frame"] = page.evaluate(FRAME_JS, spec)
    if out["frame"].get("error"):
        raise AssertionError(f"the canvas could not be framed: {out['frame']['error']}")
    out["viewport"] = settled_viewport(page)
    time.sleep(1.0)
    later = page.evaluate(VIEWPORT_JS)
    if later != out["viewport"]:
        out["moved_after_framing"] = later
        out["frame_again"] = page.evaluate(FRAME_JS, spec)
        out["viewport"] = settled_viewport(page)
    canvas, sight, view = out["frame"]["canvas"], out["frame"]["sight"], out["viewport"]
    x0, y0, x1, y1 = out["area"]
    shown = [canvas[0] + view["x"] + x0 * view["zoom"], canvas[1] + view["y"] + y0 * view["zoom"],
             canvas[0] + view["x"] + x1 * view["zoom"], canvas[1] + view["y"] + y1 * view["zoom"]]
    out["area_on_page_css"] = [round(v, 1) for v in shown]
    out["area_in_sight"] = (shown[0] >= sight["left"] - 1 and shown[1] >= sight["top"] - 1
                            and shown[2] <= sight["right"] + 1 and shown[3] <= sight["bottom"] + 1)
    return out


def _finish_recording(probe: Probe, page) -> None:
    R = probe.result
    probe.stop_recording()
    R["drag_log"] = probe.attempt("read the drag log", page.evaluate, DRAG_LOG_JS)
    R["reduced_motion"] = probe.attempt("read reduced motion", page.evaluate, REDUCED_MOTION_JS)
    R["clock_offsets"].append(time.monotonic() - time.time())


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import require_owner_view, stub_login_and_enter_workflow
    from ..walkthroughs import WALKTHROUGHS, Ctx, SilentNarrator, crown_heights, opening_spec, opens_on_nodes

    R = probe.result
    R["clock_offsets"] = [time.monotonic() - time.time()]
    R["marks"] = []
    walk = next(w for w in WALKTHROUGHS if w.slug == SLUG)
    page = probe.launch(pw, backend_url=backend_url, scripts=(AGENT_LOG_JS,))
    spec = opening_spec(walk)
    stub_login_and_enter_workflow(page, frontend_url, backend_url, username=USERNAME, name="Walkthrough",
                                  project_name=walk.dataflow_name or walk.title, project_spec=spec)
    require_owner_view(page)
    if opens_on_nodes(spec):
        page.wait_for_selector(".react-flow__node", timeout=45000)
    probe.fill_screen()
    R["reduced_motion_at_open"] = page.evaluate(REDUCED_MOTION_JS)

    def mark(name: str, event: str) -> None:
        R["marks"].append({"name": name, "event": event, "t": time.monotonic()})
        if (name, event) == ("clip", "start") and not probe.recording and "clip_start" not in R["times"]:
            R["framing"] = probe.attempt("frame the plan's drop area", _frame_plan, probe, page)
            R["nodes_at_clip_start"] = page.evaluate(NODE_IDS_JS)
            probe.record()
            probe.at("clip_start")
        elif (name, event) == ("cut", "start") and probe.recording:
            probe.at("first_cut")
            R["nodes_at_first_cut"] = page.evaluate(NODE_IDS_JS)
            R["flow_nodes_at_first_cut"] = probe.attempt("read the nodes at the cut", page.evaluate, FLOW_NODES_JS)
            R["viewport_at_first_cut"] = probe.attempt("read the view at the cut", page.evaluate, VIEWPORT_JS)
            probe.still("plan-landed")
            time.sleep(0.4)
            _finish_recording(probe, page)
            raise PlanLanded()

    # The plan the walkthrough scripts its reply with, kept as it goes.
    scripted = crown_heights.script_agent_replies

    def keep_plan(backend, reply, *args, **kwargs):
        if R.get("plan") is None:
            R["plan"] = plan_of(reply)
        return scripted(backend, reply, *args, **kwargs)

    crown_heights.script_agent_replies = keep_plan
    try:
        walk.run(Ctx(page=page, frontend=frontend_url, backend=backend_url,
                     narrator=SilentNarrator(page, beat_cap=None), recording=True, mark=mark))
        R["walkthrough"] = "ended without Solve's wait"
    except PlanLanded:
        R["walkthrough"] = "stopped at Solve's first wait, the plan landed"
    except Exception as exc:
        R["walkthrough"] = f"failed: {exc!r}"[:800]
        raise
    finally:
        crown_heights.script_agent_replies = scripted
        if probe.recording:
            _finish_recording(probe, page)


def sight_rect(sight: dict | None) -> list[float] | None:
    """The part of the page the canvas shows in sight, as a drag's log saw
    it: left, top, right, bottom in CSS pixels; None when it was not read."""
    if not sight or not sight.get("pane"):
        return None
    px, py, pw, ph = sight["pane"]
    left, top, right, bottom = px, py, px + pw, py + ph
    if sight.get("dockRight") is not None:
        left = max(left, sight["dockRight"])
    if sight.get("top") is not None:
        top = max(top, sight["top"])
    chat = sight.get("chat")
    if chat and chat[2] > 0 and chat[0] < right:
        right = min(right, chat[0])
    inner = sight.get("inner") or [None, None]
    if inner[1]:
        bottom = min(bottom, inner[1] - STRIP_CSS)
    return [left, top, right, bottom]


def _numbers(values) -> bool:
    return bool(values) and all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)


def _landing(trip: dict, at_cut: list | None) -> None:
    """Where *trip* dropped, on the dataflow and on the page, whether that was
    in sight, and the new node nearest it with how far, on the dataflow and in
    CSS pixels at the view's zoom, and the share of its way from its start to
    that node's top-left it had gone when it left."""
    flow, view = trip.get("flow_last"), trip.get("view_last")
    trip.update(end_distance_flow=None, end_distance_css=None, new_node=None, new_node_from=None,
                drop_client_css=None, drop_in_view=None, share_of_way=None)
    if not (_numbers(flow) and _numbers(view)):
        return
    ox, oy, tx, ty, zoom = view
    drop = [ox + tx + flow[0] * zoom, oy + ty + flow[1] * zoom]
    trip["drop_client_css"] = [round(v, 1) for v in drop]
    rect = sight_rect(trip.get("sight"))
    trip["sight_css"] = [round(v, 1) for v in rect] if rect else None
    trip["drop_in_view"] = bool(rect) and rect[0] <= drop[0] <= rect[2] and rect[1] <= drop[1] <= rect[3]
    before = set(trip["before"])
    fresh = [(n["id"], n["flow"][:2]) for n in trip.get("settled") or []
             if n.get("id") not in before and n.get("flow") and _numbers(n["flow"][:2])]
    source = "settled"
    if not fresh:
        fresh = [(n["id"], [n["x"], n["y"]]) for n in at_cut or []
                 if n.get("id") not in before and _numbers([n.get("x"), n.get("y")])]
        source = "first cut"
    if not fresh:
        return
    distance, node, at = min((math.hypot(at[0] - flow[0], at[1] - flow[1]), nid, at) for nid, at in fresh)
    trip.update(end_distance_flow=round(distance, 2), end_distance_css=round(distance * zoom, 2), new_node=node,
                new_node_from=source)
    # How far along the way from its start to that node's top-left it left:
    # under 1 when it left short of the node on its own path.
    start = trip.get("flow_first")
    if _numbers(start):
        way = (at[0] - start[0], at[1] - start[1])
        length = way[0] ** 2 + way[1] ** 2
        if length > 0:
            trip["share_of_way"] = round(((flow[0] - start[0]) * way[0] + (flow[1] - start[1]) * way[1]) / length, 4)


def trips_of(log: list, offset: float, at_cut: list | None = None) -> list[dict]:
    """The agents' drags in the page's *log*, in order, each with its
    entries (times on the monotonic clock, the page's plus *offset*), the
    canvas's nodes before it appeared and once it settled, what covered the
    canvas as it appeared, and where it landed (``_landing``; *at_cut*, the
    nodes on the dataflow at the first cut, when none had settled)."""
    trips: list[dict] = []
    open_trips: dict = {}
    before: list[dict] = []
    sight = None
    for entry in log:
        if not isinstance(entry, dict) or "t" not in entry:
            continue
        t = entry["t"] / 1000.0 + offset
        if entry.get("appeared"):
            before = entry.get("nodes") or []
            sight = entry.get("sight")
        elif entry.get("gone"):
            for trip in open_trips.values():
                trip["gone"] = t
            open_trips.clear()
        elif entry.get("settled"):
            for trip in trips:
                if trip["gone"] is not None and trip["settled"] is None:
                    trip["settled"] = entry.get("nodes") or []
        elif "el" in entry:
            trip = open_trips.get(entry["el"])
            if trip is None:
                trip = {"el": entry["el"], "entries": [], "gone": None, "settled": None,
                        "before": [n.get("id") for n in before], "sight": sight}
                open_trips[entry["el"]] = trip
                trips.append(trip)
            trip["entries"].append({**entry, "t": t})
    for trip in trips:
        entries = trip["entries"]
        first, last = entries[0], entries[-1]
        moved = [b["t"] for a, b in zip(entries, entries[1:]) if b.get("tip") != a.get("tip")]
        trip.update(
            t_first=first["t"], t_last=last["t"], motion_end=moved[-1] if moved else first["t"],
            start=first.get("from"), kind=first.get("kind"), ghost=first.get("ghost"), client=first.get("client"),
            color=first.get("color"), tip_first=first.get("tip"), tip_last=last.get("tip"),
            flow_first=first.get("flow"), flow_last=last.get("flow"), view_last=last.get("view"),
        )
        trip["motion_s"] = round(trip["motion_end"] - trip["t_first"], 3)
        a, b = trip["tip_first"], trip["tip_last"]
        trip["path_css"] = round(math.hypot(b[0] - a[0], b[1] - a[1]), 1) if a and b else None
        cursor = last.get("cursor")
        trip["cursor_offset_css"] = [round(cursor[0] - b[0], 1), round(cursor[1] - b[1], 1)] if cursor and b else None
        _landing(trip, at_cut)
    return trips


def _screen_box(css_box, width: int, height: int, margin: int = BOX_MARGIN):
    """A CSS box of the viewport as screen pixels, with *margin*, inside the
    screen: x0, y0, x1, y1; None when it is off the screen."""
    if not css_box:
        return None
    x, y, w, h = (v * SCALE for v in css_box)
    x0, y0 = max(int(x) - margin, 0), max(int(y) - margin, 0)
    x1, y1 = min(int(math.ceil(x + w)) + margin, width), min(int(math.ceil(y + h)) + margin, height)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _tinted(arr: np.ndarray, color) -> np.ndarray:
    return (np.abs(arr.astype(np.int16) - np.asarray(color, dtype=np.int16)).max(axis=-1) <= TINT_TOLERANCE)


class AgentCursorCheck:
    """Each agent drag of the recording, read frame by frame for its cursor
    and its ghost."""

    def __init__(self, probe: Probe):
        R = probe.result
        self.R = R
        offsets = R.get("clock_offsets") or []
        self.offset = sum(offsets) / len(offsets) if offsets else 0.0
        R["clock_drift_s"] = round(max(offsets) - min(offsets), 4) if offsets else None
        self.trips = trips_of(R.get("drag_log") or [], self.offset, R.get("flow_nodes_at_first_cut"))
        R["nodes_before_first_drag"] = self.trips[0]["before"] if self.trips else None
        self.previous = None
        for trip in self.trips:
            trip.update(base=None, first_paint=None, unpainted=0, read=0, misses=[], pixels=[], ghost_read=0,
                        ghost_shares=[], pace=None)
        # The first, middle and last drags: mid-way and as each arrives.
        if self.trips:
            picks = sorted({0, len(self.trips) // 2, len(self.trips) - 1})
            for k in picks:
                trip = self.trips[k]
                probe.still(f"agent-drag-{k + 1}-moving", (trip["t_first"] + trip["motion_end"]) / 2 + 0.03)
                probe.still(f"agent-drag-{k + 1}-arrived", trip["t_last"] - 0.03)

    def _path_box(self, trip: dict, width: int, height: int):
        boxes = [_screen_box(e.get(key), width, height) for e in trip["entries"] for key in ("cursor", "ghostBox")]
        boxes = [b for b in boxes if b]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    @staticmethod
    def _base(trip: dict, box) -> np.ndarray:
        path = trip["path_box"]
        return trip["base"][box[1] - path[1]:box[3] - path[1], box[0] - path[0]:box[2] - path[0]]

    def _cursor_pixels(self, trip: dict, frame: np.ndarray, box) -> int:
        """The pixels of the cursor's *box* of the cursor's tint that were not
        of it before the drag."""
        now = _tinted(frame[box[1]:box[3], box[0]:box[2]], trip["color"])
        base = self._base(trip, box)
        was = _tinted(base, trip["color"]) if base.shape[:2] == now.shape else np.zeros_like(now)
        return int((now & ~was).sum())

    def _ghost_share(self, trip: dict, frame: np.ndarray, entry: dict, cursor_box, width: int, height: int):
        """The share of the ghost's box, outside the cursor's, that differs
        from before the drag: None when too little of it is outside, 0 when it
        has no box."""
        box = _screen_box(entry.get("ghostBox"), width, height, margin=0)
        if not box:
            return 0.0
        base = self._base(trip, box)
        now = frame[box[1]:box[3], box[0]:box[2]]
        if base.shape != now.shape:
            return None
        changed = np.abs(now.astype(np.int16) - base.astype(np.int16)).max(axis=-1) > GHOST_LEVEL
        outside = np.ones_like(changed)
        cx0, cy0 = max(cursor_box[0], box[0]) - box[0], max(cursor_box[1], box[1]) - box[1]
        cx1, cy1 = min(cursor_box[2], box[2]) - box[0], min(cursor_box[3], box[3]) - box[1]
        if cx1 > cx0 and cy1 > cy0:
            outside[cy0:cy1, cx0:cx1] = False
        area = int(outside.sum())
        if area < GHOST_AREA_MIN:
            return None
        return float((changed & outside).sum()) / area

    def see(self, i: int, t: float, frame: np.ndarray) -> None:
        height, width = frame.shape[:2]
        for trip in self.trips:
            if trip["base"] is None and t >= trip["t_first"] - FIRST_PAINT_FROM_S:
                path = self._path_box(trip, width, height)
                source = self.previous if self.previous is not None else frame
                trip["path_box"] = path
                trip["base"] = source[path[1]:path[3], path[0]:path[2]].copy() if path else False
            # No base yet, or no box to read (base False).
            if trip["base"] is None or trip["base"] is False:
                continue
            if not trip["t_first"] - FIRST_PAINT_FROM_S <= t <= trip["t_last"] - READ_TO_S:
                continue
            if trip.get("color") is None or not trip.get("path_box"):
                continue
            near = [e for e in trip["entries"] if t - SHOWN_WITHIN_S <= e["t"] <= t + 0.01]
            if not near:
                earlier = [e for e in trip["entries"] if e["t"] <= t]
                near = earlier[-1:]
            best, ghost_best, ghost_read, carried = 0, None, False, False
            for entry in near:
                box = _screen_box(entry.get("cursor"), width, height)
                if not box:
                    continue
                pixels = self._cursor_pixels(trip, frame, box)
                share = self._ghost_share(trip, frame, entry, box, width, height)
                best = max(best, pixels)
                if share is not None:
                    ghost_read = True
                    ghost_best = share if ghost_best is None else max(ghost_best, share)
                if pixels >= TINT_PIXELS_MIN and (share is None or share >= GHOST_SHARE):
                    carried = True
            # Read from the first frame that shows the cursor on.
            if trip["first_paint"] is None:
                if best < TINT_PIXELS_MIN:
                    trip["unpainted"] += 1
                    continue
                trip["first_paint"] = {"frame": i, "t": t, "after_start_s": round(t - trip["t_first"], 3)}
            trip["read"] += 1
            trip["pixels"].append(best)
            if ghost_read:
                trip["ghost_read"] += 1
                trip["ghost_shares"].append(ghost_best)
            if not carried:
                trip["misses"].append({"frame": i, "after_start_s": round(t - trip["t_first"], 3), "pixels": best,
                                       "ghost_share": round(ghost_best, 3) if ghost_best is not None else None})
        self.previous = frame

    def finish(self, times: list[float], crcs: list[int]) -> None:
        # A drag is Curio's own animation, not a glide of the recorder's
        # pointer: its pace is a number to review (trip_pace), no line.
        R = self.R
        R["trip_pace"] = []
        for k, trip in enumerate(self.trips):
            paint = trip.get("first_paint")
            if paint and trip["motion_end"] > paint["t"] and trip["motion_end"] <= times[-1]:
                trip["pace"] = trip_pace(times, crcs, paint["t"], trip["motion_end"] + 0.02)
                R["trip_pace"].append({"label": f"agent drag {k + 1}", **trip["pace"]})
            trip["frames"] = [frame_at(times, trip["t_first"]), frame_at(times, trip["t_last"])]
        R["drags"] = [_summary(trip) for trip in self.trips]


def trip_pace(times: list[float], crcs: list[int], t0: float, t1: float) -> dict:
    """A drag's pace (fr.pace) from its first painted frame, at *t0*, to
    just after its motion ends, *t1*, and where its longest still falls: from
    and to, in seconds after *t0*, and in which third of the time (start,
    middle or end) its middle is."""
    out = fr.pace(times, crcs, t0, t1)
    changes: list[float] = []
    previous = None
    for t, c in zip(times, crcs):
        if t0 <= t <= t1:
            if c != previous:
                changes.append(t)
            previous = c
    stills = [(b - a, a, b) for a, b in zip(changes, changes[1:])]
    if stills:
        _, a, b = max(stills)
        middle = ((a + b) / 2 - t0) / max(t1 - t0, 1e-6)
        out.update(longest_still_from_s=round(a - t0, 3), longest_still_to_s=round(b - t0, 3),
                   longest_still_in="start" if middle < 1 / 3 else "middle" if middle < 2 / 3 else "end")
    return out


def _summary(trip: dict) -> dict:
    pixels = trip.get("pixels") or []
    shares = trip.get("ghost_shares") or []
    view = trip.get("view_last")
    paint = trip.get("first_paint") or {}
    pace = trip.get("pace") or {}
    return {
        "first_paint_after_start_s": paint.get("after_start_s"), "first_paint_frame": paint.get("frame"),
        "frames_before_first_paint": trip.get("unpainted"),
        "pace": {key: pace.get(key) for key in ("seconds", "frames", "distinct_frames", "distinct_per_second",
                                                "longest_still_ms", "longest_still_from_s", "longest_still_to_s",
                                                "longest_still_in")} if pace else None,
        "share_of_way": trip.get("share_of_way"),
        "start": trip.get("start"), "kind": trip.get("kind"), "ghost": trip.get("ghost"), "client": trip.get("client"),
        "color": trip.get("color"), "logged": len(trip.get("entries") or []), "motion_s": trip.get("motion_s"),
        "shown_s": round(trip["t_last"] - trip["t_first"], 3), "path_css": trip.get("path_css"),
        "tip_first": trip.get("tip_first"), "tip_last": trip.get("tip_last"),
        "flow_first": trip.get("flow_first"), "drop_flow": trip.get("flow_last"),
        "view_zoom": round(view[4], 4) if _numbers(view) else None,
        "drop_client_css": trip.get("drop_client_css"), "sight_css": trip.get("sight_css"),
        "drop_in_view": trip.get("drop_in_view"), "cursor_offset_css": trip.get("cursor_offset_css"),
        "end_distance_flow": trip.get("end_distance_flow"), "end_distance_css": trip.get("end_distance_css"),
        "new_node": trip.get("new_node"), "new_node_from": trip.get("new_node_from"),
        "frames_read": trip.get("read"), "ghost_frames_read": trip.get("ghost_read"),
        "misses": len(trip.get("misses") or []), "missed_at": (trip.get("misses") or [])[:8],
        "fewest_pixels": min(pixels) if pixels else None,
        "median_pixels": int(np.median(pixels)) if pixels else None,
        "least_ghost_share": round(min(shares), 3) if shares else None,
        "median_ghost_share": round(float(np.median(shares)), 3) if shares else None,
        "frames": trip.get("frames"),
    }


def _carries(drag: dict) -> bool:
    end = drag.get("end_distance_css")
    return (drag.get("start") in STARTS and bool(drag.get("ghost"))
            and (drag.get("frames_read") or 0) >= FRAMES_READ_MIN
            and (drag.get("ghost_frames_read") or 0) >= FRAMES_READ_MIN
            and drag.get("misses", MISSES_MAX + 1) <= MISSES_MAX and end is not None and end <= END_DISTANCE_MAX)


def nodes_added(result: dict) -> int | None:
    """The nodes on the canvas at Solve's first wait that were not there as
    the first drag appeared (else as the clip started)."""
    before = result.get("nodes_before_first_drag")
    if before is None:
        before = result.get("nodes_at_clip_start")
    after = result.get("nodes_at_first_cut")
    return len(set(after) - set(before)) if before is not None and after is not None else None


def _painted_in_time(drag: dict) -> bool:
    paint = drag.get("first_paint_after_start_s")
    return paint is not None and paint <= FIRST_PAINT_S_MAX


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines. The recorder's pointer never glides on its
    camera: the cursor that moves is Curio's own."""
    adds = [d for d in result.get("drags") or [] if d.get("kind") == ADD]
    added = nodes_added(result)
    return {
        **common_lines(result, glides_on_camera=False),
        "no_reduced_motion": result.get("reduced_motion_at_open") is False and result.get("reduced_motion") is False,
        "each_agent_cursor_paints_within_250_ms": bool(adds) and all(_painted_in_time(d) for d in adds),
        "agent_cursor_carries_each_node": bool(added) and len(adds) == added and all(_carries(d) for d in adds),
        "each_drop_point_in_view": bool(adds) and all(d.get("drop_in_view") is True for d in adds),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    drags = result.get("drags") or []
    framing = result.get("framing") or {}
    adds = [d for d in drags if d.get("kind") == ADD]
    return {
        **common_numbers(result),
        "walkthrough": result.get("walkthrough"),
        "plan_nodes": len((result.get("plan") or {}).get("nodes") or []),
        "framing": {key: framing.get(key) for key in ("toasts_closed", "nodes_before", "how", "area", "node_size",
                                                      "frame", "viewport", "moved_after_framing", "area_on_page_css",
                                                      "area_in_sight")} if framing else None,
        "viewport_at_first_cut": result.get("viewport_at_first_cut"),
        "nodes_at_clip_start": len(result.get("nodes_at_clip_start") or []),
        "nodes_added": nodes_added(result),
        "drags": len(drags),
        "drags_adding": len(adds),
        "drags_painted_in_time": len([d for d in adds if _painted_in_time(d)]),
        "drags_carrying": len([d for d in adds if _carries(d)]),
        "drops_in_view": len([d for d in adds if d.get("drop_in_view") is True]),
        "first_paint_after_start_s": [d.get("first_paint_after_start_s") for d in drags],
        "end_distance_css": [d.get("end_distance_css") for d in drags],
        "share_of_way": [d.get("share_of_way") for d in drags],
        "trip_pace": [{key: p.get(key) for key in ("label", "distinct_per_second", "longest_still_ms",
                                                    "longest_still_from_s", "longest_still_to_s", "longest_still_in")}
                      for p in result.get("trip_pace") or []],
        "each_drag": drags,
        "reduced_motion_at_open": result.get("reduced_motion_at_open"),
        "reduced_motion": result.get("reduced_motion"),
        "clock_drift_s": result.get("clock_drift_s"),
        "marks": result.get("marks"),
        "drag_log_entries": len(result.get("drag_log") or []),
        "drag_log_errors": [e.get("error") for e in result.get("drag_log") or [] if isinstance(e, dict) and e.get("error")][:5],
    }

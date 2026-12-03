"""Probe: the Dataflow Builder's cursor carrying each node of its plan.

The walkthrough crown-heights-build-first-version run as it is, in headed
kiosk Chrome with no reduced motion (the video runner emulates it, under
which an agent's drag waits at its drop point instead of moving), as the
video runner runs it: its opening dataflow made through the API, a silent
narrator at full beats. Its ("clip", "start") mark starts the recording;
its first ("cut", "start"), Solve's wait once the plan has landed, ends it
and the walkthrough, which this probe needs no further.

A script the page runs before its own logs, on every frame the page draws
while an agent's drag is on it (``[data-agent-drag]``, AgentDrags.tsx), the
drag's place, where it started (rail, tile, card, node or drop), its ghost,
its cursor's box (its arrow's and name's: the cursor's own element is 0 by
0) and the cursor's tint as sRGB; and the canvas's nodes as
each drag appears, goes and settles. Each drag of the recording is read
frame by frame: from 0.10 s after it appears to its last logged frame, the
frame must hold new pixels of the cursor's tint in the box of its cursor at
one of its places of the 0.15 s before. Each drag that adds a node must
start on the rail, a tile or a card, carry a ghost, show its cursor in its
frames but at most one, and end within 40 CSS pixels of the top-left of a
node that was not on the canvas before it; and there must be as many such
drags as nodes the plan added.
"""

from __future__ import annotations

import math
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
#: Where a frame is read in a drag: from this long after it appears to this
#: long before its last logged frame; at the places of this long before it
#: (the page draws a frame before the screen shows it) to just after.
READ_FROM_S, READ_TO_S, SHOWN_WITHIN_S = 0.10, 0.02, 0.15
#: The fewest frames read in a drag, the most it may miss, and how far from a
#: new node's top-left it may end, in CSS pixels.
FRAMES_READ_MIN, MISSES_MAX, END_DISTANCE_MAX = 6, 1, 40.0

#: Run in every page before its own script: the agents' drags as the page
#: draws them, in ``window.__guideAgentDrags``. Times are the page's clock in
#: ms since the epoch; boxes are CSS pixels of the viewport.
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
    const nodes = () => Array.from(document.querySelectorAll('.react-flow__node'))
        .map((n) => ({id: n.getAttribute('data-id'), box: box(n)}));
    const tick = () => {
        try {
            const drags = document.querySelectorAll('[data-agent-drag]');
            if (drags.length && log.length < 50000) {
                if (!shown) log.push({t: now(), appeared: true, nodes: nodes()});
                shown = true;
                for (const el of drags) {
                    if (!ids.has(el)) ids.set(el, ++next);
                    const cursor = el.querySelector('[data-agent-cursor]');
                    const ghost = el.querySelector('[data-agent-ghost]');
                    log.push({
                        t: now(), el: ids.get(el), client: el.getAttribute('data-agent-drag'),
                        from: el.getAttribute('data-drag-start'), kind: el.getAttribute('data-drag-kind'),
                        tip: box(el).slice(0, 2), cursor: drawn(cursor),
                        ghost: ghost ? ghost.getAttribute('data-agent-ghost') : null, ghostBox: drawn(ghost),
                        color: cursor ? rgb(getComputedStyle(cursor).color) : null,
                    });
                }
            } else if (!drags.length && shown) {
                shown = false;
                log.push({t: now(), gone: true, nodes: nodes()});
                setTimeout(() => log.push({t: now(), settled: true, nodes: nodes()}), 500);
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

RESULT: dict = {}


class PlanLanded(Exception):
    """Solve's first wait: the plan has landed and the recording is over."""


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url), AgentCursorCheck)


def _finish_recording(probe: Probe, page) -> None:
    R = probe.result
    probe.stop_recording()
    R["drag_log"] = probe.attempt("read the drag log", page.evaluate, DRAG_LOG_JS)
    R["reduced_motion"] = probe.attempt("read reduced motion", page.evaluate, REDUCED_MOTION_JS)
    R["clock_offsets"].append(time.monotonic() - time.time())


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import require_owner_view, stub_login_and_enter_workflow
    from ..walkthroughs import WALKTHROUGHS, Ctx, SilentNarrator, opening_spec, opens_on_nodes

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
            R["nodes_at_clip_start"] = page.evaluate(NODE_IDS_JS)
            probe.record()
            probe.at("clip_start")
        elif (name, event) == ("cut", "start") and probe.recording:
            probe.at("first_cut")
            R["nodes_at_first_cut"] = page.evaluate(NODE_IDS_JS)
            probe.still("plan-landed")
            time.sleep(0.4)
            _finish_recording(probe, page)
            raise PlanLanded()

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
        if probe.recording:
            _finish_recording(probe, page)


def trips_of(log: list, offset: float) -> list[dict]:
    """The agents' drags in the page's *log*, in order, each with its
    entries (times on the monotonic clock, the page's plus *offset*), and
    the canvas's nodes before it appeared and once it settled."""
    trips: list[dict] = []
    open_trips: dict = {}
    before: list[dict] = []
    for entry in log:
        if not isinstance(entry, dict) or "t" not in entry:
            continue
        t = entry["t"] / 1000.0 + offset
        if entry.get("appeared"):
            before = entry.get("nodes") or []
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
                        "before": [n.get("id") for n in before]}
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
        )
        trip["motion_s"] = round(trip["motion_end"] - trip["t_first"], 3)
        a, b = trip["tip_first"], trip["tip_last"]
        trip["path_css"] = round(math.hypot(b[0] - a[0], b[1] - a[1]), 1) if a and b else None
        fresh = [n for n in trip["settled"] or [] if n.get("id") not in set(trip["before"]) and n.get("box")]
        distances = [(math.hypot(n["box"][0] - b[0], n["box"][1] - b[1]), n["id"]) for n in fresh] if b else []
        best = min(distances) if distances else None
        trip["end_distance_css"] = round(best[0], 1) if best else None
        trip["new_node"] = best[1] if best else None
    return trips


def _screen_box(css_box, width: int, height: int):
    """A CSS box of the viewport as screen pixels, with BOX_MARGIN, inside
    the screen: x0, y0, x1, y1; None when it is off the screen."""
    if not css_box:
        return None
    x, y, w, h = (v * SCALE for v in css_box)
    x0, y0 = max(int(x) - BOX_MARGIN, 0), max(int(y) - BOX_MARGIN, 0)
    x1, y1 = min(int(math.ceil(x + w)) + BOX_MARGIN, width), min(int(math.ceil(y + h)) + BOX_MARGIN, height)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _tinted(arr: np.ndarray, color) -> np.ndarray:
    return (np.abs(arr.astype(np.int16) - np.asarray(color, dtype=np.int16)).max(axis=-1) <= TINT_TOLERANCE)


class AgentCursorCheck:
    """Each agent drag of the recording, read frame by frame for its cursor."""

    def __init__(self, probe: Probe):
        R = probe.result
        self.R = R
        offsets = R.get("clock_offsets") or []
        self.offset = sum(offsets) / len(offsets) if offsets else 0.0
        R["clock_drift_s"] = round(max(offsets) - min(offsets), 4) if offsets else None
        self.trips = trips_of(R.get("drag_log") or [], self.offset)
        R["nodes_before_first_drag"] = self.trips[0]["before"] if self.trips else None
        self.previous = None
        for trip in self.trips:
            trip.update(base=None, read=0, misses=[], pixels=[])
        # The first, middle and last drags: mid-way and as each arrives.
        if self.trips:
            picks = sorted({0, len(self.trips) // 2, len(self.trips) - 1})
            for k in picks:
                trip = self.trips[k]
                probe.still(f"agent-drag-{k + 1}-moving", (trip["t_first"] + trip["motion_end"]) / 2 + 0.03)
                probe.still(f"agent-drag-{k + 1}-arrived", trip["t_last"] - 0.03)

    def _path_box(self, trip: dict, width: int, height: int):
        boxes = [_screen_box(e.get("cursor"), width, height) for e in trip["entries"]]
        boxes = [b for b in boxes if b]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    def see(self, i: int, t: float, frame: np.ndarray) -> None:
        height, width = frame.shape[:2]
        for trip in self.trips:
            if trip["base"] is None and t >= trip["t_first"] - 0.05:
                path = self._path_box(trip, width, height)
                source = self.previous if self.previous is not None else frame
                trip["path_box"] = path
                trip["base"] = source[path[1]:path[3], path[0]:path[2]].copy() if path else False
            # No base yet, or no box to read (base False).
            if trip["base"] is None or trip["base"] is False:
                continue
            if not trip["t_first"] + READ_FROM_S <= t <= trip["t_last"] - READ_TO_S:
                continue
            color = trip.get("color")
            path = trip.get("path_box")
            if color is None or not path:
                continue
            near = [e for e in trip["entries"] if t - SHOWN_WITHIN_S <= e["t"] <= t + 0.01]
            if not near:
                earlier = [e for e in trip["entries"] if e["t"] <= t]
                near = earlier[-1:]
            best = 0
            for entry in near:
                box = _screen_box(entry.get("cursor"), width, height)
                if not box:
                    continue
                now = _tinted(frame[box[1]:box[3], box[0]:box[2]], color)
                base = trip["base"][box[1] - path[1]:box[3] - path[1], box[0] - path[0]:box[2] - path[0]]
                was = _tinted(base, color) if base.shape[:2] == now.shape else np.zeros_like(now)
                best = max(best, int((now & ~was).sum()))
            trip["read"] += 1
            trip["pixels"].append(best)
            if best < TINT_PIXELS_MIN:
                trip["misses"].append({"frame": i, "after_start_s": round(t - trip["t_first"], 3), "pixels": best})
        self.previous = frame

    def finish(self, times: list[float], crcs: list[int]) -> None:
        R = self.R
        for k, trip in enumerate(self.trips):
            if trip["motion_s"] >= 0.25 and trip["t_first"] >= times[0] and trip["motion_end"] <= times[-1]:
                R["glide_pace"].append({"label": f"agent drag {k + 1}",
                                        **fr.pace(times, crcs, trip["t_first"] + 0.05, trip["motion_end"] + 0.02)})
            trip["frames"] = [frame_at(times, trip["t_first"]), frame_at(times, trip["t_last"])]
        R["drags"] = [_summary(trip) for trip in self.trips]


def _summary(trip: dict) -> dict:
    pixels = trip.get("pixels") or []
    return {
        "start": trip.get("start"), "kind": trip.get("kind"), "ghost": trip.get("ghost"), "client": trip.get("client"),
        "color": trip.get("color"), "logged": len(trip.get("entries") or []), "motion_s": trip.get("motion_s"),
        "shown_s": round(trip["t_last"] - trip["t_first"], 3), "path_css": trip.get("path_css"),
        "tip_first": trip.get("tip_first"), "tip_last": trip.get("tip_last"),
        "end_distance_css": trip.get("end_distance_css"), "new_node": trip.get("new_node"),
        "frames_read": trip.get("read"), "misses": len(trip.get("misses") or []),
        "missed_at": (trip.get("misses") or [])[:8], "fewest_pixels": min(pixels) if pixels else None,
        "median_pixels": int(np.median(pixels)) if pixels else None, "frames": trip.get("frames"),
    }


def _carries(drag: dict) -> bool:
    end = drag.get("end_distance_css")
    return (drag.get("start") in STARTS and bool(drag.get("ghost")) and (drag.get("frames_read") or 0) >= FRAMES_READ_MIN
            and drag.get("misses", MISSES_MAX + 1) <= MISSES_MAX and end is not None and end <= END_DISTANCE_MAX)


def nodes_added(result: dict) -> int | None:
    """The nodes on the canvas at Solve's first wait that were not there as
    the first drag appeared (else as the clip started)."""
    before = result.get("nodes_before_first_drag")
    if before is None:
        before = result.get("nodes_at_clip_start")
    after = result.get("nodes_at_first_cut")
    return len(set(after) - set(before)) if before is not None and after is not None else None


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    adds = [d for d in result.get("drags") or [] if d.get("kind") == ADD]
    added = nodes_added(result)
    return {
        **common_lines(result),
        "no_reduced_motion": result.get("reduced_motion_at_open") is False and result.get("reduced_motion") is False,
        "agent_cursor_carries_each_node": bool(added) and len(adds) == added and all(_carries(d) for d in adds),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    drags = result.get("drags") or []
    return {
        **common_numbers(result),
        "walkthrough": result.get("walkthrough"),
        "nodes_at_clip_start": len(result.get("nodes_at_clip_start") or []),
        "nodes_added": nodes_added(result),
        "drags": len(drags),
        "drags_adding": len([d for d in drags if d.get("kind") == ADD]),
        "drags_carrying": len([d for d in drags if d.get("kind") == ADD and _carries(d)]),
        "each_drag": drags,
        "reduced_motion_at_open": result.get("reduced_motion_at_open"),
        "reduced_motion": result.get("reduced_motion"),
        "clock_drift_s": result.get("clock_drift_s"),
        "marks": result.get("marks"),
        "drag_log_entries": len(result.get("drag_log") or []),
        "drag_log_errors": [e.get("error") for e in result.get("drag_log") or [] if isinstance(e, dict) and e.get("error")][:5],
    }

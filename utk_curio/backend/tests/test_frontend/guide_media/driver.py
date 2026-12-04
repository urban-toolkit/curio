"""The guide's hand on camera.

Every move, click, key, drag and scroll a take shows is a real X event
(xsession.Pointer and Keyboard, through XTest), aimed at a page element that
Playwright only finds and reads, off camera: its CSS box times the device
scale plus the window's origin on the screen, which calibrate() reads from
where the page sees the real pointer. Nothing is drawn on the page, no input
goes through Playwright, and no key on camera is Escape or Enter.

A scene's code calls the Driver's step methods (move, click, drag, type,
key, scroll, reveal, wait, cut, still, fit, follow, and choose_file and
drag_file, which reach past the page). Each call is one step: done at once,
paced by the defaults below, and written down as it was done, so the scene's
action file (tour_actions/<scene>.json) plays it again: each target found
anew by its selector, the same path relative to its box, the same timing,
and each wait's named check run again. In a recording, a move, click or drag
whose target's point lies outside the visible part of the list it scrolls in
is first given a reveal step of its own: the wheel turned over that list,
about SCROLL_SECONDS_PER_SCREEN a screen, until the point is on the target.

The action file::

    {"format": "curio-guide-actions/1", "scene": "canvas",
     "screen": {"css": [1280, 752], "scale": 2},
     "start": {"spot": "bare", "name": "bare page"},
     "steps": [step, ...]}

A step holds:

* ``kind``: move, click, type, key, drag, scroll, reveal, wait, cut, still,
  fit or follow; ``name``: what it does, in plain words.
* ``target``: ``{"selector", "name"}``, a Playwright selector and a plain
  name (a CSS selector when the step waits for a tooltip), or
  ``{"spot": "bare"}``, the quietest point of the page. A selector may name
  a node made on camera or in setup by its role, ``%%loader%%``: each take
  fills in the id its own checks found for that role (``scene.ids``), so
  the action file plays again on a take whose nodes have other ids. Past
  the page (desktop.Desktop): ``{"dialog": "place", "place": folder}``,
  ``{"dialog": "row", "row": k}`` or ``{"dialog": "open"}``, a part of
  Chrome's own file dialog, read off the screen by the wait of the step
  before; ``{"file": name}``, a file's icon in the file window.
* ``at``: where on the target the pointer goes, ``[fx, fy]`` of its box or
  ``[fx, fy, dx, dy]`` with an offset in CSS pixels; ``glide``: the seconds
  it takes to get there on an eased path; ``rest``: the seconds it rests
  there.
* ``tooltip``: ``{"says": text, "seconds": s}``, Curio's tooltip naming the
  target, waited for after the rest. A recording waits for it on every
  icon-only control (no text of its own, a ``data-tooltip``), a drag's
  source among them, whether the scene asked or not.
* ``press``: how long a click holds the button down; ``clicks``: how many
  times it clicks, MULTI_CLICK_GAP apart (3 selects a field's whole text).
* A drag's ``drop`` and ``drop_at`` (where it goes), ``press_hold`` (the
  button held still before it moves), ``drag_glide`` (the glide to the
  drop), ``settle`` (the rest before the release), ``keys`` (X keysyms held
  from KEY_LEAD before the press to the release, Shift_L for a selection
  box) and ``how``: ``pointer`` for the app's own pointer handling, ``dnd``
  for Chrome's drag and drop and its drag image, ``file`` for a file
  carried from the file window to the page (``shown``: how long the window
  shows before the glide to the file; ``grab``: the planned time of the
  reference grab before the press).
* Typing's ``text`` and ``rate``; code's ``keys`` too (``code``: true),
  the text with no indentation after a line break, which Monaco adds
  itself, and the one kind of step whose keys may hold Return; a key
  step's ``keys``, X keysyms pressed together (Delete), never Return,
  KP_Enter or Escape; scrolling's ``ticks``, ``direction`` and
  ``seconds``.
* A follow's ``path``: the tab a link opened, at that path, the driver's
  page from then on, once it shows in the window the page showed in.
* A reveal's ``target`` and ``at`` (the point it brings into view, to the
  middle of its list's visible part, or as near as the list scrolls),
  ``rest_at`` (where the pointer rests while it wheels, on the list itself:
  CSS pixels from the top-left of the list's visible part), ``ticks``,
  ``direction``, ``seconds`` and ``px_per_tick`` (the wheel's step its
  ticks were counted with, measured from the page's first wheel event);
  its wait is ``in_reach``: the point in the list's view, on the target,
  the list at rest.
* A camera move's ``fit`` (``{"center": node id, "zoom": z}``,
  ``{"nodes": [ids], "padding": p}`` or ``{"all": true, "padding": p}``) and
  ``seconds``: the app's own animated fit, which only a step with no camera
  on it may script; on camera a fit is a click on the app's control.
* A still's ``still``: ``{"name", "boxes": {key: selector}}``.
* ``wait``: ``{"check": name, "args": {...}, "seconds": s, "limit": s,
  "cut": bool}``, the named app state the step waits for, read off camera:
  *s* seconds planned for it, and a cut (its length left out of the clip and
  of the comparison of two takes) when it runs past CUT_OVER.
* ``hold``: the seconds its result stays on screen before the next step.

Timing: each step starts when the one before it has held its result, and its
target is found while that result holds. A wait runs at least as long as it
was planned (the first take's measure, with a margin), so two takes keep one
pace; a take that runs late shows it in its times, which take.json keeps as
measured, never as planned.

A dry take's driver (``problems``, problems.Problems) records the same steps,
but a step that fails is a problem and the scene's next step runs; its soft
checks read each target the pointer rests on, each step that passes and each
reveal the driver adds.

A step the recorder cannot make yet with real input is a wait on the check
``gap``, named ``GAP: ...``: it fails at once, saying what is missing, so a
dry take notes it and goes on, and a take stops there.
"""

from __future__ import annotations

import copy
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

FORMAT = "curio-guide-actions/1"

#: A glide takes 0.4 s, up to 0.9 s for GLIDE_FAR_CSS or farther.
GLIDE_SECONDS = (0.4, 0.9)
GLIDE_FAR_CSS = 800.0
#: The rest on a target once the pointer is there.
REST = 0.3
#: How long a click's button is down.
CLICK_PRESS = 0.08
#: Holds: a result, an opened menu, dialog, drawer or run result, the first
#: and the last frame.
HOLD_RESULT = 1.2
HOLD_OPENED = 1.8
HOLD_FIRST = 1.0
HOLD_LAST = 2.0
#: A prompt stays on screen this long before it is sent.
HOLD_PROMPT = 1.5
#: Typing, characters a second.
TYPE_RATE = 12.0
#: A drag: the button held still after the press, the glide to the drop
#: (0.8 s, up to 1.2 s for GLIDE_FAR_CSS or farther), the rest before the
#: release.
PRESS_HOLD = 0.3
DRAG_SECONDS = (0.8, 1.2)
DRAG_SETTLE = 0.15
#: Scrolling: about 0.8 s a screen, a wheel notch about this many CSS pixels.
SCROLL_SECONDS_PER_SCREEN = 0.8
WHEEL_NOTCH_CSS = 53.0
#: A reveal: how long its first tick's wheel event is waited for (its deltaY
#: is the wheel's step, else WHEEL_NOTCH_CSS), the bounds of the time between
#: two ticks, how long the list may take to come to rest with the target in
#: reach, the gap between the two reads that find it at rest, and how long
#: its result holds.
WHEEL_SEEN_LIMIT = 0.5
TICK_SECONDS = (0.03, 0.25)
REVEAL_LIMIT = 10.0
REACH_GAP_MS = 120
HOLD_REVEAL = 0.6
#: A camera move: the app's animated fit.
FIT_SECONDS = 0.6
#: A wait longer than this is a cut.
CUT_OVER = 3.0
#: What a first take adds to a wait it measured, and the step it rounds up to.
WAIT_MARGIN = 0.3
TOOLTIP_MARGIN = 0.2
PLAN_STEP = 0.05
#: How long a check, a tooltip and a target's box are waited for at most.
WAIT_LIMIT = 60.0
TOOLTIP_LIMIT = 5.0
RESOLVE_LIMIT_MS = 15000
#: How often a check is read.
POLL = 0.05
#: Two takes' step times must agree within this, outside cuts.
AGREE_WITHIN = 0.1
#: The time from one click's release to the next press of the same step (a
#: triple click, which selects a field's whole text, well within a double
#: click's time).
MULTI_CLICK_GAP = 0.1
#: Keys held through a drag go down this long before its press.
KEY_LEAD = 0.15
#: Keys a key step never presses: Enter and Escape are keys, and a take
#: clicks instead.
REFUSED_KEYS = ("Return", "KP_Enter", "Escape")
#: A file carried from the file window (probe_file_window.py's own drag):
#: how long the window shows before the glide to the file; the moves past
#: GTK's drag threshold, each THRESHOLD_STEP screen pixels, THRESHOLD_SECONDS
#: apart; the glide to the drop; the rest before the release; how long the
#: drag's image is watched after it; how near the drop may come to the
#: window, in screen pixels.
FILES_SHOWN = 0.8
THRESHOLD_MOVES, THRESHOLD_STEP, THRESHOLD_SECONDS = 10, (-3.0, 1.5), 0.025
FILE_DRAG_SECONDS = 1.8
FILE_SETTLE = 0.4
FILE_WATCHED_AFTER = 0.8
FILE_DROP_CLEAR_PX = 120
#: How long a tab a link opens may take to show and load, and Chrome's file
#: dialog to open, show a folder, select a row or close.
FOLLOW_LIMIT = 30.0
DIALOG_LIMIT = 20.0

KINDS = ("move", "click", "type", "key", "drag", "scroll", "reveal", "wait", "cut", "still", "fit", "follow")
#: The times of a step that two takes compare.
COMPARED = ("start", "acted", "released", "passed", "end")

BARE = {"spot": "bare", "name": "bare page"}

#: A node's role in a selector, filled in with that take's id for it.
ROLE = re.compile(r"%%([A-Za-z_][A-Za-z0-9_]*)%%")

#: ``(el) => {tooltip, text}``: the element's data-tooltip and its own text.
LABEL_JS = r"""(el) => ({tooltip: el.getAttribute('data-tooltip'), text: (el.innerText || el.textContent || '').trim()})"""

#: ``(sel) => n``: how many elements the CSS selector *sel* finds, -1 when it
#: is not CSS (a Playwright selector).
CSS_COUNT_JS = r"""(sel) => { try { return document.querySelectorAll(sel).length; } catch (e) { return -1; } }"""

#: ``() => [text]``: the toasts on screen, each by its text.
TOASTS_JS = r"""() => [...document.querySelectorAll('[aria-label="Notifications"] .toast')]
    .filter((el) => el.getClientRects().length > 0).map((el) => (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120))"""

#: ``(el, {fx, fy, dx, dy}) => {...}``: the element's box, the point at
#: (fx, fy) of it plus (dx, dy), whether the point is inside the box and the
#: window, and the element there.
RESOLVE_JS = r"""(el, {fx, fy, dx, dy}) => {
    const r = el.getBoundingClientRect();
    const x = r.left + fx * r.width + dx, y = r.top + fy * r.height + dy;
    const name = (e) => !e ? null : (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : '')).slice(0, 160);
    const inView = x >= 0 && y >= 0 && x < innerWidth && y < innerHeight;
    const hit = inView ? document.elementFromPoint(x, y) : null;
    return {box: {x: r.left, y: r.top, width: r.width, height: r.height}, x, y,
            visible: r.width > 0 && r.height > 0, inView,
            inside: x >= r.left && x <= r.right && y >= r.top && y <= r.bottom,
            hits: !!hit && (hit === el || el.contains(hit)), there: name(hit)};
}"""

#: ``(el) => {hovered, there}``: whether the real pointer is on the element,
#: and the innermost element it is on.
HOVERED_JS = r"""(el) => {
    const all = [...document.querySelectorAll(':hover')];
    const last = all[all.length - 1] || null;
    const name = (e) => !e ? null : (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : '')).slice(0, 160);
    return {hovered: el.matches(':hover'), there: name(last)};
}"""

#: ``(el, {fx, fy, dx, dy, scan, loud, probe}) => {...}``: the element's
#: point (fx, fy of its box plus dx, dy) against the list it scrolls in, the
#: nearest ancestor whose overflow-y scrolls and that holds more than it
#: shows: the list's visible part (its client box, clipped by the ancestors
#: that clip it and by the window), whether the point is in it (``out``:
#: beside it, above or below), what is at the point and whether that is the
#: element (``hits``: a menu that escapes the list's clip is shown where it
#: is, outside the list's view), and the scroll that
#: would bring the point to the visible part's middle, as far as the list
#: scrolls (``delta``, ``clamped``). With *probe* ({x, y}), what is at that
#: point and whether a wheel there scrolls the list. With *scan*, where the
#: pointer rests while the list is wheeled: the middle row of the column
#: nearest the point that is the list itself all the way down (its padding),
#: else, on the row nearest the middle that has one, the point nearest it
#: that is on the list, scrolls it and is in nothing *loud* (which names
#: tooltips); none, and what was sampled, when no point is.
REACH_JS = r"""(el, {fx, fy, dx, dy, scan, loud, probe}) => {
    const name = (e) => !e ? null : (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : '')).slice(0, 160);
    const scrolls = (e) => /(auto|scroll|overlay)/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1;
    const scroller = (e) => { while (e && !scrolls(e)) e = e.parentElement; return e; };
    const r = el.getBoundingClientRect();
    const x = r.left + fx * r.width + dx, y = r.top + fy * r.height + dy;
    const list = scroller(el.parentElement);
    if (!list) return {list: null, x, y};
    const b = list.getBoundingClientRect();
    let left = b.left + list.clientLeft, top = b.top + list.clientTop;
    let right = left + list.clientWidth, bottom = top + list.clientHeight;
    for (let e = list; e.parentElement && e !== document.body; e = e.parentElement) {
        if (getComputedStyle(e).position === 'fixed') break;
        const s = getComputedStyle(e.parentElement);
        if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
        const u = e.parentElement.getBoundingClientRect();
        left = Math.max(left, u.left); top = Math.max(top, u.top);
        right = Math.min(right, u.right); bottom = Math.min(bottom, u.bottom);
    }
    left = Math.max(left, 0); top = Math.max(top, 0);
    right = Math.min(right, innerWidth); bottom = Math.min(bottom, innerHeight);
    const view = {x: left, y: top, w: Math.max(right - left, 0), h: Math.max(bottom - top, 0)};
    const across = x >= left && x <= right, down = y >= top && y <= bottom;
    const hit = x >= 0 && y >= 0 && x < innerWidth && y < innerHeight ? document.elementFromPoint(x, y) : null;
    const range = list.scrollHeight - list.clientHeight;
    const want = list.scrollTop + (y - (top + view.h / 2));
    const goal = Math.min(Math.max(want, 0), range);
    const out = {list: name(list), view, x, y, inside: across && down, out: across && !down,
                 hits: !!hit && (hit === el || el.contains(hit)), there: name(hit), top: list.scrollTop, range,
                 delta: goal - list.scrollTop, clamped: Math.abs(goal - want) > 0.5};
    if (probe) {
        const e = document.elementFromPoint(probe.x, probe.y);
        out.probe = {on: name(e), onList: !!e && list.contains(e) && scroller(e) === list};
    }
    if (!scan) return out;
    const middle = top + view.h / 2;
    const ys = [];
    for (let yy = top + 4; yy <= bottom - 4; yy += 8) ys.push(yy);
    const runs = [];
    let run = null;
    for (let xx = Math.ceil(left) + 1; xx <= right - 1; xx += 2) {
        if (!ys.length || !ys.every((yy) => document.elementFromPoint(xx, yy) === list)) { run = null; continue; }
        if (run) run[1] = xx; else runs.push(run = [xx, xx]);
    }
    const away = (span) => (x < span[0] ? span[0] - x : (x > span[1] ? x - span[1] : 0));
    runs.sort((p, q) => away(p) - away(q) || (q[1] - q[0]) - (p[1] - p[0]));
    if (runs.length) {
        out.rest = {x: (runs[0][0] + runs[0][1]) / 2, y: middle, column: runs[0]};
        return out;
    }
    let best = null;
    const sampled = {};
    for (const share of [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8]) {
        const row = top + view.h * share;
        for (let xx = Math.ceil(left) + 4; xx <= right - 4; xx += 8) {
            const e = document.elementFromPoint(xx, row);
            const own = e && loud ? e.closest(loud) : null;
            if (!e || !list.contains(e) || scroller(e) !== list || (own && own !== list && list.contains(own))) {
                const key = name(own || e) || 'nothing';
                sampled[key] = (sampled[key] || 0) + 1;
                continue;
            }
            if (!best || Math.abs(xx - x) < Math.abs(best.x - x)) best = {x: xx, y: row, column: null, on: name(e)};
        }
        if (best) break;
    }
    out.rest = best;
    if (!best) out.sampled = sampled;
    return out;
}"""

#: ``(el, {..., gap}) => {a, b}``: REACH_JS read twice, *gap* ms apart.
IN_REACH_JS = ("async (el, args) => {\n    const look = " + REACH_JS + ";\n    const a = look(el, args);\n"
               "    await new Promise((done) => setTimeout(done, args.gap));\n    return {a, b: look(el, args)};\n}")

#: ``() => true``: the wheel events the page gets from now on, in a list of
#: their own.
WHEEL_WATCH_JS = r"""() => {
    if (!window.__guideWheelWatch) {
        window.__guideWheelWatch = true;
        addEventListener('wheel', (e) => {
            (window.__guideWheel = window.__guideWheel || []).push({dy: e.deltaY, mode: e.deltaMode});
        }, {capture: true, passive: true});
    }
    window.__guideWheel = [];
    return true;
}"""

#: ``() => [{dy, mode}]``: the wheel events since WHEEL_WATCH_JS.
WHEEL_SEEN_JS = r"""() => window.__guideWheel || []"""

#: ``(opts) => {x, y, clearance} | null``: of the points on a grid over the
#: canvas's empty pane, the one farthest from every node, control, panel and
#: line of text. A canvas page has no bare page outside its pane, whose
#: grab cursor is its own.
PANE_SPOT_JS = r"""({loud, step, margin}) => {
    const laidOut = (r) => r.width > 0 && r.height > 0;
    const boxes = [...document.querySelectorAll(loud + ', .react-flow__node, .react-flow__edge, [role="region"], [role="toolbar"]')]
        .map((el) => el.getBoundingClientRect()).filter(laidOut);
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (!node.textContent.trim()) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        boxes.push(...[...range.getClientRects()].filter(laidOut));
    }
    const away = (x, y, r) => Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom));
    let best = null;
    const busy = '.react-flow__node, .react-flow__edge, .react-flow__panel, .react-flow__controls, .react-flow__minimap';
    for (let y = margin; y <= innerHeight - margin; y += step) {
        for (let x = margin; x <= innerWidth - margin; x += step) {
            const el = document.elementFromPoint(x, y);
            if (!el || !el.closest('.react-flow') || el.closest(busy) || el.closest(loud)) continue;
            let clearance = Infinity;
            for (const r of boxes) {
                clearance = Math.min(clearance, away(x, y, r));
                if (clearance === 0) break;
            }
            if (clearance > 0 && (!best || clearance > best.clearance)) {
                best = {x, y, clearance: Math.min(Math.round(clearance), 10000),
                        element: el.tagName.toLowerCase() + '.' + [...el.classList].join('.')};
            }
        }
    }
    return best;
}"""

#: ``(spec) => {...}``: the app's own animated camera move on the canvas.
FIT_JS = r"""(spec) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return {error: 'no canvas'};
    const duration = spec.duration;
    if (spec.center) {
        const node = rf.getNodes().find((n) => n.id === spec.center);
        if (!node) return {error: 'no node ' + spec.center};
        const w = node.width || (node.measured && node.measured.width) || 525;
        const h = node.height || (node.measured && node.measured.height) || 350;
        rf.setCenter(node.position.x + w / 2, node.position.y + h / 2, {zoom: spec.zoom || 1, duration});
        return {center: spec.center};
    }
    const options = {padding: spec.padding ?? 0.06, duration};
    if (spec.nodes) options.nodes = spec.nodes.map((id) => ({id}));
    if (spec.maxZoom) options.maxZoom = spec.maxZoom;
    if (window.__curio_fitViewWithMenuOffset) window.__curio_fitViewWithMenuOffset(options);
    else rf.fitView(options);
    return {fit: options};
}"""

#: ``(selectors) => {key: {x, y, w, h} | null}``: each selector's box in CSS
#: pixels, as main's stills wrote them beside each still.
BOXES_JS = r"""(selectors) => Object.fromEntries(Object.entries(selectors).map(([key, sel]) => {
    const el = document.querySelector(sel);
    if (!el) return [key, null];
    const b = el.getBoundingClientRect();
    return [key, {x: b.x, y: b.y, w: b.width, h: b.height}];
}))"""

#: ``() => {...}``: the page's window as the page reads it, and whether it
#: is the tab shown.
WINDOW_JS = r"""() => ({innerWidth, innerHeight, devicePixelRatio, screenX, screenY,
                     visibility: document.visibilityState, ready: document.readyState})"""
#: What of WINDOW_JS a followed tab shares with the page it came from.
SAME_WINDOW = ("innerWidth", "innerHeight", "devicePixelRatio", "screenX", "screenY")

#: ``() => true``: where the page sees the real pointer, from now on.
LISTEN_JS = r"""() => {
    if (!window.__guidePointerWatch) {
        window.__guidePointerWatch = true;
        window.__guidePointer = null;
        addEventListener('pointermove', (e) => {
            window.__guidePointer = {x: e.clientX, y: e.clientY, n: ((window.__guidePointer || {}).n || 0) + 1};
        }, {capture: true, passive: true});
    }
    return true;
}"""


class TakeFailed(AssertionError):
    """The take cannot go on: a target with no box, something else under the
    pointer, a tooltip or a check that never came."""


class NotYet:
    """A check's answer while its state has not come: falsy, and saying what
    the check saw instead. A wait that runs out puts the last one in its
    failure, so a failed take says why in one round."""

    __slots__ = ("why",)

    def __init__(self, why):
        self.why = why

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return f"NotYet({self.why!r})"


def said(got) -> str:
    """What a check's falsy answer says, for a failure's text."""
    return str(got.why) if isinstance(got, NotYet) else f"{got!r}"


#: How much of a wait's last answer and last exception its failure keeps.
SAID_KEPT, RAISED_KEPT = 500, 300


def now() -> float:
    return time.monotonic()


def sleep_until(t: float) -> None:
    delay = t - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def planned(seconds: float, margin: float) -> float:
    """A measured wait with *margin* added, rounded up to PLAN_STEP."""
    return round(math.ceil((max(seconds, 0.0) + margin) / PLAN_STEP - 1e-9) * PLAN_STEP, 3)


def eased(u: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * min(max(u, 0.0), 1.0))


def eased_line(a, b):
    """u from 0 to 1 along the line from *a* to *b*, slow at both ends."""
    return lambda u: (a[0] + (b[0] - a[0]) * eased(u), a[1] + (b[1] - a[1]) * eased(u))


def glide_seconds(distance_css: float, bounds=GLIDE_SECONDS) -> float:
    """Longer the farther it goes, from bounds[0] to bounds[1]."""
    lo, hi = bounds
    share = min(max(distance_css / GLIDE_FAR_CSS, 0.0), 1.0)
    return planned(lo + (hi - lo) * share, 0.0)


def target(selector: str, name: str, **extra) -> dict:
    """A step's target: a Playwright selector and a plain name."""
    return {"selector": selector, "name": name, **extra}


def aim_of(at) -> dict:
    """A step's ``at`` as REACH_JS reads it: fx, fy of the box, dx, dy."""
    fx, fy, dx, dy = (list(at or (0.5, 0.5)) + [0.0, 0.0])[:4]
    return {"fx": fx, "fy": fy, "dx": dx, "dy": dy}


def tooltip_spec(tooltip) -> dict | None:
    """A step's tooltip from what a scene names: none (False), the target's
    data-tooltip (True) or text the tooltip holds (a string)."""
    if isinstance(tooltip, str):
        return {"says": tooltip}
    return {} if tooltip else None


def wait_spec(wait) -> dict | None:
    """A step's wait from what a scene names: a check's name, (name, args) or
    the spec itself."""
    if wait is None:
        return None
    if isinstance(wait, str):
        return {"check": wait, "args": {}}
    if isinstance(wait, (tuple, list)):
        return {"check": wait[0], "args": dict(wait[1]) if len(wait) > 1 else {}}
    return dict(wait)


def normalized(text: str | None) -> str:
    return " ".join((text or "").split())


def monaco_keys(text: str) -> str:
    """The keys that type *text* into a code editor: nothing after a line
    break but the line's own text, since Monaco indents the new line itself
    (probe_monaco.py's adjusted way, which gave the text exactly)."""
    first, *rest = text.split("\n")
    return "\n".join([first, *(line.lstrip(" ") for line in rest)])


def calibrate(page, pointer, size_px: tuple[int, int], scale: float) -> dict:
    """The page's CSS pixels on the screen, from where the page sees the real
    pointer at three points: scale and origin. Off camera."""
    page.evaluate(LISTEN_JS)
    seen = []
    for fx, fy in ((0.3, 0.35), (0.7, 0.65), (0.5, 0.5)):
        sx, sy = int(size_px[0] * fx), int(size_px[1] * fy)
        pointer.move(sx, sy)
        deadline = now() + 2.0
        got = None
        while now() < deadline:
            time.sleep(0.1)
            got = page.evaluate("() => window.__guidePointer")
            if got and abs(got["x"] * scale - sx) < 40 * scale and abs(got["y"] * scale - sy) < 40 * scale:
                break
        if got:
            seen.append({"screen": [sx, sy], "css": [got["x"], got["y"]]})
    out: dict = {"points": seen}
    if len(seen) < 2:
        raise TakeFailed(f"the page saw the real pointer at {len(seen)} of 3 points: {seen}")
    a, b = seen[0], seen[1]
    kx = (b["screen"][0] - a["screen"][0]) / ((b["css"][0] - a["css"][0]) or 1e-9)
    ky = (b["screen"][1] - a["screen"][1]) / ((b["css"][1] - a["css"][1]) or 1e-9)
    out["scale"] = [round(kx, 4), round(ky, 4)]
    out["origin"] = [round(a["screen"][0] - a["css"][0] * scale, 2), round(a["screen"][1] - a["css"][1] * scale, 2)]
    if abs(kx - scale) > 0.05 or abs(ky - scale) > 0.05:
        raise TakeFailed(f"the page's pixels are not {scale} screen pixels each: {out}")
    return out


class Driver:
    """One take's hand: performs steps, writes them down as it goes (when it
    records) and keeps when each part of each step happened.

    *scene* answers the named checks (``scene.check(name, page, args)``,
    truthy once the state holds); *origin* and *scale* map CSS pixels to the
    screen; *video* is whether a camera is on (a scripted camera move is
    refused then); stills go to *stills*. With *problems*, a dry take's
    (problems.Problems), a step that fails is a problem and the next one
    runs. *desktop* (desktop.Desktop) is what the hand reaches past the page
    on the same screen: Chrome's file dialog and the file window."""

    def __init__(self, page, pointer, keyboard, *, scene, mode: str, origin, scale: float,
                 css_size, video: bool, stills: Path, work: Path, problems=None, desktop=None):
        assert mode in ("record", "play"), mode
        self.page, self.pointer, self.keyboard = page, pointer, keyboard
        self.scene, self.mode = scene, mode
        self.problems = problems
        self.desktop = desktop
        #: Each file drag's watch of the screen, by its step's index, which
        #: take_scores reads the drag's image from.
        self.file_drags: dict[int, dict] = {}
        self.origin, self.scale = (float(origin[0]), float(origin[1])), float(scale)
        self.css_size, self.video = tuple(css_size), video
        self.stills, self.work = stills, work
        #: The steps as done, the action file's (when recording).
        self.steps: list[dict] = []
        #: When each step's parts happened, on the monotonic clock.
        self.records: list[dict] = []
        self.ready_at: float | None = None
        self.began: float | None = None
        self.finished: float | None = None
        self.last_hold: list[float] | None = None
        self.shots: dict[str, dict] = {}
        #: The page's scroll for one wheel notch, in CSS pixels, once a
        #: reveal has measured it.
        self.wheel_px: float | None = None

    # --- where things are -----------------------------------------------------

    def screen(self, x: float, y: float) -> tuple[float, float]:
        return self.origin[0] + x * self.scale, self.origin[1] + y * self.scale

    def css_of(self, sx: float, sy: float) -> dict:
        """A screen point in the page's CSS pixels, as resolve gives a point
        (one off the page lies outside the window's)."""
        return {"x": (sx - self.origin[0]) / self.scale, "y": (sy - self.origin[1]) / self.scale}

    def on_desktop(self, what: str):
        """The take's desktop.Desktop, for *what*, which lies past the page."""
        if self.desktop is None:
            raise TakeFailed(f"{what} lies past the page, and this take has no desktop")
        return self.desktop

    def selector_of(self, tgt: dict) -> str:
        """*tgt*'s selector, each ``%%role%%`` in it the id this take's
        checks or setup found for that role (``scene.ids``)."""
        ids = getattr(self.scene, "ids", None) or {}

        def fill(match):
            role = match.group(1)
            if role not in ids:
                raise TakeFailed(f"{tgt.get('name')}: this take has no node for {role!r} yet; it has {sorted(ids)}")
            return str(ids[role])

        return ROLE.sub(fill, tgt["selector"])

    def locator(self, tgt: dict):
        base = self.page.locator(self.selector_of(tgt))
        return base.nth(int(tgt["nth"])) if "nth" in tgt else base.first

    def spot(self, kind: str) -> dict:
        """The quietest point of the page, as the gate rests its pointer: bare
        page, or on a canvas the empty pane."""
        from . import curio_page

        if kind != "bare":
            raise TakeFailed(f"no spot called {kind!r}")
        found = self.page.evaluate(PANE_SPOT_JS, {"loud": curio_page.loud_selector(), "step": curio_page.REST_STEP,
                                                  "margin": curio_page.REST_MARGIN}) or curio_page.bare_spot(self.page)
        if not found:
            raise TakeFailed("the page has no bare spot to rest on")
        return found

    def resolve(self, tgt: dict | None, at=None) -> dict:
        """Where the pointer goes on *tgt*, in CSS pixels, read off camera. A
        target that shows no box fails the take. A part of Chrome's file
        dialog or a file in the file window is where the desktop last read
        it off the screen (desktop.Desktop.point)."""
        if not tgt:
            raise TakeFailed("a step with no target")
        if "spot" in tgt:
            found = self.spot(tgt["spot"])
            return {"x": found["x"], "y": found["y"], "box": None, "inside": False, "spot": found}
        if "dialog" in tgt or "file" in tgt:
            sx, sy = self.on_desktop(tgt.get("name") or "a target").point(tgt)
            return {**self.css_of(sx, sy), "box": None, "screen": [sx, sy]}
        loc = self.locator(tgt)
        try:
            loc.wait_for(state="visible", timeout=RESOLVE_LIMIT_MS)
        except Exception as exc:
            raise TakeFailed(f"{tgt['name']} ({tgt['selector']}) shows no box: {exc!r}"[:600]) from None
        if "nth" not in tgt:
            count = self.page.locator(self.selector_of(tgt)).count()
            if count > 1:
                raise TakeFailed(f"{tgt['name']} ({tgt['selector']}) matches {count} elements, not one")
        fx, fy, dx, dy = (list(at or (0.5, 0.5)) + [0.0, 0.0])[:4]
        got = loc.evaluate(RESOLVE_JS, {"fx": fx, "fy": fy, "dx": dx, "dy": dy})
        if not got["visible"]:
            raise TakeFailed(f"{tgt['name']} ({tgt['selector']}) has an empty box: {got['box']}")
        if not got["inView"]:
            raise TakeFailed(f"{tgt['name']}: the point ({got['x']:.0f}, {got['y']:.0f}) is outside the window")
        return got

    # --- timing -------------------------------------------------------------

    def _open(self, rec: dict) -> float:
        """The step's turn: once the step before has held its result."""
        if self.ready_at is not None:
            sleep_until(self.ready_at)
        t = now()
        if len(self.records) >= 2 and self.records[-2].get("end") is None:
            self.records[-2]["end"] = t
        rec["began"] = t
        return t

    def _close(self, step: dict, rec: dict, done: float) -> None:
        self.ready_at = done + float(step.get("hold") or 0.0)
        rec["ready"] = self.ready_at

    def begin(self, hold: float = HOLD_FIRST) -> float:
        """The camera is on: the first frame holds *hold* seconds."""
        self.began = now()
        self.ready_at = self.began + hold
        return self.began

    def finish(self, hold: float = HOLD_LAST, during=None) -> float:
        """The last step's result held, then the last frame *hold* seconds;
        *during(label)* runs while it holds."""
        if self.ready_at is not None:
            sleep_until(self.ready_at)
        t = now()
        if self.records and self.records[-1].get("end") is None:
            self.records[-1]["end"] = t
        self.last_hold = [t, t + hold]
        if during is not None:
            sleep_until(t + min(0.4, hold / 3))
            during("last")
        sleep_until(t + hold)
        self.finished = now()
        return self.finished

    def shot(self, label: str, path: Path) -> dict:
        """A 2x screenshot of the page now (no X cursor in it), and when."""
        t0 = now()
        self.page.screenshot(path=str(path), scale="device", caret="initial")
        info = {"file": str(path), "at": [t0, now()], "pointer": list(self.pointer.position())}
        self.shots[label] = info
        return info

    # --- the parts of a step ---------------------------------------------------

    def _glide_to(self, point: dict, seconds: float, rec: dict, key: str = "glide") -> tuple[float, float]:
        sx, sy = self.screen(point["x"], point["y"])
        start = self.pointer.position()
        if seconds <= 0:
            self.pointer.move(sx, sy)
            t = now()
            rec["marks"][key] = [t, t]
            return sx, sy
        t0, t1 = self.pointer.glide(eased_line(start, (sx, sy)), seconds)
        rec["marks"][key] = [t0, t1]
        return sx, sy

    def _distance_css(self, point: dict) -> float:
        sx, sy = self.screen(point["x"], point["y"])
        px, py = self.pointer.position()
        return math.hypot(sx - px, sy - py) / self.scale

    def _approach(self, step: dict, rec: dict) -> dict:
        """Find the target (while the step before holds), wait for the step's
        turn, glide there and rest."""
        point = self.resolve(step.get("target"), step.get("at"))
        self._open(rec)
        if self.mode == "record":
            step["glide"] = glide_seconds(self._distance_css(point))
            step.setdefault("rest", REST)
        self._glide_to(point, float(step["glide"]), rec)
        rec["start"] = rec["marks"]["glide"][0]
        sleep_until(rec["marks"]["glide"][1] + float(step.get("rest", REST)))
        self._on_target(step, point)
        rec["point_css"] = [round(point["x"], 2), round(point["y"], 2)]
        return point

    def _on_target(self, step: dict, point: dict) -> None:
        """The real pointer is on the target, not on something over it. A
        target off the page has no element to read; the step's wait reads
        what its click did."""
        tgt = step.get("target") or {}
        if "selector" not in tgt or not point.get("inside"):
            return
        seen = self.locator(tgt).evaluate(HOVERED_JS)
        if not seen["hovered"]:
            raise TakeFailed(f"{step.get('name')}: the pointer is on {seen['there']}, not on {tgt['name']} "
                             f"({tgt['selector']})")

    def _arrived(self, step: dict, rec: dict, point: dict) -> None:
        """In a dry take, the soft checks of the target the pointer rests on,
        its tooltip waited for, before the press (problems.Problems.arrived)."""
        if self.problems is not None:
            self.problems.arrived(self, step, rec, point)

    def _icon_only(self, step: dict) -> None:
        """In a recording, a target with no text of its own and a
        data-tooltip (an icon-only control) is named by Curio's tooltip
        before it is pressed: the step waits for it, as if the scene had
        asked. Its selector must then be CSS that finds it first, which is
        how the tooltip's target is read."""
        tgt = step.get("target") or {}
        if self.mode != "record" or step.get("tooltip") is not None or "selector" not in tgt:
            return
        label = self.locator(tgt).evaluate(LABEL_JS)
        if not (label.get("tooltip") or "").strip() or label.get("text"):
            return
        selector = self.selector_of(tgt)
        if "nth" in tgt or self.page.evaluate(CSS_COUNT_JS, selector) != 1:
            raise TakeFailed(f"{step.get('name')}: {tgt['name']} is an icon-only control, named by its tooltip, and "
                             f"its selector {tgt['selector']!r} must be CSS that finds it alone")
        step["tooltip"] = {}

    def _tooltip(self, step: dict, rec: dict) -> None:
        """Curio's tooltip names the target, once the pointer rests on it."""
        from ..utils import tooltips_on_screen

        spec = step.get("tooltip")
        if spec is None:
            return
        tgt = step["target"]
        if self.mode == "record" and not spec.get("says"):
            said = self.locator(tgt).get_attribute("data-tooltip")
            if not said:
                raise TakeFailed(f"{tgt['name']} ({tgt['selector']}) has no data-tooltip to wait for")
            spec["says"] = normalized(said)
        expected = normalized(spec["says"])
        t0 = now()
        tips: list = []
        selector = self.selector_of(tgt)
        while True:
            tips = tooltips_on_screen(self.page, selector)
            if (len(tips) == 1 and tips[0].get("target") and expected in normalized(tips[0].get("text"))
                    and tips[0].get("inBody") and not tips[0].get("inRoot") and not tips[0].get("inViewport")):
                break
            if now() - t0 > TOOLTIP_LIMIT:
                raise TakeFailed(f"{step.get('name')}: no tooltip saying {expected!r} on {tgt['name']} within "
                                 f"{TOOLTIP_LIMIT:.0f} s; on screen: {[t.get('text') for t in tips]}")
            time.sleep(POLL)
        seen = now()
        rec["marks"]["tooltip"] = [t0, seen]
        rec["tooltip"] = tips[0].get("text")
        if self.mode == "record":
            spec["seconds"] = planned(seen - t0, TOOLTIP_MARGIN)
        sleep_until(t0 + float(spec.get("seconds") or 0.0))

    def _check(self, name: str, args: dict):
        if name in BUILTIN_CHECKS:
            return BUILTIN_CHECKS[name](self.page, args, self)
        return self.scene.check(name, self.page, args)

    def _wait(self, step: dict, rec: dict, read=None) -> float:
        """The step's named check, read until it holds; returns when the
        result starts to hold: no sooner than planned, except after a cut. A
        check that raises TakeFailed has seen what cannot change, such as a
        node's run ended in an error, and ends the take at once; any other
        exception is a state not reached yet. A wait that runs out says the
        check's last answer (a NotYet says what it saw) and its last
        exception, each with the read it came from. *read*: the driver's own
        check of the step (a reveal's in_reach), read in place of the named
        one, by the same rules."""
        spec = step.get("wait")
        if not spec:
            return now()
        limit = float(spec.get("limit") or WAIT_LIMIT)
        t0 = now()
        reads, answer, problem = 0, None, None
        while True:
            reads += 1
            try:
                got = read() if read is not None else self._check(spec["check"], spec.get("args") or {})
            except TakeFailed as exc:
                raise TakeFailed(f"{step.get('name')}: {spec['check']}: {exc}") from None
            except Exception as exc:  # a read that fails is a state not yet reached
                got, problem = None, (reads, exc)
            else:
                answer = (reads, got)
            if got:
                break
            if now() - t0 > limit:
                why = []
                if answer is not None:
                    why.append(f"read {answer[0]} said {said(answer[1])[:SAID_KEPT]}")
                if problem is not None:
                    why.append(f"read {problem[0]} raised {problem[1]!r}"[:RAISED_KEPT])
                rec["last_reads"] = why
                raise TakeFailed(f"{step.get('name')}: {spec['check']} {spec.get('args') or ''} did not hold "
                                 f"within {limit:.0f} s, {reads} reads" + (f"; {'; '.join(why)}" if why else ""))
            time.sleep(POLL)
        passed = now()
        rec["marks"]["wait"] = [t0, passed]
        rec["passed"] = passed
        if isinstance(got, dict):
            rec["checked"] = got
        if self.mode == "record":
            took = passed - t0
            if step["kind"] == "cut" or took > CUT_OVER:
                spec["cut"] = True
            spec["seconds"] = round(took, 3) if spec.get("cut") else planned(took, WAIT_MARGIN)
        if spec.get("cut"):
            rec["cut"] = True
            return passed
        plan = t0 + float(spec.get("seconds") or 0.0)
        rec["planned_passed"] = plan
        sleep_until(plan)
        return max(passed, plan)

    def _press(self, step: dict, rec: dict, point: dict) -> None:
        # Off camera, the instant before the press: the real pointer is on the
        # target, so the click lands where it is meant to.
        self._on_target(step, point)
        presses: list[tuple[float, float]] = []
        for _ in range(max(int(step.get("clicks") or 1), 1)):
            if presses:
                sleep_until(presses[-1][1] + MULTI_CLICK_GAP)
            t = self.pointer.press(1)
            sleep_until(t + float(step.get("press", CLICK_PRESS)))
            presses.append((t, self.pointer.release(1)))
        rec["marks"]["press"] = [presses[0][0], presses[-1][1]]
        rec["acted"] = presses[0][0]

    # --- the steps ---------------------------------------------------------------

    def perform(self, step: dict) -> dict:
        """Do one step; in a recording, *step* is filled in with what was
        measured and kept as the action file's. In a dry take, a step that
        fails is a problem and returns, so the scene's next step runs
        (problems.Problems.failed, which ends the scene at the third failed
        step in a row); one that passes gets the soft checks."""
        kind = step.get("kind")
        if kind not in KINDS:
            raise TakeFailed(f"no step kind {kind!r}")
        if self.problems is not None:
            self.problems.before(self, step)
        rec = {"index": len(self.records), "kind": kind, "name": step.get("name"), "marks": {}}
        self.records.append(rec)
        if self.mode == "record":
            self.steps.append(step)
        try:
            getattr(self, f"_do_{kind}")(step, rec)
        except Exception as exc:
            rec["error"] = repr(exc)[:2000]
            if self.problems is None:
                raise
            self.problems.failed(self, step, rec, exc)
            return rec
        if self.problems is not None:
            self.problems.passed(self, step, rec)
        return rec

    def play(self, steps: list[dict]) -> None:
        for step in steps:
            self.perform(copy.deepcopy(step))

    def _do_move(self, step, rec):
        point = self._approach(step, rec)
        self._icon_only(step)
        self._tooltip(step, rec)
        self._arrived(step, rec, point)
        self._close(step, rec, self._wait(step, rec))

    def _do_click(self, step, rec):
        point = self._approach(step, rec)
        self._icon_only(step)
        self._tooltip(step, rec)
        self._arrived(step, rec, point)
        self._press(step, rec, point)
        self._close(step, rec, self._wait(step, rec))

    def _do_drag(self, step, rec):
        how = step.get("how", "pointer")
        if how == "file":
            self._file_drag(step, rec)
            return
        point = self.resolve(step.get("target"), step.get("at"))
        drop = self.resolve(step.get("drop"), step.get("drop_at"))
        template = None
        if how == "dnd":
            # The source as the page shows it, for the drag image's score.
            template = self.work / f"drag-{rec['index']}-source.png"
            self.locator(step["target"]).screenshot(path=str(template), scale="device", caret="initial")
        self._open(rec)
        if self.mode == "record":
            step["glide"] = glide_seconds(self._distance_css(point))
            step.setdefault("rest", REST)
            step.setdefault("press_hold", PRESS_HOLD)
            step.setdefault("settle", DRAG_SETTLE)
        self._glide_to(point, float(step["glide"]), rec)
        rec["start"] = rec["marks"]["glide"][0]
        sleep_until(rec["marks"]["glide"][1] + float(step.get("rest", REST)))
        self._on_target(step, point)
        # An icon-only source is named by its tooltip before the press,
        # which hides it.
        self._icon_only(step)
        self._tooltip(step, rec)
        self._arrived(step, rec, point)
        self._on_target(step, point)
        sx, sy = self.screen(point["x"], point["y"])
        ex, ey = self.screen(drop["x"], drop["y"])
        if self.mode == "record":
            step["drag_glide"] = glide_seconds(math.hypot(ex - sx, ey - sy) / self.scale, DRAG_SECONDS)
        # Keys held through the drag (Shift for a selection box) go down
        # before the press and up after the release, whatever happens between.
        keys = [str(name) for name in step.get("keys") or []]
        held = None
        try:
            if keys:
                held = self.keyboard.down(*keys)
                rec["marks"]["keys"] = [held, held]
                sleep_until(held + KEY_LEAD)
            t_press = self.pointer.press(1)
            rec["acted"] = t_press
            sleep_until(t_press + float(step.get("press_hold", PRESS_HOLD)))
            t0, t1 = self.pointer.glide(eased_line((sx, sy), (ex, ey)), float(step["drag_glide"]))
            rec["marks"]["drag_glide"] = [t0, t1]
            sleep_until(t1 + float(step.get("settle", DRAG_SETTLE)))
            t_release = self.pointer.release(1)
        finally:
            if held is not None:
                rec["marks"]["keys"] = [held, self.keyboard.up(*keys)]
        rec["released"] = t_release
        rec["marks"]["drag"] = [t_press, t_release]
        box = point.get("box") or {}
        rec["drag"] = {"how": how, "from": [sx, sy], "to": [ex, ey],
                       "source_px": [box.get("x", 0) * self.scale + self.origin[0],
                                     box.get("y", 0) * self.scale + self.origin[1],
                                     box.get("width", 0) * self.scale, box.get("height", 0) * self.scale],
                       "template": str(template) if template else None}
        self._close(step, rec, self._wait(step, rec))

    def _file_drag(self, step, rec):
        """A file carried from the file window onto the page, as
        probe_file_window.py carries it: the window shown over the page, as
        a window manager raises a window; the pointer to the file's icon; the
        screen grabbed there without the cursor (what the drag's image is
        read against); the press, the moves past GTK's drag threshold, the
        glide to the drop, the release. A second connection to the display
        logs the drag image's window, the pointer and the cursor from before
        the window shows to FILE_WATCHED_AFTER past the release
        (xsession.WindowWatch), which take_scores reads (file_drags). Then
        the window goes back under the page, as a window manager puts it when
        the page is clicked, and the keyboard back to Chrome."""
        desk = self.on_desktop("the file window")
        tgt = step.get("target") or {}
        drop = self.resolve(step.get("drop"), step.get("drop_at"))
        ex, ey = self.screen(drop["x"], drop["y"])
        wx, wy, ww, wh = desk.files_rect()
        clear = FILE_DROP_CLEAR_PX
        if wx - clear <= ex <= wx + ww + clear and wy - clear <= ey <= wy + wh + clear:
            raise TakeFailed(f"{step.get('name')}: the drop ({ex:.0f}, {ey:.0f}) is within {clear} px of the file "
                             f"window {[wx, wy, ww, wh]}")
        self._open(rec)
        if self.mode == "record":
            step.setdefault("shown", FILES_SHOWN)
            step.setdefault("rest", REST)
            step.setdefault("drag_glide", FILE_DRAG_SECONDS)
            step.setdefault("settle", FILE_SETTLE)
        result: dict = {"item": {"box": desk.file_box(tgt.get("file"))}}
        watch, done = None, False
        try:
            watch = desk.watch()
            shown = desk.show_files()
            rec["start"] = shown
            rec["marks"]["shown"] = [shown, shown]
            sleep_until(shown + float(step["shown"]))
            sx, sy = desk.point(tgt)
            point = self.css_of(sx, sy)
            if self.mode == "record":
                step["glide"] = glide_seconds(self._distance_css(point))
            self._glide_to(point, float(step["glide"]), rec)
            sleep_until(rec["marks"]["glide"][1] + float(step["rest"]))
            grabbed = now()
            result["reference_png"] = str(desk.grab(self.work / f"drag-{rec['index']}-reference.png"))
            if self.mode == "record":
                step["grab"] = planned(now() - grabbed, WAIT_MARGIN)
            sleep_until(grabbed + float(step.get("grab") or 0.0))
            t_press = self.pointer.press(1)
            result["press"] = rec["acted"] = t_press
            # Past GTK's drag threshold, as a hand starts a drag.
            for k in range(1, THRESHOLD_MOVES + 1):
                sleep_until(t_press + k * THRESHOLD_SECONDS)
                self.pointer.move(sx + THRESHOLD_STEP[0] * k, sy + THRESHOLD_STEP[1] * k)
            lifted = (sx + THRESHOLD_STEP[0] * THRESHOLD_MOVES, sy + THRESHOLD_STEP[1] * THRESHOLD_MOVES)
            t0, t1 = self.pointer.glide(eased_line(lifted, (ex, ey)), float(step["drag_glide"]))
            rec["marks"]["drag_glide"] = [t0, t1]
            sleep_until(t1 + float(step["settle"]))
            t_release = self.pointer.release(1)
            result["release"] = rec["released"] = t_release
            rec["marks"]["drag"] = [t_press, t_release]
            sleep_until(t_release + FILE_WATCHED_AFTER)
            done = True
        finally:
            if watch is not None:
                watch.stop()
                result.update(window_log=watch.log, watch_pointer=watch.pointer, watch_cursor=watch.cursor,
                              watch_error=watch.error, watch_cursor_error=watch.cursor_error)
            try:
                hidden = desk.hide_files()
                rec["marks"]["hidden"] = [hidden, hidden]
            except Exception as exc:
                if done:
                    raise TakeFailed(f"{step.get('name')}: the file window stays over the page: {exc!r}") from None
                # The drag's own failure is what the step says; this is kept beside it.
                rec["hide_error"] = repr(exc)[:300]
        self.file_drags[rec["index"]] = {"result": result, "watch": watch}
        rec["drag"] = {"how": "file", "from": [sx, sy], "to": [ex, ey], "source_px": result["item"]["box"],
                       "template": None}
        self._close(step, rec, self._wait(step, rec))

    def _do_key(self, step, rec):
        """X keysyms pressed together and released where the keyboard is
        (Delete, with a connection selected): never Enter or Escape."""
        names = [str(name) for name in step.get("keys") or []]
        if not names:
            raise TakeFailed(f"{step.get('name')}: a key step names no key")
        if any(name in REFUSED_KEYS for name in names):
            raise TakeFailed(f"{step.get('name')}: Enter and Escape are keys, and a take clicks instead")
        self._open(rec)
        t0 = now()
        t1 = self.keyboard.chord(*names)
        rec["start"], rec["acted"] = t0, t0
        rec["marks"]["key"] = [t0, t1]
        self._close(step, rec, self._wait(step, rec))

    def _do_follow(self, step, rec):
        """The tab the step before's click opened (a link to a new tab)
        becomes the driver's page, by the step's own wait (_followed): no
        input of its own."""
        was = self.page.evaluate(WINDOW_JS)
        rec["start"] = self._open(rec)
        done = self._wait(step, rec, read=lambda: self._followed(step, was))
        rec["followed"] = rec.get("checked")
        self._close(step, rec, done)

    def _followed(self, step: dict, was: dict):
        """A follow's check: the newest tab besides the page whose path
        starts with the step's *path*, loaded and shown (Chrome's kiosk
        window shows its newest tab) in the window the page showed in; the
        driver's page from then on. Else what keeps it."""
        path = step["path"]
        pages = self.page.context.pages
        tabs = [p for p in pages if p is not self.page and urlsplit(p.url or "").path.startswith(path)]
        if not tabs:
            return NotYet(f"no tab at {path}: {[p.url for p in pages]}")
        seen = tabs[-1].evaluate(WINDOW_JS)
        if seen.get("ready") != "complete" or seen.get("visibility") != "visible":
            return NotYet(f"the tab at {path} reads {seen}")
        moved = {key: [was.get(key), seen.get(key)] for key in SAME_WINDOW if was.get(key) != seen.get(key)}
        if moved:
            raise TakeFailed(f"the tab at {path} shows elsewhere than the page did: {moved}")
        self.page = tabs[-1]
        return {"url": tabs[-1].url, "window": seen}

    def _do_type(self, step, rec):
        keys = step.get("keys", step.get("text") or "")
        # Return breaks the lines of code typed into a code editor; anywhere
        # else Enter and Escape are keys, and a take clicks instead.
        refused = "\r\x1b" if step.get("code") else "\n\r\x1b"
        if any(ch in keys for ch in refused):
            raise TakeFailed(f"{step.get('name')}: Enter and Escape are keys, and a take clicks instead")
        self._open(rec)
        t0, t1 = self.keyboard.type(keys, rate=float(step.get("rate", TYPE_RATE)))
        rec["start"], rec["acted"] = t0, t0
        rec["marks"]["type"] = [t0, t1]
        self._close(step, rec, self._wait(step, rec))

    def _do_scroll(self, step, rec):
        self._approach(step, rec)
        ticks = int(step.get("ticks") or 1)
        button = 4 if step.get("direction") == "up" else 5
        if self.mode == "record" and not step.get("seconds"):
            screens = ticks * WHEEL_NOTCH_CSS / self.css_size[1]
            step["seconds"] = planned(max(SCROLL_SECONDS_PER_SCREEN * screens, 0.2), 0.0)
        seconds = float(step["seconds"])
        t0 = now()
        for k in range(ticks):
            sleep_until(t0 + k * seconds / max(ticks, 1))
            self.pointer.press(button)
            self.pointer.release(button)
        rec["acted"] = t0
        rec["marks"]["scroll"] = [t0, now()]
        sleep_until(t0 + seconds)
        self._close(step, rec, self._wait(step, rec))

    def _do_reveal(self, step, rec):
        """The target's point brought into its list's view: the pointer
        glides onto the list itself (rest_at), rests, and the wheel turns
        *ticks* times over *seconds*, every tick on its beat from the first;
        then in_reach. A recording counts the ticks: the scroll that brings
        the point to the middle of the list's visible part (as far as the
        list scrolls: then enough to reach its end), over the wheel's step,
        measured from the first tick's wheel event."""
        from . import curio_page

        tgt = step.get("target") or {}
        loc = self.locator(tgt)
        try:
            loc.wait_for(state="attached", timeout=RESOLVE_LIMIT_MS)
        except Exception as exc:
            raise TakeFailed(f"{tgt.get('name')} ({tgt.get('selector')}) is not on the page: {exc!r}"[:600]) from None
        args = {**aim_of(step.get("at")), "scan": self.mode == "record", "loud": curio_page.loud_selector(),
                "probe": None}
        reach = loc.evaluate(REACH_JS, args)
        if not reach.get("list"):
            raise TakeFailed(f"{step.get('name')}: {tgt.get('name')} is in no list that scrolls: {reach}")
        view = reach["view"]
        if self.mode == "record":
            if abs(reach["delta"]) < 0.5:
                raise TakeFailed(f"{step.get('name')}: its list {reach['list']} scrolls no farther, its point "
                                 f"({reach['x']:.0f}, {reach['y']:.0f}) outside its view {view}")
            if not reach.get("rest"):
                raise TakeFailed(f"{step.get('name')}: no point of its list {reach['list']} rests the pointer on the "
                                 f"list, out of anything loud; sampled {reach.get('sampled')}")
            step["rest_at"] = [round(reach["rest"]["x"] - view["x"], 1), round(reach["rest"]["y"] - view["y"], 1)]
        point = {"x": view["x"] + float(step["rest_at"][0]), "y": view["y"] + float(step["rest_at"][1])}
        scrolled = rec["scrolled"] = {"list": reach["list"], "view": view, "range": reach["range"],
                                      "point": [round(reach["x"], 1), round(reach["y"], 1)],
                                      "rest": reach.get("rest") or point}
        self.page.evaluate(WHEEL_WATCH_JS)
        self._open(rec)
        if self.mode == "record":
            step["glide"] = glide_seconds(self._distance_css(point))
            step.setdefault("rest", REST)
        self._glide_to(point, float(step["glide"]), rec)
        rec["start"] = rec["marks"]["glide"][0]
        sleep_until(rec["marks"]["glide"][1] + float(step.get("rest", REST)))
        # Off camera, before the first tick: the pointer is on the list, so
        # the wheel scrolls it.
        look = loc.evaluate(REACH_JS, {**args, "scan": False, "probe": point})
        probe = look.get("probe") or {}
        if not probe.get("onList"):
            raise TakeFailed(f"{step.get('name')}: the pointer rests on {probe.get('on')} at ({point['x']:.0f}, "
                             f"{point['y']:.0f}), where the wheel does not scroll its list {reach['list']}")
        scrolled.update(before=look["top"], delta=round(look["delta"], 1), clamped=look["clamped"])
        if self.mode == "record":
            step["direction"] = "down" if look["delta"] >= 0 else "up"
        button = 4 if step.get("direction") == "up" else 5
        t0 = self._tick(button)
        if self.mode == "record":
            px, how = self._wheel_step()
            distance = abs(look["delta"])
            count = math.ceil(distance / px - 1e-9) if look["clamped"] else round(distance / px)
            step["ticks"] = max(1, int(count))
            beat = min(max(SCROLL_SECONDS_PER_SCREEN * px / max(view["h"], 1.0), TICK_SECONDS[0]), TICK_SECONDS[1])
            step["seconds"] = round(beat * step["ticks"], 3)
            step["px_per_tick"] = round(px, 2)
            scrolled["wheel_step"] = {"px": round(px, 2), "how": how}
        ticks, seconds = int(step["ticks"]), float(step["seconds"])
        for k in range(1, ticks):
            sleep_until(t0 + k * seconds / ticks)
            self._tick(button)
        rec["acted"] = t0
        rec["marks"]["scroll"] = [t0, now()]
        scrolled["ticks"] = ticks
        sleep_until(t0 + seconds)
        try:
            done = self._wait(step, rec, read=lambda: self._in_reach(step, point, scrolled))
        finally:
            scrolled["wheel"] = self._wheel_seen()
        self._close(step, rec, done)

    def _tick(self, button: int) -> float:
        """One wheel notch (X button 4 up, 5 down); when it was pressed."""
        t = self.pointer.press(button)
        self.pointer.release(button)
        return t

    def _wheel_step(self) -> tuple[float, str]:
        """The page's scroll for one wheel notch, in CSS pixels: the deltaY
        of the first wheel event a reveal's first tick made, measured once a
        take; WHEEL_NOTCH_CSS when no wheel event in pixels came."""
        if self.wheel_px is not None:
            return self.wheel_px, "measured by an earlier reveal"
        deadline = now() + WHEEL_SEEN_LIMIT
        seen = self.page.evaluate(WHEEL_SEEN_JS)
        while not seen and now() < deadline:
            time.sleep(0.01)
            seen = self.page.evaluate(WHEEL_SEEN_JS)
        first = seen[0] if seen else None
        if first and first.get("mode") == 0 and abs(first.get("dy") or 0.0) > 0.5:
            self.wheel_px = abs(float(first["dy"]))
            return self.wheel_px, "measured"
        return WHEEL_NOTCH_CSS, f"WHEEL_NOTCH_CSS, the first wheel event being {first}"

    def _wheel_seen(self) -> dict:
        """The wheel events since WHEEL_WATCH_JS, for the take's record."""
        try:
            seen = self.page.evaluate(WHEEL_SEEN_JS) or []
        except Exception as exc:  # the record notes it; the step's outcome stands
            return {"error": repr(exc)[:200]}
        return {"events": len(seen), "dy_sum": round(sum(float(e.get("dy") or 0.0) for e in seen), 1),
                "first": seen[:3]}

    def _in_reach(self, step: dict, point: dict, scrolled: dict):
        """A reveal's check: the target's point in its list's visible part
        and on the target, the list at rest (two reads REACH_GAP_MS apart
        agree); else what keeps it, with the pointer's place."""
        got = self.locator(step["target"]).evaluate(
            IN_REACH_JS, {**aim_of(step.get("at")), "scan": False, "loud": "", "probe": point, "gap": REACH_GAP_MS},
            timeout=2000)
        a, b = got["a"], got["b"]
        if not b.get("list"):
            return NotYet(f"its point ({b['x']:.0f}, {b['y']:.0f}) is in no list that scrolls")
        scrolled["after"] = b["top"]
        view = b["view"]
        where = (f"its point ({b['x']:.0f}, {b['y']:.0f}), the list's view y {view['y']:.0f} to "
                 f"{view['y'] + view['h']:.0f}, on {b['there']}; scrollTop {b['top']:.0f}, "
                 f"{scrolled.get('before')} before the wheel; the pointer on {(b.get('probe') or {}).get('on')}")
        if abs(a["top"] - b["top"]) > 0.5 or abs(a["y"] - b["y"]) > 0.5:
            return NotYet(f"the list still moves (scrollTop {a['top']:.0f}, then {b['top']:.0f}): {where}")
        if not b["inside"]:
            return NotYet(f"its point is outside the list's view: {where}")
        if not b["hits"]:
            return NotYet(f"its point is not on it: {where}")
        return {"top": b["top"], "point": [round(b["x"], 1), round(b["y"], 1)], "view": view}

    def _reveal_first(self, tgt: dict, at) -> None:
        """In a recording, a target whose point lies beside its list's
        visible part (above or below it), and so not on the target, is
        brought into view first, by a reveal of its own, which a play does
        again as recorded. A target its point is on stays as it is, and so
        does one off the page."""
        if self.mode != "record" or not tgt or "selector" not in tgt:
            return
        loc = self.locator(tgt)
        try:
            loc.wait_for(state="attached", timeout=RESOLVE_LIMIT_MS)
            reach = loc.evaluate(REACH_JS, {**aim_of(at), "scan": False, "loud": "", "probe": None})
        except Exception:  # the step's own resolve says what is wrong with its target
            return
        if reach.get("list") and reach.get("out") and not reach.get("hits"):
            rec = self.reveal(tgt, at=at)
            if self.problems is not None:
                self.problems.reveal_added(self, rec, tgt)

    def _do_wait(self, step, rec):
        rec["start"] = self._open(rec)
        self._close(step, rec, self._wait(step, rec))

    def _do_cut(self, step, rec):
        step.setdefault("wait", {"check": "nothing", "args": {}})
        step["wait"]["cut"] = True
        rec["start"] = self._open(rec)
        self._close(step, rec, self._wait(step, rec))

    def _do_still(self, step, rec):
        rec["start"] = self._open(rec)
        self._wait(step, rec)
        still = step["still"]
        path = self.stills / f"{still['name']}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        t0 = now()
        self.page.screenshot(path=str(path), scale="device", caret="initial")
        t1 = now()
        boxes = self.page.evaluate(BOXES_JS, still.get("boxes") or {})
        (self.stills / f"{still['name']}.json").write_text(json.dumps(boxes, indent=2) + "\n")
        rec["acted"] = t0
        rec["marks"]["still"] = [t0, t1]
        rec["still"] = {"file": path.name, "boxes": boxes}
        missing = [key for key, box in boxes.items() if not box]
        if missing:
            raise TakeFailed(f"{step.get('name')}: the still frames no {missing}")
        # A screenshot takes as long as it takes: planned, as a wait is.
        if self.mode == "record":
            still["seconds"] = planned(now() - t0, WAIT_MARGIN)
        self._close(step, rec, max(now(), t0 + float(still.get("seconds") or 0.0)))

    def _do_fit(self, step, rec):
        if step.get("target"):
            # On camera, the app's own fit control, clicked.
            self._do_click(step, rec)
            return
        if self.video:
            raise TakeFailed(f"{step.get('name')}: a camera move on camera is the app's fit control, clicked")
        rec["start"] = self._open(rec)
        seconds = float(step.get("seconds") or FIT_SECONDS)
        step["seconds"] = seconds
        t0 = now()
        said = self.page.evaluate(FIT_JS, {**step["fit"], "duration": int(seconds * 1000)})
        if said.get("error"):
            raise TakeFailed(f"{step.get('name')}: {said['error']}")
        rec["acted"] = t0
        rec["marks"]["fit"] = [t0, t0 + seconds]
        sleep_until(t0 + seconds)
        self._close(step, rec, self._wait(step, rec))

    # --- what a scene's code calls ----------------------------------------------

    def move(self, tgt: dict, *, name: str | None = None, at=(0.5, 0.5), tooltip: bool | str = False,
             wait=None, hold: float = HOLD_RESULT) -> dict:
        """*tooltip*: wait for Curio's tooltip on the target, saying its
        data-tooltip (True) or text that holds *tooltip* (a string)."""
        self._reveal_first(tgt, at)
        return self.perform({"kind": "move", "name": name or f"rest on {tgt['name']}", "target": tgt,
                             "at": list(at), "tooltip": tooltip_spec(tooltip), "wait": wait_spec(wait),
                             "hold": hold})

    def click(self, tgt: dict, *, name: str | None = None, at=(0.5, 0.5), tooltip: bool | str = False,
              clicks: int = 1, wait=None, hold: float = HOLD_RESULT) -> dict:
        """*clicks*: 3 selects the whole text of the field clicked, which
        what is typed next replaces."""
        self._reveal_first(tgt, at)
        step = {"kind": "click", "name": name or f"click {tgt['name']}", "target": tgt, "at": list(at),
                "tooltip": tooltip_spec(tooltip), "press": CLICK_PRESS, "wait": wait_spec(wait), "hold": hold}
        if clicks != 1:
            step["clicks"] = int(clicks)
        return self.perform(step)

    def drag(self, source: dict, drop: dict, *, name: str | None = None, at=(0.5, 0.5), drop_at=(0.5, 0.5),
             how: str = "pointer", keys=(), tooltip: bool | str = False, wait=None,
             hold: float = HOLD_RESULT) -> dict:
        """*keys*: X keysyms held from before the press to after the
        release (Shift_L, for the canvas's selection box)."""
        self._reveal_first(source, at)
        step = {"kind": "drag", "name": name or f"drag {source['name']} to {drop['name']}", "target": source,
                "at": list(at), "drop": drop, "drop_at": list(drop_at), "how": how,
                "tooltip": tooltip_spec(tooltip), "wait": wait_spec(wait), "hold": hold}
        if keys:
            step["keys"] = list(keys)
        return self.perform(step)

    def drag_file(self, file_name: str, drop: dict, *, name: str | None = None, drop_at=(0.5, 0.5), wait=None,
                  hold: float = HOLD_RESULT) -> dict:
        """The file *file_name* carried from the file window the scene's
        setup opened (desktop.Desktop.open_files) onto *drop* (_file_drag)."""
        return self.perform({"kind": "drag", "how": "file",
                             "name": name or f"drag {file_name} from the file window to {drop['name']}",
                             "target": {"file": file_name, "name": f"{file_name} in the file window"},
                             "drop": drop, "drop_at": list(drop_at), "wait": wait_spec(wait), "hold": hold})

    def choose_file(self, place: str, file_name: str, *, name: str | None = None, wait=None,
                    hold: float = HOLD_RESULT) -> dict:
        """In Chrome's file dialog, which the step before opened and waited
        for (the builtin check dialog_open), the folder *place* clicked in
        its places, then the one file it lists, *file_name*, then Open, each
        read off the screen by the wait before it; then the page's own check
        *wait* (its name *name*)."""
        self.click({"dialog": "place", "place": place, "name": f"{place} in the file dialog's places"},
                   name=f"open {place} in the file dialog",
                   wait={"check": "dialog_in", "args": {"place": place, "rows": 1}, "limit": DIALOG_LIMIT})
        self.click({"dialog": "row", "row": 0, "name": f"{file_name} in {place}"}, name=f"choose {file_name}",
                   wait={"check": "dialog_row_selected", "args": {"row": 0}, "limit": DIALOG_LIMIT})
        self.click({"dialog": "open", "name": "the file dialog's Open"}, name="Open",
                   wait={"check": "dialog_closed", "args": {}, "limit": DIALOG_LIMIT}, hold=0.0)
        return self.perform({"kind": "wait", "name": name or f"{file_name} opened", "wait": wait_spec(wait),
                             "hold": hold})

    def key(self, *keys: str, name: str | None = None, wait=None, hold: float = HOLD_RESULT) -> dict:
        """X keysyms *keys* pressed together and released (Delete)."""
        return self.perform({"kind": "key", "name": name or f"press {'+'.join(keys)}", "keys": list(keys),
                             "wait": wait_spec(wait), "hold": hold})

    def follow(self, path: str, *, name: str | None = None, hold: float = 0.0) -> dict:
        """The tab a link opened, at *path* (its start), the driver's page
        from now on (_do_follow)."""
        return self.perform({"kind": "follow", "name": name or f"the tab at {path}", "path": path,
                             "wait": {"check": "followed", "args": {"path": path}, "limit": FOLLOW_LIMIT},
                             "hold": hold})

    def type(self, text: str, *, name: str | None = None, rate: float = TYPE_RATE, code: bool = False,
             wait=None, hold: float = HOLD_RESULT) -> dict:
        """*text* typed with real keys where the caret is. *code*: into a code
        editor, Return between its lines, each line's indentation left to
        Monaco (monaco_keys); a wait then reads the editor's text."""
        step = {"kind": "type", "name": name or f"type {text!r}", "text": text, "rate": rate,
                "wait": wait_spec(wait), "hold": hold}
        if code:
            step.update(code=True, keys=monaco_keys(text))
        return self.perform(step)

    def prompt(self, text: str, send: dict, *, name: str | None = None, wait=None,
               hold: float = HOLD_OPENED) -> dict:
        """A prompt typed where the caret is, left on screen HOLD_PROMPT, then
        sent with a click on *send*."""
        self.type(text, name=f"type the prompt {text!r}", hold=HOLD_PROMPT)
        return self.click(send, name=name or f"send with {send['name']}", wait=wait, hold=hold)

    def scroll(self, tgt: dict, ticks: int, *, name: str | None = None, direction: str = "down",
               at=(0.5, 0.5), wait=None, hold: float = HOLD_RESULT) -> dict:
        return self.perform({"kind": "scroll", "name": name or f"scroll {tgt['name']} {direction}",
                             "target": tgt, "at": list(at), "ticks": int(ticks), "direction": direction,
                             "wait": wait_spec(wait), "hold": hold})

    def reveal(self, tgt: dict, *, at=(0.5, 0.5), name: str | None = None, hold: float = HOLD_REVEAL) -> dict:
        """*tgt*'s point (*at*) brought into view: the wheel turned over the
        list it scrolls in, the pointer resting on the list itself, until the
        point is on the target in the list's visible part (_do_reveal)."""
        return self.perform({"kind": "reveal", "name": name or f"bring {tgt['name']} into view", "target": tgt,
                             "at": list(at), "wait": {"check": "in_reach", "args": {}, "limit": REVEAL_LIMIT},
                             "hold": hold})

    def wait(self, check: str, *, name: str | None = None, args: dict | None = None, hold: float = 0.0,
             limit: float = WAIT_LIMIT) -> dict:
        return self.perform({"kind": "wait", "name": name or f"wait for {check}",
                             "wait": {"check": check, "args": args or {}, "limit": limit}, "hold": hold})

    def cut(self, check: str, *, name: str | None = None, args: dict | None = None, hold: float = 0.0,
            limit: float = WAIT_LIMIT) -> dict:
        return self.perform({"kind": "cut", "name": name or f"cut while {check}",
                             "wait": {"check": check, "args": args or {}, "limit": limit, "cut": True},
                             "hold": hold})

    def still(self, still_name: str, boxes: dict, *, name: str | None = None, wait=None,
              hold: float = 0.0) -> dict:
        return self.perform({"kind": "still", "name": name or f"still {still_name}",
                             "still": {"name": still_name, "boxes": boxes}, "wait": wait_spec(wait),
                             "hold": hold})

    def fit(self, spec: dict, *, name: str | None = None, seconds: float = FIT_SECONDS,
            wait="viewport_settled", hold: float = HOLD_RESULT) -> dict:
        return self.perform({"kind": "fit", "name": name or f"fit {spec}", "fit": spec, "seconds": seconds,
                             "wait": wait_spec(wait), "hold": hold})

    def hold(self, seconds: float) -> None:
        """The step before holds its result *seconds* longer."""
        if not self.steps or self.ready_at is None:
            raise TakeFailed("nothing to hold")
        self.steps[-1]["hold"] = round(float(self.steps[-1].get("hold") or 0.0) + seconds, 3)
        self.ready_at += seconds
        self.records[-1]["ready"] = self.ready_at


def _viewport_settled(page, args: dict, d=None):
    from ..utils.capture_waits import settled_viewport

    return settled_viewport(page, timeout_ms=int(args.get("timeout_ms", 15000))) or True


def _no_tooltip(page, args: dict, d=None):
    from ..utils import tooltips_on_screen

    tips = tooltips_on_screen(page)
    return True if tips == [] else NotYet(f"tooltips on screen: {[tip.get('text') for tip in tips]}")


def _no_toast(page, args: dict, d=None):
    """No toast on screen: a scene ends on this, since a toast that leaves
    during the last hold would be all its last frame differs by."""
    toasts = page.evaluate(TOASTS_JS)
    return True if not toasts else NotYet(f"toasts on screen: {toasts}")


def _nothing(page, args: dict, d=None):
    return True


def _gap(page, args: dict, d=None):
    """A step the recorder cannot make with real input yet (Chrome draws
    the popup it needs outside the page): it fails at once, saying what is
    missing (*what*) and the real way to make it (*real_way*), so a dry take
    notes it and goes on and a take stops there."""
    raise TakeFailed(f"GAP: {args.get('what')}; the real way: {args.get('real_way')}")


def _dialog_open(page, args: dict, d=None):
    """Chrome's file dialog open on the home and still, its places, its list
    and its Open button read off the screen (desktop.Desktop.dialog_open)."""
    return d.on_desktop("Chrome's file dialog").dialog_open()


def _dialog_in(page, args: dict, d=None):
    """The file dialog in the folder *place*, its list holding *rows* rows."""
    return d.on_desktop("Chrome's file dialog").dialog_in(args["place"], int(args["rows"]))


def _dialog_row_selected(page, args: dict, d=None):
    """The file dialog's row *row* selected, and its Open button whole."""
    return d.on_desktop("Chrome's file dialog").dialog_row_selected(int(args["row"]))


def _dialog_closed(page, args: dict, d=None):
    """Chrome's file dialog gone from the screen."""
    return d.on_desktop("Chrome's file dialog").dialog_closed()


#: Checks every scene has.
BUILTIN_CHECKS = {"viewport_settled": _viewport_settled, "no_tooltip": _no_tooltip, "no_toast": _no_toast,
                  "nothing": _nothing, "gap": _gap, "dialog_open": _dialog_open, "dialog_in": _dialog_in,
                  "dialog_row_selected": _dialog_row_selected, "dialog_closed": _dialog_closed}


# --- action files and the times of a take ------------------------------------------


def action_file(scene: str, css_size, scale: float, start: dict, steps: list[dict]) -> dict:
    return {"format": FORMAT, "scene": scene, "screen": {"css": list(css_size), "scale": scale},
            "start": start, "steps": steps}


def load_actions(path: Path) -> dict:
    actions = json.loads(Path(path).read_text())
    if actions.get("format") != FORMAT:
        raise TakeFailed(f"{path} is not a {FORMAT} file: {actions.get('format')!r}")
    bad = [s.get("kind") for s in actions.get("steps") or [] if s.get("kind") not in KINDS]
    if bad:
        raise TakeFailed(f"{path} has steps of no known kind: {bad}")
    return actions


def timeline(records: list[dict], began: float | None) -> list[dict]:
    """Each step's times, in seconds from its stretch's start: the take's first
    frame hold, or the end of the last cut before it. A cut's own wait, whose
    length a clip leaves out, is in neither stretch."""
    origin = began or 0.0
    stretch = 0
    rows = []
    for rec in records:
        row: dict = {"index": rec["index"], "name": rec.get("name"), "stretch": stretch}
        for key in ("start", "acted", "released"):
            if rec.get(key) is not None:
                row[key] = round(rec[key] - origin, 3)
        if rec.get("cut") and rec.get("passed") is not None:
            origin = rec["passed"]
            stretch += 1
            row["cut"] = True
        elif rec.get("passed") is not None:
            row["passed"] = round(rec["passed"] - origin, 3)
        if rec.get("end") is not None:
            row["end"] = round(rec["end"] - origin, 3)
        rows.append(row)
    return rows


def agreement(first: list[dict], second: list[dict], within: float = AGREE_WITHIN) -> dict:
    """Whether two takes' timelines agree within *within* s, time by time."""
    out: dict = {"within_s": within, "steps": [len(first), len(second)]}
    worst = {"difference_s": 0.0}
    over = []
    for a, b in zip(first, second):
        for key in COMPARED:
            if key in a and key in b:
                d = abs(a[key] - b[key])
                if d > worst["difference_s"]:
                    worst = {"difference_s": round(d, 3), "step": a["index"], "name": a.get("name"), "time": key,
                             "takes": [a[key], b[key]]}
                if d > within:
                    over.append({"step": a["index"], "name": a.get("name"), "time": key,
                                 "takes": [a[key], b[key]], "difference_s": round(d, 3)})
    out["largest"] = worst
    out["over"] = over[:20]
    out["passes"] = len(first) == len(second) and len(first) > 0 and not over
    return out

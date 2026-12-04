"""A dry take's problems: every one a scene meets, found in one pass.

A dry run (guide_media ``dry scenes <names>``, or ``dry all`` for every
scene) records each scene in one take from its code (takes.run_dry_scene):
no second take, no agreement of two, no action file played or written. A
step that fails (a TakeFailed, a wait that runs out, a target with no box,
any exception the step raises) does not end the take: it is a problem, and
the scene's next step runs (driver.Driver.perform). The scene ends at its
third failed step in a row, at the run's deadline, or when its own code
raises between steps, which it cannot go on from; a setup off camera that
fails is a problem and ends the scene too.

Soft problems, on steps that pass and in the take's scores:

* the cursor rests on an icon-only control (no text of its own) that no
  Curio tooltip names by the end of its rest;
* a tooltip card, or another element, is over the step's target once the
  pointer rests on it, before the press;
* a wait over driver.CUT_OVER that the scene did not ask to cut (a take
  would cut it);
* a reveal the driver had to add, its target outside its list's view;
* a toast still on screen at the scene's end;
* from the take's scores: a drag whose image misses frames or whose drop did
  not land, a gap between frames over 200 ms, a glide under 25 distinct
  frames a second, and any other score that fails.

Each problem keeps the scene, its step's index, name and kind, its own kind
(``error`` or ``soft``), its message and its time in take-1/raw.mp4. One
found live keeps a page screenshot (CSS pixels, PNG), the pointer's place,
the element at it (``document.elementFromPoint``), the Curio tooltips on
screen, the step's target's box (and a drag's drop's), the wait's last
reads, and for an error an X grab of the screen too (half size, JPEG). One
the scores found keeps a frame of take-1/raw.mp4 at its time. Each capture
is timed, and the take's gap score leaves those windows out, as it leaves
out cuts.

Files: <scene>/problems.json (the scene's problems, how it ended, its
files), <scene>/problems/ (their pictures), and at the artifact's root
problems.json (every scene's, and the scenes that did not run) and
problems.md (the same, readable, grouped by scene). Every path in them is
relative to the artifact's root.

Only the standard library at import, so the unit test
(tests/test_guide_media_problems.py) runs without the recorder's image.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from .driver import CUT_OVER, TOASTS_JS, TakeFailed

FORMAT = "curio-guide-problems/1"
#: The failed steps in a row that end a dry take's scene.
FAILS_IN_A_ROW = 3
#: The most problems of a scene that get pictures, of each kind: an error's
#: page screenshot and X grab, a soft problem's page screenshot or frame of
#: the clip. The soft ones never take an error's.
PICTURES_MAX = {"error": 20, "soft": 12}
#: How long a problem's page screenshot, and a target's box, may take (ms).
SHOT_TIMEOUT_MS = 10000
BOX_TIMEOUT_MS = 1000
#: What a problem keeps of its message, and what problems.md shows of it.
MESSAGE_KEPT = 2000
MARKDOWN_KEPT = 600
#: What a resting pointer may be on that a tooltip must name when it shows
#: no text of its own: a control, a drag source, an element with a tooltip.
CONTROLS = ('button, a, [role="button"], [role="tab"], [role="menuitem"], [role="link"], [role="checkbox"], '
            '[role="switch"], summary, [draggable="true"], [data-tooltip]')
#: Where a pointer rests to type: never an icon-only control.
FIELDS = 'input, textarea, select, [contenteditable="true"], .monaco-editor'

#: ``({x, y}) => {...} | null``: the element at (x, y), CSS pixels: its tag,
#: id, classes, text (80 characters), data-tooltip and aria-label, and the
#: data-testid of the nearest element that has one, itself or an ancestor.
AT_POINTER_JS = r"""({x, y}) => {
    if (!(x >= 0 && y >= 0 && x < innerWidth && y < innerHeight)) return null;
    const el = document.elementFromPoint(x, y);
    if (!el) return null;
    const testid = el.closest('[data-testid]');
    return {tag: el.tagName.toLowerCase(), id: el.id || null, classes: [...el.classList],
            text: (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80),
            data_tooltip: el.getAttribute('data-tooltip'), aria_label: el.getAttribute('aria-label'),
            testid: testid ? testid.getAttribute('data-testid') : null};
}"""

#: ``({x, y, controls, fields}) => {...} | null``: the control the pointer
#: rests on at (x, y), CSS pixels (never a field): whether it shows text of
#: its own, and whether a Curio tooltip on screen names it, the element at
#: the point or one around it (``aria-describedby``).
ICON_REST_JS = r"""({x, y, controls, fields}) => {
    if (!(x >= 0 && y >= 0 && x < innerWidth && y < innerHeight)) return null;
    const el = document.elementFromPoint(x, y);
    if (!el || el.closest(fields)) return null;
    const control = el.closest(controls);
    if (!control) return null;
    const name = (e) => (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (e.classList.length ? '.' + [...e.classList].join('.') : '')).slice(0, 160);
    const words = (e) => (e.innerText || e.textContent || '').replace(/\s+/g, ' ').trim();
    const seen = (e) => {
        const s = getComputedStyle(e);
        const b = e.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && b.width > 0 && b.height > 0;
    };
    const ids = new Set();
    const note = (e) => (e.getAttribute('aria-describedby') || '').split(/\s+/).forEach((id) => { if (id) ids.add(id); });
    for (let e = el; e && e !== document.body; e = e.parentElement) note(e);
    control.querySelectorAll('[aria-describedby]').forEach(note);
    const tips = [...document.querySelectorAll('[role="tooltip"]')].filter(seen);
    const text = words(control);
    return {control: name(control), text: text.slice(0, 80), icon_only: text === '',
            aria_label: control.getAttribute('aria-label'), data_tooltip: control.getAttribute('data-tooltip'),
            named: tips.some((tip) => !!tip.id && ids.has(tip.id)), on_screen: tips.map((tip) => words(tip).slice(0, 80))};
}"""

#: ``(el, {x, y}) => {box, tooltips, covered}``: the target's box, the Curio
#: tooltip cards over it but its own (one that names it, or what holds it or
#: what it holds), and what else is on top at its point (x, y) and at its
#: middle, never itself, what it holds or what holds it.
OVER_JS = r"""(el, {x, y}) => {
    const r = el.getBoundingClientRect();
    const name = (e) => (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (e.classList.length ? '.' + [...e.classList].join('.') : '')).slice(0, 160);
    const words = (e) => (e.innerText || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    const seen = (e) => {
        const s = getComputedStyle(e);
        const b = e.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 && b.width > 0 && b.height > 0;
    };
    const own = (tip) => !!tip.id && [...document.querySelectorAll('[aria-describedby]')].some((e) =>
        (e.getAttribute('aria-describedby') || '').split(/\s+/).includes(tip.id) && (e === el || el.contains(e) || e.contains(el)));
    const meets = (b) => Math.min(b.right, r.right) > Math.max(b.left, r.left) && Math.min(b.bottom, r.bottom) > Math.max(b.top, r.top);
    const k = (v) => Math.round(v * 10) / 10;
    const tooltips = [...document.querySelectorAll('[role="tooltip"]')]
        .filter((tip) => seen(tip) && !own(tip) && meets(tip.getBoundingClientRect()))
        .map((tip) => { const b = tip.getBoundingClientRect(); return {text: words(tip), box: {x: k(b.x), y: k(b.y), w: k(b.width), h: k(b.height)}}; });
    const covered = [];
    for (const [px, py, at] of [[x, y, 'its point'], [r.left + r.width / 2, r.top + r.height / 2, 'its middle']]) {
        if (px < r.left || px > r.right || py < r.top || py > r.bottom) continue;
        if (px < 0 || py < 0 || px >= innerWidth || py >= innerHeight) continue;
        const hit = document.elementFromPoint(px, py);
        if (!hit || hit === el || el.contains(hit) || hit.contains(el) || hit.closest('[role="tooltip"]')) continue;
        if (covered.some((c) => c.there === name(hit))) continue;
        covered.push({at, x: Math.round(px), y: Math.round(py), there: name(hit), text: words(hit)});
    }
    return {box: {x: k(r.x), y: k(r.y), w: k(r.width), h: k(r.height)}, tooltips, covered};
}"""

#: ``(el) => {x, y, w, h}``: the element's box, CSS pixels.
BOX_JS = r"""(el) => {
    const r = el.getBoundingClientRect();
    const k = (v) => Math.round(v * 10) / 10;
    return {x: k(r.x), y: k(r.y), w: k(r.width), h: k(r.height)};
}"""


class SceneEnded(Exception):
    """A dry take's scene ends here: its third failed step in a row, or the
    run's deadline before a step. Not a TakeFailed, which a wait would take
    for its check's own answer."""


def counts(problems: list[dict]) -> dict:
    """How many problems of each kind."""
    return {kind: sum(1 for item in problems if item.get("kind") == kind) for kind in ("error", "soft")}


def step_at(records: list[dict], t: float) -> dict | None:
    """The step that was on at *t*: the last one begun by then."""
    found = None
    for rec in records:
        start = rec.get("start", rec.get("began"))
        if start is not None and start <= t:
            found = rec
    return found


def glide_step(records: list[dict], t0: float) -> dict | None:
    """The step whose glide (or drag glide) began at *t0*."""
    for rec in records:
        for key in ("glide", "drag_glide"):
            mark = (rec.get("marks") or {}).get(key)
            if mark and abs(mark[0] - t0) < 1e-6:
                return rec
    return step_at(records, t0)


class Problems:
    """One dry take's problems, in the order found, and how its scene ended.

    *root* is the artifact's root, which every path is relative to; the
    pictures go to <root>/<scene>/problems/, an X grab's lossless file to
    *work* first. Past *deadline* (monotonic) the scene ends before its next
    step. The take sets ``grab`` (path -> None, one frame of the screen as
    the recording grabs it) once its display is up."""

    def __init__(self, scene: str, root: Path, *, work: Path | None = None, deadline: float | None = None):
        self.scene = scene
        self.root = Path(root)
        self.folder = self.root / scene / "problems"
        self.work = Path(work) if work is not None else self.folder
        self.deadline = deadline
        self.items: list[dict] = []
        #: The failed steps since the last step that passed.
        self.in_a_row: list[int] = []
        #: Whether the scene asked for the current step's wait to be cut.
        self.cut_asked = False
        self.ended: dict | None = None
        self.not_run: str | None = None
        #: When each capture ran, [t0, t1] monotonic: the gaps leave them out.
        self.captures: list[list[float]] = []
        #: A soft check that could not read what it reads (never a problem).
        self.check_errors: list[str] = []
        #: The problems of each kind that got pictures.
        self.pictures = {"error": 0, "soft": 0}
        self.grab = None

    # --- the driver's hooks ------------------------------------------------------

    def before(self, d, step: dict) -> None:
        """Before each step: past the run's deadline, the scene ends. Whether
        the scene asked for the step's wait to be cut is kept for passed."""
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise SceneEnded(f"the run's time ran out before step {len(d.records)} ({step.get('name')})")
        self.cut_asked = bool((step.get("wait") or {}).get("cut"))

    def failed(self, d, step: dict, rec: dict, exc: BaseException) -> None:
        """A step that failed: a problem, with what the page and the screen
        showed then; the third in a row ends the scene."""
        self._release(d)
        message = str(exc) if isinstance(exc, TakeFailed) else repr(exc)
        self.add("error", message, rec=rec, evidence=self.evidence(d=d, step=step, rec=rec, kind="error"))
        self.in_a_row.append(rec["index"])
        if len(self.in_a_row) >= FAILS_IN_A_ROW:
            raise SceneEnded(f"{FAILS_IN_A_ROW} failed steps in a row, steps {self.in_a_row}")

    def passed(self, d, step: dict, rec: dict) -> None:
        """A step that passed: the failed steps before it are no longer in a
        row, and a wait over CUT_OVER the scene did not ask to cut is soft."""
        self.in_a_row = []
        try:
            wait = (rec.get("marks") or {}).get("wait")
            if rec.get("cut") and step.get("kind") != "cut" and not self.cut_asked and wait:
                took = wait[1] - wait[0]
                check = (step.get("wait") or {}).get("check")
                self.add("soft", f"the wait for {check} took {took:.1f} s, over {CUT_OVER:g} s: a take would cut it",
                         rec=rec, evidence=self.evidence(d=d, step=step, rec=rec), details={"seconds": round(took, 2)})
        except Exception as exc:  # a soft check never fails its step
            self.check_errors.append(f"step {rec.get('index')}, its wait's length: {exc!r}"[:300])

    def arrived(self, d, step: dict, rec: dict, point: dict) -> None:
        """The pointer rests on the step's target, its tooltip waited for,
        before the press: a tooltip card or another element over the target
        is soft, and so is an icon-only control under the cursor that no
        Curio tooltip names. A target off the page (a spot, a part of
        Chrome's file dialog, a file in the file window) has none of these."""
        tgt = step.get("target") or {}
        if "selector" not in tgt:
            return
        found = []
        try:
            over = d.locator(tgt).evaluate(OVER_JS, {"x": point["x"], "y": point["y"]}, timeout=BOX_TIMEOUT_MS)
            for tip in over.get("tooltips") or []:
                found.append(f"a tooltip card saying {tip['text']!r} is over {tgt.get('name')} as the pointer rests on "
                             f"it: the card at {tip['box']}, the target at {over['box']}")
            for hit in over.get("covered") or []:
                found.append(f"{hit['there']} ({hit['text']!r}) is over {tgt.get('name')} at {hit['at']} "
                             f"({hit['x']}, {hit['y']}) as the pointer rests on it")
        except Exception as exc:  # a soft check never fails its step
            self.check_errors.append(f"step {rec.get('index')}, what is over its target: {exc!r}"[:300])
        if step.get("tooltip") is None:
            try:
                x, y = self._pointer(d)["css"]
                rest = d.page.evaluate(ICON_REST_JS, {"x": x, "y": y, "controls": CONTROLS, "fields": FIELDS})
                if rest and rest.get("icon_only") and not rest.get("named"):
                    found.append(f"the cursor rests on {rest['control']}, an icon-only control (aria-label "
                                 f"{rest.get('aria_label')!r}, data-tooltip {rest.get('data_tooltip')!r}), and no "
                                 f"Curio tooltip names it by the end of its rest; on screen: {rest.get('on_screen')}")
            except Exception as exc:  # a soft check never fails its step
                self.check_errors.append(f"step {rec.get('index')}, the control under the cursor: {exc!r}"[:300])
        if found:
            evidence = self.evidence(d=d, step=step, rec=rec)
            for message in found:
                self.add("soft", message, rec=rec, evidence=evidence)

    def reveal_added(self, d, rec: dict, tgt: dict) -> None:
        """A reveal the driver added before a step, its target's point
        outside its list's view: soft, when the reveal passed."""
        if rec.get("error"):
            return
        try:
            scrolled = rec.get("scrolled") or {}
            self.add("soft", f"the driver added a reveal scroll: {tgt.get('name')} was outside the view of its list "
                             f"{scrolled.get('list')}, so the wheel turned {scrolled.get('ticks')} ticks over the list first",
                     rec=rec, evidence=self.evidence(d=d, step={"target": tgt}, rec=rec))
        except Exception as exc:  # a soft check never fails its step
            self.check_errors.append(f"step {rec.get('index')}, the reveal it added: {exc!r}"[:300])

    # --- the take's hooks ----------------------------------------------------------

    def record(self, scene, d) -> None:
        """The scene's steps, each failed one a problem (Driver.perform). The
        scene ends at SceneEnded, or when its own code raises between steps,
        which it cannot go on from."""
        try:
            scene.record(d)
        except SceneEnded as exc:
            self.ended = {"why": str(exc), "after_step": self._last(d)}
        except Exception as exc:  # the scene's own code, between two steps
            last = self._last(d)
            where = f"after step {last['index']} ({last['name']})" if last else "before its first step"
            self.add("error", f"the scene's own code raised {where}: {exc!r}", phase="scene code",
                     step_name=f"between steps, {where}", evidence=self.evidence(d=d, kind="error", phase="scene code"))
            self.ended = {"why": f"the scene's own code raised {where}", "after_step": last}

    def at_end(self, d) -> None:
        """At the scene's end, after its last step, before its last hold: a
        toast still on screen. A scene that ended early is not at its end."""
        if self.ended:
            return
        try:
            toasts = d.page.evaluate(TOASTS_JS)
        except Exception as exc:  # a page that is gone shows no toast
            self.check_errors.append(f"the toasts at the end: {exc!r}"[:300])
            return
        if toasts:
            self.add("soft", f"{len(toasts)} toast(s) still on screen at the scene's end: {toasts}", phase="end",
                     step_name="the scene's end", evidence=self.evidence(d=d, phase="end"))

    def take_stopped(self, exc: BaseException, page, d) -> None:
        """What stopped the take outside its steps: the job's time limit, a
        setup off camera that failed (no camera yet), or its last hold."""
        if isinstance(exc, KeyboardInterrupt):
            self.ended = self.ended or {"why": "the job's time limit interrupted it", "after_step": self._last(d)}
            return
        before = d is None or d.began is None
        what = "the setup off camera failed" if before else "the take stopped outside its steps"
        message = f"{what}: {exc}" if isinstance(exc, AssertionError) else f"{what}: {exc!r}"
        phase = "setup" if before else "camera"
        self.add("error", message, phase=phase, step_name="setup" if before else "the take's end",
                 evidence=self.evidence(d=None if before else d, page=page, kind="error", phase=phase))
        self.ended = self.ended or {"why": what, "after_step": self._last(d)}

    def scene_stopped(self, exc: BaseException) -> None:
        """What stopped the scene outside its take: its display, picom or
        Chrome that would not start, or the job's time limit."""
        if isinstance(exc, KeyboardInterrupt):
            self.ended = self.ended or {"why": "the job's time limit interrupted it", "after_step": None}
            return
        self.add("error", f"the scene could not go on: {exc!r}", phase="setup", step_name="setup")
        self.ended = self.ended or {"why": "the scene could not go on", "after_step": None}

    def after_take(self, info: dict, d, first_frame: float | None, times: list, clip: Path, video: bool) -> None:
        """Once the take is over: the problems its scores show, each
        problem's time in raw.mp4 (from the first frame hold when no video
        ran), and a frame of raw.mp4 for each the scores found. A part of the
        recorder that failed after the take (its scores, its clip, closing
        Chrome) is an error too: the take's files may lack what it makes."""
        for error in info.get("errors") or []:
            if error.get("phase") not in ("take", "time"):
                self.add("error", f"the take's {error.get('phase')} failed: {error.get('error')}", phase="recorder",
                         step_name=f"the take's {error.get('phase')}")
        records = d.records if d is not None else []
        try:
            self.from_scores(info.get("scores"), records, times, d.shots if d is not None else {})
        except Exception as exc:  # the scores are in scores.json all the same
            self.check_errors.append(f"the scores' problems: {exc!r}"[:300])
        began = d.began if d is not None else None
        origin = first_frame if video and first_frame is not None else began
        for item in self.items:
            t = item.pop("_t", None)
            if t is not None and origin is not None and began is not None and t >= began:
                item["at_s"] = round(t - origin, 3)
        if not (video and clip.exists()):
            return
        for number, item in enumerate(self.items, 1):
            if item["phase"] != "scores" or item.get("at_s") is None or self.pictures["soft"] >= PICTURES_MAX["soft"]:
                continue
            tag = f"step{item['step']}" if item.get("step") is not None else "take"
            try:
                item["clip_frame"] = self._clip_frame(clip, item["at_s"], self.folder / f"{number:02d}-{tag}-frame.jpg")
                self.pictures["soft"] += 1
            except Exception as exc:  # the problem stands without its picture
                item.setdefault("evidence_errors", {})["clip_frame"] = repr(exc)[:300]

    def from_scores(self, scores: dict | None, records: list[dict], times: list, shots: dict | None = None) -> None:
        """The soft problems the take's scores show (take_scores.score_take
        with its detail): a drag whose image missed frames or whose drop did
        not land, each glide under its pace, each gap between frames over
        its most, the frame size, something else on screen at a frame hold,
        and any other score that fails. A drag whose step failed already is
        not said again not to have landed."""
        if not scores:
            return
        failing = list(scores.get("failing") or [])
        by_index = {rec["index"]: rec for rec in records}
        failed = {item["step"] for item in self.items if item["kind"] == "error" and item.get("step") is not None}
        said = {"drags", "frame_size"}
        for drag in scores.get("drags") or []:
            if drag.get("passes"):
                continue
            rec = by_index.get(drag.get("step"))
            why = []
            if drag.get("misses"):
                why.append(f"the drag image is missing from {drag['misses']} of the {drag.get('frames_read')} frames "
                           f"read (frames {drag.get('missed_frames')})")
            elif (drag.get("frames_read") or 0) < 3:
                why.append(f"{drag.get('frames_read')} frames of the drag were read, not 3 or more")
            if not drag.get("base_found"):
                why.append("no frame before the drag was found to read it against")
            if not drag.get("landed") and drag.get("step") not in failed:
                why.append("the drop did not land: its check never held")
            if not why:
                continue
            missed = drag.get("missed_frames") or []
            press = ((rec or {}).get("marks") or {}).get("drag")
            t = times[missed[0]] if missed and missed[0] < len(times) else (press[0] if press else None)
            self.add("soft", "; ".join(why), phase="scores", rec=rec, step_name=drag.get("name"), t=t,
                     details={key: drag.get(key) for key in ("how", "frames_read", "misses", "missed_frames", "least",
                                                             "ring_most_pixels", "landed")})
        pace = scores.get("glide_pace") or {}
        if pace.get("each"):
            least = pace.get("min")
            for glide in pace["each"]:
                if least is None or glide.get("distinct_per_second") is None or glide["distinct_per_second"] >= least:
                    continue
                self.add("soft", f"a glide shows {glide['distinct_per_second']} distinct frames a second, under "
                                 f"{least:g}: {glide.get('distinct_frames')} of {glide.get('frames')} frames in "
                                 f"{glide.get('seconds')} s, the picture still for {glide.get('longest_still_ms')} ms at most",
                         phase="scores", rec=glide_step(records, glide["t0"]),
                         t=glide["t0"] + (glide.get("seconds") or 0.0) / 2, details=glide)
            said.add("glide_pace")
        gap_score = scores.get("gaps") or {}
        if "over" in gap_score:
            for gap in gap_score["over"]:
                rec = step_at(records, gap["t"])
                self.add("soft", f"a gap of {gap['ms']:.0f} ms between two frames, over {gap_score.get('max_ms'):g} ms",
                         phase="scores", rec=rec, step_name=None if rec else "the first frame hold", t=gap["t"],
                         details={"ms": gap["ms"]})
            if (gap_score.get("frames") or 0) < 2:
                self.add("soft", f"the recording holds {gap_score.get('frames')} frames on camera", phase="scores",
                         step_name="the take")
            said.add("gaps")
        size = scores.get("frame_size") or {}
        if size and not size.get("passes"):
            self.add("soft", f"the recording's frames are {size.get('value')}, not the screen's {size.get('expected')}",
                     phase="scores", step_name="the take")
        if "page_only" in failing:
            page_only = scores.get("page_only") or {}
            most = page_only.get("max")
            for label in shots or {}:
                part = page_only.get(label)
                if not isinstance(part, dict):
                    continue
                share = part.get("share_differing")
                if not (part.get("error") or share is None or (most is not None and share > most)):
                    continue
                what = part.get("error") or (f"{share} of the screen away from the cursor differs from the page's "
                                             f"screenshot, over {most}, in the box {part.get('differing_box')}")
                at = ((shots or {}).get(label) or {}).get("at") or [None]
                self.add("soft", f"at the {label} frame hold, {what}", phase="scores",
                         step_name=f"the {label} frame hold", t=at[0], details=part)
                said.add("page_only")
        for line in failing:
            if line not in said:
                self.add("soft", f"the take's {line} score fails: {scores.get(line)!r}", phase="scores",
                         step_name="the take")

    # --- a problem and what it shows ---------------------------------------------------

    def add(self, kind: str, message: str, *, phase: str = "step", rec: dict | None = None,
            step_name: str | None = None, evidence: dict | None = None, t: float | None = None,
            details: dict | None = None) -> dict:
        """One problem: *kind* ``error`` or ``soft``, its step (*rec*, else
        *step_name* says where), what its *evidence* read, its time *t*
        (monotonic) when no capture timed it."""
        evidence = dict(evidence or {})
        when = evidence.pop("_t", None) if t is None else t
        evidence.pop("_t", None)
        item = {"scene": self.scene, "kind": kind, "phase": phase,
                "step": rec.get("index") if rec else None,
                "step_name": (rec.get("name") if rec else None) or step_name,
                "step_kind": rec.get("kind") if rec else None,
                "message": str(message)[:MESSAGE_KEPT], "at_s": None,
                "screenshot": None, "screen_grab": None, "clip_frame": None,
                "last_reads": rec.get("last_reads") if rec else None,
                "pointer": None, "at_pointer": None, "tooltips": None, "target": None}
        item.update(evidence)
        if details is not None:
            item["details"] = details
        item["_t"] = when
        self.items.append(item)
        return item

    def evidence(self, *, d=None, page=None, step: dict | None = None, rec: dict | None = None, kind: str = "soft",
                 phase: str = "step") -> dict:
        """What the page and the screen show now, each read on its own, so one
        that fails keeps the others: a page screenshot, the pointer, the
        element at it, the tooltips on screen, the step's target's box (and a
        drag's drop's), and for an error (*kind*) an X grab of the screen,
        while the problems of its kind with pictures are under PICTURES_MAX.
        Its time is kept, and its window is left out of the take's gap
        score."""
        t0 = time.monotonic()
        if page is None and d is not None:
            page = d.page
        tag = f"step{rec['index']}" if rec and rec.get("index") is not None else phase.replace(" ", "-")
        stem = f"{len(self.items) + 1:02d}-{tag}"
        out: dict = {"_t": t0}
        errors: dict = {}

        def read(key: str, fn) -> None:
            try:
                out[key] = fn()
            except Exception as exc:  # one read that fails keeps the others
                errors[key] = repr(exc)[:300]

        pictures = self.pictures[kind] < PICTURES_MAX[kind]
        if page is not None and pictures:
            read("screenshot", lambda: self._screenshot(page, self.folder / f"{stem}-page.png"))
        if d is not None:
            read("pointer", lambda: self._pointer(d))
            css = (out.get("pointer") or {}).get("css")
            if css and page is not None:
                read("at_pointer", lambda: page.evaluate(AT_POINTER_JS, {"x": css[0], "y": css[1]}))
        if page is not None:
            read("tooltips", lambda: self._tooltips(page))
        if d is not None and step:
            for key in ("target", "drop"):
                tgt = step.get(key)
                if tgt and "selector" in tgt:
                    read(key, lambda tgt=tgt: self._box(d, tgt))
        if kind == "error" and pictures and self.grab is not None:
            read("screen_grab", lambda: self._grab(stem))
        if out.get("screenshot") or out.get("screen_grab"):
            self.pictures[kind] += 1
        if errors:
            out["evidence_errors"] = errors
        self.captures.append([t0, time.monotonic()])
        return out

    def _rel(self, path: Path) -> str:
        return str(Path(path).relative_to(self.root))

    def _screenshot(self, page, path: Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path), scale="css", caret="initial", timeout=SHOT_TIMEOUT_MS)
        return self._rel(path)

    def _grab(self, stem: str) -> str:
        """The whole screen as the recording grabs it, the X cursor drawn in,
        kept at half size as a JPEG."""
        from PIL import Image

        raw = self.work / f"problem-{stem}-screen.png"
        raw.parent.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{stem}-screen.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.grab(raw)
            with Image.open(raw) as im:
                half = (max(im.width // 2, 1), max(im.height // 2, 1))
                im.convert("RGB").resize(half, Image.BILINEAR).save(path, quality=85)
        finally:
            raw.unlink(missing_ok=True)
        return self._rel(path)

    def _clip_frame(self, clip: Path, at_s: float, path: Path) -> str:
        """The frame of *clip* at *at_s*, at half size, as a JPEG."""
        path.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(at_s, 0.0):.3f}", "-i", str(clip),
                               "-frames:v", "1", "-vf", "scale=iw/2:-2", "-q:v", "3", str(path)],
                              capture_output=True, text=True, timeout=120)
        if done.returncode != 0 or not path.exists():
            raise RuntimeError(f"ffmpeg exited {done.returncode}: {done.stderr[-300:]}")
        return self._rel(path)

    @staticmethod
    def _pointer(d) -> dict:
        sx, sy = d.pointer.position()
        return {"screen": [sx, sy],
                "css": [round((sx - d.origin[0]) / d.scale, 1), round((sy - d.origin[1]) / d.scale, 1)]}

    @staticmethod
    def _tooltips(page) -> list[dict]:
        from ..utils import tooltips_on_screen

        return [{"text": tip.get("text"), "box": tip.get("box")} for tip in tooltips_on_screen(page)]

    @staticmethod
    def _box(d, tgt: dict) -> dict:
        out = {"name": tgt.get("name"), "selector": tgt.get("selector"), "box": None}
        try:
            out["box"] = d.locator(tgt).evaluate(BOX_JS, timeout=BOX_TIMEOUT_MS)
        except Exception as exc:  # no box, and why
            out["error"] = repr(exc)[:300]
        return out

    def _release(self, d) -> None:
        """A step that failed between its press and its release (a drag)
        leaves the button down: it goes up before the next step."""
        presses = [entry for entry in getattr(d.pointer, "buttons", None) or [] if entry[2] == 1]
        if presses and presses[-1][1] == "press":
            try:
                d.pointer.release(1)
            except Exception as exc:  # the next step says what it meets
                self.check_errors.append(f"the button left down: {exc!r}"[:300])

    @staticmethod
    def _last(d) -> dict | None:
        records = getattr(d, "records", None) or []
        return {"index": records[-1]["index"], "name": records[-1].get("name")} if records else None

    # --- the files -------------------------------------------------------------------

    def document(self, result: dict) -> dict:
        """The scene's problems.json."""
        take = (result.get("takes") or [{}])[0]
        problems = [{key: value for key, value in item.items() if key != "_t"} for item in self.items]
        files = {}
        for key, part in (("clip", "take-1/raw.mp4"), ("take", "take-1/take.json"), ("scores", "scores.json")):
            if (self.root / self.scene / part).exists():
                files[key] = f"{self.scene}/{part}"
        return {"format": FORMAT, "scene": self.scene, "mode": "dry", "paths": "relative to the artifact's root",
                "not_run": self.not_run, "ended": self.ended, "steps_done": take.get("steps_done"),
                "seconds": result.get("seconds"), "counts": counts(problems), "files": files,
                "problems": problems, "check_errors": self.check_errors}


def write_root(root: Path, named: list[str], value: str) -> dict:
    """The run's problems.json and problems.md at the artifact's root, read
    from each named scene's own problems.json: the scenes that ran, in the
    run's order, and those that did not, with why (the run's budget, or not
    reached when the run stopped first)."""
    root = Path(root)
    scenes, not_run = [], []
    for name in named:
        try:
            doc = json.loads((root / name / "problems.json").read_text())
        except (OSError, ValueError):
            not_run.append({"scene": name, "why": "not reached: the run stopped before this scene"})
            continue
        if doc.get("not_run"):
            not_run.append({"scene": name, "why": doc["not_run"]})
        else:
            scenes.append(doc)
    found = counts([item for doc in scenes for item in doc.get("problems") or []])
    out = {"format": FORMAT, "guide_media": value, "written_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "paths": "relative to the artifact's root", "counts": found, "scenes": scenes, "not_run": not_run}
    root.mkdir(parents=True, exist_ok=True)
    (root / "problems.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    (root / "problems.md").write_text(markdown(out))
    return out


def markdown(doc: dict) -> str:
    """problems.md: the run's problems, readable, grouped by scene; each
    problem's step, kind, message and pictures."""
    scenes, not_run, found = doc.get("scenes") or [], doc.get("not_run") or [], doc.get("counts") or {}
    errors, soft = found.get("error", 0), found.get("soft", 0)
    lines = ["# Guide recorder dry run: problems", "",
             f"guide_media `{doc.get('guide_media')}`, written {doc.get('written_utc')}. "
             "Paths are relative to this file.", "",
             f"Scenes that ran: {len(scenes)}. Problems: {errors} errors, {soft} soft.", ""]
    if not_run:
        lines += ["Not run:", ""] + [f"- {entry['scene']}: {entry['why']}" for entry in not_run] + [""]
    for scene in scenes:
        about = [f"{scene.get('steps_done')} steps in {scene.get('seconds')} s"]
        if scene.get("ended"):
            about.append(f"ended early: {scene['ended'].get('why')}")
        files = scene.get("files") or {}
        about += [f"{label} {files[key]}" for key, label in (("clip", "clip"), ("take", "steps")) if files.get(key)]
        lines += [f"## {scene.get('scene')}", "", "; ".join(about) + ".", ""]
        problems = scene.get("problems") or []
        if not problems:
            lines += ["No problems.", ""]
            continue
        for number, item in enumerate(problems, 1):
            if item.get("step") is not None:
                where = f"step {item['step']}, {item.get('step_name')}"
            else:
                where = item.get("step_name") or item.get("phase")
            when = f" at {item['at_s']} s" if item.get("at_s") is not None else ""
            message = " ".join(str(item.get("message") or "").split())
            if len(message) > MARKDOWN_KEPT:
                message = message[:MARKDOWN_KEPT] + " ..."
            lines.append(f"{number}. {where} ({item.get('kind')}{when}): {message}")
            pictures = [f"{label} [{item[key]}]({item[key]})" for key, label in (
                ("screenshot", "screenshot"), ("screen_grab", "screen"), ("clip_frame", "clip frame")) if item.get(key)]
            if pictures:
                lines.append(f"   - {'; '.join(pictures)}")
        lines.append("")
    return "\n".join(lines) + "\n"


def verdict(result: dict) -> list[str]:
    """The lines a dry scene fails: empty when it ran and met no problem."""
    if "problems" not in result:
        return ["the dry take did not finish"]
    lines = []
    if result.get("not_run"):
        lines.append(f"not run: {result['not_run']}")
    found = counts(result.get("problems") or [])
    if found["error"]:
        lines.append(f"errors: {found['error']}")
    if found["soft"]:
        lines.append(f"soft problems: {found['soft']}")
    if result.get("ended"):
        lines.append(f"ended early: {result['ended'].get('why')}")
    return lines


def numbers(result: dict) -> dict:
    """What summary.json keeps of a dry scene."""
    take = (result.get("takes") or [{}])[0]
    scores = take.get("scores") or {}
    lines = verdict(result)
    errors = [f"{e.get('phase')}: {e.get('error')}" for e in (result.get("errors") or []) + (take.get("errors") or [])]
    return {"mode": "dry", "passes": not lines, "failing": lines, "problems": counts(result.get("problems") or []),
            "ended": result.get("ended"), "not_run": result.get("not_run"), "steps_done": take.get("steps_done"),
            "setup_seconds": take.get("setup_seconds"), "seconds": result.get("seconds"),
            "scores_failing": scores.get("failing"), "clip": (take.get("clip") or {}).get("file"), "errors": errors}

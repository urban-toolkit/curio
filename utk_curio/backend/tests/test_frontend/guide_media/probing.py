"""What the guide recorder's probes share (guide_media_probe.py).

A probe shows one thing the guide's clips need, recorded for real: its own
Xvfb under picom, headed kiosk Chrome with the recording's cursor
(chrome.py), the real pointer and keyboard through XTest on camera
(xsession.py), and ffmpeg's x11grab of the whole screen. Playwright only sets
a scene up and reads it, off camera. What a probe finds goes into its result
as it goes, so a failure keeps what came before it, and into summary.json in
its folder at the end.

The recording is read once, frame by frame, for the lines every probe has
(COMMON_LINES): no error, frames 2560x1504, at least 25 distinct frames a
second while the recorder's pointer glides, and no gap over 200 ms between
frames; a probe's own check of each frame rides along. The frames that show a
probe's point are kept as PNGs at the recording's own pixels, with a strip of
them small, and the whole recording as a crf 14 clip; the lossless recording
stays in the work folder.
"""

from __future__ import annotations

import bisect
import json
import subprocess
import time
import traceback
from pathlib import Path

import numpy as np

from . import chrome
from . import frames as fr
from .chrome import PX_H, PX_W, SCALE

#: The least distinct frames a second while a cursor glides.
DISTINCT_PER_SECOND_MIN = 25.0
#: The longest gap between two recorded frames.
GAP_MS_MAX = 200.0
#: How fast the probes type, in characters a second.
TYPE_RATE = 12.0
#: The square kept around the pointer for a cursor's shape, in screen pixels.
CURSOR_CROP = 192
#: How far from the pointer a cursor's pixels are looked for, in screen pixels.
CURSOR_REACH = 72
#: The lines every probe has.
COMMON_LINES = ("no_errors", "frames_2560x1504", "distinct_25_per_second_in_glides", "no_gap_over_200_ms")

#: ``() => {...}``: the window as the page sees it.
WINDOW_JS = "() => ({innerWidth, innerHeight, devicePixelRatio, screenX, screenY})"

#: ``([x, y]) => {cursor, element}``: the CSS cursor the page shows at a
#: point of the viewport, and the element there.
CSS_CURSOR_JS = r"""([x, y]) => {
    const el = document.elementFromPoint(x, y);
    if (!el) return {cursor: null, element: null};
    const name = (e) => (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
        + (typeof e.className === 'string' && e.className.trim()
            ? '.' + e.className.trim().split(/\s+/).join('.') : '')).slice(0, 160);
    return {cursor: getComputedStyle(el).cursor, element: name(el)};
}"""


def stream_size(path: Path) -> list[int] | None:
    """A recording's width and height, as ffprobe reads them."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True)
    try:
        width, height = (int(v) for v in done.stdout.strip().split(",")[:2])
    except ValueError:
        return None
    return [width, height]


def frame_at(times: list[float], t: float) -> int:
    """The index of the last frame recorded at or before *t*, else the first."""
    return max(bisect.bisect_right(times, t) - 1, 0)


def box_center(box: dict) -> tuple[float, float]:
    """The middle of a Playwright bounding box."""
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def failing(lines: dict) -> list[str]:
    """The lines that do not hold."""
    return [line for line, ok in lines.items() if not ok]


class Probe:
    """One probe's display, Chrome, real pointer and keyboard, recording,
    and what it found (*result*, the probe module's RESULT)."""

    def __init__(self, name: str, out: Path, work: Path, result: dict):
        self.name, self.out, self.work = name, out, work
        self.logs = out / "logs"
        for folder in (out, work, self.logs, out / "frames"):
            folder.mkdir(parents=True, exist_ok=True)
        result.clear()
        result.update(probe=name, errors=[], console=[], glides=[], glide_pace=[], times={}, stills={},
                      still_frames={}, screenshots={}, cursor_at_rest={})
        self.result = result
        self.xs = self.comp = self.pointer = self.keys = None
        self.context = self.page = None
        self.recorder = None
        self.recording = False
        self.mkv = work / f"{name}.mkv"
        self.started = time.monotonic()

    # --- what went wrong -------------------------------------------------------

    def error(self, phase: str, exc: BaseException) -> None:
        self.result["errors"].append({"phase": phase, "error": repr(exc),
                                      "traceback": traceback.format_exc()[-4000:]})

    def attempt(self, phase: str, fn, *args, **kwargs):
        """*fn*, its error kept under *phase* rather than raised; None then."""
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            self.error(phase, exc)
            return None

    # --- the display and Chrome ------------------------------------------------

    def start_display(self) -> None:
        from .xsession import Compositor, Keyboard, Pointer, XServer

        self.result["container"] = chrome.container_info()
        self.result["vulkan"] = chrome.choose_vulkan()
        self.xs = XServer(self.logs)
        self.result["xserver"] = self.xs.start()
        self.comp = Compositor(self.xs, self.logs)
        self.result["compositor"] = self.comp.start()
        self.pointer = Pointer(self.xs)
        self.keys = Keyboard(self.xs)
        self.pointer.move(PX_W - 8, PX_H - 8)

    def launch(self, pw, *, backend_url: str | None = None, scripts: tuple = (), env: dict | None = None):
        """Chrome in kiosk mode, with this stack's backend address as the
        harness's browser fixture gives every context, and *scripts* run in
        every page before its own. Returns its page."""
        from . import check

        self.context, self.result["launch"] = chrome.launch(pw, self.xs, self.work / "profile", env=env)
        if backend_url:
            self.context.add_init_script(f"window.__CURIO_BACKEND_URL__ = {json.dumps(backend_url)};")
        for script in scripts:
            self.context.add_init_script(script)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        check.watch_console(self.page, self.result["console"])
        return self.page

    def fill_screen(self) -> None:
        """Chrome's window over the whole screen, as a window manager would
        put it, and the window as the page then sees it."""
        placed = chrome.fill_screen(self.xs)
        self.result["window_placed"] = placed.get("placed")
        self.result["window"] = self.page.evaluate(WINDOW_JS)

    def close_chrome(self) -> None:
        self.stop_recording()
        if self.context is not None:
            try:
                self.context.close()
            except Exception as exc:
                self.error("close chrome", exc)
            self.context = None

    def stop_display(self) -> None:
        self.stop_recording()
        if self.comp is not None and getattr(self.comp, "proc", None) is not None:
            self.result["compositor_stop"] = self.attempt("stop picom", self.comp.stop)
        if self.xs is not None:
            self.result["placer"] = self.attempt("stop xvfb", self.xs.stop)
        if self.keys is not None:
            self.result["keys"] = self.keys.log[-400:]
        if self.pointer is not None:
            self.result["buttons"] = self.pointer.buttons

    # --- on camera ---------------------------------------------------------------

    def record(self) -> None:
        """Start the screen recording, and give it its first frames before
        anything moves."""
        from .xsession import Recorder

        self.recorder = Recorder(self.xs, self.mkv, self.logs)
        self.result["recorder"] = self.recorder.start()
        self.recording = True
        time.sleep(0.6)

    def stop_recording(self) -> None:
        if self.recording and self.recorder is not None:
            self.recording = False
            self.result["recorder_stop"] = self.attempt("stop recording", self.recorder.stop)

    def screen(self, css: tuple[float, float]) -> tuple[float, float]:
        """A point of the page in screen pixels: the window fills the screen
        from 0,0 at device scale 2."""
        return css[0] * SCALE, css[1] * SCALE

    def glide(self, to: tuple[float, float], seconds: float, label: str) -> tuple[float, float]:
        """The real pointer from where it is to the screen point *to*, eased,
        over *seconds*; logged with *label* for its pace."""
        from . import check

        start = self.pointer.position()
        t0, t1 = self.pointer.glide(check.line(start, to), seconds)
        self.result["glides"].append({"label": label, "from": list(start), "to": [round(to[0]), round(to[1])],
                                      "t": [t0, t1]})
        return t0, t1

    def click(self, hold: float = 0.09) -> list[float]:
        """A press and release of the left button where the pointer is."""
        down = self.pointer.press(1)
        time.sleep(hold)
        return [down, self.pointer.release(1)]

    def at(self, name: str) -> float:
        """Note when *name* happened."""
        t = time.monotonic()
        self.result["times"][name] = t
        return t

    def still(self, name: str, t: float | None = None) -> None:
        """Keep the frame recorded at *t* (now when None) as frames/<name>.png."""
        self.result["stills"][name] = time.monotonic() if t is None else t

    def shoot(self, name: str) -> None:
        """Chrome's screenshot with the pointer at rest, for the cursor's
        shape there: analyze compares it with the frame recorded just
        before it."""
        path = self.work / f"screenshot-{name}.png"
        t0 = time.monotonic()
        self.page.screenshot(path=str(path))
        self.result["screenshots"][name] = {"t": [t0, time.monotonic()], "pointer": list(self.pointer.position()),
                                            "path": str(path)}

    # --- reading the recording -------------------------------------------------

    def analyze(self, hook=None) -> None:
        """The recording's frames: their times, size and pace, the stills and
        the cursors at rest, *hook*'s check of each frame (its see(i, t,
        frame), then its finish()), and the clip."""
        from . import check

        R = self.result
        if not (self.mkv.exists() and R.get("recorder")):
            return
        times, clock = check.recording_times(self.mkv, R["recorder"], self.logs)
        R["frames"] = check.frames_summary(times, self.mkv, clock)
        R["frame_size"] = stream_size(self.mkv)
        if not times:
            return
        stills: dict[int, list[str]] = {}
        for name, t in R["stills"].items():
            stills.setdefault(frame_at(times, t), []).append(name)
        shots: dict[int, list[str]] = {}
        for name, shot in R["screenshots"].items():
            shots.setdefault(frame_at(times, shot["t"][0] - 0.05), []).append(name)
        crcs: list[int] = []
        thumbs = []
        for i, frame in enumerate(fr.decode(self.mkv, PX_W, PX_H)):
            if i >= len(times):
                break
            crcs.append(fr.crc(frame))
            for name in stills.get(i, []):
                fr.save_png(frame, self.out / "frames" / f"{name}.png")
                R["still_frames"][name] = {"frame": i, "t": round(times[i], 3), "file": f"frames/{name}.png"}
                thumbs.append(fr.thumb(frame, f"{name} (frame {i})"))
            for name in shots.get(i, []):
                self.attempt(f"cursor at rest {name}", self._cursor_at_rest, name, i, frame)
            # A check that fails keeps its error, stops, and costs nothing else.
            if hook is not None:
                errors = len(R["errors"])
                self.attempt("check frames", hook.see, i, times[i], frame)
                if len(R["errors"]) > errors:
                    hook = None
        R["frames"]["decoded"] = len(crcs)
        for glide in R["glides"]:
            t0, t1 = glide["t"]
            if t0 >= times[0] and t1 <= times[-1]:
                R["glide_pace"].append({"label": glide["label"], **fr.pace(times, crcs, t0, t1)})
        if hook is not None:
            self.attempt("check frames", hook.finish, times, crcs)
        fr.strip(thumbs, self.out / "frames" / "strip.png")
        R["clip"] = fr.encode_recording(self.mkv, self.out / f"{self.name}.mp4")

    def _cursor_at_rest(self, name: str, i: int, frame: np.ndarray) -> None:
        shot_info = self.result["screenshots"][name]
        shot = fr.load_rgb(Path(shot_info["path"]))
        at = shot_info["pointer"]
        if frame.shape == shot.shape:
            box = fr.cursor_box(frame, shot, at, reach=CURSOR_REACH) or {"box": None}
        else:
            box = {"error": f"frame {frame.shape} and screenshot {shot.shape} differ"}
        x, y = int(at[0]) - CURSOR_CROP // 2, int(at[1]) - CURSOR_CROP // 2
        fr.save_png(np.ascontiguousarray(fr.crop(frame, (x, y, CURSOR_CROP, CURSOR_CROP))),
                    self.out / "frames" / f"cursor-{name}.png")
        self.result["cursor_at_rest"][name] = {**box, "frame": i, "pointer": at, "file": f"frames/cursor-{name}.png"}

    def write(self) -> None:
        R = self.result
        R["seconds"] = round(time.monotonic() - self.started, 1)
        R["console"] = R["console"][-40:]
        (self.out / "summary.json").write_text(json.dumps(R, indent=2, sort_keys=True, default=str) + "\n")


def execute(probe: Probe, body, check_frames=None) -> dict:
    """*body(probe, pw)* on the probe's display and Chrome, then the
    recording read, with *check_frames(probe)*'s hook when given, and
    summary.json written. An interrupt (the job's time limit) skips the
    reading, writes what there is and goes on up."""
    from playwright.sync_api import sync_playwright

    interrupted = None
    try:
        try:
            probe.start_display()
            with sync_playwright() as pw:
                try:
                    body(probe, pw)
                finally:
                    probe.close_chrome()
        finally:
            probe.stop_display()
    except BaseException as exc:  # the job's time limit interrupts too
        probe.error("record", exc)
        if not isinstance(exc, Exception):
            interrupted = exc
    finally:
        if interrupted is None:
            hook = probe.attempt("check frames", check_frames, probe) if check_frames is not None else None
            try:
                probe.analyze(hook)
            except Exception as exc:
                probe.error("analyze", exc)
        probe.write()
    if interrupted is not None:
        raise interrupted
    return probe.result


def common_lines(result: dict, glides_on_camera: bool = True) -> dict[str, bool]:
    """COMMON_LINES for *result*. The glide line holds for the recorder's own
    pointer's glides on camera (glide_pace): each at DISTINCT_PER_SECOND_MIN or
    more, and at least one for a probe whose pointer glides on camera; the
    agent probe's, whose moving cursor is Curio's own, has none."""
    frames = result.get("frames") or {}
    paces = result.get("glide_pace") or []
    gap = frames.get("largest_gap_ms")
    return {
        "no_errors": not result.get("errors"),
        "frames_2560x1504": result.get("frame_size") == [PX_W, PX_H] and (frames.get("decoded") or 0) > 0,
        "distinct_25_per_second_in_glides": (bool(paces) or not glides_on_camera) and all(
            (pace.get("distinct_per_second") or 0) >= DISTINCT_PER_SECOND_MIN for pace in paces),
        "no_gap_over_200_ms": gap is not None and gap <= GAP_MS_MAX,
    }


def common_numbers(result: dict) -> dict:
    """What summary.json keeps of every probe."""
    frames = result.get("frames") or {}
    return {
        "frame_size": result.get("frame_size"),
        "frames": frames.get("count"),
        "frames_per_second": frames.get("frames_per_second"),
        "largest_gap_ms": frames.get("largest_gap_ms"),
        "glides": [{"label": p.get("label"), "distinct_per_second": p.get("distinct_per_second"),
                    "largest_gap_ms": p.get("largest_gap_ms")} for p in result.get("glide_pace") or []],
        "stills": {name: still.get("file") for name, still in (result.get("still_frames") or {}).items()},
        "clip": (result.get("clip") or {}).get("file"),
        "clip_bytes": (result.get("clip") or {}).get("bytes"),
        "window": result.get("window"),
        "seconds": result.get("seconds"),
        "errors": [f"{e.get('phase')}: {e.get('error')}" for e in result.get("errors") or []],
        "console_errors": [c.get("text") for c in result.get("console") or []
                           if c.get("type") in ("error", "pageerror")][-8:],
    }

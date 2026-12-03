"""The display check: the recording method on a page made to catch it out.

Headed Chrome in kiosk mode on Xvfb at 2560x1504 under picom, at 1280x752 CSS
pixels and device scale 2, recorded by ffmpeg's x11grab with the X cursor
drawn in; Playwright reads the page and takes screenshots, off camera only.
Every move, click, key and drag on camera goes through XTest: cursor poses
(arrow, text, hand, grab), each beside a screenshot; a 3 s glide, then a
still beside a screenshot; a click; a line typed into a field; and four real
drags of the tile onto the drop area. The page (page.html, page.js) has
Curio's fonts, a chart, a WebGPU canvas, the tile and the drop area, and
draws nothing over itself.

run() reads the lossless recording once, scoring each drag's frames
(scores.py), and writes summary.json, capture.json, frames, crops, strips and
a crf 14 clip into its folder, and the lossless frames of a drag that failed
as PNG; the recording itself stays in the work folder. A failed part is
reported in summary.json's errors; nothing stands in for it.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import shutil
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import chrome, scores
from . import frames as fr
from .chrome import CSS_H, CSS_W, PX_H, PX_W, SCALE

HERE = Path(__file__).resolve().parent
GLIDE_START, GLIDE_END, PARK = (40.0, 104.0), (600.0, 336.0), (612.0, 450.0)
GLIDE_SECONDS, DRAG_SECONDS = 3.0, 1.0
#: Where the press lands on the tile, in its CSS pixels: its plain left part.
GRAB = (44.0, 24.0)
#: Where each drag lets go, in CSS pixels from the drop area's center.
DROP_OFFSETS = ((0.0, 0.0), (-160.0, -50.0), (160.0, 40.0), (60.0, -70.0))
#: Typed into the field at 12 characters a second, Shift held where a
#: character needs it.
TYPE_TEXT = 'Air temperature, 2x: df["temp"].mean() + 1_000'
#: The lossless frames kept as PNG of each drag that failed, at most.
FAILED_FRAMES_KEPT = 8
CRITERIA = {
    "text_mad_max": 3.0,
    "text_laplacian_ratio": [0.85, 1.15],
    "frames_per_second": [29.5, 30.5],
    "largest_gap_ms_max": 40.0,
    "distinct_frames_per_second_min": 25,
    # Every frame from the pointer leaving the tile to the release shows the
    # drag image under it, in every drag.
    "drag_misses_away_max": 0,
    "drags_per_session": len(DROP_OFFSETS),
    "page_only_share_max": 0.001,
    "ring_pixels_max": scores.RING_PIXELS_MAX,
    "trail_frames_max": 0,
}

OUT: Path
WORK: Path
LOGS: Path
SUMMARY: dict = {}
CAPTURE: dict = {}


def log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {message}"
    print(line, flush=True)
    try:
        with open(OUT / "check.log", "a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def phase(name: str, fn, *args, **kwargs):
    log(f"-- {name}")
    started = time.monotonic()
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        log(f"!! {name} failed: {exc!r}")
        SUMMARY.setdefault("errors", []).append({"phase": name, "error": repr(exc),
                                                 "traceback": traceback.format_exc()[-4000:]})
        return None
    finally:
        log(f"-- {name} took {time.monotonic() - started:.1f} s")


def write_json(name: str, data) -> None:
    (OUT / name).write_text(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")


def serve_page(src: Path) -> str:
    site = WORK / "site"
    (site / "fonts").mkdir(parents=True, exist_ok=True)
    for name in ("page.html", "page.js"):
        shutil.copy(HERE / name, site / name)
    fonts = src / "utk_curio" / "frontend" / "urban-workflows" / "src" / "assets" / "fonts"
    for name in ("rubik-latin.woff2", "source-code-pro-latin.woff2"):
        shutil.copy(fonts / name, site / "fonts" / name)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/page.html"


# --- the page ----------------------------------------------------------------

def wait_ready(page) -> None:
    page.wait_for_function("() => window.__check && window.__check.ready === true", timeout=90000)


def page_state(page) -> dict:
    return page.evaluate("""() => {
        const c = window.__check;
        return {window: c.windowInfo(), rects: c.rects(), fonts: c.fonts, fontFaces: c.fontFaces,
                gpu: c.gpu, webgl: c.webgl, error: c.error};
    }""")


def drag_state(page) -> dict:
    return page.evaluate("""() => ({
        label: document.querySelector('#drop .label').textContent,
        drops: window.__check.drops,
        events: window.__check.dragLog.map((e) => e.type),
        dragLog: window.__check.dragLog,
        clicks: window.__check.clicks,
    })""")


def watch_console(page, sink: list) -> None:
    page.on("console", lambda m: sink.append({"type": m.type, "text": m.text[:400]}))
    page.on("pageerror", lambda e: sink.append({"type": "pageerror", "text": str(e)[:400]}))


def eased(u: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * u)


def line(a, b):
    return lambda u: (a[0] + (b[0] - a[0]) * eased(u), a[1] + (b[1] - a[1]) * eased(u))


def wave(a, b, amplitude: float = 100.0):
    """Across the text block and back, ending where it set out to."""
    def at(u):
        s = eased(u)
        return a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s + amplitude * math.sin(2 * math.pi * u)
    return at


def center(rect: dict) -> tuple[float, float]:
    return rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2


# --- headed Chrome on the X display, under picom -------------------------------

def calibrate(page, pointer) -> dict:
    """Screen pixels to the page's CSS pixels, from where the page sees the
    real pointer after XTest moves."""
    seen = []
    for sx, sy in ((400, 300), (2000, 1100), (1300, 700)):
        pointer.move(sx, sy)
        time.sleep(0.2)
        p = page.evaluate("() => window.__check.pointer")
        if p:
            seen.append({"screen": [sx, sy], "css": [p["x"], p["y"]]})
    out = {"points": seen}
    if len(seen) >= 2:
        (a, b) = seen[0], seen[1]
        sx = (b["screen"][0] - a["screen"][0]) / ((b["css"][0] - a["css"][0]) or 1)
        sy = (b["screen"][1] - a["screen"][1]) / ((b["css"][1] - a["css"][1]) or 1)
        out.update(scale=[round(sx, 4), round(sy, 4)],
                   offset=[round(a["screen"][0] - a["css"][0] * sx, 2), round(a["screen"][1] - a["css"][1] * sy, 2)])
        if abs(sx - SCALE) > 0.2 or abs(sy - SCALE) > 0.2:
            # The page did not follow the pointer: stale or missing events.
            out["rejected"] = {"scale": out["scale"], "offset": out["offset"]}
            out.update(scale=[float(SCALE), float(SCALE)], offset=[0.0, 0.0], assumed=True)
    else:
        out.update(scale=[float(SCALE), float(SCALE)], offset=[0.0, 0.0], assumed=True)
    return out


def run_x(pw, url: str, xs) -> dict:
    from .xsession import Compositor, Keyboard, Pointer, Recorder

    out: dict = {"console": [], "compositor": None}
    CAPTURE["picom"] = out
    # Before Chrome starts, which draws its drag image only under one.
    comp = Compositor(xs, LOGS)
    out["compositor"] = comp.start()
    out["compositor_owner_at_start"] = xs.compositor_owner()
    pointer = Pointer(xs)
    keyboard = Keyboard(xs)
    out["pointer_log"] = pointer.log
    out["buttons"] = pointer.buttons
    out["key_log"] = keyboard.log
    pointer.move(PX_W - 40, PX_H - 40)
    recorder = None
    try:
        context, out["launch"] = chrome.launch(pw, xs, WORK / "profile-check")
    except BaseException:
        out["compositor_stop"] = comp.stop()
        raise
    try:
        page = context.pages[0] if context.pages else context.new_page()
        watch_console(page, out["console"])
        page.goto(url, wait_until="load")
        wait_ready(page)
        out["window_at_load"] = page.evaluate("() => window.__check.windowInfo()")
        placed = chrome.fill_screen(xs)
        out["x_windows_at_load"] = placed["x_windows"]
        out["window_placed"] = placed.get("placed")
        out["page"] = page_state(page)
        out["x_windows"] = xs.windows()
        out["calibration"] = calibrate(page, pointer)
        cal = out["calibration"]

        def to_screen(p):
            return (cal["offset"][0] + p[0] * cal["scale"][0], cal["offset"][1] + p[1] * cal["scale"][1])

        rects = out["page"]["rects"]
        pointer.move(*to_screen(PARK))
        time.sleep(0.3)
        page.evaluate("() => window.__check.reset()")

        recorder = Recorder(xs, WORK / "x-picom.mkv", LOGS)
        out["recorder"] = recorder.start()
        time.sleep(0.8)

        # Cursor poses, each with a screenshot of the same page state, which
        # has no cursor: the frame's difference is the cursor.
        para, button, tile = rects["para"], rects["hand-button"], rects["tile"]
        poses = {"arrow": PARK, "text": (para["x"] + 150, para["y"] + 10), "hand": center(button),
                 "grab": (tile["x"] + GRAB[0], tile["y"] + GRAB[1])}
        out["poses"] = {}
        here = to_screen(PARK)
        for pose, css in poses.items():
            target = to_screen(css)
            pointer.glide(line(here, target), 0.5)
            here = target
            time.sleep(0.7)
            shot = WORK / f"x-picom-pose-{pose}.png"
            t0 = time.monotonic()
            page.screenshot(path=str(shot))
            out["poses"][pose] = {"css": list(css), "screen": list(target), "shot": [t0, time.monotonic()],
                                  "file": str(shot)}
            time.sleep(0.3)

        # The glide across the text, then the still beside a screenshot.
        start, end = to_screen(GLIDE_START), to_screen(GLIDE_END)
        pointer.glide(line(here, start), 0.5)
        time.sleep(0.4)
        gx = wave(GLIDE_START, GLIDE_END)
        out["glide"] = pointer.glide(lambda u: to_screen(gx(u)), GLIDE_SECONDS)
        park = to_screen(PARK)
        pointer.glide(line(end, park), 0.4)
        time.sleep(1.0)
        t0 = time.monotonic()
        page.screenshot(path=str(WORK / "x-picom-screenshot.png"))
        out["screenshot"] = [t0, time.monotonic()]
        time.sleep(0.3)

        # A click on the button.
        target = to_screen(center(button))
        pointer.glide(line(park, target), 0.5)
        time.sleep(0.4)
        pointer.press()
        time.sleep(0.08)
        pointer.release()
        time.sleep(0.8)
        out["clicks"] = page.evaluate("() => window.__check.clicks")
        here = target

        # A click into the field, then a line typed with real keys.
        field = rects["type-field"]
        target = to_screen((field["x"] + 40, field["y"] + field["height"] / 2))
        pointer.glide(line(here, target), 0.6)
        time.sleep(0.4)
        pointer.press()
        time.sleep(0.08)
        pointer.release()
        time.sleep(0.5)
        out["typing"] = {"text": TYPE_TEXT, "times": list(keyboard.type(TYPE_TEXT))}
        time.sleep(0.8)
        out["typing"]["page"] = page.evaluate("() => window.__check.typed()")
        here = target

        # The real drags: press on the tile, past the threshold, about a
        # second to the drop area, release. No call into the page while one
        # is under way; the drop area is put back between them.
        drop = rects["drop"]
        press = to_screen((tile["x"] + GRAB[0], tile["y"] + GRAB[1]))
        out["drag_geometry"] = {
            "tile_px": [*to_screen((tile["x"], tile["y"])), tile["width"] * cal["scale"][0], tile["height"] * cal["scale"][1]],
            "drop_px": [*to_screen((drop["x"], drop["y"])), drop["width"] * cal["scale"][0], drop["height"] * cal["scale"][1]],
            "grab_px": [GRAB[0] * cal["scale"][0], GRAB[1] * cal["scale"][1]],
            "press_px": list(press)}
        out["drags"] = []
        for dx, dy in DROP_OFFSETS:
            cx, cy = center(drop)
            target = to_screen((cx + dx, cy + dy))
            d: dict = {"target_px": list(target)}
            out["drags"].append(d)
            pointer.glide(line(here, press), 0.6)
            time.sleep(0.4)
            d["press"] = pointer.press()
            time.sleep(0.3)
            step = 3 * cal["scale"][0]
            here = press
            for i in range(1, 5):
                here = (press[0] + step * i, press[1])
                pointer.move(*here)
                time.sleep(0.03)
            time.sleep(0.15)
            mid = (here[0] + (target[0] - here[0]) / 2, here[1] + (target[1] - here[1]) / 2)
            g0, _ = pointer.glide(line(here, mid), DRAG_SECONDS / 2)
            d["x_windows_mid_drag"] = xs.windows()
            _, g1 = pointer.glide(line(mid, target), DRAG_SECONDS / 2)
            d["drag_glide"] = [g0, g1]
            time.sleep(0.15)
            d["release"] = pointer.release()
            time.sleep(1.2)
            d["drag"] = drag_state(page)
            page.evaluate("() => window.__check.reset()")
            here = target
            time.sleep(0.3)
        out["x_windows_after"] = xs.windows()
        time.sleep(0.3)
    finally:
        try:
            context.close()
        finally:
            if recorder is not None:
                out["recorder_stop"] = recorder.stop()
            out["compositor_stop"] = comp.stop()
    return out


# --- reading the frames ---------------------------------------------------------

def last_at(log: list, t: float, index: int = 0):
    """The newest entry of a time-ordered log at or before t."""
    best = None
    for entry in log:
        if entry[index] <= t:
            best = entry
        else:
            break
    return best


def crops_for(frame, shot, rects: dict, frame_scale, frame_offset, shot_scale: float, tag: str) -> dict:
    out = {}
    for key, rect_name in (("text", "sharp"), ("chart", "chart"), ("gpu", "gpu")):
        rect = rects.get(rect_name)
        if not rect:
            continue
        a = fr.crop(frame, (rect["x"] * frame_scale[0] + frame_offset[0], rect["y"] * frame_scale[1] + frame_offset[1],
                            rect["width"] * frame_scale[0], rect["height"] * frame_scale[1]))
        b = fr.crop(shot, fr.scaled(rect, shot_scale))
        out[key] = fr.compare(a, b)
        if key == "text":
            fr.save_png(a, OUT / "crops" / f"{tag}-text-frame.png")
            fr.save_png(b, OUT / "crops" / f"{tag}-text-screenshot.png")
        if key == "gpu":
            out["gpu_colors_frame"] = fr.region_colors(a)
            out["gpu_colors_screenshot"] = fr.region_colors(b)
            out["gpu_drawn_in_frame"] = fr.gpu_drawn(out["gpu_colors_frame"])
    return out


def pick_evenly(n: int, k: int) -> list[int]:
    if n <= 0:
        return []
    if n <= k:
        return list(range(n))
    return [round(i * (n - 1) / (k - 1)) for i in range(k)]


def ffmpeg_input_start(path: Path) -> float | None:
    try:
        match = re.search(r"start: (-?[0-9]+\.[0-9]+)", path.read_text(errors="replace"))
    except OSError:
        return None
    return float(match.group(1)) if match else None


def frame_clock(times: list[float], started: dict) -> dict:
    """Which clock the grab's timestamps are on: the monotonic one Python's
    pointer log uses, or the wall clock, which is then shifted onto it."""
    if not times:
        return {"clock": "none", "shift": 0.0}
    first = times[0]
    if abs(first - started["monotonic"]) < 120:
        return {"clock": "monotonic", "shift": 0.0}
    if abs(first - started["wall"]) < 120:
        return {"clock": "wall", "shift": started["monotonic"] - started["wall"]}
    return {"clock": "unknown, first frame taken as 0.3 s after ffmpeg started",
            "shift": started["monotonic"] + 0.3 - first}


def recording_times(mkv: Path, recorder: dict | None, logs: Path) -> tuple[list[float], dict]:
    """Each frame's time on the pointer log's clock, and which clock the grab
    used, from what Recorder.start() returned."""
    raw_times = fr.packet_times(mkv)
    if raw_times and raw_times[0] < 5.0:
        # The file's times start at zero after all: ffmpeg's log names where
        # the grab's clock stood at the first frame.
        start = ffmpeg_input_start(logs / f"ffmpeg-{mkv.stem}.log")
        if start is not None:
            raw_times = [t + start for t in raw_times]
    clock = frame_clock(raw_times, (recorder or {}).get("started") or {"monotonic": 0, "wall": 0})
    return [t + clock["shift"] for t in raw_times], clock


def frames_summary(times: list[float], mkv: Path, clock: dict) -> dict:
    gaps = [b - a for a, b in zip(times, times[1:])]
    return {"count": len(times), "size": [PX_W, PX_H], "clock": clock["clock"],
            "seconds": round(times[-1] - times[0], 2) if times else 0,
            "frames_per_second": round((len(times) - 1) / (times[-1] - times[0]), 2) if len(times) > 1 else None,
            "largest_gap_ms": round(max(gaps) * 1000, 1) if gaps else None,
            "lossless_bytes": mkv.stat().st_size}


def analyze_x(cap: dict, out: dict) -> dict:
    """*out* fills as it goes, so a failure keeps what came before it."""
    out.update({"launch": cap.get("launch"), "compositor": cap.get("compositor"),
                "compositor_owner_at_start": cap.get("compositor_owner_at_start"),
                "compositor_stop": cap.get("compositor_stop")})
    page = cap.get("page") or {}
    out["window"] = page.get("window")
    out["window_at_load"] = cap.get("window_at_load")
    out["window_placed"] = cap.get("window_placed")
    out["x_windows"] = cap.get("x_windows")
    out["calibration"] = cap.get("calibration")
    out["fonts"] = page.get("fonts")
    out["webgpu"] = page.get("gpu")
    out["webgl"] = page.get("webgl")
    out["gpu_kind"] = chrome.gpu_kind(page.get("gpu"), page.get("webgl"))
    out["recorder"] = {"start": cap.get("recorder"), "stop": cap.get("recorder_stop")}
    mkv = WORK / "x-picom.mkv"
    if not mkv.exists():
        out["error"] = "no recording"
        return out
    times, clock = recording_times(mkv, cap.get("recorder"), LOGS)
    out["frames"] = frames_summary(times, mkv, clock)

    cal = cap.get("calibration") or {"scale": [SCALE, SCALE], "offset": [0, 0]}
    fs, fo = cal["scale"], cal["offset"]
    rects = page.get("rects") or {}
    plog = cap.get("pointer_log") or []

    # The frames each check needs, found by time before the one pass over them.
    wanted: dict[int, list] = {}

    def want(t: float, what):
        idx = None
        for i, ft in enumerate(times):
            if ft <= t:
                idx = i
            else:
                break
        if idx is not None:
            wanted.setdefault(idx, []).append(what)

    for pose, info in (cap.get("poses") or {}).items():
        want(info["shot"][0] - 0.05, ("pose", pose))
    if cap.get("screenshot"):
        want(cap["screenshot"][0] - 0.05, ("still", None))
    drags = cap.get("drags") or []
    if drags and drags[0].get("drag_glide"):
        g0, g1 = drags[0]["drag_glide"]
        for k, u in enumerate((0.25, 0.5, 0.75)):
            want(g0 + (g1 - g0) * u, ("save", f"x-picom-drag-{k + 1}.png"))
    if drags and drags[0].get("release"):
        want(drags[0]["release"] + 0.6, ("save", "x-picom-dropped.png"))
    typing = cap.get("typing") or {}
    if typing.get("times"):
        want(typing["times"][1] + 0.7, ("save", "x-picom-typed.png"))
    # Each frame from a drag's press to its release, by drag.
    drag_frames: dict[int, list[int]] = {}
    picks: set[int] = set()
    for k, d in enumerate(drags):
        if d.get("press") and d.get("release"):
            idx = [i for i, t in enumerate(times) if d["press"] <= t <= d["release"]]
            drag_frames[k] = idx
            picks.update(idx[j] for j in pick_evenly(len(idx), 8))
    drag_of = {i: k for k, idx in drag_frames.items() for i in idx}
    geo = cap.get("drag_geometry") or {}
    scorer = (scores.DragScores(drag_frames, geo["tile_px"], geo["drop_px"], geo["grab_px"], fs[0])
              if geo.get("drop_px") else None)
    kept = {k: 0 for k in drag_frames}

    crcs: list[int] = []
    thumbs: list[list] = [[] for _ in drags]
    for i, frame in enumerate(fr.decode(mkv, PX_W, PX_H)):
        if i >= len(times):
            break
        crcs.append(fr.crc(frame))
        for kind, what in wanted.get(i, []):
            if kind == "pose":
                info = cap["poses"][what]
                shot = fr.load_rgb(Path(info["file"]))
                fr.save_png(frame, OUT / "frames" / f"x-picom-cursor-{what}.png")
                # In the page's pixels, where the screenshot lines up.
                part = page_part(frame, shot, fo)
                at = (info["screen"][0] - fo[0], info["screen"][1] - fo[1])
                box = (fr.cursor_box(part, shot, at) if part is not None
                       else {"error": "the screenshot does not fit the frame at the calibrated offset"})
                out.setdefault("cursor", {})[what] = {"frame": i, "at": info["screen"], **(box or {"box": None})}
            elif kind == "still":
                shot_path = WORK / "x-picom-screenshot.png"
                shot = fr.load_rgb(shot_path)
                fr.save_png(frame, OUT / "frames" / "x-picom-still.png")
                shutil.copy(shot_path, OUT / "frames" / "x-picom-screenshot.png")
                out["still"] = {"frame": i, "screenshot_size": [shot.shape[1], shot.shape[0]]}
                out["sharpness"] = crops_for(frame, shot, rects, fs, fo, shot.shape[1] / CSS_W, "x-picom")
                out["page_only"] = page_only(frame, shot, fo, last_at(plog, times[i]))
            elif kind == "save":
                fr.save_png(frame, OUT / "frames" / what)
        if scorer is None:
            continue
        scorer.see(i, frame)
        k = drag_of.get(i)
        m = last_at(plog, times[i]) if k is not None else None
        if m:
            row = scorer.add(k, i, times[i] - drags[k]["press"], frame, (m[1], m[2]))
            if i in picks or (row["fails"] and len(thumbs[k]) < 16):
                label = f"drag {k + 1}, +{row['t']:.2f} s after the press"
                thumbs[k].append(fr.thumb(frame, label + "".join(f", {why}" for why in row["fails"])))
            if row["fails"] and kept[k] < FAILED_FRAMES_KEPT:
                fr.save_png(frame, OUT / "lossless" / f"drag-{k + 1}-frame-{i:05d}.png")
                kept[k] += 1
    if cap.get("glide"):
        out["pace"] = fr.pace(times, crcs, *cap["glide"])
    out["drags"] = []
    for k, d in enumerate(drags):
        state = d.get("drag") or {}
        scored = scorer.result(k) if scorer is not None else {"error": "no drag geometry"}
        out["drags"].append({"dropped": (state.get("label") or "").startswith("Dropped: Data Loading"),
                             "label": state.get("label"), "events": state.get("events"), **scored,
                             "x_windows_mid_drag": d.get("x_windows_mid_drag"),
                             "rows": scorer.rows.get(k, []) if scorer is not None else []})
        if k == 0 or scored.get("failed_frames"):
            fr.strip(thumbs[k], OUT / "strips" / f"drag-{k + 1}.png")
    if "clicks" in cap:
        out["click"] = {"clicks": cap["clicks"]}
    if typing:
        typed = typing.get("page") or {}
        keys = typed.get("keys") or {}
        t0, t1 = (typing.get("times") or [0.0, 0.0])[:2]
        out["typing"] = {"text": typing.get("text"), "value": typed.get("value"),
                         "value_matches": typed.get("value") == typing.get("text"),
                         "has_focus": typed.get("hasFocus"), "active": typed.get("active"),
                         "keydowns": keys.get("down"),
                         "all_trusted": keys.get("untrusted") == 0 and (keys.get("down") or 0) > 0,
                         "focus_events": keys.get("focusEvents"),
                         "seconds": round(t1 - t0, 2),
                         "characters_per_second": round(len(typing.get("text") or "") / (t1 - t0), 1) if t1 > t0 else None}
    out["clip"] = fr.encode_recording(mkv, OUT / "clips" / "x-picom.mp4")
    out["console"] = cap.get("console", [])[-30:]
    return out


def page_part(frame, shot, offset):
    """The part of a screen frame the page's screenshot covers at the
    calibrated offset, or None when it would leave the screen."""
    ox, oy = int(round(offset[0])), int(round(offset[1]))
    h, w = shot.shape[:2]
    if ox < 0 or oy < 0 or oy + h > frame.shape[0] or ox + w > frame.shape[1]:
        return None
    return frame[oy:oy + h, ox:ox + w]


def page_only(frame, shot, offset, pointer_entry) -> dict:
    """Whether the screen holds the page alone: the share of the frame that
    differs from the screenshot, away from the cursor."""
    if frame.shape != shot.shape:
        return {"error": f"frame {frame.shape} and screenshot {shot.shape} differ"}
    channels = fr.np.abs(frame.astype(fr.np.int16) - shot.astype(fr.np.int16)).max(axis=-1)
    diff = channels > 24
    if pointer_entry:
        x, y = int(pointer_entry[1]), int(pointer_entry[2])
        diff[max(y - 200, 0):y + 200, max(x - 200, 0):x + 200] = False
        channels[max(y - 200, 0):y + 200, max(x - 200, 0):x + 200] = 0
    ys, xs = fr.np.nonzero(diff)
    out = {"share_differing": round(float(diff.mean()), 6), "window_offset": list(offset),
           "pixels_not_equal": int((channels > 0).sum()), "largest_channel_difference": int(channels.max())}
    if xs.size:
        out["differing_box"] = [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
    return out


PASS_LINES = ("window_1280x752_at_2x", "text_matches_screenshot", "frames_30_per_second", "no_gap_over_40_ms",
              "pace_ok", "page_only_on_screen", "webgpu_hardware", "webgpu_drawn_in_frames", "click_landed",
              "typing_landed", "every_drag_dropped", "drag_image_every_frame", "no_trail", "ring_clean")


def session_verdict(s: dict) -> dict:
    text = ((s.get("sharpness") or {}).get("text") or {})
    lo, hi = CRITERIA["text_laplacian_ratio"]
    ratio = text.get("laplacian_ratio")
    window = s.get("window") or {}
    frames = s.get("frames") or {}
    drags = s.get("drags") or []
    whole = len(drags) == CRITERIA["drags_per_session"]
    typing = s.get("typing") or {}
    fps_lo, fps_hi = CRITERIA["frames_per_second"]
    fps, gap = frames.get("frames_per_second"), frames.get("largest_gap_ms")
    rings = [d.get("ring") or {} for d in drags]
    trails = [d.get("trail") or {} for d in drags]
    out = {
        "window_1280x752_at_2x": (window.get("innerWidth"), window.get("innerHeight"), window.get("devicePixelRatio")) == (CSS_W, CSS_H, SCALE),
        "text_matches_screenshot": bool(text) and text.get("mad", 99) <= CRITERIA["text_mad_max"] and ratio is not None and lo <= ratio <= hi,
        "frames_30_per_second": fps is not None and fps_lo <= fps <= fps_hi,
        "no_gap_over_40_ms": gap is not None and gap <= CRITERIA["largest_gap_ms_max"],
        "pace_ok": ((s.get("pace") or {}).get("distinct_per_second") or 0) >= CRITERIA["distinct_frames_per_second_min"],
        "page_only_on_screen": ((s.get("page_only") or {}).get("share_differing", 1) <= CRITERIA["page_only_share_max"]),
        "webgpu_hardware": (s.get("gpu_kind") or {}).get("webgpu") == "hardware",
        "webgpu_drawn_in_frames": bool((s.get("sharpness") or {}).get("gpu_drawn_in_frame")),
        "click_landed": (s.get("click") or {}).get("clicks") == 1,
        "typing_landed": bool(typing.get("value_matches") and typing.get("has_focus") and typing.get("all_trusted")),
        "every_drag_dropped": whole and all(d.get("dropped") for d in drags),
        "drag_image_every_frame": whole and all(
            (d.get("coverage") or {}).get("frames_away", 0) > 0
            and d.get("misses_away", 1) <= CRITERIA["drag_misses_away_max"] for d in drags),
        "no_trail": whole and all(t.get("frames_read", 0) > 0 for t in trails)
        and sum(t.get("frames_with_a_trail", 1) for t in trails) <= CRITERIA["trail_frames_max"],
        "ring_clean": whole and all(r.get("reference_found") and r.get("frames_checked", 0) > 0
                                    and r.get("frames_over_max", 1) == 0 for r in rings),
        "drag_misses_away": [d.get("misses_away") for d in drags],
        "drag_frames_away": [(d.get("coverage") or {}).get("frames_away") for d in drags],
        "ring_most_pixels": [r.get("most_pixels_in_a_frame") for r in rings],
        "ring_frames_checked": [r.get("frames_checked") for r in rings],
        "trail_frames": [t.get("frames_with_a_trail") for t in trails],
        "square_corner_frames": [t.get("frames_with_square_corners") for t in trails],
    }
    out["passes"] = all(out[line] for line in PASS_LINES)
    out["failing"] = [line for line in PASS_LINES if not out[line]]
    return out


# --- the check ------------------------------------------------------------------

def run(out: Path, work: Path, src: Path) -> dict:
    """The display check, its files in *out*, its recording in *work*, the
    page's fonts from the checkout *src*. Returns summary.json's content."""
    global OUT, WORK, LOGS
    from playwright.sync_api import sync_playwright

    from .xsession import XServer

    OUT, WORK = out, work
    LOGS = OUT / "logs"
    for folder in (OUT, WORK, LOGS, OUT / "frames", OUT / "crops", OUT / "strips", OUT / "clips"):
        folder.mkdir(parents=True, exist_ok=True)
    SUMMARY.clear()
    CAPTURE.clear()
    SUMMARY.update(runner=os.environ.get("RUNNER_NAME"), errors=[], criteria=CRITERIA,
                   time_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    interrupted = None
    try:
        SUMMARY["container"] = phase("container", chrome.container_info)
        SUMMARY["vulkan"] = phase("vulkan", chrome.choose_vulkan)
        url = serve_page(src)
        log(f"page at {url}")
        with sync_playwright() as pw:
            xs = XServer(LOGS)
            try:
                SUMMARY["xserver"] = phase("xserver", xs.start)
                if SUMMARY["xserver"]:
                    phase("picom", run_x, pw, url, xs)
                    write_json("capture.json", CAPTURE)
            finally:
                xs.stop()
    except BaseException as exc:  # the job's time limit interrupts too
        SUMMARY["errors"].append({"phase": "run", "error": repr(exc), "traceback": traceback.format_exc()[-4000:]})
        if not isinstance(exc, Exception):
            interrupted = exc
    finally:
        write_json("capture.json", CAPTURE)
        if CAPTURE.get("picom"):
            SUMMARY["picom"] = {}
            phase("analyze picom", analyze_x, CAPTURE["picom"], SUMMARY["picom"])
        SUMMARY["verdict"] = phase("verdict", session_verdict, SUMMARY.get("picom") or {})
        SUMMARY["files"] = sorted(str(p.relative_to(OUT)) for p in OUT.rglob("*") if p.is_file())
        write_json("summary.json", SUMMARY)
        log(f"summary written; {len(SUMMARY['errors'])} error(s)")
    if interrupted is not None:
        raise interrupted
    return SUMMARY


def hand_back(folder: Path) -> None:
    """The container runs as root; what it wrote goes back to the runner's user."""
    uid, gid = os.environ.get("HOST_UID"), os.environ.get("HOST_GID")
    if not uid or not gid or os.getuid() != 0 or not folder.exists():
        return
    for path in [folder, *folder.rglob("*")]:
        try:
            os.chown(path, int(uid), int(gid))
        except OSError:
            pass

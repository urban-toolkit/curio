#!/usr/bin/env python3
"""The guide 2x check: step 4 of the guide 2x re-record plan (diag/guide-2x only).

Runs in the image of the Dockerfile beside it, as root for the GPU's device
files (what it writes goes back to the job's user), with the checkout
read-only at --src and the artifact folder at --out. Four sessions:

1. *before*: Chrome headless (--headless=new, launched as the e2e conftest
   launches it) at 1280x752, device scale 2. Its screencast (JPEG 90) records a
   3 s glide of Playwright's mouse, a still beside page.screenshot(), and the
   drag of the tile onto the drop area with Playwright's mouse, which never
   starts an OS drag: the drag as headless recordings show it today.
2. to 4. *plain*, *xcompmgr* and *picom*: Xvfb at 2560x1504 with no
   compositing manager, then with each of two, headed Chrome in kiosk mode on
   it at device scale 2, recorded by ffmpeg's x11grab with the X cursor drawn
   in. Every move, click, key and drag on camera goes through XTest, the same
   sequence in each: cursor poses (arrow, text, hand, grab), a 3 s glide, a
   still beside page.screenshot(), a click, a line typed into a field, and four
   real drags of the tile onto the drop area, each judged on its own.

The pick, fixed before any run: plain if it passes every line, else the first
compositing session that does; the method must pass on both machines.

Nothing is drawn over the page in any session, nor on the strips' frames.
Then it reads the frames and writes summary.json, capture.json, frames, crops,
strips and review clips into --out. A failed part is reported in
summary.json's errors; nothing stands in for it.
"""

from __future__ import annotations

import argparse
import base64
import functools
import glob
import importlib.metadata
import importlib.util
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import frames as fr  # noqa: E402

CSS_W, CSS_H, SCALE = 1280, 752, 2
PX_W, PX_H = CSS_W * SCALE, CSS_H * SCALE
GLIDE_START, GLIDE_END, PARK = (40.0, 104.0), (600.0, 336.0), (612.0, 450.0)
GLIDE_SECONDS, DRAG_SECONDS = 3.0, 1.0
#: Where the press lands on the tile, in its CSS pixels: its plain left part.
GRAB = (44.0, 24.0)
EGL_ICD = "/etc/guide-2x/nvidia_egl_icd.json"
CHROME_CANDIDATES = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                     "/usr/bin/chromium-browser", "/usr/bin/chromium")
#: The X sessions, in order: (name, compositing manager or None).
SESSIONS = (("plain", None), ("xcompmgr", "xcompmgr"), ("picom", "picom"))
#: Where each drag lets go, in CSS pixels from the drop area's center.
DROP_OFFSETS = ((0.0, 0.0), (-160.0, -50.0), (160.0, 40.0), (60.0, -70.0))
#: Typed into the field at 12 characters a second, Shift held where a
#: character needs it.
TYPE_TEXT = 'Air temperature, 2x: df["temp"].mean() + 1_000'
CRITERIA = {
    "text_mad_max": 3.0,
    "text_laplacian_ratio": [0.85, 1.15],
    "distinct_frames_per_second_min": 25,
    # Every frame from the pointer leaving the tile to the release shows the
    # drag image under it, in every drag.
    "drag_misses_away_max": 0,
    "drags_per_session": len(DROP_OFFSETS),
    "page_only_share_max": 0.001,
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


def run(cmd: list[str], timeout: float = 60) -> dict:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return {"rc": None, "error": "not found"}
    except subprocess.TimeoutExpired:
        return {"rc": None, "error": f"timed out after {timeout:.0f} s"}
    return {"rc": done.returncode, "out": done.stdout.strip()[-4000:], "err": done.stderr.strip()[-2000:]}


def version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


# --- setup -------------------------------------------------------------------

def container_info() -> dict:
    info = {
        "uid": os.getuid(),
        "chrome": run(["google-chrome", "--version"]).get("out"),
        "ffmpeg": (run(["ffmpeg", "-version"]).get("out") or "").splitlines()[:1],
        "playwright": version("playwright"),
        "python_xlib": version("python-xlib"),
        "numpy": version("numpy"),
        "pillow": version("pillow"),
        "nvidia_smi_L": run(["nvidia-smi", "-L"]),
        "nproc": run(["nproc"]).get("out"),
    }
    try:
        info["loadavg"] = Path("/proc/loadavg").read_text().strip()
    except OSError:
        pass
    return info


def choose_vulkan() -> dict:
    """NVIDIA's Vulkan driver through its EGL library when the container has
    it, as on the arcade runners; vulkaninfo says what Vulkan then sees."""
    egl = sorted(glob.glob("/usr/lib/x86_64-linux-gnu/libEGL_nvidia.so*") + glob.glob("/usr/lib64/libEGL_nvidia.so*"))
    out = {
        "libEGL_nvidia": egl,
        "icd_files": sorted(glob.glob("/etc/vulkan/icd.d/*") + glob.glob("/usr/share/vulkan/icd.d/*")),
        "VK_ICD_FILENAMES_before": os.environ.get("VK_ICD_FILENAMES"),
    }
    if egl and not os.environ.get("VK_ICD_FILENAMES"):
        os.environ["VK_ICD_FILENAMES"] = EGL_ICD
        os.environ["VK_DRIVER_FILES"] = EGL_ICD
    out["VK_ICD_FILENAMES"] = os.environ.get("VK_ICD_FILENAMES")
    vk = run(["vulkaninfo", "--summary"], timeout=60)
    out["vulkaninfo_rc"] = vk.get("rc")
    out["vulkaninfo"] = [line.strip() for line in (vk.get("out") or "").splitlines()
                         if any(key in line for key in ("deviceName", "deviceType", "driverName", "apiVersion"))][:12]
    if vk.get("rc") != 0:
        out["vulkaninfo_err"] = (vk.get("err") or vk.get("error") or "")[-1200:]
    return out


def cursor_theme() -> str:
    for theme in ("Adwaita", "DMZ-White"):
        if Path(f"/usr/share/icons/{theme}/cursors").is_dir():
            return theme
    return "default"


def find_chrome() -> str:
    """The system Chrome, as conftest.py's _find_system_chrome finds it on Linux."""
    for path in CHROME_CANDIDATES:
        if os.path.isfile(path):
            return path
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("no Chrome in the container")


def chrome_flags(src: Path):
    """utk_curio/backend/tests/_support/chrome_flags.py, loaded by its path:
    it has no side effects, and the package around it imports the backend."""
    path = src / "utk_curio" / "backend" / "tests" / "_support" / "chrome_flags.py"
    spec = importlib.util.spec_from_file_location("chrome_flags", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def gpu_kind(gpu: dict | None, webgl: dict | None) -> dict:
    gpu, webgl = gpu or {}, webgl or {}
    said = json.dumps(gpu.get("info") or {}).lower()
    if not gpu.get("adapter"):
        webgpu = "none"
    elif gpu.get("fallback") or any(k in said for k in ("swiftshader", "llvmpipe", "lavapipe")):
        webgpu = "software"
    elif "nvidia" in said:
        webgpu = "hardware"
    else:
        webgpu = "unknown"
    renderer = f"{webgl.get('unmaskedRenderer') or ''} {webgl.get('renderer') or ''}".lower()
    if not renderer.strip():
        gl = "none"
    elif any(k in renderer for k in ("swiftshader", "llvmpipe", "lavapipe", "software")):
        gl = "software"
    elif "nvidia" in renderer:
        gl = "hardware"
    else:
        gl = "unknown"
    return {"webgpu": webgpu, "webgl": gl}


# --- 1. before: headless Chrome's screencast ----------------------------------

class Screencast:
    """Chrome's screencast over a CDP session of its own: each frame is
    acknowledged at once and written by a thread with its metadata."""

    def __init__(self, page, folder: Path, fmt: str = "jpeg", quality: int = 90):
        self.page, self.folder, self.fmt, self.quality = page, folder, fmt, quality
        self.ext = "jpg" if fmt == "jpeg" else "png"
        folder.mkdir(parents=True, exist_ok=True)
        self.frames: list[dict] = []
        self.count = 0
        self.ack_errors: list[str] = []
        self.queue: queue.Queue = queue.Queue()
        self.writer = threading.Thread(target=self._write, daemon=True)
        self.cdp = None
        self.started = self.stopped = None

    def _on_frame(self, params: dict) -> None:
        arrival = time.time()
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except Exception as exc:
            self.ack_errors.append(repr(exc))
        index = self.count
        self.count += 1
        self.queue.put((index, params.get("data", ""), params.get("metadata") or {}, arrival))

    def _write(self) -> None:
        while True:
            item = self.queue.get()
            if item is None:
                return
            index, data, meta, arrival = item
            raw = base64.b64decode(data)
            path = self.folder / f"{index:05d}.{self.ext}"
            path.write_bytes(raw)
            self.frames.append({"index": index, "file": str(path), "timestamp": meta.get("timestamp"),
                                "arrival": arrival, "bytes": len(raw), "crc": zlib.crc32(raw), "metadata": meta})

    def start(self) -> None:
        self.writer.start()
        self.cdp = self.page.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._on_frame)
        self.cdp.send("Page.enable")
        params = {"format": self.fmt, "maxWidth": PX_W, "maxHeight": PX_H, "everyNthFrame": 1}
        if self.fmt == "jpeg":
            params["quality"] = self.quality
        self.cdp.send("Page.startScreencast", params)
        self.started = time.time()

    def stop(self) -> None:
        try:
            self.cdp.send("Page.stopScreencast")
        finally:
            self.stopped = time.time()
            self.page.wait_for_timeout(400)
            try:
                self.cdp.detach()
            except Exception:
                pass
            self.queue.put(None)
            self.writer.join(timeout=180)
            self.frames.sort(key=lambda f: f["index"])


def paced_playwright(page, path, seconds: float, moves: list, rate: float = 120.0) -> tuple[float, float]:
    """Playwright's mouse along path(u); waits through Playwright, so the
    screencast's frames keep coming."""
    t0 = time.time()
    k = 0
    while True:
        u = min((time.time() - t0) / seconds, 1.0)
        x, y = path(u)
        page.mouse.move(x, y)
        moves.append([time.time(), round(x, 2), round(y, 2)])
        if u >= 1.0:
            break
        k += 1
        delay = t0 + k / rate - time.time()
        if delay > 0.002:
            page.wait_for_timeout(delay * 1000)
    return t0, time.time()


def run_before(pw, url: str, chrome: str, flags) -> dict:
    headless, args = flags.launch_flags(sys.platform, True, "hardware")
    args = [*args, "--hide-scrollbars", f"--force-device-scale-factor={SCALE}"]
    out: dict = {"launch": {"executable": chrome, "headless_option": headless, "args": args}, "console": []}
    CAPTURE["before"] = out
    browser = pw.chromium.launch(executable_path=chrome, headless=headless, args=args, timeout=90000)
    out["chrome"] = browser.version
    try:
        context = browser.new_context(viewport={"width": CSS_W, "height": CSS_H}, device_scale_factor=SCALE)
        page = context.new_page()
        watch_console(page, out["console"])
        page.goto(url, wait_until="load")
        wait_ready(page)
        out["page"] = page_state(page)
        rects = out["page"]["rects"]
        moves: list = []
        out["moves"] = moves
        cast = Screencast(page, WORK / "before" / "frames")
        page.mouse.move(*GLIDE_START)
        moves.append([time.time(), *GLIDE_START])
        page.wait_for_timeout(300)
        cast.start()
        page.wait_for_timeout(400)
        try:
            out["glide"] = paced_playwright(page, wave(GLIDE_START, GLIDE_END), GLIDE_SECONDS, moves)
            paced_playwright(page, line(GLIDE_END, PARK), 0.4, moves)
            page.wait_for_timeout(1000)
            shot0 = time.time()
            page.screenshot(path=str(WORK / "before" / "screenshot.png"))
            out["screenshot"] = [shot0, time.time()]
            page.wait_for_timeout(300)

            # The drag with Playwright's mouse, as Curio's own mouse drag helper
            # makes it: press, move past the threshold, wait for dragstart, go.
            tile, drop = rects["tile"], rects["drop"]
            press = (tile["x"] + GRAB[0], tile["y"] + GRAB[1])
            target = center(drop)
            page.evaluate("() => window.__check.reset()")
            paced_playwright(page, line(PARK, press), 0.6, moves)
            page.wait_for_timeout(400)
            page.mouse.down()
            out["press"] = time.time()
            page.wait_for_timeout(300)
            here = press
            for i in range(1, 5):
                here = (press[0] + 3 * i, press[1])
                page.mouse.move(*here)
                moves.append([time.time(), *here])
            try:
                page.wait_for_function("() => window.__check.dragLog.some((e) => e.type === 'dragstart')", timeout=5000)
                out["dragstart_seen"] = True
            except Exception:
                out["dragstart_seen"] = False
            out["drag_glide"] = paced_playwright(page, line(here, target), DRAG_SECONDS, moves)
            page.wait_for_timeout(150)
            out["release_at"] = time.time()
            page.mouse.up()
            out["release"] = time.time()
            page.wait_for_timeout(1200)
        finally:
            cast.stop()
            out["screencast"] = {"started": cast.started, "stopped": cast.stopped, "frames": cast.frames,
                                 "ack_errors": cast.ack_errors[:20]}
        out["drag"] = drag_state(page)
        context.close()
    finally:
        browser.close()
    return out


# --- 2 and 3: headed Chrome on a real X display -------------------------------

def chrome_window(windows: list[dict]) -> dict | None:
    chrome = [w for w in windows if "chrome" in json.dumps(w.get("class") or w.get("name") or "").lower()]
    pool = chrome or [w for w in windows if "width" in w]
    return max(pool, key=lambda w: w.get("width", 0) * w.get("height", 0)) if pool else None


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


def run_x(pw, url: str, chrome: str, flags, xs, name: str, compositor: str | None) -> dict:
    from xsession import Compositor, Keyboard, Pointer, Recorder

    out: dict = {"console": [], "compositor": None}
    CAPTURE[name] = out
    comp = None
    if compositor:
        comp = Compositor(xs, LOGS, compositor)
        out["compositor"] = comp.start()
    out["compositor_owner_at_start"] = xs.compositor_owner()
    pointer = Pointer(xs)
    keyboard = Keyboard(xs)
    out["pointer_log"] = pointer.log
    out["buttons"] = pointer.buttons
    out["key_log"] = keyboard.log
    pointer.move(PX_W - 40, PX_H - 40)
    theme = cursor_theme()
    gpu_args = [a for a in flags.HARDWARE if a != "--headless=new"]
    args = [*gpu_args, "--kiosk", "--no-first-run", "--no-default-browser-check",
            f"--force-device-scale-factor={SCALE}", "--hide-scrollbars",
            "--window-position=0,0", f"--window-size={CSS_W},{CSS_H}"]
    env = {**os.environ, **xs.env(), "XCURSOR_THEME": theme, "XCURSOR_SIZE": "48"}
    out["launch"] = {"executable": chrome, "args": args, "ignore_default_args": ["--enable-automation"],
                     "XCURSOR_THEME": theme, "XCURSOR_SIZE": "48", "DISPLAY": xs.name}
    recorder = None
    try:
        context = pw.chromium.launch_persistent_context(
            str(WORK / f"profile-{name}"), executable_path=chrome, headless=False, args=args,
            ignore_default_args=["--enable-automation"], no_viewport=True, env=env, timeout=90000)
    except BaseException:
        # The next session must not start under this one's compositing manager.
        if comp is not None:
            out["compositor_stop"] = comp.stop()
        raise
    try:
        page = context.pages[0] if context.pages else context.new_page()
        watch_console(page, out["console"])
        page.goto(url, wait_until="load")
        wait_ready(page)
        out["window_at_load"] = page.evaluate("() => window.__check.windowInfo()")
        windows = xs.windows()
        out["x_windows_at_load"] = windows
        win = chrome_window(windows)
        if win and (win["x"], win["y"], win["width"], win["height"]) != (0, 0, PX_W, PX_H):
            # What a window manager would do for a full-screen window.
            xs.place_fullscreen(win["id"])
            time.sleep(1.0)
            out["window_placed"] = {"was": win, "now": chrome_window(xs.windows())}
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

        recorder = Recorder(xs, WORK / f"x-{name}.mkv", LOGS)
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
            shot = WORK / f"x-{name}-pose-{pose}.png"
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
        page.screenshot(path=str(WORK / f"x-{name}-screenshot.png"))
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
            if comp is not None:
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


def analyze_before(cap: dict, out: dict) -> dict:
    """*out* fills as it goes, so a failure keeps what came before it."""
    frames = cap["screencast"]["frames"]
    out.update({"chrome": cap.get("chrome"), "launch": cap.get("launch")})
    page = cap.get("page") or {}
    out["window"] = page.get("window")
    out["fonts"] = page.get("fonts")
    out["webgpu"] = page.get("gpu")
    out["webgl"] = page.get("webgl")
    out["gpu_kind"] = gpu_kind(page.get("gpu"), page.get("webgl"))
    sizes: dict = {}
    for f in frames:
        meta = f.get("metadata") or {}
        with fr.Image.open(f["file"]) as im:
            f["size"] = list(im.size)
        key = f"{f['size'][0]}x{f['size'][1]}"
        sizes[key] = sizes.get(key, 0) + 1
        ts = f.get("timestamp")
        f["t"] = ts if isinstance(ts, (int, float)) and abs(ts - f["arrival"]) < 5 else f["arrival"]
        f["meta_device"] = [meta.get("deviceWidth"), meta.get("deviceHeight"), meta.get("pageScaleFactor")]
    frames.sort(key=lambda f: f["t"])
    out["frames"] = {"count": len(frames), "sizes": sizes, "all_2560x1504": sizes == {f"{PX_W}x{PX_H}": len(frames)} and bool(frames),
                     "timestamps": "metadata" if frames and frames[0]["t"] == frames[0].get("timestamp") else "arrival",
                     "first_metadata": frames[0].get("metadata") if frames else None,
                     "ack_errors": cap["screencast"].get("ack_errors")}
    times = [f["t"] for f in frames]
    if cap.get("glide"):
        out["pace"] = fr.pace(times, [f["crc"] for f in frames], *cap["glide"])
    if cap.get("screenshot") and frames:
        still = last_at([[f["t"], f] for f in frames], cap["screenshot"][0] - 0.05)
        if still:
            still = still[1]
            frame = fr.load_rgb(Path(still["file"]))
            shot = fr.load_rgb(WORK / "before" / "screenshot.png")
            scale = frame.shape[1] / CSS_W
            out["still"] = {"frame": still["index"], "size": [frame.shape[1], frame.shape[0]],
                            "screenshot_size": [shot.shape[1], shot.shape[0]]}
            out["sharpness"] = crops_for(frame, shot, page["rects"], (scale, scale), (0, 0), shot.shape[1] / CSS_W, "before")
            shutil.copy(still["file"], OUT / "frames" / f"before-still.{Path(still['file']).suffix[1:]}")
            shutil.copy(WORK / "before" / "screenshot.png", OUT / "frames" / "before-screenshot.png")
    if cap.get("press") and cap.get("release"):
        rects = page["rects"]
        moves = cap["moves"]
        drag_frames = [f for f in frames if cap["press"] <= f["t"] <= cap["release"]]
        rows, thumbs = [], []
        picks = set(pick_evenly(len(drag_frames), 8))
        for i, f in enumerate(drag_frames):
            frame = fr.load_rgb(Path(f["file"]))
            scale = frame.shape[1] / CSS_W
            m = last_at(moves, f["t"])
            if not m:
                continue
            pointer = (m[1] * scale, m[2] * scale)
            tile = fr.scaled(rects["tile"], scale)
            row = fr.drag_frame(frame, pointer, tile, (GRAB[0] * scale, GRAB[1] * scale), scale)
            row.update(t=round(f["t"] - cap["press"], 3), frame=f["index"])
            rows.append(row)
            if i in picks:
                thumbs.append(fr.thumb(frame, f"+{row['t']:.2f} s after the press"))
            if i == len(drag_frames) // 2:
                shutil.copy(f["file"], OUT / "frames" / f"before-drag-mid.{Path(f['file']).suffix[1:]}")
        fr.strip(thumbs, OUT / "strips" / "drag-before.png")
        out["drag"] = {"dropped": (cap.get("drag") or {}).get("label", "").startswith("Dropped: Data Loading"),
                       "label": (cap.get("drag") or {}).get("label"), "events": (cap.get("drag") or {}).get("events"),
                       "dragstart_seen": cap.get("dragstart_seen"), "coverage": fr.coverage(rows), "rows": rows}
    out["clip"] = fr.encode_stills([(f["t"], Path(f["file"])) for f in frames], OUT / "clips" / "before.mp4", (PX_W, PX_H))
    out["console"] = cap.get("console", [])[-30:]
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


def analyze_x(cap: dict, name: str, out: dict) -> dict:
    """*out* fills as it goes, so a failure keeps what came before it."""
    out.update({"launch": cap.get("launch"), "compositor": cap.get("compositor"),
                "compositor_owner_at_start": cap.get("compositor_owner_at_start"),
                "compositor_stop": cap.get("compositor_stop")})
    page = cap.get("page") or {}
    out["window"] = page.get("window")
    out["window_at_load"] = cap.get("window_at_load")
    out["window_placed"] = cap.get("window_placed")
    out["x_windows"] = cap.get("x_windows")
    out["x_windows_mid_drag"] = cap.get("x_windows_mid_drag")
    out["calibration"] = cap.get("calibration")
    out["fonts"] = page.get("fonts")
    out["webgpu"] = page.get("gpu")
    out["webgl"] = page.get("webgl")
    out["gpu_kind"] = gpu_kind(page.get("gpu"), page.get("webgl"))
    out["recorder"] = {"start": cap.get("recorder"), "stop": cap.get("recorder_stop")}
    mkv = WORK / f"x-{name}.mkv"
    if not mkv.exists():
        out["error"] = "no recording"
        return out
    raw_times = fr.packet_times(mkv)
    if raw_times and raw_times[0] < 5.0:
        # The file's times start at zero after all: ffmpeg's log names where
        # the grab's clock stood at the first frame.
        start = ffmpeg_input_start(LOGS / f"ffmpeg-x-{name}.log")
        if start is not None:
            raw_times = [t + start for t in raw_times]
    clock = frame_clock(raw_times, (cap.get("recorder") or {}).get("started") or {"monotonic": 0, "wall": 0})
    times = [t + clock["shift"] for t in raw_times]
    gaps = [b - a for a, b in zip(times, times[1:])]
    out["frames"] = {"count": len(times), "size": [PX_W, PX_H], "clock": clock["clock"],
                     "seconds": round(times[-1] - times[0], 2) if times else 0,
                     "frames_per_second": round((len(times) - 1) / (times[-1] - times[0]), 2) if len(times) > 1 else None,
                     "largest_gap_ms": round(max(gaps) * 1000, 1) if gaps else None,
                     "lossless_bytes": mkv.stat().st_size}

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
            want(g0 + (g1 - g0) * u, ("save", f"x-{name}-drag-{k + 1}.png"))
    if drags and drags[0].get("release"):
        want(drags[0]["release"] + 0.6, ("save", f"x-{name}-dropped.png"))
    typing = cap.get("typing") or {}
    if typing.get("times"):
        want(typing["times"][1] + 0.7, ("save", f"x-{name}-typed.png"))
    # Each frame from a drag's press to its release, by drag.
    drag_of: dict[int, int] = {}
    picks: set[int] = set()
    for k, d in enumerate(drags):
        if d.get("press") and d.get("release"):
            idx = [i for i, t in enumerate(times) if d["press"] <= t <= d["release"]]
            drag_of.update((i, k) for i in idx)
            picks.update(idx[j] for j in pick_evenly(len(idx), 8))
    geo = cap.get("drag_geometry") or {}

    crcs: list[int] = []
    rows: list[list[dict]] = [[] for _ in drags]
    thumbs: list[list] = [[] for _ in drags]
    for i, frame in enumerate(fr.decode(mkv, PX_W, PX_H)):
        if i >= len(times):
            break
        crcs.append(fr.crc(frame))
        for kind, what in wanted.get(i, []):
            if kind == "pose":
                info = cap["poses"][what]
                shot = fr.load_rgb(Path(info["file"]))
                fr.save_png(frame, OUT / "frames" / f"x-{name}-cursor-{what}.png")
                # In the page's pixels, where the screenshot lines up.
                part = page_part(frame, shot, fo)
                at = (info["screen"][0] - fo[0], info["screen"][1] - fo[1])
                box = (fr.cursor_box(part, shot, at) if part is not None
                       else {"error": "the screenshot does not fit the frame at the calibrated offset"})
                out.setdefault("cursor", {})[what] = {"frame": i, "at": info["screen"], **(box or {"box": None})}
            elif kind == "still":
                shot_path = WORK / f"x-{name}-screenshot.png"
                shot = fr.load_rgb(shot_path)
                fr.save_png(frame, OUT / "frames" / f"x-{name}-still.png")
                shutil.copy(shot_path, OUT / "frames" / f"x-{name}-screenshot.png")
                out["still"] = {"frame": i, "screenshot_size": [shot.shape[1], shot.shape[0]]}
                out["sharpness"] = crops_for(frame, shot, rects, fs, fo, shot.shape[1] / CSS_W, f"x-{name}")
                out["page_only"] = page_only(frame, shot, fo, last_at(plog, times[i]))
            elif kind == "save":
                fr.save_png(frame, OUT / "frames" / what)
        k = drag_of.get(i)
        if k is not None and geo:
            m = last_at(plog, times[i])
            if m:
                row = fr.drag_frame(frame, (m[1], m[2]), tuple(geo["tile_px"]), tuple(geo["grab_px"]), fs[0])
                row.update(t=round(times[i] - drags[k]["press"], 3), frame=i)
                rows[k].append(row)
                miss = not row["box_over_tile"] and not row["shown"]
                if i in picks or (miss and len(thumbs[k]) < 16):
                    label = f"drag {k + 1}, +{row['t']:.2f} s after the press" + (", no drag image" if miss else "")
                    thumbs[k].append(fr.thumb(frame, label))
    if cap.get("glide"):
        out["pace"] = fr.pace(times, crcs, *cap["glide"])
    out["drags"] = []
    for k, d in enumerate(drags):
        state = d.get("drag") or {}
        cov = fr.coverage(rows[k])
        misses = cov["frames_away"] - cov["under_pointer_away"]
        out["drags"].append({"dropped": (state.get("label") or "").startswith("Dropped: Data Loading"),
                             "label": state.get("label"), "events": state.get("events"),
                             "coverage": cov, "misses_away": misses,
                             "x_windows_mid_drag": d.get("x_windows_mid_drag"), "rows": rows[k]})
        if k == 0 or misses:
            fr.strip(thumbs[k], OUT / "strips" / f"drag-x-{name}-{k + 1}.png")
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
    out["clip"] = fr.encode_recording(mkv, OUT / "clips" / f"x-{name}.mp4")
    if mkv.stat().st_size <= 150 * 1024 * 1024:
        (OUT / "lossless").mkdir(exist_ok=True)
        shutil.copy(mkv, OUT / "lossless" / mkv.name)
        out["lossless_uploaded"] = True
    else:
        out["lossless_uploaded"] = False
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
    diff = fr.np.abs(frame.astype(fr.np.int16) - shot.astype(fr.np.int16)).max(axis=-1) > 24
    if pointer_entry:
        x, y = int(pointer_entry[1]), int(pointer_entry[2])
        diff[max(y - 200, 0):y + 200, max(x - 200, 0):x + 200] = False
    ys, xs = fr.np.nonzero(diff)
    out = {"share_differing": round(float(diff.mean()), 6), "window_offset": list(offset)}
    if xs.size:
        out["differing_box"] = [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
    return out


PASS_LINES = ("window_1280x752_at_2x", "text_matches_screenshot", "pace_ok", "page_only_on_screen",
              "webgpu_hardware", "webgpu_drawn_in_frames", "click_landed", "typing_landed",
              "every_drag_dropped", "drag_image_every_frame")


def session_verdict(s: dict) -> dict:
    text = ((s.get("sharpness") or {}).get("text") or {})
    lo, hi = CRITERIA["text_laplacian_ratio"]
    ratio = text.get("laplacian_ratio")
    window = s.get("window") or {}
    drags = s.get("drags") or []
    typing = s.get("typing") or {}
    out = {
        "window_1280x752_at_2x": (window.get("innerWidth"), window.get("innerHeight"), window.get("devicePixelRatio")) == (CSS_W, CSS_H, SCALE),
        "text_matches_screenshot": bool(text) and text.get("mad", 99) <= CRITERIA["text_mad_max"] and ratio is not None and lo <= ratio <= hi,
        "pace_ok": ((s.get("pace") or {}).get("distinct_per_second") or 0) >= CRITERIA["distinct_frames_per_second_min"],
        "page_only_on_screen": ((s.get("page_only") or {}).get("share_differing", 1) <= CRITERIA["page_only_share_max"]),
        "webgpu_hardware": (s.get("gpu_kind") or {}).get("webgpu") == "hardware",
        "webgpu_drawn_in_frames": bool((s.get("sharpness") or {}).get("gpu_drawn_in_frame")),
        "click_landed": (s.get("click") or {}).get("clicks") == 1,
        "typing_landed": bool(typing.get("value_matches") and typing.get("has_focus") and typing.get("all_trusted")),
        "every_drag_dropped": len(drags) == CRITERIA["drags_per_session"] and all(d.get("dropped") for d in drags),
        "drag_image_every_frame": len(drags) == CRITERIA["drags_per_session"] and all(
            d["coverage"]["frames_away"] > 0 and d["misses_away"] <= CRITERIA["drag_misses_away_max"] for d in drags),
        "drag_misses_away": [d.get("misses_away") for d in drags],
        "drag_frames_away": [d["coverage"]["frames_away"] for d in drags],
    }
    out["passes"] = all(out[line] for line in PASS_LINES)
    return out


def verdict(summary: dict) -> dict:
    before = (summary.get("before") or {}).get("drag") or {}
    sessions = {name: session_verdict(summary.get(name) or {}) for name, _ in SESSIONS}
    passing = [name for name, _ in SESSIONS if sessions[name]["passes"]]
    return {
        "sessions": sessions,
        "before": {"drop_landed": before.get("dropped"),
                   "drag_image_frames": (before.get("coverage") or {}).get("under_pointer")},
        "pick": passing[0] if passing else None,
        "pick_rule": "plain if it passes every line, else the first compositing session that does; "
                     "the method must pass on both machines",
        "criteria": CRITERIA,
    }


# --- main ---------------------------------------------------------------------

def main() -> int:
    global OUT, WORK, LOGS
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", required=True, type=Path, help="the checkout (read-only)")
    parser.add_argument("--out", required=True, type=Path, help="the artifact folder")
    parser.add_argument("--work", default=Path("/tmp/guide-2x-work"), type=Path)
    args = parser.parse_args()
    OUT, WORK = args.out, args.work
    LOGS = OUT / "logs"
    for folder in (OUT, WORK, LOGS, OUT / "frames", OUT / "crops", OUT / "strips", OUT / "clips"):
        folder.mkdir(parents=True, exist_ok=True)
    Path(os.environ.get("HOME", "/tmp/home")).mkdir(parents=True, exist_ok=True)

    SUMMARY.update(machine=os.environ.get("MACHINE"), runner=os.environ.get("RUNNER_NAME"),
                   time_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), errors=[],
                   gpus_given=os.environ.get("GUIDE_2X_GPUS"))
    try:
        # The host probe, which the job ran before this container (probe.py).
        SUMMARY["probe"] = json.loads((OUT / "probe.json").read_text())
    except (OSError, ValueError) as exc:
        SUMMARY["probe"] = {"error": f"probe.json unread: {exc}"}
    try:
        SUMMARY["container"] = phase("container", container_info)
        SUMMARY["vulkan"] = phase("vulkan", choose_vulkan)
        chrome = find_chrome()
        flags = chrome_flags(args.src)
        url = serve_page(args.src)
        log(f"page at {url}, Chrome at {chrome}")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            phase("before", run_before, pw, url, chrome, flags)
            write_json("capture.json", CAPTURE)
            from xsession import XServer
            xs = XServer(LOGS)
            try:
                SUMMARY["xserver"] = phase("xserver", xs.start)
                if SUMMARY["xserver"]:
                    for name, compositor in SESSIONS:
                        phase(name, run_x, pw, url, chrome, flags, xs, name, compositor)
                        write_json("capture.json", CAPTURE)
            finally:
                xs.stop()
        write_json("capture.json", CAPTURE)
    except BaseException as exc:  # an interrupt from the job's time limit too
        SUMMARY["errors"].append({"phase": "main", "error": repr(exc), "traceback": traceback.format_exc()[-4000:]})
    finally:
        write_json("capture.json", CAPTURE)
        if "before" in CAPTURE and CAPTURE["before"].get("screencast"):
            SUMMARY["before"] = {}
            phase("analyze before", analyze_before, CAPTURE["before"], SUMMARY["before"])
        for name, _ in SESSIONS:
            if name in CAPTURE:
                SUMMARY[name] = {}
                phase(f"analyze {name}", analyze_x, CAPTURE[name], name, SUMMARY[name])
        SUMMARY["verdict"] = phase("verdict", verdict, SUMMARY)
        SUMMARY["files"] = sorted(str(p.relative_to(OUT)) for p in OUT.rglob("*") if p.is_file())
        write_json("summary.json", SUMMARY)
        log(f"summary written; {len(SUMMARY['errors'])} error(s)")
        hand_back(OUT)
    return 0


def hand_back(folder: Path) -> None:
    """The container runs as root; what it wrote goes back to the runner's user."""
    uid, gid = os.environ.get("HOST_UID"), os.environ.get("HOST_GID")
    if not uid or not gid or os.getuid() != 0:
        return
    for path in [folder, *folder.rglob("*")]:
        try:
            os.chown(path, int(uid), int(gid))
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

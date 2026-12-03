"""Curio itself on the recorder: this job's stack's projects page in the kiosk
Chrome, signed in through the e2e harness's stub login.

The page must load with its Rubik font, the app's own WebGPU probe
(utils/webgpu.py) must find an adapter, and a hardware one, and a frame
recorded after a 3 s glide of the real pointer must equal Chrome's 2x
screenshot away from the cursor. The screenshot, that frame and a crf 14 clip
are kept; the recording stays in the work folder.
"""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path

from . import chrome
from . import frames as fr
from .chrome import CSS_H, CSS_W, PX_H, PX_W, SCALE

USERNAME = "guidemedia"
GLIDE_START, GLIDE_END = (180.0, 220.0), (1060.0, 520.0)
GLIDE_SECONDS = 3.0
#: The share of the screen that may differ from the screenshot away from the
#: cursor, as the display check's page_only line allows.
PAGE_ONLY_SHARE_MAX = 0.001

#: ``(family) => bool``: a face of the family is loaded, not merely declared.
FONT_LOADED_JS = """(family) => !!document.fonts && [...document.fonts].some((f) =>
    (f.family || '').replace(/["']/g, '').includes(family) && f.status === 'loaded')"""

#: ``(points) => [x, y] | null``: the first point whose element nothing
#: hovers or clicks, where the pointer can rest without changing the page.
QUIET_SPOT_JS = """(points) => {
    for (const [x, y] of points) {
        const el = document.elementFromPoint(x, y);
        if (!el) continue;
        if (el.closest('a,button,input,textarea,select,label,summary,[role],[tabindex],[title],[draggable="true"],[data-project-id]')) continue;
        return [x, y];
    }
    return null;
}"""

RESULT: dict = {}


def quiet_spot(page) -> list[float]:
    points = [[x, y] for y in (CSS_H - 12, CSS_H - 60, 40) for x in range(CSS_W - 20, 0, -80)]
    return page.evaluate(QUIET_SPOT_JS, points) or [CSS_W - 8.0, CSS_H - 8.0]


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    """The projects page recorded; its files in *out*. Returns what it found."""
    from playwright.sync_api import sync_playwright

    from ..utils import stub_db_login, wait_for_projects_page, webgpu_adapter
    from ..utils.capture_waits import WEBFONT_FAMILY, _wait_for_webfont
    from . import check
    from .xsession import Compositor, Pointer, Recorder, XServer

    logs = out / "logs"
    for folder in (out, work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    RESULT.clear()
    RESULT.update(errors=[], frontend=frontend_url, backend=backend_url, console=[])
    started = time.monotonic()
    mkv = work / "curio.mkv"
    shot_path = out / "screenshot.png"
    recorder = comp = None
    try:
        RESULT["vulkan"] = chrome.choose_vulkan()
        xs = XServer(logs)
        try:
            RESULT["xserver"] = xs.start()
            comp = Compositor(xs, logs)
            RESULT["compositor"] = comp.start()
            pointer = Pointer(xs)
            RESULT["pointer_log"] = pointer.log
            pointer.move(PX_W - 8, PX_H - 8)
            try:
                with sync_playwright() as pw:
                    context, RESULT["launch"] = chrome.launch(pw, xs, work / "profile")
                    try:
                        # The address of this job's backend, as the harness's
                        # browser fixture gives every context it opens.
                        context.add_init_script(f"window.__CURIO_BACKEND_URL__ = {json.dumps(backend_url)};")
                        page = context.pages[0] if context.pages else context.new_page()
                        check.watch_console(page, RESULT["console"])
                        login = stub_db_login(page, frontend_url, backend_url, username=USERNAME,
                                              name="Guide Media", project_name="Guide check")
                        RESULT["login"] = {"user": (login.get("user") or {}).get("username"),
                                           "project": (login.get("project") or {}).get("id")}
                        page.goto(f"{frontend_url}/projects", wait_until="load")
                        wait_for_projects_page(page, timeout=60000)
                        RESULT["fonts_settled"] = _wait_for_webfont(page)
                        RESULT["rubik_loaded"] = bool(page.evaluate(FONT_LOADED_JS, WEBFONT_FAMILY))
                        placed = chrome.fill_screen(xs)
                        RESULT["x_windows"] = placed["x_windows"]
                        RESULT["window_placed"] = placed.get("placed")
                        RESULT["window"] = page.evaluate(
                            "() => ({innerWidth, innerHeight, devicePixelRatio, screenX, screenY})")
                        answer = webgpu_adapter(page)
                        RESULT["webgpu_probe"] = {"adapter": bool(answer), "said": str(answer)}
                        gpu = page.evaluate(chrome.ADAPTER_JS)
                        RESULT["webgpu"] = gpu
                        RESULT["gpu_kind"] = chrome.gpu_kind(gpu)["webgpu"]

                        def to_screen(p):
                            return (p[0] * SCALE, p[1] * SCALE)

                        rest = quiet_spot(page)
                        RESULT["rest_css"] = rest
                        pointer.glide(check.line(to_screen((CSS_W - 4, CSS_H - 4)), to_screen(GLIDE_START)), 0.6)
                        time.sleep(0.5)
                        recorder = Recorder(xs, mkv, logs)
                        RESULT["recorder"] = recorder.start()
                        time.sleep(0.8)
                        path = check.wave(GLIDE_START, GLIDE_END)
                        RESULT["glide"] = pointer.glide(lambda u: to_screen(path(u)), GLIDE_SECONDS)
                        pointer.glide(check.line(to_screen(GLIDE_END), to_screen(rest)), 0.5)
                        # Hover styles and tooltips the glide left settle.
                        time.sleep(1.5)
                        t0 = time.monotonic()
                        page.screenshot(path=str(shot_path))
                        RESULT["screenshot"] = [t0, time.monotonic()]
                        time.sleep(0.5)
                    finally:
                        try:
                            context.close()
                        finally:
                            if recorder is not None:
                                RESULT["recorder_stop"] = recorder.stop()
            finally:
                if comp is not None:
                    RESULT["compositor_stop"] = comp.stop()
        finally:
            xs.stop()
    except Exception as exc:
        RESULT["errors"].append({"phase": "record", "error": repr(exc), "traceback": traceback.format_exc()[-4000:]})
    finally:
        try:
            if mkv.exists() and RESULT.get("screenshot"):
                analyze(mkv, shot_path, out, logs)
        except Exception as exc:
            RESULT["errors"].append({"phase": "analyze", "error": repr(exc), "traceback": traceback.format_exc()[-4000:]})
        RESULT["seconds"] = round(time.monotonic() - started, 1)
        RESULT["console"] = RESULT["console"][-30:]
        (out / "summary.json").write_text(json.dumps(RESULT, indent=2, sort_keys=True, default=str) + "\n")
    return RESULT


def analyze(mkv: Path, shot_path: Path, out: Path, logs: Path) -> None:
    """The recording's pace, the still frame against the screenshot, and the clip."""
    from . import check

    times, clock = check.recording_times(mkv, RESULT.get("recorder"), logs)
    RESULT["frames"] = check.frames_summary(times, mkv, clock)
    shot = fr.load_rgb(shot_path)
    RESULT["screenshot_size"] = [shot.shape[1], shot.shape[0]]
    still_at = RESULT["screenshot"][0] - 0.05
    still = max((i for i, t in enumerate(times) if t <= still_at), default=None)
    plog = RESULT.get("pointer_log") or []
    crcs = []
    for i, frame in enumerate(fr.decode(mkv, PX_W, PX_H)):
        if i >= len(times):
            break
        crcs.append(fr.crc(frame))
        if i == still:
            fr.save_png(frame, out / "frame.png")
            RESULT["still"] = {"frame": i}
            RESULT["page_only"] = check.page_only(frame, shot, (0, 0), check.last_at(plog, times[i]))
    if RESULT.get("glide"):
        RESULT["pace"] = fr.pace(times, crcs, *RESULT["glide"])
    RESULT["clip"] = fr.encode_recording(mkv, out / "curio.mp4")


def numbers(result: dict) -> dict:
    """What summary.json keeps of the Curio part."""
    page_only = result.get("page_only") or {}
    frames = result.get("frames") or {}
    window = result.get("window") or {}
    return {
        "projects_page": bool(result.get("login")) and "rubik_loaded" in result,
        "rubik_loaded": result.get("rubik_loaded"),
        "webgpu_adapter": (result.get("webgpu_probe") or {}).get("adapter"),
        "webgpu_kind": result.get("gpu_kind"),
        "webgpu_info": (result.get("webgpu") or {}).get("info"),
        "window": [window.get("innerWidth"), window.get("innerHeight"), window.get("devicePixelRatio")],
        "screenshot_size": result.get("screenshot_size"),
        "page_only_share_differing": page_only.get("share_differing"),
        "pixels_not_equal_away_from_the_cursor": page_only.get("pixels_not_equal"),
        "frames_per_second": frames.get("frames_per_second"),
        "largest_gap_ms": frames.get("largest_gap_ms"),
        "distinct_frames_per_second_in_glide": (result.get("pace") or {}).get("distinct_per_second"),
        "seconds": result.get("seconds"),
        "errors": [f"{e.get('phase')}: {e.get('error')}" for e in result.get("errors") or []],
    }


def verdict(result: dict) -> list[str]:
    """The lines the Curio part fails, empty when it passes."""
    page_only = result.get("page_only") or {}
    window = result.get("window") or {}
    lines = {
        "no_errors": not result.get("errors"),
        "rubik_loaded": bool(result.get("rubik_loaded")),
        "webgpu_hardware": bool((result.get("webgpu_probe") or {}).get("adapter")) and result.get("gpu_kind") == "hardware",
        "window_1280x752_at_2x": (window.get("innerWidth"), window.get("innerHeight"), window.get("devicePixelRatio")) == (CSS_W, CSS_H, SCALE),
        "screenshot_2560x1504": result.get("screenshot_size") == [PX_W, PX_H],
        "frame_equals_screenshot": page_only.get("share_differing", 1) <= PAGE_ONLY_SHARE_MAX,
    }
    return [line for line, ok in lines.items() if not ok]

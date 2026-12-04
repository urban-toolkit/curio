"""Probe: a file dragged from a real file window onto the canvas.

An empty dataflow opened off camera, Chrome over the whole screen. PCManFM
(the image's file-manager.txt says whether it installed, and
file-manager-toolkit.txt which GTK it links), a GTK 3 build, drawn at 2x
(GDK_SCALE) with large icons and the recording's cursor, in Chrome's home
(chrome.HOME), starts on its emptied Documents and is put over the right of
the canvas, above Chrome, fully on screen. letters.csv is written into
Documents then, and the file's icon is found where the window changed. The
window names no cursor, so the root's, the theme's arrow, shows over it:
XFixes's image of the cursor at rest on the icon must be Breeze's left_ptr at
48.

On camera the real pointer glides to the icon and rests; the screen is
grabbed there without the cursor, the reference the drag is read against.
It presses, moves past GTK's drag threshold, carries the file onto the canvas
and releases there, XTest all the way. A second connection to the display
logs, every 10 ms, the override-redirect windows mapped (GTK draws a drag's
image in one, which moves with the pointer, and its pixels are read as it
shows), and the cursor XFixes gives, its image once per serial.

Each frame from lift to drop is read where the drag window was logged around
its time: the pixels that differ from the reference, leaving out only the
cursor's own pixels, which are found where its image is drawn within
CURSOR_SEARCH of a pointer logged then. A frame shows the image when at least
ICON_SHARE of the icon's own visible pixels (those its window holds, drawn
over the background unlike it, not under the cursor) differ, and never fewer
than IMAGE_MIN_PIXELS. A frame whose cursor is not found, whose icon would
show fewer than IMAGE_MIN_PIXELS, or whose ring around the window changed
(the background moved, so the frame is no evidence) is unreadable, not a
miss. Every readable frame off the file's own icon must show the image, at
least FRAMES_AWAY_MIN of them; the window must stay logged from lift to drop
within NEAR_POINTER_PX of the pointer and be drawn at 2x (no side under
DRAG_WINDOW_MIN); and Curio must make the file's Data Loading node.
"""

from __future__ import annotations

import bisect
import os
import subprocess
import time
from pathlib import Path

import numpy as np

from . import chrome
from . import frames as fr
from .chrome import CURSOR_SIZE, CURSOR_THEME
from .probing import Probe, common_lines, common_numbers, execute

NAME = "file_window"
USERNAME = "guideprobe_files"
CSV_NAME = "letters.csv"
CSV_TEXT = "letter,count\na,5\nb,3\nc,8\nd,2\ne,6\n"
DATA_LOADING = "curio.builtin/data-loading"
FILE_MANAGER = "/usr/bin/pcmanfm"
#: The image's notes on the file manager (its Dockerfile).
FILE_MANAGER_NOTES = Path("/etc/guide-media")
#: PCManFM's window, in screen pixels: x, y, width, height, over the right
#: of the canvas, above the version strip.
WINDOW = (1560, 300, 920, 860)
#: The version strip at the screen's foot, which the cutter drops.
STRIP_PX = 64
#: How long the window, the file in it and the drop's node may take, in seconds.
WINDOW_S, FILE_S, LAND_S = 25.0, 8.0, 45.0
#: A pixel differs from the reference when a channel differs by more than
#: IMAGE_LEVEL. A frame shows the drag image when at least ICON_SHARE of the
#: icon's visible pixels differ, and never fewer than IMAGE_MIN_PIXELS (the
#: least round 1 asked).
IMAGE_LEVEL, ICON_SHARE, IMAGE_MIN_PIXELS = 10, 0.5, 300
#: A frame is read against the logs from FRAME_SLACK_S before its time to
#: FRAME_SLACK_S after it (a frame at 30 a second), and the newest before.
FRAME_SLACK_S = 0.034
#: The cursor's image is looked for this far around each pointer logged
#: then, in screen pixels, and found where at least CURSOR_MATCH_MIN of its
#: opaque pixels are drawn exactly (within 2 in a channel).
CURSOR_SEARCH, CURSOR_MATCH_MIN = 12, 0.8
#: The drag window's logged places then are joined and widened by ALIGN
#: pixels; the ring is RING pixels around that, and a frame whose ring has
#: more than RING_MAX_SHARE of its pixels changed, or RING_MAX_FLOOR,
#: whichever is more, is unreadable.
ALIGN, RING, RING_MAX_SHARE, RING_MAX_FLOOR = 8, 12, 0.02, 40
#: The fewest readable frames off the file's icon, from lift to drop, a drag
#: is read on.
FRAMES_AWAY_MIN = 8
#: The longest the drag image's window may go unlogged between lift and drop.
IMAGE_GAP_MAX_S = 0.25
#: The drag image's window is the override-redirect window within this many
#: screen pixels of the pointer most often from press to drop, and stays this
#: near it from lift to drop.
NEAR_POINTER_PX = 96
#: The drag window's least side at 2x: GTK's 32-pixel icon is 64 there.
DRAG_WINDOW_MIN = 48

PCMANFM_CONF = """[config]
bm_open_method=0

[volume]
mount_on_startup=0
mount_removable=0
autorun=0

[ui]
always_show_tabs=0
win_width={width}
win_height={height}
side_pane_mode=places
view_mode=icon
show_hidden=0
sort=name;ascending;
toolbar=navigation;
show_statusbar=0
"""

LIBFM_CONF = """[config]
single_click=0
use_trash=0
confirm_del=1

[ui]
big_icon_size={big}
small_icon_size={small}
pane_icon_size={small}
thumbnail_size=128
show_thumbnail=0

[places]
places_home=1
places_desktop=1
places_root=0
places_computer=0
places_trash=0
places_applications=0
places_network=0
places_unmounted=0
"""

RESULT: dict = {}


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url), DragImageCheck)


def toolkit(binary: str) -> dict:
    """The GTK *binary* is built with (gtk3, gtk2 or unknown), from ldd's
    whole output, and the GTK libraries it names."""
    try:
        done = subprocess.run(["ldd", binary], capture_output=True, text=True, timeout=30)
        linked = done.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"toolkit": "unknown", "error": repr(exc)}
    libs = sorted({line.split()[0] for line in linked.splitlines() if "libgtk" in line or "libfm" in line})
    kind = "gtk3" if "libgtk-3" in linked else "gtk2" if "libgtk-x11-2.0" in linked else "unknown"
    return {"toolkit": kind, "libs": libs}


def file_manager_env(probe: Probe, gtk: str) -> tuple[dict, dict]:
    """PCManFM's environment: Chrome's home, a config folder of its own, the
    recording's cursor, icons and text at 2x (GTK's scale 2; GTK 2, which
    draws at 1, gets twice the icon size instead), large icons, no tooltips,
    no trash and no mounts. Returns its environment and what was set."""
    config, runtime = probe.work / "fm-config", probe.work / "fm-runtime"
    for folder in (config, runtime):
        folder.mkdir(parents=True, exist_ok=True)
    runtime.chmod(0o700)
    icons = "Yaru" if Path("/usr/share/icons/Yaru").is_dir() else "Adwaita"
    two_x = gtk != "gtk2"
    big, small = (48, 24) if two_x else (96, 48)
    settings = chrome.gtk_settings(config, extra={"gtk-icon-theme-name": icons, "gtk-enable-tooltips": "false"})
    gtkrc = config / "gtkrc-2.0"
    gtkrc.write_text(f'gtk-cursor-theme-name="{CURSOR_THEME}"\ngtk-cursor-theme-size={CURSOR_SIZE}\n'
                     f'gtk-icon-theme-name="{icons}"\ngtk-font-name="DejaVu Sans 18"\ngtk-enable-tooltips=0\n')
    (config / "pcmanfm" / "default").mkdir(parents=True, exist_ok=True)
    (config / "pcmanfm" / "default" / "pcmanfm.conf").write_text(
        PCMANFM_CONF.format(width=WINDOW[2] // (2 if two_x else 1), height=WINDOW[3] // (2 if two_x else 1)))
    (config / "libfm").mkdir(parents=True, exist_ok=True)
    (config / "libfm" / "libfm.conf").write_text(LIBFM_CONF.format(big=big, small=small))
    dirs = chrome.user_dirs(config)
    env = {**os.environ, **probe.xs.env(), "HOME": str(chrome.HOME), "XDG_CONFIG_HOME": str(config),
           "XDG_RUNTIME_DIR": str(runtime), "GTK2_RC_FILES": str(gtkrc), "XCURSOR_THEME": CURSOR_THEME,
           "XCURSOR_SIZE": CURSOR_SIZE, "NO_AT_BRIDGE": "1", "GIO_USE_VFS": "local",
           "GIO_USE_VOLUME_MONITOR": "unix"}
    if two_x:
        env["GDK_SCALE"] = "2"
    return env, {"toolkit": gtk, "icons": icons, "big_icon_size": big, "settings.ini": settings,
                 "gtkrc": gtkrc.read_text(), "user_dirs": dirs, "HOME": env["HOME"],
                 "GDK_SCALE": env.get("GDK_SCALE")}


def changed_part(a: np.ndarray, b: np.ndarray, rect) -> dict | None:
    """The biggest part of *rect* (x, y, width, height) where frame *b*
    differs from frame *a*: its box, in 8-pixel blocks joined across gaps of
    up to a block, so an icon and its label are one."""
    x, y, w, h = rect
    mask = np.abs(b[y:y + h, x:x + w].astype(np.int16) - a[y:y + h, x:x + w].astype(np.int16)).max(axis=-1) > 30
    if int(mask.sum()) < 50:
        return None
    size = 8
    rows, cols = (mask.shape[0] + size - 1) // size, (mask.shape[1] + size - 1) // size
    padded = np.zeros((rows * size, cols * size), dtype=bool)
    padded[:mask.shape[0], :mask.shape[1]] = mask
    counts = padded.reshape(rows, size, cols, size).sum(axis=(1, 3))
    blocks = counts > 0
    seen = np.zeros_like(blocks)
    best = None
    for by, bx in zip(*np.nonzero(blocks)):
        if seen[by, bx]:
            continue
        seen[by, bx] = True
        stack, members = [(by, bx)], []
        while stack:
            cy, cx = stack.pop()
            members.append((cy, cx))
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < rows and 0 <= nx < cols and blocks[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        pixels = int(sum(counts[m] for m in members))
        if best is None or pixels > best["pixels"]:
            ys, xs = [int(m[0]) for m in members], [int(m[1]) for m in members]
            best = {"pixels": pixels, "box": [x + min(xs) * size, y + min(ys) * size,
                                             (max(xs) - min(xs) + 1) * size, (max(ys) - min(ys) + 1) * size]}
    return best


def _grab(probe: Probe, name: str) -> Path:
    """The screen now, without the cursor, as the recording grabs it."""
    from .xsession import grab_frame

    path = probe.work / f"{name}.png"
    grab_frame(probe.xs, path, cursor=False)
    return path


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import CANVAS_DROP_TARGET, canvas_nodes, stub_login_and_enter_workflow, wait_for_dataflow_open
    from .xsession import WindowWatch, cursor_brief, same_cursor, theme_cursor

    R = probe.result
    listed = FILE_MANAGER_NOTES / "file-manager.txt"
    R["file_manager_installed"] = listed.read_text().strip() if listed.is_file() else None
    notes = FILE_MANAGER_NOTES / "file-manager-toolkit.txt"
    R["file_manager_toolkit_at_build"] = notes.read_text()[-3000:] if notes.is_file() else None
    apt = FILE_MANAGER_NOTES / "file-manager-apt.txt"
    if R["file_manager_installed"] != "pcmanfm" and apt.is_file():
        R["file_manager_apt"] = apt.read_text()[-3000:]
    if not Path(FILE_MANAGER).is_file():
        raise AssertionError(f"no file manager at {FILE_MANAGER}: {R['file_manager_installed']}")
    arrow = theme_cursor()
    R["theme_arrow"] = cursor_brief(arrow)

    page = probe.launch(pw, backend_url=backend_url)
    login = stub_login_and_enter_workflow(page, frontend_url, backend_url, username=USERNAME, name="Guide Probe",
                                          project_name="File window")
    R["dataflow"] = (login.get("project") or {}).get("id")
    wait_for_dataflow_open(page)
    probe.fill_screen()
    pane = page.locator(CANVAS_DROP_TARGET).first.bounding_box()
    R["pane"] = pane
    drop = probe.screen((pane["x"] + pane["width"] * 0.3, pane["y"] + pane["height"] * 0.5))
    drop = (min(drop[0], WINDOW[0] - 240), drop[1])
    R["drop_px"] = [round(drop[0]), round(drop[1])]
    R["chrome_window_children"] = probe.attempt(
        "chrome's child windows", lambda: probe.xs.children(next(
            w["id"] for w in probe.xs.windows() if w.get("width") == probe.xs.display.screen().width_in_pixels)))

    R["home"] = chrome.make_home()
    folder = chrome.HOME / "Documents"
    R["cleared"] = chrome.clear_folder(folder)
    R["folder"] = str(folder)
    R["toolkit"] = toolkit(FILE_MANAGER)
    env, R["file_manager"] = file_manager_env(probe, R["toolkit"]["toolkit"])
    before = {w.get("id") for w in probe.xs.windows()}
    log = open(probe.logs / "pcmanfm.log", "a")
    proc = subprocess.Popen([FILE_MANAGER, str(folder)], env=env, cwd=str(chrome.HOME), stdout=log,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        window = None
        deadline = time.monotonic() + WINDOW_S
        while window is None and time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            found = [w for w in probe.xs.windows() if w.get("id") not in before and "width" in w
                     and not w.get("override_redirect")]
            window = max(found, key=lambda w: w["width"] * w["height"]) if found else None
            if window is None:
                time.sleep(0.1)
        R["file_window_mapped"] = window
        if window is None:
            raise AssertionError(f"PCManFM showed no window within {WINDOW_S:.0f} s (exit {proc.poll()}); "
                                 f"see logs/pcmanfm.log")
        time.sleep(1.0)
        probe.xs.place(window["id"], *WINDOW)
        time.sleep(1.5)
        R["file_window"] = next((w for w in probe.xs.windows() if w.get("id") == window["id"]), None)
        placed = R["file_window"] or {}
        width, height = probe.xs.size
        R["file_window_on_screen"] = bool(placed) and placed["x"] >= 0 and placed["y"] >= 0 \
            and placed["x"] + placed["width"] <= width and placed["y"] + placed["height"] <= height - STRIP_PX
        R["stacking"] = [{key: w.get(key) for key in ("id", "name", "class", "width", "height")}
                         for w in probe.xs.windows()]
        R["focus_with_file_window"] = probe.xs.input_focus()

        # The file written into the shown folder, and found where the window changed.
        rect = (WINDOW[0], WINDOW[1], WINDOW[2], WINDOW[3])
        empty = fr.load_rgb(_grab(probe, "files-before"))
        (folder / CSV_NAME).write_text(CSV_TEXT)
        item = None
        deadline = time.monotonic() + FILE_S
        while item is None and time.monotonic() < deadline:
            time.sleep(0.5)
            item = changed_part(empty, fr.load_rgb(_grab(probe, "files-after")), rect)
        R["item"] = item
        if item is None:
            raise AssertionError(f"{CSV_NAME} never showed in the file window within {FILE_S:.0f} s")
        box = item["box"]
        on_file = (box[0] + box[2] / 2, box[1] + box[3] * 0.38)
        R["press_px"] = [round(on_file[0]), round(on_file[1])]
        nodes_before = {n["id"] for n in canvas_nodes(page)}

        probe.record()
        watch = WindowWatch(probe.xs)
        probe.watch = watch
        watch.start()
        try:
            probe.glide(on_file, 1.0, "to the file's icon")
            time.sleep(0.25)
            probe.still("on-the-file")
            shown = probe.xs.cursor_image()
            R["cursor_over_file_window"] = {**(cursor_brief(shown) or {}), **same_cursor(shown, arrow),
                                            "over_the_window": bool(placed) and placed["x"] <= shown["x"] < placed["x"] + placed["width"]
                                            and placed["y"] <= shown["y"] < placed["y"] + placed["height"]}
            # What the drag is read against: the screen with the pointer on
            # the file, without the cursor.
            R["reference_png"] = str(_grab(probe, "reference"))
            R["press"] = probe.pointer.press(1)
            # Past GTK's drag threshold, as a hand starts a drag.
            for k in range(1, 11):
                probe.pointer.move(on_file[0] - 3 * k, on_file[1] + 1.5 * k)
                time.sleep(0.025)
            t0, t1 = probe.glide(drop, 1.8, "the file onto the canvas")
            time.sleep(0.4)
            R["release"] = probe.pointer.release(1)
            time.sleep(0.8)
        finally:
            watch.stop()
            R["window_log"] = watch.log
            R["watch_pointer"] = watch.pointer
            R["watch_cursor"] = watch.cursor
            R["watch_cursor_images"] = {serial: {k: v for k, v in image.items() if k != "argb"}
                                        for serial, image in watch.cursor_images.items()}
            R["watch_window_images"] = {wid: [{k: v for k, v in shot.items() if k != "data"} for shot in shots]
                                        for wid, shots in watch.window_images.items()}
            R["watch_error"] = watch.error
            R["watch_cursor_error"] = watch.cursor_error
        probe.still("carrying-off-the-file", t0 + 0.2 * (t1 - t0))
        probe.still("carrying-across", t0 + 0.55 * (t1 - t0))
        probe.still("carrying-over-the-canvas", t1 + 0.2)

        landed = None
        deadline = time.monotonic() + LAND_S
        while landed is None and time.monotonic() < deadline:
            fresh = [n for n in canvas_nodes(page) if n["id"] not in nodes_before]
            # A node made on the canvas has the versioned id (data-loading@1).
            landed = next((n for n in fresh if (n.get("nodeType") or "").split("@")[0] == DATA_LOADING), None)
            if landed is None:
                time.sleep(0.5)
        R["landed"] = landed
        R["landed_after_release_s"] = round(time.monotonic() - R["release"], 1) if landed else None
        R["nodes_after"] = canvas_nodes(page)
        time.sleep(1.5)
        probe.still("landed")
        time.sleep(0.5)
        probe.stop_recording()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        R["file_manager_exit"] = proc.returncode
        log.close()


class Newest:
    """The newest entry at or before a time of a time-ordered log of
    [monotonic s, ...] entries."""

    def __init__(self, log: list):
        self.log = log
        self.times = [entry[0] for entry in log]

    def at(self, t: float):
        i = bisect.bisect_right(self.times, t)
        return self.log[i - 1] if i else None


def sprite_of(image: dict) -> dict:
    """An XFixes cursor image as arrays: its alpha, its colour (premultiplied,
    which is the colour drawn where it is opaque) and its hot spot."""
    argb = np.asarray(image["argb"], dtype=np.uint32).reshape(image["height"], image["width"])
    rgb = np.stack([(argb >> 16) & 255, (argb >> 8) & 255, argb & 255], axis=-1).astype(np.uint8)
    return {"alpha": (argb >> 24).astype(np.uint8), "rgb": rgb, "xhot": image["xhot"], "yhot": image["yhot"]}


#: The offsets a cursor's image is looked for at, nearest first.
OFFSETS = sorted(((dx, dy) for dx in range(-CURSOR_SEARCH, CURSOR_SEARCH + 1)
                  for dy in range(-CURSOR_SEARCH, CURSOR_SEARCH + 1)), key=lambda o: o[0] ** 2 + o[1] ** 2)


def find_sprite(frame: np.ndarray, sprite: dict, at) -> dict:
    """Where *sprite* is drawn in *frame* near the pointer *at*: the top-left
    whose opaque pixels the frame holds most exactly, and how many of them."""
    height, width = frame.shape[:2]
    h, w = sprite["alpha"].shape
    opaque = sprite["alpha"] == 255
    best = (0.0, None)
    for dx, dy in OFFSETS:
        x0, y0 = int(at[0]) - sprite["xhot"] + dx, int(at[1]) - sprite["yhot"] + dy
        fx0, fy0, fx1, fy1 = max(x0, 0), max(y0, 0), min(x0 + w, width), min(y0 + h, height)
        if fx1 <= fx0 or fy1 <= fy0:
            continue
        part = opaque[fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0]
        n = int(part.sum())
        if n < 20:
            continue
        drawn = np.abs(frame[fy0:fy1, fx0:fx1].astype(np.int16)
                       - sprite["rgb"][fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0].astype(np.int16)).max(axis=-1) <= 2
        score = float((drawn & part).sum()) / n
        if score > best[0]:
            best = (score, (x0, y0, dx, dy))
        if score >= 0.98:
            break
    if best[1] is None:
        return {"found": False, "match": 0.0}
    x0, y0, dx, dy = best[1]
    return {"found": best[0] >= CURSOR_MATCH_MIN, "match": round(best[0], 3), "x": x0, "y": y0, "offset": [dx, dy]}


def icon_of(shots: list[dict] | None) -> dict | None:
    """The drag window's own pixels, the read of it with most opaque pixels
    (alpha 128 or more): its colour, premultiplied as X holds it, and its
    alpha. None when no read has an alpha (a window of depth 24)."""
    best = None
    for shot in shots or []:
        if shot.get("depth") != 32 or len(shot["data"]) < shot["width"] * shot["height"] * 4:
            continue
        # ZPixmap at 32 bits a pixel, least significant byte first: B, G, R, A.
        arr = np.frombuffer(shot["data"], dtype=np.uint8)[:shot["width"] * shot["height"] * 4]
        arr = arr.reshape(shot["height"], shot["width"], 4)
        opaque = int((arr[..., 3] >= 128).sum())
        if best is None or opaque > best["opaque_pixels"]:
            best = {"rgb": arr[..., 2::-1].copy(), "alpha": arr[..., 3].copy(), "opaque_pixels": opaque,
                    "size": [shot["width"], shot["height"]], "read_at_sighting": shot.get("seen")}
    return best


class DragImageCheck:
    """Each frame from lift to drop, read for the drag's image at the place
    its window was logged, against the reference grabbed before the press,
    the cursor's own pixels left out."""

    def __init__(self, probe: Probe):
        R = probe.result
        self.R = R
        self.press, self.release = R.get("press"), R.get("release")
        self.item = (R.get("item") or {}).get("box")
        watch = getattr(probe, "watch", None)
        self.cursor_log = Newest(R.get("watch_cursor") or [])
        self.sprites = {serial: sprite_of(image) for serial, image in (watch.cursor_images if watch else {}).items()}
        reference = Path(R["reference_png"]) if R.get("reference_png") else None
        self.reference = fr.load_rgb(reference) if reference is not None and reference.is_file() else None
        self.entries: list[list] = []
        self.window_log = Newest([])
        self.rows: list[dict] = []
        self.base = self.previous = None
        self.icon = None
        R["drag_image"] = {"window": None}
        if self.press is None or self.release is None:
            return
        # The drag's image: the override-redirect window the pointer is on or
        # by most often between the press and the drop.
        watch_pointer = Newest(R.get("watch_pointer") or [])
        near: dict[int, int] = {}
        for t, wid, x, y, w, h in (e for e in R.get("window_log") or [] if len(e) == 6):
            if not (self.press <= t <= self.release + 0.3):
                continue
            at = watch_pointer.at(t)
            if at and x - NEAR_POINTER_PX <= at[1] <= x + w + NEAR_POINTER_PX \
                    and y - NEAR_POINTER_PX <= at[2] <= y + h + NEAR_POINTER_PX:
                near[wid] = near.get(wid, 0) + 1
        if not near:
            return
        wid = max(near, key=near.get)
        self.entries = [e for e in R.get("window_log") or [] if len(e) == 6 and e[1] == wid]
        self.window_log = Newest(self.entries)
        times = [e[0] for e in self.entries]
        gaps = [b - a for a, b in zip(times, times[1:]) if a <= self.release]
        self.lift = times[0]
        self.icon = icon_of(watch.window_images.get(wid) if watch else None)
        # How far the window was from the pointer, read at the same tick, from
        # lift to drop.
        far = []
        for t, _, x, y, w, h in self.entries:
            at = watch_pointer.at(t)
            if at is not None and t <= self.release:
                dx, dy = max(x - at[1], 0, at[1] - (x + w)), max(y - at[2], 0, at[2] - (y + h))
                far.append((dx * dx + dy * dy) ** 0.5)
        R["drag_image"] = {
            "window": wid, "logged": len(self.entries), "size": self.entries[0][4:6],
            "mapped_after_press_s": round(self.lift - self.press, 3),
            "last_logged_after_release_s": round(times[-1] - self.release, 3),
            "longest_unlogged_s": round(max(gaps), 3) if gaps else None,
            "farthest_from_the_pointer_px": round(max(far), 1) if far else None,
            "windows_near_the_pointer": near,
            "icon": {k: v for k, v in (self.icon or {}).items() if k in ("opaque_pixels", "size", "read_at_sighting")}
            or None,
            "reference": "the screen grabbed without the cursor before the press" if self.reference is not None
            else "the recording's frame before the press",
            "cursor_images": len(self.sprites),
        }

    @staticmethod
    def _around(log: Newest, t: float) -> list:
        """The entries of *log* a frame at *t* may show: the newest at or
        before t, and those within FRAME_SLACK_S of it, nearest first."""
        newest = log.at(t)
        lo = bisect.bisect_left(log.times, t - FRAME_SLACK_S)
        hi = bisect.bisect_right(log.times, t + FRAME_SLACK_S)
        near = sorted(log.log[lo:hi], key=lambda e: abs(e[0] - t))
        return ([newest] if newest is not None else []) + [e for e in near if e is not newest]

    def _rects(self, t: float) -> list[tuple[int, int, int, int]]:
        return [tuple(e[2:6]) for e in self._around(self.window_log, t)]

    def _sprite(self, t: float, frame: np.ndarray) -> dict | None:
        """Where the cursor is drawn in the frame at *t*: each cursor logged
        then tried at its pointer, the best match kept."""
        entries = self._around(self.cursor_log, t)
        if not entries:
            return None
        best = None
        for entry in entries:
            sprite = self.sprites.get(entry[3])
            if sprite is None:
                continue
            found = find_sprite(frame, sprite, entry[1:3])
            found["sprite"] = sprite
            if best is None or found["match"] > best["match"]:
                best = found
            if found["found"] and found["match"] >= 0.98:
                break
        return best or {"found": False, "match": 0.0, "why": f"no image of cursor {entries[0][3]}"}

    def _shown(self, frame: np.ndarray, rects, sprite: dict | None) -> dict | None:
        """How *frame* shows the drag image at the windows *rects* (the logs
        around its time): the pixels there unlike the reference, the cursor's
        own left out; the icon's visible pixels and the threshold they give;
        the ring's changed pixels; whether it is readable and shows the image."""
        height, width = frame.shape[:2]
        xs0 = min(r[0] for r in rects) - ALIGN
        ys0 = min(r[1] for r in rects) - ALIGN
        xs1 = max(r[0] + r[2] for r in rects) + ALIGN
        ys1 = max(r[1] + r[3] for r in rects) + ALIGN
        bx0, by0 = max(xs0 - RING, 0), max(ys0 - RING, 0)
        bx1, by1 = min(xs1 + RING, width), min(ys1 + RING, height)
        if bx1 <= bx0 or by1 <= by0:
            return None
        diff = np.abs(frame[by0:by1, bx0:bx1].astype(np.int16)
                      - self.base[by0:by1, bx0:bx1].astype(np.int16)).max(axis=-1) > IMAGE_LEVEL
        inside = np.zeros_like(diff)
        inside[max(ys0 - by0, 0):max(ys1 - by0, 0), max(xs0 - bx0, 0):max(xs1 - bx0, 0)] = True
        cursor = np.zeros_like(diff)
        if sprite and sprite.get("found"):
            alpha = sprite["sprite"]["alpha"] > 0
            sx, sy = sprite["x"] - bx0, sprite["y"] - by0
            h, w = alpha.shape
            cx0, cy0, cx1, cy1 = max(sx, 0), max(sy, 0), min(sx + w, cursor.shape[1]), min(sy + h, cursor.shape[0])
            if cx1 > cx0 and cy1 > cy0:
                cursor[cy0:cy1, cx0:cx1] = alpha[cy0 - sy:cy1 - sy, cx0 - sx:cx1 - sx]
        count = int((diff & inside & ~cursor).sum())
        ring = ~inside & ~cursor
        ring_changed = int((diff & ring).sum())
        ring_max = max(RING_MAX_FLOOR, RING_MAX_SHARE * int(ring.sum()))
        expected = None
        x, y, w, h = rects[0]
        if self.icon is not None and self.icon["size"] == [w, h]:
            # The icon's pixels that show at the window's newest place: drawn
            # over what is under them (its colour premultiplied, so the
            # compositor's over), unlike it, and not under the cursor.
            ix0, iy0, ix1, iy1 = max(x, 0), max(y, 0), min(x + w, width), min(y + h, height)
            if ix1 > ix0 and iy1 > iy0:
                under_icon = self.base[iy0:iy1, ix0:ix1].astype(np.float32)
                alpha = self.icon["alpha"][iy0 - y:iy1 - y, ix0 - x:ix1 - x].astype(np.float32)[..., None] / 255.0
                drawn = self.icon["rgb"][iy0 - y:iy1 - y, ix0 - x:ix1 - x].astype(np.float32) \
                    + (1.0 - alpha) * under_icon
                unlike = np.abs(drawn - under_icon).max(axis=-1) > IMAGE_LEVEL
                under = cursor[iy0 - by0:iy1 - by0, ix0 - bx0:ix1 - bx0]
                expected = int((unlike & ~under).sum())
            else:
                expected = 0
        threshold = max(IMAGE_MIN_PIXELS, ICON_SHARE * expected) if expected is not None else IMAGE_MIN_PIXELS
        why = None
        if not (sprite and sprite.get("found")):
            why = "cursor not found"
        elif ring_changed > ring_max:
            why = "ring changed"
        elif expected is not None and expected < IMAGE_MIN_PIXELS:
            why = "too little of the icon can show"
        return {"pixels": count, "threshold": round(threshold), "expected": expected, "ring_changed": ring_changed,
                "ring_max": round(ring_max), "cursor_match": (sprite or {}).get("match"),
                "readable": why is None, "unreadable_why": why, "shown": why is None and count >= threshold}

    def see(self, i: int, t: float, frame: np.ndarray) -> None:
        if not self.entries:
            return
        if t < self.press - 0.05:
            self.previous = frame
            return
        if self.base is None:
            usable = self.reference is not None and self.reference.shape == frame.shape
            self.base = self.reference if usable else (self.previous if self.previous is not None else frame)
            if usable and self.previous is not None:
                differs = np.abs(self.previous.astype(np.int16) - self.reference.astype(np.int16)).max(axis=-1) > IMAGE_LEVEL
                self.R["drag_image"]["reference_vs_frame_before_press"] = {
                    "pixels_differing": int(differs.sum()),
                    "box": [int(v) for v in (np.nonzero(differs.any(axis=0))[0][[0, -1]].tolist()
                                             + np.nonzero(differs.any(axis=1))[0][[0, -1]].tolist())]
                    if differs.any() else None}
        if not (self.lift + 0.05 <= t <= self.release - 0.03):
            return
        rects = self._rects(t)
        if not rects:
            self.rows.append({"frame": i, "t": t, "away": None, "readable": False, "shown": False, "pixels": 0,
                              "unreadable_why": "no window logged"})
            return
        sprite = self._sprite(t, frame)
        result = self._shown(frame, rects, sprite)
        if result is None:
            self.rows.append({"frame": i, "t": t, "away": None, "readable": False, "shown": False, "pixels": 0,
                              "unreadable_why": "off the screen"})
            return
        x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
        x1, y1 = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
        away = True
        if self.item:
            ix, iy, iw, ih = self.item
            away = x1 < ix - 8 or ix + iw + 8 < x0 or y1 < iy - 8 or iy + ih + 8 < y0
        self.rows.append({"frame": i, "t": t, "away": away, **result})

    def finish(self, times: list[float], crcs: list[int]) -> None:
        away = [r for r in self.rows if r["away"]]
        readable = [r for r in away if r["readable"]]
        misses = [r for r in readable if not r["shown"]]
        why: dict[str, int] = {}
        for r in away:
            if not r["readable"]:
                why[r.get("unreadable_why") or "?"] = why.get(r.get("unreadable_why") or "?", 0) + 1
        self.R["drag_image"].update(
            frames_lift_to_drop=len(self.rows), frames_away=len(away), frames_away_readable=len(readable),
            unreadable_away=len(away) - len(readable), unreadable_why=why, misses_away=len(misses),
            missed_at=[{"frame": r["frame"], "after_press_s": round(r["t"] - self.press, 3), "pixels": r["pixels"],
                        "threshold": r["threshold"], "expected": r["expected"]} for r in misses][:20],
            fewest_pixels_away=min((r["pixels"] for r in readable), default=None),
            thresholds_away=sorted({r["threshold"] for r in readable})[:6],
            expected_away=[min((r["expected"] for r in readable if r["expected"] is not None), default=None),
                           max((r["expected"] for r in readable if r["expected"] is not None), default=None)],
            cursor_match_away=min((r["cursor_match"] for r in away if r.get("cursor_match") is not None), default=None),
            most_ring_changed_away=max((r["ring_changed"] for r in readable), default=None),
        )


def drag_image_shown(image: dict) -> bool:
    """Whether DragImageCheck's read of a drag (its ``drag_image``) shows
    the drag's image from lift to drop: its window found and logged with no
    gap over IMAGE_GAP_MAX_S until the release, never farther than
    NEAR_POINTER_PX from the pointer, and every one of at least
    FRAMES_AWAY_MIN readable frames off the file's icon showing it. The
    probe's line and a take's drag score (take_scores) both read it."""
    gap = image.get("longest_unlogged_s")
    last = image.get("last_logged_after_release_s")
    far = image.get("farthest_from_the_pointer_px")
    return (bool(image.get("window")) and (image.get("frames_away_readable") or 0) >= FRAMES_AWAY_MIN
            and image.get("misses_away") == 0 and gap is not None and gap <= IMAGE_GAP_MAX_S
            and last is not None and last >= -0.05 and far is not None and far <= NEAR_POINTER_PX)


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    image = result.get("drag_image") or {}
    size = image.get("size") or [0, 0]
    cursor = result.get("cursor_over_file_window") or {}
    return {
        **common_lines(result),
        "file_window_shown": bool(result.get("file_window")) and bool(result.get("item")),
        "file_window_fully_on_screen": result.get("file_window_on_screen") is True,
        "file_window_at_2x": (result.get("file_manager") or {}).get("GDK_SCALE") == "2"
        and (result.get("toolkit") or {}).get("toolkit") == "gtk3" and min(size) >= DRAG_WINDOW_MIN,
        "cursor_is_the_theme_arrow_over_the_file_window": cursor.get("over_the_window") is True
        and cursor.get("same") is True,
        "drag_image_lift_to_drop": drag_image_shown(image),
        "drop_lands": bool(result.get("landed")),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    keep = ("id", "x", "y", "width", "height", "name", "class")
    window = result.get("file_window") or {}
    return {
        **common_numbers(result),
        "file_manager": result.get("file_manager"),
        "file_manager_installed": result.get("file_manager_installed"),
        "file_manager_toolkit_at_build": result.get("file_manager_toolkit_at_build"),
        "file_manager_apt": result.get("file_manager_apt"),
        "toolkit": result.get("toolkit"),
        "home": result.get("home"),
        "folder": result.get("folder"),
        "file_window": {key: window.get(key) for key in keep} if window else None,
        "file_window_mapped_at": {key: (result.get("file_window_mapped") or {}).get(key) for key in keep},
        "file_window_on_screen": result.get("file_window_on_screen"),
        "focus_with_file_window": result.get("focus_with_file_window"),
        "stacking": result.get("stacking"),
        "chrome_window_children": result.get("chrome_window_children"),
        "item": result.get("item"),
        "press_px": result.get("press_px"),
        "drop_px": result.get("drop_px"),
        "theme_arrow": result.get("theme_arrow"),
        "cursor_over_file_window": result.get("cursor_over_file_window"),
        "drag_image": result.get("drag_image"),
        "cursor_images": result.get("watch_cursor_images"),
        "window_images": result.get("watch_window_images"),
        "watch_error": result.get("watch_error"),
        "watch_cursor_error": result.get("watch_cursor_error"),
        "landed": result.get("landed"),
        "landed_after_release_s": result.get("landed_after_release_s"),
        "file_manager_exit": result.get("file_manager_exit"),
    }

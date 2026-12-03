"""Probe: a file dragged from a real file window onto the canvas.

An empty dataflow opened off camera, Chrome over the whole screen. PCManFM
(the image's file-manager.txt says whether it installed), started on an
empty folder of the work folder with the recording's cursor and bigger text
and icons for the 2x screen (GTK's scale 2 for a GTK 3 build, its gtkrc for
a GTK 2 one), is put over the right of the canvas, above Chrome, as a window
manager would put it. letters.csv is written into its folder then, and the
file's icon is found where the window changed. On camera the real pointer
glides to the icon, presses, moves past GTK's drag threshold, carries the
file onto the canvas and releases there, XTest all the way. A second
connection to the display logs, every 10 ms, the override-redirect windows
mapped: GTK draws a drag's image in one, which moves with the pointer. Each
frame from lift to drop must show that image at its logged place once it is
off the file's own icon (the recording is lossless and nothing else on the
screen changes, so its pixels there differ from the frame before the press;
the part right of and below the cursor's hot spot, where a cursor of any
size hangs, is left out, and a frame with too little left is unreadable,
not a miss), its window must stay mapped from lift to drop, and Curio must
make the file's Data Loading node.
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
#: PCManFM's window, in screen pixels: x, y, width, height, over the right
#: of the canvas.
WINDOW = (1560, 300, 920, 860)
#: How long the window, the file in it and the drop's node may take, in seconds.
WINDOW_S, FILE_S, LAND_S = 25.0, 8.0, 45.0
#: A pixel of the drag image's window shows it where it differs from the
#: frame before the press by more than this in a channel: GTK draws the
#: file's icon and name on the view's white, which is 15 off the canvas's
#: #f0f0f0. A frame shows the image where at least this many of the
#: window's pixels away from the cursor do.
IMAGE_LEVEL, IMAGE_MIN_PIXELS = 10, 300
#: A cursor hangs right and down from its hot spot, at whatever size GTK
#: draws a drag's cursor: what is right of and below a point this far up and
#: left of the hot spot is left out of that count, in screen pixels. A frame
#: whose drag window keeps fewer than AREA_MIN pixels outside that part is
#: not read (unreadable, not a miss).
CURSOR_MARGIN, AREA_MIN = 16, 1500
#: The fewest readable frames off the file's icon, from lift to drop, a drag
#: is read on.
FRAMES_AWAY_MIN = 8
#: The longest the drag image's window may go unlogged between lift and drop.
IMAGE_GAP_MAX_S = 0.25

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
places_desktop=0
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


def toolkit(binary: str) -> str:
    """gtk3, gtk2 or unknown: the GTK *binary* is built with."""
    linked = chrome.run(["ldd", binary]).get("out") or ""
    if "libgtk-3" in linked:
        return "gtk3"
    if "libgtk-x11-2.0" in linked:
        return "gtk2"
    return "unknown"


def file_manager_env(probe: Probe, gtk: str) -> tuple[dict, dict]:
    """PCManFM's home, config and environment: the recording's cursor, icons
    and text the size of the 2x page's, no tooltips, no trash and no mounts.
    Returns its environment and what was set."""
    home, config, runtime = probe.work / "fm-home", probe.work / "fm-config", probe.work / "fm-runtime"
    for folder in (home, config, runtime):
        folder.mkdir(parents=True, exist_ok=True)
    runtime.chmod(0o700)
    icons = "Yaru" if Path("/usr/share/icons/Yaru").is_dir() else "Adwaita"
    # GTK 3 doubles what it draws at GDK_SCALE 2; GTK 2 draws at 1, so its
    # icons and text are set twice as big instead.
    big, small = (48, 24) if gtk == "gtk3" else (96, 48)
    settings = (f"[Settings]\ngtk-cursor-theme-name={CURSOR_THEME}\ngtk-cursor-theme-size={CURSOR_SIZE}\n"
                f"gtk-icon-theme-name={icons}\n")
    for version in ("gtk-3.0", "gtk-4.0"):
        (config / version).mkdir(parents=True, exist_ok=True)
        (config / version / "settings.ini").write_text(settings)
    gtkrc = home / ".gtkrc-2.0"
    gtkrc.write_text(f'gtk-cursor-theme-name="{CURSOR_THEME}"\ngtk-cursor-theme-size={CURSOR_SIZE}\n'
                     f'gtk-icon-theme-name="{icons}"\ngtk-font-name="DejaVu Sans 18"\ngtk-enable-tooltips=0\n')
    (config / "pcmanfm" / "default").mkdir(parents=True, exist_ok=True)
    (config / "pcmanfm" / "default" / "pcmanfm.conf").write_text(
        PCMANFM_CONF.format(width=WINDOW[2] // (2 if gtk == "gtk3" else 1),
                            height=WINDOW[3] // (2 if gtk == "gtk3" else 1)))
    (config / "libfm").mkdir(parents=True, exist_ok=True)
    (config / "libfm" / "libfm.conf").write_text(LIBFM_CONF.format(big=big, small=small))
    env = {**os.environ, **probe.xs.env(), "HOME": str(home), "XDG_CONFIG_HOME": str(config),
           "XDG_RUNTIME_DIR": str(runtime), "GTK2_RC_FILES": str(gtkrc), "XCURSOR_THEME": CURSOR_THEME,
           "XCURSOR_SIZE": CURSOR_SIZE, "NO_AT_BRIDGE": "1", "GIO_USE_VFS": "local",
           "GIO_USE_VOLUME_MONITOR": "unix"}
    if gtk == "gtk3":
        env["GDK_SCALE"] = "2"
    return env, {"toolkit": gtk, "icons": icons, "big_icon_size": big, "settings.ini": settings,
                 "gtkrc": gtkrc.read_text(), "GDK_SCALE": env.get("GDK_SCALE")}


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


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import CANVAS_DROP_TARGET, canvas_nodes, stub_login_and_enter_workflow, wait_for_dataflow_open
    from .xsession import WindowWatch, grab_frame

    R = probe.result
    listed = Path("/etc/guide-media/file-manager.txt")
    R["file_manager_installed"] = listed.read_text().strip() if listed.is_file() else None
    apt = Path("/etc/guide-media/file-manager-apt.txt")
    if R["file_manager_installed"] != "pcmanfm" and apt.is_file():
        R["file_manager_apt"] = apt.read_text()[-3000:]
    if not Path(FILE_MANAGER).is_file():
        raise AssertionError(f"no file manager at {FILE_MANAGER}: {R['file_manager_installed']}")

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

    folder = probe.work / "files"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    gtk = toolkit(FILE_MANAGER)
    env, R["file_manager"] = file_manager_env(probe, gtk)
    before = {w.get("id") for w in probe.xs.windows()}
    log = open(probe.logs / "pcmanfm.log", "a")
    proc = subprocess.Popen([FILE_MANAGER, str(folder)], env=env, stdout=log, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, start_new_session=True)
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
        R["stacking"] = [{key: w.get(key) for key in ("id", "name", "class", "width", "height")}
                         for w in probe.xs.windows()]

        # The file written into the shown folder, and found where the window changed.
        rect = (WINDOW[0], WINDOW[1], WINDOW[2], WINDOW[3])
        grab_frame(probe.xs, probe.work / "files-before.png")
        empty = fr.load_rgb(probe.work / "files-before.png")
        (folder / CSV_NAME).write_text(CSV_TEXT)
        item = None
        deadline = time.monotonic() + FILE_S
        while item is None and time.monotonic() < deadline:
            time.sleep(0.5)
            grab_frame(probe.xs, probe.work / "files-after.png")
            item = changed_part(empty, fr.load_rgb(probe.work / "files-after.png"), rect)
        R["item"] = item
        if item is None:
            raise AssertionError(f"{CSV_NAME} never showed in the file window within {FILE_S:.0f} s")
        box = item["box"]
        on_file = (box[0] + box[2] / 2, box[1] + box[3] * 0.38)
        R["press_px"] = [round(on_file[0]), round(on_file[1])]
        nodes_before = {n["id"] for n in canvas_nodes(page)}

        probe.record()
        watch = WindowWatch(probe.xs)
        watch.start()
        try:
            probe.glide(on_file, 1.0, "to the file's icon")
            time.sleep(0.25)
            probe.still("on-the-file")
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
            R["watch_error"] = watch.error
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


class DragImageCheck:
    """Each frame from lift to drop, read for the drag's image at the place
    its window was logged."""

    def __init__(self, probe: Probe):
        R = probe.result
        self.R = R
        self.pointer = Newest(probe.pointer.log if probe.pointer is not None else [])
        self.press, self.release = R.get("press"), R.get("release")
        self.item = (R.get("item") or {}).get("box")
        self.entries: list[list] = []
        self.rows: list[dict] = []
        self.base = self.previous = None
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
            if at and x - 96 <= at[1] <= x + w + 96 and y - 96 <= at[2] <= y + h + 96:
                near[wid] = near.get(wid, 0) + 1
        if not near:
            return
        wid = max(near, key=near.get)
        self.entries = [e for e in R.get("window_log") or [] if len(e) == 6 and e[1] == wid]
        times = [e[0] for e in self.entries]
        gaps = [b - a for a, b in zip(times, times[1:]) if a <= self.release]
        self.lift = times[0]
        R["drag_image"] = {
            "window": wid, "logged": len(self.entries), "size": self.entries[0][4:6],
            "mapped_after_press_s": round(self.lift - self.press, 3),
            "last_logged_after_release_s": round(times[-1] - self.release, 3),
            "longest_unlogged_s": round(max(gaps), 3) if gaps else None,
            "windows_near_the_pointer": near,
        }

    def _rects(self, t: float) -> list[tuple[int, int, int, int]]:
        before = [e for e in self.entries if e[0] <= t]
        after = [e for e in self.entries if t < e[0] <= t + 0.05]
        return [tuple(e[2:6]) for e in ([before[-1]] if before else []) + after[:1]]

    def _shown(self, frame: np.ndarray, rect, t: float) -> dict | None:
        """How *frame* shows the drag image in *rect*: the pixels outside the
        cursor's part that differ from the frame before the press, the
        pixels outside it, whether that is enough to read and shows the
        image, and the differing pixels counted with the cursor's part."""
        x, y, w, h = rect
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + w, frame.shape[1]), min(y + h, frame.shape[0])
        if x1 <= x0 or y1 <= y0:
            return None
        diff = np.abs(frame[y0:y1, x0:x1].astype(np.int16)
                      - self.base[y0:y1, x0:x1].astype(np.int16)).max(axis=-1) > IMAGE_LEVEL
        keep = np.ones_like(diff)
        at = self.pointer.at(t)
        if at:
            cx, cy = int(at[1]) - CURSOR_MARGIN - x0, int(at[2]) - CURSOR_MARGIN - y0
            keep[max(cy, 0):, max(cx, 0):] = False
        count, kept = int((diff & keep).sum()), int(keep.sum())
        return {"pixels": count, "kept_area": kept, "all_pixels": int(diff.sum()), "readable": kept >= AREA_MIN,
                "shown": kept >= AREA_MIN and count >= IMAGE_MIN_PIXELS}

    def see(self, i: int, t: float, frame: np.ndarray) -> None:
        if not self.entries:
            return
        if t < self.press - 0.05:
            self.previous = frame
            return
        if self.base is None:
            self.base = self.previous if self.previous is not None else frame
        if not (self.lift + 0.05 <= t <= self.release - 0.03):
            return
        rects = self._rects(t)
        results = [r for r in (self._shown(frame, rect, t) for rect in rects) if r]
        if not results:
            self.rows.append({"frame": i, "t": t, "away": None, "readable": False, "shown": False, "pixels": 0})
            return
        x, y, w, h = rects[0]
        away = True
        if self.item:
            ix, iy, iw, ih = self.item
            away = x + w < ix - 8 or ix + iw + 8 < x or y + h < iy - 8 or iy + ih + 8 < y
        readable = [r for r in results if r["readable"]]
        best = max(readable or results, key=lambda r: r["pixels"])
        self.rows.append({"frame": i, "t": t, "away": away, "readable": bool(readable),
                          "shown": any(r["shown"] for r in readable), "pixels": best["pixels"],
                          "kept_area": best["kept_area"], "all_pixels": best["all_pixels"]})

    def finish(self, times: list[float], crcs: list[int]) -> None:
        away = [r for r in self.rows if r["away"]]
        readable = [r for r in away if r["readable"]]
        misses = [r for r in readable if not r["shown"]]
        self.R["drag_image"].update(
            frames_lift_to_drop=len(self.rows), frames_away=len(away), frames_away_readable=len(readable),
            unreadable_away=len(away) - len(readable), misses_away=len(misses),
            missed_at=[{"frame": r["frame"], "after_press_s": round(r["t"] - self.press, 3), "pixels": r["pixels"],
                        "kept_area": r["kept_area"], "all_pixels": r["all_pixels"]} for r in misses][:20],
            fewest_pixels_away=min((r["pixels"] for r in readable), default=None),
            least_kept_area_away=min((r["kept_area"] for r in away if "kept_area" in r), default=None),
            fewest_pixels_with_the_cursor_away=min((r["all_pixels"] for r in away if "all_pixels" in r), default=None),
        )


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    image = result.get("drag_image") or {}
    gap = image.get("longest_unlogged_s")
    last = image.get("last_logged_after_release_s")
    return {
        **common_lines(result),
        "file_window_shown": bool(result.get("file_window")) and bool(result.get("item")),
        "drag_image_lift_to_drop": bool(image.get("window"))
        and (image.get("frames_away_readable") or 0) >= FRAMES_AWAY_MIN
        and image.get("misses_away") == 0 and gap is not None and gap <= IMAGE_GAP_MAX_S
        and last is not None and last >= -0.05,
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
        "file_manager_apt": result.get("file_manager_apt"),
        "file_window": {key: window.get(key) for key in keep} if window else None,
        "file_window_mapped_at": {key: (result.get("file_window_mapped") or {}).get(key) for key in keep},
        "stacking": result.get("stacking"),
        "chrome_window_children": result.get("chrome_window_children"),
        "item": result.get("item"),
        "press_px": result.get("press_px"),
        "drop_px": result.get("drop_px"),
        "drag_image": result.get("drag_image"),
        "watch_error": result.get("watch_error"),
        "landed": result.get("landed"),
        "landed_after_release_s": result.get("landed_after_release_s"),
        "file_manager_exit": result.get("file_manager_exit"),
    }

"""The cursor sheet: each cursor the frontend's CSS names, and the common
ones, under each X cursor theme the recorder's image has, as a recording shows
it.

For each theme Chrome starts in kiosk mode with XCURSOR_THEME set to it, on a
page of plain boxes, one per cursor. The real pointer (XTest) rests on each
box in turn and one frame is grabbed as the recording grabs it; the cursor is
where that frame differs from Chrome's screenshot of the page, which has no
cursor. One PNG per theme shows each cursor at the recording's own pixels,
its name in a band below it, and themes.json says which X cursor files each
theme has and which cursors look alike. The aim is a theme whose grab is an
open hand.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import chrome
from . import frames as fr
from .chrome import CSS_H, CSS_W, PX_H, PX_W

#: Every keyword CSS's cursor property takes but none.
CSS_CURSORS = frozenset((
    "auto", "default", "context-menu", "help", "pointer", "progress", "wait", "cell", "crosshair",
    "text", "vertical-text", "alias", "copy", "move", "no-drop", "not-allowed", "grab", "grabbing",
    "all-scroll", "col-resize", "row-resize", "n-resize", "e-resize", "s-resize", "w-resize",
    "ne-resize", "nw-resize", "se-resize", "sw-resize", "ew-resize", "ns-resize", "nesw-resize",
    "nwse-resize", "zoom-in", "zoom-out",
))
#: The cursors a guide clip may show whether or not the frontend's own CSS
#: names them (React Flow's, Monaco's and the browser's own among them).
COMMON = ("default", "pointer", "text", "grab", "grabbing", "move", "not-allowed", "crosshair",
          "col-resize", "row-resize", "nwse-resize", "ew-resize", "ns-resize", "copy", "help",
          "progress", "wait")
#: A cursor value in CSS, or in a style set from TypeScript.
CURSOR_RE = re.compile(r"cursor\s*[:=]\s*[\"'`]?([a-z-]+)")
#: The X cursor files themes.json reports on.
X_FILES = ("openhand", "grab", "closedhand", "grabbing", "pointer", "hand1", "hand2", "left_ptr",
           "xterm", "fleur", "dnd-move", "dnd-copy", "dnd-none")
#: The X cursor names Chrome asks a theme for, in order, for the cursors a
#: hand or a beam stands for.
CHROME_ASKS = {"grab": ["openhand", "grab"], "grabbing": ["closedhand", "grabbing", "hand2"],
               "pointer": ["pointer", "hand", "hand2"], "text": ["text", "xterm"]}
#: These packages' themes come first, so the time budget never leaves one out.
FIRST_PACKAGES = ("adwaita-icon-theme", "dmz-cursor-theme", "breeze-cursor-theme", "xcursor-themes")
ICONS = Path("/usr/share/icons")
#: The image's lists of the cursor theme packages it installed and could not.
PACKAGE_LISTS = Path("/etc/guide-media")
#: The square cut around each cursor's hot spot, in screen pixels.
CROP = 128
BOX_W, BOX_H, GAP, COLUMNS = 140, 96, 10, 8
#: How long the themes may take in all; the rest are listed as left out.
BUDGET_S = 600.0

RESULT: dict = {}


def frontend_cursors(src: Path) -> dict[str, list[str]]:
    """Each CSS cursor the frontend's stylesheets and components name, with
    the files that name it."""
    root = src / "utk_curio" / "frontend" / "urban-workflows" / "src"
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".css", ".ts", ".tsx") or "node_modules" in path.parts or not path.is_file():
            continue
        for value in CURSOR_RE.findall(path.read_text(encoding="utf-8", errors="replace")):
            if value in CSS_CURSORS:
                files = found.setdefault(value, [])
                name = str(path.relative_to(root))
                if name not in files:
                    files.append(name)
    return found


def themes() -> list[dict]:
    """The X cursor themes installed, the named packages' first."""
    listed = []
    for folder in sorted(ICONS.iterdir()) if ICONS.is_dir() else []:
        cursors = folder / "cursors"
        if not cursors.is_dir():
            continue
        owner = chrome.run(["dpkg", "-S", str(cursors)]).get("out") or ""
        index = folder / "index.theme"
        inherits = None
        if index.is_file():
            match = re.search(r"^Inherits\s*=\s*(.+)$", index.read_text(errors="replace"), re.MULTILINE)
            inherits = match.group(1).strip() if match else None
        x_files = {name: (cursors / name).exists() for name in X_FILES}
        listed.append({"name": folder.name, "package": owner.split(":", 1)[0] if ":" in owner else None,
                       "inherits": inherits, "files": len(list(cursors.iterdir())), "x_files": x_files,
                       "has_open_hand_file": x_files["openhand"] or x_files["grab"]})

    def order(theme):
        package = theme["package"] or ""
        first = FIRST_PACKAGES.index(package) if package in FIRST_PACKAGES else len(FIRST_PACKAGES)
        return first, theme["name"].lower()

    return sorted(listed, key=order)


def page_html(names: list[str]) -> str:
    """Plain boxes, one per cursor, nothing drawn in them: the frame around
    the cursor holds the box and the cursor alone."""
    boxes = "\n".join(f'<div class="box" data-cursor="{name}" style="cursor: {name}"></div>' for name in names)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Cursor sheet</title>
<style>
  html, body {{ margin: 0; background: #f4f5f7; cursor: default; overflow: hidden; }}
  #grid {{ display: grid; grid-template-columns: repeat({COLUMNS}, {BOX_W}px); grid-auto-rows: {BOX_H}px;
          gap: {GAP}px; padding: {GAP}px; }}
  .box {{ background: #ffffff; }}
</style></head>
<body><div id="grid">{boxes}</div>
<script>
  window.__check = {{pointer: null}};
  addEventListener('pointermove', (e) => {{ window.__check.pointer = {{x: e.clientX, y: e.clientY}}; }});
  window.__boxes = {{
    ready: true,
    rects: () => Object.fromEntries([...document.querySelectorAll('.box')].map((b) => {{
      const r = b.getBoundingClientRect();
      return [b.dataset.cursor, {{x: r.x, y: r.y, width: r.width, height: r.height}}];
    }})),
  }};
</script></body></html>"""


def sheet(theme: str, poses: dict, path: Path) -> None:
    """Each cursor's cut at the recording's own pixels, its name in a band
    below it; nothing is drawn on a cut."""
    tile_w, tile_h, header = CROP + 16, CROP + 16 + 20, 28
    rows = math.ceil(len(poses) / COLUMNS)
    im = Image.new("RGB", (COLUMNS * tile_w + 8, header + rows * tile_h + 8), (40, 40, 40))
    draw = ImageDraw.Draw(im)
    draw.text((8, 9), f"{theme}: each cursor as the recording shows it, 1:1", fill=(255, 255, 255))
    for n, (name, pose) in enumerate(poses.items()):
        r, c = divmod(n, COLUMNS)
        x, y = 8 + c * tile_w, header + r * tile_h
        if pose.get("cut") is not None:
            im.paste(Image.fromarray(pose["cut"]), (x + 8, y + 8))
        draw.text((x + 8, y + 8 + CROP + 4), name, fill=(255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def one_theme(pw, xs, pointer, theme: dict, names: list[str], out: Path, work: Path) -> dict:
    """The theme's cursors, each grabbed as recorded with the pointer at rest
    on its box, and its sheet."""
    from . import check
    from .xsession import grab_frame

    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    pointer.move(PX_W - 8, PX_H - 8)
    context, launch = chrome.launch(pw, xs, work / "profile", theme["name"])
    poses: dict = {}
    try:
        page = context.pages[0] if context.pages else context.new_page()
        page.set_content(page_html(names))
        page.wait_for_function("() => window.__boxes && window.__boxes.ready", timeout=30000)
        placed = chrome.fill_screen(xs)
        window = page.evaluate("() => ({innerWidth, innerHeight, devicePixelRatio, screenX, screenY})")
        cal = check.calibrate(page, pointer)
        rects = page.evaluate("() => window.__boxes.rects()")

        def to_screen(p):
            return (cal["offset"][0] + p[0] * cal["scale"][0], cal["offset"][1] + p[1] * cal["scale"][1])

        # The page with no cursor, the pointer at rest off every box.
        pointer.move(*to_screen((CSS_W - 4, CSS_H - 4)))
        time.sleep(0.4)
        shot_path = work / "screenshot.png"
        page.screenshot(path=str(shot_path))
        shot = fr.load_rgb(shot_path)
        for n, name in enumerate(names):
            at = to_screen(check.center(rects[name]))
            pointer.move(*at)
            time.sleep(0.35)
            frame_path = work / f"cursor-{n:02d}.png"
            grab_frame(xs, frame_path)
            frame = fr.load_rgb(frame_path)
            part = check.page_part(frame, shot, cal["offset"])
            here = (at[0] - cal["offset"][0], at[1] - cal["offset"][1])
            box = (fr.cursor_box(part, shot, here, reach=CROP // 2) if part is not None
                   else {"error": "the screenshot does not fit the frame at the calibrated offset"})
            x, y = int(round(at[0])) - CROP // 2, int(round(at[1])) - CROP // 2
            poses[name] = {"at": [round(at[0], 1), round(at[1], 1)], **(box or {"box": None}),
                           "cut": np.ascontiguousarray(fr.crop(frame, (x, y, CROP, CROP)))}
    finally:
        context.close()
    for name, pose in poses.items():
        pose["same_as"] = [other for other, seen in poses.items() if other != name
                           and seen["cut"].shape == pose["cut"].shape and np.array_equal(seen["cut"], pose["cut"])]
    sheet_path = out / f"{theme['name']}.png"
    sheet(theme["name"], poses, sheet_path)
    return {
        "sheet": sheet_path.name, "launch": launch, "window": window, "placed": placed.get("placed"),
        "calibration": {k: cal.get(k) for k in ("scale", "offset", "assumed")},
        "cursors": {name: {k: v for k, v in pose.items() if k != "cut"} for name, pose in poses.items()},
        "not_found": [name for name, pose in poses.items() if not pose.get("box")],
        "grab_looks_like": poses.get("grab", {}).get("same_as"),
        "chrome_asks": CHROME_ASKS,
        "seconds": round(time.monotonic() - started, 1),
    }


def write(out: Path) -> None:
    (out / "themes.json").write_text(json.dumps(RESULT, indent=2, sort_keys=True, default=str) + "\n")


def run(out: Path, work: Path, src: Path, budget_s: float = BUDGET_S) -> dict:
    """The sheets into *out*, one per theme, and themes.json. Returns its content."""
    from playwright.sync_api import sync_playwright

    from .xsession import Compositor, Pointer, XServer

    logs = out / "logs"
    for folder in (out, work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    found = frontend_cursors(src)
    names = list(dict.fromkeys([*COMMON, *sorted(found)]))
    RESULT.clear()
    RESULT.update(cursors=names, frontend_cursors=found, themes=[], left_out_for_time=[], errors=[],
                  packages={kind: (PACKAGE_LISTS / f"cursor-packages-{kind}.txt").read_text().split()
                            if (PACKAGE_LISTS / f"cursor-packages-{kind}.txt").is_file() else None
                            for kind in ("installed", "missing")})
    listed = themes()
    started = time.monotonic()
    xs = XServer(logs)
    try:
        RESULT["xserver"] = xs.start()
        comp = Compositor(xs, logs)
        RESULT["compositor"] = comp.start()
        pointer = Pointer(xs)
        try:
            with sync_playwright() as pw:
                for n, theme in enumerate(listed):
                    if time.monotonic() - started > budget_s:
                        RESULT["left_out_for_time"].append(theme["name"])
                        continue
                    try:
                        theme.update(one_theme(pw, xs, pointer, theme, names, out, work / f"theme-{n:02d}"))
                    except Exception as exc:
                        theme["error"] = repr(exc)
                        RESULT["errors"].append({"theme": theme["name"], "error": repr(exc)})
                    RESULT["themes"].append(theme)
                    write(out)
        finally:
            RESULT["compositor_stop"] = comp.stop()
    except Exception as exc:
        RESULT["errors"].append({"theme": None, "error": repr(exc)})
    finally:
        xs.stop()
        RESULT["seconds"] = round(time.monotonic() - started, 1)
        write(out)
    return RESULT


def numbers(result: dict) -> dict:
    """What summary.json keeps of the sheet."""
    return {
        "themes": [t["name"] for t in result.get("themes") or []],
        "sheets": [t.get("sheet") for t in result.get("themes") or [] if t.get("sheet")],
        "cursors": result.get("cursors"),
        "themes_with_an_open_hand_file": [t["name"] for t in result.get("themes") or [] if t.get("has_open_hand_file")],
        "grab_looks_like": {t["name"]: t.get("grab_looks_like") for t in result.get("themes") or [] if "grab_looks_like" in t},
        "not_found": {t["name"]: t["not_found"] for t in result.get("themes") or [] if t.get("not_found")},
        "left_out_for_time": result.get("left_out_for_time"),
        "packages": result.get("packages"),
        "seconds": result.get("seconds"),
        "errors": result.get("errors"),
    }

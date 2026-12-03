"""The cursor sheet: how Chrome on the recorder takes an X cursor theme, and
the cursors a recording shows under a few themes.

Chrome ignores XCURSOR_THEME: under it, gate 1's 48 themes drew the same
cursors. Chromium's X11 cursor loader looks for the theme in GTK's
gtk-cursor-theme-name, then in the X resource Xcursor.theme, then takes the
theme named default; XCURSOR_SIZE sets the size. Each of those ways (WAYS)
is tried on two unlike themes (PAIR_FIRST, PAIR_SECOND): Chrome starts in
kiosk mode with the way naming one theme, on a page of plain boxes, one per
cursor of PROBE; the real pointer (XTest) rests on each box in turn and one
frame is grabbed as the recording grabs it, the cursor being where that frame
differs from Chrome's screenshot of the page. A way takes the theme when the
two themes' arrows differ, and the sheet fails when no way does. The sweep
then shows PROBE under each theme of SWEEP the image has, named the first way
that took the theme, default meaning nothing named. Each theme's sheet and
each cursor's image are kept at the recording's own pixels; themes.json says
what each way did, what the default theme points to and which X cursor files
each theme has.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import traceback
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
#: A cursor value in CSS, or in a style set from TypeScript.
CURSOR_RE = re.compile(r"cursor\s*[:=]\s*[\"'`]?([a-z-]+)")
#: The cursors each theme is shown with: the arrow, the hand on a link, the
#: text beam, and the hands of a drag.
PROBE = ("default", "pointer", "text", "grab", "grabbing")
#: The ways a theme is named, in the order the sweep prefers them: GTK's
#: settings.ini in Chrome's XDG_CONFIG_HOME, the X resource Xcursor.theme
#: (xrdb -merge), and a theme named default in Chrome's home that inherits it.
WAYS = ("gtk", "xrdb", "home_default")
#: Two unlike themes: a colored Bibata when the image has one, else DMZ's
#: white arrows, against DMZ's black ones.
PAIR_FIRST = ("Bibata-Modern-Amber", "Bibata-Original-Amber", "Bibata-Modern-Ice", "DMZ-White")
PAIR_SECOND = "DMZ-Black"
#: The themes the sweep shows; default is the one Chrome takes when nothing
#: names one.
SWEEP = ("Adwaita", "Yaru", "DMZ-White", "breeze_cursors", "Bibata-Modern-Classic", "default")
#: How long the sweep may take; the themes after it are listed as left out.
SWEEP_BUDGET_S = 180.0
#: Two images of a cursor differ when more pixels than this differ by more
#: than 24 in a channel.
DIFFER_MIN_PIXELS = 20
#: The X cursor files themes.json reports on.
X_FILES = ("openhand", "grab", "closedhand", "grabbing", "pointer", "hand1", "hand2", "left_ptr",
           "default", "xterm", "text", "fleur", "dnd-move", "dnd-copy", "dnd-none")
ICONS = Path("/usr/share/icons")
#: The image's lists of the cursor theme packages it installed and could not.
PACKAGE_LISTS = Path("/etc/guide-media")
#: The square cut around each cursor's hot spot, in screen pixels.
CROP = 192
BOX_W, BOX_H, GAP, COLUMNS = 140, 120, 10, 8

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


def themes() -> dict[str, dict]:
    """The X cursor themes the image has, by name: what each inherits and
    which X cursor files it holds."""
    listed: dict[str, dict] = {}
    for folder in sorted(ICONS.iterdir()) if ICONS.is_dir() else []:
        cursors = folder / "cursors"
        if not cursors.is_dir():
            continue
        index = folder / "index.theme"
        inherits = None
        if index.is_file():
            match = re.search(r"^Inherits\s*=\s*(.+)$", index.read_text(errors="replace"), re.MULTILINE)
            inherits = match.group(1).strip() if match else None
        listed[folder.name] = {"inherits": inherits, "files": len(list(cursors.iterdir())),
                               "x_files": {name: (cursors / name).exists() for name in X_FILES}}
    return listed


def xrdb(xs, *args: str) -> dict:
    """xrdb on the recorder's display."""
    return chrome.run(["xrdb", "-display", xs.name, *args], timeout=20)


def environment(xs) -> dict:
    """What names the theme when nothing else does (the default theme's
    index.theme and the x-cursor-theme alternative behind it), what else
    Chrome's GTK could read, and the display's resources before any way."""
    index = ICONS / "default" / "index.theme"
    gtk_settings = Path("/etc/xdg/gtk-3.0/settings.ini")
    return {
        "default_index_theme": {
            "path": str(index),
            "points_to": os.path.realpath(index) if index.exists() else None,
            "text": index.read_text(errors="replace")[:600] if index.is_file() else None,
        },
        "x_cursor_theme_alternative": chrome.run(["update-alternatives", "--query", "x-cursor-theme"]),
        "etc_xdg_gtk3_settings": gtk_settings.read_text(errors="replace")[:600] if gtk_settings.is_file() else None,
        "gtk": chrome.run(["dpkg-query", "-W", "-f", "${Package} ${Version}\n",
                           "libgtk-3-0t64", "libgtk-3-0", "libgtk-4-1"]),
        "resources_before": xrdb(xs, "-query"),
    }


def set_way(way: str | None, theme: str, folder: Path, xs) -> tuple[dict, dict]:
    """Name *theme* the way *way* does for a Chrome started with a fresh home
    and config folder under *folder*; None names nothing. The display's
    resources are cleared first. Returns Chrome's environment and what was
    set."""
    home, config = folder / "home", folder / "config"
    for path in (home, config):
        path.mkdir(parents=True, exist_ok=True)
    env = {"XCURSOR_THEME": None, "XCURSOR_SIZE": chrome.CURSOR_SIZE, "HOME": str(home),
           "XDG_CONFIG_HOME": str(config)}
    did: dict = {"way": way, "theme": theme, "resources_cleared": xrdb(xs, "-remove").get("rc")}
    if way == "gtk":
        text = f"[Settings]\ngtk-cursor-theme-name={theme}\ngtk-cursor-theme-size={chrome.CURSOR_SIZE}\n"
        for version in ("gtk-3.0", "gtk-4.0"):
            path = config / version / "settings.ini"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        did["settings.ini"] = text
    elif way == "xrdb":
        path = folder / "Xresources"
        path.write_text(f"Xcursor.theme: {theme}\nXcursor.size: {chrome.CURSOR_SIZE}\n")
        did["merge"] = xrdb(xs, "-nocpp", "-merge", str(path))
        did["resources"] = xrdb(xs, "-query").get("out")
        if did["merge"].get("rc") != 0:
            raise RuntimeError(f"xrdb -merge failed: {did['merge']}")
    elif way == "home_default":
        path = home / ".icons" / "default" / "index.theme"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[Icon Theme]\nInherits={theme}\n")
        did["index.theme"] = str(path)
    elif way is not None:
        raise ValueError(f"no way {way!r}")
    return env, did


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


def pixels_differing(a: np.ndarray | None, b: np.ndarray | None) -> int | None:
    """How many pixels of two cuts differ by more than 24 in a channel."""
    if a is None or b is None or a.shape != b.shape:
        return None
    return int((np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=-1) > 24).sum())


def session(pw, xs, pointer, env: dict, work: Path) -> dict:
    """Chrome started with *env* on the boxes of PROBE, the real pointer at
    rest on each in turn and one frame grabbed there as the recording grabs
    it. Returns where each cursor showed, and its cut under "cuts", which
    themes.json leaves out."""
    from . import check
    from .xsession import grab_frame

    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    pointer.move(PX_W - 8, PX_H - 8)
    context, launch = chrome.launch(pw, xs, work / "profile", env=env)
    cuts: dict = {}
    seen: dict = {}
    try:
        page = context.pages[0] if context.pages else context.new_page()
        page.set_content(page_html(list(PROBE)))
        page.wait_for_function("() => window.__boxes && window.__boxes.ready", timeout=30000)
        placed = chrome.fill_screen(xs)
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
        for n, name in enumerate(PROBE):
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
            cuts[name] = np.ascontiguousarray(fr.crop(frame, (x, y, CROP, CROP)))
            seen[name] = {"at": [round(at[0], 1), round(at[1], 1)], **(box or {"box": None})}
    finally:
        context.close()
    for name, cut in cuts.items():
        alike = []
        for other, other_cut in cuts.items():
            differing = pixels_differing(other_cut, cut)
            if other != name and differing is not None and differing <= DIFFER_MIN_PIXELS:
                alike.append(other)
        seen[name]["same_as"] = alike
    return {
        "launch": launch, "placed": placed.get("placed"),
        "calibration": {k: cal.get(k) for k in ("scale", "offset", "assumed")},
        "cursors": seen,
        "not_found": [name for name, pose in seen.items() if not pose.get("box")],
        "seconds": round(time.monotonic() - started, 1),
        "cuts": cuts,
    }


def sheet(title: str, tiles: list[tuple[str, np.ndarray | None]], path: Path, columns: int = len(PROBE)) -> None:
    """The cuts side by side at the recording's own pixels, each named in a
    band below it; nothing is drawn on a cut."""
    tile_w, tile_h, header = CROP + 16, CROP + 16 + 20, 28
    rows = max(1, math.ceil(len(tiles) / columns))
    im = Image.new("RGB", (columns * tile_w + 8, header + rows * tile_h + 8), (40, 40, 40))
    draw = ImageDraw.Draw(im)
    draw.text((8, 9), title, fill=(255, 255, 255))
    for n, (name, cut) in enumerate(tiles):
        r, c = divmod(n, columns)
        x, y = 8 + c * tile_w, header + r * tile_h
        if cut is not None:
            im.paste(Image.fromarray(cut), (x + 8, y + 8))
        draw.text((x + 8, y + 8 + CROP + 4), name, fill=(255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def write(out: Path) -> None:
    (out / "themes.json").write_text(json.dumps(RESULT, indent=2, sort_keys=True, default=str) + "\n")


def try_ways(pw, xs, pointer, first: str, second: str, out: Path, work: Path) -> None:
    """Each way of WAYS naming *first*, then *second*: whether the cursors
    differ, and a proof sheet of both rows."""
    for way in WAYS:
        trial: dict = {"themes": [first, second]}
        RESULT["ways"][way] = trial
        cuts: dict = {}
        try:
            for n, theme in enumerate((first, second)):
                folder = work / f"{way}-{n}"
                env, did = set_way(way, theme, folder, xs)
                found = session(pw, xs, pointer, env, folder)
                cuts[theme] = found.pop("cuts")
                trial[theme] = {"set": did, **found}
        except Exception as exc:
            trial["error"] = repr(exc)
            RESULT["errors"].append({"way": way, "error": repr(exc), "traceback": traceback.format_exc()[-2000:]})
        finally:
            xrdb(xs, "-remove")
        if len(cuts) == 2:
            a, b = cuts[first], cuts[second]
            trial["pixels_differing"] = {name: pixels_differing(a.get(name), b.get(name)) for name in PROBE}
            arrows_seen = all("default" not in (trial[theme].get("not_found") or []) for theme in (first, second))
            trial["takes_the_theme"] = bool(arrows_seen and (trial["pixels_differing"]["default"] or 0) > DIFFER_MIN_PIXELS)
            trial["proof"] = f"proof/{way}.png"
            sheet(f"{way}: {first} (top) against {second} (bottom)",
                  [(name, a.get(name)) for name in PROBE] + [(name, b.get(name)) for name in PROBE],
                  out / trial["proof"])
        write(out)
    RESULT["way"] = next((way for way in WAYS if RESULT["ways"][way].get("takes_the_theme")), None)


def sweep(pw, xs, pointer, way: str, installed: dict, out: Path, work: Path, budget_s: float) -> None:
    """PROBE under each theme of SWEEP the image has, named *way*, and default
    named nothing: each theme's sheet and each cursor's image."""
    started = time.monotonic()
    for n, name in enumerate(SWEEP):
        if name != "default" and name not in installed:
            RESULT["sweep_missing"].append(name)
            continue
        if time.monotonic() - started > budget_s:
            RESULT["left_out_for_time"].append(name)
            continue
        entry: dict = {"name": name, "x_files": (installed.get(name) or {}).get("x_files")}
        RESULT["sweep"].append(entry)
        try:
            folder = work / f"sweep-{n}"
            env, did = set_way(None if name == "default" else way, name, folder, xs)
            found = session(pw, xs, pointer, env, folder)
            cuts = found.pop("cuts")
            entry.update(set=did, **found)
            entry["sheet"] = f"sweep/{name}.png"
            sheet(f"{name}: each cursor as the recording shows it, 1:1",
                  [(cursor, cuts.get(cursor)) for cursor in PROBE], out / entry["sheet"])
            entry["images"] = {}
            for cursor, cut in cuts.items():
                entry["images"][cursor] = f"sweep/{name}/{cursor}.png"
                fr.save_png(cut, out / entry["images"][cursor])
            entry["grab_looks_like"] = (found["cursors"].get("grab") or {}).get("same_as")
        except Exception as exc:
            entry["error"] = repr(exc)
            RESULT["errors"].append({"theme": name, "error": repr(exc), "traceback": traceback.format_exc()[-2000:]})
        finally:
            xrdb(xs, "-remove")
        write(out)
    RESULT["sweep_seconds"] = round(time.monotonic() - started, 1)


def run(out: Path, work: Path, src: Path, budget_s: float = SWEEP_BUDGET_S) -> dict:
    """Each way's proof, then the sweep's sheets and images, into *out*, and
    themes.json. Returns its content."""
    from playwright.sync_api import sync_playwright

    from .xsession import Compositor, Pointer, XServer

    logs = out / "logs"
    for folder in (out, work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    RESULT.clear()
    RESULT.update(probe=list(PROBE), ways={}, way=None, sweep=[], sweep_missing=[], left_out_for_time=[],
                  errors=[], frontend_cursors=frontend_cursors(src),
                  packages={kind: (PACKAGE_LISTS / f"cursor-packages-{kind}.txt").read_text().split()
                            if (PACKAGE_LISTS / f"cursor-packages-{kind}.txt").is_file() else None
                            for kind in ("installed", "missing")})
    installed = themes()
    RESULT["installed"] = installed
    RESULT["pair"] = [next((name for name in PAIR_FIRST if name in installed), None),
                      PAIR_SECOND if PAIR_SECOND in installed else None]
    started = time.monotonic()
    xs = XServer(logs)
    try:
        RESULT["xserver"] = xs.start()
        RESULT["environment"] = environment(xs)
        comp = Compositor(xs, logs)
        RESULT["compositor"] = comp.start()
        pointer = Pointer(xs)
        try:
            with sync_playwright() as pw:
                if None in RESULT["pair"]:
                    RESULT["errors"].append({"way": None, "error": f"the image lacks a theme of the pair {RESULT['pair']}"})
                else:
                    try_ways(pw, xs, pointer, *RESULT["pair"], out, work)
                if RESULT["way"]:
                    sweep(pw, xs, pointer, RESULT["way"], installed, out, work, budget_s)
                else:
                    RESULT["sweep_skipped"] = "no way of naming a theme changed Chrome's cursors"
        finally:
            RESULT["compositor_stop"] = comp.stop()
    except Exception as exc:
        RESULT["errors"].append({"phase": "run", "error": repr(exc), "traceback": traceback.format_exc()[-4000:]})
    finally:
        xs.stop()
        RESULT["seconds"] = round(time.monotonic() - started, 1)
        write(out)
    return RESULT


def numbers(result: dict) -> dict:
    """What summary.json keeps of the sheet."""
    environment_ = result.get("environment") or {}
    index = environment_.get("default_index_theme") or {}
    return {
        "pair": result.get("pair"),
        "way": result.get("way"),
        "ways": {
            way: {"takes_the_theme": trial.get("takes_the_theme"),
                  "pixels_differing": trial.get("pixels_differing"),
                  "not_found": {theme: (trial.get(theme) or {}).get("not_found") for theme in trial.get("themes") or []},
                  "proof": trial.get("proof"),
                  "error": trial.get("error")}
            for way, trial in (result.get("ways") or {}).items()
        },
        "default_theme": {
            "index_theme_points_to": index.get("points_to"),
            "index_theme": index.get("text"),
            "x_cursor_theme_alternative": (environment_.get("x_cursor_theme_alternative") or {}).get("out"),
            "etc_xdg_gtk3_settings": environment_.get("etc_xdg_gtk3_settings"),
            "gtk": (environment_.get("gtk") or {}).get("out"),
        },
        "sweep": {
            theme["name"]: {"sheet": theme.get("sheet"), "grab_looks_like": theme.get("grab_looks_like"),
                            "not_found": theme.get("not_found"), "seconds": theme.get("seconds"),
                            "error": theme.get("error")}
            for theme in result.get("sweep") or []
        },
        "sweep_missing": result.get("sweep_missing"),
        "sweep_skipped": result.get("sweep_skipped"),
        "sweep_seconds": result.get("sweep_seconds"),
        "left_out_for_time": result.get("left_out_for_time"),
        "packages": result.get("packages"),
        "seconds": result.get("seconds"),
        "errors": [{k: v for k, v in error.items() if k != "traceback"} for error in result.get("errors") or []],
    }

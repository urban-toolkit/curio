"""Probe: Chrome's own file dialog, opened and answered with real clicks.

Signed in on the projects page, off camera; the notebook the import tests use
(docs/examples/dataflows/test_notebook.ipynb) copied alone into Documents in
Chrome's home (chrome.HOME), whose Desktop and Downloads are emptied. Chrome's
GTK draws the dialog at 2x in its header-bar layout and opens it in the home
(chrome.py); the placer fits it inside the screen and centres it over the
page as it maps (xsession.Placer).

On camera, real clicks only. The pointer glides to Import Jupyter notebook
and clicks it, and the dialog opens on the home, Home selected in its places.
Its places, its list and its Open button are read from a frame grabbed
without the cursor (read_dialog): the header bar down to its rule, the Open
button the last of the bar's buttons on the right, found by their edges (no
default response makes it blue); the list below its column header's rule, a
selected row its blue band. Documents is the second place below the
selected Home when the list shows the home's three folders alone. The
pointer glides to Documents and clicks it, then to the notebook, alone in the
list, and clicks it, then to Open and clicks it; with no Open button to read,
it double-clicks the notebook. The dialog must close and the import land.
When a step cannot be read or does not do what it should, the recording
stops there and the notebook is opened off camera by its path (Ctrl+L, the
path typed, Return), which fails opened_by_clicks_on_camera.

Off camera after that, the dialog is opened a second time for the keyboard's
lines: keys typed through XTest reach it (its X focus, which the placer gives
a window as it maps, as a window manager does, or the pointer on it under
PointerRoot; a click on it otherwise, and the probe's own focus last, which
fails), and Return on its typed path closes it. The import's lines read the
first opening: a dataflow named after the notebook with a node for each code
cell (the import-only cell's is the Setup node).

The dialog must open fully on screen above the version strip the cutter
drops, centred over the page within DIALOG_CENTRE_PX, with its Open button
whole; and the cursor at rest over its list must be the theme's arrow:
XFixes's image of it, which ffmpeg draws, the same as Breeze's left_ptr at 48.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import numpy as np

from . import chrome
from . import frames as fr
from .probing import TYPE_RATE, Probe, box_center, common_lines, common_numbers, execute

NAME = "dialog"
USERNAME = "guideprobe_dialog"
NOTEBOOK = "test_notebook.ipynb"
#: The dataflow the import makes: the file's name without .ipynb.
IMPORTED = "test_notebook"
BUTTON = "Import Jupyter notebook"
#: How long the dialog, its closing and the import may take, in seconds.
DIALOG_S, CLOSE_S, IMPORT_S = 20.0, 15.0, 150.0
#: The version strip at the screen's foot, which the cutter drops: a dialog
#: must end above it.
STRIP_PX = 64
#: How far a dialog's centre may be from the page's, in screen pixels.
DIALOG_CENTRE_PX = 4
#: Adwaita's blue: a selected row's background.
BLUE, BLUE_TOLERANCE = (53, 132, 228), 40
#: The line between the places and the list (#cdc7c2, #d5d0cc when the dialog
#: is not focused), within SEPARATOR_TOLERANCE in each channel.
SEPARATOR, SEPARATOR_TOLERANCE = (209, 203, 199), 14
#: A rule: a line across a part of the dialog (the header bar's foot, the
#: list's column header's, the foot's), 1 to RULE_PX rows each of one tone
#: (RULE_EVEN of its pixels within RULE_TONE in luma of the row's median, and
#: that median within RULE_LUMA), which differs by more than RULE_STEP from the
#: rows just above and below it.
RULE_PX, RULE_EVEN, RULE_TONE, RULE_LUMA, RULE_STEP = 6, 0.9, 6, (150, 235), 8
#: The header bar runs from the dialog's top to its first rule across the
#: dialog, at least HEADER_MIN_PX below the top.
HEADER_MIN_PX = 40
#: A header bar's button is where its pixels differ from their row's median by
#: more than BUTTON_STEP in luma (its face is lighter than the bar, its edges
#: darker), in at least BUTTON_H[0] of the bar's rows.
BUTTON_STEP = 12
#: Text and icons on a row that is not selected: darker than INK_DARK. A row's
#: ink spans at least INK_SPAN pixels across (an icon and its name do; a stray
#: mark does not). A selected row is its blue band, whatever is on it.
INK_DARK, INK_SPAN = 150, 40
#: The folders the home's list shows, which tell that Home is the place selected.
HOME_ROWS = len(chrome.HOME_FOLDERS)
#: The Open button's least and largest width and height, in screen pixels; it
#: holds its label, so it is at least BUTTON_ASPECT times as wide as tall (the
#: search button beside it is square).
BUTTON_W, BUTTON_H, BUTTON_ASPECT = (60, 600), (30, 140), 1.5

RESULT: dict = {}


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url))


# --- windows ----------------------------------------------------------------------

def new_window(xs, before: set, seconds: float) -> tuple[dict | None, float | None]:
    """The largest window mapped since *before* (the ids then) that no window
    manager would leave alone, within *seconds*, and when it was seen."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = [w for w in xs.windows() if w.get("id") not in before and "width" in w
                 and not w.get("override_redirect")]
        if found:
            return max(found, key=lambda w: w["width"] * w["height"]), time.monotonic()
        time.sleep(0.05)
    return None, None


def mapped(xs, window_id: int) -> bool:
    return any(w.get("id") == window_id for w in xs.windows())


def window(xs, window_id: int) -> dict | None:
    return next((w for w in xs.windows() if w.get("id") == window_id), None)


def wait_gone(xs, window_id: int, seconds: float) -> float | None:
    """When *window_id* went, within *seconds*; None while it stays."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not mapped(xs, window_id):
            return time.monotonic()
        time.sleep(0.05)
    return None


def rect_of(win: dict | None) -> list[int] | None:
    return [win["x"], win["y"], win["width"], win["height"]] if win and "width" in win else None


def keys_reach(focus: dict, win: dict, pointer: tuple[int, int]) -> str | None:
    """How keys go to *win*: its X focus (the X focus is in it), the
    pointer on it (the X focus is PointerRoot, so keys go to the window under
    the pointer, and the pointer is on it); None when they do not."""
    if focus.get("toplevel") == win["id"]:
        return "its X focus"
    if focus.get("focus") == "PointerRoot":
        x, y = pointer
        if win["x"] <= x < win["x"] + win["width"] and win["y"] <= y < win["y"] + win["height"]:
            return "the pointer on it"
    return None


def dialog_geometry(rect: list[int], page: list[int] | None, screen: tuple[int, int]) -> dict:
    """Whether the dialog at *rect* is on the screen, above the version
    strip, and centred over the page's window *page*."""
    x, y, w, h = rect
    width, height = screen
    out: dict = {"rect": rect, "page": page, "screen": [width, height], "bottom_limit": height - STRIP_PX,
                 "on_screen": x >= 0 and y >= 0 and x + w <= width and y + h <= height - STRIP_PX}
    if page:
        off = [x + w / 2 - (page[0] + page[2] / 2), y + h / 2 - (page[1] + page[3] / 2)]
        out["centre_off_px"] = [round(v, 1) for v in off]
        out["centred"] = all(abs(v) <= DIALOG_CENTRE_PX for v in off)
    else:
        out["centred"] = False
    return out


# --- reading the dialog from a frame ----------------------------------------------

def _near(arr: np.ndarray, color, tolerance: int) -> np.ndarray:
    return np.abs(arr.astype(np.int16) - np.asarray(color, dtype=np.int16)).max(axis=-1) <= tolerance


def _luma(arr: np.ndarray) -> np.ndarray:
    return arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114


def runs(flags, min_len: int = 1, gap: int = 0) -> list[tuple[int, int]]:
    """The runs of true in *flags*, each (start, end) with its end left out;
    runs closer than *gap* joined, runs shorter than *min_len* dropped."""
    found: list[list[int]] = []
    start = None
    for i, flag in enumerate(list(flags) + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if found and start - found[-1][1] < gap:
                found[-1][1] = i
            else:
                found.append([start, i])
            start = None
    return [(a, b) for a, b in found if b - a >= min_len]


def rules(frame: np.ndarray, x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    """The rules across the screen's columns x0 to x1 between its rows y0 and
    y1, each (top, bottom) with its bottom left out: runs of 1 to RULE_PX
    rows of one tone, each within RULE_LUMA, set off by more than RULE_STEP
    from the rows above and below them (RULE_*). A run at y0 or y1 has no row
    on that side to differ from, so it is none."""
    luma = _luma(frame[y0:y1, x0:x1].astype(np.float32))
    if luma.size == 0:
        return []
    median = np.median(luma, axis=1)
    even = (np.abs(luma - median[:, None]) <= RULE_TONE).mean(axis=1) >= RULE_EVEN
    toned = even & (median >= RULE_LUMA[0]) & (median <= RULE_LUMA[1])
    found: list[tuple[int, int]] = []
    start = None
    for i in range(len(median) + 1):
        if start is not None and not (i < len(median) and toned[i] and abs(median[i] - median[i - 1]) <= RULE_TONE / 2):
            if i - start <= RULE_PX and start > 0 and i < len(median):
                tone = float(median[start:i].mean())
                if abs(float(median[start - 1]) - tone) > RULE_STEP and abs(float(median[i]) - tone) > RULE_STEP:
                    found.append((y0 + start, y0 + i))
            start = None
        if start is None and i < len(median) and toned[i]:
            start = i
    return found


def header_bar(frame: np.ndarray, rect: list[int]) -> dict | None:
    """The dialog's header bar: from its top to its first rule across the
    dialog HEADER_MIN_PX or more below it (the bar's foot); None with no such
    rule in its upper half."""
    x, y, w, h = rect
    found = rules(frame, x + 10, x + w - 10, y + HEADER_MIN_PX, y + h // 2)
    if not found:
        return None
    return {"top": y, "bottom": found[0][0], "rule": list(found[0])}


def separator(frame: np.ndarray, rect: list[int], top: int) -> dict | None:
    """The line between the dialog's places and its list, below *top* (the
    header bar's foot): its x, and the top and bottom of the part of the
    dialog it divides."""
    x, y, w, h = rect
    x0, x1 = x + int(w * 0.05), x + int(w * 0.6)
    y0, y1 = y + int(h * 0.2), y + int(h * 0.95)
    counts = _near(frame[y0:y1, x0:x1], SEPARATOR, SEPARATOR_TOLERANCE).sum(axis=0)
    if counts.size == 0 or counts.max() < 0.5 * (y1 - y0):
        return None
    sx = x0 + int(np.nonzero(counts >= 0.9 * counts.max())[0].min())
    column = _near(frame[top:y + h, sx:sx + 1], SEPARATOR, SEPARATOR_TOLERANCE)[:, 0]
    longest = max(runs(column, min_len=20, gap=6), key=lambda r: r[1] - r[0], default=None)
    if longest is None:
        return None
    return {"x": sx, "top": top + longest[0], "bottom": top + longest[1]}


def _rows(part: np.ndarray, top: int) -> dict:
    """The rows of a list of a GTK dialog in *part* (its top at *top* on the
    screen), in order: a selected row is its blue band; the others are where
    text and icons are between the bands, none joined across a band."""
    blue = _near(part, BLUE, BLUE_TOLERANCE).mean(axis=1) >= 0.6
    dark = _luma(part) < INK_DARK
    ink = dark.sum(axis=1) >= 2
    blue_runs = runs(blue, min_len=20)
    edges = [0] + [v for band in blue_runs for v in band] + [len(blue)]
    rows = []
    for k, (s, e) in enumerate(zip(edges, edges[1:])):
        if k % 2:
            rows.append({"top": top + s, "bottom": top + e, "centre": top + (s + e) // 2, "selected": True})
            continue
        for a, b in runs(ink[s:e], min_len=8, gap=12):
            cols = np.nonzero(dark[s + a:s + b].any(axis=0))[0]
            if cols.size == 0 or cols.max() - cols.min() < INK_SPAN:
                continue
            rows.append({"top": top + s + a, "bottom": top + s + b, "centre": top + s + (a + b) // 2,
                         "selected": False})
    return {"rows": rows, "selected": [i for i, r in enumerate(rows) if r["selected"]],
            "blue": [[top + a, top + b] for a, b in blue_runs]}


def places(frame: np.ndarray, rect: list[int], sep: dict) -> dict:
    """The dialog's places: each row and which is selected."""
    x0, x1 = rect[0] + 6, sep["x"] - 6
    out = _rows(frame[sep["top"]:sep["bottom"], x0:x1], sep["top"])
    out.update(x0=x0, x1=x1)
    return out


def file_list(frame: np.ndarray, rect: list[int], sep: dict) -> dict | None:
    """The dialog's list of files, right of its places: the tallest part
    between two rules there, below the path bar and the column header (whose
    rule is the list's top) down to the foot's rule; its rows, and which is
    selected."""
    x0, x1 = sep["x"] + 8, rect[0] + rect[2] - 8
    found = rules(frame, x0, x1, sep["top"], rect[1] + rect[3])
    parts = [(a[1], b[0]) for a, b in zip(found, found[1:])]
    if not parts:
        return None
    top, bottom = max(parts, key=lambda p: p[1] - p[0])
    if bottom - top < 20:
        return None
    out = _rows(frame[top:bottom, x0:x1], top)
    out.update(x0=x0, x1=x1, top=top, bottom=bottom, rules=[list(r) for r in found])
    return out


def header_buttons(frame: np.ndarray, rect: list[int], header: dict) -> list[list[int]]:
    """The buttons in the right half of the dialog's header bar, left to
    right, each its box [x, y, width, height]: the columns whose pixels
    differ from their row's median (the bar's own tone) by more than
    BUTTON_STEP in BUTTON_H[0] or more of the bar's rows, at least BUTTON_W[0]
    wide, and the rows where most of those columns do."""
    x, _, w, _ = rect
    y0, y1 = header["top"], header["bottom"]
    luma = _luma(frame[y0:y1, x:x + w].astype(np.float32))
    if luma.size == 0:
        return []
    away = np.abs(luma - np.median(luma, axis=1)[:, None]) > BUTTON_STEP
    half = w // 2
    boxes = []
    for a, b in runs(away[:, half:].sum(axis=0) >= BUTTON_H[0], min_len=BUTTON_W[0]):
        rows_of = runs(away[:, half + a:half + b].mean(axis=1) >= 0.5, min_len=BUTTON_H[0], gap=4)
        if rows_of:
            ra = max(rows_of, key=lambda r: r[1] - r[0])
            boxes.append([x + half + a, y0 + ra[0], b - a, ra[1] - ra[0]])
    return boxes


def open_button(frame: np.ndarray, rect: list[int], header: dict) -> dict:
    """The Open button: the last button on the right of the dialog's header
    bar, read by its edges (header_buttons); its box and centre, and whether
    it is whole on the dialog and above the strip."""
    x, y, w, h = rect
    buttons = header_buttons(frame, rect, header)
    if not buttons:
        return {"where": "header bar", "buttons": [], "box": None, "whole": False}
    box = buttons[-1]
    plausible = (BUTTON_W[0] <= box[2] <= BUTTON_W[1] and BUTTON_H[0] <= box[3] <= BUTTON_H[1]
                 and box[2] >= BUTTON_ASPECT * box[3])
    inside = box[0] > x and box[1] > y and box[0] + box[2] < x + w and box[1] + box[3] < y + h
    above = box[1] + box[3] <= frame.shape[0] - STRIP_PX
    return {"where": "header bar", "buttons": buttons, "box": box,
            "centre": [box[0] + box[2] / 2, box[1] + box[3] / 2], "plausible": plausible,
            "inside_the_dialog": inside, "above_the_strip": above, "whole": plausible and inside and above}


def read_dialog(frame: np.ndarray, rect: list[int]) -> dict:
    """What a frame without the cursor shows of the dialog at *rect*: its
    header bar and the Open button in it, the line between its places and
    its list below the bar, its places, its list, and where Documents is:
    the second place below the selected one when that one is Home, the list
    showing the home's folders alone."""
    out: dict = {"rect": rect}
    header = header_bar(frame, rect)
    out["header_bar"] = header
    if header is None:
        out["open"] = {"where": "header bar", "buttons": [], "box": None, "whole": False}
        out["why"] = "no header bar: no rule across the dialog below its top"
        return out
    out["open"] = open_button(frame, rect, header)
    sep = separator(frame, rect, header["bottom"])
    out["separator"] = sep
    if sep is None:
        out["why"] = "no line between places and list"
        return out
    out["places"] = places(frame, rect, sep)
    out["list"] = file_list(frame, rect, sep)
    rows = out["places"]["rows"]
    selected = out["places"]["selected"]
    listed = len(out["list"]["rows"]) if out["list"] else None
    if len(selected) != 1:
        out["why"] = f"{len(selected)} places selected"
    elif listed != HOME_ROWS:
        out["why"] = f"the list shows {listed} rows, not the home's {HOME_ROWS} folders"
    elif selected[0] + 2 >= len(rows):
        out["why"] = f"no place two below the selected one ({len(rows)} places)"
    else:
        row = rows[selected[0] + 2]
        x0, x1 = out["places"]["x0"], out["places"]["x1"]
        out["documents"] = {"index": selected[0] + 2, "at": [x0 + 0.45 * (x1 - x0), row["centre"]]}
    return out


# --- the scene ---------------------------------------------------------------------

def _grab(probe: Probe, name: str, keep: bool = False) -> np.ndarray:
    """The screen now, without the cursor, as the recording grabs it."""
    from .xsession import grab_frame

    path = probe.work / f"{name}-nocursor.png"
    grab_frame(probe.xs, path, cursor=False)
    if keep:
        shutil.copyfile(path, probe.out / "frames" / f"{name}-nocursor.png")
    return fr.load_rgb(path)


def _cursor(probe: Probe, arrow: dict | None, rect: list[int] | None) -> dict:
    """The cursor the screen shows now (XFixes), whether it is the theme's
    arrow and whether the pointer is on *rect*."""
    from .xsession import cursor_brief, same_cursor

    shown = probe.xs.cursor_image()
    out = {**(cursor_brief(shown) or {}), **same_cursor(shown, arrow)}
    x, y = shown["x"], shown["y"]
    out["over_the_dialog"] = bool(rect) and rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]
    return out


def _by_clicks(probe: Probe, dialog_id: int, rect: list[int], layout: dict, arrow: dict | None) -> str | None:
    """Documents, the notebook and Open clicked on camera, each read off a
    frame first. None once the dialog has closed; else why it did not."""
    R = probe.result
    R["clicks"] = {}
    docs = layout.get("documents")
    if docs is None:
        return f"Documents not read from the places: {layout.get('why')}"
    probe.glide(docs["at"], 1.0, "to Documents")
    time.sleep(0.3)
    R["clicks"]["documents"] = probe.click()
    time.sleep(0.9)
    probe.still("documents")
    there = read_dialog(_grab(probe, "documents", keep=True), rect)
    R["layout_in_documents"] = there
    R["documents_selected"] = (there.get("places") or {}).get("selected") == [docs["index"]]
    files = (there.get("list") or {}).get("rows") or []
    R["files_in_documents"] = len(files)
    if not R["documents_selected"] or len(files) != 1:
        return "Documents did not open with the notebook alone in its list"
    listed = there["list"]
    at = (listed["x0"] + min(320.0, 0.3 * (listed["x1"] - listed["x0"])), files[0]["centre"])
    probe.glide(at, 0.8, "to the notebook")
    time.sleep(0.3)
    R["clicks"]["notebook"] = probe.click()
    time.sleep(0.6)
    probe.still("notebook-selected")
    R["cursor_over_dialog"] = _cursor(probe, arrow, rect)
    chosen = read_dialog(_grab(probe, "notebook-selected", keep=True), rect)
    R["layout_with_the_notebook"] = chosen
    R["notebook_selected"] = any(r["selected"] for r in (chosen.get("list") or {}).get("rows") or [])
    button = chosen.get("open") or {}
    R["open_button"] = button
    if button.get("whole"):
        probe.glide(tuple(button["centre"]), 0.8, "to Open")
        time.sleep(0.3)
        R["clicks"]["open"] = probe.click()
        R["opened_by"] = "Open"
    else:
        # No Open button to read: the notebook double-clicked, as a person
        # opens a file with no button to hand.
        first = probe.click()
        time.sleep(0.1)
        R["clicks"]["double"] = [first, probe.click()]
        R["opened_by"] = "a double click on the notebook"
    gone = wait_gone(probe.xs, dialog_id, CLOSE_S)
    R["dialog_closed_by_clicks"] = gone is not None
    if gone is None:
        return "the dialog stayed open after the clicks"
    R["closed_at"] = gone
    R["closed_after_last_click_s"] = round(gone - probe.pointer.buttons[-1][0], 3)
    return None


def _by_keys(probe: Probe, dialog_id: int, path: Path) -> dict:
    """The dialog answered with keys, off camera: how keys reach it, Ctrl+L,
    *path* typed at TYPE_RATE, Return, and whether it closed."""
    out: dict = {}
    win = window(probe.xs, dialog_id)
    if win is None:
        return {"error": "the dialog is not mapped"}
    out["focus"] = probe.xs.input_focus()
    out["keys_by"] = keys_reach(out["focus"], win, probe.pointer.position())
    if out["keys_by"] is None:
        probe.glide((win["x"] + win["width"] * 0.62, win["y"] + win["height"] * 0.72), 0.6, "onto the dialog, off camera")
        time.sleep(0.3)
        out["clicked_on_dialog"] = probe.click()
        time.sleep(0.5)
        out["focus_after_click"] = probe.xs.input_focus()
        clicked = keys_reach(out["focus_after_click"], win, probe.pointer.position())
        if clicked:
            out["keys_by"] = f"a click on it ({clicked})"
        else:
            probe.xs.set_focus(dialog_id)
            time.sleep(0.3)
            out["focus_given_by_probe"] = probe.xs.input_focus()
            out["keys_by"] = "the probe's X focus"
    probe.keys.chord("Control_L", "l")
    time.sleep(0.8)
    out["typed"] = probe.keys.type(str(path), rate=TYPE_RATE)
    time.sleep(0.6)
    out["return"] = probe.keys.chord("Return")
    gone = wait_gone(probe.xs, dialog_id, CLOSE_S)
    out["closed"] = gone is not None
    out["closed_after_return_s"] = round(gone - out["return"], 3) if gone is not None else None
    return out


def _import(probe: Probe, backend_url: str, token: str, closed_at: float | None) -> dict:
    """The dataflow the import made, once it is there; none comes while the
    dialog stays open."""
    from ..utils import api_json

    found = None
    deadline = time.monotonic() + (IMPORT_S if closed_at is not None else 0)
    while time.monotonic() < deadline:
        projects = api_json(f"{backend_url}/api/projects", token, timeout=120)
        found = next((p for p in projects if p.get("name") == IMPORTED), None)
        if found:
            break
        time.sleep(1.0)
    out = {"project": found, "waited": closed_at is not None,
           "after_close_s": round(time.monotonic() - closed_at, 1) if found and closed_at else None}
    if found:
        dataflow = api_json(f"{backend_url}/api/projects/{found['id']}", token)["spec"]["dataflow"]
        nodes = dataflow.get("nodes") or []
        out.update(nodes=len(nodes), edges=len(dataflow.get("edges") or []),
                   node_types=[n.get("type") for n in nodes], titles=[n.get("title") for n in nodes])
    return out


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import REPO_ROOT, stub_db_login, wait_for_projects_page
    from .xsession import cursor_brief, theme_cursor

    R = probe.result
    source = Path(REPO_ROOT) / "docs" / "examples" / "dataflows" / NOTEBOOK
    R["home"] = chrome.make_home()
    R["cleared"] = {name: chrome.clear_folder(chrome.HOME / name) for name in chrome.HOME_FOLDERS}
    notebook = chrome.HOME / "Documents" / NOTEBOOK
    notebook.write_bytes(source.read_bytes())
    R["notebook"] = str(notebook)
    R["code_cells"] = sum(1 for cell in json.loads(source.read_text())["cells"] if cell.get("cell_type") == "code")
    arrow = theme_cursor()
    R["theme_arrow"] = cursor_brief(arrow)

    page = probe.launch(pw, backend_url=backend_url)
    login = stub_db_login(page, frontend_url, backend_url, username=USERNAME, name="Guide Probe",
                          project_name="Guide probe")
    token = login["token"]
    page.goto(f"{frontend_url}/projects", wait_until="load")
    wait_for_projects_page(page, timeout=60000)
    probe.fill_screen()
    button = page.get_by_role("button", name=BUTTON, exact=True)
    button.wait_for(state="visible", timeout=30000)
    target = probe.screen(box_center(button.bounding_box()))
    windows = probe.xs.windows()
    R["x_windows_before"] = windows
    R["focus_before"] = probe.xs.input_focus()
    page_window = chrome.chrome_window(windows)
    R["page_window"] = page_window
    R["cursor_on_page"] = _cursor(probe, arrow, None)

    probe.record()
    probe.glide(target, 1.2, "to Import Jupyter notebook")
    time.sleep(0.4)
    R["click"] = probe.click()
    dialog, seen = new_window(probe.xs, {w.get("id") for w in windows}, DIALOG_S)
    R["dialog"] = dialog
    if dialog is None:
        R["x_windows_after_click"] = probe.xs.windows()
        raise AssertionError(f"no window opened within {DIALOG_S:.0f} s of the click")
    R["dialog_seen_after_click_s"] = round(seen - R["click"][1], 3)
    time.sleep(1.5)
    probe.still("dialog-open")
    settled = window(probe.xs, dialog["id"]) or dialog
    R["dialog_settled"] = settled
    R["x_windows_with_dialog"] = probe.xs.windows()
    R["dialog_children"] = probe.attempt("dialog children", probe.xs.children, dialog["id"])
    R["placed"] = (probe.xs.placements() or {}).get("dialogs_placed")
    rect = rect_of(settled)
    R["dialog_geometry"] = dialog_geometry(rect, rect_of(page_window), probe.xs.size)
    R["focus_on_open"] = probe.xs.input_focus()
    R["focus_in_dialog_on_open"] = R["focus_on_open"].get("toplevel") == dialog["id"]
    R["chrome_gtk"] = probe.attempt("chrome's gtk", chrome.browser_process, probe.work / "profile")
    layout = read_dialog(_grab(probe, "dialog-layout", keep=True), rect)
    R["layout_at_open"] = layout
    R["open_button"] = layout.get("open")

    why = _by_clicks(probe, dialog["id"], rect, layout, arrow)
    R["on_camera"] = why or "opened by clicks"
    if why is None:
        R["import"] = _import(probe, backend_url, token, R.get("closed_at"))
        time.sleep(2.0)
        probe.still("imported")
        time.sleep(0.5)
        probe.stop_recording()
    else:
        time.sleep(0.6)
        probe.still("where-the-clicks-stopped")
        time.sleep(0.3)
        probe.stop_recording()
        if "cursor_over_dialog" not in R:
            win = window(probe.xs, dialog["id"])
            if win:
                probe.glide((win["x"] + win["width"] * 0.62, win["y"] + win["height"] * 0.72), 0.6,
                            "onto the dialog, off camera")
                time.sleep(0.4)
            R["cursor_over_dialog"] = _cursor(probe, arrow, rect)
        R["fallback"] = _by_keys(probe, dialog["id"], notebook)
        R["import"] = _import(probe, backend_url, token,
                              time.monotonic() if R["fallback"].get("closed") else None)

    # The keyboard's lines: the fallback's keys when it ran, else a second
    # opening of the dialog, off camera.
    keys = R.get("fallback")
    if keys is None:
        target = probe.screen(box_center(button.bounding_box()))
        probe.glide(target, 0.6, "to Import Jupyter notebook again, off camera")
        time.sleep(0.3)
        before = {w.get("id") for w in probe.xs.windows()}
        R["second_click"] = probe.click()
        again, _ = new_window(probe.xs, before, DIALOG_S)
        if again is None:
            keys = {"error": f"no window opened within {DIALOG_S:.0f} s of the second click"}
        else:
            time.sleep(1.2)
            keys = _by_keys(probe, again["id"], notebook)
        R["second_opening"] = keys
    R["keys_by"] = keys.get("keys_by")
    R["dialog_closed_on_return"] = keys.get("closed")


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    imported = result.get("import") or {}
    geometry = result.get("dialog_geometry") or {}
    cursor = result.get("cursor_over_dialog") or {}
    return {
        **common_lines(result),
        "dialog_opened": bool(result.get("dialog")),
        "dialog_fully_on_screen": geometry.get("on_screen") is True,
        "dialog_centered": geometry.get("centred") is True,
        "open_button_visible": (result.get("open_button") or {}).get("whole") is True,
        "cursor_is_the_theme_arrow_over_the_dialog": cursor.get("over_the_dialog") is True and cursor.get("same") is True,
        "opened_by_clicks_on_camera": result.get("on_camera") == "opened by clicks" and not result.get("fallback"),
        "keys_reach_the_dialog_by_real_input": bool(result.get("keys_by"))
        and result.get("keys_by") != "the probe's X focus",
        "dialog_closed_on_return": result.get("dialog_closed_on_return") is True,
        "import_landed": bool(imported.get("project")) and imported.get("nodes") == result.get("code_cells"),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    keep = ("id", "x", "y", "width", "height", "name", "class", "override_redirect")
    dialog = result.get("dialog_settled") or result.get("dialog") or {}
    return {
        **common_numbers(result),
        "dialog": {key: dialog.get(key) for key in keep} if dialog else None,
        "dialog_seen_after_click_s": result.get("dialog_seen_after_click_s"),
        "dialog_geometry": result.get("dialog_geometry"),
        "placed": result.get("placed"),
        "dialog_children": result.get("dialog_children"),
        "x_windows_with_dialog": [{key: w.get(key) for key in keep} for w in result.get("x_windows_with_dialog") or []],
        "page_window": result.get("page_window"),
        "chrome_gtk": result.get("chrome_gtk"),
        "file_chooser_read": (result.get("launch") or {}).get("file_chooser_read"),
        "home": result.get("home"),
        "layout_at_open": result.get("layout_at_open"),
        "layout_in_documents": result.get("layout_in_documents"),
        "layout_with_the_notebook": result.get("layout_with_the_notebook"),
        "documents_selected": result.get("documents_selected"),
        "files_in_documents": result.get("files_in_documents"),
        "notebook_selected": result.get("notebook_selected"),
        "open_button": result.get("open_button"),
        "opened_by": result.get("opened_by"),
        "on_camera": result.get("on_camera"),
        "clicks": result.get("clicks"),
        "dialog_closed_by_clicks": result.get("dialog_closed_by_clicks"),
        "closed_after_last_click_s": result.get("closed_after_last_click_s"),
        "theme_arrow": result.get("theme_arrow"),
        "cursor_on_page": result.get("cursor_on_page"),
        "cursor_over_dialog": result.get("cursor_over_dialog"),
        "focus_before": result.get("focus_before"),
        "focus_on_open": result.get("focus_on_open"),
        "focus_in_dialog_on_open": result.get("focus_in_dialog_on_open"),
        "fallback": result.get("fallback"),
        "second_opening": result.get("second_opening"),
        "keys_by": result.get("keys_by"),
        "dialog_closed_on_return": result.get("dialog_closed_on_return"),
        "notebook": result.get("notebook"),
        "code_cells": result.get("code_cells"),
        "import": result.get("import"),
    }

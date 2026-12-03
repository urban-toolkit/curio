"""Probe: Chrome's own file dialog, opened and answered with real input.

Signed in on the projects page, off camera; the notebook the import tests use
(docs/examples/dataflows/test_notebook.ipynb) copied alone into a folder of
the work folder. Chrome runs with GTK at device scale 2 (GDK_SCALE), as on a
2x desktop, so its dialog matches the page. On camera the real pointer glides
to Import Jupyter notebook and clicks it, and the X window Chrome opens is
found: its place and size, its name and class, whether it holds the keyboard
with no window manager to give it, and its frames as a viewer sees it. The
pointer glides onto it; keys reach it when the X focus is in it, or is
PointerRoot (keys go to the window under the pointer) with the pointer on
it. When they do not, a click on it, then, as a click-to-focus window
manager would, the keyboard given to it; how they reached it is said, and
only real input passes. Ctrl+L opens the dialog's location field, XTest
types the notebook's path at 12 characters a second and Return opens it.
The dialog must close and the import land: a dataflow named after the
notebook with a node for each code cell (the import-only cell's is the Setup
node).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .probing import (TYPE_RATE, Probe, box_center, common_lines, common_numbers, execute)

NAME = "dialog"
USERNAME = "guideprobe_dialog"
NOTEBOOK = "test_notebook.ipynb"
#: The dataflow the import makes: the file's name without .ipynb.
IMPORTED = "test_notebook"
BUTTON = "Import Jupyter notebook"
#: How long the dialog, its closing and the import may take, in seconds.
DIALOG_S, CLOSE_S, IMPORT_S = 20.0, 15.0, 150.0
#: Where on the dialog the pointer rests, and clicks when the keyboard is not
#: in it: a share of its width and height, over its list of files, below the
#: files a fresh folder shows.
ON_DIALOG = (0.62, 0.72)

RESULT: dict = {}


def run(out: Path, work: Path, frontend_url: str, backend_url: str) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, lambda p, pw: _scene(p, pw, frontend_url, backend_url))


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


def keys_reach(focus: dict, window: dict, pointer: tuple[int, int]) -> str | None:
    """How keys go to *window*: its X focus (the X focus is in it), the
    pointer on it (the X focus is PointerRoot, so keys go to the window under
    the pointer, and the pointer is on it); None when they do not."""
    if focus.get("toplevel") == window["id"]:
        return "its X focus"
    if focus.get("focus") == "PointerRoot":
        x, y = pointer
        if window["x"] <= x < window["x"] + window["width"] and window["y"] <= y < window["y"] + window["height"]:
            return "the pointer on it"
    return None


def _scene(probe: Probe, pw, frontend_url: str, backend_url: str) -> None:
    from ..utils import REPO_ROOT, api_json, stub_db_login, wait_for_projects_page

    R = probe.result
    source = Path(REPO_ROOT) / "docs" / "examples" / "dataflows" / NOTEBOOK
    folder = probe.work / "notebooks"
    folder.mkdir(parents=True, exist_ok=True)
    notebook = folder / NOTEBOOK
    notebook.write_bytes(source.read_bytes())
    R["notebook"] = str(notebook)
    R["code_cells"] = sum(1 for cell in json.loads(source.read_text())["cells"] if cell.get("cell_type") == "code")

    page = probe.launch(pw, backend_url=backend_url, env={"GDK_SCALE": "2", "NO_AT_BRIDGE": "1"})
    login = stub_db_login(page, frontend_url, backend_url, username=USERNAME, name="Guide Probe",
                          project_name="Guide probe")
    token = login["token"]
    page.goto(f"{frontend_url}/projects", wait_until="load")
    wait_for_projects_page(page, timeout=60000)
    probe.fill_screen()
    button = page.get_by_role("button", name=BUTTON, exact=True)
    button.wait_for(state="visible", timeout=30000)
    target = box_center(button.bounding_box())
    windows = probe.xs.windows()
    R["x_windows_before"] = windows
    R["focus_before"] = probe.xs.input_focus()

    probe.record()
    probe.glide(probe.screen(target), 1.2, "to Import Jupyter notebook")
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
    R["dialog_settled"] = next((w for w in probe.xs.windows() if w.get("id") == dialog["id"]), None)
    R["x_windows_with_dialog"] = probe.xs.windows()
    R["dialog_children"] = probe.attempt("dialog children", probe.xs.children, dialog["id"])
    R["focus_on_open"] = probe.xs.input_focus()
    R["focus_in_dialog_on_open"] = R["focus_on_open"].get("toplevel") == dialog["id"]

    placed = R["dialog_settled"] or dialog
    rest = (placed["x"] + placed["width"] * ON_DIALOG[0], placed["y"] + placed["height"] * ON_DIALOG[1])
    probe.glide(rest, 1.0, "onto the dialog")
    time.sleep(0.4)
    R["focus_with_pointer_on_it"] = probe.xs.input_focus()
    R["keys_by"] = keys_reach(R["focus_with_pointer_on_it"], placed, probe.pointer.position())
    if R["keys_by"] is None:
        R["clicked_on_dialog"] = probe.click()
        time.sleep(0.5)
        R["focus_after_click"] = probe.xs.input_focus()
        clicked = keys_reach(R["focus_after_click"], placed, probe.pointer.position())
        if clicked:
            R["keys_by"] = f"a click on it ({clicked})"
        else:
            probe.xs.set_focus(dialog["id"])
            time.sleep(0.3)
            R["focus_given_by_probe"] = probe.xs.input_focus()
            R["keys_by"] = "the probe's X focus"
    probe.keys.chord("Control_L", "l")
    time.sleep(0.8)
    probe.still("location-field")
    R["typed"] = probe.keys.type(str(notebook), rate=TYPE_RATE)
    time.sleep(0.8)
    probe.still("path-typed")
    R["return"] = probe.keys.chord("Return")
    deadline = time.monotonic() + CLOSE_S
    while mapped(probe.xs, dialog["id"]) and time.monotonic() < deadline:
        time.sleep(0.05)
    R["dialog_closed"] = not mapped(probe.xs, dialog["id"])
    R["dialog_closed_after_return_s"] = round(time.monotonic() - R["return"], 3) if R["dialog_closed"] else None
    if not R["dialog_closed"]:
        probe.still("dialog-still-open")
        R["x_windows_dialog_open"] = probe.xs.windows()

    found = None
    # No import comes while the dialog stays open.
    deadline = time.monotonic() + (IMPORT_S if R["dialog_closed"] else 0)
    while time.monotonic() < deadline:
        projects = api_json(f"{backend_url}/api/projects", token, timeout=120)
        found = next((p for p in projects if p.get("name") == IMPORTED), None)
        if found:
            break
        time.sleep(1.0)
    R["import"] = {"project": found, "after_return_s": round(time.monotonic() - R["return"], 1) if found else None,
                   "waited": R["dialog_closed"]}
    if found:
        dataflow = api_json(f"{backend_url}/api/projects/{found['id']}", token)["spec"]["dataflow"]
        nodes = dataflow.get("nodes") or []
        R["import"].update(nodes=len(nodes), edges=len(dataflow.get("edges") or []),
                           node_types=[n.get("type") for n in nodes], titles=[n.get("title") for n in nodes])
    time.sleep(2.0)
    probe.still("imported")
    time.sleep(0.5)
    probe.stop_recording()


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    imported = result.get("import") or {}
    return {
        **common_lines(result),
        "dialog_opened": bool(result.get("dialog")),
        "keys_reach_the_dialog_by_real_input": bool(result.get("keys_by"))
        and result.get("keys_by") != "the probe's X focus",
        "dialog_closed_on_return": result.get("dialog_closed") is True,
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
        "dialog_children": result.get("dialog_children"),
        "x_windows_with_dialog": [{key: w.get(key) for key in keep} for w in result.get("x_windows_with_dialog") or []],
        "focus_before": result.get("focus_before"),
        "focus_on_open": result.get("focus_on_open"),
        "focus_in_dialog_on_open": result.get("focus_in_dialog_on_open"),
        "focus_with_pointer_on_it": result.get("focus_with_pointer_on_it"),
        "focus_after_click": result.get("focus_after_click"),
        "focus_given_by_probe": result.get("focus_given_by_probe"),
        "keys_by": result.get("keys_by"),
        "window": result.get("window"),
        "notebook": result.get("notebook"),
        "dialog_closed": result.get("dialog_closed"),
        "dialog_closed_after_return_s": result.get("dialog_closed_after_return_s"),
        "code_cells": result.get("code_cells"),
        "import": result.get("import"),
    }

"""What a take's hand reaches past the page, on the screen the camera
records: Chrome's own file dialog, read off the screen as probe_dialog.py
reads it, and a file window, PCManFM, opened as probe_file_window.py opens
it, both in Chrome's home (chrome.HOME).

On camera there is only real input on them, the driver's: its clicks on the
dialog's places, its list and its Open button, each aimed where the wait of
the step before read it off a frame grabbed without the cursor
(probe_dialog.read_dialog), and its drag of a file from the file window
(driver.Driver._file_drag). Off camera, a scene's setup puts the files a
dialog will open in the home (put_in_home), or opens the file window on its
folder (open_files): the window placed over the right of the page, each
file's icon found where the window changed as the file was written into the
folder, then the window put under Chrome's until a drag shows it. Nothing
here draws on the page or answers a dialog for the page.

A window manager's part, which no X server does by itself, is done here as
xsession.Placer does it: a window raised and given the keyboard when it is
shown, put under the page and the keyboard given back to Chrome when the
page takes over again.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

from . import chrome
from .driver import NotYet, TakeFailed

#: How long the file window and a file in it may take to show, in seconds.
WINDOW_S, FILE_S = 25.0, 8.0
#: The least time between two reads of the dialog off the screen (a grab of
#: the whole screen each).
READ_GAP_S = 0.25
#: Where the pointer presses a file's icon: across its middle, this far down
#: its box (the icon above its name), as probe_file_window presses it.
ICON_DOWN = 0.38
#: Where the pointer clicks a place of the dialog, across the places' column
#: (probe_dialog's click on Documents), and a file of its list: this far into
#: the list, or LIST_IN_SHARE of its width when that is less.
PLACE_ACROSS = 0.45
LIST_IN_PX, LIST_IN_SHARE = 320.0, 0.3


class Desktop:
    """One take's desktop on the display *xs*: its files in *work*, the file
    window's log in *logs*."""

    def __init__(self, xs, work: Path, logs: Path):
        self.xs, self.work, self.logs = xs, Path(work), Path(logs)
        self.notes: dict = {}
        self.proc = None
        self.proc_log = None
        self.files_window: int | None = None
        #: Each file's icon in the file window: [x, y, width, height], screen pixels.
        self.files: dict[str, list[int]] = {}
        self.page_window: int | None = None
        #: The dialog read open: its window and rect; the place selected when
        #: it opened (the home); the last read of it the clicks aim by.
        self.dialog: dict | None = None
        self.home: int | None = None
        self.layout: dict | None = None
        self.read_at = 0.0
        self.last_signature = None

    # --- the screen -------------------------------------------------------------------

    def page_window_id(self) -> int:
        """Chrome's window over the whole screen, which the page is in."""
        if self.page_window is None:
            found = chrome.chrome_window(self.xs.windows())
            if not found:
                raise TakeFailed("no Chrome window on the screen")
            self.page_window = found["id"]
        return self.page_window

    def grab(self, path: Path) -> Path:
        """The screen now, without the cursor, as the recording grabs it."""
        from .xsession import grab_frame

        grab_frame(self.xs, path, cursor=False)
        return path

    def watch(self):
        """A WindowWatch started: the override-redirect windows (a drag's
        image), the pointer and the cursor, logged every 10 ms."""
        from .xsession import WindowWatch

        watch = WindowWatch(self.xs)
        watch.start()
        return watch

    def point(self, tgt: dict) -> tuple[float, float]:
        """Where on the screen the pointer goes on *tgt*: a file's icon, or a
        part of the dialog as its last read found it."""
        if "file" in tgt:
            x, y, w, h = self.file_box(tgt["file"])
            return x + w / 2, y + h * ICON_DOWN
        part = tgt.get("dialog")
        layout = self.layout or {}
        if part == "place":
            places = layout.get("places") or {}
            rows = places.get("rows") or []
            index = self.place_index(tgt["place"])
            if index >= len(rows):
                raise TakeFailed(f"the file dialog shows {len(rows)} places, none at {index} for {tgt['place']}")
            return places["x0"] + PLACE_ACROSS * (places["x1"] - places["x0"]), rows[index]["centre"]
        if part == "row":
            listed = layout.get("list") or {}
            rows = listed.get("rows") or []
            k = int(tgt["row"])
            if k >= len(rows):
                raise TakeFailed(f"the file dialog lists {len(rows)} rows, none at {k}")
            return listed["x0"] + min(LIST_IN_PX, LIST_IN_SHARE * (listed["x1"] - listed["x0"])), rows[k]["centre"]
        if part == "open":
            button = layout.get("open") or {}
            if not button.get("whole"):
                raise TakeFailed(f"the file dialog's Open button was not read whole: {button}")
            return float(button["centre"][0]), float(button["centre"][1])
        raise TakeFailed(f"no part {part!r} of the file dialog")

    # --- files in the home, off camera --------------------------------------------------

    def put_in_home(self, folder: str, files: dict) -> dict:
        """Off camera: the home's folders made, *folder* emptied and *files*
        (name: text or bytes) written into it, where the file dialog will
        find them."""
        home = chrome.make_home()
        path = chrome.HOME / folder
        removed = chrome.clear_folder(path)
        for name, data in files.items():
            (path / name).write_bytes(data if isinstance(data, bytes) else str(data).encode())
        note = {"folder": str(path), "removed": removed, "files": sorted(files), "home": home}
        self.notes.setdefault("put_in_home", []).append(note)
        return note

    def open_files(self, folder: str, files: dict) -> dict:
        """Off camera: the file window opened on the home's *folder*, emptied,
        and placed at probe_file_window.WINDOW over the page; *files* (name:
        text or bytes) written into the folder one at a time, each icon found
        where the window changed (changed_part); then the window put under
        Chrome's, the keyboard given back to Chrome, until a drag shows it."""
        from . import frames as fr
        from . import probe_file_window as pf

        if self.proc is not None:
            raise TakeFailed("the file window is open already")
        chrome.make_home()
        path = chrome.HOME / folder
        removed = chrome.clear_folder(path)
        kit = pf.toolkit(pf.FILE_MANAGER)
        env, made = pf.file_manager_env(SimpleNamespace(work=self.work, xs=self.xs), kit["toolkit"])
        self.page_window_id()
        before = {w.get("id") for w in self.xs.windows()}
        self.logs.mkdir(parents=True, exist_ok=True)
        self.proc_log = open(self.logs / "pcmanfm.log", "a")
        self.proc = subprocess.Popen([pf.FILE_MANAGER, str(path)], env=env, cwd=str(chrome.HOME),
                                     stdout=self.proc_log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     start_new_session=True)
        window = None
        deadline = time.monotonic() + WINDOW_S
        while window is None and time.monotonic() < deadline and self.proc.poll() is None:
            found = [w for w in self.xs.windows() if w.get("id") not in before and "width" in w
                     and not w.get("override_redirect")]
            window = max(found, key=lambda w: w["width"] * w["height"]) if found else None
            if window is None:
                time.sleep(0.1)
        if window is None:
            raise TakeFailed(f"PCManFM showed no window within {WINDOW_S:.0f} s (exit {self.proc.poll()}); "
                             f"see logs/pcmanfm.log")
        time.sleep(1.0)
        self.files_window = window["id"]
        self.xs.place(window["id"], *pf.WINDOW)
        time.sleep(1.5)
        for name, data in files.items():
            empty = fr.load_rgb(self.grab(self.work / "files-before.png"))
            (path / name).write_bytes(data if isinstance(data, bytes) else str(data).encode())
            item = None
            deadline = time.monotonic() + FILE_S
            while item is None and time.monotonic() < deadline:
                time.sleep(0.5)
                item = pf.changed_part(empty, fr.load_rgb(self.grab(self.work / "files-after.png")), pf.WINDOW)
            if item is None:
                raise TakeFailed(f"{name} never showed in the file window within {FILE_S:.0f} s")
            self.files[name] = [int(v) for v in item["box"]]
        self.hide_files()
        note = {"folder": str(path), "removed": removed, "toolkit": kit, "file_manager": made,
                "window": window, "placed": list(pf.WINDOW), "icons": dict(self.files)}
        self.notes["file_window"] = note
        return note

    def files_rect(self) -> list[int]:
        """Where the file window is placed: x, y, width, height, screen pixels."""
        from .probe_file_window import WINDOW

        if self.files_window is None:
            raise TakeFailed("no file window: the scene's setup opens it (Desktop.open_files)")
        return list(WINDOW)

    def file_box(self, name: str) -> list[int]:
        if name not in self.files:
            raise TakeFailed(f"no {name} in the file window: it holds {sorted(self.files)}")
        return list(self.files[name])

    def show_files(self) -> float:
        """The file window raised over the page where it was placed and given
        the keyboard, as a window manager shows a window. Returns when the X
        server has it."""
        rect = self.files_rect()
        self.xs.place(self.files_window, *rect)
        self.xs.set_focus(self.files_window)
        return time.monotonic()

    def hide_files(self) -> float:
        """The file window put under Chrome's, which covers the screen, and
        the keyboard given back to Chrome, as a window manager does when the
        page is clicked. Returns when the X server has it."""
        self.files_rect()
        self.xs.lower(self.files_window)
        self.xs.set_focus(self.page_window_id())
        return time.monotonic()

    # --- Chrome's file dialog -----------------------------------------------------------

    def place_index(self, place: str) -> int:
        """The row of *place* in the dialog's places: the home's folders
        follow Home, which was selected as the dialog opened, in
        chrome.HOME_FOLDERS's order (GTK's)."""
        if self.home is None:
            raise TakeFailed("the file dialog was not read open on the home")
        if place not in chrome.HOME_FOLDERS:
            raise TakeFailed(f"{place} is none of the home's folders {chrome.HOME_FOLDERS}")
        return self.home + 1 + chrome.HOME_FOLDERS.index(place)

    def dialog_window(self) -> dict | None:
        """The file dialog: the largest window a window manager would manage
        besides Chrome's and the file window."""
        page = self.page_window_id()
        found = [w for w in self.xs.windows() if "width" in w and not w.get("override_redirect")
                 and w.get("id") not in (page, self.files_window)]
        return max(found, key=lambda w: w["width"] * w["height"]) if found else None

    def _read(self):
        """The dialog read off a frame grabbed without the cursor
        (probe_dialog.read_dialog), its window's id with it, no sooner than
        READ_GAP_S after the read before; a NotYet when no dialog shows."""
        from . import frames as fr
        from . import probe_dialog as pd

        win = self.dialog_window()
        if win is None:
            return NotYet("no file dialog on the screen")
        delay = self.read_at + READ_GAP_S - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.read_at = time.monotonic()
        layout = pd.read_dialog(fr.load_rgb(self.grab(self.work / "dialog.png")), pd.rect_of(win))
        layout["window"] = win["id"]
        return layout

    @staticmethod
    def _signature(layout: dict) -> tuple:
        """What two reads of a dialog at rest share."""
        places = layout.get("places") or {}
        listed = layout.get("list") or {}
        return (layout.get("window"), tuple(layout.get("rect") or ()), len(places.get("rows") or []),
                tuple(places.get("selected") or ()), len(listed.get("rows") or []),
                tuple((layout.get("open") or {}).get("box") or ()))

    def dialog_open(self):
        """The dialog open and still (two reads in a row the same), on the
        home: one place selected, the list showing the home's folders alone,
        the Open button read; that place kept as the home's."""
        got = self._read()
        if isinstance(got, NotYet):
            return got
        signature = self._signature(got)
        again = signature == self.last_signature
        self.last_signature = signature
        if got.get("why"):
            return NotYet(f"the file dialog at {got.get('rect')} reads: {got['why']}")
        if not again:
            return NotYet(f"the file dialog at {got.get('rect')} read once; it must read the same twice")
        self.dialog = {"id": got["window"], "rect": got["rect"]}
        self.home = got["places"]["selected"][0]
        self.layout = got
        self.notes.setdefault("dialogs", []).append({"rect": got["rect"], "home": self.home,
                                                     "places": len(got["places"]["rows"])})
        return {"dialog": got["window"], "rect": got["rect"], "home": self.home,
                "places": len(got["places"]["rows"]), "rows": len(got["list"]["rows"])}

    def _same_dialog(self, got: dict) -> None:
        if self.dialog is None or got.get("window") != self.dialog["id"]:
            raise TakeFailed(f"the file dialog on the screen ({got.get('window')}) is not the one read open "
                             f"({(self.dialog or {}).get('id')})")

    def dialog_in(self, place: str, rows: int):
        """The dialog in *place*: that place selected, its list holding
        *rows* rows."""
        got = self._read()
        if isinstance(got, NotYet):
            return got
        self._same_dialog(got)
        index = self.place_index(place)
        selected = (got.get("places") or {}).get("selected")
        listed = (got.get("list") or {}).get("rows") or []
        if selected != [index]:
            return NotYet(f"the file dialog's places select {selected}, not {place} ({index})")
        if len(listed) != rows:
            return NotYet(f"the file dialog lists {len(listed)} rows in {place}, not {rows}")
        self.layout = got
        return {"place": place, "index": index, "rows": len(listed)}

    def dialog_row_selected(self, row: int):
        """The dialog's list row *row* selected and its Open button whole."""
        got = self._read()
        if isinstance(got, NotYet):
            return got
        self._same_dialog(got)
        listed = (got.get("list") or {}).get("rows") or []
        if row >= len(listed) or not listed[row].get("selected"):
            return NotYet(f"the file dialog's row {row} is not selected: {[r.get('selected') for r in listed]}")
        button = got.get("open") or {}
        if not button.get("whole"):
            return NotYet(f"the file dialog's Open button reads {button}")
        self.layout = got
        return {"row": row, "open": button.get("box")}

    def dialog_closed(self):
        """The dialog read open is gone from the screen."""
        if self.dialog is None:
            raise TakeFailed("no file dialog was read open")
        if any(w.get("id") == self.dialog["id"] for w in self.xs.windows()):
            return NotYet("the file dialog is still on the screen")
        closed = {"dialog": self.dialog["id"]}
        self.dialog = self.layout = self.home = self.last_signature = None
        return closed

    # --- the end ----------------------------------------------------------------------

    def close(self) -> dict:
        """The file window's process ended. Returns what the desktop did, for
        the take's record."""
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.notes["file_manager_exit"] = self.proc.returncode
            self.proc = None
        if self.proc_log is not None:
            self.proc_log.close()
            self.proc_log = None
        return self.notes

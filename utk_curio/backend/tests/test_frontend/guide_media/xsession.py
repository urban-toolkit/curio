"""The X display the guide's clips are recorded on.

Xvfb at 2560x1504 with Composite, picom compositing it, an x11grab recording
of the whole screen with the X cursor drawn in, a pointer that moves, presses
and releases through XTest, as a person's would, with every position logged,
and a keyboard that types through XTest.

Each session starts with the root window's cursor set to the recording's
theme's arrow (``set_root_cursor``), which every window that names no cursor
of its own shows, a GTK dialog's and a file window's among them, and with a
placer (``Placer``): the little a window manager does here, a dialog fit
inside the screen and centred over its window as it maps, the keyboard given
to each window that maps and back to a dialog's window when it goes; every
other request of a window goes through as it was asked. It reparents and
decorates nothing, so Chrome's window, its drags and every window's place
stay as the probes and scenes read them.

The recorder's container shares the runner's network, so it shares the
host's abstract unix sockets too: the display is a number no X server on the
host holds, and Xvfb listens on its socket file alone (``-nolisten local``),
which only this container sees.
"""

from __future__ import annotations

import os
import select
import signal
import struct
import subprocess
import threading
import time
from pathlib import Path

from Xlib import X, Xutil, display as xdisplay, error as xerror
from Xlib.ext import xtest

from .chrome import CURSOR_SIZE, CURSOR_THEME

WIDTH, HEIGHT = 2560, 1504
#: The cursor the root window shows: the theme's arrow.
ROOT_CURSOR = "left_ptr"
#: Where X cursor themes are.
ICONS = Path("/usr/share/icons")
#: An X cursor file's chunk that holds an image.
XCURSOR_IMAGE = 0xFFFD0002
#: Two cursor images are the same when no pixel differs by more than this in
#: a channel (premultiplied ARGB, as the server keeps a cursor).
CURSOR_CHANNEL_TOLERANCE = 2
#: The share of the screen's width and of its height a dialog keeps clear on
#: each side: 256 and 150 pixels of 2560x1504, so a dialog stays above the
#: 64-pixel version strip the cutter drops.
DIALOG_MARGIN = (0.10, 0.10)
#: The most of the placer's log a session keeps.
PLACER_LOG_MAX = 400

#: Where an X server listens: its socket file, and on Linux an abstract
#: socket of the same name, which /proc/net/unix lists with a leading @.
SOCKET = "/tmp/.X11-unix/X{number}"


def abstract_sockets() -> set[str]:
    """The abstract unix sockets bound in this network namespace."""
    try:
        lines = Path("/proc/net/unix").read_text().splitlines()[1:]
    except OSError:
        return set()
    names = set()
    for line in lines:
        parts = line.split(None, 7)
        if len(parts) == 8 and parts[7].startswith("@"):
            names.add(parts[7].strip())
    return names


def free_display(first: int = 99, last: int = 199) -> int:
    """The first display number from *first* that nothing holds: no lock
    file, no socket file, and no abstract socket, which a host's X server
    keeps in the network namespace this container shares."""
    taken = abstract_sockets()
    for number in range(first, last + 1):
        socket_file = SOCKET.format(number=number)
        if Path(f"/tmp/.X{number}-lock").exists() or Path(socket_file).exists():
            continue
        if "@" + socket_file in taken:
            continue
        return number
    raise RuntimeError(f"no free X display from :{first} to :{last}")


def _wait(predicate, timeout: float, step: float = 0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return predicate()


def _stop(proc: subprocess.Popen | None, sig=signal.SIGTERM, timeout: float = 10) -> int | None:
    if proc is None or proc.poll() is not None:
        return None if proc is None else proc.returncode
    proc.send_signal(sig)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait(timeout=5)


def _cursor_file(theme: str, name: str, depth: int = 0) -> Path | None:
    """The X cursor file *theme* has for *name*, or a theme it inherits has,
    as libXcursor looks for it."""
    path = ICONS / theme / "cursors" / name
    if path.is_file():
        return path.resolve()
    index = ICONS / theme / "index.theme"
    if depth > 4 or not index.is_file():
        return None
    for line in index.read_text(errors="replace").splitlines():
        if line.strip().startswith("Inherits"):
            for parent in line.split("=", 1)[-1].split(","):
                found = _cursor_file(parent.strip(), name, depth + 1) if parent.strip() else None
                if found:
                    return found
    return None


def theme_cursor(theme: str = CURSOR_THEME, name: str = ROOT_CURSOR, size: int | str = CURSOR_SIZE) -> dict | None:
    """The image an X cursor theme gives *name* at *size*, as libXcursor
    picks it: the file's image of the nominal size nearest *size*. Its width,
    height, hot spot, premultiplied ARGB pixels row by row, file and nominal
    size; None when the theme has no such cursor."""
    path = _cursor_file(theme, name)
    if path is None:
        return None
    data = path.read_bytes()
    if data[:4] != b"Xcur":
        return None
    header, _version, count = struct.unpack_from("<III", data, 4)
    toc = [struct.unpack_from("<III", data, header + 12 * k) for k in range(count)]
    images = [(nominal, position) for kind, nominal, position in toc if kind == XCURSOR_IMAGE]
    if not images:
        return None
    nominal = min({n for n, _ in images}, key=lambda n: (abs(n - int(size)), n))
    position = next(p for n, p in images if n == nominal)
    chunk, _kind, _nominal, _v, width, height, xhot, yhot, _delay = struct.unpack_from("<9I", data, position)
    argb = list(struct.unpack_from(f"<{width * height}I", data, position + chunk))
    return {"file": str(path), "nominal": nominal, "width": width, "height": height, "xhot": xhot,
            "yhot": yhot, "argb": argb}


def cursor_brief(image: dict | None) -> dict | None:
    """A cursor image without its pixels: its size, hot spot, serial and file."""
    if not image:
        return None
    return {key: image.get(key) for key in ("width", "height", "xhot", "yhot", "serial", "x", "y", "file", "nominal")
            if image.get(key) is not None}


def same_cursor(shown: dict | None, want: dict | None) -> dict:
    """Whether the cursor *shown* (XFixes's image) is *want* (a theme's):
    the same size and hot spot and no pixel more than
    CURSOR_CHANNEL_TOLERANCE off in a channel."""
    if not shown or not want:
        return {"same": False, "why": "no image" if not shown else "no theme cursor"}
    keys = ("width", "height", "xhot", "yhot")
    if any(shown.get(k) != want.get(k) for k in keys):
        return {"same": False, "why": "size or hot spot", "shown": [shown.get(k) for k in keys],
                "theme": [want.get(k) for k in keys]}
    differing = 0
    for a, b in zip(shown["argb"], want["argb"]):
        if a != b and any(abs(((a >> s) & 255) - ((b >> s) & 255)) > CURSOR_CHANNEL_TOLERANCE for s in (0, 8, 16, 24)):
            differing += 1
    return {"same": differing == 0, "differing_pixels": differing, "pixels": len(want["argb"])}


def set_root_cursor(server: "XServer", theme: str = CURSOR_THEME, size: str = CURSOR_SIZE,
                    name: str = ROOT_CURSOR) -> dict:
    """The root window's cursor set to *theme*'s *name* at *size*, before any
    client shows a window: xsetroot names it as the theme gives it
    (XCURSOR_THEME and XCURSOR_SIZE), else loads the theme's file itself.
    XFixes's image of the cursor then shown, the pointer on the bare root,
    must be the theme's."""
    want = theme_cursor(theme, name, size)
    env = {**os.environ, **server.env(), "XCURSOR_THEME": theme, "XCURSOR_SIZE": str(size)}
    out: dict = {"theme": theme, "size": int(size), "name": name, "theme_cursor": cursor_brief(want), "tried": []}
    commands = [["xsetroot", "-display", server.name, "-cursor_name", name]]
    if want:
        commands.append(["xsetroot", "-display", server.name, "-xcf", want["file"], str(size)])
    for cmd in commands:
        try:
            done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=20)
            ran = {"rc": done.returncode, "err": done.stderr.strip()[-400:]}
        except (OSError, subprocess.TimeoutExpired) as exc:
            ran = {"error": repr(exc)}
        shown = server.cursor_image()
        match = same_cursor(shown, want)
        out["tried"].append({"cmd": cmd, **ran, "shown": cursor_brief(shown), "matches_theme": match})
        if match["same"]:
            break
    out["matches_theme"] = bool(out["tried"]) and out["tried"][-1]["matches_theme"]["same"]
    return out


class Placer:
    """What a window manager does on the recorder's display, and nothing
    more. It holds SubstructureRedirect on the root, so every other client's
    map and configure of a top-level window comes to it as a request, and:

    - maps a dialog (a window transient for another, or typed a dialog)
      fit inside the screen, DIALOG_MARGIN clear on each side, no smaller than
      its least size, and centred over the window it is for (else the
      screen), and keeps it so when it asks to move or resize later;
    - gives the keyboard to each window it maps that takes it, as a window
      manager gives a new window focus, and gives it back to a dialog's window
      when the dialog goes;
    - passes every other request through as it was asked, field by field:
      Chrome's kiosk window keeps its place and size, and the probes' own
      places of windows (``XServer.place``) go through it.

    Override-redirect windows (menus, tooltips, a drag's image) never come to
    it. It reparents and draws nothing. Its log keeps each map and configure
    it handled and what it did."""

    def __init__(self, server: "XServer"):
        self.server = server
        self.size = server.size
        self.log: list[dict] = []
        self.errors: list[str] = []
        self.faults: list[str] = []
        self.counts: dict[str, int] = {}
        self.dialogs: dict[int, dict] = {}
        self.d = None
        self.atoms: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> dict:
        d = xdisplay.Display(self.server.name)
        d.set_error_handler(self._x_error)
        root = d.screen().root
        catch = xerror.CatchError(xerror.BadAccess)
        root.change_attributes(event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask, onerror=catch)
        d.sync()
        if catch.get_error():
            d.close()
            return {"redirect": False, "error": "BadAccess: another client already redirects the root's windows"}
        self.d = d
        for name in ("_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DIALOG"):
            self.atoms[name] = d.intern_atom(name)
        self._thread = threading.Thread(target=self._run, name="placer", daemon=True)
        self._thread.start()
        return {"redirect": True, "margin": list(DIALOG_MARGIN), "dialog_box": self.dialog_box()}

    def dialog_box(self) -> list[int]:
        """The most of the screen a dialog may take: its largest width and height."""
        width, height = self.size
        return [width - 2 * round(width * DIALOG_MARGIN[0]), height - 2 * round(height * DIALOG_MARGIN[1])]

    # --- the loop ---------------------------------------------------------------

    def _run(self) -> None:
        d = self.d
        try:
            fd = d.fileno()
            while not self._stop.is_set():
                try:
                    while d.pending_events():
                        self._handle(d.next_event())
                except xerror.ConnectionClosedError as exc:
                    self.faults.append(repr(exc)[:300])
                    return
                except Exception as exc:  # one event's fault must not stop the windows' requests
                    self.faults.append(repr(exc)[:300])
                try:
                    select.select([fd], [], [], 0.05)
                except (OSError, ValueError) as exc:
                    self.faults.append(repr(exc)[:300])
                    return
        finally:
            # A loop that ends before stop() lets go of the root's redirect by
            # closing its connection, so every window maps and moves as it
            # asks rather than waiting on a placer that is gone.
            if not self._stop.is_set():
                self.faults.append("the loop ended before stop(): its connection closed, the redirect let go")
                self._release()

    def _release(self) -> None:
        d, self.d = self.d, None
        if d is not None:
            try:
                d.close()
            except Exception:
                pass

    def _x_error(self, err, request) -> None:
        if len(self.errors) < 50:
            self.errors.append(repr(err)[:200])

    def _note(self, entry: dict) -> None:
        kind = next(iter(entry))
        self.counts[kind] = self.counts.get(kind, 0) + 1
        if len(self.log) < PLACER_LOG_MAX:
            self.log.append(entry)

    def _handle(self, ev) -> None:
        if ev.type == X.MapRequest:
            self._map(ev.window)
        elif ev.type == X.ConfigureRequest:
            self._configure(ev)
        elif ev.type == X.CirculateRequest:
            ev.window.configure(stack_mode=X.Above if ev.place == X.PlaceOnTop else X.Below)
            self.d.flush()
            self._note({"circulate": ev.window.id, "t": time.monotonic(), "place": ev.place})
        elif ev.type in (X.UnmapNotify, X.DestroyNotify):
            self._gone(ev.window, "unmap" if ev.type == X.UnmapNotify else "destroy")

    # --- reading a window --------------------------------------------------------

    def _read(self, win) -> dict:
        geo = win.get_geometry()
        info: dict = {"geometry": [geo.x, geo.y, geo.width, geo.height]}
        transient = win.get_wm_transient_for()
        info["transient_for"] = transient.id if transient is not None and transient.id else None
        types = win.get_full_property(self.atoms["_NET_WM_WINDOW_TYPE"], X.AnyPropertyType)
        info["dialog_type"] = bool(types) and self.atoms["_NET_WM_WINDOW_TYPE_DIALOG"] in list(types.value)
        hints = win.get_wm_normal_hints()
        flags = hints.flags if hints is not None else 0
        info["min"] = [hints.min_width, hints.min_height] if flags & Xutil.PMinSize else None
        info["max"] = [hints.max_width, hints.max_height] if flags & Xutil.PMaxSize else None
        wm_hints = win.get_wm_hints()
        info["takes_focus"] = not (wm_hints is not None and wm_hints.flags & Xutil.InputHint and not wm_hints.input)
        try:
            info["name"] = win.get_wm_name()
            wm_class = win.get_wm_class()
            info["class"] = list(wm_class) if wm_class else None
        except Exception:
            pass
        return info

    @staticmethod
    def _is_dialog(info: dict) -> bool:
        return bool(info.get("transient_for") or info.get("dialog_type"))

    def _rect_of(self, window_id: int | None) -> list[int] | None:
        if not window_id:
            return None
        try:
            win = self.d.create_resource_object("window", window_id)
            if win.get_attributes().map_state != X.IsViewable:
                return None
            geo = win.get_geometry()
            return [geo.x, geo.y, geo.width, geo.height]
        except Exception:
            return None

    def _fit(self, info: dict, asked: list[int]) -> dict:
        """Where a dialog that asks to be *asked* (width, height) goes: no
        larger than dialog_box, no smaller than its least size, centred over
        its window (else the screen), inside the screen."""
        width, height = self.size
        most_w, most_h = self.dialog_box()
        w, h = min(max(asked[0], 1), most_w), min(max(asked[1], 1), most_h)
        if info.get("max") and info["max"][0] > 0 and info["max"][1] > 0:
            w, h = min(w, info["max"][0]), min(h, info["max"][1])
        if info.get("min"):
            w, h = max(w, info["min"][0]), max(h, info["min"][1])
        over = [w > most_w, h > most_h]
        parent = self._rect_of(info.get("transient_for"))
        frame = parent or [0, 0, width, height]
        x = frame[0] + (frame[2] - w) // 2
        y = frame[1] + (frame[3] - h) // 2
        x, y = min(max(x, 0), max(width - w, 0)), min(max(y, 0), max(height - h, 0))
        return {"rect": [x, y, w, h], "asked": list(asked), "over_the_box": over,
                "centred_over": parent if parent else "the screen"}

    # --- requests ----------------------------------------------------------------

    def _map(self, win) -> None:
        entry: dict = {"map": win.id, "t": time.monotonic()}
        try:
            info = self._read(win)
            entry.update(info)
            if self._is_dialog(info):
                # The size it asked for before it mapped, when it asked through us.
                asked = (self.dialogs.get(win.id) or {}).get("asked") or info["geometry"][2:]
                fit = self._fit(info, asked)
                x, y, w, h = fit["rect"]
                win.configure(x=x, y=y, width=w, height=h, border_width=0)
                self.dialogs[win.id] = {"info": info, "asked": asked, "rect": fit["rect"]}
                entry["placed"] = fit
        except Exception as exc:
            info = {}
            entry["fault"] = repr(exc)[:300]
        # Mapped whatever went wrong above: a window left unmapped would wait forever.
        win.map()
        if info.get("takes_focus", True):
            win.set_input_focus(X.RevertToParent, X.CurrentTime)
            entry["focused"] = True
        self.d.flush()
        self._note(entry)

    def _configure(self, ev) -> None:
        win, mask = ev.window, ev.value_mask
        entry: dict = {"configure": win.id, "t": time.monotonic(), "mask": mask}
        dialog = self.dialogs.get(win.id)
        if dialog is None:
            try:
                info = self._read(win)
                if self._is_dialog(info):
                    dialog = {"info": info, "asked": info["geometry"][2:], "rect": None}
                    self.dialogs[win.id] = dialog
            except Exception as exc:
                entry["fault"] = repr(exc)[:300]
        keys: dict = {}
        if dialog is not None:
            asked = [ev.width if mask & X.CWWidth else dialog["asked"][0],
                     ev.height if mask & X.CWHeight else dialog["asked"][1]]
            dialog["asked"] = asked
            fit = self._fit(dialog["info"], asked)
            dialog["rect"] = fit["rect"]
            keys.update(x=fit["rect"][0], y=fit["rect"][1], width=fit["rect"][2], height=fit["rect"][3],
                        border_width=0)
            entry["dialog"] = fit
        else:
            for flag, key in ((X.CWX, "x"), (X.CWY, "y"), (X.CWWidth, "width"), (X.CWHeight, "height"),
                              (X.CWBorderWidth, "border_width")):
                if mask & flag:
                    keys[key] = getattr(ev, key)
            entry["asked"] = dict(keys)
        if mask & X.CWSibling:
            keys["sibling"] = ev.sibling
        if mask & X.CWStackMode:
            keys["stack_mode"] = ev.stack_mode
        if keys:
            win.configure(**keys)
            self.d.flush()
        self._note(entry)

    def _gone(self, win, how: str) -> None:
        dialog = self.dialogs.pop(win.id, None)
        if dialog is None:
            return
        entry: dict = {"dialog_gone": win.id, "t": time.monotonic(), "how": how}
        parent = dialog["info"].get("transient_for")
        if parent and self._rect_of(parent):
            self.d.create_resource_object("window", parent).set_input_focus(X.RevertToParent, X.CurrentTime)
            self.d.flush()
            entry["focus_back_to"] = parent
        self._note(entry)

    # --- what it did ---------------------------------------------------------------

    def dialogs_placed(self) -> list[dict]:
        """Each dialog it mapped: its window, what it asked and where it went."""
        return [e for e in list(self.log) if "map" in e and e.get("placed")]

    def summary(self) -> dict:
        return {"counts": dict(self.counts), "errors": list(self.errors)[-12:], "faults": list(self.faults)[-12:],
                "alive": bool(self._thread and self._thread.is_alive()), "dialogs_placed": self.dialogs_placed()}

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        out = self.summary()
        self._release()
        return out


class XServer:
    """Xvfb on a free display, with Composite, which a compositing manager
    needs. Its screen is *size* pixels, 2560x1504 unless a scene asks for
    another."""

    def __init__(self, logs: Path, number: int | None = None, size: tuple[int, int] = (WIDTH, HEIGHT)):
        self.number = free_display() if number is None else number
        self.name = f":{self.number}"
        self.logs = logs
        self.size = (int(size[0]), int(size[1]))
        self.proc: subprocess.Popen | None = None
        self.display = None
        self.placer: Placer | None = None
        self._xfixes = False

    def start(self) -> dict:
        tried = []
        width, height = self.size
        # Its socket file alone first; with the abstract socket too when this
        # Xvfb refuses that, on a number no host X server holds either way.
        for local in (["-nolisten", "local"], []):
            cmd = ["Xvfb", self.name, "-screen", "0", f"{width}x{height}x24", "+extension", "Composite",
                   "-ac", "-nolisten", "tcp", *local, "-noreset"]
            log = open(self.logs / "xvfb.log", "a")
            self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)

            def connect():
                if self.proc.poll() is not None:
                    return "exited"
                try:
                    return xdisplay.Display(self.name)
                except Exception:
                    return None

            found = _wait(connect, 15)
            if found and found != "exited":
                self.display = found
                break
            tried.append({"cmd": cmd, "exit": self.proc.poll()})
            _stop(self.proc)
            self.proc = None
        if self.display is None:
            raise RuntimeError(f"Xvfb did not take connections within 15 s: {tried}; see xvfb.log")
        screen = self.display.screen()
        info = {
            "display": self.name,
            "cmd": cmd,
            "tried": tried,
            "abstract_socket": "@" + SOCKET.format(number=self.number) in abstract_sockets(),
            "size": [screen.width_in_pixels, screen.height_in_pixels],
            "depth": screen.root_depth,
            "extensions": sorted(self.display.list_extensions()),
        }
        # Before picom and any client: the root's cursor, then the placer.
        try:
            info["root_cursor"] = set_root_cursor(self)
        except Exception as exc:
            info["root_cursor"] = {"error": repr(exc)[:300], "matches_theme": False}
        self.placer = Placer(self)
        try:
            info["placer"] = self.placer.start()
        except Exception as exc:
            info["placer"] = {"redirect": False, "error": repr(exc)[:300]}
        return info

    def env(self) -> dict:
        return {"DISPLAY": self.name}

    def cursor_image(self) -> dict | None:
        """The cursor the screen shows now, as XFixes gives it, which is the
        image ffmpeg draws into a recording: where the pointer is, the
        image's size, hot spot and serial, and its premultiplied ARGB pixels."""
        if not self._xfixes:
            self.display.xfixes_query_version()
            self._xfixes = True
        reply = self.display.xfixes_get_cursor_image(self.display.screen().root)
        return {"x": reply.x, "y": reply.y, "width": reply.width, "height": reply.height, "xhot": reply.xhot,
                "yhot": reply.yhot, "serial": reply.cursor_serial, "argb": list(reply.cursor_image)}

    def placements(self) -> dict | None:
        """What the placer did so far."""
        return self.placer.summary() if self.placer is not None else None

    def compositor_owner(self) -> int:
        """The window that owns _NET_WM_CM_S0, which a compositing manager holds; 0 when none."""
        atom = self.display.intern_atom("_NET_WM_CM_S0")
        owner = self.display.get_selection_owner(atom)
        return 0 if owner in (X.NONE, None) else int(getattr(owner, "id", owner))

    def windows(self) -> list[dict]:
        """The mapped top-level windows, which must be the page's alone (and a
        drag's image while it drags)."""
        out = []
        root = self.display.screen().root
        for win in root.query_tree().children:
            try:
                attrs = win.get_attributes()
                if attrs.map_state != X.IsViewable:
                    continue
                geo = win.get_geometry()
                name = None
                try:
                    name = win.get_wm_name()
                except Exception:
                    pass
                wm_class = None
                try:
                    wm_class = win.get_wm_class()
                except Exception:
                    pass
                out.append({
                    "id": win.id, "x": geo.x, "y": geo.y, "width": geo.width, "height": geo.height,
                    "override_redirect": bool(attrs.override_redirect), "name": name,
                    "class": list(wm_class) if wm_class else None,
                })
            except Exception as exc:
                out.append({"id": getattr(win, "id", None), "error": repr(exc)})
        return out

    def place_fullscreen(self, window_id: int) -> None:
        """What a window manager would do for a full-screen window: Chrome's
        kiosk window put at 0,0 at the screen's size, when nothing else did."""
        win = self.display.create_resource_object("window", window_id)
        win.configure(x=0, y=0, width=self.size[0], height=self.size[1], border_width=0)
        self.display.sync()

    def place(self, window_id: int, x: int, y: int, width: int, height: int) -> None:
        """What a window manager would do for a window it shows: *window_id*
        at x, y, width by height screen pixels, above every other window."""
        win = self.display.create_resource_object("window", window_id)
        win.configure(x=x, y=y, width=width, height=height, border_width=0, stack_mode=X.Above)
        self.display.sync()

    def lower(self, window_id: int) -> None:
        """What a window manager does when another window is raised over
        *window_id*: it goes below every other window, where Chrome's, over
        the whole screen, hides it. It stays mapped where it is."""
        win = self.display.create_resource_object("window", window_id)
        win.configure(stack_mode=X.Below)
        self.display.sync()

    def toplevel(self, window_id: int) -> int:
        """The top-level window, a child of the root, that holds *window_id*."""
        root = self.display.screen().root.id
        current = window_id
        for _ in range(64):
            parent = self.display.create_resource_object("window", current).query_tree().parent
            parent = getattr(parent, "id", parent)
            if not parent or parent == root:
                return current
            current = parent
        return current

    def children(self, window_id: int) -> list[dict]:
        """The windows inside *window_id*, one level down, mapped or not."""
        out = []
        for win in self.display.create_resource_object("window", window_id).query_tree().children:
            try:
                attrs = win.get_attributes()
                geo = win.get_geometry()
                out.append({"id": win.id, "x": geo.x, "y": geo.y, "width": geo.width, "height": geo.height,
                            "viewable": attrs.map_state == X.IsViewable, "input_only": attrs.win_class == X.InputOnly})
            except Exception as exc:
                out.append({"id": getattr(win, "id", None), "error": repr(exc)})
        return out

    def input_focus(self) -> dict:
        """Which window has the keyboard: the X focus, the top-level window it
        is in, and where focus goes when that window goes."""
        reply = self.display.get_input_focus()
        focus = reply.focus
        if isinstance(focus, int):
            return {"focus": {X.NONE: "None", X.PointerRoot: "PointerRoot"}.get(focus, focus),
                    "toplevel": None, "revert_to": reply.revert_to}
        return {"focus": focus.id, "toplevel": self.toplevel(focus.id), "revert_to": reply.revert_to}

    def set_focus(self, window_id: int) -> None:
        """What a click-to-focus window manager does on a click: the keyboard
        to *window_id*."""
        win = self.display.create_resource_object("window", window_id)
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.display.sync()

    def stop(self) -> dict | None:
        placed = None
        if self.placer is not None:
            try:
                placed = self.placer.stop()
            except Exception as exc:
                placed = {"error": repr(exc)[:300]}
        if self.display is not None:
            try:
                self.display.close()
            except Exception:
                pass
            self.display = None
        _stop(self.proc)
        return placed


class Compositor:
    """picom, plain compositing: no shadows, no fades. It reads no config
    file (a distribution's turns shadows and fades on). Chrome on X11 draws
    its drag image only under a compositing manager."""

    COMMAND = ["picom", "--config", "/dev/null", "--backend", "xrender"]

    def __init__(self, server: XServer, logs: Path):
        self.server = server
        self.logs = logs
        self.name = "picom"
        self.proc: subprocess.Popen | None = None

    def start(self) -> dict:
        cmd = self.COMMAND
        log = open(self.logs / f"{self.name}.log", "a")
        env = {**os.environ, **self.server.env()}
        self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
        owner = _wait(lambda: self.proc.poll() is None and self.server.compositor_owner(), 8)
        if owner:
            return {"name": self.name, "cmd": cmd, "owner": owner}
        code = self.proc.poll()
        _stop(self.proc)
        self.proc = None
        raise RuntimeError(f"{self.name} did not take _NET_WM_CM_S0 (exit {code}); see {self.name}.log")

    def stop(self) -> dict:
        code = _stop(self.proc)
        gone = _wait(lambda: not self.server.compositor_owner(), 5)
        return {"exit": code, "owner_gone": bool(gone)}


class Recorder:
    """ffmpeg's x11grab of the whole screen, the X cursor drawn in, 30 frames a
    second, to a lossless RGB file. Its timestamps stay the grab clock's
    (-copyts), so frames line up with the pointer log."""

    def __init__(self, server: XServer, path: Path, logs: Path):
        self.server = server
        self.path = path
        self.log_path = logs / f"ffmpeg-{path.stem}.log"
        self.proc: subprocess.Popen | None = None
        self.started = None

    def start(self) -> dict:
        width, height = getattr(self.server, "size", (WIDTH, HEIGHT))
        grab = ["ffmpeg", "-hide_banner", "-y",
                "-f", "x11grab", "-draw_mouse", "1", "-framerate", "30",
                "-video_size", f"{width}x{height}", "-i", f"{self.server.name}.0+0,0", "-copyts"]
        encode = ["-c:v", "libx264rgb", "-crf", "0", "-preset", "ultrafast", str(self.path)]
        # Each grabbed frame kept at its own time, to the millisecond, none
        # added or dropped to make 30 a second, so a stall shows as a gap;
        # ffmpeg's defaults when this ffmpeg refuses that.
        tried = []
        for timing in (["-fps_mode", "passthrough", "-enc_time_base", "1:1000"], []):
            cmd = grab + timing + encode
            self.started = {"monotonic": time.monotonic(), "wall": time.time()}
            log = open(self.log_path, "w")
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            # It is recording once it reports its first frames.
            ok = _wait(lambda: self.proc.poll() is not None or "frame=" in self.log_path.read_text(errors="replace"), 15)
            if self.proc.poll() is None:
                return {"cmd": cmd, "started": self.started, "reporting": bool(ok), "tried": tried}
            tried.append({"cmd": cmd, "exit": self.proc.returncode,
                          "log": self.log_path.read_text(errors="replace")[-1500:]})
        raise RuntimeError(f"ffmpeg x11grab exited at once: {tried}")

    def stop(self) -> dict:
        # SIGINT lets ffmpeg finish the file.
        code = _stop(self.proc, sig=signal.SIGINT, timeout=60)
        size = self.path.stat().st_size if self.path.exists() else 0
        return {"exit": code, "bytes": size, "stopped": {"monotonic": time.monotonic(), "wall": time.time()}}


def grab_frame(server: XServer, path: Path, cursor: bool = True) -> dict:
    """One frame of the whole screen as the recording grabs it (x11grab, the
    X cursor drawn in, or left out when *cursor* is False), written
    losslessly as a PNG."""
    width, height = getattr(server, "size", (WIDTH, HEIGHT))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "x11grab", "-draw_mouse", "1" if cursor else "0",
           "-video_size", f"{width}x{height}", "-i", f"{server.name}.0+0,0",
           "-frames:v", "1", "-pix_fmt", "rgb24", str(path)]
    t0 = time.monotonic()
    done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    if done.returncode != 0 or not path.exists():
        raise RuntimeError(f"ffmpeg x11grab of one frame failed ({done.returncode}): {done.stderr[-800:]}")
    return {"grabbed": [t0, time.monotonic()]}


class Pointer:
    """The X pointer, moved, pressed and released through XTest, as a person's
    would be. Every move is logged as [monotonic s, x px, y px] after the X
    server has it."""

    def __init__(self, server: XServer):
        self.d = server.display
        self.log: list[list[float]] = []
        self.buttons: list[list] = []

    def move(self, x: float, y: float) -> None:
        xi, yi = int(round(x)), int(round(y))
        xtest.fake_input(self.d, X.MotionNotify, x=xi, y=yi)
        self.d.sync()
        self.log.append([time.monotonic(), xi, yi])

    def press(self, button: int = 1) -> float:
        xtest.fake_input(self.d, X.ButtonPress, button)
        self.d.sync()
        t = time.monotonic()
        self.buttons.append([t, "press", button])
        return t

    def release(self, button: int = 1) -> float:
        xtest.fake_input(self.d, X.ButtonRelease, button)
        self.d.sync()
        t = time.monotonic()
        self.buttons.append([t, "release", button])
        return t

    def position(self) -> tuple[int, int]:
        q = self.d.screen().root.query_pointer()
        return q.root_x, q.root_y

    def glide(self, path, seconds: float, rate: float = 120.0) -> tuple[float, float]:
        """Move along path(u), u from 0 to 1, over *seconds*, about *rate*
        moves a second, paced by the clock. Returns the start and end times."""
        t0 = time.monotonic()
        k = 0
        while True:
            u = min((time.monotonic() - t0) / seconds, 1.0)
            x, y = path(u)
            self.move(x, y)
            if u >= 1.0:
                break
            k += 1
            delay = t0 + k / rate - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        return t0, time.monotonic()


class Keyboard:
    """Keys pressed and released through XTest, as a person types them, with
    Shift held for a character on a key's second level. Every key is logged
    as [monotonic s, character] after the X server has it."""

    NAMES = {" ": "space", ",": "comma", ".": "period", "-": "minus", "_": "underscore", ":": "colon",
             ";": "semicolon", "(": "parenleft", ")": "parenright", "[": "bracketleft", "]": "bracketright",
             "{": "braceleft", "}": "braceright", "<": "less", ">": "greater", "'": "apostrophe",
             '"': "quotedbl", "/": "slash", "\\": "backslash", "=": "equal", "+": "plus", "!": "exclam",
             "?": "question", "#": "numbersign", "*": "asterisk", "&": "ampersand", "%": "percent",
             "$": "dollar", "@": "at", "^": "asciicircum", "|": "bar", "~": "asciitilde", "`": "grave",
             "\n": "Return", "\t": "Tab"}

    def __init__(self, server: XServer):
        from Xlib import XK
        self.XK = XK
        self.d = server.display
        self.shift = self.d.keysym_to_keycode(XK.string_to_keysym("Shift_L"))
        self.log: list[list] = []

    def code_for(self, name: str) -> int:
        """The key of the X keysym *name* (Control_L, BackSpace, a, ...)."""
        keysym = self.XK.string_to_keysym(name)
        code = self.d.keysym_to_keycode(keysym) if keysym else 0
        if not code:
            raise ValueError(f"no key {name!r} in this keymap")
        return code

    def chord(self, *names: str) -> float:
        """Press the keys of the X keysyms *names* in order and release them
        the other way round, as a person presses Ctrl+A; one name is a single
        key. Logged as the names joined by +. Returns when the X server has
        them."""
        codes = [self.code_for(name) for name in names]
        for code in codes:
            xtest.fake_input(self.d, X.KeyPress, code)
            self.d.sync()
            time.sleep(0.04)
        for code in reversed(codes):
            xtest.fake_input(self.d, X.KeyRelease, code)
            self.d.sync()
            time.sleep(0.02)
        t = time.monotonic()
        self.log.append([t, "+".join(names)])
        return t

    def down(self, *names: str) -> float:
        """Press the keys of the X keysyms *names* in order and hold them, as
        a hand holds Shift through a drag, until up(). Logged as the names
        joined by + and " down". Returns when the X server has them."""
        codes = [self.code_for(name) for name in names]
        for code in codes:
            xtest.fake_input(self.d, X.KeyPress, code)
            self.d.sync()
        t = time.monotonic()
        self.log.append([t, "+".join(names) + " down"])
        return t

    def up(self, *names: str) -> float:
        """Release the keys of the X keysyms *names*, the other way round from
        down(). Logged as the names joined by + and " up"."""
        codes = [self.code_for(name) for name in names]
        for code in reversed(codes):
            xtest.fake_input(self.d, X.KeyRelease, code)
            self.d.sync()
        t = time.monotonic()
        self.log.append([t, "+".join(names) + " up"])
        return t

    def key_for(self, ch: str) -> tuple[int, bool]:
        keysym = self.XK.string_to_keysym(self.NAMES.get(ch, ch))
        code = self.d.keysym_to_keycode(keysym) if keysym else 0
        if not code:
            raise ValueError(f"no key types {ch!r} in this keymap")
        shifted = self.d.keycode_to_keysym(code, 0) != keysym and self.d.keycode_to_keysym(code, 1) == keysym
        return code, shifted

    def type(self, text: str, rate: float = 12.0) -> tuple[float, float]:
        """Type *text* at about *rate* characters a second. Returns the start and end times."""
        keys = [self.key_for(ch) for ch in text]
        t0 = time.monotonic()
        for k, (ch, (code, shifted)) in enumerate(zip(text, keys)):
            if shifted:
                xtest.fake_input(self.d, X.KeyPress, self.shift)
            xtest.fake_input(self.d, X.KeyPress, code)
            xtest.fake_input(self.d, X.KeyRelease, code)
            if shifted:
                xtest.fake_input(self.d, X.KeyRelease, self.shift)
            self.d.sync()
            self.log.append([time.monotonic(), ch])
            delay = t0 + (k + 1) / rate - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        return t0, time.monotonic()


class WindowWatch:
    """A second connection to the display, read on a thread of its own every
    *step* seconds until stopped: each override-redirect window mapped then
    (a drag's image, a tooltip, a menu) as [monotonic s, id, x, y, width,
    height] in *log*, the pointer as [monotonic s, x, y] in *pointer*, and
    the cursor the screen shows, as XFixes gives it (the image ffmpeg draws),
    as [monotonic s, x, y, serial] in *cursor*, each serial's image once in
    *cursor_images*. Each override-redirect window no larger than 512x512 is
    read (XGetImage, with its alpha when it has one) as it is seen the 3rd,
    10th and 30th time, into *window_images* by id."""

    #: The sightings of a window at which its pixels are read.
    READ_AT = (3, 10, 30)

    def __init__(self, server: XServer, step: float = 0.01):
        self.name = server.name
        self.step = step
        self.log: list[list] = []
        self.pointer: list[list] = []
        self.cursor: list[list] = []
        self.cursor_images: dict[int, dict] = {}
        self.window_images: dict[int, list[dict]] = {}
        self.error: str | None = None
        self.cursor_error: str | None = None
        self._seen: dict[int, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._watch, name="window-watch", daemon=True)
        self._thread.start()

    def _cursor(self, d, root, t: float) -> bool:
        try:
            img = d.xfixes_get_cursor_image(root)
        except Exception as exc:
            self.cursor_error = repr(exc)[:300]
            return False
        self.cursor.append([t, img.x, img.y, img.cursor_serial])
        if img.cursor_serial not in self.cursor_images:
            self.cursor_images[img.cursor_serial] = {
                "width": img.width, "height": img.height, "xhot": img.xhot, "yhot": img.yhot,
                "argb": list(img.cursor_image), "first_seen": t}
        return True

    def _read_window(self, win, geo, t: float) -> None:
        seen = self._seen.get(win.id, 0) + 1
        self._seen[win.id] = seen
        if seen not in self.READ_AT or geo.width * geo.height > 512 * 512:
            return
        try:
            img = win.get_image(0, 0, geo.width, geo.height, X.ZPixmap, 0xFFFFFFFF)
        except Exception:
            return
        self.window_images.setdefault(win.id, []).append(
            {"t": t, "seen": seen, "depth": img.depth, "width": geo.width, "height": geo.height, "data": img.data})

    def _watch(self) -> None:
        try:
            d = xdisplay.Display(self.name)
        except Exception as exc:
            self.error = repr(exc)
            return
        try:
            root = d.screen().root
            try:
                d.xfixes_query_version()
                xfixes = True
            except Exception as exc:
                self.cursor_error = repr(exc)[:300]
                xfixes = False
            while not self._stop.is_set():
                t = time.monotonic()
                try:
                    children = root.query_tree().children
                    pointer = root.query_pointer()
                except Exception as exc:
                    self.error = repr(exc)
                    break
                self.pointer.append([t, pointer.root_x, pointer.root_y])
                if xfixes:
                    xfixes = self._cursor(d, root, t)
                for win in children:
                    try:
                        attrs = win.get_attributes()
                        if attrs.map_state != X.IsViewable or not attrs.override_redirect:
                            continue
                        geo = win.get_geometry()
                    except Exception:
                        # A window that went between two requests.
                        continue
                    self.log.append([t, win.id, geo.x, geo.y, geo.width, geo.height])
                    self._read_window(win, geo, t)
                self._stop.wait(self.step)
        finally:
            d.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

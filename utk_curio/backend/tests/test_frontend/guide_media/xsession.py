"""The X display the guide's clips are recorded on.

Xvfb at 2560x1504 with Composite, picom compositing it, an x11grab recording
of the whole screen with the X cursor drawn in, a pointer that moves, presses
and releases through XTest, as a person's would, with every position logged,
and a keyboard that types through XTest.

The recorder's container shares the runner's network, so it shares the
host's abstract unix sockets too: the display is a number no X server on the
host holds, and Xvfb listens on its socket file alone (``-nolisten local``),
which only this container sees.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from Xlib import X, display as xdisplay
from Xlib.ext import xtest

WIDTH, HEIGHT = 2560, 1504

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
        return {
            "display": self.name,
            "cmd": cmd,
            "tried": tried,
            "abstract_socket": "@" + SOCKET.format(number=self.number) in abstract_sockets(),
            "size": [screen.width_in_pixels, screen.height_in_pixels],
            "depth": screen.root_depth,
            "extensions": sorted(self.display.list_extensions()),
        }

    def env(self) -> dict:
        return {"DISPLAY": self.name}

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

    def stop(self) -> None:
        if self.display is not None:
            try:
                self.display.close()
            except Exception:
                pass
            self.display = None
        _stop(self.proc)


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


def grab_frame(server: XServer, path: Path) -> dict:
    """One frame of the whole screen as the recording grabs it (x11grab, the
    X cursor drawn in), written losslessly as a PNG."""
    width, height = getattr(server, "size", (WIDTH, HEIGHT))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "x11grab", "-draw_mouse", "1",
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
    height] in *log*, and the pointer as [monotonic s, x, y] in *pointer*."""

    def __init__(self, server: XServer, step: float = 0.01):
        self.name = server.name
        self.step = step
        self.log: list[list] = []
        self.pointer: list[list] = []
        self.error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._watch, name="window-watch", daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        try:
            d = xdisplay.Display(self.name)
        except Exception as exc:
            self.error = repr(exc)
            return
        try:
            root = d.screen().root
            while not self._stop.is_set():
                t = time.monotonic()
                try:
                    children = root.query_tree().children
                    pointer = root.query_pointer()
                except Exception as exc:
                    self.error = repr(exc)
                    break
                self.pointer.append([t, pointer.root_x, pointer.root_y])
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
                self._stop.wait(self.step)
        finally:
            d.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

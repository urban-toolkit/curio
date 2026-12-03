"""A real X display for the guide 2x check (diag/guide-2x only).

Xvfb at 2560x1504, an optional compositing manager, an x11grab recording of
the whole screen with the X cursor drawn in, a pointer that moves, presses
and releases through XTest, as a person's would, with every position logged,
and a keyboard that types through XTest.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

from Xlib import X, display as xdisplay
from Xlib.ext import xtest

WIDTH, HEIGHT = 2560, 1504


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
    """Xvfb on DISPLAY, with Composite, which a compositing manager needs."""

    def __init__(self, logs: Path, number: int = 99):
        self.name = f":{number}"
        self.logs = logs
        self.proc: subprocess.Popen | None = None
        self.display = None

    def start(self) -> dict:
        log = open(self.logs / "xvfb.log", "w")
        self.proc = subprocess.Popen(
            ["Xvfb", self.name, "-screen", "0", f"{WIDTH}x{HEIGHT}x24", "+extension", "Composite",
             "-ac", "-nolisten", "tcp", "-noreset"],
            stdout=log, stderr=subprocess.STDOUT)

        def connect():
            if self.proc.poll() is not None:
                raise RuntimeError(f"Xvfb exited with {self.proc.returncode}; see xvfb.log")
            try:
                return xdisplay.Display(self.name)
            except Exception:
                return None

        self.display = _wait(connect, 15)
        if not self.display:
            raise RuntimeError("Xvfb did not take connections within 15 s")
        screen = self.display.screen()
        return {
            "display": self.name,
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
        win.configure(x=0, y=0, width=WIDTH, height=HEIGHT, border_width=0)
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
    """One compositing manager, plain compositing: no shadows, no fades.
    picom reads no config file (Ubuntu's turns shadows and fades on)."""

    COMMANDS = {
        "xcompmgr": ["xcompmgr", "-n"],
        "picom": ["picom", "--config", "/dev/null", "--backend", "xrender"],
    }

    def __init__(self, server: XServer, logs: Path, name: str):
        self.server = server
        self.logs = logs
        self.name = name
        self.proc: subprocess.Popen | None = None

    def start(self) -> dict:
        cmd = self.COMMANDS[self.name]
        log = open(self.logs / f"{self.name}.log", "w")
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
        grab = ["ffmpeg", "-hide_banner", "-y",
                "-f", "x11grab", "-draw_mouse", "1", "-framerate", "30",
                "-video_size", f"{WIDTH}x{HEIGHT}", "-i", f"{self.server.name}.0+0,0", "-copyts"]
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
             "'": "apostrophe", '"': "quotedbl", "/": "slash", "=": "equal", "+": "plus", "!": "exclam",
             "?": "question", "\n": "Return", "\t": "Tab"}

    def __init__(self, server: XServer):
        from Xlib import XK
        self.XK = XK
        self.d = server.display
        self.shift = self.d.keysym_to_keycode(XK.string_to_keysym("Shift_L"))
        self.log: list[list] = []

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

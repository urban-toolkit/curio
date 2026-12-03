"""Headed Chrome in kiosk mode on the recorder's X display.

Playwright launches it and only reads the page and takes screenshots, off
camera. Chrome gets the GPU flags test-gpu's headless Chrome gets
(``tests/_support/chrome_flags.py``) without ``--headless=new``, kiosk at
1280x752 CSS pixels and device scale 2, so its window fills the 2560x1504
screen, and the X cursor theme the recording shows: Breeze at 48 pixels,
named in GTK's settings.ini in a config folder of its own, the one way gate
2's cursor sheet found Chrome takes a theme by.

What Chrome draws with GTK, its file dialog, is drawn at 2x too (GDK_SCALE),
as on a 2x desktop, in the dialogs' header-bar layout (Cancel and Open at its
top), and opens at 860x600 of its own pixels in the folder Chrome works in
(GTK's file-chooser settings, read from a keyfile in Chrome's config folder,
GSETTINGS_BACKEND=keyfile). Chrome's home is /home/curio, with the folders
a person's has (HOME_FOLDERS, named in user-dirs.dirs), and it starts in it
(a launcher that changes to HOME first), so the dialog's places read Home,
Desktop, Documents and Downloads and its path the home's.
"""

from __future__ import annotations

import glob
import importlib.metadata
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..._support import chrome_flags

CSS_W, CSS_H, SCALE = 1280, 752, 2
PX_W, PX_H = CSS_W * SCALE, CSS_H * SCALE
#: The Vulkan manifest the recorder's image writes (its Dockerfile).
EGL_ICD = "/etc/guide-media/nvidia_egl_icd.json"
#: The X cursor theme and size every recording shows.
CURSOR_THEME = "breeze_cursors"
CURSOR_SIZE = "48"
CHROME_CANDIDATES = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                     "/usr/bin/chromium-browser", "/usr/bin/chromium")
#: The home of every recorder Chrome and file window, and the folders in it.
HOME = Path("/home/curio")
HOME_FOLDERS = ("Desktop", "Documents", "Downloads")
#: The XDG folders user-dirs.dirs names, by its keys.
USER_DIRS = {"XDG_DESKTOP_DIR": "Desktop", "XDG_DOCUMENTS_DIR": "Documents", "XDG_DOWNLOAD_DIR": "Downloads"}
#: GTK's file dialog as it opens (the schema org.gtk.Settings.FileChooser):
#: 860x600 of its own pixels, 1720x1200 on the screen at GDK_SCALE 2, in the
#: folder Chrome works in, its path as buttons, no hidden files.
FILE_CHOOSER_SCHEMA = "org.gtk.Settings.FileChooser"
FILE_CHOOSER = {"window-size": "(860, 600)", "startup-mode": "'cwd'", "location-mode": "'path-bar'",
                "show-hidden": "false"}
#: GTK's settings besides the cursor's: dialogs in the header-bar layout.
GTK_EXTRA = {"gtk-dialogs-use-header": "true"}


def run(cmd: list[str], timeout: float = 60, env: dict | None = None) -> dict:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        return {"rc": None, "error": "not found"}
    except subprocess.TimeoutExpired:
        return {"rc": None, "error": f"timed out after {timeout:.0f} s"}
    return {"rc": done.returncode, "out": done.stdout.strip()[-4000:], "err": done.stderr.strip()[-2000:]}


def version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def packages_folder() -> str | None:
    """The folder Playwright is imported from: the stack image's
    site-packages, bound into the recorder's virtual environment."""
    try:
        import playwright
    except ImportError:
        return None
    return str(Path(playwright.__file__).resolve().parent.parent)


def container_info() -> dict:
    info = {
        "uid": os.getuid(),
        "chrome": run(["google-chrome", "--version"]).get("out"),
        "ffmpeg": (run(["ffmpeg", "-version"]).get("out") or "").splitlines()[:1],
        "picom": run(["picom", "--version"]).get("out"),
        "xvfb": (run(["dpkg-query", "-W", "-f", "${Version}", "xvfb"]).get("out") or None),
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "packages_from": packages_folder(),
        "playwright": version("playwright"),
        "pytest": version("pytest"),
        "python_xlib": version("python-xlib"),
        "numpy": version("numpy"),
        "pillow": version("pillow"),
        "nvidia_smi_L": run(["nvidia-smi", "-L"]),
        "nproc": run(["nproc"]).get("out"),
    }
    try:
        info["os"] = Path("/etc/os-release").read_text().splitlines()[:2]
        info["loadavg"] = Path("/proc/loadavg").read_text().strip()
    except OSError:
        pass
    return info


def choose_vulkan() -> dict:
    """NVIDIA's Vulkan driver through its EGL library when the container has
    it, as on the arcade runners; vulkaninfo says what Vulkan then sees."""
    egl = sorted(glob.glob("/usr/lib/x86_64-linux-gnu/libEGL_nvidia.so*") + glob.glob("/usr/lib64/libEGL_nvidia.so*"))
    out = {
        "libEGL_nvidia": egl,
        "icd_files": sorted(glob.glob("/etc/vulkan/icd.d/*") + glob.glob("/usr/share/vulkan/icd.d/*")),
        "VK_ICD_FILENAMES_before": os.environ.get("VK_ICD_FILENAMES"),
    }
    if egl and not os.environ.get("VK_ICD_FILENAMES"):
        os.environ["VK_ICD_FILENAMES"] = EGL_ICD
        os.environ["VK_DRIVER_FILES"] = EGL_ICD
    out["VK_ICD_FILENAMES"] = os.environ.get("VK_ICD_FILENAMES")
    vk = run(["vulkaninfo", "--summary"], timeout=60)
    out["vulkaninfo_rc"] = vk.get("rc")
    out["vulkaninfo"] = [line.strip() for line in (vk.get("out") or "").splitlines()
                         if any(key in line for key in ("deviceName", "deviceType", "driverName", "apiVersion"))][:12]
    if vk.get("rc") != 0:
        out["vulkaninfo_err"] = (vk.get("err") or vk.get("error") or "")[-1200:]
    return out


def gtk_settings(config: Path, theme: str = CURSOR_THEME, size: str = CURSOR_SIZE, extra: dict | None = None) -> str:
    """GTK's settings.ini naming the cursor *theme* and *size*, and *extra*'s
    settings, for GTK 3 and 4, in the config folder *config* (a program's
    XDG_CONFIG_HOME). Returns the text written."""
    text = f"[Settings]\ngtk-cursor-theme-name={theme}\ngtk-cursor-theme-size={size}\n"
    text += "".join(f"{key}={value}\n" for key, value in (extra or {}).items())
    for version in ("gtk-3.0", "gtk-4.0"):
        path = config / version / "settings.ini"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return text


def make_home(home: Path = HOME) -> dict:
    """*home* with HOME_FOLDERS in it. Returns what it holds that a file
    dialog shows (no hidden entries)."""
    for name in HOME_FOLDERS:
        (home / name).mkdir(parents=True, exist_ok=True)
    return {"home": str(home), "shows": sorted(p.name for p in home.iterdir() if not p.name.startswith("."))}


def clear_folder(folder: Path) -> list[str]:
    """Everything in *folder* removed, so a probe's file is the only one a
    window there shows. Returns the names removed."""
    removed = []
    for entry in sorted(folder.iterdir()) if folder.is_dir() else []:
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        removed.append(entry.name)
    return removed


def user_dirs(config: Path) -> str:
    """user-dirs.dirs in the config folder *config*: the home's Desktop,
    Documents and Downloads, which GLib's special folders, and so a GTK
    dialog's places, read. Returns the text written."""
    text = "".join(f'{key}="$HOME/{name}"\n' for key, name in USER_DIRS.items())
    config.mkdir(parents=True, exist_ok=True)
    (config / "user-dirs.dirs").write_text(text)
    return text


def file_chooser_keyfile(config: Path) -> str:
    """GSettings' keyfile in the config folder *config* holding FILE_CHOOSER,
    for GSETTINGS_BACKEND=keyfile. Returns the text written."""
    group = "/org/gtk/settings/file-chooser/".strip("/")
    text = f"[{group}]\n" + "".join(f"{key}={value}\n" for key, value in FILE_CHOOSER.items())
    path = config / "glib-2.0" / "settings" / "keyfile"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return text


def file_chooser_read(env: dict) -> dict:
    """FILE_CHOOSER's keys as GSettings reads them in *env*, Chrome's."""
    out = {}
    for key in FILE_CHOOSER:
        got = run(["gsettings", "get", FILE_CHOOSER_SCHEMA, key], timeout=20, env=env)
        out[key] = got.get("out") if got.get("rc") == 0 else {k: got.get(k) for k in ("rc", "err", "error")}
    return out


def launcher_in_home(folder: Path, chrome: str) -> Path:
    """A launcher in *folder* that starts *chrome* in its HOME: GTK's file
    dialog opens in the folder Chrome works in, and adds that folder to its
    places when it is not HOME. Playwright starts Chrome in its own driver's
    folder, which nothing here can change. exec keeps Chrome's process and
    the descriptors Playwright talks to it on."""
    path = folder / "chrome-in-home.sh"
    path.write_text(f'#!/bin/sh\ncd "$HOME" || exit 1\nexec {shlex.quote(chrome)} "$@"\n')
    path.chmod(0o755)
    return path


def browser_process(profile: Path) -> dict | None:
    """Chrome's browser process for *profile*: its pid, the folder it works
    in, and the GTK and GDK libraries it loaded."""
    want = str(profile.resolve())
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            args = [a.decode(errors="replace") for a in (proc / "cmdline").read_bytes().split(b"\0") if a]
        except OSError:
            continue
        dirs = [a.split("=", 1)[1] for a in args if a.startswith("--user-data-dir=")]
        if not dirs or any(a.startswith("--type=") for a in args):
            continue
        if str(Path(dirs[0]).resolve()) != want:
            continue
        out: dict = {"pid": int(proc.name)}
        try:
            out["cwd"] = os.readlink(proc / "cwd")
        except OSError as exc:
            out["cwd"] = repr(exc)
        try:
            maps = (proc / "maps").read_text(errors="replace").splitlines()
            out["gtk"] = sorted({line.split()[-1] for line in maps if "/libgtk" in line or "/libgdk-" in line})
        except OSError as exc:
            out["gtk"] = repr(exc)
        return out
    return None


def find_chrome() -> str:
    """The system Chrome, as conftest.py's _find_system_chrome finds it on Linux."""
    for path in CHROME_CANDIDATES:
        if os.path.isfile(path):
            return path
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("no Chrome in the container")


def kiosk_args(size: tuple[int, int] = (CSS_W, CSS_H)) -> list[str]:
    """Chrome's flags: kiosk at *size* CSS pixels and device scale 2."""
    gpu_args = [a for a in chrome_flags.HARDWARE if a != "--headless=new"]
    return [*gpu_args, "--kiosk", "--no-first-run", "--no-default-browser-check",
            f"--force-device-scale-factor={SCALE}", "--hide-scrollbars",
            "--window-position=0,0", f"--window-size={size[0]},{size[1]}"]


def launch(pw, xs, profile: Path, env: dict | None = None, size: tuple[int, int] = (CSS_W, CSS_H)):
    """Chrome in kiosk mode on *xs*, *size* CSS pixels, with the recording's
    cursor: GTK's settings.ini naming CURSOR_THEME at CURSOR_SIZE (and
    GTK_EXTRA) in a config folder beside the profile, its XDG_CONFIG_HOME,
    and XCURSOR_THEME and XCURSOR_SIZE to match; GTK at 2x (GDK_SCALE), no
    accessibility bus, HOME with its folders (user-dirs.dirs) and GTK's file
    dialog settings (FILE_CHOOSER) read from that folder; then *env* over
    them, where None leaves a variable out (the cursor sheet names its own
    theme and home each trial so). Chrome starts in its HOME. Returns the
    context and how it was launched: its browser process's working folder
    and GTK among it."""
    chrome = find_chrome()
    args = kiosk_args(size)
    config = profile.parent / f"{profile.name}-config"
    settings = gtk_settings(config, extra=GTK_EXTRA)
    merged = {**os.environ, **xs.env(), "HOME": str(HOME), "XDG_CONFIG_HOME": str(config),
              "XCURSOR_THEME": CURSOR_THEME, "XCURSOR_SIZE": CURSOR_SIZE, "GDK_SCALE": str(SCALE),
              "NO_AT_BRIDGE": "1", "GSETTINGS_BACKEND": "keyfile", **(env or {})}
    merged = {key: value for key, value in merged.items() if value is not None}
    ours = merged.get("XDG_CONFIG_HOME") == str(config)
    info = {"executable": chrome, "args": args, "ignore_default_args": ["--enable-automation"],
            "XCURSOR_THEME": merged.get("XCURSOR_THEME"), "XCURSOR_SIZE": merged.get("XCURSOR_SIZE"),
            "XDG_CONFIG_HOME": merged.get("XDG_CONFIG_HOME"), "gtk_settings": settings if ours else None,
            "HOME": merged.get("HOME"), "GDK_SCALE": merged.get("GDK_SCALE"),
            "GSETTINGS_BACKEND": merged.get("GSETTINGS_BACKEND"), "DISPLAY": xs.name, "env": env}
    if merged.get("HOME"):
        info["home"] = make_home(Path(merged["HOME"]))
    if ours:
        info["user_dirs"] = user_dirs(config)
        info["file_chooser"] = file_chooser_keyfile(config)
        info["file_chooser_read"] = file_chooser_read(merged)
    launcher = launcher_in_home(profile.parent, chrome)
    info["launcher"] = str(launcher)
    context = pw.chromium.launch_persistent_context(
        str(profile), executable_path=str(launcher), headless=False, args=args,
        ignore_default_args=["--enable-automation"], no_viewport=True, env=merged, timeout=90000)
    try:
        info["browser"] = browser_process(profile)
    except Exception as exc:
        info["browser"] = {"error": repr(exc)[:300]}
    return context, info


def chrome_window(windows: list[dict]) -> dict | None:
    chrome = [w for w in windows if "chrome" in json.dumps(w.get("class") or w.get("name") or "").lower()]
    pool = chrome or [w for w in windows if "width" in w]
    return max(pool, key=lambda w: w.get("width", 0) * w.get("height", 0)) if pool else None


def fill_screen(xs) -> dict:
    """The kiosk window at 0,0 at the screen's size, which a window manager
    would see to and nothing else here does. Returns the windows before and
    after."""
    windows = xs.windows()
    out: dict = {"x_windows": windows}
    win = chrome_window(windows)
    width, height = getattr(xs, "size", (PX_W, PX_H))
    if win and (win["x"], win["y"], win["width"], win["height"]) != (0, 0, width, height):
        xs.place_fullscreen(win["id"])
        time.sleep(1.0)
        out["placed"] = {"was": win, "now": chrome_window(xs.windows())}
    return out


def gpu_kind(gpu: dict | None, webgl: dict | None = None) -> dict:
    """hardware, software, none or unknown, for WebGPU's adapter and WebGL's
    renderer, from what the page read of them."""
    gpu, webgl = gpu or {}, webgl or {}
    said = json.dumps(gpu.get("info") or {}).lower()
    if not gpu.get("adapter"):
        webgpu = "none"
    elif gpu.get("fallback") or any(k in said for k in ("swiftshader", "llvmpipe", "lavapipe")):
        webgpu = "software"
    elif "nvidia" in said:
        webgpu = "hardware"
    else:
        webgpu = "unknown"
    renderer = f"{webgl.get('unmaskedRenderer') or ''} {webgl.get('renderer') or ''}".lower()
    if not renderer.strip():
        gl = "none"
    elif any(k in renderer for k in ("swiftshader", "llvmpipe", "lavapipe", "software")):
        gl = "software"
    elif "nvidia" in renderer:
        gl = "hardware"
    else:
        gl = "unknown"
    return {"webgpu": webgpu, "webgl": gl}


#: ``async () => ({adapter, info, fallback})``: the adapter the page gets, as
#: page.js reads it, for gpu_kind.
ADAPTER_JS = """async () => {
    const out = {adapter: false};
    if (!navigator.gpu) return {...out, error: 'no navigator.gpu'};
    const adapter = await navigator.gpu.requestAdapter({powerPreference: 'high-performance'});
    if (!adapter) return {...out, error: 'requestAdapter resolved null'};
    out.adapter = true;
    let info = adapter.info || null;
    if (!info && adapter.requestAdapterInfo) {
        try { info = await adapter.requestAdapterInfo(); } catch (err) { out.infoError = String(err); }
    }
    if (info) {
        out.info = {vendor: info.vendor, architecture: info.architecture,
                    device: info.device, description: info.description};
        if ('isFallbackAdapter' in info) out.fallback = info.isFallbackAdapter;
    }
    if (out.fallback === undefined && 'isFallbackAdapter' in adapter) out.fallback = adapter.isFallbackAdapter;
    return out;
}"""

"""Headed Chrome in kiosk mode on the recorder's X display.

Playwright launches it and only reads the page and takes screenshots, off
camera. Chrome gets the GPU flags test-gpu's headless Chrome gets
(``tests/_support/chrome_flags.py``) without ``--headless=new``, kiosk at
1280x752 CSS pixels and device scale 2, so its window fills the 2560x1504
screen, and the X cursor theme the recording shows: Breeze at 48 pixels,
named in GTK's settings.ini in a config folder of its own, the one way gate
2's cursor sheet found Chrome takes a theme by.
"""

from __future__ import annotations

import glob
import importlib.metadata
import json
import os
import platform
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


def run(cmd: list[str], timeout: float = 60) -> dict:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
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


def gtk_settings(config: Path, theme: str = CURSOR_THEME, size: str = CURSOR_SIZE) -> str:
    """GTK's settings.ini naming the cursor *theme* and *size*, for GTK 3 and
    4, in the config folder *config* (a program's XDG_CONFIG_HOME). Returns
    the text written."""
    text = f"[Settings]\ngtk-cursor-theme-name={theme}\ngtk-cursor-theme-size={size}\n"
    for version in ("gtk-3.0", "gtk-4.0"):
        path = config / version / "settings.ini"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return text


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
    cursor: GTK's settings.ini naming CURSOR_THEME at CURSOR_SIZE in a config
    folder beside the profile, its XDG_CONFIG_HOME, and XCURSOR_THEME and
    XCURSOR_SIZE to match; then *env* over them, where None leaves a variable
    out (the cursor sheet names its own theme each trial so). Returns the
    context and how it was launched."""
    chrome = find_chrome()
    args = kiosk_args(size)
    config = profile.parent / f"{profile.name}-config"
    settings = gtk_settings(config)
    merged = {**os.environ, **xs.env(), "XDG_CONFIG_HOME": str(config), "XCURSOR_THEME": CURSOR_THEME,
              "XCURSOR_SIZE": CURSOR_SIZE, **(env or {})}
    merged = {key: value for key, value in merged.items() if value is not None}
    info = {"executable": chrome, "args": args, "ignore_default_args": ["--enable-automation"],
            "XCURSOR_THEME": merged.get("XCURSOR_THEME"), "XCURSOR_SIZE": merged.get("XCURSOR_SIZE"),
            "XDG_CONFIG_HOME": merged.get("XDG_CONFIG_HOME"),
            "gtk_settings": settings if merged.get("XDG_CONFIG_HOME") == str(config) else None,
            "DISPLAY": xs.name, "env": env}
    context = pw.chromium.launch_persistent_context(
        str(profile), executable_path=chrome, headless=False, args=args,
        ignore_default_args=["--enable-automation"], no_viewport=True, env=merged, timeout=90000)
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

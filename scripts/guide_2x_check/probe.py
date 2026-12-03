#!/usr/bin/env python3
"""The guide 2x check's first look at a runner (diag/guide-2x only).

Reads what the host offers and changes nothing on it: the OS, which X and video
tools are installed, whether sudo needs a password, the GPUs, any display,
Docker's runtimes and whether `docker run --gpus all` works, and the host's
Chrome. Writes probe.json, and with --github-env tells the next steps whether
the check's container can have the GPU (GUIDE_2X_GPUS=1 or 0).

Standard library only: it runs with the runner's own python3.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

#: The base of the check's own image (Dockerfile beside this file), so the GPU
#: test pulls what the build needs anyway.
BASE_IMAGE = "ubuntu:24.04"

#: What the container lists of the graphics side the toolkit hands it.
GPU_LISTING = (
    "nvidia-smi -L; "
    "echo '# vulkan icd files'; ls -l /etc/vulkan/icd.d /usr/share/vulkan/icd.d 2>&1; "
    "echo '# nvidia graphics libraries'; "
    "ls /usr/lib/x86_64-linux-gnu 2>/dev/null | grep -E 'lib(EGL|GLX|GLESv2)_nvidia|libnvidia-(glcore|glsi|eglcore|tls|gpucomp)' "
    "|| echo 'none'"
)


def run(cmd: list[str], timeout: float = 60) -> dict:
    started = time.monotonic()
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return {"cmd": cmd, "rc": None, "error": "not found"}
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "rc": None, "error": f"timed out after {timeout:.0f} s"}
    return {
        "cmd": cmd,
        "rc": done.returncode,
        "seconds": round(time.monotonic() - started, 1),
        "out": done.stdout.strip()[-6000:],
        "err": done.stderr.strip()[-3000:],
    }


def os_release() -> dict:
    out = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep:
                out[key] = value.strip().strip('"')
    except OSError as exc:
        out["error"] = str(exc)
    return out


def host_chrome() -> dict:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return {"name": name, "path": path, **run([path, "--version"])}
    return {"error": "no Chrome or Chromium on PATH"}


def load() -> dict:
    out = {"uptime": run(["uptime"]).get("out"), "nproc": run(["nproc"]).get("out"), "cpu_count": os.cpu_count()}
    try:
        out["loadavg"] = Path("/proc/loadavg").read_text().strip()
    except OSError as exc:
        out["loadavg"] = f"unread: {exc}"
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="where probe.json goes")
    parser.add_argument("--github-env", action="store_true",
                        help="append GUIDE_2X_GPUS to the file GITHUB_ENV names")
    args = parser.parse_args()

    docker = shutil.which("docker")
    probe = {
        "runner": os.environ.get("RUNNER_NAME"),
        "machine": os.environ.get("MACHINE"),
        "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "os_release": os_release(),
        "kernel": platform.release(),
        "which": {name: shutil.which(name) for name in
                  ("Xvfb", "Xorg", "xdotool", "xcompmgr", "picom", "ffmpeg", "docker")},
        "sudo_n_true": run(["sudo", "-n", "true"], timeout=15),
        "nvidia_smi_L": run(["nvidia-smi", "-L"]),
        "display": {name: os.environ.get(name) for name in
                    ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "VK_ICD_FILENAMES", "VK_DRIVER_FILES")},
        "host_chrome": host_chrome(),
        "load": load(),
    }
    sudo = probe["sudo_n_true"]
    probe["sudo_without_password"] = sudo.get("rc") == 0

    if docker:
        info = run([docker, "info", "--format", "{{json .}}"])
        summary = {}
        try:
            parsed = json.loads(info.get("out") or "{}")
            summary = {key: parsed.get(key) for key in
                       ("ServerVersion", "Runtimes", "DefaultRuntime", "CDISpecDirs", "Driver",
                        "NCPU", "MemTotal", "OperatingSystem")}
            if isinstance(summary.get("Runtimes"), dict):
                summary["Runtimes"] = sorted(summary["Runtimes"])
        except ValueError:
            summary = {"unparsed": info}
        gpus = run([docker, "run", "--rm", "--gpus", "all", "-e", "NVIDIA_DRIVER_CAPABILITIES=all",
                    BASE_IMAGE, "sh", "-c", GPU_LISTING], timeout=600)
        probe["docker"] = {"info": summary, "gpus_all": gpus,
                           "gpus_all_works": gpus.get("rc") == 0 and "GPU" in (gpus.get("out") or "")}
    else:
        probe["docker"] = {"error": "no docker on PATH", "gpus_all_works": False}

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(probe, indent=2, sort_keys=True) + "\n")

    gpus_ok = bool(probe["docker"].get("gpus_all_works"))
    print(f"runner {probe['runner']}: {probe['os_release'].get('PRETTY_NAME', '?')}, kernel {probe['kernel']}")
    print("tools: " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in probe["which"].items()))
    print(f"sudo without a password: {probe['sudo_without_password']}")
    print(f"nvidia-smi -L: {(probe['nvidia_smi_L'].get('out') or probe['nvidia_smi_L'].get('error') or '').strip()}")
    print(f"display: {probe['display']}")
    print(f"host Chrome: {probe['host_chrome'].get('out') or probe['host_chrome'].get('error')}")
    print(f"docker run --gpus all works: {gpus_ok}")
    if not gpus_ok and docker:
        gpus = probe["docker"]["gpus_all"]
        print(f"  docker said: {(gpus.get('err') or gpus.get('error') or '')[-800:]}")
    if args.github_env and os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a") as env:
            env.write(f"GUIDE_2X_GPUS={1 if gpus_ok else 0}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

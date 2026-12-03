"""Probe: what dev.urbantk.org shows the recorder's Chrome, and its projects
page as a guest when it offers that.

Off camera, kiosk Chrome opens dev.urbantk.org: the answer's status, where
it ends, its title, the start of its text and whether Curio's app drew in
#root. Where the page offers Continue as Guest (on it, else on its sign-in
page, /auth/signin), the real pointer glides to the button on camera and
clicks it, and the projects page must come, its Projects link drawn; where
it does not, the pointer glides onto what loaded.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from .probing import Probe, box_center, common_lines, common_numbers, execute

NAME = "dev"
DEV = "https://dev.urbantk.org"
GUEST = re.compile(r"continue as guest", re.I)
#: How long the page, its app, the guest's button and the projects page may take, in seconds.
LOAD_S, APP_S, BUTTON_S, PROJECTS_S = 60.0, 30.0, 15.0, 60.0

#: ``() => {...}``: what the page shows.
PAGE_JS = r"""() => {
    const root = document.getElementById('root');
    return {
        url: location.href,
        title: document.title,
        app_drawn: !!(root && root.children.length),
        text: (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').trim().slice(0, 600),
    };
}"""
APP_DRAWN_JS = "() => { const root = document.getElementById('root'); return !!(root && root.children.length); }"

RESULT: dict = {}


def run(out: Path, work: Path) -> dict:
    probe = Probe(NAME, out, work, RESULT)
    return execute(probe, _scene)


def _open(probe: Probe, page, url: str, key: str) -> None:
    """*url* off camera, and what it answered and drew, under *key*."""
    R = probe.result
    t0 = time.monotonic()
    try:
        response = page.goto(url, wait_until="load", timeout=LOAD_S * 1000)
        R[key] = {"status": response.status if response else None, "load_s": round(time.monotonic() - t0, 1)}
    except Exception as exc:
        probe.error(f"open {url}", exc)
        R[key] = {"status": None, "error": repr(exc)[:600]}
        return
    try:
        page.wait_for_function(APP_DRAWN_JS, timeout=APP_S * 1000)
    except Exception as exc:
        R[key]["app_wait"] = repr(exc)[:300]
    page.wait_for_timeout(1500)
    R[key].update(page.evaluate(PAGE_JS))


def _shown(locator, seconds: float) -> bool:
    try:
        locator.first.wait_for(state="visible", timeout=seconds * 1000)
        return True
    except Exception:
        return False


def _scene(probe: Probe, pw) -> None:
    R = probe.result
    page = probe.launch(pw)
    _open(probe, page, DEV, "dev")
    probe.fill_screen()
    guest = page.get_by_role("button", name=GUEST)
    offered = _shown(guest, BUTTON_S)
    if not offered and "/auth/signin" not in page.url and (R["dev"].get("status") or 0):
        _open(probe, page, f"{DEV}/auth/signin", "signin")
        offered = _shown(guest, BUTTON_S)
    R["guest_offered"] = offered

    probe.record()
    if offered:
        probe.glide(probe.screen(box_center(guest.first.bounding_box())), 1.2, "to Continue as Guest")
        time.sleep(0.4)
        R["click"] = probe.click()
        reached = {"url": None, "projects_link": False}
        try:
            page.wait_for_url(re.compile(r"/projects"), timeout=PROJECTS_S * 1000)
            reached["url"] = page.url
            page.get_by_role("link", name="Projects", exact=True).wait_for(timeout=PROJECTS_S * 1000)
            reached["projects_link"] = True
        except Exception as exc:
            reached["error"] = repr(exc)[:600]
        reached["after_click_s"] = round(time.monotonic() - R["click"][1], 1)
        reached["page"] = page.evaluate(PAGE_JS)
        R["guest"] = reached
        time.sleep(1.5)
        probe.still("guest-projects" if reached["projects_link"] else "guest-after-click")
    else:
        probe.glide(probe.screen((640.0, 376.0)), 1.2, "onto the page")
        time.sleep(1.0)
        probe.still("dev-page")
    time.sleep(0.5)
    probe.stop_recording()


def lines(result: dict) -> dict[str, bool]:
    """The probe's pass lines."""
    dev = result.get("dev") or {}
    guest = result.get("guest") or {}
    return {
        **common_lines(result),
        "dev_loads": dev.get("status") is not None and dev["status"] < 400 and bool(dev.get("app_drawn")),
        "guest_reaches_projects_if_offered": not result.get("guest_offered") or (
            "/projects" in (guest.get("url") or "") and bool(guest.get("projects_link"))),
    }


def numbers(result: dict) -> dict:
    """What summary.json keeps of the probe."""
    return {
        **common_numbers(result),
        "dev": result.get("dev"),
        "signin": result.get("signin"),
        "guest_offered": result.get("guest_offered"),
        "guest": result.get("guest"),
    }

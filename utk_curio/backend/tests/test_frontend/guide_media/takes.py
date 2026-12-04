"""A scene, recorded in two takes.

Per scene: an X display at the scene's size under picom. Per take: a fresh
Chrome on a fresh profile, started at the scene's size; a fresh account and
the scene's setup, off camera (seeded, signed in, the page opened, what must
have run run); the page's pixels found on the screen with the real pointer
(driver.calibrate), the pointer brought to its start and the page let
settle, off camera; then the camera: ffmpeg's x11grab started (a scene with
no video takes stills only), the first frame held 1 s, the scene's steps
through the driver, the last frame held 2 s.

Take 1 records the scene from its code, or plays the checkout's
tour_actions/<scene>.json when that file exists; take 2 plays what take 1
did. Their step times must agree within 0.1 s outside cuts. A take's
lossless recording stays in the work folder: its scores are read from it
(take_scores.py), its crf 14 clip is written beside them, and it is deleted.

In the scene's folder: actions.json (take 1's actions), scores.json, and for
each take take-<n>/raw.mp4, take-<n>/take.json (every step's name and times,
the cuts, and the scene's planned clip windows as measured), take-<n>/stills/
(2x PNGs and their boxes) and take-<n>/logs/; failed-<scene>.png
(failed-<scene>-take-2.png for take 2) when a take fails.

A dry scene (run_dry_scene, guide_media ``dry scenes <names>``) is one take
from the scene's code that goes on past a failed step and collects every
problem it meets (problems.py): no second take, no agreement, no action file
played or written. Its folder holds take-1/ as above, scores.json,
problems.json and problems/ (the problems' pictures).
"""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

from . import driver as drv
from .registry import SCENES

#: The checkout's action files, one per scene.
ACTIONS_DIR = Path(__file__).resolve().parent.parent / "tour_actions"
SCALE = 2
CONSOLE_KEPT = 40


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str) + "\n")


def _error(info: dict, phase: str, exc: BaseException) -> None:
    info["errors"].append({"phase": phase, "error": repr(exc)[:2000], "traceback": traceback.format_exc()[-4000:]})


def quiet_page(page, tries: int = 12) -> dict:
    """Off camera, before the camera starts: no tooltip on screen, and two
    screenshots half a second apart the same."""
    from ..utils import tooltips_on_screen

    previous, tips = None, []
    for i in range(tries):
        tips = tooltips_on_screen(page)
        shot = page.screenshot(scale="css", caret="initial")
        if not tips and shot == previous:
            return {"quiet": True, "reads": i + 1}
        previous = shot
        time.sleep(0.5)
    return {"quiet": False, "reads": tries, "tooltips": [tip.get("text") for tip in tips]}


def x_windows(xs) -> list[dict]:
    keys = ("name", "class", "x", "y", "width", "height", "override_redirect")
    return [{key: w.get(key) for key in keys} for w in xs.windows()]


def windows(scene, d, at) -> list[dict]:
    """The scene's planned clips (Scene.windows: the guide's name, the
    seconds the plan gives it, and the steps it runs from and to, the first
    and the last frame hold when not named) as this take measured them:
    where each starts and ends, the cuts inside it, its seconds without them,
    and the boxes to blur in it, which a step's check returned (``blur``,
    CSS pixels), from the time the check held."""
    first = d.began
    last = d.last_hold[1] if d.last_hold else d.finished
    cuts = [rec["marks"]["wait"] for rec in d.records if rec.get("cut") and "wait" in rec["marks"]]
    out = []
    for clip, planned_s, *span in scene.windows:
        start_name, end_name = (list(span) + [None, None])[:2]
        start = first if start_name is None else next(
            (rec.get("start", rec.get("began")) for rec in d.records if rec.get("name") == start_name), None)
        end = last if end_name is None else next(
            (rec.get("end") for rec in d.records if rec.get("name") == end_name), None)
        known = start is not None and end is not None
        inside = [[a, b] for a, b in cuts if known and a >= start and b <= end]
        blur = []
        for rec in d.records:
            checked = rec.get("checked") if isinstance(rec.get("checked"), dict) else {}
            for box in checked.get("blur") or []:
                blur.append({"step": rec.get("name"), "from": at(rec.get("passed")), "css": box,
                             "screen_px": [round(d.origin[0] + box["x"] * d.scale), round(d.origin[1] + box["y"] * d.scale),
                                           round(box["w"] * d.scale), round(box["h"] * d.scale)]})
        out.append({"clip": clip, "planned_s": planned_s, "from": start_name or "the first frame hold",
                    "to": end_name or "the last frame hold", "start": at(start), "end": at(end),
                    "cuts": [[at(a), at(b)] for a, b in inside],
                    "seconds_without_cuts": round(end - start - sum(b - a for a, b in inside), 3) if known else None,
                    "blur": blur})
    return out


def take_json(scene, info: dict, d, first_frame: float | None) -> dict:
    """When each step's parts happened, in seconds from the recording's first
    frame (raw.mp4's clock), or from the first frame hold when no video ran."""
    video = scene.video and first_frame is not None
    origin = first_frame if video else d.began

    def at(t):
        return None if t is None or origin is None else round(t - origin, 3)

    steps = []
    for rec in d.records:
        steps.append({
            "index": rec["index"], "kind": rec["kind"], "name": rec.get("name"),
            "start": at(rec.get("start", rec.get("began"))), "acted": at(rec.get("acted")),
            "released": at(rec.get("released")), "passed": at(rec.get("passed")),
            "planned_passed": at(rec.get("planned_passed")), "end": at(rec.get("end")),
            "cut": bool(rec.get("cut")),
            "phases": {key: [at(a), at(b)] for key, (a, b) in rec["marks"].items()},
            "tooltip": rec.get("tooltip"), "checked": rec.get("checked"), "still": rec.get("still"),
            "error": rec.get("error"), "last_reads": rec.get("last_reads"), "scrolled": rec.get("scrolled"),
        })
    return {
        "scene": scene.name, "take": info["take"], "mode": info["mode"],
        "clock": ("seconds from the recording's first frame, raw.mp4's time" if video
                  else "seconds from the first frame hold's start (no video)"),
        "first_frame_hold": [at(d.began), at(None if d.began is None else d.began + drv.HOLD_FIRST)],
        "last_frame_hold": [at(t) for t in d.last_hold] if d.last_hold else None,
        "finished": at(d.finished),
        "cuts": [[at(rec["marks"]["wait"][0]), at(rec["marks"]["wait"][1])]
                 for rec in d.records if rec.get("cut") and "wait" in rec["marks"]],
        "windows": windows(scene, d, at),
        "steps": steps,
        # What two takes compare: each step's times from the start of its stretch.
        "stretches": drv.timeline(d.records, d.began),
    }


def run_take(cls, k: int, actions: dict | None, xs, pw, out: Path, work: Path, frontend: str, backend: str,
             deadline: float, problems=None) -> dict:
    """One take of scene *cls*; its files in *out*/take-<k>. Returns what it
    did. With *problems* (problems.Problems) it is a dry take: the scene's
    code records it, each step that fails is a problem and the next runs, and
    it keeps no action file."""
    from . import check, chrome, take_scores
    from . import frames as fr
    from .desktop import Desktop
    from .xsession import Keyboard, Pointer, Recorder, grab_frame

    scene = cls()
    take_out, take_work = out / f"take-{k}", work / f"take-{k}"
    logs = take_out / "logs"
    for folder in (take_out, take_work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    mode = "play" if actions else "record"
    info: dict = {"take": k, "mode": mode if problems is None else "dry", "errors": [], "console": []}
    started = time.monotonic()
    if deadline - started < cls.take_seconds:
        info["errors"].append({"phase": "time", "error": f"{deadline - started:.0f} s left of the run's time, and a "
                                                         f"{cls.name} take needs {cls.take_seconds:.0f} s"})
        if problems is not None:
            problems.not_run = info["errors"][-1]["error"]
        return info
    pointer, keyboard = Pointer(xs), Keyboard(xs)
    if problems is not None:
        problems.grab = lambda path: grab_frame(xs, path)
    pointer.move(xs.size[0] - 8, xs.size[1] - 8)
    # Chrome's file dialog and the file window, which a setup fills off
    # camera and the driver reaches with real input.
    desktop = Desktop(xs, take_work, logs)
    ctx = SimpleNamespace(frontend=frontend, backend=backend, username=f"guide{cls.name}{k}", token=None, notes={},
                          desktop=desktop)
    info["notes"] = ctx.notes
    mkv = take_work / "raw.mkv"
    recorder = context = page = d = None
    interrupted = None
    try:
        context, info["launch"] = chrome.launch(pw, xs, take_work / "profile", size=cls.css)
        # The address of this job's backend, as the harness's browser fixture
        # gives every context it opens.
        context.add_init_script(f"window.__CURIO_BACKEND_URL__ = {json.dumps(backend)};")
        page = context.pages[0] if context.pages else context.new_page()
        check.watch_console(page, info["console"])
        # A tab a link opens on camera (driver.Driver.follow) is watched too.
        context.on("page", lambda tab: check.watch_console(tab, info["console"]))
        info["window_placed"] = chrome.fill_screen(xs).get("placed")
        t0 = time.monotonic()
        scene.setup(page, ctx)
        info["setup_seconds"] = round(time.monotonic() - t0, 1)
        info["window_placed_after_setup"] = chrome.fill_screen(xs).get("placed")
        window = page.evaluate(drv.WINDOW_JS)
        info["window"] = window
        if (window["innerWidth"], window["innerHeight"], window["devicePixelRatio"]) != (cls.css[0], cls.css[1], SCALE):
            raise drv.TakeFailed(f"the page is {window['innerWidth']}x{window['innerHeight']} at "
                                 f"{window['devicePixelRatio']}x, not {cls.css[0]}x{cls.css[1]} at {SCALE}x")
        cal = drv.calibrate(page, pointer, xs.size, SCALE)
        info["calibration"] = cal
        d = drv.Driver(page, pointer, keyboard, scene=scene, mode=mode, origin=cal["origin"], scale=SCALE,
                       css_size=cls.css, video=cls.video, stills=take_out / "stills", work=take_work,
                       problems=problems, desktop=desktop)
        start = (actions or {}).get("start") or cls.start
        point = d.resolve(start)
        sx, sy = d.screen(point["x"], point["y"])
        pointer.glide(drv.eased_line(pointer.position(), (sx, sy)), 0.6)
        info["start"] = {"css": [point["x"], point["y"]], "spot": point.get("spot")}
        info["quiet"] = quiet_page(page)
        info["compositor_owner"] = xs.compositor_owner()
        if not info["compositor_owner"]:
            raise drv.TakeFailed("picom no longer holds the compositing selection")
        if cls.video:
            recorder = Recorder(xs, mkv, logs)
            info["recorder"] = recorder.start()

        def shoot(label):
            if cls.video:
                shot = d.shot(label, take_work / f"page-{label}.png")
                shot["x_windows"] = x_windows(xs)

        d.begin(drv.HOLD_FIRST)
        shoot("first")
        if problems is not None:
            problems.record(scene, d)
            problems.at_end(d)
        elif mode == "record":
            scene.record(d)
        else:
            d.play(actions["steps"])
        d.finish(drv.HOLD_LAST, during=shoot)
    except (Exception, KeyboardInterrupt) as exc:  # the job's time limit interrupts too
        _error(info, "take", exc)
        if isinstance(exc, KeyboardInterrupt):
            interrupted = exc
        # The page the take was on: a tab a follow moved the driver to, else
        # the first.
        shown = d.page if d is not None else page
        if problems is not None:
            problems.take_stopped(exc, shown, d)
        elif shown is not None:
            name = f"failed-{cls.name}.png" if k == 1 else f"failed-{cls.name}-take-{k}.png"
            try:
                shown.screenshot(path=str(out / name), scale="device", caret="initial")
                info["failed_screenshot"] = name
            except Exception as shot_exc:
                _error(info, "failed screenshot", shot_exc)
    finally:
        ended = time.monotonic()
        if recorder is not None:
            try:
                info["recorder_stop"] = recorder.stop()
            except Exception as exc:
                _error(info, "recorder stop", exc)
        if context is not None:
            try:
                context.close()
            except Exception as exc:
                _error(info, "close", exc)
        try:
            info["desktop"] = desktop.close()
        except Exception as exc:
            _error(info, "desktop close", exc)
        info["scene_notes"] = scene.notes
        info["console"] = info["console"][-CONSOLE_KEPT:]
        if d is not None and mode == "record" and problems is None:
            info["actions"] = drv.action_file(cls.name, cls.css, SCALE, (actions or {}).get("start") or cls.start,
                                              d.steps)
        first_frame = None
        times: list[float] = []
        if mkv.exists():
            try:
                times, _ = check.recording_times(mkv, info.get("recorder"), logs)
                first_frame = times[0] if times else None
            except Exception as exc:
                _error(info, "frame times", exc)
            try:
                if interrupted is None and d is not None and d.began is not None:
                    dry = {} if problems is None else {"detail": True, "excluded": problems.captures}
                    info["scores"] = take_scores.score_take(
                        mkv, info.get("recorder"), logs, size=xs.size, began=d.began,
                        finished=d.finished or ended, records=d.records, shots=d.shots, origin=d.origin,
                        pointer_log=pointer.log, file_drags=d.file_drags, **dry)
            except Exception as exc:
                _error(info, "scores", exc)
            try:
                if interrupted is None:
                    info["clip"] = fr.encode_recording(mkv, take_out / "raw.mp4")
            except Exception as exc:
                _error(info, "clip", exc)
            finally:
                mkv.unlink(missing_ok=True)
        if d is not None:
            timing = take_json(scene, info, d, first_frame)
            write_json(take_out / "take.json", timing)
            info["stretches"] = timing["stretches"]
            info["steps_done"] = len(d.records)
        if problems is not None and interrupted is None:
            try:
                problems.after_take(info, d, first_frame, times, take_out / "raw.mp4", cls.video)
            except Exception as exc:
                _error(info, "problems", exc)
        info["seconds"] = round(time.monotonic() - started, 1)
    if interrupted is not None:
        raise interrupted
    return info


def run_scene(name: str, out_root: Path, work_root: Path, frontend: str, backend: str, deadline: float,
              result: dict | None = None) -> dict:
    """Scene *name* in two takes; its files in *out_root*/<name>. Fills and
    returns *result*: what it did, scores and all, kept by a caller that the
    job's time limit interrupts."""
    from playwright.sync_api import sync_playwright

    from . import chrome
    from .xsession import Compositor, XServer

    cls = SCENES[name]
    out, work = out_root / name, work_root / name
    logs = out / "logs"
    for folder in (out, work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    result = {} if result is None else result
    result.update(scene=name, css=list(cls.css), video=cls.video, errors=[], takes=[])
    started = time.monotonic()
    interrupted = None
    actions = None
    try:
        checkout = ACTIONS_DIR / f"{name}.json"
        if checkout.exists():
            actions = drv.load_actions(checkout)
            result["take_1_from"] = f"tour_actions/{name}.json"
        else:
            result["take_1_from"] = "the scene's code"
        result["vulkan"] = chrome.choose_vulkan()
        xs = XServer(logs, size=(cls.css[0] * SCALE, cls.css[1] * SCALE))
        comp = None
        try:
            result["xserver"] = xs.start()
            comp = Compositor(xs, logs)
            result["compositor"] = comp.start()
            with sync_playwright() as pw:
                for k in (1, 2):
                    if k == 2 and (actions is None or result["takes"][0].get("errors")):
                        result["takes"].append({"take": 2, "mode": "play", "errors": [
                            {"phase": "take", "error": "not run: take 1 did not finish"}]})
                        break
                    take = run_take(cls, k, actions, xs, pw, out, work, frontend, backend, deadline)
                    result["takes"].append(take)
                    if k == 1 and actions is None and not take.get("errors"):
                        actions = take.get("actions")
        finally:
            if comp is not None:
                result["compositor_stop"] = comp.stop()
            xs.stop()
    except (Exception, KeyboardInterrupt) as exc:  # the job's time limit interrupts too
        _error(result, "scene", exc)
        if isinstance(exc, KeyboardInterrupt):
            interrupted = exc
    finally:
        done = actions or (result["takes"][0].get("actions") if result["takes"] else None)
        if done:
            write_json(out / "actions.json", done)
        takes = result["takes"]
        if len(takes) == 2 and takes[0].get("stretches") and takes[1].get("stretches"):
            result["agreement"] = drv.agreement(takes[0]["stretches"], takes[1]["stretches"])
        else:
            result["agreement"] = {"passes": False, "why": "two whole takes are needed to compare"}
        result["seconds"] = round(time.monotonic() - started, 1)
        result["failing"] = failing(result)
        write_json(out / "scores.json", {
            "scene": name, "passes": not result["failing"], "failing": result["failing"],
            "agreement": result["agreement"],
            "takes": {str(t["take"]): t.get("scores") for t in takes},
            "stills": {str(t["take"]): sorted(p.name for p in (out / f"take-{t['take']}" / "stills").glob("*.png"))
                       for t in takes},
        })
        for take in takes:
            take.pop("actions", None)
    if interrupted is not None:
        raise interrupted
    return result


def run_dry_scene(name: str, out_root: Path, work_root: Path, frontend: str, backend: str, deadline: float,
                  result: dict | None = None) -> dict:
    """Scene *name* in one dry take from its code (problems.py); its files in
    *out_root*/<name>, every problem it met in its problems.json. Fills and
    returns *result*, its problems in ``problems``, kept by a caller that the
    job's time limit interrupts."""
    from playwright.sync_api import sync_playwright

    from . import chrome
    from .problems import Problems
    from .xsession import Compositor, XServer

    cls = SCENES[name]
    out, work = out_root / name, work_root / name
    logs = out / "logs"
    for folder in (out, work, logs):
        folder.mkdir(parents=True, exist_ok=True)
    result = {} if result is None else result
    result.update(scene=name, mode="dry", css=list(cls.css), video=cls.video, errors=[], takes=[],
                  take_1_from="the scene's code")
    started = time.monotonic()
    problems = Problems(name, out_root, work=work, deadline=deadline)
    interrupted = None
    try:
        left = deadline - started
        if left < cls.take_seconds:
            problems.not_run = f"{left:.0f} s left of the run's time, and a {name} take needs {cls.take_seconds:.0f} s"
        else:
            result["vulkan"] = chrome.choose_vulkan()
            xs = XServer(logs, size=(cls.css[0] * SCALE, cls.css[1] * SCALE))
            comp = None
            try:
                result["xserver"] = xs.start()
                comp = Compositor(xs, logs)
                result["compositor"] = comp.start()
                with sync_playwright() as pw:
                    result["takes"].append(run_take(cls, 1, None, xs, pw, out, work, frontend, backend, deadline,
                                                    problems))
            finally:
                if comp is not None:
                    result["compositor_stop"] = comp.stop()
                xs.stop()
    except (Exception, KeyboardInterrupt) as exc:  # the job's time limit interrupts too
        _error(result, "scene", exc)
        problems.scene_stopped(exc)
        if isinstance(exc, KeyboardInterrupt):
            interrupted = exc
    finally:
        result["seconds"] = round(time.monotonic() - started, 1)
        takes = result["takes"]
        if takes:
            write_json(out / "scores.json", {
                "scene": name, "mode": "dry", "take_1": takes[0].get("scores"),
                "stills": sorted(p.name for p in (out / "take-1" / "stills").glob("*.png"))})
        result.update(problems=problems.items, ended=problems.ended, not_run=problems.not_run)
        write_json(out / "problems.json", problems.document(result))
    if interrupted is not None:
        raise interrupted
    return result


def failing(result: dict) -> list[str]:
    """The lines a scene fails, empty when it passes."""
    lines = []
    if result.get("errors"):
        lines.append("no errors")
    takes = result.get("takes") or []
    if len(takes) < 2:
        lines.append("two takes")
    for take in takes:
        k = take.get("take")
        if take.get("errors"):
            lines.append(f"take {k} ran to its end")
        scores = take.get("scores")
        if result.get("video") and not take.get("errors") and not scores:
            lines.append(f"take {k} scored")
        for line in (scores or {}).get("failing") or []:
            lines.append(f"take {k} {line}")
    if not (result.get("agreement") or {}).get("passes"):
        lines.append("the takes agree within 0.1 s")
    return lines


def numbers(result: dict) -> dict:
    """What summary.json keeps of a scene."""
    takes = []
    for take in result.get("takes") or []:
        scores = take.get("scores") or {}
        takes.append({
            "take": take.get("take"), "mode": take.get("mode"),
            "steps_done": take.get("steps_done"), "setup_seconds": take.get("setup_seconds"),
            "seconds": take.get("seconds"), "window": take.get("window"),
            "calibration": {key: (take.get("calibration") or {}).get(key) for key in ("scale", "origin")},
            "quiet_before_camera": (take.get("quiet") or {}).get("quiet"),
            "scores_failing": scores.get("failing"),
            "frame_size": (scores.get("frame_size") or {}).get("value"),
            "distinct_per_second_in_glides": (scores.get("glide_pace") or {}).get("distinct_per_second"),
            "largest_gap_ms": (scores.get("gaps") or {}).get("largest_ms"),
            "page_only": {label: (part or {}).get("share_differing")
                          for label, part in (scores.get("page_only") or {}).items() if isinstance(part, dict)},
            "drags": [{key: drag.get(key) for key in ("name", "frames_read", "misses", "least", "landed")}
                      for drag in scores.get("drags") or []],
            "clip": (take.get("clip") or {}).get("file"),
            "notes": take.get("notes"), "scene_notes": take.get("scene_notes"),
            "errors": [f"{e.get('phase')}: {e.get('error')}" for e in take.get("errors") or []],
        })
    return {
        "passes": result.get("failing") == [], "failing": result.get("failing"),
        "take_1_from": result.get("take_1_from"), "agreement": result.get("agreement"),
        "seconds": result.get("seconds"), "takes": takes,
        "errors": [f"{e.get('phase')}: {e.get('error')}" for e in result.get("errors") or []],
    }

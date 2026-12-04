"""The scores of one recorded take, read from its lossless file in one pass
before the file is deleted.

* frame size: the recording is the scene's screen, pixel for pixel;
* glide pace: at least 25 distinct frames a second while the pointer glides,
  every glide and drag glide of the take together;
* gaps: no gap over 200 ms between frames on camera, a cut's wait left out;
* drags: every frame from lift to drop shows what the drag carries under the
  cursor, and the drop landed (the step's check held). A pointer drag (a
  brush) carries the app's own selection, read as the columns from the press
  to just short of the cursor differing from the frame before the press;
  a drag and drop carries Chrome's drag image, read as the source's own
  picture under the cursor, at least DND_ALPHA_MIN opaque, with the ring
  around it read as scores.py reads it, both against the frame before its
  glide (the press has hidden the tooltip that named the source by then);
  a file carried from the file window carries GTK's drag image, read where
  its window was logged, against the screen grabbed before the press, as
  probe_file_window.DragImageCheck reads it (drag_image_shown);
* page only: at the first and the last hold, the frame equals Chrome's 2x
  screenshot away from the cursor, so nothing but the page is on screen.

A dry take (problems.py) asks for the detail too: every gap over GAP_MS_MAX
and each glide's pace, which its problems name by step; and it leaves the
windows of its captures out of the gaps, as cuts are.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from . import check
from . import frames as fr
from . import scores

DISTINCT_PER_SECOND_MIN = 25.0
GAP_MS_MAX = 200.0
PAGE_ONLY_SHARE_MAX = 0.001
#: A brush's selection: the share of the columns from the press to the
#: cursor that differ from the frame before the press, and how far either
#: side the rows are read (screen pixels). The cursor's own picture is left
#: out: CURSOR_REACH pixels at the pointer's end.
SELECTION_SHARE_MIN = 0.8
SELECTION_ROWS = 24
CURSOR_REACH = 36
#: Frames are read only once the pointer is this far from where it pressed.
DRAG_LEAD_PX = 80
#: A drag image counts as shown at this opacity or more over what it covers.
DND_ALPHA_MIN = 0.3


def frame_size(path: Path) -> list[int] | None:
    done = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True)
    parts = done.stdout.strip().split(",")
    try:
        return [int(parts[0]), int(parts[1])]
    except (ValueError, IndexError):
        return None


def last_before(times: list[float], t: float) -> int | None:
    found = None
    for i, ft in enumerate(times):
        if ft <= t:
            found = i
        else:
            break
    return found


def gaps(times: list[float], on: tuple[float, float], cuts: list, *, detail: bool = False) -> dict:
    """The largest gap between two frames on camera, leaving out a pair that
    spans a cut. With *detail*, every gap over GAP_MS_MAX too (``over``: the
    time of the frame before it, on the frames' clock, and its length)."""
    inside = [t for t in times if on[0] <= t <= on[1]]
    largest, at = 0.0, None
    over = []
    for a, b in zip(inside, inside[1:]):
        if any(a < c1 and b > c0 for c0, c1 in cuts):
            continue
        if b - a > largest:
            largest, at = b - a, a
        if detail and round((b - a) * 1000, 1) > GAP_MS_MAX:
            over.append({"t": a, "ms": round((b - a) * 1000, 1)})
    ms = round(largest * 1000, 1)
    out = {"frames": len(inside), "largest_ms": ms, "at_s": None if at is None else round(at - on[0], 3),
           "max_ms": GAP_MS_MAX, "passes": len(inside) > 1 and ms <= GAP_MS_MAX}
    if detail:
        out["over"] = over
    return out


def glide_pace(times: list[float], crcs: list[int], glides: list, *, detail: bool = False) -> dict:
    """Distinct frames a second over every glide of the take together. With
    *detail*, each glide's own pace too (``each``, by the time it began)."""
    rows = []
    for t0, t1 in glides:
        if t1 - t0 >= 0.1:
            rows.append({**fr.pace(times, crcs, t0, t1), "t0": t0})
    seconds = sum(r["seconds"] for r in rows)
    distinct = sum(r["distinct_frames"] for r in rows)
    per_second = round(distinct / seconds, 2) if seconds else None
    slowest = min(rows, key=lambda r: r["distinct_per_second"]) if rows else None
    out = {"glides": len(rows), "seconds": round(seconds, 2), "distinct_frames": distinct,
           "distinct_per_second": per_second, "min": DISTINCT_PER_SECOND_MIN,
           "slowest_glide": None if slowest is None else {k: slowest[k] for k in (
               "seconds", "frames", "distinct_per_second", "longest_still_ms")},
           "passes": per_second is not None and per_second >= DISTINCT_PER_SECOND_MIN}
    if detail:
        out["each"] = [{key: r[key] for key in ("t0", "seconds", "frames", "distinct_frames", "distinct_per_second",
                                                "longest_still_ms")} for r in rows]
    return out


class SelectionUnderCursor:
    """A pointer drag along a row: the app's selection reaches the cursor."""

    def __init__(self, start):
        self.start = start

    def row(self, frame: np.ndarray, base: np.ndarray, pointer) -> dict | None:
        px, py = int(pointer[0]), int(pointer[1])
        sx = int(self.start[0])
        if abs(px - sx) < DRAG_LEAD_PX:
            return None
        x0, x1 = (sx + 4, px - CURSOR_REACH) if px > sx else (px + CURSOR_REACH, sx - 4)
        y0, y1 = max(py - SELECTION_ROWS, 0), min(py + SELECTION_ROWS, frame.shape[0])
        x0, x1 = max(x0, 0), min(x1, frame.shape[1])
        if x1 <= x0 or y1 <= y0:
            return None
        diff = np.abs(frame[y0:y1, x0:x1].astype(np.int16) - base[y0:y1, x0:x1].astype(np.int16)).max(axis=-1)
        columns = (diff > scores.RING_DIFF).any(axis=0)
        share = round(float(columns.mean()), 3)
        return {"share": share, "shown": share >= SELECTION_SHARE_MIN}


class DragImageUnderCursor:
    """A drag and drop: Chrome's drag image, the source's own picture with
    its press point under the cursor."""

    def __init__(self, template: Path, source_px, start):
        self.template = fr.load_rgb(template)
        self.source = [int(round(v)) for v in source_px]
        self.grab = (start[0] - source_px[0], start[1] - source_px[1])

    def row(self, frame: np.ndarray, base: np.ndarray, pointer) -> dict | None:
        px, py = pointer
        sx, sy, sw, sh = self.source
        if sx - 8 <= px <= sx + sw + 8 and sy - 8 <= py <= sy + sh + 8:
            return None
        h, w = self.template.shape[:2]
        x, y = int(round(px - self.grab[0])), int(round(py - self.grab[1]))
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + w, frame.shape[1]), min(y + h, frame.shape[0])
        if x1 - x0 < 8 or y1 - y0 < 8:
            return {"alpha": None, "shown": False, "why": "off screen"}
        seen = frame[y0:y1, x0:x1].astype(np.float32)
        under = base[y0:y1, x0:x1].astype(np.float32)
        picture = self.template[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
        # The cursor's own picture, right of and below its hotspot, is left out.
        keep = np.ones(seen.shape[:2], dtype=bool)
        cx, cy = int(px) - x0, int(py) - y0
        keep[max(cy - 4, 0):max(cy + 56, 0), max(cx - 4, 0):max(cx + 40, 0)] = False
        d = picture - under
        strong = (np.abs(d).max(axis=-1) > 24) & keep
        if strong.sum() < 50:
            return {"alpha": None, "shown": False, "why": "the source looks like what it covers"}
        alpha = float(((seen - under) * d)[strong].sum() / max((d * d)[strong].sum(), 1.0))
        ring, where = scores.ring_pixels(frame, base, (x, y, w, h),
                                         (scores.padded(self.source, scores.TILE_PAD),
                                          (int(px) - 8, int(py) - 8, int(px) + 48, int(py) + 64)))
        return {"alpha": round(alpha, 3), "shown": alpha >= DND_ALPHA_MIN, "ring": ring, "ring_box": where}


def file_drag_entry(rec: dict, reader, image: dict) -> dict:
    """A file drag's score, in the keys every drag's has, from its
    DragImageCheck (*reader*, None when the take kept no watch of it) and
    what it read (*image*)."""
    from .probe_file_window import drag_image_shown

    landed = rec.get("passed") is not None
    return {"step": rec["index"], "name": rec.get("name"), "how": "file",
            "frames_read": image.get("frames_away_readable") or 0, "misses": image.get("misses_away"),
            "missed_frames": [m["frame"] for m in image.get("missed_at") or []][:12],
            "base_found": reader is not None and reader.base is not None,
            "least": image.get("fewest_pixels_away"), "ring_most_pixels": image.get("most_ring_changed_away"),
            "landed": landed, "drag_image": image, "passes": drag_image_shown(image) and landed}


def score_take(mkv: Path, recorder: dict | None, logs: Path, *, size, began: float, finished: float,
               records: list[dict], shots: dict, origin, pointer_log: list, detail: bool = False,
               excluded=(), file_drags: dict | None = None) -> dict:
    """Every score of one take, from its lossless recording *mkv*. A dry
    take's asks for the *detail* (every gap over GAP_MS_MAX, each glide's
    pace) and names the windows its captures took (*excluded*, [t0, t1] on
    the frames' clock), which the gaps leave out as they leave out cuts.
    *file_drags*: each file drag's watch of the screen, by its step's index
    (driver.Driver.file_drags)."""
    from types import SimpleNamespace

    from .probe_file_window import DragImageCheck

    times, clock = check.recording_times(mkv, recorder, logs)
    got = frame_size(mkv)
    out: dict = {"clock": clock["clock"], "frames": len(times),
                 "frame_size": {"value": got, "expected": list(size), "passes": got == list(size)}}
    on = (began, finished)
    cuts = [rec["marks"]["wait"] for rec in records if rec.get("cut") and "wait" in rec["marks"]]
    cuts += [list(window) for window in excluded]
    out["gaps"] = gaps(times, on, cuts, detail=detail)
    glides = [rec["marks"][key] for rec in records for key in ("glide", "drag_glide")
              if key in rec["marks"] and on[0] <= rec["marks"][key][0] <= on[1]]

    shot_frames = {label: last_before(times, info["at"][0]) for label, info in shots.items()}
    plans = []
    file_checks = []
    for rec in records:
        if not rec.get("drag") or "drag" not in rec["marks"]:
            continue
        t_press, t_release = rec["marks"]["drag"]
        info = rec["drag"]
        if info["how"] == "file":
            # GTK's drag image, read as probe_file_window reads it.
            kept = (file_drags or {}).get(rec["index"])
            reader = None
            if kept is not None:
                reader = DragImageCheck(SimpleNamespace(result=kept["result"], watch=kept["watch"]))
            file_checks.append({"rec": rec, "reader": reader, "result": (kept or {}).get("result") or {}})
            continue
        # The page the drag starts from: the frame before the press, or for a
        # drag and drop the frame before its glide, the button held still,
        # where the tooltip that named an icon-only source is gone (the
        # press hides it) and nothing has moved yet.
        lift = t_press
        if info["how"] == "dnd" and info.get("template"):
            scorer = DragImageUnderCursor(Path(info["template"]), info["source_px"], info["from"])
            lift = (rec["marks"].get("drag_glide") or [t_press])[0]
        else:
            scorer = SelectionUnderCursor(info["from"])
        plans.append({"rec": rec, "scorer": scorer, "base": last_before(times, lift - 0.02),
                      "frames": {i for i, t in enumerate(times) if t_press <= t <= t_release}, "rows": [],
                      "base_frame": None})

    page_only: dict = {}
    crcs: list[int] = []
    ox, oy = int(round(origin[0])), int(round(origin[1]))
    width, height = got or list(size)
    for i, frame in enumerate(fr.decode(mkv, width, height)):
        if i >= len(times):
            break
        crcs.append(fr.crc(frame))
        for label, j in shot_frames.items():
            if i == j:
                shot = fr.load_rgb(Path(shots[label]["file"]))
                part = check.page_part(frame, shot, (ox, oy))
                entry = check.last_at(pointer_log, times[i])
                if part is None:
                    page_only[label] = {"error": f"the page's screenshot {shot.shape} does not fit the frame at {ox},{oy}"}
                else:
                    moved = [entry[0], entry[1] - ox, entry[2] - oy] if entry else None
                    page_only[label] = {**check.page_only(part, shot, (0, 0), moved), "frame": i,
                                        "x_windows": shots[label].get("x_windows")}
        for plan in plans:
            if i == plan["base"]:
                plan["base_frame"] = frame.copy()
            if i in plan["frames"] and plan["base_frame"] is not None:
                entry = check.last_at(pointer_log, times[i])
                if entry:
                    row = plan["scorer"].row(frame, plan["base_frame"], (entry[1], entry[2]))
                    if row is not None:
                        plan["rows"].append({**row, "frame": i, "t": round(times[i] - plan["rec"]["marks"]["drag"][0], 3)})
        for item in file_checks:
            if item["reader"] is not None:
                item["reader"].see(i, times[i], frame)

    out["glide_pace"] = glide_pace(times, crcs, glides, detail=detail)
    drags = []
    for item in file_checks:
        if item["reader"] is not None:
            item["reader"].finish(times, crcs)
        image = item["result"].get("drag_image") or {"window": None, "why": "the take kept no watch of this drag"}
        drags.append(file_drag_entry(item["rec"], item["reader"], image))
    for plan in plans:
        rows = plan["rows"]
        misses = [r["frame"] for r in rows if not r.get("shown")]
        rings = [r["ring"] for r in rows if r.get("ring") is not None]
        drags.append({"step": plan["rec"]["index"], "name": plan["rec"].get("name"),
                      "how": plan["rec"]["drag"]["how"], "frames_read": len(rows), "misses": len(misses),
                      "missed_frames": misses[:12], "base_found": plan["base_frame"] is not None,
                      "least": min((r.get("share", r.get("alpha")) or 0 for r in rows), default=None),
                      "ring_most_pixels": max(rings) if rings else None,
                      "landed": plan["rec"].get("passed") is not None,
                      "passes": bool(rows) and len(rows) >= 3 and not misses and plan["rec"].get("passed") is not None})
    out["drags"] = sorted(drags, key=lambda entry: entry["step"])
    for label in shots:
        page_only.setdefault(label, {"error": "no frame before the screenshot"})
    out["page_only"] = {**page_only, "max": PAGE_ONLY_SHARE_MAX,
                        "passes": bool(shots) and all((page_only[label].get("share_differing") is not None
                                                       and page_only[label]["share_differing"] <= PAGE_ONLY_SHARE_MAX)
                                                      for label in shots)}
    out["frames_summary"] = {"seconds_on_camera": round(finished - began, 2),
                             "first_frame": times[0] if times else None,
                             "frames_per_second": round((len(times) - 1) / (times[-1] - times[0]), 2) if len(times) > 1 else None}
    lines = {"frame_size": out["frame_size"]["passes"], "glide_pace": out["glide_pace"]["passes"],
             "gaps": out["gaps"]["passes"], "drags": all(d["passes"] for d in drags),
             "page_only": out["page_only"]["passes"]}
    out["failing"] = [line for line, ok in lines.items() if not ok]
    out["passes"] = not out["failing"]
    return out

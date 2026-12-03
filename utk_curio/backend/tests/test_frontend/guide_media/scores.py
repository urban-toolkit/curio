"""The scores a recorded drag must pass, read from the lossless recording.

Each frame from a drag's press to its release is scored three ways:

* coverage: the drag image shows under the pointer (frames.drag_frame); every
  frame after the pointer leaves the tile's place must show it;
* ring: the 40 px around the drag image's box equal the frame before the
  press, so nothing the image leaves behind or casts (a trail, a shadow, a
  dimming) shows. Only frames where the whole image was found are read, and
  the tile's own place and the drop area, whose highlight changes at
  dragenter, are left out;
* trail: no warm light-gray pixels, a color the check page never paints (its
  grays and blues are cool), in a band around the drag image's box. Inside
  the box they are its square corners, which are counted but pass.
"""

from __future__ import annotations

import numpy as np

from . import frames as fr

#: How far around the drag image's box the ring reaches.
RING_PX = 40
#: A pixel differs when a channel moves by more than this.
RING_DIFF = 8
#: The most pixels a ring may differ by in any one frame.
RING_PIXELS_MAX = 2
#: The band a trail is looked for in: across, then up and down.
TRAIL_BAND = (60, 40)
#: More warm gray than this beside the image is a trail; inside it, square corners.
TRAIL_PIXELS = 50
CORNER_PIXELS = 20
#: Left out of the ring around the tile's own place and the drop area.
TILE_PAD, DROP_PAD = 16, 4


def warm_gray(px: np.ndarray) -> np.ndarray:
    px = px.astype(np.int16)
    r, b = px[..., 0], px[..., 2]
    hi, lo = px.max(axis=-1), px.min(axis=-1)
    return (hi - lo <= 10) & (r >= b + 2) & (lo >= 200) & (hi <= 250)


def ring_pixels(frame: np.ndarray, base: np.ndarray, box, excluded) -> tuple[int, list | None]:
    """The pixels of the ring around *box* (x, y, w, h) that differ from
    *base*, outside the *excluded* rects (x0, y0, x1, y1), and their box
    relative to *box*'s corner."""
    left, top, w, h = box
    y0, y1 = max(top - RING_PX, 0), min(top + h + RING_PX, frame.shape[0])
    x0, x1 = max(left - RING_PX, 0), min(left + w + RING_PX, frame.shape[1])
    diff = np.abs(frame[y0:y1, x0:x1].astype(np.int16) - base[y0:y1, x0:x1].astype(np.int16)).max(axis=-1) > RING_DIFF
    diff[top - y0:top - y0 + h, left - x0:left - x0 + w] = False
    for ax0, ay0, ax1, ay1 in excluded:
        diff[max(ay0 - y0, 0):max(ay1 - y0, 0), max(ax0 - x0, 0):max(ax1 - x0, 0)] = False
    n = int(diff.sum())
    if not n:
        return 0, None
    ys, xs = np.nonzero(diff)
    return n, [int(xs.min() + x0 - left), int(ys.min() + y0 - top), int(xs.max() - xs.min() + 1),
               int(ys.max() - ys.min() + 1)]


def trail_pixels(frame: np.ndarray, box) -> tuple[int, int]:
    """Warm gray pixels in the band around *box*, and inside it."""
    left, top, w, h = box
    bx, by = TRAIL_BAND
    y0, y1 = max(top - by, 0), min(top + h + by, frame.shape[0])
    x0, x1 = max(left - bx, 0), min(left + w + bx, frame.shape[1])
    band = warm_gray(frame[y0:y1, x0:x1])
    inside = band[top - y0:top - y0 + h, left - x0:left - x0 + w].copy()
    band[top - y0:top - y0 + h, left - x0:left - x0 + w] = False
    return int(band.sum()), int(inside.sum())


def padded(rect, pad: float) -> tuple[int, int, int, int]:
    """(x, y, w, h) grown by *pad* on every side, as (x0, y0, x1, y1)."""
    x, y, w, h = rect
    return (int(round(x - pad)), int(round(y - pad)), int(round(x + w + pad)), int(round(y + h + pad)))


class DragScores:
    """Coverage, ring and trail for each drag of one recording, fed its frames
    in order in one pass over the lossless file.

    *drag_frames* maps each drag to the indices of its frames, press to
    release; the frame before a drag's first is its ring's reference. Rects
    are in screen pixels: the tile's place and the drop area (x, y, w, h),
    and where the press lands on the tile (grab)."""

    def __init__(self, drag_frames: dict[int, list[int]], tile_px, drop_px, grab_px, scale: float):
        self.tile_px, self.grab_px, self.scale = tuple(tile_px), tuple(grab_px), scale
        self.excluded = (padded(tile_px, TILE_PAD), padded(drop_px, DROP_PAD))
        #: The smallest box that is the whole image: the tile's size, give or take an edge.
        self.whole = (tile_px[2] - 4, tile_px[3] - 2)
        self.base_of = {min(idx) - 1: k for k, idx in drag_frames.items() if idx}
        self.bases: dict[int, np.ndarray] = {}
        self.rows: dict[int, list[dict]] = {k: [] for k in drag_frames}

    def see(self, i: int, frame: np.ndarray) -> None:
        """Every frame passes here; the one before a drag's press is kept."""
        k = self.base_of.get(i)
        if k is not None:
            self.bases[k] = frame.copy()

    def add(self, k: int, i: int, t: float, frame: np.ndarray, pointer) -> dict:
        """Score frame *i* of drag *k*, *t* s after its press, the pointer at
        *pointer* (screen pixels). The row says why the frame fails, if it does."""
        row = fr.drag_frame(frame, pointer, self.tile_px, self.grab_px, self.scale)
        row.update(t=round(t, 3), frame=i, fails=[])
        if not row["box_over_tile"] and not row["shown"]:
            row["fails"].append("no drag image")
        blob = row.get("blob")
        if blob:
            outside, inside = trail_pixels(frame, blob["box"])
            row["trail"] = {"beside": outside, "inside": inside}
            if outside > TRAIL_PIXELS:
                row["fails"].append("trail")
            w, h = blob["box"][2:]
            base = self.bases.get(k)
            if base is not None and w >= self.whole[0] and h >= self.whole[1]:
                n, where = ring_pixels(frame, base, blob["box"], self.excluded)
                row["ring"] = {"pixels": n, "box": where}
                if n > RING_PIXELS_MAX:
                    row["fails"].append("ring")
        self.rows[k].append(row)
        return row

    def result(self, k: int) -> dict:
        rows = self.rows.get(k, [])
        rings = [r["ring"]["pixels"] for r in rows if "ring" in r]
        trails = [r for r in rows if r.get("trail")]
        return {
            "coverage": fr.coverage(rows),
            "misses_away": sum(1 for r in rows if "no drag image" in r["fails"]),
            "ring": {"reference_frame": next((i for i, d in self.base_of.items() if d == k), None),
                     "reference_found": k in self.bases,
                     "frames_checked": len(rings),
                     "frames_with_any_pixel_off": sum(1 for n in rings if n),
                     "frames_over_max": sum(1 for n in rings if n > RING_PIXELS_MAX),
                     "most_pixels_in_a_frame": max(rings) if rings else None,
                     "max_allowed": RING_PIXELS_MAX},
            "trail": {"frames_read": len(trails),
                      "frames_with_a_trail": sum(1 for r in trails if r["trail"]["beside"] > TRAIL_PIXELS),
                      "frames_with_square_corners": sum(1 for r in trails if r["trail"]["inside"] > CORNER_PIXELS),
                      "most_beside": max((r["trail"]["beside"] for r in trails), default=None)},
            "failed_frames": [r["frame"] for r in rows if r["fails"]],
        }

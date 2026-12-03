"""Reading the guide 2x check's frames (diag/guide-2x only): crops, sharpness,
pace, the tile's color under the pointer, the cursor's size, frame strips and
review clips."""

from __future__ import annotations

import subprocess
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

#: The tile's color on the page (page.html's --tile).
TILE_RGB = (229, 0, 126)


def load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def save_png(arr: np.ndarray, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr).save(path, optimize=False, compress_level=6)


def crc(arr: np.ndarray) -> int:
    return zlib.crc32(np.ascontiguousarray(arr).data)


def crop(arr: np.ndarray, rect: tuple[float, float, float, float]) -> np.ndarray:
    """rect is x, y, width, height in the array's pixels."""
    x, y, w, h = (int(round(v)) for v in rect)
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, arr.shape[1]), min(y + h, arr.shape[0])
    return arr[y0:y1, x0:x1]


def scaled(rect: dict, scale: float, offset: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float, float, float]:
    return (rect["x"] * scale + offset[0], rect["y"] * scale + offset[1],
            rect["width"] * scale, rect["height"] * scale)


def luma(arr: np.ndarray) -> np.ndarray:
    a = arr.astype(np.float32)
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def laplacian_var(arr: np.ndarray) -> float:
    g = luma(arr)
    if g.shape[0] < 3 or g.shape[1] < 3:
        return 0.0
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4.0 * g[1:-1, 1:-1]
    return float(lap.var())


def compare(frame: np.ndarray, reference: np.ndarray) -> dict:
    """How far a frame's crop is from the same crop of a screenshot: the mean
    absolute difference over the RGB channels (0 to 255), and the ratio of
    their Laplacian variances (1 is as sharp; below 1 is softer)."""
    resized = False
    if frame.shape != reference.shape:
        resized = True
        frame = np.asarray(Image.fromarray(frame).resize((reference.shape[1], reference.shape[0]), Image.LANCZOS))
    diff = np.abs(frame.astype(np.int16) - reference.astype(np.int16))
    lap_f, lap_r = laplacian_var(frame), laplacian_var(reference)
    return {
        "mad": round(float(diff.mean()), 3),
        "max_abs": int(diff.max()) if diff.size else 0,
        "share_over_16": round(float((diff.max(axis=-1) > 16).mean()), 5) if diff.size else 0.0,
        "laplacian_var_frame": round(lap_f, 2),
        "laplacian_var_screenshot": round(lap_r, 2),
        "laplacian_ratio": round(lap_f / lap_r, 4) if lap_r else None,
        "size": [int(reference.shape[1]), int(reference.shape[0])],
        "resized": resized,
    }


def tile_mask(arr: np.ndarray) -> np.ndarray:
    """Pixels of the tile's color, alone or blended over the page's light
    colors down to about half (Chrome draws a drag image translucent)."""
    a = arr.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (r >= 170) & (g <= 135) & (b >= 70) & (b <= 215) & ((r - g) >= 90)


def region_colors(arr: np.ndarray) -> dict:
    """The WebGPU canvas's drawing: its mean and spread, and the share of its
    teal and gold, which a blank or black canvas has none of."""
    if arr.size == 0:
        return {"empty": True}
    a = arr.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    teal = (g >= 60) & (b >= 70) & (r <= 90)
    gold = (r >= 150) & (g >= 100) & (b <= 90)
    return {
        "mean_rgb": [round(float(v), 1) for v in a.reshape(-1, 3).mean(axis=0)],
        "std": round(float(a.std()), 2),
        "teal_share": round(float(teal.mean()), 4),
        "gold_share": round(float(gold.mean()), 4),
    }


def gpu_drawn(colors: dict) -> bool:
    return bool(colors.get("std", 0) > 15 and colors.get("teal_share", 0) > 0.05 and colors.get("gold_share", 0) > 0.05)


def cursor_box(frame: np.ndarray, shot: np.ndarray, at: tuple[float, float], reach: int = 220) -> dict | None:
    """The cursor's box in an x11grab frame: where the frame differs from a
    screenshot of the same page state (which has no cursor), near the pointer."""
    x, y = int(round(at[0])), int(round(at[1]))
    x0, y0 = max(x - reach, 0), max(y - reach, 0)
    x1, y1 = min(x + reach, frame.shape[1]), min(y + reach, frame.shape[0])
    if frame.shape != shot.shape:
        return {"error": f"frame {frame.shape} and screenshot {shot.shape} differ"}
    diff = np.abs(frame[y0:y1, x0:x1].astype(np.int16) - shot[y0:y1, x0:x1].astype(np.int16)).max(axis=-1) > 24
    ys, xs = np.nonzero(diff)
    if xs.size == 0:
        return None
    left, top, right, bottom = int(xs.min()) + x0, int(ys.min()) + y0, int(xs.max()) + x0, int(ys.max()) + y0
    return {"box": [left, top, right - left + 1, bottom - top + 1], "pixels": int(xs.size),
            "hotspot_in_box": [x - left, y - top]}


def drag_frame(frame: np.ndarray, pointer: tuple[float, float], tile: tuple[float, float, float, float],
               grab: tuple[float, float], scale: float, threshold: float = 0.25) -> dict:
    """Whether the dragged tile shows under the pointer in one frame.

    *box_share*: the share of the tile's color in a box just left of the
    pointer, inside where the tile's image sits when its press point stays
    under the pointer (the press lands on the tile's plain left part).
    *blob*: the tile-colored pixels outside the tile's own place on the page,
    which only a drag image can put there; *near_pointer*: the pointer is on
    or beside that blob, whatever shape the cursor has. *shown* is either."""
    px, py = pointer
    box = (px - 32 * scale, py - 12 * scale, 26 * scale, 24 * scale)
    region = crop(frame, box)
    share = float(tile_mask(region).mean()) if region.size else 0.0
    mask = tile_mask(frame)
    tx, ty, tw, th = (int(round(v)) for v in tile)
    pad = int(8 * scale)
    mask[max(ty - pad, 0):ty + th + pad, max(tx - pad, 0):tx + tw + pad] = False
    ys, xs = np.nonzero(mask)
    blob = None
    near = False
    if xs.size > 300:
        left, top = int(xs.min()), int(ys.min())
        width, height = int(xs.max()) - left + 1, int(ys.max()) - top + 1
        blob = {"box": [left, top, width, height], "pixels": int(xs.size)}
        blob["offset_from_expected"] = [round(left - (px - grab[0]), 1), round(top - (py - grab[1]), 1)]
        reach = 8 * scale
        near = left - reach <= px <= left + width + reach and top - reach <= py <= top + height + reach
    over_tile = tx - pad <= box[0] + box[2] and box[0] <= tx + tw + pad and ty - pad <= box[1] + box[3] and box[1] <= ty + th + pad
    return {"box_share": round(share, 3), "blob": blob, "near_pointer": bool(near),
            "box_over_tile": bool(over_tile), "shown": bool(near or share >= threshold)}


def coverage(rows: list[dict], threshold: float = 0.25) -> dict:
    """How many frames from lift to drop show the tile under the pointer;
    *away* counts only the frames after the pointer left the tile's place."""
    away = [r for r in rows if not r["box_over_tile"]]
    seen = [r for r in rows if r["shown"]]
    seen_away = [r for r in away if r["shown"]]
    blobs = [r for r in rows if r.get("blob")]
    offsets = [r["blob"]["offset_from_expected"] for r in blobs if r["blob"].get("offset_from_expected")]
    sizes = [r["blob"]["box"][2:] for r in blobs]
    return {
        "frames": len(rows),
        "frames_away": len(away),
        "under_pointer": len(seen),
        "under_pointer_away": len(seen_away),
        "coverage": round(len(seen) / len(rows), 3) if rows else None,
        "coverage_away": round(len(seen_away) / len(away), 3) if away else None,
        "frames_with_image_off_the_tile": len(blobs),
        "image_box_median": [int(np.median([s[0] for s in sizes])), int(np.median([s[1] for s in sizes]))] if sizes else None,
        "image_offset_median": [round(float(np.median([o[0] for o in offsets])), 1),
                                round(float(np.median([o[1] for o in offsets])), 1)] if offsets else None,
        "threshold": threshold,
    }


def pace(times: list[float], crcs: list[int], t0: float, t1: float) -> dict:
    """Frames and distinct frames a second between t0 and t1 (seconds on one
    clock), and the largest gap between frames there, edges included."""
    inside = [(t, c) for t, c in zip(times, crcs) if t0 <= t <= t1]
    seconds = max(t1 - t0, 1e-6)
    distinct = 0
    previous = None
    changes = []
    for t, c in inside:
        if c != previous:
            distinct += 1
            changes.append(t)
        previous = c
    # The longest the picture stood still while the pointer moved.
    stills = [b - a for a, b in zip(changes, changes[1:])]
    stamps = [t0] + [t for t, _ in inside] + [t1]
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    inner = [b - a for a, b in zip([t for t, _ in inside], [t for t, _ in inside][1:])]
    return {
        "seconds": round(seconds, 3),
        "frames": len(inside),
        "distinct_frames": distinct,
        "frames_per_second": round(len(inside) / seconds, 2),
        "distinct_per_second": round(distinct / seconds, 2),
        "largest_gap_ms": round(max(gaps) * 1000, 1) if gaps else None,
        "largest_gap_between_frames_ms": round(max(inner) * 1000, 1) if inner else None,
        "median_gap_ms": round(float(np.median(inner)) * 1000, 1) if inner else None,
        "longest_still_ms": round(max(stills) * 1000, 1) if stills else None,
    }


def packet_times(path: Path) -> list[float]:
    """Each frame's time in a recording (no B-frames in it, so packet order is
    frame order), in seconds of the clock the grab used."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    times = []
    for line in done.stdout.splitlines():
        line = line.strip().rstrip(",")
        if line and line != "N/A":
            times.append(float(line))
    return sorted(times)


def decode(path: Path, width: int, height: int):
    """Every frame of a recording, in order, as RGB arrays."""
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(path), "-fps_mode", "passthrough",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE)
    size = width * height * 3
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)
    finally:
        proc.stdout.close()
        proc.wait(timeout=60)


def thumb(arr: np.ndarray, label: str, marker: tuple[float, float] | None, scale: float = 0.25) -> Image.Image:
    im = Image.fromarray(arr).resize((int(arr.shape[1] * scale), int(arr.shape[0] * scale)), Image.BILINEAR)
    draw = ImageDraw.Draw(im)
    if marker is not None:
        mx, my = marker[0] * scale, marker[1] * scale
        draw.ellipse((mx - 7, my - 7, mx + 7, my + 7), outline=(255, 0, 0), width=2)
    draw.rectangle((0, 0, 8 + 7 * len(label), 16), fill=(0, 0, 0))
    draw.text((4, 3), label, fill=(255, 255, 255))
    return im


def strip(thumbs: list[Image.Image], path: Path, columns: int = 4) -> None:
    if not thumbs:
        return
    w, h = thumbs[0].size
    rows = (len(thumbs) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * w + (columns + 1) * 8, rows * h + (rows + 1) * 8), (40, 40, 40))
    for i, im in enumerate(thumbs):
        r, c = divmod(i, columns)
        sheet.paste(im, (8 + c * (w + 8), 8 + r * (h + 8)))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def encode_recording(src: Path, out: Path) -> dict:
    """A review clip of a lossless recording: H.264, crf 14, 30 frames a second."""
    out.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", "fps=30,format=yuv420p",
         "-c:v", "libx264", "-preset", "medium", "-crf", "14", "-movflags", "+faststart", str(out)],
        capture_output=True, text=True)
    return {"file": out.name, "rc": done.returncode, "err": done.stderr[-1500:],
            "bytes": out.stat().st_size if out.exists() else 0}


def encode_stills(frames: list[tuple[float, Path]], out: Path, size: tuple[int, int]) -> dict:
    """A review clip of screencast frames that came at their own times: each
    output frame at 30 a second shows the newest frame by then."""
    out.parent.mkdir(parents=True, exist_ok=True)
    frames = sorted(frames)
    if not frames:
        return {"file": out.name, "error": "no frames"}
    w, h = size
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30",
         "-i", "-", "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "14",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    t0, t_end = frames[0][0], frames[-1][0] + 0.5
    k, i, current, current_i = 0, 0, None, -1
    try:
        while True:
            t = t0 + k / 30.0
            if t > t_end:
                break
            while i + 1 < len(frames) and frames[i + 1][0] <= t:
                i += 1
            if i != current_i:
                arr = load_rgb(frames[i][1])
                if arr.shape[:2] != (h, w):
                    arr = np.asarray(Image.fromarray(arr).resize((w, h), Image.LANCZOS))
                current, current_i = arr.tobytes(), i
            proc.stdin.write(current)
            k += 1
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        rc = proc.wait(timeout=600)
    except BrokenPipeError:
        err = proc.stderr.read().decode(errors="replace")
        rc = proc.wait(timeout=60)
    return {"file": out.name, "rc": rc, "err": err[-1500:], "frames_out": k,
            "bytes": out.stat().st_size if out.exists() else 0}

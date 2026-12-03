"""The guide recorder's gate: the way the guide's clips are recorded, checked
on a GPU runner before any clip is.

It has no test_ name, so no suite collects it: only the guide-media job of
.github/workflows/docker-compose.yml runs it, by its path, on a dispatch with
guide_media, in the recorder's own image (guide_media/Dockerfile: Ubuntu
24.04, with the stack image's Python packages bound in) beside the job's
stack. Headed Chrome in kiosk mode on Xvfb under picom, recorded by ffmpeg's
x11grab, every input on camera a real X event (guide_media/xsession.py).
Each part writes its numbers into summary.json in CURIO_GUIDE_MEDIA_OUT as
soon as it has them, pass or fail, then asserts:

1. the display check (guide_media/check.py): four real drags with the drag
   image under the cursor in every frame once it leaves the tile, each drop
   landed, no trail and a clean ring around the image (guide_media/scores.py),
   30 frames a second with no gap over 40 ms, a recorded frame equal to
   Chrome's screenshot with nothing else on screen, hardware WebGPU drawn in
   the frames, the typed line exact and the click landed once; the
   container's versions go beside it;
2. the cursor sheet (guide_media/cursors.py): a way of naming an X cursor
   theme that Chrome takes, proven on two unlike themes, whose cursors must
   differ, and each cursor a guide clip shows most under a few themes, as the
   recording shows it;
3. Curio (guide_media/curio_page.py): this stack's projects page in the same
   Chrome, with its Rubik font, a hardware WebGPU adapter by the app's own
   probe, and, with the pointer at rest on bare page with no tooltip, a
   recorded frame equal to Chrome's 2x screenshot.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .utils import REPO_ROOT

#: What the container part of summary.json names.
CONTAINER_KEYS = ("os", "picom", "xvfb", "ffmpeg", "chrome", "playwright", "python", "python_executable",
                  "packages_from")


def _out() -> Path:
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_OUT") or Path(REPO_ROOT) / "guide-media")


def _work() -> Path:
    """Where the lossless recordings stay: never in the uploaded folder."""
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_WORK") or "/tmp/guide-media-work")


def _record(part: str, numbers: dict) -> None:
    """One part's numbers into summary.json, beside the parts before it."""
    path = _out() / "summary.json"
    try:
        summary = json.loads(path.read_text())
    except (OSError, ValueError):
        summary = {}
    summary[part] = numbers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")


def _display_numbers(summary: dict) -> dict:
    from .guide_media import check

    session = summary.get("picom") or {}
    verdict = summary.get("verdict") or {}
    frames = session.get("frames") or {}
    text = (session.get("sharpness") or {}).get("text") or {}
    xserver = summary.get("xserver") or {}
    return {
        "passes": bool(verdict.get("passes")),
        "failing": verdict.get("failing"),
        "lines": {line: verdict.get(line) for line in check.PASS_LINES},
        "frames_per_second": frames.get("frames_per_second"),
        "largest_gap_ms": frames.get("largest_gap_ms"),
        "distinct_frames_per_second_in_glide": (session.get("pace") or {}).get("distinct_per_second"),
        "text_mad": text.get("mad"),
        "text_laplacian_ratio": text.get("laplacian_ratio"),
        "page_only_share_differing": (session.get("page_only") or {}).get("share_differing"),
        "gpu_kind": session.get("gpu_kind"),
        "clicks": (session.get("click") or {}).get("clicks"),
        "typed": (session.get("typing") or {}).get("value"),
        "drags_dropped": [d.get("dropped") for d in session.get("drags") or []],
        "drag_misses_away": verdict.get("drag_misses_away"),
        "drag_frames_away": verdict.get("drag_frames_away"),
        "ring_most_pixels": verdict.get("ring_most_pixels"),
        "ring_frames_checked": verdict.get("ring_frames_checked"),
        "trail_frames": verdict.get("trail_frames"),
        "square_corner_frames": verdict.get("square_corner_frames"),
        "display": {key: xserver.get(key) for key in ("display", "cmd", "abstract_socket")},
        "errors": [f"{e.get('phase')}: {e.get('error')}" for e in summary.get("errors") or []],
    }


def _container_numbers(summary: dict) -> dict:
    """The recorder container's versions, as the display check read them."""
    container = summary.get("container") or {}
    return {key: container.get(key) for key in CONTAINER_KEYS}


def test_display_check():
    """The recording method passes every line of the display check."""
    from .guide_media import check

    try:
        check.run(_out() / "display-check", _work() / "display-check", Path(REPO_ROOT))
    finally:
        _record("container", _container_numbers(check.SUMMARY))
        _record("display_check", _display_numbers(check.SUMMARY))
        check.hand_back(_out())
    summary = check.SUMMARY
    assert not summary.get("errors"), f"the display check had errors: {_display_numbers(summary)['errors']}"
    verdict = summary.get("verdict") or {}
    assert verdict.get("passes"), (
        f"the display check failed {verdict.get('failing')}; "
        f"display-check/summary.json has every number: {_display_numbers(summary)}"
    )


def test_cursor_sheet():
    """Chrome takes an X cursor theme some way, proven on two unlike themes,
    and the recording shows each cursor of the sweep."""
    from .guide_media import check, cursors

    try:
        cursors.run(_out() / "cursor-sheet", _work() / "cursor-sheet", Path(REPO_ROOT))
    finally:
        _record("cursor_sheet", cursors.numbers(cursors.RESULT))
        check.hand_back(_out())
    result = cursors.RESULT
    errors = cursors.numbers(result)["errors"]
    assert not errors, f"the cursor sheet had errors: {errors}"
    tried = {way: {"takes_the_theme": trial.get("takes_the_theme"), "pixels_differing": trial.get("pixels_differing")}
             for way, trial in (result.get("ways") or {}).items()}
    assert result.get("way"), (
        f"no way of naming an X cursor theme changed Chrome's cursors: {result.get('pair')} drew the same "
        f"arrow each way: {tried}")
    assert not result.get("left_out_for_time"), f"the sweep ran out of time before {result.get('left_out_for_time')}"
    unseen = {theme["name"]: theme.get("not_found") for theme in result.get("sweep") or [] if theme.get("not_found")}
    assert not unseen, f"cursors the recording did not show: {unseen}"


def test_curio_projects_page(frontend_server, current_server):
    """Curio's projects page on the recorder: Rubik, hardware WebGPU, and,
    with the pointer at rest on bare page, a recorded frame equal to Chrome's
    screenshot."""
    from .guide_media import check, curio_page

    try:
        curio_page.run(_out() / "curio", _work() / "curio", frontend_server, current_server)
    finally:
        _record("curio", {**curio_page.numbers(curio_page.RESULT),
                          "failing": curio_page.verdict(curio_page.RESULT)})
        check.hand_back(_out())
    failing = curio_page.verdict(curio_page.RESULT)
    assert not failing, f"Curio on the recorder failed {failing}: {curio_page.numbers(curio_page.RESULT)}"

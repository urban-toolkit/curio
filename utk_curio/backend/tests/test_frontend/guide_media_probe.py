"""The guide recorder's probes: what the recorder can capture for real.

It has no test_ name, so no suite collects it: only the guide-media job of
.github/workflows/docker-compose.yml runs it, by its path, on a dispatch with
guide_media=probe, as it runs the gate (guide_media_gate.py): in the
recorder's own image beside the job's stack. Each probe has its own Xvfb
under picom, with the recording's cursor (Breeze at 48) on its root and
dialogs placed as a window manager would place them (xsession.py), and
headed kiosk Chrome with the same cursor, at home in /home/curio, recorded
by ffmpeg's x11grab; on camera every input is a real X event
and nothing is drawn over the page, and Playwright sets a scene up and reads
it off camera (guide_media/probing.py). Each probe writes its numbers, its
pass lines and the lines that fail into summary.json in
CURIO_GUIDE_MEDIA_OUT, pass or fail, with a crf 14 clip and the frames that
show its point in its own folder, then asserts its lines; each runs whatever
the one before it did:

1. Monaco typing (guide_media/probe_monaco.py): a line and a block typed
   into a code node at 12 characters a second, as they read and with no
   indentation after a line break, and which gives the text exactly; the
   I-beam over the editor.
2. Chrome's file dialog (guide_media/probe_dialog.py): Import Jupyter
   notebook clicked, the GTK dialog Chrome opens fully on screen and
   centred over the page with its Open button in sight and the theme's
   arrow over it, Documents, the notebook and Open clicked in it on camera,
   and the import landed with a node for each code cell; the notebook's
   path typed, off camera, only as a fallback that fails the probe.
3. A file window (guide_media/probe_file_window.py): a CSV dragged from
   PCManFM, at 2x on the home's Documents over the right of the canvas,
   onto the canvas, GTK's drag image in every frame from lift to drop where
   its window is, and the Data Loading node Curio makes of it.
4. dev.urbantk.org (guide_media/probe_dev.py): what loads, and its projects
   page as a guest where it offers that.
5. The agent's cursor (guide_media/probe_agent.py): the walkthrough
   crown-heights-build-first-version with no reduced motion, its plan's
   drop area framed left of the chat panel off camera, the Dataflow
   Builder's cursor painted within 0.25 s of each drag's start, and it and
   its ghost carrying each node of its plan onto the canvas, to the node's
   place; each drag's pace a number to review, since only the recorder's
   own glides have the 25 a second line.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .utils import REPO_ROOT


def _out() -> Path:
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_OUT") or Path(REPO_ROOT) / "guide-media")


def _work() -> Path:
    """Where the lossless recordings stay: never in the uploaded folder."""
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_WORK") or "/tmp/guide-media-work")


def _record(part: str, numbers: dict) -> None:
    """One probe's numbers into summary.json, beside the probes before it."""
    path = _out() / "summary.json"
    try:
        summary = json.loads(path.read_text())
    except (OSError, ValueError):
        summary = {}
    summary[part] = numbers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")


def _probe(part: str, module, *args) -> None:
    """*module*'s probe run into its folder *part*, its numbers and lines
    written whatever happened, then its lines asserted."""
    from .guide_media import check
    from .guide_media.probing import failing

    try:
        module.run(_out() / part, _work() / part, *args)
    finally:
        lines = module.lines(module.RESULT)
        _record(part, {**module.numbers(module.RESULT), "lines": lines, "failing": failing(lines)})
        check.hand_back(_out())
    failed = failing(lines)
    assert not failed, (
        f"the {part} probe failed {failed}; {part}/summary.json has every number: {module.numbers(module.RESULT)}")


def test_monaco_typing(frontend_server, current_server):
    """Typed code lands exactly one of two ways, under the I-beam."""
    from .guide_media import probe_monaco

    _probe("monaco", probe_monaco, frontend_server, current_server)


def test_file_dialog(frontend_server, current_server):
    """Chrome's file dialog opens on screen, the notebook is opened in it by
    clicks and the import lands."""
    from .guide_media import probe_dialog

    _probe("dialog", probe_dialog, frontend_server, current_server)


def test_file_window(frontend_server, current_server):
    """A file dragged from a file window shows its drag image the whole way
    and lands as a Data Loading node."""
    from .guide_media import probe_file_window

    _probe("file_window", probe_file_window, frontend_server, current_server)


def test_dev():
    """dev.urbantk.org loads, and its projects page as a guest where offered."""
    from .guide_media import probe_dev

    _probe("dev", probe_dev)


def test_agent_cursor(frontend_server, current_server):
    """The Dataflow Builder's cursor carries each node of its plan."""
    from .guide_media import probe_agent

    _probe("agent", probe_agent, frontend_server, current_server)

"""A picture of a chart or a map an agent sees (``view.picture``): its bounds,
and what a PNG's signature and header say of one, read without decoding it;
and the bounds of a picture of an image a node made (``node.output.picture``,
:data:`OUTPUT_TOOL`), which the server draws as a JPEG.

The asker's tab draws the view with the view's own code and sends the PNG;
no server draws a chart or a map. The tab scales it to at most
:data:`MAX_SIDE` pixels on its longer side, and the server refuses one over
:data:`MAX_BYTES`, one that is no PNG, or one whose header gives more than
:data:`MAX_SIDE` pixels on a side, reading only its signature and its header
(:func:`png_size`). The tab and the server read the bounds and the reasons a
tab gives for drawing none (:data:`DECLINES`) from one file
(``src/contracts/agentPictures.json``). A picture a skill holds keeps within
the same bounds (``application/skill_pictures.py``).
"""

from __future__ import annotations

import json
import re
import struct
import zlib

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.common import shared_constants

#: The tool that sees a picture of a chart or a map.
TOOL = "view.picture"

_FILE = shared_constants.read("agentPictures")
#: The longest side of a picture, in pixels.
MAX_SIDE: int = int(_FILE["maxSide"])
#: The most bytes a picture may take.
MAX_BYTES: int = int(_FILE["maxBytes"])
#: Why a tab of the asker's draws no picture: the view drew nothing yet, the
#: tab shows no such view, the view draws none (a plot drawn as HTML alone,
#: such as a table, or a view whose behavior draws no picture), or its
#: drawing failed.
DECLINES: frozenset = frozenset(_FILE["declines"])

#: The most pictures one turn sees.
MAX_PER_TURN = 6
#: How long the tool waits for a tab of the asker's to answer, in seconds.
WAIT_S = 20.0
#: How long a picture is kept, in days.
KEPT_DAYS = 30

#: The eight bytes every PNG starts with.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: How many bytes of a PNG hold its signature and its header's size: the
#: signature, the IHDR chunk's length and type, then its width and height.
PNG_HEAD_BYTES = 24
#: The type and the check of the chunk every PNG ends with.
PNG_END = b"IEND\xaeB`\x82"
#: A PNG's media type.
MEDIA_TYPE = "image/png"


def png_size(head: bytes) -> tuple[int, int] | None:
    """The width and height a PNG's header gives, read from the first
    :data:`PNG_HEAD_BYTES` of *head*; None when *head* does not start with a
    PNG's signature followed by its IHDR chunk. Nothing past the header is
    read, and nothing is decoded."""
    if len(head) < PNG_HEAD_BYTES or not head.startswith(PNG_SIGNATURE):
        return None
    length, kind = struct.unpack(">I4s", head[8:16])
    if kind != b"IHDR" or length != 13:
        return None
    width, height = struct.unpack(">II", head[16:24])
    return width, height


def png_is_whole(png: bytes) -> bool:
    """Whether a PNG goes on to its last chunk (:data:`PNG_END`), which one
    cut short does not hold. Nothing is decoded."""
    return PNG_END in png


def view_key(node_id: str, view: str | None) -> str:
    """The view a picture shows, as a turn keeps only the latest picture of
    each: the node, and the map of an Autark node of several views."""
    return f"{node_id}#{view}" if view else node_id


def seen_line(node_id, tool: str | None = None) -> str:
    """The line a request holds in place of a picture of a view of *node_id*
    that an earlier turn saw (``sessions``), or with *tool*
    :data:`OUTPUT_TOOL` of a file its output names."""
    if tool == OUTPUT_TOOL:
        return agent_text.message("output-picture.seen-in-an-earlier-turn", node_id=repr(node_id))
    return agent_text.message("view-picture.seen-in-an-earlier-turn", node_id=repr(node_id))


# ── an image a node made (``node.output.picture``) ──────────────────────────

#: The tool that sees a picture of a file a node's output names, or of a
#: raster it returned, drawn on the server.
OUTPUT_TOOL = "node.output.picture"
#: A picture the server draws is a JPEG.
JPEG_TYPE = "image/jpeg"
#: The most cells and the longest side of a raster output the tool draws,
#: as the canvas loads one (``src/utils/raster/rasterLoad.ts``).
RASTER_MAX_CELLS = 4096 * 4096
RASTER_MAX_SIDE = 8192


def output_key(node_id: str, part: int, row: int | None, column: str | None, index: int | None,
               area: tuple | None = None) -> str:
    """The file a picture of an output shows, as a turn keeps only the latest
    picture of each: the node, the part of its output, and for a table the
    row, the column and the item of a list; a time of a video is not part of
    it, so a later frame of a row's video replaces an earlier one. A closer
    look at an *area* of a file is a picture of its own, which stays beside
    the whole one."""
    key = ["output", node_id, part, row, column, index]
    return json.dumps(key if area is None else [*key, list(area)], ensure_ascii=False)


# ── a picture a skill holds (``skill.read``) ────────────────────────────────

def skill_key(name: str, path: str) -> str:
    """The picture at *path* of the skill *name*, as a turn keeps one picture
    of each: never a view's nor an output's file."""
    return json.dumps(["skill", name, path], ensure_ascii=False)


#: The number a picture trial's picture shows, which a model that sees
#: pictures reads back (``providers.probe_pictures``).
TRIAL_NUMBER = "47"

#: Each digit as a trial's picture draws it: seven rows of five cells, each
#: ``#`` a cell drawn black.
_DIGITS = {
    "0": (" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "),
    "1": ("  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "),
    "2": (" ### ", "#   #", "    #", "   # ", "  #  ", " #   ", "#####"),
    "3": ("#####", "   # ", "  #  ", "   # ", "    #", "#   #", " ### "),
    "4": ("   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "),
    "5": ("#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "),
    "6": ("  ## ", " #   ", "#    ", "#### ", "#   #", "#   #", " ### "),
    "7": ("#####", "    #", "   # ", "  #  ", " #   ", " #   ", " #   "),
    "8": (" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "),
    "9": (" ### ", "#   #", "#   #", " ####", "    #", "   # ", " ##  "),
}
#: A trial's picture: the pixels of a cell, and the empty cells around the digits.
_CELL_PX = 10
_MARGIN_CELLS = 2


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def drawn_number(digits: str) -> bytes:
    """A PNG of *digits* drawn black on white, each digit five cells by
    seven (:data:`_DIGITS`) with a cell between two, and
    :data:`_MARGIN_CELLS` empty cells around them: the picture a picture
    trial asks a model to read. Raises ``KeyError`` for anything but digits."""
    glyphs = [_DIGITS[digit] for digit in digits]
    columns = 2 * _MARGIN_CELLS + 6 * len(glyphs) - 1
    width, height = columns * _CELL_PX, (2 * _MARGIN_CELLS + 7) * _CELL_PX
    rows = bytearray()
    for y in range(height):
        row = y // _CELL_PX - _MARGIN_CELLS
        rows.append(0)  # each scanline's filter: none
        for x in range(width):
            glyph, at = divmod(x // _CELL_PX - _MARGIN_CELLS, 6)
            drawn = 0 <= row < 7 and 0 <= glyph < len(glyphs) and at < 5 and glyphs[glyph][row][at] == "#"
            rows.append(0 if drawn else 255)
    # Eight-bit grayscale, no interlace.
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return PNG_SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + _chunk(b"IEND", b"")


def says_number(reply: str, digits: str) -> bool:
    """Whether *reply* holds the number *digits* as a whole number, not as a
    part of a longer one."""
    return re.search(rf"(?<![0-9]){re.escape(digits)}(?![0-9])", reply or "") is not None

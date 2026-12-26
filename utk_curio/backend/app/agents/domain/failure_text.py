"""What a failed round is called in front of the user.

Memo dev/127. Three places used to cut a raw traceback to a fixed number of
characters — the batch's per-node error line, the Solve card's round lines, the
per-node Solve card — and all three could land mid-token. The owner's report
carries the evidence verbatim: ``execution-error: das/core/generic.py`` (the
tail of ``pandas/core/generic.py``), ``round 1: execution-error — ic.py", line
1776`` and, best of all, ``round 2: execution-error — de``, where ``de`` was
all that survived of the line before the exception.

The two things a reader needs are the **exception line** (the type and its
message — the answer) and the **frame that raised it** (where to look). Both are
extractable; neither survives a character slice. This module is the one place
that reads a traceback, so the strip, the cards and the persisted attempt trail
can never disagree about what failed.

Pure text in, pure text out: no knowledge of nodes, agents or specs. A line
longer than the whole budget is cut by the one rule for a kept text
(``kept_text.kept``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.common import redaction

#: ``File "…/pandas/core/generic.py", line 6206, in __getattr__`` — and the
#: sandbox's own shorter shapes.
_FRAME_RE = re.compile(
    r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>\S+))?',
)

#: ``KeyError: 'community_area'`` / ``AttributeError: 'DataFrame' object has …``
#: A qualified name is allowed (``pandas.errors.MergeError``), a sentence is
#: not: the head must look like an exception type, not like prose.
_EXCEPTION_RE = re.compile(
    r"^(?P<type>(?:[A-Za-z_][\w.]*\.)?[A-Z][A-Za-z0-9_]*(?:Error|Exception|Warning|Interrupt|Exit))"
    r"(?::\s?(?P<message>.*))?$"
)

#: Lines a traceback prints that carry no information for the reader.
_NOISE_PREFIXES = ("Traceback (most recent call last)", "^^^", "~~~", "During handling")

#: The markers Python uses between chained exceptions.
_CHAIN_MARKERS = (
    "During handling of the above exception, another exception occurred",
    "The above exception was the direct cause of the following exception",
)


def _lines(raw: object) -> list[str]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    return [line.rstrip() for line in raw.replace("\r\n", "\n").split("\n")]


def exception_line(raw: object) -> str | None:
    """The LAST exception line in *raw* — type and message — or None.

    The last one is the one that actually stopped the code: a chained traceback
    prints the original first and the raise that surfaced last.
    """
    for line in reversed(_lines(raw)):
        text = line.strip()
        if not text:
            continue
        m = _EXCEPTION_RE.match(text)
        if m:
            return text
    return None


#: What an exception says of a file that is not there, beside Python's own
#: ``FileNotFoundError``: the system's words, which GDAL (geopandas, rasterio)
#: and Node say too, DuckDB's, and those of a check the code makes itself.
_NO_FILE_RE = re.compile(
    r"no such file or directory|no files found that match the pattern|database does not exist|file not found",
    re.IGNORECASE,
)
#: Node's own line of that failure, an ``Error`` of no other name.
_NODE_NO_FILE = "Error: ENOENT:"
#: How a path begins, which a library may write otherwise as it opens it.
_PATH_START_RE = re.compile(r"^(?:~|\.{1,2})?/+")


def missing_path(raw: object, paths: Iterable[str]) -> str | None:
    """The one of *paths*, each as code writes it, that the failure *raw*
    says is not there, or None. It is read in the exceptions' own lines, the
    last first, never in the code or the frames a traceback quotes, and the
    longest path a line names is the one it says: a line that names
    ``data/trees.csv`` does not name ``trees.csv``."""
    for line in reversed(_lines(raw)):
        text = line.strip()
        exception = _EXCEPTION_RE.match(text)
        if exception is None and not text.startswith(_NODE_NO_FILE):
            continue
        no_file = _NO_FILE_RE.search(text) is not None or (
            exception is not None and exception.group("type").rsplit(".", 1)[-1] == "FileNotFoundError")
        named = [path for path in paths if _names_missing(text, path, no_file=no_file)]
        if named:
            return max(named, key=len)
    return None


def _names_missing(line: str, path: str, *, no_file: bool) -> bool:
    """Whether *line*, an exception's own, names *path*, whole or as the end
    of a longer path, as a file that is not there: anywhere in it when the
    line is of such a file (*no_file*), else right before "does not exist"."""
    named = rf"(?<![\w.-]){re.escape(_PATH_START_RE.sub('', path))}(?![\w/\\-]|\.\w)"
    return re.search(named if no_file else named + r"['\"]? does not exist\b", line) is not None


#: Long library paths carry no information past their last few segments.
_FRAME_PATH_SEGMENTS = 3

#: A segment of a path: what stands between its separators.
_PATH_SEGMENT = re.compile(r"[^\\/]+")


def raising_frame(raw: object) -> str | None:
    """The innermost frame as ``path:line in func``, or None.

    Rendered compactly rather than in Python's own multi-line shape: a
    truncated site's ``generic.py", line 6206`` (the owner's report) is what a
    character slice through a traceback looks like, and a reader needs the
    location, not the quoting. A long path keeps its last segments as the
    traceback wrote them, each separator as it was, so each reads as it read
    there.
    """
    frames = [m for line in _lines(raw) if (m := _FRAME_RE.match(line))]
    if not frames:
        return None
    m = frames[-1]
    path = m.group("path")
    if not path.startswith("<"):
        starts = [segment.start() for segment in _PATH_SEGMENT.finditer(path)]
        if len(starts) > _FRAME_PATH_SEGMENTS:
            path = "..." + path[starts[-_FRAME_PATH_SEGMENTS] - 1:]
    where = f"{path}:{m.group('line')}"
    func = m.group("func")
    return f"{where} in {func}" if func else where


def is_chained(raw: object) -> bool:
    """Whether *raw* prints more than one exception (Python's chaining)."""
    text = "\n".join(_lines(raw))
    return any(marker in text for marker in _CHAIN_MARKERS)


def is_self_raised(raw: object, code: object = None) -> bool:
    """Whether the exception came from the CANDIDATE's own ``raise``.

    The owner's round 2 raised ``KeyError('No common column found between
    boundaries and population datasets to perform a join.')`` — the model's own
    guard — and the trail attributed it to pandas, because the only visible
    thing was a traceback whose frames are full of library paths. Two signals,
    both cheap: the innermost frame is the executed candidate (both sandbox
    paths exec it from a string, so the frame reads ``<string>``), or the
    candidate's text contains a ``raise`` of that same exception type.
    """
    frames = [m for line in _lines(raw) if (m := _FRAME_RE.match(line))]
    if frames:
        path = frames[-1].group("path")
        if path.startswith("<"):
            return True
    line = exception_line(raw)
    if not line or not isinstance(code, str) or not code.strip():
        return False
    exc_type = _EXCEPTION_RE.match(line).group("type").rsplit(".", 1)[-1]
    return bool(re.search(rf"\braise\s+{re.escape(exc_type)}\b", code))


def excerpt(raw: object, *, limit: int, head: bool = False) -> str:
    """*raw* trimmed to at most *limit* chars **on line boundaries**.

    Never returns a partial line: whole lines are dropped from the far end
    (the head when reading the tail, the tail when ``head=True``) and the drop
    is marked with ``…``. Noise-only lines go first. A single line longer than
    *limit* is the one case a line is cut — and it is cut at a word boundary
    where one exists within the last 20% of the budget.
    """
    lines = [line for line in _lines(raw) if line.strip()]
    lines = [
        line for line in lines
        if not line.strip().startswith(_NOISE_PREFIXES)
    ] or lines
    if not lines:
        return ""
    if head:
        kept: list[str] = []
        for line in lines:
            if _joined_len(kept + [line]) > limit and kept:
                kept.append("…")
                break
            kept.append(line)
    else:
        kept = []
        for line in reversed(lines):
            if _joined_len([line] + kept) > limit and kept:
                kept.insert(0, "…")
                break
            kept.insert(0, line)
    text = "\n".join(kept)
    if len(text) <= limit:
        return text
    return _clip(text, limit)


def _joined_len(lines: list[str]) -> int:
    return sum(len(line) for line in lines) + max(len(lines) - 1, 0)


def _clip(text: str, limit: int) -> str:
    """The last resort: one line longer than the whole budget, its start
    cut where white space stands (``redaction.kept_cut``) and marked with
    ``…``; a line no white space cuts within the budget the mark leaves is
    kept as ``kept_text.kept`` keeps it within that budget, as the line that
    says how long it was, so no cut is shown unmarked."""
    cut = redaction.kept_cut(text, None, limit - 1)
    if cut.strip():
        return cut + "…"
    return kept_text.kept(text, None, limit - 1)


def summary(raw: object, *, code: object = None, limit: int = 300) -> str:
    """The ONE sentence-shaped account of a failure (memo dev/127).

    The exception line first, because it is the answer; then the raising frame;
    then, when the candidate raised it itself, a note saying so — round 2 of the
    owner's trail read as a pandas error and was the model's own check. Falls
    back to a whole-line excerpt when there is no exception line to find, and
    never invents structure it cannot see.
    """
    line = exception_line(raw)
    if line is None:
        return excerpt(raw, limit=limit)
    parts = [line]
    frame = raising_frame(raw)
    if frame:
        parts.append(f"at {frame}")
    if is_self_raised(raw, code):
        parts.append("raised by the code's own check, not by the library")
    if is_chained(raw):
        parts.append("(one of several chained exceptions; the trail has the rest)")
    text = " · ".join(parts)
    return text if len(text) <= limit else excerpt(text, limit=limit, head=True)

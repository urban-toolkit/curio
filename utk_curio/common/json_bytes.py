"""What the bytes of a JSON text say of it, none of it parsed.

- :func:`json_items`: how many rows the text holds as a dataset counts them,
  which the read ``dataset.count`` counts a JSON dataset's rows by
  (``sandbox/reads/counts.py``), for the backend's row count of it
  (``file_meta.count_file``).
- :func:`one_list_or_dict`: whether the text is one list or dict whose
  brackets close at its end, which the sandbox asks of the value of a
  JavaScript node's result line before it keeps it as its text
  (``worker._value_part``).
"""
from __future__ import annotations

import re

#: JSON's white space.
_WHITE_SPACE = b" \t\n\r"

#: Each byte JSON holds outside its strings, with the quote that closes a
#: string, which stands for it in :func:`json_items`: white space,
#: punctuation, numbers' bytes and those of ``true``, ``false`` and ``null``,
#: and of ``NaN``, ``Infinity`` and ``-Infinity``, which Python's ``json``
#: writes and reads (``test_json_row_count.py``).
_OUTSIDE_STRINGS = _WHITE_SPACE + b'[]{},:"0123456789+-.eEtrufalsnNIiy'

#: Each byte but the brackets and the comma.
_NOT_BRACKETS = bytes(byte for byte in range(256) if byte not in b"[]{},")

#: An array with no items.
_NO_ITEMS = re.compile(rb"\[[ \t\n\r]*\]")

#: How many bytes, and then how many brackets and commas, :func:`json_items`
#: follows at a time.
_AT_A_TIME = 1 << 22


def json_items(text: bytes) -> int | None:
    """How many rows the JSON *text* holds as a dataset counts them: the
    items of a list at its top level, else 1. Told from its bytes, none of
    it parsed: each string is set aside (:func:`_outside_strings`), then the
    brackets and commas left are followed, so a comma counts only at the
    list's own level. None for text these bytes show is no JSON: one that is
    empty, leaves a string open, holds a byte JSON holds only in a string,
    or whose brackets do not close in turn."""
    import numpy as np

    bare = _outside_strings(text)
    if bare is None or bare.translate(None, _OUTSIDE_STRINGS):
        return None
    body = bare.strip(_WHITE_SPACE)
    if not body:
        return None
    marks = np.frombuffer(bare.translate(None, _NOT_BRACKETS), dtype=np.uint8)
    if body[:1] not in (b"[", b"{"):
        # One string, which its closing quote stands for, or a number, true,
        # false or null.
        return 1 if body == b'"' or not (len(marks) or b'"' in body) else None
    if body[-1:] != (b"]" if body[:1] == b"[" else b"}"):
        return None
    steps = np.zeros(256, dtype=np.int64)
    steps[list(b"[{")] = 1
    steps[list(b"]}")] = -1
    depth = commas = 0
    for start in range(0, len(marks), _AT_A_TIME):
        chunk = marks[start:start + _AT_A_TIME]
        levels = depth + np.cumsum(steps[chunk])
        inside = levels[:-1] if start + len(chunk) == len(marks) else levels
        if inside.size and int(inside.min()) < 1:
            return None
        commas += int(np.count_nonzero((chunk == ord(",")) & (levels == 1)))
        depth = int(levels[-1])
    if depth != 0:
        return None
    if body[:1] == b"{":
        return 1
    return 0 if _NO_ITEMS.fullmatch(body) else commas + 1


def one_list_or_dict(text: bytes) -> bool:
    """Whether the JSON *text* is one list or dict, told from its bytes as
    :func:`json_items` tells them, none of it parsed: white space aside, it
    starts with a bracket or a brace, leaves no string open, holds outside
    its strings only bytes JSON holds there, and its brackets and braces
    outside its strings close in turn, the first at its end. A text whose
    brackets close so but that is no JSON within them, such as ``[1 2]``,
    passes too."""
    return text.lstrip(_WHITE_SPACE)[:1] in (b"[", b"{") and json_items(text) is not None


def _outside_strings(text: bytes) -> bytes | None:
    """The bytes of the JSON *text* that lie outside its strings, each
    string standing as the quote that closes it; None when a string is left
    open. Each pair of backslashes, then each backslash before a quote, is
    set aside first, so each quote left opens or closes a string."""
    import numpy as np

    plain = text.replace(b"\\\\", b"").replace(b'\\"', b"")
    codes = np.frombuffer(plain, dtype=np.uint8)
    kept, in_a_string = [], False
    for start in range(0, len(codes), _AT_A_TIME):
        chunk = codes[start:start + _AT_A_TIME]
        within = np.bitwise_xor.accumulate(chunk == ord('"')) ^ in_a_string
        kept.append(chunk[~within].tobytes())
        in_a_string = bool(within[-1])
    return None if in_a_string else b"".join(kept)

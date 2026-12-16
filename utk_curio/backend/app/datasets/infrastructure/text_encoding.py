"""Decide what a text upload's bytes actually are, and normalise them.

Curio's generated loader snippets carry no reader keyword arguments, by design:
``loader_snippet`` emits a bare ``pd.read_csv(dataset_path)`` and there is no
place to thread an ``encoding=`` through it. The catalog already lives with that
constraint elsewhere - its CSVs were re-saved comma-delimited on the way in
because the loader could not be told a delimiter either.

So the same answer applies to encoding (#280): decide once, at import, and store
UTF-8. Every reader downstream - the row counter, the preview, the generated
node code - can then assume UTF-8 and be right, instead of each one guessing.

``charset-normalizer`` does the detection. It arrives transitively with
``requests`` but is declared in ``requirements.txt`` in its own right, for the
reason given there about ``psutil`` and ``jsonschema``: a library that is
imported must be declared, or it quietly disappears the day the transitive does.
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata

logger = logging.getLogger(__name__)

UTF8_BOM = b"\xef\xbb\xbf"

#: A byte past ASCII, and two of them side by side.
_HIGH_BYTE = re.compile(rb"[\x80-\xff]")
_ADJACENT_HIGH_BYTES = re.compile(rb"[\x80-\xff]{2}")

#: Bytes read to decide the encoding. Detection quality plateaus quickly and the
#: cost is linear, so this bounds a 2 GB upload's sniff to a fixed cost. The
#: decode itself still covers the whole file.
SNIFF_BYTES = 256 * 1024


class TextDecodeError(Exception):
    """The bytes could not be decoded as text under any candidate encoding."""


def detect_encoding(data: bytes) -> str | None:
    """Best guess at *data*'s encoding, or ``None`` if there is no good one.

    ``utf-8`` is answered directly rather than asked of the detector: it is the
    overwhelmingly common case, a strict decode is a definitive test, and the
    detector will sometimes prefer a single-byte codec that also happens to
    decode the sample.
    """
    if not data:
        return "utf-8"
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError as exc:
        first_bad = exc.start

    try:
        from charset_normalizer import from_bytes
    except ImportError:  # pragma: no cover - declared in requirements.txt
        logger.warning("charset-normalizer is unavailable; cannot detect encoding")
        return None

    # Anchored on the first byte that is not valid UTF-8, not on byte 0. A file
    # that is plain ASCII for its first SNIFF_BYTES and only turns non-ASCII
    # after it would otherwise be detected as "ascii", and to_utf8's
    # whole-buffer decode would then fail on bytes detection never looked at:
    # an upload that used to import now 400s (#368). The window stays the same
    # size, so the bounded cost this constant exists for is unchanged.
    start = max(0, first_bad - SNIFF_BYTES // 2)
    window = data[start:start + SNIFF_BYTES]
    matches = [m for m in from_bytes(window) if m.encoding]
    if matches and _ADJACENT_HIGH_BYTES.search(window) is None:
        return _one_byte_per_character(window, matches)
    return _pick(matches)


def _one_byte_per_character(window: bytes, matches) -> str:
    """The encoding for a sample whose bytes past ASCII each stand alone.

    That is how a single-byte codec writes an accented letter inside a word:
    ``S\xe3o Paulo``. A two-byte codec would pair each such byte with the ASCII
    one beside it, and on a short sample the detector can prefer that reading,
    or offer nothing else: for ``name,v\nS\xe3o Paulo,2\n`` it offered only
    Big5, GB18030, CP932 and Johab, and Big5 read ``S緌 Paulo``. So only the
    readings that keep one character per byte are candidates, and among them
    the ones that make a Latin letter of each such byte inside a word of ASCII
    letters: ``Caf\xe9`` is ``Café`` in cp1252 and ``Cafй`` in cp1251, and a
    word is not half Latin and half Cyrillic.

    When the detector recognised a language in one of them, it chooses, as it
    does for any sample. When it did not, which is the case for a short one,
    its ranking is noise (for ``city\nCaf\xe9\n`` it offered cp775 and
    mac_latin2 and not cp1252 at all), so the first of ``_PREFERRED`` that
    reads the sample so is the answer.
    """
    single = [m for m in matches if _decodes_one_char_per_byte(window, str(m.encoding))]
    latin = [m for m in single if _reads_latin_in_words(window, str(m.encoding))]
    pool = latin or single
    if any(m.coherence > 0 for m in pool):
        return _pick(pool) or str(pool[0].encoding)
    decodable = [name for name in _PREFERRED if _decodes_strictly(window, name)]
    fitting = [name for name in decodable if _reads_latin_in_words(window, name)]
    if fitting:
        return fitting[0]
    if pool:
        return _pick(pool) or str(pool[0].encoding)
    if decodable:
        return decodable[0]
    return _pick(matches) or str(matches[0].encoding)


def _decodes_strictly(window: bytes, encoding: str) -> bool:
    try:
        window.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return False
    return True


_ASCII_LETTERS = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")


def _reads_latin_in_words(window: bytes, encoding: str) -> bool:
    """Whether each byte past ASCII beside an ASCII letter reads as a Latin one."""
    seen: dict[int, bool] = {}
    for found in _HIGH_BYTE.finditer(window):
        at = found.start()
        before = window[at - 1] if at > 0 else None
        after = window[at + 1] if at + 1 < len(window) else None
        if before not in _ASCII_LETTERS and after not in _ASCII_LETTERS:
            continue
        value = window[at]
        if value not in seen:
            try:
                char = bytes([value]).decode(encoding)
            except (UnicodeDecodeError, LookupError):
                char = ""
            seen[value] = len(char) == 1 and unicodedata.name(char, "").startswith("LATIN")
        if not seen[value]:
            return False
    return True


def _decodes_one_char_per_byte(window: bytes, encoding: str) -> bool:
    try:
        return len(window.decode(encoding, errors="replace")) == len(window)
    except LookupError:
        return False


#: Single-byte codecs that decode the same bytes to different letters cannot be
#: told apart by how *messy* the result looks - only by whether the words come
#: out meaning anything. When that is still a tie, this order decides. cp1252
#: first because it is what Windows and Excel emit across Western Europe and the
#: Americas, and is by a wide margin the most common encoding a CSV arrives in
#: that is not already UTF-8.
_PREFERRED = ("cp1252", "iso8859_1", "latin_1", "cp1251", "cp1250")

#: Two candidates whose chaos differs by less than this are treated as equally
#: plausible on mess alone, and decided on coherence instead.
_CHAOS_EPSILON = 0.01

#: And two whose coherence differs by less than this are treated as equally
#: meaningful, so ``_PREFERRED`` decides rather than noise. Measured on this
#: tree: for ordinary Western European CSV text the whole Latin-family group
#: ties to four decimal places, and the gaps that do appear between unrelated
#: codecs are an order of magnitude wider than this.
_COHERENCE_EPSILON = 0.05


def _pick(matches) -> str | None:
    """Choose among ranked candidates, preferring meaning over order.

    ``charset_normalizer``'s own ``best()`` sorts on chaos and, within a group
    that ties on it, returns whichever came first. For a Western European CSV
    that group is large and arbitrary: cp1250, cp1252, cp1257, iso8859_4 and
    iso8859_10 all decode the bytes without looking messy, and on the varied
    French/German sample measured here they tie on coherence to four decimals
    too. So the answer came down to enumeration order and landed on cp1250,
    which turns ``naïve`` into ``naďve``.

    So: take everything within ``_CHAOS_EPSILON`` of the least messy candidate,
    keep those within ``_COHERENCE_EPSILON`` of the most meaningful, and let
    ``_PREFERRED`` decide the rest. Mojibake that looks like data is worse than
    the crash this replaces, because nothing downstream can tell it is wrong.

    **This cannot be made reliable, only better.** Every single-byte codec
    decodes every byte, so there is no error to catch, and on degenerate input
    the detector prunes hard: for one line repeated 200 times it kept only
    cp775 and dropped cp1252 entirely. That is why the chosen encoding is
    written to the manifest as ``sourceEncoding`` and returned on the imported
    item - a wrong guess has to be visible and correctable, not silent.
    """
    ranked = [m for m in matches if m.encoding]
    if not ranked:
        return None
    floor = min(m.chaos for m in ranked)
    plausible = [m for m in ranked if m.chaos <= floor + _CHAOS_EPSILON]

    ceiling = max(m.coherence for m in plausible)
    coherent = [m for m in plausible if m.coherence >= ceiling - _COHERENCE_EPSILON]

    def preference(match):
        name = str(match.encoding).lower()
        return _PREFERRED.index(name) if name in _PREFERRED else len(_PREFERRED)

    return str(min(coherent, key=preference).encoding)


def _mixed_utf8(what: str, first_bad: int) -> TextDecodeError:
    return TextDecodeError(
        f"Could not read {what} as text: it is UTF-8 up to byte {first_bad}, and "
        "that byte is not. Re-save it as UTF-8 and import it again."
    )


def _detected(encoding: str | None, what: str, first_bad: int) -> str:
    """*encoding*, or the refusal for a file it cannot be."""
    if encoding is None:
        raise TextDecodeError(
            f"Could not read {what} as text: its character encoding is not "
            "recognisable. Re-save it as UTF-8 and import it again."
        )
    if encoding.lower().replace("_", "-") in ("utf-8", "utf8"):
        raise TextDecodeError(
            f"Could not read {what} as text: it looked like UTF-8, but byte "
            f"{first_bad} is not valid UTF-8. Re-save it as UTF-8 and import it again."
        )
    return encoding


def to_utf8(data: bytes, *, what: str = "file") -> tuple[bytes, str]:
    """Return (*utf-8 bytes*, *source encoding*) for *data*.

    Already-UTF-8 input is returned unchanged and reported as ``utf-8``, so the
    common path copies nothing and the BOM, if any, is preserved exactly as
    uploaded. Anything else is read in the encoding detected where its first
    byte that is not UTF-8 sits, with a leading BOM dropped: in any other
    encoding those three bytes are not text, and kept they head the first
    column's name as ``ï»¿``.

    Raises :class:`TextDecodeError`, a refusal the caller can turn into a 400
    rather than a dataset that breaks later, when nothing decodes it, and when
    it is UTF-8 text up to a byte that is not. Reading all of it in some other
    codec to fit that one byte would turn every character before it into
    mojibake, ``São`` into ``SĂŁo``, with nothing downstream able to tell.
    """
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        first_bad = exc.start
    else:
        return data, "utf-8"
    skip = len(UTF8_BOM) if data.startswith(UTF8_BOM) else 0
    # Everything before first_bad is valid UTF-8, so a byte past ASCII there
    # is part of a character UTF-8 wrote.
    if _HIGH_BYTE.search(data, skip, first_bad) is not None:
        raise _mixed_utf8(what, first_bad)
    body = data[skip:] if skip else data
    encoding = _detected(detect_encoding(body), what, first_bad)
    try:
        text = body.decode(encoding)
    except (UnicodeDecodeError, LookupError) as exc:
        raise TextDecodeError(
            f"Could not read {what} as text: it looked like {encoding}, but "
            f"decoding it failed ({exc}). Re-save it as UTF-8 and import it again."
        ) from exc
    logger.info("Transcoded %s from %s to utf-8 on import", what, encoding)
    return text.encode("utf-8"), encoding


#: Chunk size for the streaming transcode. Memory stays at a few of these.
STREAM_CHUNK_BYTES = 1024 * 1024


def _first_invalid_utf8(path, limit: int | None = None) -> int | None:
    """Offset of the first byte that is not valid UTF-8, or None if all are.
    With *limit*, of the file's first *limit* bytes alone, a character they
    end in the middle of read as whole."""
    import codecs

    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    offset = 0
    with open(path, "rb") as handle:
        while True:
            wanted = STREAM_CHUNK_BYTES if limit is None else min(STREAM_CHUNK_BYTES, limit - offset)
            chunk = handle.read(wanted) if wanted > 0 else b""
            try:
                decoder.decode(chunk, final=not chunk and (limit is None or offset < limit))
            except UnicodeDecodeError as exc:
                # ``exc.start`` indexes the buffer the decoder held: its pending
                # bytes plus this chunk. Pending bytes are at most three.
                pending = len(decoder.getstate()[0]) if hasattr(decoder, "getstate") else 0
                return max(0, offset - pending + exc.start)
            if not chunk:
                return None
            offset += len(chunk)


def _high_byte_between(path, start: int, end: int) -> bool:
    """Whether *path* holds a byte past ASCII from *start* up to *end*."""
    with open(path, "rb") as handle:
        handle.seek(start)
        remaining = end - start
        while remaining > 0:
            chunk = handle.read(min(STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                return False
            if _HIGH_BYTE.search(chunk) is not None:
                return True
            remaining -= len(chunk)
    return False


def transcode_file_to_utf8(src, dest, *, what: str = "file") -> str:
    """Write *src* to *dest* as UTF-8 and return the encoding it was read as.

    The file-sized sibling of :func:`to_utf8`, with the same answers: UTF-8
    input is copied byte for byte (a BOM included), anything else is decoded
    with the detected encoding (a leading BOM dropped) and re-encoded, and
    :class:`TextDecodeError` is raised when nothing decodes it or it is UTF-8
    text up to a byte that is not. Detection reads the window
    :func:`to_utf8`'s would, anchored on the first byte that is not UTF-8, so
    the whole file never has to be in memory.
    """
    import codecs
    import shutil
    from pathlib import Path

    src, dest = Path(src), Path(dest)
    first_bad = _first_invalid_utf8(src)
    if first_bad is None:
        shutil.copyfile(src, dest)
        return "utf-8"
    with open(src, "rb") as handle:
        skip = len(UTF8_BOM) if handle.read(len(UTF8_BOM)) == UTF8_BOM else 0
    if _high_byte_between(src, skip, first_bad):
        raise _mixed_utf8(what, first_bad)

    start = skip + max(0, first_bad - skip - SNIFF_BYTES // 2)
    with open(src, "rb") as handle:
        handle.seek(start)
        window = handle.read(SNIFF_BYTES)
    encoding = _detected(detect_encoding(window), what, first_bad)
    try:
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
    except LookupError as exc:
        raise TextDecodeError(f"Could not read {what} as text: unknown encoding {encoding}") from exc
    try:
        with open(src, "rb") as reader, open(dest, "wb") as writer:
            reader.seek(skip)
            while True:
                chunk = reader.read(STREAM_CHUNK_BYTES)
                writer.write(decoder.decode(chunk, final=not chunk).encode("utf-8"))
                if not chunk:
                    break
    except UnicodeDecodeError as exc:
        dest.unlink(missing_ok=True)
        raise TextDecodeError(
            f"Could not read {what} as text: it looked like {encoding}, but "
            f"decoding it failed ({exc}). Re-save it as UTF-8 and import it again."
        ) from exc
    logger.info("Transcoded %s from %s to utf-8 on import", what, encoding)
    return encoding


def read_first_text(path, limit: int, read):
    """What ``read(lines, cut)`` answers of the text of the first *limit*
    bytes of the stored text file at *path*, no byte past them read.

    *lines* are its lines, each with its line break, as a file opened with
    ``newline=""`` gives them, and *cut* says whether the file holds more
    than *limit* bytes: its last line may then be cut short, and a
    character *limit* ends in the middle of is left out.

    Imports are normalised to UTF-8 (see :func:`to_utf8`), so the text is
    read as UTF-8 first, a BOM dropped. It is not the answer for everything
    on disk: datasets that predate that change, and files written by other
    paths, can still be cp1252. When those bytes are not UTF-8, *read* is
    asked again, from the start, in the encoding :func:`detect_encoding`
    guesses from the ``SNIFF_BYTES`` around the first byte that is not,
    read from disk, as :func:`transcode_file_to_utf8` reads them. Raises
    :class:`TextDecodeError` when it guesses none, and ``UnicodeDecodeError``
    when the guessed encoding does not decode them either."""
    try:
        return _read_first(path, limit, "utf-8-sig", read)
    except UnicodeDecodeError:
        pass
    encoding = _guessed_encoding(path, limit)
    logger.warning("%s is not UTF-8; reading it as %s. Re-import it to normalise it.", path, encoding)
    return _read_first(path, limit, encoding, read)


def _guessed_encoding(path, limit: int) -> str:
    """The encoding :func:`detect_encoding` guesses for the first *limit*
    bytes of the file at *path*, from the ``SNIFF_BYTES`` around the first
    of them that is not UTF-8."""
    from pathlib import Path

    first_bad = _first_invalid_utf8(path, limit) or 0
    with open(path, "rb") as handle:
        skip = len(UTF8_BOM) if handle.read(len(UTF8_BOM)) == UTF8_BOM else 0
        handle.seek(skip + max(0, first_bad - skip - SNIFF_BYTES // 2))
        window = handle.read(SNIFF_BYTES)
    detected = detect_encoding(window)
    if detected is None:
        raise TextDecodeError(
            f"Could not read {Path(path).name} as text: its character encoding is not recognisable."
        )
    return detected


def _read_first(path, limit: int, encoding: str, read):
    """``read(lines, cut)`` over the first *limit* bytes of the file at
    *path*, read as *encoding* (:func:`read_first_text`)."""
    import os

    with open(path, "rb") as handle:
        cut = os.fstat(handle.fileno()).st_size > limit
        # UTF-8's first bytes end on a whole character, so a byte in them it
        # cannot decode is one that is not UTF-8. Another encoding's may end
        # inside a character.
        whole = cut and encoding.startswith("utf-8")
        end = _whole_utf8_characters(handle, limit) if whole else limit
        first = _FirstBytes(handle, end)
        text = io.TextIOWrapper(io.BufferedReader(first), encoding=encoding, newline="")
        return read(_lines(text, first, cut and not whole), cut)


def _whole_utf8_characters(handle, limit: int) -> int:
    """*limit*, or the offset of the first byte of the UTF-8 character the
    byte at *limit* of the file open in *handle* goes on, so the bytes
    before it end on a whole character."""
    start = max(0, limit - 3)
    handle.seek(start)
    near = handle.read(limit - start + 1)
    handle.seek(0)
    at = limit - start
    if at >= len(near) or not 0x80 <= near[at] < 0xC0:
        return limit
    lead = at - 1
    while lead >= 0 and 0x80 <= near[lead] < 0xC0:
        lead -= 1
    return start + lead if lead >= 0 else limit


def _lines(text, first, ends_inside: bool):
    """The lines of *text*, which reads *first*. When *ends_inside*, a
    character the end of a file's first bytes cut in two ends them there:
    the line it is in is left out. Any other byte *text* cannot decode
    raises, one a single-byte encoding has no character for among them
    (cp1252's 0x81), wherever it lies."""
    while True:
        try:
            line = text.readline()
        except UnicodeDecodeError as exc:
            if ends_inside and first.left == 0 and _begins_a_character(exc, text.encoding):
                return
            raise
        if not line:
            return
        yield line


def _begins_a_character(error: UnicodeDecodeError, encoding: str) -> bool:
    """Whether the bytes from where *error* stopped to the end of those
    decoded begin a character of *encoding*: its incremental decoder takes
    them and waits for the rest. A byte no character of the encoding starts
    with does not, nor any byte of a single-byte encoding that has no
    character for it."""
    import codecs

    try:
        codecs.getincrementaldecoder(encoding)().decode(error.object[error.start:], final=False)
    except UnicodeDecodeError:
        return False
    return True


class _FirstBytes(io.RawIOBase):
    """The first *limit* bytes of the file open to read in *handle*, as a
    stream that ends after them: ``left`` is how many of them are still to
    be read, 0 once they all are."""

    def __init__(self, handle, limit: int):
        super().__init__()
        self._handle = handle
        self.left = max(0, limit)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        if self.left == 0:
            return 0
        count = self._handle.readinto(memoryview(buffer).cast("B")[: self.left]) or 0
        self.left -= count
        return count

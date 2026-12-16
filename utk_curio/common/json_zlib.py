"""A dict or list output's JSON, which the store keeps compressed as
``<id>.json.zlib``, read decompressed a part at a time up to a limit. Every
read of such a file in the backend's process or the sandbox server's reads
it through :func:`decompressed`, with :data:`MAX_JSON_BYTES`: the backend's
(``file_meta.json_zlib_bytes``), the sandbox's (``parsers._held_json``), the
read of the runs' folders its rows name (``saved_rows.refs_in_json``, the
read ``media.refs``), and the reads that write the zip of a dataset's parts
(``sandbox/reads/kinds.py``).
``sandbox/tests/test_decompress_guard.py`` keeps every other decompression
of the package to the few places it lists."""

from __future__ import annotations

import zlib
from pathlib import Path

#: The most JSON a read of a dict or list output's compressed file holds:
#: 256 MiB. ``file_meta.MAX_PARSED_COUNT_BYTES`` and
#: ``parsers.MAX_JSON_BYTES`` take their value from it, and a list or dict
#: output a run in a process of its own hands back is kept up to it
#: (``staging.persist_output``).
MAX_JSON_BYTES = 256 * 1024 * 1024

#: How much of a compressed file :func:`decompressed` reads at a time.
READ_BYTES = 1024 * 1024


class JsonTooLarge(ValueError):
    """A ``.json.zlib`` file holds more JSON than the limit it is read with.
    ``limit`` names that limit in words, as ``256 MiB``."""

    def __init__(self, name: str, limit: str):
        super().__init__(f"{name} holds more than {limit} of JSON")
        self.limit = limit


def limit_in_words(limit: int) -> str:
    """*limit*, a number of bytes, in the words a refusal names it in:
    ``256 MiB``, or ``<n> bytes`` when it is not a whole number of MiB."""
    mib = 1024 * 1024
    return f"{limit // mib} MiB" if limit % mib == 0 else f"{limit} bytes"


def decompressed(path, limit: int) -> bytes:
    """The JSON the ``.json.zlib`` file at *path* holds, decompressed a part
    at a time, up to *limit* bytes of it. A file that holds more raises
    :class:`JsonTooLarge` once that much is decompressed, and one whose
    compressed data is cut short or is not zlib's raises ``zlib.error``."""
    path = Path(path)
    inflate = zlib.decompressobj()
    held = bytearray()
    with path.open("rb") as fh:
        while not inflate.eof:
            chunk = inflate.unconsumed_tail or fh.read(READ_BYTES)
            if not chunk:
                raise zlib.error(f"{path.name} ends before its compressed JSON does")
            held += inflate.decompress(chunk, limit + 1 - len(held))
            if len(held) > limit:
                raise JsonTooLarge(path.name, limit_in_words(limit))
    return bytes(held)

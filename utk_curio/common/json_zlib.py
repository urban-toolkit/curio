"""A dict or list output's JSON, which the store keeps compressed as
``<id>.json.zlib``, read decompressed a part at a time up to a limit: by the
backend's reads of such a file (``file_meta.json_zlib_bytes``) and by the
read that writes the zip of an output's parts (``sandbox/reads/kinds.py``)."""

from __future__ import annotations

import zlib
from pathlib import Path

#: How much of a compressed file :func:`decompressed` reads at a time.
READ_BYTES = 1024 * 1024


class JsonTooLarge(ValueError):
    """A ``.json.zlib`` file holds more JSON than the limit it is read with.
    ``limit`` names that limit in words, as ``256 MiB``."""

    def __init__(self, name: str, limit: str):
        super().__init__(f"{name} holds more than {limit} of JSON")
        self.limit = limit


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
                mib = 1024 * 1024
                raise JsonTooLarge(path.name, f"{limit // mib} MiB" if limit % mib == 0 else f"{limit} bytes")
    return bytes(held)

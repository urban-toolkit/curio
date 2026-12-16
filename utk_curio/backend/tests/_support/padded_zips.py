"""A zip whose list of its members (its central directory) takes as many
bytes as a test asks, for the tests of ``safe_archive.open_zip``'s cap."""

from __future__ import annotations

import io
import zipfile


def padded_zip(members: dict[str, str | bytes], listing: int) -> bytes:
    """A zip holding *members*, then hidden empty files, whose comments make
    its list of members take *listing* bytes: 46 bytes a member, with its
    name and its comment."""
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body)
        pad = listing - sum(46 + len(name.encode("utf-8")) for name in members)
        count = -(-pad // (46 + 7 + 65_535))
        each, extra = divmod(pad, count)
        for index in range(count):
            info = zipfile.ZipInfo(f".pad{index:03d}")
            info.comment = b"x" * (each + (1 if index < extra else 0) - 46 - len(info.filename))
            archive.writestr(info, b"")
    body = sink.getvalue()
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert sum(
            46 + len(info.filename.encode("utf-8")) + len(info.extra) + len(info.comment)
            for info in archive.infolist()
        ) == listing
    return body

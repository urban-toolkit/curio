"""Part of a remote Parquet file, read through the Discovery transport.

A GeoParquet file can be hundreds of megabytes while the rows an area needs
sit in a few of its row groups. Its footer says where each row group is and,
for a ``bbox`` column, the smallest box holding each group's rows. So a box
query reads the footer, keeps the groups whose box meets the area, and fetches
only those, one ``Range`` request per group.

Every byte comes through ``transport.download``: the egress address policy
applies, and under test the recorded corpus answers each range by its own key
(``<url> bytes=<a>-<b>``). The requests are computed here from the footer,
never left to the Parquet reader, so a recorded answer stays valid whatever
the reader's own reading pattern is. The bytes fetched are read by reads of
the sandbox (``sandbox/reads/remote_parquet.py``, through
``backend/app/reads.py``; ``parquet_area.py`` asks for them): pyarrow reads
from the bytes already fetched, and a read outside them is refused rather
than another request.

A file whose size nobody gave (a pasted link) is asked for its first byte,
and the answer's ``Content-Range`` says the size.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge, ProviderError

#: Parquet's magic, at both ends of a file.
MAGIC = b"PAR1"

#: How much of a file's end the Parquet reader reads first, whatever its
#: footer's length (Arrow's default footer read size).
READER_TAIL_BYTES = 64 * 1024

#: The longest footer read.
MAX_FOOTER_BYTES = 16 * 1024 * 1024

#: A ranged answer's ``Content-Range``: the bytes sent, and the file's size.
_CONTENT_RANGE_RE = re.compile(r"^\s*bytes\s+\d+-\d+/(\d+)\s*$", re.IGNORECASE)


def boxes_meet(a, b) -> bool:
    """Whether two ``[west, south, east, north]`` boxes share any point."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


@dataclass(frozen=True)
class Span:
    """A byte range of a file: ``start`` included, ``stop`` excluded."""

    start: int
    stop: int

    @property
    def header(self) -> str:
        """The ``Range`` header for it, whose end is inclusive."""
        return f"bytes={self.start}-{self.stop - 1}"

    def __len__(self) -> int:
        return self.stop - self.start


class RemoteParquet:
    """One remote Parquet file, read in ranges.

    Its *size* is given when it is known (a bucket's listing, a catalog), or
    None for a link, which is then asked for it. Each request is bounded by
    the bytes it asks for: a server that ignores ``Range`` and answers with
    the whole file is refused on its declared length instead of being read.
    """

    def __init__(self, transport, url: str, size: int | None, *, max_footer_bytes: int,
                 cancelled: Callable[[], bool] | None = None) -> None:
        self.transport = transport
        self.url = url
        self.max_footer_bytes = max_footer_bytes
        self.cancelled = cancelled
        self.requests: list[Span] = []
        self.size = size
        #: The bytes of the file's end that hold its footer, and the byte
        #: they start at (:meth:`fetch_footer`).
        self.tail: bytes | None = None
        self.tail_start: int | None = None
        #: What the footer says, as the read ``discovery.parquet_footer``
        #: answered (``parquet_area.read_footer``): ``geo``, ``covering``
        #: and ``groups``.
        self.footer: dict[str, Any] | None = None
        if size is not None:
            self._sized(size)

    def _sized(self, size: int) -> None:
        if size < 12:
            raise ProviderError(f"{self.url} is too small to be a Parquet file")
        self.size = size

    def fetch(self, span: Span) -> bytes:
        """The bytes of *span*, in one request."""
        return self._fetch(span)[0]

    def _fetch(self, span: Span) -> tuple[bytes, dict]:
        """The bytes of *span* and the answer's headers."""
        from utk_curio.backend.app.discovery.providers.autark_osm import Cancelled

        if self.cancelled is not None and self.cancelled():
            raise Cancelled()
        chunks: list[bytes] = []
        try:
            result = self.transport.download(
                self.url, chunks.append, max_bytes=len(span), ceiling=len(span),
                headers={"Range": span.header},
            )
        except DownloadTooLarge as exc:
            raise ProviderError(
                f"{urlsplit(self.url).hostname or self.url} does not send parts of a file, so an Area "
                "cannot be read from it; download the file without an Area"
            ) from exc
        data = b"".join(chunks)
        if len(data) != len(span):
            raise ProviderError(
                f"asked {self.url} for {len(span):,} bytes at {span.start:,} and got {len(data):,}"
            )
        self.requests.append(span)
        return data, dict(getattr(result, "headers", None) or {})

    def _probe_size(self) -> None:
        """Learn the file's size from a one-byte answer's ``Content-Range``."""
        _data, headers = self._fetch(Span(0, 1))
        sent = next((value for name, value in headers.items() if name.lower() == "content-range"), "")
        match = _CONTENT_RANGE_RE.match(str(sent))
        if match is None:
            raise ProviderError(f"{self.url} answered a part of the file without saying how large the file is")
        self._sized(int(match.group(1)))

    def fetch_footer(self) -> None:
        """Fetch the bytes of the file's footer, with two requests: its
        length, then itself, kept as :attr:`tail` from :attr:`tail_start`.
        A footer longer than *max_footer_bytes* is refused before it is
        fetched.

        The second takes at least the file's last :data:`READER_TAIL_BYTES`,
        which the Parquet reader reads first whatever the footer's length.
        """
        if self.tail is not None:
            return
        if self.size is None:
            self._probe_size()
        tail = self.fetch(Span(self.size - 8, self.size))
        length = struct.unpack("<I", tail[:4])[0]
        if tail[4:] != MAGIC:
            raise ProviderError(f"{self.url} does not end as a Parquet file does")
        if length + 8 > self.size or length > self.max_footer_bytes:
            raise ProviderError(
                f"{self.url} has a footer of {length:,} bytes, more than Curio reads "
                f"({self.max_footer_bytes:,})"
            )
        start = max(0, self.size - max(length + 8, READER_TAIL_BYTES))
        self.tail = self.fetch(Span(start, self.size))
        self.tail_start = start

    def geo(self) -> dict[str, Any]:
        """The file's GeoParquet ``geo`` metadata, or ``{}``, as its footer
        says (:attr:`footer`)."""
        return dict(self.footer["geo"])

    def covering(self) -> tuple[str, ...] | None:
        """The columns holding each row's box, as the footer names them
        (``bbox.xmin`` and so on), or None when the file has none."""
        names = self.footer["covering"]
        return None if names is None else tuple(names)

    def row_group_span(self, index: int) -> Span:
        """Where row group *index* lies: from its first column chunk's first
        page to the end of its last, as its footer says."""
        start, stop = self.footer["groups"][index]["span"]
        return Span(int(start), int(stop))

    def row_groups_meeting(self, box) -> list[int]:
        """The row groups whose box statistics meet *box*, as its footer
        gives them.

        A file with no box columns, or a group missing a statistic, cannot be
        narrowed: its every group is kept.
        """
        groups = self.footer["groups"]
        if self.covering() is None:
            return list(range(len(groups)))
        return [g for g, group in enumerate(groups) if group["box"] is None or boxes_meet(group["box"], box)]

    def planned_bytes(self, groups: Iterable[int]) -> int:
        return sum(len(self.row_group_span(g)) for g in groups)


__all__ = ["RemoteParquet", "Span", "boxes_meet", "MAX_FOOTER_BYTES"]

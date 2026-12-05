"""A public S3 bucket, or any endpoint that speaks S3's ListObjectsV2.

Listed with ``GET {base}/?list-type=2&prefix=...``, one page of up to 1000 keys
at a time, and the folders under a prefix, with the files beside them, with
``&delimiter=/``, for a template read a folder at a time; read with a plain GET
(with a ``Range`` header for a probe of a file's header). Every request goes
through the discovery transport, so the egress policy applies to each one,
redirects included. Anonymous access only: a bucket that needs a signed request
is not one this provider reads.

Where this deployment mounts the bucket (``application/bucket_mount_sources.py``,
which the discovery service hands this provider as *reads*), its files are
read in place, through the mount: :meth:`S3Storage.local_path` is the file in
the mount and :meth:`S3Storage.open` reads it there. Listings stay on HTTP.
"""

from __future__ import annotations

import io
import stat
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, ClassVar, Iterator
from urllib.parse import quote

from utk_curio.backend.app.common.egress_policy import on_base
from utk_curio.backend.app.common.safe_paths import is_within
from utk_curio.backend.app.discovery.domain.errors import (
    DownloadTooLarge,
    NoResults,
    ProviderError,
    ResourceNotFound,
)
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure.transport import (
    MAX_DISCOVERY_DOWNLOAD_BYTES,
    DiscoveryTransportError,
)
from utk_curio.backend.app.discovery.providers.storage_base import (
    FileEntry,
    ListingCut,
    is_skipped,
    validate_relpath,
)

_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"

#: Pages one listing reads at most, of up to 1000 keys each: past them it
#: stops, noted in ``S3Storage.cut_short``.
MAX_PAGES = 400

#: The parameters this provider reads: an area, for a GeoParquet table row.
PARAMETER_IDS = ("area",)


class S3Storage:
    type: ClassVar[str] = "s3"

    def __init__(self, manifest: DiscoverySourceManifest, transport, *, reads=None) -> None:
        self.manifest = manifest
        self.transport = transport
        self.base = manifest.provider.base_url
        self.prefix = str(manifest.provider.options.get("prefix") or "")
        #: How the bucket is read in place where this deployment mounts it
        #: (``bucket_mount_sources.BucketReads``: ``state()``, a
        #: ``SourceMount``, and ``forget(path)``); None reads every file over
        #: HTTP.
        self.reads = reads
        #: Each listing that stopped at :data:`MAX_PAGES` before its end, a
        #: file listing's or a folder listing's, so a scan says it was cut short.
        self.cut_short: list[ListingCut] = []

    # ── urls ───────────────────────────────────────────────────────────────

    def _list_url(self, prefix: str, token: str | None, *, delimiter: str | None = None) -> str:
        url = f"{self.base}/?list-type=2&max-keys=1000&prefix={quote(self.prefix + prefix, safe='')}"
        if delimiter:
            url += f"&delimiter={quote(delimiter, safe='')}"
        if token:
            url += f"&continuation-token={quote(token, safe='')}"
        return url

    def _pages(self, prefix: str, *, delimiter: str | None = None) -> Iterator[ET.Element]:
        """Each page of the listing under *prefix*, up to :data:`MAX_PAGES`;
        a listing that runs past them is noted in :attr:`cut_short`."""
        token = None
        for _page in range(MAX_PAGES):
            root = self._listing(self.transport.json_get(self._list_url(prefix, token, delimiter=delimiter)))
            yield root
            if (root.findtext(f"{_NS}IsTruncated") or "").lower() != "true":
                return
            token = root.findtext(f"{_NS}NextContinuationToken")
            if not token:
                return
        # The last page read names another: the listing stops short of the bucket.
        self.cut_short.append(ListingCut(prefix, MAX_PAGES))

    def _listing(self, body) -> ET.Element:
        """One page of a listing's answer, parsed, as every listing reads it."""
        try:
            return ET.fromstring(body if isinstance(body, str) else str(body))
        except ET.ParseError as exc:
            raise ProviderError(f"{self.manifest.name} answered a listing that is not XML") from exc

    def check(self) -> None:
        """A listing of one key under the source's prefix, read as every
        listing is: :class:`NoResults` when it holds no key,
        ``ProviderError`` when it is not a bucket listing."""
        url = f"{self.base}/?list-type=2&max-keys=1&prefix={quote(self.prefix, safe='')}"
        root = self._listing(self.transport.json_get(url))
        if root.tag != f"{_NS}ListBucketResult":
            raise ProviderError(f"{self.manifest.name} answered something other than a bucket listing")
        if not any(item.findtext(f"{_NS}Key") for item in root.iter(f"{_NS}Contents")):
            raise NoResults(f"{self.manifest.name} listed no file")

    def file_url(self, relpath: str) -> str:
        validate_relpath(relpath)
        url = f"{self.base}/{quote(self.prefix + relpath, safe='/')}"
        if not on_base(url, self.base):
            raise ResourceNotFound("not a file of this source")
        return url

    # ── the contract ───────────────────────────────────────────────────────

    def _files(self, root: ET.Element) -> Iterator[FileEntry]:
        """The files one page of a listing holds: its contents but folder
        markers, hidden and system names, and keys outside the source."""
        for item in root.iter(f"{_NS}Contents"):
            key = item.findtext(f"{_NS}Key") or ""
            if not key.startswith(self.prefix) or key.endswith("/"):
                continue
            relpath = key[len(self.prefix):]
            if not relpath or any(is_skipped(part) for part in relpath.split("/")):
                continue
            yield FileEntry(
                relpath=relpath,
                size=int(item.findtext(f"{_NS}Size") or 0),
                mtime=_timestamp(item.findtext(f"{_NS}LastModified")),
                etag=(item.findtext(f"{_NS}ETag") or "").strip('"') or None,
            )

    def scan(self, prefix: str = "") -> Iterator[FileEntry]:
        for root in self._pages(prefix):
            yield from self._files(root)

    def level(self, prefix: str = "") -> tuple[list[str], list[FileEntry]]:
        """What is right under *prefix*, which ``application/scan.py`` reads a
        template through a level at a time: the names of its folders, and the
        files beside them. One listing with a ``/`` delimiter holds both: its
        common prefixes are the folders, and its contents the files. Hidden
        and system names are left out, as :meth:`scan` leaves out the files
        under them."""
        start = self.prefix + prefix
        names: list[str] = []
        files: list[FileEntry] = []
        for root in self._pages(prefix, delimiter="/"):
            files.extend(self._files(root))
            for item in root.iter(f"{_NS}CommonPrefixes"):
                folder = item.findtext(f"{_NS}Prefix") or ""
                # A source's prefix may end partway through a name: the
                # folder's name, as its files' relpaths start, is what follows.
                name = folder[len(start):-1] if folder.startswith(start) and folder.endswith("/") else ""
                if name and "/" not in name and not is_skipped(name):
                    names.append(name)
        return names, files

    def open(self, relpath: str, *, byte_range: tuple[int, int] | None = None,
             max_bytes: int = MAX_DISCOVERY_DOWNLOAD_BYTES, ceiling: int | None = None) -> BinaryIO:
        local = self.local_path(relpath)
        if local is not None:
            return _read_local(local, relpath, byte_range=byte_range, max_bytes=min(max_bytes, ceiling or max_bytes))
        headers = None
        if byte_range is not None:
            start, end = byte_range
            headers = {"Range": f"bytes={max(0, start)}-{max(0, end - 1)}"}
            max_bytes = max(1, end - start)
        buffer = io.BytesIO()
        try:
            result = self.transport.download(
                self.file_url(relpath), buffer.write, max_bytes=max_bytes,
                headers=headers, ceiling=ceiling,
            )
        except DiscoveryTransportError as exc:
            raise ResourceNotFound(f"{relpath}: {exc}") from exc
        if not 200 <= result.status < 300:
            raise ResourceNotFound(f"{relpath}: {self.manifest.name} answered {result.status}")
        buffer.seek(0)
        return buffer

    def stream(self, relpath: str, sink, *, max_bytes: int, ceiling: int, progress=None):
        """Write one file straight to *sink*, for caching it to disk."""
        result = self.transport.download(
            self.file_url(relpath), sink, max_bytes=max_bytes, ceiling=ceiling, progress=progress,
        )
        if not 200 <= result.status < 300:
            raise ResourceNotFound(f"{relpath}: {self.manifest.name} answered {result.status}")
        return result

    def local_path(self, relpath: str) -> Path | None:
        """The file *relpath* in the bucket's mount, ``folder / (tail +
        relpath)``, when this deployment mounts the bucket: a regular file
        that lies inside the mount's folder once symlinks are resolved.

        A file not there may have been uploaded since rclone last listed its
        folder, so rclone is asked to forget that listing, and the file is
        looked for once more. None when the bucket is not mounted here
        (Cache files serves it then) and for a file the mount does not hold.
        """
        validate_relpath(relpath)
        if self.reads is None:
            return None
        found = self.reads.state()
        if found.state != "mounted" or found.folder is None:
            return None
        path_in_mount = found.tail + relpath
        local = _in_mount(Path(found.folder), path_in_mount)
        if local is None and self.reads.forget(path_in_mount):
            local = _in_mount(Path(found.folder), path_in_mount)
        return local


def _in_mount(folder: Path, path_in_mount: str) -> Path | None:
    """*path_in_mount* under the mount's *folder*: a regular file inside it
    once symlinks are resolved, or None."""
    try:
        root = folder.resolve(strict=True)
        resolved = folder.joinpath(*path_in_mount.split("/")).resolve(strict=True)
        if not is_within(resolved, root):
            return None
        mode = resolved.stat().st_mode
    except (OSError, RuntimeError):
        # Missing, a dead mount (ENOTCONN), a listing that failed, or a loop.
        return None
    return resolved if stat.S_ISREG(mode) else None


def _read_local(path: Path, relpath: str, *, byte_range: tuple[int, int] | None, max_bytes: int) -> BinaryIO:
    """A file read in place, as a folder's is: a range of it, or the whole
    file up to *max_bytes*, the bound its download over HTTP has."""
    if byte_range is not None:
        start, end = byte_range
        with path.open("rb") as handle:
            handle.seek(max(0, start))
            return io.BytesIO(handle.read(max(0, end - start)))
    size = path.stat().st_size
    if size > max_bytes:
        raise DownloadTooLarge(f"{relpath} is {size:,} bytes; the limit here is {max_bytes:,}")
    return path.open("rb")


def _timestamp(text: str | None) -> float:
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0

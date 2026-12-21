"""The ``request`` provider: sends the request a manifest describes, and keeps
the one file it answers.

A ``request`` source's resource holds its request (``domain/request_form.py``):
the URL is the source's ``baseUrl`` joined with the request's ``path``, held to
the base as every provider's URLs are (``assert_on_base``), and its query is
the manifest's names with a person's answers in their placeholders. It goes
through the source's transport, under the address policy, the source's key
when it sends one, and its byte bound (``capabilities.maxDownloadBytes``); one
add is one request, under the source's rate limit.

The answer must be what ``returns`` names, read from its first bytes rather
than its Content-Type: an ArcGIS image service answers an error with a 200,
a TIFF content type and a JSON body. Anything else is refused in the
service's own words: a JSON error's message and details, or the text of an
error page. The file lands in the Data Catalog as a collection of one raster,
as a bucket's rasters do, and a refused answer leaves no file behind.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app.datasets.domain.constants import TIFF_SIGNATURES
from utk_curio.backend.app.discovery.domain import request_form
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, ProviderError
from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
from utk_curio.backend.app.discovery.domain.resource import DiscoveryResource
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransportError
from utk_curio.backend.app.discovery.providers.autark_osm import Cancelled
from utk_curio.backend.app.discovery.providers.base import BaseProvider
from utk_curio.backend.app.discovery.providers.mapillary import DownloadedImage, ImageSet

#: How much of the answer's start is kept to read: what it is, and the words
#: of one that is not the file.
HEAD_BYTES = 64 * 1024

#: The most characters of a service's words a refusal repeats.
WORDS_CHARS = 300

#: For each format ``returns`` names: its first bytes, its extension, and
#: what a refusal calls it.
_SIGNATURES = {"geotiff": TIFF_SIGNATURES}
_EXTENSIONS = {"geotiff": "tif"}
_NAMED = {"geotiff": "a GeoTIFF"}

_TAG_RE = re.compile(r"<[^>]*>")
#: A page's style sheets and scripts, which say nothing to a person: each to
#: its closing tag, or to the end of the bytes read when they stop inside it.
_STYLE_OR_SCRIPT_RE = re.compile(r"<(style|script)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.IGNORECASE | re.DOTALL)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


class _NotTheFile(Exception):
    """An answer whose first bytes are not the file's, stopped once they are read."""


class RequestService(BaseProvider):
    """The ``request`` provider: declared resources in, one file each out."""

    type = "request"

    @property
    def attribution(self) -> str | None:
        """What a dataset's description says of where its file comes from:
        the source's license, as its manifest gives it, with no closing
        period, which the description adds."""
        return (self.manifest.license or "").strip().rstrip(".").rstrip() or None

    def rows(self) -> tuple[DiscoveryResource, ...]:
        return tuple(self.row(spec) for spec in self.manifest.resources)

    def row(self, spec: ResourceSpec) -> DiscoveryResource:
        return DiscoveryResource(
            source_id=self.manifest.id,
            resource_id=spec.id,
            name=spec.name,
            description=spec.description,
            publisher=self.manifest.publisher,
            formats=(spec.dataset_format,),
            kind=spec.kind,
        )

    def load(
        self,
        spec: ResourceSpec,
        values: dict[str, Any],
        out_dir: Path,
        *,
        stage: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> ImageSet:
        """Send *spec*'s request for *values*, the answers already checked,
        and keep its answer in *out_dir*: one image, refused when it is not
        what the request ``returns``."""
        request = spec.request
        if request is None:  # pragma: no cover - the manifest's check
            raise DiscoveryError(f"{spec.name} describes no request")
        asked = "its file"
        if request.sized:
            width, height = request_form.check_image_size(request, values, name=self.manifest.name)
            asked = f"a {width:,} by {height:,} image"
        url = self.assert_on_base(request_form.request_url(
            self.base, request, self.manifest.declared_parameters(spec.id), values,
        ))
        if cancelled is not None and cancelled():
            raise Cancelled()
        if stage is not None:
            stage(f"Asking {self.manifest.name} for {asked}…")
        relpath = f"{spec.id}.{_EXTENSIONS[request.returns]}"
        path = out_dir / relpath
        part = path.with_name(path.name + ".part")
        head = bytearray()
        digest = hashlib.sha256()
        try:
            with part.open("wb") as handle:

                def sink(chunk: bytes) -> None:
                    if cancelled is not None and cancelled():
                        raise Cancelled()
                    if len(head) < HEAD_BYTES:
                        head.extend(chunk[:HEAD_BYTES - len(head)])
                        if len(head) == HEAD_BYTES and not _starts_as(request.returns, head):
                            raise _NotTheFile()
                    digest.update(chunk)
                    handle.write(chunk)

                self.transport.download(url, sink, max_bytes=self.manifest.capabilities.max_download_bytes)
        except _NotTheFile:
            part.unlink(missing_ok=True)
            raise ProviderError(self._not_the_file(request.returns, head)) from None
        except DiscoveryTransportError as exc:
            part.unlink(missing_ok=True)
            words = service_words(head)
            if exc.portal_status is not None and words:
                raise ProviderError(f"{self.manifest.name} answered {exc.portal_status}: {words}") from exc
            raise
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if not _starts_as(request.returns, head):
            part.unlink(missing_ok=True)
            raise ProviderError(self._not_the_file(request.returns, head))
        part.replace(path)
        image = DownloadedImage(relpath=relpath, path=path, size=path.stat().st_size, image_id=digest.hexdigest())
        return ImageSet(images=[image], found=1)

    def _not_the_file(self, returns: str, head: bytearray) -> str:
        words = service_words(head)
        return f"{self.manifest.name} did not send {_NAMED[returns]}" + (f": {words}" if words else "")


def refuse_unplaced(name: str, rows: list[dict[str, Any]]) -> None:
    """Refuse the file a request source *name* answered when the read that
    describes it for the collection's index (``collection.probe``) found no
    coordinate system in it, as for a TIFF that names none, has no
    transform or cannot be opened: what ``returns`` names is a GeoTIFF,
    which a map places by its coordinate system."""
    if any(not row.get("crs") for row in rows):
        raise ProviderError(f"{name} sent a TIFF with no coordinate system, so no map can place it.")


def _starts_as(returns: str, head: bytearray) -> bool:
    """Whether *head*, an answer's first bytes, starts as *returns* does."""
    return bytes(head[:4]) in _SIGNATURES[returns]


def service_words(head: bytes | bytearray) -> str:
    """What an answer that is not the file says, read from its first bytes:
    a JSON error's message and details, the text of an XML or HTML page
    but its style sheets and scripts, or plain text, at most
    :data:`WORDS_CHARS` characters of it. Empty for bytes that are no text."""
    raw = bytes(head)
    if b"\x00" in raw[:1024]:
        return ""
    text = raw.decode("utf-8", "replace").strip().lstrip("﻿")
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except (ValueError, RecursionError):
            payload = None
        words = _error_words(payload)
        if words:
            return _cut(words)
    if text.startswith("<"):
        text = html.unescape(_TAG_RE.sub(" ", _STYLE_OR_SCRIPT_RE.sub(" ", text)))
    return _cut(text)


def _error_words(payload: object) -> str:
    """A JSON error's words: ArcGIS's ``{"error": {"message", "details"}}``,
    an ``error`` that is text, or a ``message``."""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, str):
        return error
    if isinstance(error, dict):
        details = error.get("details")
        said = [error.get("message"), *(details if isinstance(details, list) else [])]
        return " ".join(part for part in said if isinstance(part, str) and part.strip())
    message = payload.get("message")
    return message if isinstance(message, str) else ""


def _cut(text: str) -> str:
    words = " ".join(_CONTROL_RE.sub(" ", text).split())
    return words if len(words) <= WORDS_CHARS else words[:WORDS_CHARS - 1].rstrip() + "…"


__all__ = ["RequestService", "refuse_unplaced", "service_words"]

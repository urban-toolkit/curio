"""The ``request`` provider: a photo its service gives as map tiles.

A ``request`` source's resource holds the request that asks for one tile
(``domain/request_form.py``). This module says what such a source offers, the
address a tile is asked for at and the one a map asks for any tile at, both
held to the source's base as every provider's addresses are
(``assert_on_base``), and what of an answer is taken for a tile
(:func:`check_tile`). It sends nothing itself: adding the photo to the Data
Catalog asks its service for nothing.

An answer is told by its own bytes rather than its Content-Type: an ArcGIS
image service answers an error with a 200, a picture's content type and a JSON
body. One that is no tile is refused in the service's own words: a JSON
error's message and details, or the text of an error page. No picture is
decoded: its first bytes say what it is, and its header how large.
"""

from __future__ import annotations

import html
import json
import re

from utk_curio.backend.app.discovery.domain import request_form
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, ProviderError
from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
from utk_curio.backend.app.discovery.domain.resource import DiscoveryResource
from utk_curio.backend.app.discovery.providers.base import BaseProvider
from utk_curio.common.tile_grid import Tile
from utk_curio.sandbox.reads.media import sniff

#: How much of an answer that is no tile is read for its words.
HEAD_BYTES = 64 * 1024

#: The most characters of a service's words a refusal repeats.
WORDS_CHARS = 300

#: The most bytes a tile takes for each of its pixels.
MAX_BYTES_A_PIXEL = 4

#: The extension a tile is kept with, by what its first bytes say it is.
_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}

#: A tag. One that never closes ends at the next, so each is looked at once.
_TAG_RE = re.compile(r"<[^<>]*>")
#: A page's style sheets and scripts, which say nothing to a person: each to
#: its closing tag, or to the end of the bytes read when they stop inside it.
_STYLE_OR_SCRIPT_RE = re.compile(r"<(style|script)\b[^<>]*>.*?(?:</\1\s*>|\Z)", re.IGNORECASE | re.DOTALL)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


class RequestService(BaseProvider):
    """The ``request`` provider: the photos its source declares, and where each
    of their tiles is asked for."""

    type = "request"

    @property
    def attribution(self) -> str | None:
        """What a dataset's description says of where its photo comes from:
        the source's license, as its manifest gives it, with no closing
        period, which the description adds."""
        return (self.manifest.license or "").strip().rstrip(".").rstrip() or None

    def rows(self) -> tuple[DiscoveryResource, ...]:
        return tuple(self.row(spec) for spec in self.manifest.resources)

    def row(self, spec: ResourceSpec) -> DiscoveryResource:
        request = _request_of(spec)
        return DiscoveryResource(
            source_id=self.manifest.id,
            resource_id=spec.id,
            name=spec.name,
            description=spec.description,
            publisher=self.manifest.publisher,
            formats=(spec.dataset_format,),
            kind=spec.kind,
            returns=request.returns,
            bounds=request.tile.bounds,
        )

    def tile_address(self, spec: ResourceSpec, tile: Tile) -> str:
        """The address *tile* of the photo *spec* is asked for at, refused when
        it is not under the source's own base."""
        return self.assert_on_base(request_form.tile_address(self.base, _request_of(spec), tile))

    def map_address(self, spec: ResourceSpec) -> str:
        """The one address a map asks for any tile of the photo *spec* at, with
        the map's own placeholders in it, refused as :meth:`tile_address`'s is."""
        return self.assert_on_base(request_form.map_address(self.base, _request_of(spec)))


def _request_of(spec: ResourceSpec) -> request_form.RequestSpec:
    if spec.request is None:  # pragma: no cover - the manifest's check
        raise DiscoveryError(f"{spec.name} describes no request")
    return spec.request


class NoTile(ProviderError):
    """An answer that is no map tile. *words* say what the source sent instead,
    the service's own where it has any."""

    def __init__(self, source: str, words: str) -> None:
        super().__init__(f"{source} did not send a map tile: {words}")
        self.words = words


def check_tile(answer: bytes, *, size: int, source: str) -> str:
    """What the *answer* to a tile's request is kept as, ``jpg`` or ``png``:
    one picture of *size* by *size* pixels, of at most
    :data:`MAX_BYTES_A_PIXEL` bytes for each. Any other answer raises
    :class:`NoTile`, which names the *source* and says what it sent."""
    kind = sniff(answer)
    if kind not in _EXTENSIONS:
        words = service_words(answer[:HEAD_BYTES])
        raise NoTile(source, words or ("its answer is no JPEG or PNG" if answer else "its answer is empty"))
    most = MAX_BYTES_A_PIXEL * size * size
    if len(answer) > most:
        raise NoTile(source, f"its picture takes {len(answer):,} bytes, more than the {most:,} a tile may take")
    found = _picture_size(answer, kind)
    if found is None:
        raise NoTile(source, "its picture's header gives no size")
    if found != (size, size):
        raise NoTile(source, f"its picture is {found[0]:,} by {found[1]:,} pixels, not {size} by {size}")
    return _EXTENSIONS[kind]


def _picture_size(picture: bytes, kind: str) -> tuple[int, int] | None:
    """The width and height the header of a JPEG or a PNG gives, or None when
    it gives none."""
    if kind == "image/jpeg":
        from utk_curio.backend.app.discovery.application.media import jpeg_size

        return jpeg_size(picture)
    # A PNG starts with its signature of 8 bytes, then its header's length and
    # name, then the width and the height, 4 bytes each.
    if len(picture) < 24 or picture[8:16] != b"\x00\x00\x00\rIHDR":
        return None
    return int.from_bytes(picture[16:20], "big"), int.from_bytes(picture[20:24], "big")


def service_words(head: bytes | bytearray) -> str:
    """What an answer that is no tile says, read from its first bytes: a JSON
    error's message and details, the text of an XML or HTML page but its style
    sheets and scripts, or plain text, at most :data:`WORDS_CHARS` characters
    of it. Empty for bytes that are no text."""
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


__all__ = ["NoTile", "RequestService", "check_tile", "service_words"]

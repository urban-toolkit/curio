"""Provider-neutral shapes for what a portal holds.

Every provider translates its own vocabulary into these, so nothing above the
providers package knows the difference between a Socrata 4x4, a CKAN package
resource and a WFS feature type. That translation is the whole job of a
provider; adding one must not require a new field here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class DiscoveryResource:
    """One dataset on a portal, as a search result row."""

    source_id: str
    #: Provider-native, opaque above the provider that minted it, and always
    #: re-validated against that provider's ``resource_id_re`` before it is
    #: interpolated into a URL.
    resource_id: str
    name: str
    description: str = ""
    publisher: str = ""
    #: Formats this resource can be delivered in, already narrowed to what the
    #: source's manifest allows. Empty means "nothing we can ingest".
    formats: tuple[str, ...] = ()
    updated_at: str | None = None
    #: The portal's own page for this dataset, for a user who wants to read the
    #: documentation before downloading.
    landing_url: str | None = None
    #: Bytes, when the portal says. A hint, never trusted as a bound - the real
    #: cap is enforced against bytes actually written.
    size_hint: int | None = None
    #: Storage rows only: the resource's kind (``table``, ``rasters``, ...),
    #: how many files it covers, the values each captured field took, and a
    #: few of its files for a preview. None or empty for a portal's rows.
    kind: str | None = None
    file_count: int | None = None
    fields: tuple[dict[str, Any], ...] = ()
    samples: tuple[str, ...] = ()
    #: Which of the source's parameters an add of this row can take, by id.
    #: None means all of them. A Socrata dataset with no location column, for
    #: one, takes no area.
    parameter_ids: tuple[str, ...] | None = None
    #: An endpoint's rows only, a resource whose files its service is asked for
    #: as they are used: what its request answers with (``tiles``), and where
    #: it lies: west, south, east and north, in degrees. Adding one downloads
    #: nothing.
    returns: str | None = None
    bounds: tuple[float, float, float, float] | None = None


@dataclass(frozen=True)
class DiscoveryField:
    name: str
    type: str | None = None
    description: str = ""


@dataclass(frozen=True)
class DiscoveryResourceDetail:
    resource: DiscoveryResource
    fields: tuple[DiscoveryField, ...] = ()
    license: str = ""
    #: Anything provider-specific worth showing but not worth a column.
    extra: dict[str, Any] = field(default_factory=dict)
    #: Why the source has no download of the resource it describes, in the
    #: words a download of it would fail with, or None: ArcGIS Hub makes a
    #: file of a layer of a map or feature service alone.
    unavailable_reason: str | None = None


@dataclass(frozen=True)
class DownloadTarget:
    """Where the bytes are, and what we asked for.

    ``declared_format`` is the format we *requested*, which is the highest-trust
    input to format detection: we know what we asked for, whereas a
    ``Content-Type`` is only what the server chose to claim.
    """

    url: str
    declared_format: str | None = None
    filename_hint: str | None = None
    #: Extra request headers the provider needs. A credential is NEVER put here
    #: - the transport is the only code that materialises one, and it adds the
    #: header itself from ``credential_slot``.
    headers: dict[str, str] = field(default_factory=dict)
    #: A GeoParquet file read for this box, [west, south, east, north]: its
    #: footer, then only the row groups that meet the box. Never downloaded whole.
    area: tuple[float, float, float, float] | None = None
    #: For a file its portal makes on request, the portal's word on it: asked
    #: at ``url``, the first ask, then again (its argument True) until the
    #: file is made, it answers where the file is, or None while the portal
    #: makes it, and raises when the portal could not make it. The download
    #: asks it, with pauses, before it downloads anything
    #: (``acquire.DiscoveryAcquire``). None for a file that is there.
    made: Callable[[bool], str | None] | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class SearchQuery:
    text: str = ""
    fmt: str | None = None
    limit: int = 20
    cursor: str | None = None


@dataclass(frozen=True)
class SearchPage:
    resources: tuple[DiscoveryResource, ...] = ()
    next_cursor: str | None = None
    #: The portal's claimed total, when it offers one. Display only.
    total_hint: int | None = None
    truncated: bool = False

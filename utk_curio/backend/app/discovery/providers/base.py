"""The provider contract.

A provider translates one portal API into the neutral shapes in
``domain/resource.py``. Adding a portal family is one module plus one registry
entry - the manifest format, the roster, the routes and the UI do not change.

Two invariants every provider is held to, because they are what keeps a
hostile or merely broken portal response from steering a request:

1. A ``resource_id`` is validated against the provider's own
   ``resource_id_re`` BEFORE it is interpolated into any URL. Ids reach us
   from search results, from saved agent proposals and from URLs a user typed,
   so none of them is trusted.
2. Every URL a provider builds is on the manifest's ``provider.baseUrl``: the
   same scheme, host and port, with no user name, and a path under the base's,
   compared by their parts (``egress_policy.on_base``). Enforced centrally by
   :func:`assert_on_base`, the same check ``packages/builder/deps.py`` holds
   its registry's URLs to. Redirects OFF the base are still fine - CDN-hosted
   files are normal - and each hop is re-checked by the address policy.

A provider may also offer ``check()``: its cheapest real request, read by its
own parser, which returns when the answer reads and raises otherwise
(``NoResults`` when a request for one entry gets none). /monitor's status row
asks it every hour (``application/source_checks.py``); a source whose
provider has none is left out of the row. A storage provider (``s3``) and a
service (``overture``) offer it the same way.
"""

from __future__ import annotations

import re
from typing import ClassVar, Protocol
from urllib.parse import quote

from utk_curio.backend.app.common.egress_policy import on_base
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    ResourceNotFound,
)
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.domain.resource import (
    DownloadTarget,
    DiscoveryResourceDetail,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransport


class DiscoveryProvider(Protocol):
    type: ClassVar[str]
    resource_id_re: ClassVar[re.Pattern]

    def __init__(self, manifest: DiscoverySourceManifest, transport: DiscoveryTransport) -> None:
        """A provider for *manifest*'s source, asking its portal through *transport*."""

    def search(self, query: SearchQuery) -> SearchPage:
        """One page of the source's resources that match *query*."""

    def describe(self, resource_id: str) -> DiscoveryResourceDetail:
        """The details of the resource *resource_id*."""

    def download_url(
        self, resource_id: str, fmt: str | None, *, values: dict | None = None
    ) -> DownloadTarget:
        """*values* are the answers to the parameters the manifest declares, already
        checked; a provider reads only the ids it lists in ``PARAMETER_IDS``."""


class BaseProvider:
    """Shared plumbing. Subclasses implement the three verbs."""

    type: ClassVar[str] = ""
    resource_id_re: ClassVar[re.Pattern] = re.compile(r"^(?!)")  # matches nothing

    def __init__(self, manifest: DiscoverySourceManifest, transport: DiscoveryTransport) -> None:
        # Positional and required. A default here is how a test that forgot to
        # inject a fake quietly reaches a real portal instead of failing.
        self.manifest = manifest
        self.transport = transport

    # ── guards ─────────────────────────────────────────────────────────────

    def validate_resource_id(self, resource_id: str) -> str:
        if not isinstance(resource_id, str) or not self.resource_id_re.match(resource_id):
            raise ResourceNotFound(
                f"{resource_id!r} is not a valid {self.type} resource id"
            )
        return resource_id

    @property
    def base(self) -> str:
        return self.manifest.provider.base_url

    def assert_on_base(self, url: str) -> str:
        """Refuse a URL that is not on this source's base
        (``egress_policy.on_base``).

        A search response is remote data. Without this, a portal that returned
        a crafted ``url`` field could steer request CONSTRUCTION anywhere the
        address policy happens to allow - which is every public address.
        """
        if not self.base:
            raise CapabilityUnsupported(f"{self.manifest.id} declares no base URL")
        if not on_base(url, self.base):
            raise ResourceNotFound(
                f"{self.manifest.name} returned a URL outside its own site"
            )
        return url

    def allowed_formats(self, requested: str | None) -> tuple[str, ...]:
        allowed = tuple(self.manifest.capabilities.formats)
        if requested is None:
            return allowed
        fmt = requested.strip().lower()
        if fmt not in allowed:
            raise CapabilityUnsupported(
                f"{self.manifest.name} cannot deliver {fmt!r}; it offers "
                f"{', '.join(allowed) or 'nothing'}"
            )
        return (fmt,)

    def pick_format(self, requested: str | None) -> str:
        allowed = self.allowed_formats(requested)
        if not allowed:
            raise CapabilityUnsupported(f"{self.manifest.name} declares no usable format")
        return allowed[0]

    # ── helpers ────────────────────────────────────────────────────────────

    def option(self, key: str, default=None):
        return self.manifest.provider.options.get(key, default)

    @staticmethod
    def q(value: str) -> str:
        """Percent-encode a value for a query string or a path segment."""
        return quote(str(value), safe="")

    def unsupported(self, verb: str):
        return CapabilityUnsupported(f"{self.manifest.name} does not support {verb}")

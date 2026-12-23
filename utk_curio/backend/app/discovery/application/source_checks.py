"""The Discovery Catalog's part of /monitor's status row: which sources it
shows, and how each is checked.

The row's Discovery items come from the manifests Curio ships, one item per
host, so no source is named in code:

- a source whose every request needs an account's key, a source with no
  fixed host (Direct URL), a local folder and a source an operator added
  under ``.curio/discovery/`` are left out;
- a source on the host of one of Curio's own services joins that service's
  item (*core_hosts*): OpenStreetMap joins Overpass;
- of the rest, a source whose provider offers no ``check`` is left out;
- sources on one host share an item, named by the host; a host with one
  source takes the source's name.

Each item's check asks every source on its host its provider's ``check``
(``providers/base.py``), its cheapest real request read by its own parser,
each within its own deadline, and the item reads as the worst of them, so a
host of two sources is online only when both answer. A check asks through
:class:`MonitorTransport`: Curio's user agent on every request, and no
account's budget or rate limit, since no account asks. Its outcome is in the
codes of ``common/service_checks.py``, read from what failed by its kind and
the status it carries, never by its text.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import urlsplit

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import service_checks
from utk_curio.backend.app.common.service_checks import Outcome
from utk_curio.backend.app.discovery.application import places
from utk_curio.backend.app.discovery.domain.errors import NoResults, ProviderError
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure import storage
from utk_curio.backend.app.discovery.infrastructure.transport import (
    DiscoveryTransportError,
    HttpDiscoveryTransport,
    given,
)

log = logging.getLogger(__name__)


class MonitorTransport:
    """The transport a check asks through: *inner*'s, with Curio's user agent
    on every request that names none of its own, and no budget."""

    def __init__(self, inner) -> None:
        self.inner = inner

    @staticmethod
    def _headers(headers: dict | None) -> dict:
        return {"User-Agent": service_checks.USER_AGENT, **(headers or {})}

    def json_get(self, url, *, credential=None, headers=None):
        return self.inner.json_get(url, credential=credential, headers=self._headers(headers))

    def get_page(self, url, *, credential=None, headers=None):
        return self.inner.get_page(url, credential=credential, headers=self._headers(headers))

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None, ceiling=None,
                 before_body=None, deadline_s=None, own_host=False):
        return self.inner.download(
            url, sink, max_bytes=max_bytes, credential=credential, headers=self._headers(headers),
            progress=progress, ceiling=ceiling, before_body=before_body,
            **given(deadline_s=deadline_s, own_host=own_host),
        )


def network_transport() -> MonitorTransport:
    """The network, as a check asks it: the HTTP transport, under the full
    address policy, with no budget."""
    return MonitorTransport(HttpDiscoveryTransport())


@dataclass(frozen=True)
class SourceItem:
    """One Discovery item of the row: its host, the name it shows, and the
    shipped sources on the host."""

    host: str
    name: str
    sources: tuple[str, ...]
    manifests: tuple[DiscoverySourceManifest, ...] = field(repr=False, compare=False)


@dataclass(frozen=True)
class Roster:
    """What the shipped sources add to the row."""

    #: The names of the sources that join one of Curio's own services, by
    #: the service's id.
    joined: dict[str, tuple[str, ...]]
    #: The Discovery items, by name.
    items: tuple[SourceItem, ...]


def host_of(url: str) -> str:
    """*url*'s host, lowercase, or "" for none."""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def roster(manifests: Iterable[DiscoverySourceManifest], core_hosts: dict[str, str]) -> Roster:
    """The row's Discovery part from *manifests*, by the rules of the module
    docstring. *core_hosts* is the host of each of Curio's own services, by
    its id."""
    service_of = {host: service for service, host in core_hosts.items() if host}
    joined: dict[str, list[str]] = {}
    hosts: dict[str, list[DiscoverySourceManifest]] = {}
    for manifest in manifests:
        if not _shown(manifest):
            continue
        host = host_of(manifest.provider.base_url)
        if host in service_of:
            joined.setdefault(service_of[host], []).append(manifest.name)
        elif _check_of(manifest) is not None:
            hosts.setdefault(host, []).append(manifest)
    items = [
        SourceItem(
            host=host,
            name=listed[0].name if len(listed) == 1 else host,
            sources=tuple(manifest.name for manifest in listed),
            manifests=tuple(listed),
        )
        for host, listed in hosts.items()
    ]
    items.sort(key=lambda item: item.name.lower())
    return Roster(joined={service: tuple(names) for service, names in joined.items()}, items=tuple(items))


def _shown(manifest: DiscoverySourceManifest) -> bool:
    """Whether *manifest*'s source may be in the row at all: shipped, on a
    fixed host, not a local folder, and asked without an account's key."""
    return (
        manifest.origin == storage.SHIPPED
        and not manifest.auth.needs_token
        and not manifest.provider.root
        and bool(host_of(manifest.provider.base_url))
    )


def _check_of(manifest: DiscoverySourceManifest) -> Callable | None:
    """The ``check`` of the provider *manifest* names, or None."""
    from utk_curio.backend.app.discovery import providers

    for registry in (providers.PROVIDERS, providers.STORAGE_PROVIDERS, providers.SERVICE_PROVIDERS,
                     providers.MODEL_PROVIDERS):
        found = registry.get(manifest.provider.type)
        if found is not None:
            return getattr(found, "check", None)
    return None


def _provider(manifest: DiscoverySourceManifest, transport):
    """The provider of *manifest*'s source, asking through *transport*: built
    by its kind, as every registry :func:`_check_of` looks in."""
    from utk_curio.backend.app.discovery import providers

    kind = manifest.provider.type
    if kind in providers.SERVICE_PROVIDERS:
        return providers.build_service(manifest, transport)
    if kind in providers.STORAGE_PROVIDERS:
        return providers.build_storage(manifest, transport)
    if kind in providers.MODEL_PROVIDERS:
        return providers.build_model_provider(manifest, transport)
    return providers.build_provider(manifest, transport)


def check_item(item: SourceItem, transport, *, seconds: float = service_checks.CHECK_SECONDS) -> Outcome:
    """Every source of *item* checked through *transport*, each within
    *seconds*: the worst of their outcomes."""
    return service_checks.worst([_check_source(manifest, transport, seconds) for manifest in item.manifests])


def _check_source(manifest: DiscoverySourceManifest, transport, seconds: float) -> Outcome:
    try:
        provider = _provider(manifest, transport)
        with egress.deadline_of(seconds):
            provider.check()
    except Exception as exc:  # noqa: BLE001 - each failure is an outcome, read by its kind alone
        return outcome_of(exc)
    return service_checks.online()


def check_place_search(transport, *, seconds: float = service_checks.CHECK_SECONDS) -> Outcome:
    """Nominatim's status endpoint, asked through *transport* in the shared
    one-per-second slot (``places.check_status``)."""
    try:
        places.check_status(transport, seconds=seconds)
    except Exception as exc:  # noqa: BLE001 - each failure is an outcome, read by its kind alone
        return outcome_of(exc)
    return service_checks.online()


def overpass_status_url(base: str) -> str:
    """The status page of the Overpass instance at *base*: who is asking, and
    its rate limit, in a few lines of text."""
    return f"{base}/api/status"


def check_overpass(transport, *, base: str, seconds: float = service_checks.CHECK_SECONDS) -> Outcome:
    """The status page of the Overpass instance at *base*, the one Autark's
    OSM loads and the OpenStreetMap source ask, asked through *transport*
    within *seconds* and read by :func:`read_overpass_status`."""
    try:
        with egress.deadline_of(seconds):
            text = transport.get_page(overpass_status_url(base))[0]
        read_overpass_status(text)
    except Exception as exc:  # noqa: BLE001 - each failure is an outcome, read by its kind alone
        return outcome_of(exc)
    return service_checks.online()


def read_overpass_status(text) -> int:
    """The rate limit an Overpass status page names on its ``Rate limit:``
    line: how many queries at once it takes from this address. Raises
    ``ProviderError`` for a page with no such line."""
    for line in str(text or "").splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "Rate limit" and value.strip().isdigit():
            return int(value.strip())
    raise ProviderError("Overpass's status page names no rate limit")


def outcome_of(exc: BaseException) -> Outcome:
    """A check's failure as its outcome, read by the failure's kind and the
    status it carries, never by its text."""
    if isinstance(exc, NoResults):
        return service_checks.query_issue(service_checks.NO_RESULTS)
    if isinstance(exc, DiscoveryTransportError):
        if exc.portal_status is not None:
            return service_checks.offline(service_checks.HTTP_STATUS, http_status=exc.portal_status)
        if exc.timed_out or service_checks.timed_out(exc):
            return service_checks.offline(service_checks.TIMED_OUT)
        if exc.unanswered:
            return service_checks.offline(service_checks.NO_ANSWER)
        # A 2xx the transport would not read whole: past its bound.
        return service_checks.query_issue(service_checks.UNREADABLE)
    if isinstance(exc, egress.EgressDeadlinePassed):
        return service_checks.offline(service_checks.TIMED_OUT)
    if isinstance(exc, egress.EgressRefused):
        # The address policy refused the host: Curio cannot ask it.
        return service_checks.offline(service_checks.NO_ANSWER)
    if not isinstance(exc, ProviderError):
        # Its kind alone, never its text, which can name what it was reading.
        log.warning("A Discovery source's check failed with %s, read as an answer Curio cannot read",
                    type(exc).__name__)
    return service_checks.query_issue(service_checks.UNREADABLE)

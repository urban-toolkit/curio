"""Live search and describe, against one portal or across all of them.

The federated search is the useful behaviour and also the expensive one, so it
is bounded explicitly rather than left to chance:

- one request per searchable source, run concurrently, capped workers;
- **partial failure is a first-class result, never a 502.** One slow or broken
  portal must not make the whole search look broken. Every leg reports its own
  status and the rows that arrived are returned regardless;
- rows are interleaved round-robin across sources, so the first screen is not
  monopolised by whichever portal returned the most;
- the per-source rate limit applies to each leg independently, so a fan-out
  cannot be used to multiply one user's rate past a portal's bucket.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any, Callable

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    CredentialRequired,
    DiscoveryError,
    RateLimited,
)
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.domain.resource import SearchPage, SearchQuery
from utk_curio.backend.app.discovery.infrastructure import ratelimit
from utk_curio.backend.app.discovery.providers import build_provider

#: Enough to overlap five portals without opening a connection storm.
MAX_FANOUT_WORKERS = 4

#: What one leg of a fan-out may report. `unsupported` is not a failure: a
#: direct-link source has nothing to search and saying so is the right answer.
LEG_STATUSES = (
    "ok", "failed", "refused", "rate-limited", "unsupported", "needs-token", "scanning",
)


class DiscoveryBrowse:
    """Live portal access. Every method here makes outbound requests."""

    def __init__(
        self,
        *,
        user_key: str,
        transport_for: Callable[[DiscoverySourceManifest], Any],
        credential_for: Callable[[DiscoverySourceManifest], str | None] | None = None,
    ) -> None:
        self.user_key = user_key
        # Injected per manifest rather than one shared instance: a transport
        # may carry a per-source credential, and in tests it is the seam that
        # replaces the network entirely.
        self._transport_for = transport_for
        self._credential_for = credential_for or (lambda _m: None)

    # ── one source ─────────────────────────────────────────────────────────

    def _provider(self, manifest: DiscoverySourceManifest):
        auth = manifest.auth
        if auth.needs_token and not self._credential_for(manifest):
            raise CredentialRequired(
                f"{manifest.name} needs a {auth.secret_id} token before it can be used"
                + (f" - see {auth.help_url}" if auth.help_url else "")
            )
        return build_provider(manifest, self._transport_for(manifest))

    def _spend(self, manifest: DiscoverySourceManifest) -> None:
        ratelimit.limiter.check(self.user_key, manifest.dir_name, manifest.requests_per_minute)

    def search(self, manifest: DiscoverySourceManifest, query: SearchQuery) -> SearchPage:
        if not manifest.capabilities.search:
            raise CapabilityUnsupported(
                f"{manifest.name} has nothing to browse - it takes a direct link to a file"
            )
        self._spend(manifest)
        return self._provider(manifest).search(query)

    def describe(self, manifest: DiscoverySourceManifest, resource_id: str):
        self._spend(manifest)
        return self._provider(manifest).describe(resource_id)

    def download_target(
        self,
        manifest: DiscoverySourceManifest,
        resource_id: str,
        fmt: str | None,
        values: dict | None = None,
    ):
        """Where *resource_id*'s file is. A file its portal makes on request
        (``made``) spends the source's limit at each ask, as every other
        request to the portal does."""
        self._spend(manifest)
        target = self._provider(manifest).download_url(resource_id, fmt, values=values or {})
        if target.made is None:
            return target
        ask = target.made

        def _made(again: bool):
            self._spend(manifest)
            return ask(again)

        return replace(target, made=_made)

    # ── every source ───────────────────────────────────────────────────────

    def search_all(
        self,
        manifests: list[DiscoverySourceManifest],
        query: SearchQuery,
        *,
        extra_pages: list[SearchPage] | None = None,
    ) -> tuple[list, list[dict]]:
        """Fan out. Returns ``(interleaved rows, per-source statuses)``.

        *extra_pages* are rows answered without a request, a storage source's
        from its listing, interleaved with the portals' on the same terms.

        Never raises for a portal's sake. The only thing that can fail the
        whole call is something wrong with the request itself, and by this
        point that has already been validated.
        """
        legs: list[dict] = []
        searchable: list[DiscoverySourceManifest] = []
        for manifest in manifests:
            reason = self._why_not_searchable(manifest)
            if reason is not None:
                legs.append({"sourceId": manifest.id, **reason})
            else:
                searchable.append(manifest)

        pages: dict[str, SearchPage] = {}
        if searchable:
            # A per-source query: each leg asks for the full limit, and the
            # merge trims. Asking each for limit/N would mean a portal with one
            # good match could be crowded out by one with many mediocre ones.
            workers = min(MAX_FANOUT_WORKERS, len(searchable))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(self._leg, manifest, query): manifest
                    for manifest in searchable
                }
                for future, manifest in futures.items():
                    status, page = future.result()
                    legs.append({"sourceId": manifest.id, **status})
                    if page is not None:
                        pages[manifest.id] = page

        order = [m.id for m in searchable if m.id in pages]
        rows = _interleave([pages[sid] for sid in order] + list(extra_pages or []), query.limit)
        legs.sort(key=lambda leg: leg["sourceId"])
        return rows, legs

    def _why_not_searchable(self, manifest: DiscoverySourceManifest) -> dict | None:
        if not manifest.capabilities.search:
            return {"status": "unsupported", "detail": "this source has nothing to browse"}
        if manifest.auth.needs_token and not self._credential_for(manifest):
            return {
                "status": "needs-token",
                "detail": f"add a {manifest.auth.secret_id} token to search this source",
            }
        return None

    def _leg(self, manifest: DiscoverySourceManifest, query: SearchQuery):
        """One portal's leg of a fan-out. Converts every failure into a status.

        Deliberately broad: a provider bug, a portal returning HTML, a DNS
        failure and a policy refusal are all "this leg did not answer", and the
        other portals' rows are still worth showing. The detail carries what
        happened so the UI can say which portal and why.
        """
        try:
            self._spend(manifest)
            page = self._provider(manifest).search(query)
            return {"status": "ok", "count": len(page.resources)}, page
        except RateLimited as exc:
            return {"status": "rate-limited", "detail": str(exc)}, None
        except CredentialRequired as exc:
            return {"status": "needs-token", "detail": str(exc)}, None
        except CapabilityUnsupported as exc:
            return {"status": "unsupported", "detail": str(exc)}, None
        except egress.EgressRefused as exc:
            return {"status": "refused", "detail": str(exc)[:200]}, None
        except DiscoveryError as exc:
            return {"status": "failed", "detail": str(exc)[:200]}, None
        except Exception as exc:  # noqa: BLE001 - one leg must not fail the request
            return {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"[:200]}, None


def _interleave(pages: list[SearchPage], limit: int) -> list:
    """Round-robin across sources, preserving each source's own ranking.

    A portal that returns forty rows should not fill the first screen while one
    that returned three perfect matches sits below the fold.
    """
    lists = [list(page.resources) for page in pages]
    out = []
    index = 0
    while len(out) < limit and any(index < len(rows) for rows in lists):
        for rows in lists:
            if index < len(rows):
                out.append(rows[index])
                if len(out) >= limit:
                    break
        index += 1
    return out

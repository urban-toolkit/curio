"""Place search for the area field: a name in, boxes and OSM area names out.

Every source that takes an ``area`` shares this one search, so a place is
found the same way whichever source asks; OpenStreetMap also measures named
areas with it before loading them (``named_areas_box``). It is Nominatim,
OpenStreetMap's geocoder, reached through the Discovery Catalog's transport and
so through the egress policy, with the usage policy Nominatim asks of every client: a named
User-Agent, at most one request a second from this server, and answers kept
rather than asked for again.

The area field's searches go to the home process of a start of several
backend processes, but an agent's download of a named area runs in its
dataflow's process, so the next free second is the start's, kept for all of
them (``common/shared_budgets.py``). Each process keeps the answers it was
given.

Each answer gives what both forms of an area need:

- ``box``: ``[west, south, east, north]`` in WGS84, for a box;
- ``name`` and ``boundary``: the place's own OSM name, in the local language
  (Köln, where the English ``label`` says Cologne), and whether it is an
  administrative boundary, which is what a named area must be.
"""

from __future__ import annotations

import threading
import time
from typing import Any
from urllib.parse import quote

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import shared_budgets
from utk_curio.backend.app.discovery.domain.errors import ProviderError
from utk_curio.common import json_text

NOMINATIM = "https://nominatim.openstreetmap.org"
USER_AGENT = "Curio Discovery Catalog (https://curio.urbantk.org)"

MAX_QUERY_LENGTH = 200
MAX_RESULTS = 8
#: Nominatim's own rule: no more than one request a second from one client.
MIN_INTERVAL_S = 1.0
CACHE_TTL_S = 24 * 60 * 60
CACHE_ENTRIES = 256

#: Guards the cache and the next free slot. Held for neither the wait nor the
#: request, so a cached place is answered while another search waits.
_lock = threading.Lock()
#: When the next request may leave.
_next_slot = 0.0
#: When the next request may leave, in a start of several backend processes.
_PACE = shared_budgets.State("nominatim")
_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def search_url(query: str) -> str:
    """The search, with each place's own OSM names (``namedetails``), since
    ``name`` follows the request's language."""
    return f"{NOMINATIM}/search?format=jsonv2&limit={MAX_RESULTS}&namedetails=1&q={quote(query, safe='')}"


def search_places(transport, query: str) -> list[dict[str, Any]]:
    """Places matching *query*, best first. Raises ``ProviderError`` when
    Nominatim cannot be read."""
    text = " ".join(str(query or "").split())[:MAX_QUERY_LENGTH]
    if not text:
        return []
    key = text.lower()
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit is not None and now - hit[0] < CACHE_TTL_S:
            return hit[1]
        slot = _take_slot()
    wait = slot - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    payload = transport.json_get(
        search_url(text),
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
    )
    places = _rows(payload)
    with _lock:
        if len(_cache) >= CACHE_ENTRIES:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (time.monotonic(), places)
    return places


def named_areas_box(transport, names: dict[str, Any]) -> list[float] | None:
    """The box around the boundaries *names* asks for, or None when the place
    search finds none of them.

    Each area is searched as the named-areas field searches it, ``"<area>,
    <place>"``, so an answer the field already had is not asked for again.
    Every boundary with exactly that OSM name counts, since the loader takes
    every relation of that name inside the place. A name with no boundary here
    is left to the loader, which refuses it by name.
    """
    scope = names["geocodeArea"]
    boxes = [
        place["box"]
        for area in names["areas"]
        for place in search_places(transport, f"{area}, {scope}")
        if place["boundary"] and place["name"] == area
    ]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def status_url() -> str:
    """Nominatim's health endpoint, the one its documentation names for a
    client that checks it is up."""
    return f"{NOMINATIM}/status?format=json"


def check_status(transport, *, seconds: float) -> None:
    """Whether Nominatim answers its status endpoint, for /monitor's status
    row: one request in the shared one-per-second slot (:func:`_take_slot`),
    with the User-Agent its usage policy asks for, never a search, and within
    *seconds* from when its slot comes. Returns when the answer says Nominatim
    is fine (``status`` 0); raises ``ProviderError`` for an answer that does
    not say so, and what the transport raises."""
    with _lock:
        slot = _take_slot()
    wait = slot - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    with egress.deadline_of(seconds):
        payload = transport.json_get(status_url(), headers={"User-Agent": USER_AGENT})
    if isinstance(payload, (str, bytes)):
        try:
            payload = json_text.loads(payload)
        except ValueError as exc:
            raise ProviderError("Nominatim's status did not answer with JSON") from exc
    status = payload.get("status") if isinstance(payload, dict) else None
    if isinstance(status, bool) or status != 0:
        raise ProviderError("Nominatim's status does not say it is fine")


def reset() -> None:
    """Forget the cache and the next slot: for tests."""
    global _next_slot
    with _lock:
        _cache.clear()
        _next_slot = 0.0
        _PACE.clear()


def _take_slot() -> float:
    """When this search's request may leave: a second after the one before.

    Called with ``_lock`` held, so two searches never take the same second;
    the caller waits for its slot after letting go of the lock. In a start of
    several processes, the second before is the start's: its state is held
    while the slot is taken, so no two processes take one second either.
    """
    global _next_slot
    if shared_budgets.across_processes():
        with _PACE.held() as pace:
            kept = pace.get("next")
            slot = max(time.monotonic(), float(kept) if isinstance(kept, (int, float)) else 0.0)
            pace["next"] = slot + MIN_INTERVAL_S
        return slot
    slot = max(time.monotonic(), _next_slot)
    _next_slot = slot + MIN_INTERVAL_S
    return slot


def _rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, (str, bytes)):
        try:
            payload = json_text.loads(payload)
        except ValueError as exc:
            raise ProviderError("the place search did not answer with JSON") from exc
    if not isinstance(payload, list):
        raise ProviderError("the place search did not answer with a list")
    out = []
    for entry in payload[:MAX_RESULTS]:
        if not isinstance(entry, dict):
            continue
        box = _box(entry.get("boundingbox"))
        if box is None:
            continue
        label = str(entry.get("display_name") or "")[:300]
        # OpenStreetMap's ``name`` tag, which a named area is matched against.
        details = entry.get("namedetails") if isinstance(entry.get("namedetails"), dict) else {}
        name = str(details.get("name") or entry.get("name") or label.split(",")[0]).strip()[:120]
        if not name:
            continue
        out.append({
            "name": name,
            "label": label or name,
            "box": box,
            "kind": f"{entry.get('category') or ''}/{entry.get('type') or ''}".strip("/"),
            # A named area in OSM is an administrative boundary relation.
            "boundary": entry.get("category") == "boundary" and entry.get("osm_type") == "relation",
        })
    return out


def _box(raw: Any) -> list[float] | None:
    """Nominatim's ``[south, north, west, east]`` as ``[west, south, east, north]``."""
    try:
        south, north, west, east = (float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        return None
    return [round(west, 6), round(south, 6), round(east, 6), round(north, 6)]

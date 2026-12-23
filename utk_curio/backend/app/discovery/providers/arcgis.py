"""ArcGIS Hub Open Data: the public feature layers cities, counties and
agencies publish through ArcGIS.

ArcGIS Hub lists *items* in its OGC Search API (``/api/search/v1``, as Esri's
own client asks it: hub.js ``hubSearchItemsHelpers``). A feature service is
one item however many layers it holds, and a file is made of one layer. So a
resource id names a layer, ``<item>_<n>``, or an item, ``<item>``, which is
downloaded as the one layer it holds:

- A search lists feature services, one row each. A row's id names the layer
  when the item's address does. When the service holds several layers, the
  row's description says to search for the item's id.
- A search for an item, by its id or by a link that holds it, lists the
  item's layers, one row each (:meth:`ArcgisProvider._item_and_layers`).
- A download of an item with several layers is refused, in the words its
  description gives for it (:func:`no_export`). The first of them need not be
  the one looked for, and many a service numbers none of its layers 0.

Map services are left out of a search: most do not say whether they hold
several layers, and an empty search of both kinds answered with basemaps
alone, which hold nothing to download (12-23). One is still described and
downloaded by its id. The API gives no columns of a layer and no size of its
file, so a description has neither.

Downloads go through ArcGIS Hub's own export rather than the underlying
FeatureServer, because the export is what produces a single complete file;
querying a FeatureServer directly means paging and stitching, which is a
different feature.

ArcGIS Hub makes that file on request, through its Download API, as Esri's own
client asks it (hub.js, ``fetchHubApiDownloadFile.ts``):
``/api/download/v1/items/<item>/<format>?redirect=false&layers=<layer>``
answers where the file stands, Pending while ArcGIS Hub makes it, asked again
with ``trackCacheUpdate=true``, and then where it is (``resultUrl``), which is
what is downloaded (:meth:`ArcgisProvider.download_url`, ``made``). The
Download API makes the file of a layer of a map or feature service alone
(hub.js ``canUseHubDownloadSystem.ts`` and ``canUseCreateReplica.ts``), so an
item of any other kind is described as one with no download
(:func:`no_export`).

The Download API keeps most files on ArcGIS Hub's own site, and some on the
layer's own service: an ArcGIS Online feature service keeps the files its
createReplica makes under it (``.../FeatureServer/replicafilescache/...``),
which is where one layer in three of the dev check of 11-30 had its file. So
a file is taken on the source's base or on the layer's own service, as the
item's metadata on that base names it (:meth:`ArcgisProvider._taken`), and
nowhere else.

Esri switched off ArcGIS Hub's older API, ``/api/v3``, which answers 410
(12-23). Only the files the Download API makes are still under it, at
``/api/v3/datasets/<id>/downloads/data``, an address its answer gives:
nothing here asks the older API for anything else.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone

from utk_curio.backend.app.common.egress_policy import on_base, split_unambiguous, url_host
from utk_curio.backend.app.discovery.domain.errors import NoResults, ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.resource import (
    DownloadTarget,
    DiscoveryResource,
    DiscoveryResourceDetail,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.providers.base import BaseProvider

#: An ArcGIS item id is 32 hex characters; a resource id may append the number
#: of one of the item's layers (``<itemId>_<n>``).
RESOURCE_ID_RE = re.compile(r"^[0-9a-f]{32}(?:_\d{1,4})?$")

#: The links ``recognize`` takes: hub.arcgis.com's, those of the search API and
#: of the older API of any ArcGIS Hub site, and an item's page on ArcGIS
#: Online; but none to a file (``_FILE_RE``).
_URL_RE = re.compile(r"(?:hub\.arcgis\.com|/api/(?:v3/datasets|search/v1/collections)|arcgis\.com/home/item)", re.I)
#: A link to a file ArcGIS Hub makes: its Download API's, or the address that
#: API gives the file. It is read as a link to any file is, probed itself: its
#: item's metadata does not say what kind of file it is, nor that it is there.
_FILE_RE = re.compile(r"/api/(?:download|v3/datasets/[^/?#]+/downloads)/", re.I)
_ITEM_PAGE_RE = re.compile(r"arcgis\.com/home/item", re.I)
_ITEM_RE = re.compile(r"\b([0-9a-f]{32})(?:_(\d{1,4}))?\b")
#: Of the links ``recognize`` takes, those the item's metadata stands for in
#: ``verify.py``: the search API's, which answer with it. Any other is probed
#: itself: a page, such as a dataset's ``/about`` or an item's
#: ``home/item.html``, and a link of the older API, which answers 410 however
#: well its item is.
DATA_LINK_RE = re.compile(r"/api/search/", re.I)

#: Where the search API is on every ArcGIS Hub site.
_COLLECTIONS = "/api/search/v1/collections"

#: The most items one search asks for. ArcGIS Hub sends each with its whole
#: description and license, and no parameter of its search leaves them out, so
#: a page is what fits the transport's 1 MiB ``MAX_METADATA_BYTES``: of the 322
#: feature services read on 12-23, the 20 heaviest are 587 KB together, and the
#: 50 heaviest 990 KB. A search never asks for the layers (``fields=layers``),
#: which come with the whole metadata of each service: "SVI 2020 tract", the
#: search that once failed for its size (#967), is 960 KB with them for 20.
MAX_ROWS = 20

#: How far into a search ArcGIS Hub goes, and the most matches it counts.
_WINDOW = 10_000

_EXT = {"geojson": "geojson", "csv": "csv"}

#: The formats ArcGIS Hub's Download API makes in WGS 84 alone, for which its
#: ask names that spatial reference, as Esri's client does.
_WGS84_ONLY = frozenset({"geojson", "kml"})

#: What a Download API answer's ``status`` says when it could not make the
#: file (hub.js ``toDownloadOperationStatus``): it says so with a 200.
_NOT_MADE = frozenset({"Failed", "CompletedWithErrors"})

#: The services ArcGIS Hub's Download API makes a file of (hub.js
#: ``isMapOrFeatureServerUrl``).
_SERVICE_RE = re.compile(r"/(map|feature)server", re.I)

#: The address of one layer of such a service.
_LAYER_RE = re.compile(r"/(?:map|feature)server/(\d{1,4})/?(?:\?|$)", re.I)

#: The kinds of layer a file is made of: not a group of layers, say, or a
#: raster. A service's list of tables names no kind.
_LAYER_KINDS = frozenset({"Feature Layer", "Table", None})

#: A segment of a layer's path that names its map or feature service
#: (:func:`service_root`).
_SERVICE_SEGMENT_RE = re.compile(r"(?:map|feature)server", re.I)


#: The verify.py refinement contract: what this family is called, and how
#: the text of its metadata reads as a document (JSON).
PROVIDER_TYPE = "arcgis"
metadata_document = json.loads


def recognize(url: str) -> str | None:
    if not isinstance(url, str) or not _URL_RE.search(url) or _FILE_RE.search(url):
        return None
    match = _ITEM_RE.search(url)
    if not match:
        return None
    return f"{match.group(1)}_{match.group(2)}" if match.group(2) else match.group(1)


def search_url(site: str, limit: int, start: int, text: str = "") -> str:
    """The search of the ArcGIS Hub site *site* for the feature services that
    match *text*: *limit* of them, from the *start*-th on, counted from 1."""
    url = f"{site}{_COLLECTIONS}/dataset/items?limit={limit}&startindex={start}&type=Feature%20Service"
    return f"{url}&q={BaseProvider.q(text)}" if text else url


def layers_url(site: str, item_id: str) -> str:
    """The item *item_id* on the ArcGIS Hub site *site*, with the layers of
    its service: an answer that lists the one item, or none."""
    return f"{site}{_COLLECTIONS}/all/items?recordId={item_id}&fields=layers"


def item_url(site: str, resource_id: str) -> str:
    """Where the ArcGIS Hub site *site* describes the item of *resource_id*.
    It describes no layer apart: it answers 404 to a layer's id, as to an
    item the site does not hold."""
    return f"{site}{_COLLECTIONS}/all/items/{resource_id.partition('_')[0]}"


def metadata_url(url: str, resource_id: str) -> str | None:
    """Where the item the link *url* names is described: on the link's own
    site, or, for an item's page on ArcGIS Online, which has no such API, on
    hub.arcgis.com, whose catalog holds every public item."""
    host = re.match(r"^(https?://[^/]+)", url or "")
    if host is None:
        return None
    return item_url("https://hub.arcgis.com" if _ITEM_PAGE_RE.search(url) else host.group(1), resource_id)


def metadata_evidence(payload: dict) -> dict:
    out: dict = {"provider": "arcgis"}
    item = payload.get("properties") if isinstance(payload, dict) else None
    if isinstance(item, dict):
        out["datasetName"] = _name(item.get("title"))[:120]
    return out


class ArcgisProvider(BaseProvider):
    type = "arcgis"
    resource_id_re = RESOURCE_ID_RE

    def _items_of(self, payload) -> list:
        """The items of a search's answer, as :meth:`search` and :meth:`check`
        read them."""
        items = payload.get("features") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ProviderError(f"{self.manifest.name} returned no dataset list")
        return items

    def check(self) -> None:
        """The search for one feature service, asked and read as
        :meth:`search` asks and reads it: :class:`NoResults` when it holds
        none, ``ProviderError`` when its item is not one this provider can
        offer."""
        items = self._items_of(_json(self.transport.json_get(search_url(self.base, 1, 1))))
        if not items:
            raise NoResults(f"{self.manifest.name} listed no dataset")
        if self._row(items[0]) is None:
            raise ProviderError(f"{self.manifest.name} listed a dataset with no id this provider reads")

    def search(self, query: SearchQuery) -> SearchPage:
        """A page of the feature services that match the text, whose cursor is
        the place of the next page's first; or, for a text that holds an
        item's id, all the layers of that item. Either asks ArcGIS Hub once."""
        text = query.text.strip()
        named = _ITEM_RE.search(text)
        if named:
            item, layers = self._item_and_layers(named.group(1))
            listed = tuple(
                self._layer(item, layers, number) for number in layers if named.group(2) in (None, number)
            )
            return SearchPage(resources=listed, total_hint=len(listed))

        limit = max(1, min(int(query.limit or MAX_ROWS), MAX_ROWS))
        start = _start(query.cursor)
        payload = _json(self.transport.json_get(search_url(self.base, limit, start, text)))
        items = self._items_of(payload)
        following = start + limit
        more = len(items) >= limit and following - 1 + limit <= _WINDOW
        matched = payload.get("numberMatched")
        return SearchPage(
            resources=tuple(row for row in map(self._row, items) if row is not None),
            next_cursor=str(following) if more else None,
            total_hint=matched if isinstance(matched, int) and matched < _WINDOW else None,
        )

    def _row(self, entry) -> DiscoveryResource | None:
        """The row of *entry*, an item of a search's answer: the layer its
        address names, or the service, of whose layers the answer says no more
        than that there are several."""
        item = _item(entry)
        number = _layer_named(item)
        resource_id = f"{item['id']}_{number}" if number else item["id"]
        if not RESOURCE_ID_RE.match(resource_id):
            return None
        several = not number and "Multilayer" in (item.get("typeKeywords") or [])
        return self._resource(
            item, resource_id,
            lead=f"Holds several layers, each a download of its own: search for {item['id']} to list them."
            if several else "",
        )

    def _layer(self, item: dict, layers: dict[str, str], number: str) -> DiscoveryResource:
        """The layer *number* of *item*: named as the item when the item holds
        no other, else by its own name, with the item's in its description."""
        resource_id = f"{item['id']}_{number}"
        if len(layers) < 2:
            return self._resource(item, resource_id)
        return self._resource(item, resource_id, name=layers[number], lead=f"A layer of {_title(item)}.")

    def _resource(self, item: dict, resource_id: str, *, name: str = "", lead: str = "") -> DiscoveryResource:
        """What the row and the description of *resource_id* say: its *item*'s
        words, after *lead*."""
        about = _plain_text(str(item.get("description") or item.get("snippet") or ""))
        return DiscoveryResource(
            source_id=self.manifest.id,
            resource_id=resource_id,
            name=name or _title(item),
            description=f"{lead} {about}".strip()[:600],
            # The organization, when the item names one. Its owner is an
            # account, whose name is often a person's mail address.
            publisher=str(item.get("source") or item.get("owner") or self.manifest.publisher),
            formats=tuple(self.manifest.capabilities.formats),
            updated_at=_date(item.get("modified")),
            landing_url=f"{self.base}/datasets/{resource_id}",
        )

    def _item_and_layers(self, item_id: str) -> tuple[dict, dict[str, str]]:
        """The item *item_id* and the layers ArcGIS Hub reads from its
        service, by their numbers (:func:`_layers`), from one request; both
        empty when ArcGIS Hub holds no such item."""
        asked = self.assert_on_base(layers_url(self.base, item_id))
        items = map(_item, self._items_of(_json(self.transport.json_get(asked))))
        item = next((item for item in items if item["id"] == item_id), {})
        return item, _layers(item)

    def describe(self, resource_id: str) -> DiscoveryResourceDetail:
        resource_id = self.validate_resource_id(resource_id)
        item_id, _, number = resource_id.partition("_")
        item, layers = self._item_and_layers(item_id)
        if not item or (number and layers and number not in layers):
            raise ResourceNotFound(f"{resource_id} is not on {self.manifest.name}")
        return DiscoveryResourceDetail(
            resource=self._layer(item, layers, number) if number else self._resource(item, item_id),
            license=_license(item),
            unavailable_reason=no_export(item, layers, number),
        )

    def download_url(self, resource_id: str, fmt: str | None, *, values: dict | None = None) -> DownloadTarget:
        """The export ArcGIS Hub makes of the layer *resource_id* in *fmt*: the
        Download API's first ask, which names the file nothing yet, and
        ``made``, which asks it until the file is made (the module's
        docstring). It makes no request itself for an id that names its layer.
        For an item's own id it asks for the item's layers, once, and raises
        when there is no one layer to make a file of (:func:`no_export`)."""
        resource_id = self.validate_resource_id(resource_id)
        chosen = self.pick_format(fmt)
        ext = _EXT.get(chosen)
        if ext is None:
            raise self.unsupported(f"{chosen} export")
        item_id, _, number = resource_id.partition("_")
        service = None
        if not number:
            item, layers = self._item_and_layers(item_id)
            refused = no_export(item, layers) if item else f"{resource_id} is not on {self.manifest.name}"
            if refused:
                raise ResourceNotFound(refused)
            number, service = next(iter(layers)), _address(item)
        asked = self.assert_on_base(
            f"{self.base}{self.option('downloadPath', '/api/download/v1/items')}/{item_id}/{ext}"
            f"?redirect=false&layers={number}"
            + ("&spatialRefId=4326" if ext in _WGS84_ONLY else "")
        )
        return DownloadTarget(
            url=asked, declared_format=chosen, filename_hint=f"{resource_id}.{ext}",
            made=lambda again: self._made(asked, again, resource_id, service),
        )

    def _made(self, asked: str, again: bool, resource_id: str, service: str | None) -> str | None:
        """Where the file ArcGIS Hub's Download API was *asked* for, of the
        layer *resource_id*, is, once it is made, else None while it makes
        it; each ask after the first (*again*) follows the making as Esri's
        client does (``trackCacheUpdate``). The answer's status and address
        decide, as they do for Esri's client, whatever its code (202 while
        Pending). Raises when ArcGIS Hub says it could not make the file, and
        for an address Curio does not download from (:meth:`_taken`)."""
        answer = _json(self.transport.json_get(f"{asked}&trackCacheUpdate=true" if again else asked))
        if not isinstance(answer, dict):
            raise ProviderError(f"{self.manifest.name} did not say where its file stands")
        status = str(answer.get("status") or "")
        if status in _NOT_MADE:
            said = str(answer.get("message") or "").strip().rstrip(".")
            raise ProviderError(f"{self.manifest.name} could not make the file ({said or status})")
        where = answer.get("resultUrl")
        return self._taken(where, resource_id, service) if isinstance(where, str) and where else None

    def _taken(self, where: str, resource_id: str, service: str | None) -> str:
        """*where*, the address the Download API gave the file it made of the
        layer *resource_id*, when Curio downloads from it: on the source's
        base, or else on the layer's own service (:func:`service_root`), at
        *service*, the address its item's metadata on the base names, asked
        for only then when it is not known yet. Both are compared as every URL
        is compared with a base (``egress_policy.on_base``), so a file of
        another service or another organization on the same ArcGIS Online host,
        which many share, is not taken. The download then passes the address
        policy as every download does. Raises otherwise, saying what Curio
        refused."""
        if on_base(where, self.base):
            return where
        own = service_root(self._service_address(resource_id) if service is None else service)
        if own is not None and on_base(where, own):
            return where
        host = url_host(where)
        raise ResourceNotFound(
            f"Curio refused to download the file {self.manifest.name} made: it is "
            f"{f'on {host}' if host else 'at an address with no single reading'}, and Curio downloads such a file "
            f"only from {url_host(self.base) or self.base} or from the layer's own service"
        )

    def _service_address(self, resource_id: str) -> str:
        """The address ArcGIS Hub's metadata of the item of *resource_id*
        names, its map or feature service's; empty when it names none."""
        asked = self.assert_on_base(item_url(self.base, resource_id))
        return _address(_item(_json(self.transport.json_get(asked))))


def service_root(url: str) -> str | None:
    """The map or feature service the layer's *url* names, as a base an
    address is held to (``egress_policy.on_base``): its scheme, host and
    port, and its path up to the segment that names the service,
    ``FeatureServer`` or ``MapServer``, with nothing after. None for a URL
    that names no such service by a segment of its path, that is not https,
    or that has no single reading."""
    parts = split_unambiguous(url)
    if parts is None or parts.scheme != "https" or not parts.hostname:
        return None
    segments = parts.path.split("/")
    at = next((index for index, segment in enumerate(segments) if _SERVICE_SEGMENT_RE.fullmatch(segment)), None)
    return None if at is None else f"{parts.scheme}://{parts.netloc}{'/'.join(segments[:at + 1])}"


def no_export(item: dict, layers: dict[str, str], number: str = "") -> str | None:
    """Why ArcGIS Hub makes no file of *item*, or of its layer *number*, or
    None: its Download API makes one of a layer of a map or feature service
    alone (hub.js ``canUseHubDownloadSystem.ts``), so the item's address is
    such a service's, and the item holds one layer when the id names none."""
    name = _title(item)
    if not _SERVICE_RE.search(_address(item)):
        kind = str(item.get("type") or "").strip()
        what = f"{'an' if kind[:1].lower() in 'aeiou' else 'a'} {kind}" if kind else "no layer"
        return f"ArcGIS Hub makes a file of a layer of a map or feature service alone, and {name} is {what}"
    if number or len(layers) == 1:
        return None
    if not layers:
        return f"ArcGIS Hub reads no layer of {name} now, so it makes no file of it"
    return (
        f"{name} holds {len(layers)} layers, and ArcGIS Hub makes a file of one at a time: "
        f"search for {item['id']} to list them"
    )


def _item(entry) -> dict:
    """What an *entry* of an answer says of its item, with the item's ``id``."""
    entry = entry if isinstance(entry, dict) else {}
    said = entry.get("properties")
    return {**(said if isinstance(said, dict) else {}), "id": str(entry.get("id") or "")}


def _title(item: dict) -> str:
    return _name(item.get("title") or item.get("name")) or item["id"]


def _name(said) -> str:
    """An item's or a layer's name as ArcGIS Hub's own pages write it, a space
    for each underscore: ``SVI2020_US_tract`` is "SVI2020 US tract"."""
    return " ".join(str(said or "").replace("_", " ").split())


def _address(item: dict) -> str:
    return str(item.get("url") or "").strip()


def _layer_named(item: dict) -> str:
    """The number of the layer *item*'s address names; empty when it names
    none."""
    named = _LAYER_RE.search(_address(item))
    return named.group(1) if named else ""


def _layers(item: dict) -> dict[str, str]:
    """The layers and the tables of *item*'s service a file is made of, as
    ArcGIS Hub read them: their names, by their numbers. An item whose address
    names a layer is that layer alone."""
    server = item.get("server")
    tables = server.get("tables") if isinstance(server, dict) else None
    found = {
        str(layer["id"]): _name(layer.get("name"))
        for layer in [*(item.get("layers") or []), *(tables or [])]
        if isinstance(layer, dict) and layer.get("type") in _LAYER_KINDS
        and RESOURCE_ID_RE.match(f"{item.get('id')}_{layer.get('id')}")
    }
    named = _layer_named(item)
    return {named: found.get(named, "")} if named else found


def _license(item: dict) -> str:
    """The license ArcGIS Hub reads in the item's own words: its name, such as
    ``CC-BY-4.0``, ``custom`` for one it does not know, or ``none``."""
    read = item.get("structuredLicense")
    return str((read.get("type") if isinstance(read, dict) else None) or item.get("license") or "")


def _plain_text(markup: str) -> str:
    """ArcGIS descriptions are HTML. The card renders text, so a description
    full of markup would otherwise read as tag soup."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def _date(modified) -> str | None:
    """*modified*, which ArcGIS Hub counts in milliseconds, as an ISO time,
    as the other portals give theirs."""
    try:
        return datetime.fromtimestamp(modified / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _json(body):
    if isinstance(body, (dict, list)):
        return body
    try:
        return json.loads(body)
    except (TypeError, ValueError) as exc:
        raise ProviderError("the portal did not answer with JSON") from exc


def _start(cursor: str | None) -> int:
    try:
        return max(1, int(cursor))
    except (TypeError, ValueError):
        return 1

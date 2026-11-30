"""ArcGIS Hub Open Data: the public feature layers cities, counties and
agencies publish through ArcGIS.

ArcGIS Hub's v3 API is JSON:API shaped - ``data[]`` of
``{id, type, attributes}`` - which is why the parsing here looks different
from Socrata's and CKAN's even though the job is the same.

Downloads go through ArcGIS Hub's own export rather than the underlying
FeatureServer, because the export is what produces a single complete file;
querying a FeatureServer directly means paging and stitching, which is a
different feature.

ArcGIS Hub makes that file on request, through its Download API, as Esri's own
client asks it (hub.js, ``fetchHubApiDownloadFile.ts``):
``/api/download/v1/items/<item>/<format>?redirect=false&layers=<layer>``
answers where the file stands, Pending while ArcGIS Hub makes it, asked again
with ``trackCacheUpdate=true``, and then where it is (``resultUrl``), which is
what is downloaded (:meth:`ArcgisProvider.download_url`, ``made``). The file
``/api/v3/datasets/<id>/downloads/data`` serves is only one the Download API
made: asked there first, a layer's file answered 404 (dev, 11-28). The
Download API makes the file of a layer of a map or feature service alone
(hub.js ``canUseHubDownloadSystem.ts`` and ``canUseCreateReplica.ts``), so an
item of any other kind is described as one with no download
(:func:`no_export`).
"""

from __future__ import annotations

import json
import re

from utk_curio.backend.app.discovery.domain.errors import ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.resource import (
    DownloadTarget,
    DiscoveryField,
    DiscoveryResource,
    DiscoveryResourceDetail,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.providers.base import BaseProvider

#: An ArcGIS item id is 32 hex characters; an ArcGIS Hub dataset id may append
#: a layer index (``<itemId>_<n>``) when one item publishes several layers.
RESOURCE_ID_RE = re.compile(r"^[0-9a-f]{32}(?:_\d{1,4})?$")

_URL_RE = re.compile(r"(?:hub\.arcgis\.com|/api/v3/datasets|arcgis\.com/home/item)", re.I)
_ITEM_RE = re.compile(r"\b([0-9a-f]{32})(?:_(\d{1,4}))?\b")
#: Of the links ``recognize`` takes, the ones that answer with the dataset or
#: its metadata (ArcGIS Hub's v3 API and its downloads), which the v3 metadata
#: stands for in ``verify.py``; any other, such as a dataset's ``/about`` page
#: or an item's ``home/item.html``, is a page, probed itself.
DATA_LINK_RE = re.compile(r"/api/(?:v3|download)/", re.I)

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

#: The attributes a search row is built from (``_row``), asked for by name.
#: Unasked, hub.arcgis.com's v3 search sends every attribute of every row, and
#: for a layer with many columns that is its whole field list, field
#: statistics, layer definition and metadata: "SVI 2020 tract" at the UI's 20
#: rows came to 2.7 MB, past the transport's 1 MiB ``MAX_METADATA_BYTES``, and
#: the search failed (#967). Asked for these five (a JSON:API sparse
#: fieldset), the same search is 46 KB. ``describe`` still asks for them all.
SEARCH_FIELDS = ("name", "description", "owner", "orgName", "modified")


#: The verify.py refinement contract: what this family is called, and
#: whether its metadata is text rather than JSON.
PROVIDER_TYPE = "arcgis"
EVIDENCE_TAKES_TEXT = False


def recognize(url: str) -> str | None:
    if not isinstance(url, str) or not _URL_RE.search(url):
        return None
    match = _ITEM_RE.search(url)
    if not match:
        return None
    return f"{match.group(1)}_{match.group(2)}" if match.group(2) else match.group(1)


def metadata_url(url: str, resource_id: str) -> str | None:
    host = re.match(r"^(https?://[^/]+)", url or "")
    return f"{host.group(1)}/api/v3/datasets/{resource_id}" if host else None


def metadata_evidence(payload: dict) -> dict:
    out: dict = {"provider": "arcgis"}
    if not isinstance(payload, dict):
        return out
    data = payload.get("data")
    if isinstance(data, list):
        out["rows"] = len(data)
        return out
    attributes = (data or {}).get("attributes") if isinstance(data, dict) else None
    if isinstance(attributes, dict):
        out["datasetName"] = str(attributes.get("name") or "")[:120]
        out["columns"] = [
            str(f.get("name") or "")[:60]
            for f in (attributes.get("fields") or [])[:12]
            if isinstance(f, dict)
        ]
    return out


class ArcgisProvider(BaseProvider):
    type = "arcgis"
    resource_id_re = RESOURCE_ID_RE

    @property
    def api(self) -> str:
        return f"{self.base}{self.option('apiPath', '/api/v3/datasets')}"

    def search(self, query: SearchQuery) -> SearchPage:
        limit = max(1, min(int(query.limit or 20), 50))
        page = _page(query.cursor)
        url = f"{self.api}?page[size]={limit}&page[number]={page}"
        if query.text.strip():
            url += f"&q={self.q(query.text.strip())}"
        url += f"&fields[datasets]={','.join(SEARCH_FIELDS)}"
        payload = _json(self.transport.json_get(url))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ProviderError(f"{self.manifest.name} returned no dataset list")

        rows = []
        for entry in data:
            row = self._row(entry)
            if row is not None:
                rows.append(row)
        total = ((payload.get("meta") or {}).get("stats") or {}).get("totalCount")
        return SearchPage(
            resources=tuple(rows),
            next_cursor=str(page + 1) if len(data) >= limit else None,
            total_hint=int(total) if isinstance(total, int) else None,
        )

    def _row(self, entry) -> DiscoveryResource | None:
        if not isinstance(entry, dict):
            return None
        resource_id = str(entry.get("id") or "")
        if not RESOURCE_ID_RE.match(resource_id):
            return None
        attributes = entry.get("attributes") or {}
        return DiscoveryResource(
            source_id=self.manifest.id,
            resource_id=resource_id,
            name=str(attributes.get("name") or resource_id),
            description=_strip_html(str(attributes.get("description") or ""))[:600],
            publisher=str(
                attributes.get("owner") or attributes.get("orgName") or self.manifest.publisher
            ),
            formats=tuple(self.manifest.capabilities.formats),
            updated_at=str(attributes.get("modified") or "") or None,
            landing_url=f"{self.base}/datasets/{resource_id}",
        )

    def describe(self, resource_id: str) -> DiscoveryResourceDetail:
        resource_id = self.validate_resource_id(resource_id)
        payload = _json(self.transport.json_get(f"{self.api}/{resource_id}"))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ResourceNotFound(f"{resource_id} is not on {self.manifest.name}")
        attributes = data.get("attributes") or {}
        fields = tuple(
            DiscoveryField(
                name=str(f.get("name") or ""),
                type=str(f.get("type") or "") or None,
                description=str(f.get("alias") or ""),
            )
            for f in (attributes.get("fields") or [])
            if isinstance(f, dict) and f.get("name")
        )
        name = str(attributes.get("name") or resource_id)
        return DiscoveryResourceDetail(
            resource=DiscoveryResource(
                source_id=self.manifest.id,
                resource_id=resource_id,
                name=name,
                description=_strip_html(str(attributes.get("description") or ""))[:600],
                publisher=str(attributes.get("owner") or self.manifest.publisher),
                formats=tuple(self.manifest.capabilities.formats),
                updated_at=str(attributes.get("modified") or "") or None,
                landing_url=f"{self.base}/datasets/{resource_id}",
                size_hint=_int_or_none(attributes.get("size")),
            ),
            fields=fields,
            license=str(attributes.get("license") or ""),
            unavailable_reason=no_export(resource_id, name, attributes),
        )

    def download_url(self, resource_id: str, fmt: str | None, *, values: dict | None = None) -> DownloadTarget:
        """The export ArcGIS Hub makes of the layer *resource_id* in *fmt*: the
        Download API's first ask, which names the file nothing yet, and
        ``made``, which asks it until the file is made (the module's
        docstring). It makes no request itself. An id with no layer of its
        own names its item's first."""
        resource_id = self.validate_resource_id(resource_id)
        chosen = self.pick_format(fmt)
        ext = _EXT.get(chosen)
        if ext is None:
            raise self.unsupported(f"{chosen} export")
        item_and_layer = resource_id.partition("_")
        asked = (
            f"{self.base}{self.option('downloadPath', '/api/download/v1/items')}/{item_and_layer[0]}/{ext}"
            f"?redirect=false&layers={item_and_layer[2] or 0}"
            + ("&spatialRefId=4326" if ext in _WGS84_ONLY else "")
        )
        asked = self.assert_on_base(asked)
        return DownloadTarget(
            url=asked, declared_format=chosen, filename_hint=f"{resource_id}.{ext}",
            made=lambda again: self._made(asked, again),
        )

    def _made(self, asked: str, again: bool) -> str | None:
        """Where the file ArcGIS Hub's Download API was *asked* for is, once
        it is made, else None while it makes it; each ask after the first
        (*again*) follows the making as Esri's client does
        (``trackCacheUpdate``). The answer's status and address decide, as
        they do for Esri's client, whatever its code (202 while Pending).
        Raises when ArcGIS Hub says it could not make the file, and for an
        address off its own site."""
        answer = _json(self.transport.json_get(f"{asked}&trackCacheUpdate=true" if again else asked))
        if not isinstance(answer, dict):
            raise ProviderError(f"{self.manifest.name} did not say where its file stands")
        status = str(answer.get("status") or "")
        if status in _NOT_MADE:
            said = str(answer.get("message") or "").strip().rstrip(".")
            raise ProviderError(f"{self.manifest.name} could not make the file ({said or status})")
        where = answer.get("resultUrl")
        return self.assert_on_base(str(where)) if isinstance(where, str) and where else None


def no_export(resource_id: str, name: str, attributes: dict) -> str | None:
    """Why ArcGIS Hub makes no file of the item it describes with
    *attributes*, or None: its Download API makes one of a layer of a map or
    feature service alone (hub.js ``canUseHubDownloadSystem.ts``), so the
    item's service is one (``url``), and the item is one of its layers, by
    its id or by its ``layer``."""
    service = str(attributes.get("url") or "")
    layered = "_" in resource_id or isinstance(attributes.get("layer"), dict)
    if _SERVICE_RE.search(service) and layered:
        return None
    kind = str(attributes.get("type") or attributes.get("hubType") or "").strip()
    what = f"{'an' if kind[:1].lower() in 'aeiou' else 'a'} {kind}" if kind else "no layer"
    return f"ArcGIS Hub makes a file of a layer of a map or feature service alone, and {name} is {what}"


def _strip_html(text: str) -> str:
    """ArcGIS descriptions are HTML. The card renders text, so a description
    full of markup would otherwise read as tag soup."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def _json(body):
    if isinstance(body, (dict, list)):
        return body
    try:
        return json.loads(body)
    except (TypeError, ValueError) as exc:
        raise ProviderError("the portal did not answer with JSON") from exc


def _page(cursor: str | None) -> int:
    try:
        return max(1, int(cursor))
    except (TypeError, ValueError):
        return 1


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

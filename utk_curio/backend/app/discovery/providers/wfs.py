"""OGC WFS: GeoServer and MapServer, which is what most municipal geospatial
portals outside the US run.

Added for GeoSampa (São Paulo's Mapa Digital), and worth far more than one
portal for that reason. There is no bespoke API to reverse-engineer here: WFS
is a standard, so one connector reaches every server that speaks it.

    search      GetCapabilities once, then filter and rank the feature-type
                list locally, by ``domain/text_match.py``'s rule
    describe    DescribeFeatureType, plus the bbox and CRS from capabilities
    download    GetFeature with outputFormat=application/json
    check       GetCapabilities for its service section, for /monitor's
                status row

**Capabilities is a catalogue, not a query**, which is why it is the one
response this package caches. It lists every published layer, changes only when
an operator publishes one, and is large - GeoSampa's is 425 KB across 483
feature types. Re-fetching it per keystroke would be absurd. A short TTL rather
than permanent caching is what keeps a newly published layer discoverable.

The cache also makes a WFS source nearly free inside a federated fan-out: a
warm search issues no request at all.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

from utk_curio.backend.app.discovery.domain import text_match
from utk_curio.backend.app.discovery.domain.errors import NoResults, ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.resource import (
    DownloadTarget,
    DiscoveryField,
    DiscoveryResource,
    DiscoveryResourceDetail,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.providers.base import BaseProvider

#: A qualified type name: ``workspace:layer``.
RESOURCE_ID_RE = re.compile(r"^[A-Za-z][\w-]{0,63}:[A-Za-z][\w.-]{0,127}$")

_URL_RE = re.compile(r"[?&]service=wfs\b", re.IGNORECASE)
#: Every link ``recognize`` takes is the service's own endpoint, whose
#: capabilities document ``verify.py`` reads as its metadata.
DATA_LINK_RE = _URL_RE

#: Long enough that a search session costs one fetch; short enough that a layer
#: published this morning is findable this afternoon.
CAPABILITIES_TTL_S = 15 * 60


#: The verify.py refinement contract: what this family is called, and how
#: the text of its metadata reads as a document (:func:`metadata_document`).
PROVIDER_TYPE = "wfs"


def recognize(url: str) -> str | None:
    if not isinstance(url, str):
        return None
    return url if _URL_RE.search(url) else None


def metadata_url(url: str, _resource_id: str) -> str | None:
    """Point a WFS URL at its capabilities document."""
    if not isinstance(url, str):
        return None
    base = url.split("?")[0]
    return f"{base}?service=WFS&request=GetCapabilities&version=2.0.0"


def metadata_document(text: str) -> list[str]:
    """The names of the feature types a capabilities document lists, as its
    XML reads them: the one provider whose metadata is XML. ``verify.py``
    redacts them before :func:`metadata_evidence` makes its evidence of
    them; raises :class:`ProviderError` for a document that is not one."""
    return [t["name"] for t in _parse_capabilities(text if isinstance(text, str) else "")]


def metadata_evidence(names: list) -> dict:
    """Evidence from a capabilities document's feature type names
    (:func:`metadata_document`)."""
    return {"provider": "wfs", "columns": list(names[:12]), "rows": len(names)}


class WfsProvider(BaseProvider):
    type = "wfs"
    resource_id_re = RESOURCE_ID_RE

    #: Keyed by base URL, so two sources pointing at the same server share it.
    _cache: dict[str, tuple[float, list[dict]]] = {}

    @property
    def version(self) -> str:
        return str(self.option("version", "2.0.0"))

    @property
    def output_format(self) -> str:
        return str(self.option("outputFormat", "application/json"))

    def capabilities_url(self) -> str:
        return f"{self.base}?service=WFS&request=GetCapabilities&version={self.version}"

    def feature_types(self) -> list[dict]:
        cached = self._cache.get(self.base)
        now = time.monotonic()
        if cached and now - cached[0] < CAPABILITIES_TTL_S:
            return cached[1]
        body = self.transport.json_get(self.capabilities_url())
        types = _parse_capabilities(body if isinstance(body, str) else str(body))
        self._cache[self.base] = (now, types)
        return types

    @classmethod
    def clear_cache(cls) -> None:
        """For tests, and for an operator who just published a layer."""
        cls._cache.clear()

    def check(self) -> None:
        """GetCapabilities for the service section alone (``sections``), so a
        server that honours it sends a few hundred bytes, not the catalogue.
        Either answer reads: the short document, a capabilities document
        that holds its ``ServiceIdentification``, or the whole one, whose
        feature types are read as :meth:`search` reads them, at least one of
        them (:class:`NoResults` for none). Never cached: the cache holds the
        whole list alone (:meth:`feature_types`)."""
        body = self.transport.json_get(f"{self.capabilities_url()}&sections=ServiceIdentification")
        root = _capabilities_root(body if isinstance(body, str) else str(body))
        if not _local(root.tag).endswith("Capabilities"):
            raise ProviderError("the server answered with something other than its capabilities")
        lists = [node for node in root.iter() if _local(node.tag) == "FeatureTypeList"]
        if lists:
            if not any(_local(node.tag) == "FeatureType" for listed in lists for node in listed.iter()):
                raise NoResults("the server's capabilities list no feature type")
            _feature_types_of(root)
            return
        if not any(_local(node.tag) == "ServiceIdentification" for node in root.iter()):
            raise ProviderError("the server's capabilities hold neither its service section nor its feature types")

    def search(self, query: SearchQuery) -> SearchPage:
        limit = max(1, min(int(query.limit or 20), 50))
        offset = _offset(query.cursor)
        # A layer whose name the provider would refuse is never offered. It is
        # left out before the page is cut, so a page is full and the count and
        # the cursor are of layers it can offer.
        types = [t for t in self.feature_types() if RESOURCE_ID_RE.match(t["name"])]
        words = text_match.query_words(query.text)
        if words:
            types = text_match.rank(
                (t for t in types if text_match.matches_folded(t["haystack"], words)),
                words,
                head=lambda t: t["head"],
                name=lambda t: t["name"],
            )
        window = types[offset : offset + limit]
        rows = tuple(
            DiscoveryResource(
                source_id=self.manifest.id,
                resource_id=t["name"],
                name=t["title"] or t["name"],
                description=t["abstract"],
                publisher=self.manifest.publisher,
                formats=tuple(self.manifest.capabilities.formats),
                landing_url=self.manifest.homepage,
            )
            for t in window
        )
        return SearchPage(
            resources=rows,
            next_cursor=str(offset + limit) if offset + limit < len(types) else None,
            total_hint=len(types),
        )

    def describe(self, resource_id: str) -> DiscoveryResourceDetail:
        resource_id = self.validate_resource_id(resource_id)
        match = next((t for t in self.feature_types() if t["name"] == resource_id), None)
        if match is None:
            raise ResourceNotFound(f"{resource_id} is not published by {self.manifest.name}")
        url = (
            f"{self.base}?service=WFS&request=DescribeFeatureType"
            f"&version={self.version}&typeName={self.q(resource_id)}"
        )
        # Best-effort: a server that refuses DescribeFeatureType still gives a
        # usable card from capabilities, so a failure here costs the field list
        # rather than the whole result.
        try:
            fields = _parse_describe(self.transport.json_get(url))
        except (ProviderError, Exception):  # noqa: B014 - intent is "anything"
            fields = ()
        return DiscoveryResourceDetail(
            resource=DiscoveryResource(
                source_id=self.manifest.id,
                resource_id=resource_id,
                name=match["title"] or resource_id,
                description=match["abstract"],
                publisher=self.manifest.publisher,
                formats=tuple(self.manifest.capabilities.formats),
                landing_url=self.manifest.homepage,
            ),
            fields=fields,
            license=self.manifest.license,
            extra={"crs": match["crs"], "bbox": match["bbox"]} if match["bbox"] else {},
        )

    def download_url(self, resource_id: str, fmt: str | None, *, values: dict | None = None) -> DownloadTarget:
        resource_id = self.validate_resource_id(resource_id)
        chosen = self.pick_format(fmt)
        if chosen != "geojson":
            raise self.unsupported(f"{chosen} export")
        url = (
            f"{self.base}?service=WFS&request=GetFeature"
            f"&version={self.version}&typeName={self.q(resource_id)}"
            f"&outputFormat={self.q(self.output_format)}&srsName=EPSG:4326"
        )
        area = (values or {}).get("area")
        if area:
            url += f"&bbox={self.q(_wfs_bbox(area['box'], self.version))}"
        url = self.assert_on_base(url)
        return DownloadTarget(
            url=url,
            declared_format="geojson",
            filename_hint=f"{resource_id.replace(':', '_')}.geojson",
        )


#: The parameters this provider reads.
PARAMETER_IDS = ("area",)


def _wfs_bbox(box: list[float], version: str) -> str:
    """The GetFeature ``bbox`` for a WGS84 box.

    WFS 1.1 and 2.0 read EPSG:4326 latitude first when the CRS is named by its
    URN; 1.0 reads it longitude first and takes no CRS in the value.
    """
    west, south, east, north = box
    if version.startswith("1.0"):
        return f"{west},{south},{east},{north}"
    return f"{south},{west},{north},{east},urn:ogc:def:crs:EPSG::4326"


def _parse_capabilities(xml_text: str) -> list[dict]:
    return _feature_types_of(_capabilities_root(xml_text))


def _capabilities_root(xml_text: str):
    """The root element of a capabilities document, as every reader of one
    parses it."""
    try:
        return ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ProviderError(f"the server's capabilities document is not XML: {exc}") from exc


def _local(tag: str) -> str:
    """An element's name without its namespace."""
    return tag.rsplit("}", 1)[-1]


def _feature_types_of(root) -> list[dict]:
    """The feature types a capabilities document's *root* lists, with the
    fields a search ranks them by; raises :class:`ProviderError` for none."""
    out = []
    # Namespace-agnostic: WFS 1.1 and 2.0 differ in namespace but not in the
    # element names that matter, and some servers answer with neither.
    for node in root.iter():
        if not node.tag.endswith("}FeatureType") and node.tag != "FeatureType":
            continue
        name = _text(node, "Name")
        if not name:
            continue
        title = _text(node, "Title")
        abstract = _text(node, "Abstract")
        keywords = " ".join(
            (child.text or "").strip()
            for child in node.iter()
            if child.tag.endswith("Keyword")
        )
        out.append(
            {
                "name": name,
                "title": title,
                "abstract": abstract,
                "crs": _text(node, "DefaultCRS") or _text(node, "DefaultSRS"),
                "bbox": _bbox(node),
                # Folded once here rather than on every search of the cached list.
                "haystack": text_match.fold(" ".join([name, title, abstract, keywords])),
                "head": text_match.fold(f"{name} {title}"),
            }
        )
    if not out:
        raise ProviderError("the server published no feature types")
    return out


def _parse_describe(xml_text) -> tuple[DiscoveryField, ...]:
    root = ET.fromstring(xml_text if isinstance(xml_text, str) else str(xml_text))
    fields = []
    for node in root.iter():
        if not node.tag.endswith("}element") and node.tag != "element":
            continue
        name = node.get("name")
        if not name:
            continue
        kind = (node.get("type") or "").split(":")[-1] or None
        fields.append(DiscoveryField(name=name, type=kind))
    return tuple(fields)


def _text(node, local: str) -> str:
    for child in node:
        if child.tag.endswith("}" + local) or child.tag == local:
            return (child.text or "").strip()
    return ""


def _bbox(node) -> list[float] | None:
    lower = upper = None
    for child in node.iter():
        if child.tag.endswith("LowerCorner"):
            lower = (child.text or "").split()
        elif child.tag.endswith("UpperCorner"):
            upper = (child.text or "").split()
    if not lower or not upper or len(lower) < 2 or len(upper) < 2:
        return None
    try:
        return [float(lower[0]), float(lower[1]), float(upper[0]), float(upper[1])]
    except ValueError:
        return None


def _offset(cursor: str | None) -> int:
    try:
        return max(0, int(cursor))
    except (TypeError, ValueError):
        return 0

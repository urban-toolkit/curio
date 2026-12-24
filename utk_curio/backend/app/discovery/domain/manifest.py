"""The Discovery Catalog source manifest: reader, validator and serialiser.

A source manifest describes a *portal* or a *storage* location, not a dataset.
It says who publishes it, what software it runs, whether it needs a token, and
what it is allowed to hand us. A portal's datasets are discovered live. A
storage source (a folder, an S3 bucket, a Hugging Face repo) declares how its
files are organized in ``resources``, the way a portal manifest declares its
endpoints: each resource is a path template whose captures become columns.

Hand-rolled validation rather than pydantic, matching
``datasets/domain/manifest.py`` - the two manifests should be read and
extended the same way. Unlike that one there IS a JSON Schema
(``docs/schemas/discovery-source.v1.json``), because these are authored by a
human: the Node and Agent catalogs ship schemas for the same reason, and
``tests/test_discovery/test_schema_matches_validator.py`` keeps the two from
drifting apart.

The formats a manifest declares are an upper bound that is intersected with
the Data Catalog's own ``SUPPORTED_FORMATS`` at acquire time, so a manifest
can narrow what may be ingested but never widen it.
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain import request_form
from utk_curio.backend.app.discovery.domain.limits import max_download_bytes
from utk_curio.backend.app.discovery.domain.source_id import SourceId
from utk_curio.backend.app.discovery.domain.templates import (
    CAPTURE_NAME_RE,
    RESERVED_NAMES,
    TABLE_RESERVED_NAMES,
    Template,
    TemplateError,
    compile_template,
)
from utk_curio.common.tile_files import MOST_A_RUN
from utk_curio.sandbox.reads import json_rows
from utk_curio.sandbox.util.collections import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS

#: Portals: a query API whose datasets are discovered live.
PORTAL_PROVIDER_TYPES = ("socrata", "ckan", "arcgis", "wfs", "direct")

#: Storage: files listed and read in place, organized by ``resources``.
STORAGE_PROVIDER_TYPES = ("folder", "s3", "huggingface")

#: Services: told where and what, they answer with one download. Nothing to
#: browse, so their ``resources`` are declared, like storage's, with no path.
#: A ``request`` source's resource is a photo its service gives as map tiles:
#: it describes the request that asks for one (``domain/request_form.py``), so
#: a service of that kind needs no code.
SERVICE_PROVIDER_TYPES = ("autark-osm", "mapillary", "google-streetview", "overture", "request")

#: Models: searched like a portal, added to the Model Catalog rather than the
#: Data Catalog.
MODEL_PROVIDER_TYPES = ("huggingface-models",)

#: Provider implementations that exist. Kept here rather than imported from
#: ``providers`` so that reading a manifest never drags in a transport.
#: ``providers/__init__.py`` asserts the two agree.
PROVIDER_TYPES = (
    PORTAL_PROVIDER_TYPES + STORAGE_PROVIDER_TYPES + SERVICE_PROVIDER_TYPES + MODEL_PROVIDER_TYPES
)

#: The parameter ids each provider reads, by provider type. A manifest may
#: declare only these, so a declared question can never be silently ignored.
#: ``providers/__init__.py`` asserts each module's ``PARAMETER_IDS`` agrees.
#: A type left out reads none, a ``request`` source's among them: its photo is
#: added whole, with nothing asked.
PROVIDER_PARAMETER_IDS: dict[str, tuple[str, ...]] = {
    "socrata": ("area",),
    "wfs": ("area",),
    "autark-osm": ("area", "tags"),
    "mapillary": ("area", "captured", "imageType", "size", "maxImages"),
    "google-streetview": ("area", "spacing", "headings", "fov", "pitch", "size", "outdoorOnly", "maxImages"),
    "overture": ("area",),
    # A GeoParquet file read for an area: a link, or a bucket's file.
    "direct": ("area",),
    "s3": ("area",),
    "huggingface": ("area",),
}

#: The forms of an area each provider can send. A manifest may not offer a
#: form its provider would have to drop.
PROVIDER_AREA_FORMS: dict[str, tuple[str, ...]] = {
    "socrata": ("box",),
    "wfs": ("box",),
    "autark-osm": ("box", "names"),
    "mapillary": ("box",),
    "google-streetview": ("box",),
    "overture": ("box",),
    "direct": ("box",),
    "s3": ("box",),
    "huggingface": ("box",),
}

#: Autark's OpenStreetMap layer types, the ones autk-db's ``loadOsm`` builds.
AUTARK_OSM_LAYERS = ("buildings", "roads", "parks", "water", "surface")

#: Where autk-db sends its Overpass queries. Fixed inside autk-db, so an
#: ``autark-osm`` manifest names it, so the source says where requests go,
#: and cannot choose another.
AUTARK_OVERPASS_BASE = "https://overpass-api.de"

#: What a service resource can be, and the file format it lands as.
SERVICE_RESOURCE_KINDS: dict[str, tuple[str, ...]] = {
    "autark-osm": ("table",), "mapillary": ("images", "table"), "google-streetview": ("images",),
    "overture": ("table",), "request": ("rasters",),
}
SERVICE_FORMATS: dict[str, tuple[str, ...]] = {
    "autark-osm": ("geojson",), "mapillary": ("geojson",), "google-streetview": (),
    "overture": ("parquet",), "request": (),
}

#: The Mapillary API endpoint each kind of resource asks.
MAPILLARY_ENDPOINTS = {"images": "images", "table": "map_features"}

#: Where each service Curio asks over HTTP has its API. Fixed, as Overpass is
#: for autark-osm.
SERVICE_API_BASES = {
    "mapillary": "https://graph.mapillary.com",
    "google-streetview": "https://maps.googleapis.com",
    "overture": "https://stac.overturemaps.org",
}

#: An Overture theme, feature type or subtype, as its catalog names them.
_OVERTURE_NAME_RE = re.compile(r"^[a-z][a-z_]{0,31}$")

_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")

AUTH_MODES = ("public", "optional-token", "required-token")

#: How a key is sent. ``header`` is preferred: the key never enters a URL.
#: ``query`` is for an API that documents no other way (Google's Street View
#: takes ``key=``): the transport adds the parameter at send time, to the
#: request it sends and nothing else, and takes it out of every URL and
#: message it hands back, so the audit record, a refusal and a job record
#: stay safe to store verbatim.
AUTH_SCHEMES = ("header", "query")

#: How long a key's ``label`` and ``placeholder`` may be, and its ``note``: what
#: API Settings shows for the key a manifest declares.
MAX_KEY_LABEL_CHARS = 80
MAX_KEY_NOTE_CHARS = 500

#: How long a source's ``credit`` may be.
MAX_CREDIT_CHARS = 300

#: Where the operator's default for a key is read: this prefix and the key's
#: ``secretId`` (:func:`default_variable`). A manifest never names a variable.
DEFAULT_VARIABLE_PREFIX = "CURIO_DEFAULT_"
#: Curio's own settings under the same prefix, which no key's default is ever
#: read from: whether nodes save their outputs, and the deployment's LLM
#: configuration (every ``CURIO_DEFAULT_LLM_`` variable, its key among them).
#: ``test_credentials.py`` checks that every such variable Curio's code names
#: is one of these.
OWN_DEFAULT_SETTINGS = frozenset({"CURIO_DEFAULT_SAVE_NODE_OUTPUT"})
OWN_DEFAULT_SETTING_PREFIXES = ("CURIO_DEFAULT_LLM_",)


def default_variable(secret_id: str) -> str:
    """The variable an operator sets for *secret_id*'s default: the prefix and
    the id in capitals, with every other character as ``_``."""
    return DEFAULT_VARIABLE_PREFIX + re.sub(r"[^A-Z0-9]", "_", secret_id.upper())


def is_own_setting(variable: str) -> bool:
    """Whether *variable* is one of Curio's own settings rather than a key's
    default."""
    return variable in OWN_DEFAULT_SETTINGS or variable.startswith(OWN_DEFAULT_SETTING_PREFIXES)

#: The formats this catalog can hand to the Data Catalog's importer: what a
#: download lands as. A subset of the Data Catalog's own SUPPORTED_FORMATS: a
#: bare .shp is meaningless without its sibling .dbf/.shx, and a bundle is a
#: node output. An archive is how a file travels, not a format: a downloaded
#: zip or gzip is unpacked (``application/archives.py``) and what it holds is
#: checked against these, a zipped shapefile and a GTFS feed as parquet.
DISCOVERY_ACQUIRABLE_FORMATS = ("csv", "geojson", "json", "parquet", "geotiff")

#: What a storage resource can be. ``table`` files are copied into the Data
#: Catalog as the other sources' downloads are; every other kind becomes one
#: ``collection`` dataset, an index with one row per file, referenced in place.
#: A ``files`` resource's files are of any type: nothing is read from them and
#: they have no preview, and node code reads each from its row's ``path``.
RESOURCE_KINDS = ("table", "rasters", "frames", "images", "videos", "media", "audio", "files")
COLLECTION_KINDS = tuple(kind for kind in RESOURCE_KINDS if kind != "table")

#: The file formats a ``table`` resource may name. gpkg, pbf and shp are
#: converted to Parquet layers on the way in, as an upload of one is.
TABLE_FORMATS = ("csv", "json", "geojson", "parquet", "gpkg", "shp", "pbf", "jsonl")

#: Formats a storage source can hand the Data Catalog.
STORAGE_FORMATS = TABLE_FORMATS + ("collection",)

#: The files a resource's template sees when it names no ``extensions``, by
#: the families a collection's files are sorted by (``sandbox/util/collections.py``).
#: None listed is every file the template matches, whatever its extension.
DEFAULT_EXTENSIONS = {
    "rasters": ("tif", "tiff", "jp2"),
    "frames": IMAGE_EXTENSIONS,
    "images": IMAGE_EXTENSIONS,
    "videos": VIDEO_EXTENSIONS,
    "media": IMAGE_EXTENSIONS + VIDEO_EXTENSIONS,
    "audio": AUDIO_EXTENSIONS,
    "files": (),
}
TABLE_EXTENSIONS = {
    "csv": ("csv",),
    "json": ("json",),
    "geojson": ("geojson", "json"),
    "parquet": ("parquet",),
    "gpkg": ("gpkg",),
    "shp": ("shp",),
    "pbf": ("pbf",),
    "jsonl": ("jsonl", "ndjson"),
}

#: The units of a ``time`` capture that is a number: seconds, milliseconds or
#: nanoseconds since 1970, in UTC.
TIME_UNITS = ("s", "ms", "ns")

#: How a time zone's name is written in the IANA database: ``America/Chicago``,
#: ``Etc/GMT+5``, ``UTC``. A name of this shape is a zone only when this
#: machine's zone database has it (:func:`_known_time_zone`).
_TIME_ZONE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]{0,31}(/[A-Za-z0-9_+-]{1,32}){0,2}$")

#: How many files one source may hold. A manifest may lower it.
DEFAULT_MAX_FILES = 200_000
MAX_RESOURCES = 64

#: The server's download ceiling (``curio.py --discovery-max-download-mb``):
#: a manifest's ``maxDownloadBytes`` when it names none, and the most it may name.
DEFAULT_MAX_DOWNLOAD_BYTES = max_download_bytes()
DEFAULT_REQUESTS_PER_MINUTE = 30

_SECRET_ID_RE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*){0,2}$")
_ICON_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.png$")
_RESOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_VALUE_PREFIX_RE = re.compile(r"^[A-Za-z]{1,16} $")
_PARAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
_EXTENSION_RE = re.compile(r"^[a-z0-9]{1,8}$")
_HF_REPO_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,95}/[A-Za-z0-9][\w.-]{0,95}$")
_REVISION_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,63}$")


class ManifestError(ValueError):
    """Raised when a source manifest is malformed."""


@dataclass(frozen=True)
class ProviderSpec:
    type: str
    base_url: str
    options: dict[str, Any] = field(default_factory=dict)
    #: A ``folder`` source's root, as written in the manifest. Resolved by
    #: ``infrastructure.storage.storage_root``, never served to a client.
    root: str | None = None

    @property
    def is_storage(self) -> bool:
        return self.type in STORAGE_PROVIDER_TYPES

    @property
    def is_service(self) -> bool:
        return self.type in SERVICE_PROVIDER_TYPES

    @property
    def is_model(self) -> bool:
        return self.type in MODEL_PROVIDER_TYPES


@dataclass(frozen=True)
class AuthSpec:
    mode: str = "public"
    #: The key this source sends, by the id every source that sends it names.
    #: An account saves its key under this id, and API Settings lists one row
    #: per id.
    secret_id: str | None = None
    scheme: str = "header"
    header_name: str | None = None
    #: Where a person gets a key, linked from the source and from API Settings.
    help_url: str | None = None
    #: Put before the token in the header's value, e.g. ``"Bearer "``.
    value_prefix: str | None = None
    #: The query parameter a ``query`` key is sent as, e.g. ``"key"``.
    param_name: str | None = None
    #: What API Settings calls the key; the secret id when none is given.
    label: str | None = None
    #: What the empty key field shows, e.g. ``"MLY|..."``.
    placeholder: str | None = None
    #: A sentence API Settings shows under the key field.
    note: str | None = None
    #: Whether the operator may set one key every account inherits until it
    #: saves its own, in the variable :func:`default_variable` derives from
    #: ``secret_id``. A manifest never names a variable.
    operator_default: bool = False

    @property
    def needs_token(self) -> bool:
        return self.mode == "required-token"

    @property
    def uses_token(self) -> bool:
        return self.mode in ("optional-token", "required-token")


@dataclass(frozen=True)
class CapabilitySpec:
    search: bool = True
    describe: bool = True
    download: bool = True
    formats: tuple[str, ...] = DISCOVERY_ACQUIRABLE_FORMATS
    max_download_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES
    #: CKAN distributions legitimately live off-portal (a package on
    #: catalog.data.gov points at an agency's own host), so that one provider
    #: needs to follow a URL off its base. It is opt-in per manifest rather
    #: than per provider, because it widens what a hostile search response can
    #: steer a request at, and that should be an operator's decision.
    allow_off_base_distributions: bool = False


@dataclass(frozen=True)
class ResourceSpec:
    """One declared resource of a storage or a service source.

    A service resource has no ``path`` or ``template``: it names what to ask
    the service for, in ``options``, or, a ``request`` source's, the request
    that asks for one of its tiles, in ``request``.
    """

    id: str
    name: str
    kind: str
    path: str = ""
    template: Template | None = None
    description: str = ""
    #: ``one``, ``per-file``, or ``per:<field>[,<field>]``.
    datasets: str = "one"
    split_by: tuple[str, ...] = ()
    #: ``table`` resources only.
    format: str | None = None
    extensions: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    #: ``frames``: frames per second, so ``t_s`` can be filled in.
    fps: float | None = None
    #: The capture holding each file's timestamp.
    time: str | None = None
    #: With ``time`` naming an int capture: ``s``, ``ms`` or ``ns``, the unit
    #: of the epoch time in UTC it holds.
    time_unit: str | None = None
    #: With ``time`` naming a date or strftime capture: the IANA time zone its
    #: local time is in, which the index converts to UTC.
    time_zone: str | None = None
    #: A table joined onto a collection's rows: ``{"path", "on"}``.
    metadata: dict[str, str] | None = None
    #: What a person answers before adding this resource. Replaces the
    #: source's entry with the same id; see ``domain/parameters.py``.
    parameters: tuple[P.ParameterSpec, ...] = ()
    #: A ``request`` source's resource, a photo of map tiles: the request that
    #: asks its service for one of them.
    request: request_form.RequestSpec | None = None

    @property
    def is_collection(self) -> bool:
        return self.kind != "table"

    @property
    def has_previews(self) -> bool:
        """Whether its files have thumbnails: a collection's do, except a
        ``files`` resource's, which have no preview."""
        return self.is_collection and self.kind != "files"

    @property
    def dataset_format(self) -> str:
        return "collection" if self.is_collection else str(self.format)

    def tag_entries(self, values: dict[str, Any]) -> list[str] | None:
        """An Autark resource's tags: its preset ``options.tags``, or the ``tags``
        answer; None for a resource that loads layers."""
        preset = self.options.get("tags")
        if preset is not None:
            return list(preset)
        if any(spec.id == "tags" for spec in self.parameters):
            return list(values.get("tags") or [])
        return None


@dataclass(frozen=True)
class TileLimits:
    """How many tiles Curio asks a ``request`` source's service for. A manifest
    that names no limit has these numbers, and one may only lower them."""

    #: Requests to the service's host at one time, over the whole Curio.
    at_once: int = 4
    #: Requests to the host in any 60 seconds, over the whole Curio.
    per_minute: int = 600
    #: Tiles one run of a node takes, those that are here already among them.
    per_run: int = MOST_A_RUN
    #: New tiles one person downloads in a day.
    per_day: int = 20_000


#: The field of a manifest's ``limits`` each number of :class:`TileLimits` is
#: read from.
TILE_LIMIT_FIELDS = {
    "tilesAtOnce": "at_once", "tilesPerMinute": "per_minute", "tilesPerRun": "per_run", "tilesPerDay": "per_day",
}


@dataclass(frozen=True)
class DiscoverySourceManifest:
    id: str
    name: str
    version: str
    major: int
    provider: ProviderSpec
    auth: AuthSpec
    capabilities: CapabilitySpec
    resources: tuple[ResourceSpec, ...] = ()
    max_files: int = DEFAULT_MAX_FILES
    #: A ``request`` source's; None for a source of any other type.
    tile_limits: TileLimits | None = None
    #: Which root the manifest was read from: ``shipped`` or ``instance``. Set
    #: by the roster, never read from the file.
    origin: str = "shipped"
    description: str = ""
    publisher: str = ""
    homepage: str | None = None
    license: str = ""
    #: How the publisher asks to be credited, in its own words, on one line.
    credit: str | None = None
    tags: tuple[str, ...] = ()
    icon: str | None = None
    #: ``downloadOnFirstUse``: the ``tiles`` folder, or files in it, when the
    #: source ships with Curio and the pip package leaves them out. A pip
    #: install downloads a photo's zip the first time a run needs it
    #: (``application/source_tiles.fetch_shipped``).
    download_on_first_use: tuple[str, ...] = ()
    requests_per_minute: int = DEFAULT_REQUESTS_PER_MINUTE
    created_at: str | None = None
    updated_at: str | None = None
    #: What a person answers before an add, for every resource of the source.
    parameters: tuple[P.ParameterSpec, ...] = ()

    @property
    def dir_name(self) -> str:
        return f"{self.id}@{self.major}"

    @property
    def is_storage(self) -> bool:
        return self.provider.is_storage

    @property
    def is_service(self) -> bool:
        return self.provider.is_service

    @property
    def is_model(self) -> bool:
        return self.provider.is_model

    def resource(self, resource_id: str) -> ResourceSpec | None:
        for spec in self.resources:
            if spec.id == resource_id:
                return spec
        return None

    def declared_parameters(self, resource_id: str | None = None) -> tuple[P.ParameterSpec, ...]:
        """The parameters a resource takes: the source's, and its own over them."""
        spec = self.resource(resource_id) if resource_id else None
        return P.merge(self.parameters, spec.parameters if spec else ())

    def offered_to_agents(self, resource_id: str | None = None) -> bool:
        """Whether an agent may find the declared resource *resource_id* and
        propose to add it, or, with no id, any resource of the source: one of
        a service whose add requires no answer of a person. One that needs an
        area or tags is added on its source's page, where a person gives them,
        and so is a storage source's, which is narrowed there."""
        return self.is_service and any(
            not any(parameter.required for parameter in self.declared_parameters(spec.id))
            for spec in self.resources
            if resource_id is None or spec.id == resource_id
        )


def _require_str(raw: object, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ManifestError(f"manifest.{field_name} must be a non-empty string")
    return raw.strip()


def _bool(raw: object, default: bool, field_name: str) -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ManifestError(f"manifest.{field_name} must be a boolean")
    return raw


def _parse_provider(raw: object) -> ProviderSpec:
    if not isinstance(raw, dict):
        raise ManifestError("manifest.provider must be an object")
    kind = _require_str(raw.get("type"), "provider.type").lower()
    if kind not in PROVIDER_TYPES:
        raise ManifestError(
            f"manifest.provider.type must be one of {sorted(PROVIDER_TYPES)}"
        )
    base_url = raw.get("baseUrl")
    if base_url is None:
        base_url = ""
    if not isinstance(base_url, str):
        raise ManifestError("manifest.provider.baseUrl must be a string")
    base_url = base_url.strip().rstrip("/")
    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise ManifestError("manifest.provider.options must be an object")
    root = raw.get("root")
    # ``direct`` has no portal of its own - a resource id IS a URL - so it is
    # the one portal type permitted an empty base. Every other provider builds
    # its URLs by joining onto this, and an empty base would make that join
    # meaningless rather than merely unvalidated. A ``folder`` has a root on
    # disk in place of a base URL.
    if kind == "folder":
        if base_url:
            raise ManifestError("manifest.provider.baseUrl does not apply to a folder; set root")
        root = _parse_root(root)
    else:
        if root is not None:
            raise ManifestError(f"manifest.provider.root only applies to a folder, not {kind!r}")
        if kind == "direct":
            if base_url and not base_url.startswith("https://"):
                raise ManifestError("manifest.provider.baseUrl must be https when set")
        else:
            if not base_url:
                raise ManifestError(
                    f"manifest.provider.baseUrl is required for provider type {kind!r}"
                )
            if not base_url.startswith("https://"):
                raise ManifestError("manifest.provider.baseUrl must be https")
        if kind == "autark-osm" and base_url != AUTARK_OVERPASS_BASE:
            raise ManifestError(
                f"manifest.provider.baseUrl must be {AUTARK_OVERPASS_BASE}: autk-db sends "
                "its Overpass queries there itself"
            )
        pinned = SERVICE_API_BASES.get(kind)
        if pinned and base_url != pinned:
            # A person's key for this service goes to the service's own API
            # and nowhere a manifest could point it.
            raise ManifestError(f"manifest.provider.baseUrl must be {pinned} for {kind}")
    if kind == "s3":
        prefix = options.get("prefix", "")
        if not isinstance(prefix, str) or prefix.startswith("/") or ".." in prefix.split("/"):
            raise ManifestError("manifest.provider.options.prefix must be a relative key prefix")
    if kind == "huggingface":
        repo = options.get("repo")
        if not isinstance(repo, str) or not _HF_REPO_RE.match(repo):
            raise ManifestError("manifest.provider.options.repo must name a repo as owner/name")
        revision = options.get("revision", "main")
        if not isinstance(revision, str) or not _REVISION_RE.match(revision):
            raise ManifestError("manifest.provider.options.revision is not a valid revision")
    if kind == "mapillary":
        hosts = options.get("imageHosts")
        if (
            not isinstance(hosts, list) or not hosts
            or any(not isinstance(h, str) or not _HOST_RE.match(h) for h in hosts)
        ):
            raise ManifestError(
                "manifest.provider.options.imageHosts must list the hosts Mapillary's images "
                "come from, as lowercase host names (a parent domain covers its subdomains)"
            )
    if kind == "overture":
        hosts = options.get("dataHosts")
        if (
            not isinstance(hosts, list) or not hosts
            or any(not isinstance(h, str) or not _HOST_RE.match(h) for h in hosts)
        ):
            raise ManifestError(
                "manifest.provider.options.dataHosts must list the hosts Overture's files "
                "are read from, as lowercase host names (a parent domain covers its subdomains)"
            )
    return ProviderSpec(type=kind, base_url=base_url, options=dict(options), root=root)


def _parse_root(raw: object) -> str:
    """A folder root: an absolute path, or one relative to the shipped catalog.

    Which of the two a manifest may use depends on where it was found, and is
    decided when it is resolved (``infrastructure.storage.storage_root``). Here
    only the shape is checked: no ``..``, no NUL, not empty.
    """
    root = _require_str(raw, "provider.root")
    if "\x00" in root:
        raise ManifestError("manifest.provider.root is not a path")
    parts = root.replace("\\", "/").split("/")
    if ".." in parts:
        raise ManifestError("manifest.provider.root must not contain '..'")
    return root


def _parse_auth(raw: object) -> AuthSpec:
    if raw is None:
        return AuthSpec()
    if not isinstance(raw, dict):
        raise ManifestError("manifest.auth must be an object")
    mode = str(raw.get("mode") or "public").strip().lower()
    if mode not in AUTH_MODES:
        raise ManifestError(f"manifest.auth.mode must be one of {sorted(AUTH_MODES)}")
    scheme = str(raw.get("scheme") or "header").strip().lower()
    if scheme not in AUTH_SCHEMES:
        raise ManifestError(f"manifest.auth.scheme must be one of {sorted(AUTH_SCHEMES)}")
    secret_id = raw.get("secretId")
    if secret_id is not None:
        secret_id = _require_str(secret_id, "auth.secretId")
        if not _SECRET_ID_RE.match(secret_id):
            raise ManifestError(
                f"manifest.auth.secretId is not a valid secret id: {secret_id!r} "
                "(one to three lowercase words joined by '.', such as 'example.api-key')"
            )
    if mode != "public" and not secret_id:
        raise ManifestError(f"manifest.auth.secretId is required when mode is {mode!r}")
    header_name = raw.get("headerName")
    if header_name is not None:
        header_name = _require_str(header_name, "auth.headerName")
    param_name = raw.get("paramName")
    if param_name is not None:
        param_name = _require_str(param_name, "auth.paramName")
        if not _PARAM_NAME_RE.match(param_name):
            raise ManifestError("manifest.auth.paramName must be a short query parameter name")
    value_prefix = raw.get("valuePrefix")
    if value_prefix is not None:
        if not isinstance(value_prefix, str) or not _VALUE_PREFIX_RE.match(value_prefix):
            raise ManifestError("manifest.auth.valuePrefix must be a word and a space, e.g. 'Bearer '")
    if scheme == "query":
        if header_name is not None or value_prefix is not None:
            raise ManifestError("manifest.auth: a query key takes paramName, not headerName or valuePrefix")
        if mode != "public" and not param_name:
            raise ManifestError("manifest.auth.paramName is required when a query key is used")
    else:
        if param_name is not None:
            raise ManifestError("manifest.auth.paramName applies to scheme 'query' only")
        if mode != "public" and not header_name:
            raise ManifestError("manifest.auth.headerName is required when a token is used")
    help_url = raw.get("helpUrl")
    if help_url is not None:
        help_url = _require_str(help_url, "auth.helpUrl")
    operator_default = _bool(raw.get("operatorDefault"), False, "auth.operatorDefault")
    if operator_default:
        if not secret_id:
            raise ManifestError("manifest.auth.operatorDefault needs a secretId")
        variable = default_variable(secret_id)
        if is_own_setting(variable):
            raise ManifestError(
                f"manifest.auth.operatorDefault: the secretId {secret_id!r} would read {variable}, "
                "one of Curio's own settings, so it cannot have an operator default"
            )
    return AuthSpec(
        mode=mode,
        secret_id=secret_id,
        scheme=scheme,
        header_name=header_name,
        help_url=help_url,
        value_prefix=value_prefix,
        param_name=param_name,
        label=_one_line(raw.get("label"), "auth.label", MAX_KEY_LABEL_CHARS),
        placeholder=_one_line(raw.get("placeholder"), "auth.placeholder", MAX_KEY_LABEL_CHARS),
        note=_one_line(raw.get("note"), "auth.note", MAX_KEY_NOTE_CHARS),
        operator_default=operator_default,
    )


def _one_line(raw: object, field_name: str, limit: int) -> str | None:
    """One line of text a page shows, at most *limit* characters, or None."""
    if raw is None:
        return None
    text = _require_str(raw, field_name)
    if "\n" in text or "\r" in text:
        raise ManifestError(f"manifest.{field_name} must be one line")
    if len(text) > limit:
        raise ManifestError(f"manifest.{field_name} must be at most {limit} characters")
    return text


def _parse_capabilities(raw: object) -> CapabilitySpec:
    if raw is None:
        return CapabilitySpec()
    if not isinstance(raw, dict):
        raise ManifestError("manifest.capabilities must be an object")
    formats_raw = raw.get("formats")
    if formats_raw is None:
        formats = tuple(DISCOVERY_ACQUIRABLE_FORMATS)
    else:
        if not isinstance(formats_raw, list):
            raise ManifestError("manifest.capabilities.formats must be an array")
        formats = tuple(str(f).strip().lower() for f in formats_raw)
        unknown = [f for f in formats if f not in DISCOVERY_ACQUIRABLE_FORMATS]
        if unknown:
            raise ManifestError(
                f"manifest.capabilities.formats has unacquirable entries {unknown}; "
                f"allowed: {sorted(DISCOVERY_ACQUIRABLE_FORMATS)}"
            )
    max_bytes = raw.get("maxDownloadBytes", DEFAULT_MAX_DOWNLOAD_BYTES)
    try:
        max_bytes = int(max_bytes)
    except (TypeError, ValueError) as exc:
        raise ManifestError("manifest.capabilities.maxDownloadBytes must be an integer") from exc
    if max_bytes <= 0:
        raise ManifestError("manifest.capabilities.maxDownloadBytes must be positive")
    # A manifest may lower the ceiling, never raise it: the hard bound is the
    # server's to set, and an operator editing a JSON file should not be able
    # to talk the server into a 10 GB download.
    max_bytes = min(max_bytes, DEFAULT_MAX_DOWNLOAD_BYTES)
    return CapabilitySpec(
        search=_bool(raw.get("search"), True, "capabilities.search"),
        describe=_bool(raw.get("describe"), True, "capabilities.describe"),
        download=_bool(raw.get("download"), True, "capabilities.download"),
        formats=formats,
        max_download_bytes=max_bytes,
        allow_off_base_distributions=_bool(
            raw.get("allowOffBaseDistributions"),
            False,
            "capabilities.allowOffBaseDistributions",
        ),
    )


def _parse_resources(raw: object, *, provider: ProviderSpec) -> tuple[ResourceSpec, ...]:
    """The ``resources`` block: required for storage and services, refused for
    a portal."""
    if not provider.is_storage and not provider.is_service:
        if raw not in (None, []):
            raise ManifestError(
                f"manifest.resources only applies to a storage or service source; "
                f"a {provider.type} portal's datasets are discovered live"
            )
        return ()
    if not isinstance(raw, list) or not raw:
        raise ManifestError(
            "manifest.resources must list at least one resource: a storage source "
            "declares how its files are organized"
            if provider.is_storage
            else f"manifest.resources must list at least one resource: a {provider.type} "
            "source declares what it can be asked for"
        )
    if len(raw) > MAX_RESOURCES:
        raise ManifestError(f"manifest.resources is limited to {MAX_RESOURCES} entries")
    seen: set[str] = set()
    out = []
    for index, entry in enumerate(raw):
        where = f"resources[{index}]"
        if provider.is_service:
            spec = _parse_service_resource(entry, where=where, provider_type=provider.type)
        else:
            spec = _parse_resource(entry, where=where)
        if spec.id in seen:
            raise ManifestError(f"manifest.{where}.id {spec.id!r} is used twice")
        seen.add(spec.id)
        out.append(spec)
    return tuple(out)


def _parse_parameters(raw: object, *, where: str) -> tuple[P.ParameterSpec, ...]:
    try:
        return P.parse_parameters(raw, where=where)
    except P.ManifestParameterError as exc:
        raise ManifestError(str(exc)) from exc


def _check_parameter_ids(provider_type: str, specs, where: str) -> None:
    allowed = PROVIDER_PARAMETER_IDS.get(provider_type, ())
    unread = sorted(spec.id for spec in specs if spec.id not in allowed)
    if unread:
        raise ManifestError(
            f"{where}: a {provider_type} source reads no parameter named {', '.join(unread)}"
            + (f"; it reads {', '.join(allowed)}" if allowed else "; it takes none")
        )
    forms = PROVIDER_AREA_FORMS.get(provider_type, ())
    for spec in specs:
        unsent = [form for form in spec.accepts if form not in forms] if spec.type == "area" else []
        if unsent:
            raise ManifestError(
                f"{where}: {spec.id} accepts {', '.join(unsent)}, which a {provider_type} "
                f"source cannot send; it sends {', '.join(forms)}"
            )


def _parse_service_resource(raw: object, *, where: str, provider_type: str) -> ResourceSpec:
    """One thing a service can be asked for: no path, its request in ``options``."""
    if not isinstance(raw, dict):
        raise ManifestError(f"manifest.{where} must be an object")
    resource_id = _require_str(raw.get("id"), f"{where}.id")
    if not _RESOURCE_ID_RE.match(resource_id):
        raise ManifestError(
            f"manifest.{where}.id must be lowercase letters, digits and dashes, got {resource_id!r}"
        )
    storage_only = sorted(
        key for key in ("path", "datasets", "extensions", "fps", "time", "metadata") if key in raw
    )
    if storage_only:
        raise ManifestError(
            f"manifest.{where}: {', '.join(storage_only)} only applies to a storage resource; "
            f"a {provider_type} resource is asked for, not listed"
        )
    kind = _require_str(raw.get("kind"), f"{where}.kind").lower()
    kinds = SERVICE_RESOURCE_KINDS[provider_type]
    if kind not in kinds:
        raise ManifestError(f"manifest.{where}.kind must be one of {list(kinds)} for {provider_type}")
    if kind in COLLECTION_KINDS:
        # Its files land as one collection, as a storage resource's do.
        if raw.get("format") is not None:
            raise ManifestError(
                f"manifest.{where}.format applies to a table; {kind} land as a collection"
            )
        fmt = None
    else:
        fmt = _require_str(raw.get("format"), f"{where}.format").lower()
        formats = SERVICE_FORMATS[provider_type]
        if fmt not in formats:
            raise ManifestError(f"manifest.{where}.format must be one of {list(formats)} for {provider_type}")
    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise ManifestError(f"manifest.{where}.options must be an object")
    if provider_type == "mapillary" and options.get("endpoint") != MAPILLARY_ENDPOINTS[kind]:
        raise ManifestError(
            f"manifest.{where}.options.endpoint must be {MAPILLARY_ENDPOINTS[kind]!r} for {kind}"
        )
    parameters = _parse_parameters(raw.get("parameters"), where=f"manifest.{where}.parameters")
    options = dict(options)
    if provider_type == "autark-osm":
        _check_autark_osm_resource(options, parameters, where)
    if provider_type == "overture":
        _check_overture_resource(options, where)
    request = None
    if provider_type == "request":
        if options:
            raise ManifestError(f"manifest.{where}.options: a request resource says what it asks for in request")
        request = _parse_request(raw.get("request"), f"manifest.{where}.request")
    elif "request" in raw:
        raise ManifestError(f"manifest.{where}.request only applies to a request source")
    return ResourceSpec(
        id=resource_id,
        name=_require_str(raw.get("name"), f"{where}.name"),
        kind=kind,
        description=str(raw.get("description") or ""),
        format=fmt,
        options=options,
        parameters=parameters,
        request=request,
    )


def _parse_request(raw: object, where: str) -> request_form.RequestSpec:
    try:
        return request_form.parse_request(raw, where=where)
    except request_form.RequestFormError as exc:
        raise ManifestError(str(exc)) from exc


def _parse_tile_limits(limits: dict[str, Any], *, provider: ProviderSpec) -> TileLimits | None:
    """How many tiles a ``request`` source may be asked for: each number its
    ``limits`` lowers, and the largest for each it leaves out. No other source
    is asked for tiles, so one that names a number of them is refused."""
    named = [name for name in TILE_LIMIT_FIELDS if name in limits]
    if provider.type != "request":
        if named:
            raise ManifestError(
                f"manifest.limits: {', '.join(named)} only applies to a request source, which gives map tiles"
            )
        return None
    lowered = {}
    for name in named:
        most = getattr(TileLimits, TILE_LIMIT_FIELDS[name])
        number = request_form.whole_number(limits[name])
        if number is None or not 1 <= number <= most:
            raise ManifestError(
                f"manifest.limits.{name} must be a whole number from 1 to {most}, which it is when left out: "
                f"a manifest may lower it, never raise it; got {limits[name]!r}"
            )
        lowered[TILE_LIMIT_FIELDS[name]] = number
    return TileLimits(**lowered)


def _check_overture_resource(options: dict[str, Any], where: str) -> None:
    """An Overture resource names one feature type, ``theme`` and ``type`` as
    Overture's catalog names them, and may keep one ``subtype`` of it. Its
    ``layer``, when it has one, is the Autark layer an Autark map draws it as."""
    for key in ("theme", "type"):
        value = options.get(key)
        if not isinstance(value, str) or not _OVERTURE_NAME_RE.match(value):
            raise ManifestError(
                f"manifest.{where}.options.{key} must name an Overture {key}, such as "
                + ("'buildings'" if key == "theme" else "'building'")
            )
    subtype = options.get("subtype")
    if subtype is not None and (not isinstance(subtype, str) or not _OVERTURE_NAME_RE.match(subtype)):
        raise ManifestError(f"manifest.{where}.options.subtype must name an Overture subtype, such as 'road'")
    layer = options.get("layer")
    if layer is not None and layer not in AUTARK_OSM_LAYERS:
        raise ManifestError(
            f"manifest.{where}.options.layer must be one of {list(AUTARK_OSM_LAYERS)}"
        )
    unknown = sorted(set(options) - {"theme", "type", "subtype", "layer"})
    if unknown:
        raise ManifestError(f"manifest.{where}.options: an Overture resource reads no {', '.join(unknown)}")


def _check_autark_osm_resource(options: dict[str, Any], parameters, where: str) -> None:
    """An Autark resource asks for one thing: Autark layers, preset tags, or
    the tags a person enters. Preset tags are stored normalized."""
    tags_parameter = next((spec for spec in parameters if spec.id == "tags"), None)
    declared = [name for name, present in (
        ("options.layers", "layers" in options),
        ("options.tags", "tags" in options),
        ("a tags parameter", tags_parameter is not None),
    ) if present]
    if len(declared) != 1:
        raise ManifestError(
            f"manifest.{where} must declare one of options.layers, options.tags or a tags parameter"
            + (f"; it declares {' and '.join(declared)}" if declared else "")
        )
    if "layers" in options:
        layers = options["layers"]
        if (
            not isinstance(layers, list)
            or not layers
            or len(set(layers)) != len(layers)
            or any(layer not in AUTARK_OSM_LAYERS for layer in layers)
        ):
            raise ManifestError(
                f"manifest.{where}.options.layers must list Autark layers without repeats, "
                f"from {list(AUTARK_OSM_LAYERS)}"
            )
    elif "tags" in options:
        preset = options["tags"]
        if not isinstance(preset, list) or not preset or len(preset) > P.MAX_TAGS:
            raise ManifestError(f"manifest.{where}.options.tags must list 1 to {P.MAX_TAGS} tags")
        try:
            options["tags"] = P.normalize_tags(preset)
        except P.ParameterError as exc:
            raise ManifestError(f"manifest.{where}.options.tags: {exc}") from exc
    elif tags_parameter.type != "tags" or not tags_parameter.required:
        raise ManifestError(f"manifest.{where}.parameters: tags must be a required parameter of type tags")


def _parse_resource(raw: object, *, where: str) -> ResourceSpec:
    if not isinstance(raw, dict):
        raise ManifestError(f"manifest.{where} must be an object")
    resource_id = _require_str(raw.get("id"), f"{where}.id")
    if not _RESOURCE_ID_RE.match(resource_id):
        raise ManifestError(
            f"manifest.{where}.id must be lowercase letters, digits and dashes, got {resource_id!r}"
        )
    if "request" in raw:
        raise ManifestError(f"manifest.{where}.request only applies to a request source")
    kind = _require_str(raw.get("kind"), f"{where}.kind").lower()
    if kind not in RESOURCE_KINDS:
        raise ManifestError(f"manifest.{where}.kind must be one of {sorted(RESOURCE_KINDS)}")
    path = _require_str(raw.get("path"), f"{where}.path")
    try:
        template = compile_template(
            path, reserved=TABLE_RESERVED_NAMES if kind == "table" else RESERVED_NAMES
        )
    except TemplateError as exc:
        raise ManifestError(f"manifest.{where}.path: {exc}") from exc
    names = set(template.names)

    fmt = raw.get("format")
    if kind == "table":
        fmt = _require_str(fmt, f"{where}.format").lower()
        if fmt not in TABLE_FORMATS:
            raise ManifestError(f"manifest.{where}.format must be one of {sorted(TABLE_FORMATS)}")
    elif fmt is not None:
        raise ManifestError(f"manifest.{where}.format only applies to a table resource")

    extensions_raw = raw.get("extensions")
    if extensions_raw is None:
        extensions = TABLE_EXTENSIONS[fmt] if kind == "table" else DEFAULT_EXTENSIONS[kind]
    else:
        if not isinstance(extensions_raw, list) or not extensions_raw:
            raise ManifestError(f"manifest.{where}.extensions must be a non-empty array")
        extensions = tuple(str(e).strip().lower().lstrip(".") for e in extensions_raw)
        bad = [e for e in extensions if not _EXTENSION_RE.match(e)]
        if bad:
            raise ManifestError(f"manifest.{where}.extensions has invalid entries {bad}")

    datasets = str(raw.get("datasets") or "one").strip()
    split_by: tuple[str, ...] = ()
    if datasets.startswith("per:"):
        split_by = tuple(part.strip() for part in datasets[4:].split(",") if part.strip())
        if not split_by:
            raise ManifestError(f"manifest.{where}.datasets 'per:' needs a field name")
        missing = [name for name in split_by if name not in names]
        if missing:
            raise ManifestError(
                f"manifest.{where}.datasets splits on {missing}, which {path!r} does not capture"
            )
        datasets = "per:" + ",".join(split_by)
    elif datasets == "per-file":
        if kind not in ("table", "rasters"):
            raise ManifestError(
                f"manifest.{where}.datasets 'per-file' applies to tables and rasters; "
                f"a single {kind} file is a row of a collection, not a dataset"
            )
    elif datasets != "one":
        raise ManifestError(
            f"manifest.{where}.datasets must be 'one', 'per-file' or 'per:<field>'"
        )

    if kind == "frames":
        frame_capture = next((c for c in template.captures if c.name == "frame"), None)
        if frame_capture is not None and frame_capture.type != "int":
            raise ManifestError(f"manifest.{where}.path captures frame as a number: {{frame:int}}")

    fps = raw.get("fps")
    if fps is not None:
        if kind != "frames":
            raise ManifestError(f"manifest.{where}.fps only applies to a frames resource")
        if isinstance(fps, bool) or not isinstance(fps, (int, float)) or not 0 < fps <= 1000:
            raise ManifestError(f"manifest.{where}.fps must be a number between 0 and 1000")
        fps = float(fps)

    time_field, time_unit, time_zone = _parse_time(
        raw.get("time"), template, kind=kind, path=path, where=where
    )

    metadata = raw.get("metadata")
    if metadata is not None:
        if kind == "table":
            raise ManifestError(f"manifest.{where}.metadata only applies to a collection")
        if not isinstance(metadata, dict):
            raise ManifestError(f"manifest.{where}.metadata must be an object")
        meta_path = _require_str(metadata.get("path"), f"{where}.metadata.path")
        try:
            compile_template(meta_path, reserved=frozenset())
        except TemplateError as exc:
            raise ManifestError(f"manifest.{where}.metadata.path: {exc}") from exc
        on = str(metadata.get("on") or "file_name").strip()
        if on not in ("file_name", "frame") and on not in names:
            raise ManifestError(
                f"manifest.{where}.metadata.on must be file_name, frame or a capture of {path!r}"
            )
        if not CAPTURE_NAME_RE.match(on):
            raise ManifestError(f"manifest.{where}.metadata.on is not a column name")
        metadata = {"path": meta_path, "on": on}

    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise ManifestError(f"manifest.{where}.options must be an object")
    _check_table_options(fmt, options, where)

    return ResourceSpec(
        id=resource_id,
        name=_require_str(raw.get("name"), f"{where}.name"),
        kind=kind,
        path=path,
        template=template,
        description=str(raw.get("description") or ""),
        datasets=datasets,
        split_by=split_by,
        format=fmt,
        extensions=extensions,
        options=dict(options),
        fps=fps,
        time=time_field,
        time_unit=time_unit,
        time_zone=time_zone,
        metadata=metadata,
        parameters=_parse_parameters(raw.get("parameters"), where=f"manifest.{where}.parameters"),
    )


def _check_table_options(fmt: str | None, options: dict[str, Any], where: str) -> None:
    """Refuse a storage resource's ``options`` its format does not read: a
    jsonl table's are read here (``sandbox/reads/json_rows.py``), so a manifest that
    names one wrongly is not listed."""
    try:
        json_rows.check_options(fmt, options)
    except json_rows.OptionError as exc:
        raise ManifestError(f"manifest.{where}.options: {exc}") from exc


def _parse_time(
    raw: object, template: Template, *, kind: str, path: str, where: str
) -> tuple[str | None, str | None, str | None]:
    """A collection's ``time``: ``(capture, unit, zone)``.

    ``time`` names the capture that is each file's time, or is an object
    ``{"capture", "unit", "timezone"}``. A date or strftime capture is a time
    as written, or with ``timezone`` a local time in that zone. An int capture
    is a time only with ``unit``: seconds, milliseconds or nanoseconds since
    1970, in UTC.
    """
    if raw is None:
        return None, None, None
    if kind == "table":
        raise ManifestError(f"manifest.{where}.time only applies to a collection")
    unit = zone = None
    if isinstance(raw, dict):
        unknown = sorted(str(key) for key in raw if key not in ("capture", "unit", "timezone"))
        if unknown:
            raise ManifestError(
                f"manifest.{where}.time reads capture, unit and timezone; it has no {', '.join(unknown)}"
            )
        name = raw.get("capture")
        if not isinstance(name, str) or not name.strip():
            raise ManifestError(f"manifest.{where}.time.capture must name a capture of {path!r}")
        name = name.strip()
        unit, zone = raw.get("unit"), raw.get("timezone")
    elif isinstance(raw, str) and raw.strip():
        name = raw.strip()
    else:
        raise ManifestError(
            f"manifest.{where}.time must be a capture's name, or an object with capture, unit and timezone"
        )
    capture = next((c for c in template.captures if c.name == name), None)
    if capture is not None and capture.type == "int":
        if zone is not None:
            raise ManifestError(
                f"manifest.{where}.time.timezone applies to a date or strftime capture; "
                f"{name!r} is a number, read in UTC with its unit"
            )
        if unit is None:
            raise ManifestError(
                f"manifest.{where}.time: {name!r} is a number, which is a time only "
                "with a unit: s, ms or ns"
            )
        if unit not in TIME_UNITS:
            raise ManifestError(f"manifest.{where}.time.unit must be one of {list(TIME_UNITS)}")
        return name, unit, None
    if capture is None or capture.type not in ("date", "datetime"):
        raise ManifestError(
            f"manifest.{where}.time must name a date or strftime capture of {path!r}, "
            "or an int capture with a unit"
        )
    if unit is not None:
        raise ManifestError(
            f"manifest.{where}.time.unit applies to an int capture; {name!r} is a date"
        )
    if zone is not None and not _known_time_zone(zone):
        raise ManifestError(
            f"manifest.{where}.time.timezone {zone!r} is not a time zone"
            + (
                "; name one as the IANA database does, such as America/Chicago"
                if _time_zones()
                else "; this machine has no time zone database"
            )
        )
    return name, None, zone


def _known_time_zone(name: object) -> bool:
    """Whether *name* is a zone of this machine's IANA database, spelled as
    the database spells it."""
    return isinstance(name, str) and bool(_TIME_ZONE_RE.match(name)) and name in _time_zones()


@functools.lru_cache(maxsize=1)
def _time_zones() -> frozenset[str]:
    """Every zone name the database knows. A name a case-insensitive disk
    would also open (``america/chicago``) is not one of them."""
    from zoneinfo import available_timezones

    return frozenset(available_timezones())


def _storage_capabilities(raw: object, resources: tuple[ResourceSpec, ...]) -> CapabilitySpec:
    """A storage or service source's capabilities follow from what it declares.

    Its formats are the formats of its resources, so a manifest does not list
    them a second time. Search filters the declared resources and needs no
    network, and every declared resource can be added.
    """
    if raw is not None and not isinstance(raw, dict):
        raise ManifestError("manifest.capabilities must be an object")
    raw = raw or {}
    if "formats" in raw:
        raise ManifestError(
            "manifest.capabilities.formats is derived from resources for a storage or service source"
        )
    base = _parse_capabilities({k: v for k, v in raw.items() if k != "formats"})
    formats = tuple(dict.fromkeys(spec.dataset_format for spec in resources))
    return CapabilitySpec(
        search=base.search,
        describe=base.describe,
        download=base.download,
        formats=formats,
        max_download_bytes=base.max_download_bytes,
        allow_off_base_distributions=False,
    )


def _parse_icon(raw: object) -> str | None:
    """Validate the icon filename. A single ``.png`` component, never a path.

    Operator-authored, but still a path, and it is the one value in this
    feature whose bytes get rendered rather than parsed. PNG-only rather than
    allowing SVG: an SVG served from the app's own origin can carry script.
    """
    if raw is None:
        return None
    name = _require_str(raw, "icon")
    if not _ICON_RE.match(name):
        raise ManifestError(
            f"manifest.icon must be a single .png filename, got {name!r}"
        )
    return name


def _parse_download_on_first_use(raw: dict[str, Any], *, where: str) -> tuple[str, ...]:
    """The optional ``downloadOnFirstUse``, checked as the package manifests'
    reader checks it (``packages/domain/download_on_first_use.py``, imported
    here as ``datasets/domain/manifest.py`` imports it). A source names only what
    is in ``tiles``, the map tiles of its photos that come with Curio."""
    from utk_curio.backend.app.packages.domain.download_on_first_use import (
        FIELD,
        DownloadOnFirstUseError,
        clean_download_on_first_use,
    )

    try:
        paths = clean_download_on_first_use(raw.get(FIELD), where=f"{where}.{FIELD}")
    except DownloadOnFirstUseError as exc:
        raise ManifestError(str(exc)) from exc
    for path in paths:
        if path.split("/")[0] != "tiles":
            raise ManifestError(
                f"{where}.{FIELD} names {path!r}: a source names only what is in tiles, the map tiles of its photos"
            )
    return paths


def _parse_manifest(raw: dict[str, Any], *, where: str) -> DiscoverySourceManifest:
    source_id = _require_str(raw.get("id"), "id")

    compatibility = raw.get("compatibility") or {}
    if not isinstance(compatibility, dict):
        raise ManifestError(f"{where}.compatibility must be an object")
    major_raw = compatibility.get("major", 1)
    try:
        major = int(major_raw)
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{where}.compatibility.major must be an integer") from exc

    try:
        SourceId.parse_dir(f"{source_id}@{major}")
    except Exception as exc:
        raise ManifestError(f"{where}.id is not a valid source id: {source_id!r}") from exc

    tags_raw = raw.get("tags") or []
    if not isinstance(tags_raw, list):
        raise ManifestError(f"{where}.tags must be an array")

    limits = raw.get("limits") or {}
    if not isinstance(limits, dict):
        raise ManifestError(f"{where}.limits must be an object")
    rpm = limits.get("requestsPerMinute", DEFAULT_REQUESTS_PER_MINUTE)
    try:
        rpm = int(rpm)
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{where}.limits.requestsPerMinute must be an integer") from exc
    if rpm <= 0:
        raise ManifestError(f"{where}.limits.requestsPerMinute must be positive")

    max_files = limits.get("maxFiles", DEFAULT_MAX_FILES)
    try:
        max_files = int(max_files)
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{where}.limits.maxFiles must be an integer") from exc
    if max_files <= 0:
        raise ManifestError(f"{where}.limits.maxFiles must be positive")
    # Lowered, never raised: the ceiling is the server's.
    max_files = min(max_files, DEFAULT_MAX_FILES)

    homepage = raw.get("homepage")
    if homepage is not None:
        homepage = _require_str(homepage, "homepage")

    provider = _parse_provider(raw.get("provider"))
    resources = _parse_resources(raw.get("resources"), provider=provider)
    source_parameters = _parse_parameters(raw.get("parameters"), where="manifest.parameters")
    _check_parameter_ids(provider.type, source_parameters, "manifest.parameters")
    if any(spec.id == "tags" for spec in source_parameters):
        raise ManifestError("manifest.parameters: tags is declared on the resource that asks for it")
    for spec in resources:
        _check_parameter_ids(provider.type, spec.parameters, f"manifest.resources[{spec.id}].parameters")
    tile_limits = _parse_tile_limits(limits, provider=provider)
    auth = _parse_auth(raw.get("auth"))
    if provider.type == "request" and auth.mode != "public":
        raise ManifestError(
            "manifest.auth.mode must be public for a request source: its service is asked for tiles with no key; "
            f"got {auth.mode!r}"
        )
    if provider.is_storage or provider.is_service:
        capabilities = _storage_capabilities(raw.get("capabilities"), resources)
    elif provider.is_model:
        if raw.get("capabilities") not in (None, {}):
            raise ManifestError("manifest.capabilities is fixed for a model source: it is searched and adds models")
        # Searched, described, and added to the Model Catalog: one "format".
        capabilities = CapabilitySpec(formats=("model",))
    else:
        capabilities = _parse_capabilities(raw.get("capabilities"))

    return DiscoverySourceManifest(
        id=source_id,
        name=_require_str(raw.get("name"), "name"),
        version=_require_str(raw.get("version"), "version"),
        major=major,
        provider=provider,
        auth=auth,
        capabilities=capabilities,
        resources=resources,
        max_files=max_files,
        tile_limits=tile_limits,
        description=str(raw.get("description") or ""),
        publisher=str(raw.get("publisher") or ""),
        homepage=homepage,
        license=str(raw.get("license") or ""),
        credit=_one_line(raw.get("credit"), "credit", MAX_CREDIT_CHARS),
        tags=tuple(str(tag) for tag in tags_raw),
        icon=_parse_icon(raw.get("icon")),
        download_on_first_use=_parse_download_on_first_use(raw, where=where),
        requests_per_minute=rpm,
        created_at=str(raw.get("createdAt") or "") or None,
        updated_at=str(raw.get("updatedAt") or "") or None,
        parameters=source_parameters,
    )


def build_manifest_dict(manifest: DiscoverySourceManifest) -> dict[str, Any]:
    """Serialise to a complete JSON-ready dict; every known key is present, but
    ``downloadOnFirstUse`` only when it names something."""
    return {
        "id": manifest.id,
        "name": manifest.name,
        "version": manifest.version,
        "compatibility": {"major": manifest.major},
        "description": manifest.description or "",
        "publisher": manifest.publisher or "",
        "homepage": manifest.homepage or None,
        "license": manifest.license or "",
        "credit": manifest.credit or None,
        "tags": list(manifest.tags),
        "icon": manifest.icon or None,
        **({"downloadOnFirstUse": list(manifest.download_on_first_use)} if manifest.download_on_first_use else {}),
        "provider": {
            "type": manifest.provider.type,
            "baseUrl": manifest.provider.base_url,
            "options": dict(manifest.provider.options),
            **({"root": manifest.provider.root} if manifest.provider.root else {}),
        },
        "auth": {
            "mode": manifest.auth.mode,
            "secretId": manifest.auth.secret_id or None,
            "scheme": manifest.auth.scheme,
            "headerName": manifest.auth.header_name or None,
            "helpUrl": manifest.auth.help_url or None,
            "valuePrefix": manifest.auth.value_prefix or None,
            **({"paramName": manifest.auth.param_name} if manifest.auth.param_name else {}),
            "label": manifest.auth.label or None,
            "placeholder": manifest.auth.placeholder or None,
            "note": manifest.auth.note or None,
            "operatorDefault": manifest.auth.operator_default,
        },
        "resources": [_resource_dict(spec) for spec in manifest.resources],
        "capabilities": {
            "search": manifest.capabilities.search,
            "describe": manifest.capabilities.describe,
            "download": manifest.capabilities.download,
            # A storage or service source's formats follow from its resources.
            **(
                {}
                if manifest.is_storage or manifest.is_service
                else {"formats": list(manifest.capabilities.formats)}
            ),
            "maxDownloadBytes": manifest.capabilities.max_download_bytes,
            "allowOffBaseDistributions": manifest.capabilities.allow_off_base_distributions,
        },
        "limits": {
            "requestsPerMinute": manifest.requests_per_minute,
            "maxFiles": manifest.max_files,
            **(
                {name: getattr(manifest.tile_limits, attribute) for name, attribute in TILE_LIMIT_FIELDS.items()}
                if manifest.tile_limits
                else {}
            ),
        },
        "createdAt": manifest.created_at or None,
        "updatedAt": manifest.updated_at or None,
        "parameters": [P.declaration_dict(spec) for spec in manifest.parameters],
    }


def _resource_dict(spec: ResourceSpec) -> dict[str, Any]:
    if spec.template is None:
        # A service resource: what to ask for, never a path.
        service: dict[str, Any] = {
            "id": spec.id,
            "name": spec.name,
            "description": spec.description,
            "kind": spec.kind,
            "format": spec.format,
            "options": dict(spec.options),
        }
        if spec.request is not None:
            service["request"] = request_form.as_dict(spec.request)
        if spec.parameters:
            service["parameters"] = [P.declaration_dict(p) for p in spec.parameters]
        return service
    out: dict[str, Any] = {
        "id": spec.id,
        "name": spec.name,
        "description": spec.description,
        "kind": spec.kind,
        "path": spec.path,
        "datasets": spec.datasets,
    }
    if spec.extensions:
        # None listed: every file the template matches.
        out["extensions"] = list(spec.extensions)
    if spec.format:
        out["format"] = spec.format
    if spec.options:
        out["options"] = dict(spec.options)
    if spec.fps is not None:
        out["fps"] = spec.fps
    if spec.time and (spec.time_unit or spec.time_zone):
        out["time"] = {"capture": spec.time}
        if spec.time_unit:
            out["time"]["unit"] = spec.time_unit
        if spec.time_zone:
            out["time"]["timezone"] = spec.time_zone
    elif spec.time:
        out["time"] = spec.time
    if spec.metadata:
        out["metadata"] = dict(spec.metadata)
    if spec.parameters:
        out["parameters"] = [P.declaration_dict(p) for p in spec.parameters]
    return out


def load_source_manifest(source_root: Path) -> DiscoverySourceManifest:
    """Read and validate, enforcing that the directory name matches the id."""
    manifest = load_source_manifest_from_dir(source_root)
    expected = manifest.dir_name
    if source_root.name != expected:
        raise ManifestError(
            f"directory name {source_root.name!r} does not match manifest id {expected!r}"
        )
    return manifest


def load_source_manifest_from_dir(source_root: Path) -> DiscoverySourceManifest:
    """Read and validate without the directory-name check."""
    manifest_path = source_root / "manifest.json"
    if not manifest_path.is_file():
        raise ManifestError(f"missing manifest.json in {source_root}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest.json is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise ManifestError("manifest.json is not valid JSON: it is nested too deep to read") from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest.json must be a JSON object")
    return _parse_manifest(raw, where="manifest.json")

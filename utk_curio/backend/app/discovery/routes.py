"""HTTP surface for the Discovery Catalog.

Conventions follow ``datasets/routes.py``: one blueprint, ``@require_auth`` on
every route, and a single error-mapping decorator applied BELOW the auth
decorator so an auth failure is never swallowed and reported as a catalog
problem.
"""

from __future__ import annotations

import functools
import hashlib

from urllib.parse import unquote

from flask import Blueprint, g, jsonify, request, send_file, url_for

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.common.safe_paths import is_within
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, SourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure import storage
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.app.users.dependencies import require_auth

discovery_bp = Blueprint("discovery_api", __name__, url_prefix="/api/discovery")
# Every JSON answer without a saved key, a leaf at a time (``sink_keys``).
discovery_bp.after_request(sink_keys.scrubbed_response)

#: An icon is page furniture. A portal mark that needs more than this is not a
#: mark, and serving arbitrary bytes from our own origin is not free.
MAX_ICON_BYTES = 256 * 1024


def _map_discovery_errors(view):
    """Turn a typed failure into its own status.

    Applied BELOW ``@require_auth`` so an auth failure is never swallowed and
    reported as a catalog problem.
    """

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except DiscoveryError as exc:
            return jsonify({"error": str(exc)}), getattr(exc, "status", 400)
        except egress.EgressRefused as exc:
            # 502: the failure is about a host we were asked to reach, not
            # about the request. The policy reason is included because it is
            # actionable ("not https", "resolves to a private address"); a
            # resolved ADDRESS never is, and is not in the message unless the
            # URL names its host by it: the address check makes its words
            # with no other address (``common/egress_policy.py``), and the
            # server's log names an address it refuses.
            return jsonify({"error": f"refused by the egress policy: {exc}"}), 502

    return wrapper


def _icon_url_for(manifest: DiscoverySourceManifest) -> str | None:
    """The icon endpoint for *manifest*, or None when there is no icon file.

    Resolved here rather than in the domain because whether a file exists is a
    storage question and what the URL looks like is a routing one. The client
    gets a URL or a null, and renders the shared source glyph for the null - so
    a source with no icon and a source whose icon was deleted look the same,
    which is the honest outcome.
    """
    path = _icon_path(manifest)
    if path is None:
        return None
    return url_for("discovery_api.source_icon", source_dir=manifest.dir_name)


def _icon_path(manifest: DiscoverySourceManifest):
    name = manifest.icon
    if not name:
        return None
    try:
        root = storage.source_dir(manifest.dir_name)
    except ValueError:
        return None
    candidate = (root / name).resolve()
    # ``_parse_icon`` already refused separators and traversal; this is the
    # check that stays correct if that grammar is ever loosened.
    if not is_within(candidate, root.resolve()) or not candidate.is_file():
        return None
    if candidate.stat().st_size > MAX_ICON_BYTES:
        return None
    return candidate


def _service(dataflow_id: str | None = None, *, to_show: bool = False) -> DiscoveryService:
    """The per-request service, carrying who is asking.

    The user is needed for two things and nothing else: the per-source rate
    limit is per account, and a portal token is an account credential. Both
    come from ``g.user``, which ``@require_auth`` has already resolved.
    *dataflow_id*, for a read of a collection's files, is the dataflow the
    caller reads it through (``DiscoveryService.collection``), and *to_show*
    is for a route that shows one of them to whoever opens it.
    """
    from utk_curio.backend.app.projects.services import _user_dir_key

    user = getattr(g, "user", None)
    return DiscoveryService(
        _user_dir_key(user) if user is not None else None,
        user=user,
        icon_url_for=_icon_url_for,
        dataflow_id=dataflow_id,
        to_show=to_show,
    )


def _resource_id(service: DiscoveryService, source_dir: str, raw: str) -> str:
    """The resource id as the client sent it.

    The server has already decoded the path once. A portal id is decoded once
    more, as it always has been. A storage id is taken as it is, since a file
    name may itself hold a ``%``, and so is a direct source's id, a link whose
    own percent escapes are part of its address.
    """
    manifest = service.get_manifest(source_dir)
    if manifest.is_storage or manifest.provider.type == "direct":
        return raw
    return unquote(raw)


@discovery_bp.route("/catalog", methods=["GET"])
@require_auth
@_map_discovery_errors
def list_discovery_catalog():
    """The source roster. Disk only - this route makes no outbound request."""
    payload = _service().list_catalog(
        q=request.args.get("q"),
        provider=request.args.get("provider"),
        auth=request.args.get("auth"),
    )
    return jsonify(payload), 200


@discovery_bp.route("/places", methods=["GET"])
@require_auth
@_map_discovery_errors
def search_discovery_places():
    """Places for an area field, from OpenStreetMap's geocoder.

    ``?q=``. Each place has its box and its own OSM name; at most one request
    a second leaves this server, and answers are kept for a day.
    """
    return jsonify(_service().search_places(request.args.get("q") or "")), 200


@discovery_bp.route("/keys", methods=["GET"])
@require_auth
@_map_discovery_errors
def list_discovery_keys():
    """The key slots API Settings lists, and which sources send each.

    Booleans only: whether this account saved one, and whether the deployment
    supplies one. A key's value never leaves the server.
    """
    return jsonify({"keys": _service().key_rows()}), 200


@discovery_bp.route("/sources/<source_dir>", methods=["GET"])
@require_auth
@_map_discovery_errors
def get_discovery_source(source_dir: str):
    return jsonify(_service().get_source(source_dir)), 200


@discovery_bp.route("/sources/<source_dir>/icon", methods=["GET"])
@require_auth
@_map_discovery_errors
def source_icon(source_dir: str):
    """Serve the portal's own mark.

    ``mimetype`` is fixed by this route rather than sniffed from the file, and
    ``nosniff`` is set, so the bytes cannot be re-interpreted as anything but
    an image no matter what they contain.
    """
    manifest = _service().get_manifest(source_dir)
    path = _icon_path(manifest)
    if path is None:
        raise SourceNotFound(f"Discovery Catalog source {source_dir!r} has no icon")
    stat = path.stat()
    etag = hashlib.sha256(f"{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()[:32]
    response = send_file(path, mimetype="image/png", conditional=True)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Disposition"] = "inline"
    response.set_etag(etag)
    return response


def _int_arg(name: str, default: int | None = None) -> int | None:
    raw = request.args.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


@discovery_bp.route("/search", methods=["GET"])
@require_auth
@_map_discovery_errors
def search_discovery():
    """Search every searchable portal at once. **Live.**

    A leg that fails is reported in ``sources[]`` and does not fail the
    request: one slow portal must not make the whole search look broken.
    """
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"error": "a search needs a query"}), 400
    payload = _service().search_all(
        q=q,
        fmt=request.args.get("format"),
        limit=_int_arg("limit"),
        provider=request.args.get("provider"),
        auth=request.args.get("auth"),
    )
    return jsonify(payload), 200


@discovery_bp.route("/sources/<source_dir>/search", methods=["GET"])
@require_auth
@_map_discovery_errors
def search_discovery_source(source_dir: str):
    """Search one portal. **Live.** The only paginated search - a fan-out has
    no coherent cursor across five independently paginating portals.

    For a storage source this lists its declared resources, from a scan of its
    files that is shared by every user and refreshed after 15 minutes or on
    ``rescan=1``. While a scan runs, the one leg in ``sources`` says
    ``scanning`` and the page asks again.
    """
    payload = _service().search_source(
        source_dir,
        q=(request.args.get("q") or "").strip(),
        fmt=request.args.get("format"),
        limit=_int_arg("limit"),
        cursor=request.args.get("cursor"),
        rescan=request.args.get("rescan") in ("1", "true"),
    )
    return jsonify(payload), 200


@discovery_bp.route("/sources/<source_dir>/resources/<path:resource_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def describe_discovery_resource(source_dir: str, resource_id: str):
    """One resource in full. **Live.**

    ``<path:>`` because a direct-URL source's resource id IS a URL. It is
    unquoted here and validated against the provider's own ``resource_id_re``
    before any URL is built from it.
    """
    service = _service()
    payload = service.describe_resource(source_dir, _resource_id(service, source_dir, resource_id))
    return jsonify(payload), 200


@discovery_bp.route(
    "/sources/<source_dir>/resources/<path:resource_id>/acquire", methods=["POST"]
)
@require_auth
@_map_discovery_errors
def acquire_discovery_resource(source_dir: str, resource_id: str):
    """Download a resource into the Data Catalog.

    ``202`` with a job when there is work to do, ``200`` with the dataset when
    this account already holds it - in which case no request was made to the
    portal at all.
    """
    body = request.get_json(silent=True) or {}
    service = _service()
    payload = service.start_acquire(
        source_dir,
        _resource_id(service, source_dir, resource_id),
        fmt=(body.get("format") or None),
        title=(body.get("title") or None),
        refresh=bool(body.get("refresh")),
        # A storage row only: keep some field values, or some of its files.
        filters=body.get("filters") or None,
        files=body.get("files"),
        # The answers to what the resource declares, such as an area.
        parameters=body.get("parameters"),
    )
    return jsonify(payload), (200 if payload.get("alreadyPresent") else 202)


@discovery_bp.route("/sources/<source_dir>/files/<path:resource_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def list_discovery_resource_files(source_dir: str, resource_id: str):
    """One page of a storage row's files, from the source's last listing.

    ``?offset=&limit=``. Each file's ``index`` is its position in the row,
    which is what ``/thumbnails/<index>/<resource_id>`` draws.
    """
    try:
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", 100))
    except ValueError:
        return jsonify({"error": "offset and limit are numbers"}), 400
    # Storage only, so the id is taken as the client sent it.
    payload = _service().storage_files(source_dir, resource_id, offset=offset, limit=limit)
    return jsonify(payload), 200


@discovery_bp.route("/collections/<dataset_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def get_discovery_collection(dataset_id: str):
    """Where a collection's files are (all local, or how many are cached) and a
    few of them, by id, for a thumbnail strip. ``?dataflowId=`` reads it
    through that dataflow (``DiscoveryService.collection``)."""
    service = _service(dataflow_id=request.args.get("dataflowId") or None)
    return jsonify(service.collection_status(dataset_id)), 200


@discovery_bp.route("/collections/<dataset_id>/cache", methods=["POST"])
@require_auth
@_map_discovery_errors
def cache_discovery_collection(dataset_id: str):
    """Fetch a bucket collection's files to this machine, so nodes can read them.

    ``202`` with a job, polled like a download; while a cache of the
    collection runs for this account, that cache's job, and nothing starts.
    ``400`` for a collection whose files are on this machine already: a
    folder's, or a service's images.
    """
    return jsonify(_service().start_cache(dataset_id)), 202


@discovery_bp.route("/jobs/<job_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def get_discovery_job(job_id: str):
    return jsonify(_service().get_job(job_id)), 200


@discovery_bp.route("/jobs/<job_id>", methods=["DELETE"])
@require_auth
@_map_discovery_errors
def cancel_discovery_job(job_id: str):
    """Ask a download to stop. Checked between chunks, so it takes effect on
    the next one rather than instantly."""
    _service().cancel_job(job_id)
    return "", 204

"""The browser's view of a collection's files.

``GET /api/datasets/<id>/media/<file_id>`` serves a thumbnail, a video's
poster or the file itself to a signed-in caller, who fetches it with their
token (the way Simple View already fetches every ``/api/`` image). The file
itself is sent from the file opened to read its type (``media.original``),
with Range and conditional answers. A photo's map tile that is not on this
machine is answered as JSON, ``{"address": "https://..."}``: the page asks its
service there, without the token (``useAuthedObjectUrl.ts``).
``<video>`` and ``<audio>`` cannot send a token, so
``POST .../link`` hands back a short-lived signed URL for one file, and
``GET /api/media/<token>`` serves it, with Range, or its thumbnail or poster,
to whoever holds it. A dashboard's page, whose viewers need no sign-in, has
links of the same kind for the files its tiles' rows name
(``projects/services.dashboard_media_links``). A
hosted guest's link names the visitor who asked for it as the names of their
datasets do (``visitor_copies.visitor_of``), never by the sign-in, and its
file is read as that visitor's (``visitor_copies.serving_visitor``).

``?dataflowId=`` reads the collection through that dataflow
(``DiscoveryService.collection``), the last one a URL names: whoever opens
it reads the files of a collection it lists, from its owner's store, and the
files the runs of its results derived, the owner's and its editors'.
``?kept=`` is the folder of the run that derived the file, which the URL of
its row names (``collections.KEPT_MEDIA``), and a link to it says the same.
"""

from __future__ import annotations

import os
import zlib

from flask import Blueprint, g, jsonify, request, send_file, url_for

from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.discovery.application import media
from utk_curio.backend.app.discovery.routes import _map_discovery_errors, _service
from utk_curio.backend.app.users.dependencies import require_auth

media_bp = Blueprint("collection_media", __name__, url_prefix="/api")
# Every JSON answer without a saved key, a leaf at a time (``sink_keys``).
media_bp.after_request(sink_keys.scrubbed_response)

_VARIANTS = ("thumb", "poster", "original")


def _served(source, mimetype: str, *, cache_seconds: int = 3600, name: str = ""):
    """*source* served inline as *mimetype*: a path, as a thumbnail the
    server drew is, or a file open to read, as a collection's file is
    (:func:`_sent`)."""
    if isinstance(source, (str, os.PathLike)):
        response = send_file(source, mimetype=mimetype, conditional=True, max_age=cache_seconds)
    else:
        response = _sent(source, mimetype, cache_seconds, name)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Disposition"] = "inline"
    response.headers["Cross-Origin-Resource-Policy"] = "same-site"
    return response


def _sent(handle, mimetype: str, cache_seconds: int, name: str):
    """The file open to read *handle* sent from that open file, as a path is
    sent: with its length, its time and an ETag of its time, length and
    *name*, and a range, a matching ETag or an unchanged time answered with
    206 or 304. The file is closed with the response, or here when no
    response is made."""
    done = False
    try:
        status = os.fstat(handle.fileno())
        response = send_file(handle, mimetype=mimetype, conditional=False, etag=False, max_age=cache_seconds)
        response.content_length = status.st_size
        response.last_modified = status.st_mtime
        response.set_etag(f"{status.st_mtime}-{status.st_size}-{zlib.adler32(name.encode('utf-8')) & 0xFFFFFFFF}")
        response = response.make_conditional(request.environ, accept_ranges=True, complete_length=status.st_size)
        done = True
        return response
    finally:
        if not done:
            handle.close()


def _serve(
    service, dataset_id: str, file_id: str, variant: str, *, kept: str | None = None, cache_seconds: int = 3600,
):
    """A collection's file as *variant*. A photo's map tile is its own
    thumbnail; one that is not here is answered with its service's address,
    for this time alone, since a run may bring it."""
    found = media.locate(service, dataset_id, file_id, kept=kept, to_draw=variant != "original")
    if found.address and variant != "poster":
        if found.local is None:
            answer = jsonify({"address": found.address})
            answer.headers["Cache-Control"] = "no-store"
            return answer
        variant = "original"
    if variant == "original":
        handle, mimetype = media.original(found)
        return _served(handle, mimetype, cache_seconds=cache_seconds, name=found.row.relpath)
    return _served(media.thumbnail(service, found, variant=variant), "image/jpeg", cache_seconds=cache_seconds)


def _dataflow_id() -> str | None:
    """The dataflow a read names, ``?dataflowId=``, if any: the last a URL
    names, the one a canvas names after a row's own URL
    (``collectionMediaPath``)."""
    named = request.args.getlist("dataflowId")
    return (named[-1] if named else None) or None


def _kept() -> str | None:
    """The folder of the run a read names, ``?kept=``."""
    return request.args.get("kept") or None


@media_bp.route("/datasets/<dataset_id>/media/<file_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def collection_media(dataset_id: str, file_id: str):
    variant = request.args.get("variant") or "thumb"
    if variant not in _VARIANTS:
        return jsonify({"error": f"variant must be one of {', '.join(_VARIANTS)}"}), 400
    return _serve(_service(dataflow_id=_dataflow_id(), to_show=True), dataset_id, file_id, variant, kept=_kept())


@media_bp.route("/datasets/<dataset_id>/media/<file_id>/link", methods=["POST"])
@require_auth
@_map_discovery_errors
def collection_media_link(dataset_id: str, file_id: str):
    """A URL a ``<video>`` or ``<audio>`` element can play, valid for ten minutes."""
    from utk_curio.backend.app.projects import visitor_copies

    service = _service(dataflow_id=_dataflow_id(), to_show=True)
    handle, _mimetype = media.original(media.locate(service, dataset_id, file_id, kept=_kept()))
    handle.close()  # opened to check what the link will serve, which it opens again
    user = getattr(g, "user", None)
    visitor = visitor_copies.visitor_of() if visitor_copies.copies_for(user) else None
    token = media.sign(
        getattr(user, "id", None), service.user_key, dataset_id, file_id, service.dataflow_id, visitor=visitor,
        kept=_kept(),
    )
    return jsonify({
        "url": url_for("collection_media.signed_media", token=token),
        "expiresIn": media.LINK_TTL_SECONDS,
    }), 200


@media_bp.route("/media/<token>", methods=["GET"])
@_map_discovery_errors
def signed_media(token: str):
    """One file, to whoever holds a link minted by its owner in the last ten
    minutes, found as the link's account finds it: a hosted guest's as the
    visitor the link names, whatever sign-in the request sends, and one a
    run derived in the folder the link names.
    ``?variant=`` asks for its ``thumb`` or ``poster``, as the media route
    serves them; the file itself, ``original``, with none."""
    from utk_curio.backend.app.discovery.service import DiscoveryService, _user_by_id
    from utk_curio.backend.app.projects import visitor_copies

    variant = request.args.get("variant") or "original"
    if variant not in _VARIANTS:
        return jsonify({"error": f"variant must be one of {', '.join(_VARIANTS)}"}), 400
    claims = media.verify(token)
    user = _user_by_id(claims.get("u")) if claims.get("u") is not None else None
    service = DiscoveryService(claims["k"], user=user, dataflow_id=claims.get("df"), to_show=True)
    with visitor_copies.serving_visitor(claims.get("v")):
        return _serve(service, claims["d"], claims["f"], variant, kept=claims.get("kept"), cache_seconds=0)


@media_bp.route("/discovery/sources/<source_dir>/thumbnails/<int:index>/<path:resource_id>", methods=["GET"])
@require_auth
@_map_discovery_errors
def discovery_row_thumbnail(source_dir: str, index: int, resource_id: str):
    """A thumbnail of one of a storage row's files, by its position in the row.

    The row's id and a position, never a path: the files are the ones the
    source's last listing found for that row, in the order its Files list
    shows them. A row's samples are its first few.
    """
    from utk_curio.backend.app.discovery.application import scan
    from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound

    service = _service()
    manifest = service.get_manifest(source_dir)
    sample = scan.listings.sample(
        manifest, resource_id, index, scope=service._listing_scope(manifest)
    )
    if sample is None:
        raise ResourceNotFound("no such file; list the source again")
    path = media.sample_thumbnail(
        manifest,
        service._storage_for(manifest),
        sample,
        user_key=service.user_key if manifest.auth.uses_token else None,
    )
    return _served(path, "image/jpeg", cache_seconds=3600)

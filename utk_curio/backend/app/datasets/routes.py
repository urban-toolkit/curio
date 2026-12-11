"""HTTP routes for the decoupled dataset catalog service."""

from __future__ import annotations

import contextlib
import functools
import shutil

from flask import Blueprint, g, jsonify, request, send_file

from utk_curio.common.sent_files import folder_removed_once_open
from utk_curio.sandbox.reads import ReadRefused

from utk_curio.backend.app.datasets.schemas.requests import (
    normalize_live_outputs_list,
    parse_live_outputs,
)
from utk_curio.backend.app.datasets.application.owner_operations import tell_added_to_a_dataflow
from utk_curio.backend.app.datasets.service import DatasetCatalogError, DatasetCatalogService
# The operator's publish switch, read where every catalog gate reads it.
from utk_curio.backend.app.packages.routes import common as packages_routes_common
from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.backend.app.projects.services import ProjectError
from utk_curio.backend.app.users.dependencies import get_current_token, require_auth
from utk_curio.common import json_text


datasets_bp = Blueprint("datasets_api", __name__, url_prefix="/api")


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _map_catalog_errors(fn):
    """Translate service-layer exceptions into JSON error responses.

    Centralizes the mapping every catalog route shares: catalog/project errors
    carry their own status (default 400); a missing dataflow is 404; a read
    refused 503, one that cannot be made now (``reads.ReadRefused``), an
    import's read inbox folder or copies, and an Export's folder, its
    GeoJSON's read and its zip opened to be sent among them, is 503 in its
    words.
    Applied below ``require_auth`` so auth failures are not swallowed here.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (DatasetCatalogError, ProjectError) as exc:
            return _error(str(exc), getattr(exc, "status", 400))
        except NotFoundError:
            return _error("Dataflow not found", 404)
        except ReadRefused as exc:
            if exc.status != 503:
                raise
            return _error(str(exc), 503)

    return wrapper


def _service() -> DatasetCatalogService:
    """The catalog as this request's caller sees it: an output the request
    names is read only if the caller may (``PathResolver.readable_outputs``)."""
    return DatasetCatalogService(getattr(g, "user", None), sign_in=get_current_token())


def _dataflow_id_from_request() -> str | None:
    return request.args.get("dataflowId") or request.args.get("projectId")


@datasets_bp.route("/datasets/catalog", methods=["GET"])
@require_auth
@_map_catalog_errors
def list_dataset_catalog():
    include_hub = request.args.get("includeHub", "true").lower() not in {"0", "false", "no"}
    # Fold OSM per-layer datasets into one bundle-shaped group entry (drawer);
    # off by default so surfaces like the palette keep the individual layers.
    group_osm = request.args.get("groupOsm", "false").lower() in {"1", "true", "yes"}
    # Live outputs (base64 JSON) are the current execution outputs the frontend
    # holds before the manifest is saved, so computed datasets appear immediately
    # after node execution.
    service = _service()
    live_outputs = service.readable_live_outputs(parse_live_outputs(request.args.get("liveOutputs")))
    payload = service.list_catalog(
        dataflow_id=_dataflow_id_from_request(),
        q=request.args.get("q") or None,
        fmt=request.args.get("format") or None,
        origin=request.args.get("origin") or None,
        sort=request.args.get("sort", "recent"),
        include_hub=include_hub,
        live_outputs=live_outputs,
        group_osm=group_osm,
    )
    return jsonify(payload), 200


@datasets_bp.route("/datasets/<dataset_id>", methods=["GET"])
@require_auth
@_map_catalog_errors
def get_dataset(dataset_id: str):
    service = _service()
    payload = service.get_dataset(
        dataset_id,
        dataflow_id=_dataflow_id_from_request(),
        live_outputs=service.readable_live_outputs(parse_live_outputs(request.args.get("liveOutputs"))),
        resolve_producer=True,
    )
    return jsonify(payload), 200


@datasets_bp.route("/datasets/<dataset_id>/preview", methods=["GET"])
@require_auth
@_map_catalog_errors
def preview_dataset(dataset_id: str):
    # Parse pagination in isolation: a ValueError here is genuinely a bad query
    # param and returns 400 immediately, so it is not confused with a ValueError
    # raised deep inside preview parsing (e.g. a UnicodeDecodeError on a
    # zlib-compressed output).
    part = request.args.get("part")
    try:
        row_limit = max(1, min(int(request.args.get("rowLimit", "50")), 500))
        offset = max(0, int(request.args.get("offset", "0")))
        part_index = max(0, int(part)) if part is not None else None
    except ValueError:
        return _error("rowLimit, offset and part must be integers")

    service = _service()
    payload = service.preview(
        dataset_id,
        dataflow_id=_dataflow_id_from_request(),
        live_outputs=service.readable_live_outputs(parse_live_outputs(request.args.get("liveOutputs"))),
        row_limit=row_limit,
        offset=offset,
        part_index=part_index,
    )
    return jsonify(payload), 200


@datasets_bp.route("/datasets/<dataset_id>/extent", methods=["GET"])
@require_auth
@_map_catalog_errors
def dataset_extent(dataset_id: str):
    """``{datasetId, title, box}``: the WGS84 box the dataset covers, or a null
    box when it has no geometry."""
    return jsonify(_service().extent(dataset_id)), 200


@datasets_bp.route("/datasets/<dataset_id>/usage", methods=["GET"])
@require_auth
@_map_catalog_errors
def dataset_usage(dataset_id: str):
    """Dataflows (across the user's projects) that use this dataset. The id
    of a layer group with layers in the account's own store folders answers
    404 naming them, as its delete does
    (``DatasetCatalogService.refuse_a_layer_group``)."""
    service = _service()
    service.refuse_a_layer_group(dataset_id, "ask the usage of")
    dataflows = service.dataset_usage(dataset_id)
    return jsonify({"dataflows": dataflows}), 200


@datasets_bp.route("/datasets/<dataset_id>/download", methods=["GET"])
@require_auth
@_map_catalog_errors
def download_dataset(dataset_id: str):
    service = _service()
    target = service.download_target(
        dataset_id,
        dataflow_id=_dataflow_id_from_request(),
        live_outputs=service.readable_live_outputs(parse_live_outputs(request.args.get("liveOutputs"))),
    )

    data = target.get("data")
    if data is not None:
        from io import BytesIO

        return send_file(
            BytesIO(data),
            as_attachment=True,
            download_name=target["download_name"],
            mimetype=target.get("mimetype") or "application/octet-stream",
        )
    # A zip of a dataset's parts is written for this download alone, in a
    # folder of its own (``cleanup``), which goes as soon as the response
    # holds the zip open. A dataset's own file has no such folder. The zip
    # is what a read made: one that cannot be opened now is refused 503
    # (``reads.made_file_opened_now``); a dataset's own file opens as it is.
    from utk_curio.backend.app import reads

    cleanup = target.get("cleanup")

    def remove() -> None:
        if cleanup:
            shutil.rmtree(cleanup, ignore_errors=True)

    try:
        with reads.made_file_opened_now() if cleanup else contextlib.nullcontext():
            response = send_file(
                target["path"],
                as_attachment=True,
                download_name=target["download_name"],
                mimetype=target.get("mimetype"),
            )
    except Exception:
        remove()
        raise
    return folder_removed_once_open(response, remove) if cleanup else response


@datasets_bp.route("/datasets/import", methods=["POST"])
@require_auth
@_map_catalog_errors
def import_dataset():
    """Import the uploaded file: 201 with the dataset, 200 with the one the
    account holds already. An import that raises
    ``sandbox_client.SandboxTransportError``, its read's sandbox not asked
    or its answer broken off or timed out on its way
    (``reads.not_imported``), answers with that error's status in its
    words: 502 for an answer that broke off and 504 for one that timed out,
    saying nothing was imported
    (``test_an_import_whose_sandbox_answer_breaks_off_or_times_out_answers_so_and_imports_nothing``),
    and 502 in the sandbox's client's words alone for a read the sandbox
    answered 401
    (``test_an_import_whose_read_the_sandbox_answers_401_answers_502_in_the_clients_words``)."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    file = request.files.get("file")
    if file is None:
        return _error("No file part")
    try:
        payload = _service().import_dataset(
            file,
            dataflow_id=request.form.get("dataflowId") or request.form.get("projectId"),
            title=request.form.get("title") or None,
            source_updated_at=_parse_source_updated_at(request.form.get("sourceUpdatedAt")),
            discovery_source=_parse_discovery_source(request.form.get("discoverySource")),
        )
    except SandboxTransportError as broken:
        return _error(str(broken), broken.status)
    return jsonify(payload), 200 if payload.get("alreadyPresent") else 201


def _parse_discovery_source(raw: str | None) -> dict | None:
    """Where a file the person downloaded themselves came from, as JSON. An
    unreadable value is no provenance, never a failed import."""
    if not raw or not raw.strip():
        return None
    try:
        value = json_text.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _parse_source_updated_at(raw: str | None) -> str | None:
    """Normalize the client-supplied source-file last-modified value to ISO.

    Accepts an epoch-milliseconds string (``File.lastModified``) or an ISO
    string. Returns ``None`` for absent/unparseable input so a bad value never
    fails the import — the source date is simply treated as unknown.
    """
    if not raw or not raw.strip():
        return None
    value = raw.strip()
    try:
        # Epoch milliseconds from the browser's File.lastModified.
        from utk_curio.backend.app.datasets.infrastructure.catalog_utils import (
            iso_from_timestamp,
        )

        return iso_from_timestamp(int(value) / 1000)
    except (ValueError, TypeError, OverflowError, OSError):
        # Fall back to treating it as an already-ISO string.
        return value


@datasets_bp.route("/datasets/publish", methods=["POST"])
@require_auth
@_map_catalog_errors
def publish_dataset():
    if not packages_routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH:
        return packages_routes_common.catalog_publish_disabled()
    body = request.get_json(silent=True) or {}
    dataset_id = body.get("datasetId")
    if not dataset_id:
        return _error("datasetId is required")
    service = _service()
    payload = service.publish_dataset(
        dataset_id,
        body,
        dataflow_id=body.get("dataflowId") or body.get("projectId"),
        live_outputs=service.readable_live_outputs(normalize_live_outputs_list(body.get("liveOutputs"))),
    )
    return jsonify(payload), 201


@datasets_bp.route("/datasets/publish/<dataset_id>", methods=["DELETE"])
@require_auth
@_map_catalog_errors
def unpublish_dataset(dataset_id: str):
    # The route, not the service: deleting a dataset unpublishes it through
    # the service, and the switch must not strand a user's own dataset.
    if not packages_routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH:
        return packages_routes_common.catalog_publish_disabled()
    payload = _service().unpublish_dataset(
        dataset_id,
        dataflow_id=_dataflow_id_from_request(),
    )
    return jsonify(payload), 200


@datasets_bp.route("/dataflows/<dataflow_id>/datasets/install", methods=["POST"])
@require_auth
@_map_catalog_errors
def install_dataset(dataflow_id: str):
    body = request.get_json(silent=True) or {}
    dataset_id = body.get("datasetId")
    if not dataset_id:
        return _error("datasetId is required")
    # sourceItem: optional, for ephemeral computed datasets (live outputs) not yet
    # in the persisted catalog. nodeTitle: the producing node's display label,
    # resolved client-side, so a computed dataset keeps its node name across
    # publish → uninstall → reinstall (the original manifest is gone by then).
    payload = _service().install_dataset(
        dataflow_id,
        dataset_id,
        source_item=body.get("sourceItem") or None,
        node_title=body.get("nodeTitle") or None,
    )
    # Her own Add to project settles an editor's request for the dataset,
    # which asks for what the dataflow lists now, as her Apply of it would.
    from utk_curio.backend.app.projects import editor_requests as projects_editor_requests
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.services import _user_dir_key

    projects_editor_requests.settle_listed(g.user, dataflow_id, "datasets", dataset_id)
    # What waited for a dataset of the dataflow stops waiting, as the agents
    # registered (``owner_operations.when_added_to_a_dataflow``): the dataflow
    # the add wrote, under the store it wrote it in, a hosted guest's own copy.
    tell_added_to_a_dataflow(_user_dir_key(g.user), visitor_copies.for_request(g.user, dataflow_id, make=False))
    return jsonify(payload), 200


@datasets_bp.route("/datasets/defaults", methods=["GET"])
@require_auth
@_map_catalog_errors
def list_dataset_defaults():
    """The user's "in all projects" dataset ids.

    The Data Catalog page reads this to mark cards, exactly as the Node Catalog
    page reads ``GET /api/packages/defaults``: membership is a separate fetch,
    not a field on each catalog row, because it is a property of the ACCOUNT
    rather than of the dataset.
    """
    from utk_curio.backend.app.datasets import defaults as dataset_defaults
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(g.user)
    return jsonify({"datasets": sorted(dataset_defaults.load_dataset_defaults(user_key))}), 200


@datasets_bp.route("/datasets/defaults", methods=["POST"])
@require_auth
@_map_catalog_errors
def add_dataset_to_defaults():
    """Add a dataset to every project, present and future."""
    body = request.get_json(silent=True) or {}
    dataset_id = body.get("datasetId")
    if not dataset_id:
        return _error("datasetId is required")
    return jsonify(_service().install_dataset_to_defaults(dataset_id)), 200


@datasets_bp.route("/datasets/defaults/<dataset_id>", methods=["DELETE"])
@require_auth
@_map_catalog_errors
def remove_dataset_from_defaults(dataset_id: str):
    """Stop seeding it into new projects, and detach it from existing ones.

    Detach only - the dataset itself stays in the account catalog. Deleting it
    outright is ``DELETE /datasets/<id>``.
    """
    return jsonify(_service().remove_dataset_from_defaults(dataset_id)), 200


@datasets_bp.route("/dataflows/<dataflow_id>/datasets/<dataset_id>", methods=["DELETE"])
@require_auth
@_map_catalog_errors
def uninstall_dataset(dataflow_id: str, dataset_id: str):
    """Remove from project: the owner's, or an invited editor's, which takes
    the dataset out of the dataflow and leaves the owner's store alone."""
    payload = _service().uninstall_dataset(dataflow_id, dataset_id)
    return jsonify(payload), 200


@datasets_bp.route("/datasets/<dataset_id>", methods=["DELETE"])
@require_auth
@_map_catalog_errors
def delete_dataset(dataset_id: str):
    """Permanently delete an account-level dataset from the user's catalog.

    Distinct from project uninstall (``DELETE
    /dataflows/<id>/datasets/<id>``), which only detaches the dataset from one
    dataflow and keeps the account asset.
    """
    payload = _service().delete_dataset(dataset_id)
    return jsonify(payload), 200

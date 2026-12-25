"""The package build pipeline on the wire: capabilities, build, install, and the developer-only publish to the catalog.

Presentation layer of the packages package (memo dev/143, B4): handlers parse (``schemas.requests``),
call the use case and serialize (``schemas.responses``); every exception is mapped once by
``_map_package_errors``. Registered on ``packages_bp`` and imported by ``routes/__init__.py``.
"""

from __future__ import annotations

from flask import jsonify, request, send_file

from utk_curio.common.sent_files import folder_removed_once_open
from utk_curio.backend.app.users.dependencies import require_auth
from utk_curio.backend.app.packages.application import (
    factory_install as packages_factory_install,
    function_nodes as packages_function_nodes,
    publishing as packages_publishing,
)
from utk_curio.backend.app.packages.routes import common as routes_common
from utk_curio.backend.app.packages.routes.common import _map_package_errors, packages_bp, user_key
from utk_curio.backend.app.packages.routes.store import _installed_payload
from utk_curio.backend.app.packages.schemas import requests
from utk_curio.backend.app.packages.schemas.responses import package_payload


@packages_bp.route("/factory/capabilities", methods=["GET"])
@require_auth
@_map_package_errors
def factory_capabilities():
    """Which factory features are usable (controlled by deployment env)."""
    return jsonify({"catalogPublish": routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH}), 200


@packages_bp.route("/factory/publish-catalog", methods=["POST"])
@require_auth
@_map_package_errors
def factory_publish_catalog():
    """Publish the caller's installed ``{dirName}`` into ``<repo_root>/packages/``.

    Allowed by default; set ``CURIO_ALLOW_FACTORY_CATALOG_PUBLISH`` to ``0``,
    ``false``, ``no``, or ``off`` to disable. Writes the same directory layout
    Sideload installs use; may trigger hot reload of the Flask process when
    watchers observe the catalog.
    """
    if not routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH:
        return routes_common.catalog_publish_disabled()
    body = request.get_json(silent=True) or {}
    result, catalog_path = packages_publishing.publish_installed_to_catalog(
        user_key(), requests.catalog_dir_name(body), replace=requests.replace_flag(body),
    )
    return jsonify({
        "package": package_payload(result.manifest, package_mtime_path=catalog_path),
        "integrity": result.integrity,
        "replacedExisting": result.replaced_existing,
        "catalogDir": str(catalog_path),
    }), 201


@packages_bp.route("/factory/build", methods=["POST"])
@require_auth
@_map_package_errors
def factory_build():
    """Validate a draft and return the produced ``.curio.zip``, written to a
    file in a folder of its own and streamed from it: a model package carries
    its weights. The folder goes as soon as the response holds the file open
    (``sent_files.folder_removed_once_open``)."""
    built, cleanup = packages_factory_install.build_draft_for_download(
        user_key(), request.get_json(silent=True) or {},
    )
    try:
        response = send_file(built.path, mimetype="application/zip", max_age=0)
    except Exception:
        cleanup()
        raise
    folder_removed_once_open(response, cleanup)
    response.headers["Content-Disposition"] = f'attachment; filename="{built.filename}"'
    response.headers["X-Curio-Package-Dir"] = built.manifest.dir_name
    response.headers["X-Curio-Package-Version"] = built.manifest.version
    return response


@packages_bp.route("/factory/functions", methods=["GET"])
@require_auth
@_map_package_errors
def factory_functions():
    """New node from a Python function: the functions installed packages' modules define."""
    return jsonify({"packages": packages_function_nodes.package_functions(user_key())}), 200


@packages_bp.route("/factory/function-template", methods=["POST"])
@require_auth
@_map_package_errors
def factory_function_template():
    """The template of a node that calls one of those functions, for the
    dialog to add to a package through ``/factory/install``."""
    args = requests.function_template(request.get_json(silent=True) or {})
    return jsonify(packages_function_nodes.write_function_template(user_key(), *args)), 200


@packages_bp.route("/factory/install", methods=["POST"])
@require_auth
@_map_package_errors
def factory_install():
    """Build a draft and immediately install it for the current user — the
    wizard's "Save and install", dependency step included. ``copiedModel``
    names the model a new package of a node that loads one copied, and
    ``broughtPackages`` the packages the shared catalog added with a node of
    someone else's dataflow. One that needs a package only the dataflow's
    owner has is a 409, whose ``errorParts`` are the message cut at the names
    it holds."""
    key = user_key()
    draft = request.get_json(silent=True) or {}
    built, result = packages_factory_install.install_draft(key, draft, replace=requests.replace_flag(draft))
    body = {**_installed_payload(key, result), "filename": built.filename}
    if built.copied_model:
        body["copiedModel"] = built.copied_model
    if built.brought and "dependencyError" not in body:
        body["broughtPackages"] = [{"dirName": dir_name, "name": name} for dir_name, name in built.brought.items()]
    return jsonify(body), 201

"""Flask blueprint: /api/projects - all endpoints require @require_auth."""
from __future__ import annotations

from dataclasses import asdict
from flask import Blueprint, current_app, g, jsonify, request

from utk_curio.backend.app.users.dependencies import get_current_token, require_auth
from utk_curio.backend.app.projects import services
from utk_curio.backend.app.projects import visitor_copies
from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.backend.app.projects.schemas import (
    OutputRef,
    ProjectCreate,
    ProjectUpdate,
)
from utk_curio.backend.app.projects.services import ProjectError

projects_bp = Blueprint("projects_api", __name__, url_prefix="/api/projects")


def _error(msg: str, status: int = 400):
    return jsonify({"error": msg}), status


# ---------------------------------------------------------------------------
# POST /api/projects - create
# ---------------------------------------------------------------------------
@projects_bp.route("", methods=["POST"])
@require_auth
def create_project():
    body = request.get_json(silent=True) or {}
    try:
        data = ProjectCreate(
            name=body.get("name", ""),
            spec=body.get("spec", {}),
            outputs=[
                OutputRef(**o) if isinstance(o, dict) else o
                for o in body.get("outputs", [])
            ],
            description=body.get("description"),
            thumbnail_accent=body.get("thumbnail_accent", "peach"),
            copy_of=body.get("copy_of"),
            results=body.get("results") or [],
        )
    except (ValueError, TypeError) as exc:
        return _error(str(exc))

    try:
        detail = services.save_project(g.user, data, sign_in=get_current_token())
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify(asdict(detail)), 201


# ---------------------------------------------------------------------------
# POST /api/projects/:id/keep-guest-copy - a guest's work, in their account
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/keep-guest-copy", methods=["POST"])
@require_auth
def keep_guest_copy(project_id: str):
    """Copy into the caller's account a dataflow every hosted guest opens as
    one of them left it, their own copy with its results, or the dataflow
    itself with none (``services.keep_guest_copy``), as a create does. The body
    names the guest by their own live sign-in, ``{"guest_token"}``, which the
    page held before they made the account."""
    body = request.get_json(silent=True)
    try:
        detail = services.keep_guest_copy(
            g.user, project_id, body.get("guest_token") if isinstance(body, dict) else None,
        )
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(asdict(detail)), 201


def _optional_int(value):
    """``None`` for anything that is not a whole number, so a malformed basis
    is "no opinion" rather than a 400 — the guard's default is today's
    behaviour, and refusing the request would be a worse answer than not
    checking it."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# PUT /api/projects/:id - update
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>", methods=["PUT"])
@require_auth
def update_project(project_id: str):
    body = request.get_json(silent=True) or {}
    raw_outputs = None
    if "outputs" in body and body.get("outputs") is not None:
        raw_outputs = [
            OutputRef(**o) if isinstance(o, dict) else o
            for o in body.get("outputs", [])
        ]
    try:
        data = ProjectUpdate(
            spec=body.get("spec") if "spec" in body else None,
            outputs=raw_outputs,
            name=body.get("name"),
            description=body.get("description"),
            thumbnail_accent=body.get("thumbnail_accent"),
            # dev/124: the counter this client last synced with. Accepted in
            # either spelling because the wire is camelCase and the dataclass
            # is not; absent means unchecked.
            base_revision=_optional_int(
                body.get("baseRevision", body.get("base_revision"))
            ),
            categories=body.get("categories"),
            # A tab bound to the dataflow's doc sends its history, not the dataflow.
            history=body.get("history"),
        )
    except (ValueError, TypeError) as exc:
        return _error(str(exc))

    try:
        # A hosted guest's rename names their own copy (visitor_copies.py),
        # and renames or categorizes their own new dataflow; update_project
        # refuses their other saves.
        detail = services.update_for_visitor(g.user, project_id, data)
        if detail is None:
            detail = services.update_project(g.user, project_id, data, sign_in=get_current_token())
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify(asdict(detail)), 200


# ---------------------------------------------------------------------------
# POST /api/projects/:id/outputs - the outputs a canvas holds
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/outputs", methods=["POST"])
@require_auth
def record_outputs(project_id: str):
    """The outputs the owner's canvas holds that the dataflow records (after a
    run in the browser, a pin, a scenario), recorded in its manifest and the
    account's Data Catalog. No tab saves the dataflow, which its doc keeps.
    Answered with the dataflow's categories as it is now, which the canvas
    title shows, as a save's answer carried them (``GET .../categories``)."""
    body = request.get_json(silent=True) or {}
    raw = body.get("outputs")
    if not isinstance(raw, list):
        return _error("'outputs' must list a node's output each")
    try:
        outputs = [OutputRef(**o) if isinstance(o, dict) else o for o in raw]
    except TypeError as exc:
        return _error(str(exc))
    warnings: list = []
    try:
        recorded = services.record_node_outputs(
            g.user, project_id, outputs, warnings, sign_in=get_current_token(), canvas=True,
        )
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify({
        "outputs": [asdict(ref) for ref in recorded],
        "dataset_install_warnings": warnings,
        "categories": services.dataflow_categories(project_id),
    }), 200


# ---------------------------------------------------------------------------
# GET /api/projects/:id/categories - the categories the canvas title shows
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/categories", methods=["GET"])
@require_auth
def get_categories(project_id: str):
    """The dataflow's categories as it is now, for every tab that opens it:
    the owner's, an invited editor's and a watcher's, as the shared read
    serves the dataflow to anyone who opens its link. No save answers them
    any more, so its tabs ask again as it changes. A hosted guest's are its
    own copy's (visitor_copies.py)."""
    try:
        categories = services.dataflow_categories(project_id, user=g.user)
    except NotFoundError:
        return _error("Project not found", 404)
    return jsonify({"categories": categories}), 200


# ---------------------------------------------------------------------------
# PUT /api/projects/:id/name - an invited editor's rename
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/name", methods=["PUT"])
@require_auth
def rename_shared_dataflow(project_id: str):
    """The dataflow's name, from an invited editor's canvas: the project row
    and the dataflow both, as the owner's name-only PUT renames them."""
    body = request.get_json(silent=True) or {}
    try:
        answer = services.rename_shared_dataflow(g.user, project_id, body.get("name"))
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify(answer), 200


# ---------------------------------------------------------------------------
# PUT /api/projects/:id/dashboard/layout - the dashboard's Save layout
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/dashboard/layout", methods=["PUT"])
@require_auth
def save_dashboard_layout(project_id: str):
    body = request.get_json(silent=True) or {}
    try:
        answer = services.save_dashboard_layout(g.user, project_id, body.get("tiles"))
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify(answer), 200


# ---------------------------------------------------------------------------
# GET /api/projects - list
# ---------------------------------------------------------------------------
@projects_bp.route("", methods=["GET"])
@require_auth
def list_projects():
    # ``?scope=`` is no longer read: every value it accepted returned the same
    # set once Archive went (#261), so the parameter and the "Recent" tab that
    # sent it were removed (#286). An old client still passing it is ignored
    # rather than rejected — it was always getting these rows anyway.
    sort = request.args.get("sort", "last_opened")
    try:
        summaries = services.list_projects(g.user, sort=sort)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify([asdict(s) for s in summaries]), 200


# ---------------------------------------------------------------------------
# GET /api/projects/:id - detail and saved outputs
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>", methods=["GET"])
@require_auth
def get_project(project_id: str):
    """The dataflow, its spec and its outputs: the saved ones, or, with
    ``?results=last``, the results its canvas was left with, as a canvas
    opens it (``services.load_project``). A hosted guest's canvas opens one of
    Curio's here, and their own copy of it once they have one
    (visitor_copies.py), and their own new dataflow, which is not found for
    anyone else. An account opens one of Curio's by its link
    (:func:`get_shared_project`): here it is not found.

    ``copy_id`` names a hosted guest's own copy of a dataflow every guest
    opens, made or not yet, which the guest's canvas names in its requests and
    its room's socket from then on, and its dashboard in its requests;
    ``null`` for anyone else. The read itself names the dataflow, and any
    backend process answers it. ``owner`` is ``curio``, in the answer for one
    of Curio's dataflows alone."""
    try:
        result = services.load_project(
            g.user, project_id, last_results=request.args.get("results") == "last",
        )
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify({
        "project": asdict(result["project"]),
        "spec": result["spec"],
        "outputs": result["outputs"],
        "copy_id": result.get("copy_id"),
        **({"owner": result["owner"]} if "owner" in result else {}),
    }), 200


# ---------------------------------------------------------------------------
# GET /api/projects/:id/shared - link-based public read (no auth)
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/shared", methods=["GET"])
def get_shared_project(project_id: str):
    """The dataflow for anyone who opens its link, with its saved outputs,
    or, with ``?results=last``, each node's last result, whoever of its owner
    and her editors ran it, as a canvas opens it
    (``services.load_shared_project``). ``owner`` is ``curio``, in the answer
    for one of Curio's dataflows alone."""
    from utk_curio.backend.app.users.dependencies import get_current_user

    last_results = request.args.get("results") == "last"
    try:
        result = services.load_shared_project(
            project_id, user=get_current_user() if last_results else None, last_results=last_results,
        )
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify({
        "project": asdict(result["project"]),
        "spec": result["spec"],
        "outputs": result["outputs"],
        **({"owner": result["owner"]} if "owner" in result else {}),
    }), 200


# ---------------------------------------------------------------------------
# /api/projects/:id/editors - who the owner invited to edit (projects/access.py)
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/editors", methods=["GET"])
@require_auth
def list_editors(project_id: str):
    """The dataflow's editors, for its owner alone: anyone else is told it is
    not found, as the other owner routes tell them, and a guest is refused."""
    from utk_curio.backend.app.projects import access

    try:
        editors = access.list_editors(g.user, project_id)
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify({"editors": editors}), 200


@projects_bp.route("/<project_id>/editors", methods=["POST"])
@require_auth
def add_editor(project_id: str):
    """Invite an account by ``{"username": ...}``; answers with the list."""
    from utk_curio.backend.app.projects import access

    body = request.get_json(silent=True) or {}
    username = body.get("username")
    try:
        editors = access.add_editor(g.user, project_id, username if isinstance(username, str) else "")
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify({"editors": editors}), 201


@projects_bp.route("/<project_id>/editors/<int:user_id>", methods=["DELETE"])
@require_auth
def remove_editor(project_id: str, user_id: int):
    """Take an editor off the list; answers with the list."""
    from utk_curio.backend.app.projects import access

    try:
        editors = access.remove_editor(g.user, project_id, user_id)
    except NotFoundError:
        return _error("Not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify({"editors": editors}), 200


# ---------------------------------------------------------------------------
# GET /api/projects/:id/outputs/{get,get-preview,raster,output-file} - a
# canvas's reads
# ---------------------------------------------------------------------------
def _output_read(project_id: str):
    """``(the read, None)`` of the output the request names on this
    dataflow's canvas, as the caller reads it (``output_reads.output_read``),
    or ``(None, the error to answer)``."""
    from utk_curio.backend.app.projects import output_reads

    file_name = request.args.get("fileName")
    if not file_name:
        return None, ("No artifact id specified", 400)
    try:
        return output_reads.output_read(g.user, project_id, file_name, sign_in=get_current_token()), None
    except NotFoundError:
        return None, _error("Project not found", 404)


def _relayed(project_id: str, read) -> dict:
    """What a relay of *read* names beside its file: its saved output's file
    and whom it is made for, the account ``output_reads.reader_account``
    names, with those whose files it reads for it."""
    from utk_curio.backend.app.projects import output_reads

    return {"saved_path": read.saved_path, "account": output_reads.reader_account(g.user, project_id, read),
            "owners": read.owners}


@projects_bp.route("/<project_id>/outputs/get", methods=["GET"])
@require_auth
def get_output(project_id: str):
    """``/get`` for an output on this dataflow's canvas."""
    from utk_curio.backend.app.api.routes import relay_artifact

    read, error = _output_read(project_id)
    return error or relay_artifact(read.file_name, read.session, **_relayed(project_id, read))


@projects_bp.route("/<project_id>/outputs/get-preview", methods=["GET"])
@require_auth
def get_output_preview(project_id: str):
    """``/get-preview`` for an output on this dataflow's canvas."""
    from utk_curio.backend.app.api.routes import relay_preview

    read, error = _output_read(project_id)
    return error or relay_preview(read.file_name, read.session, **_relayed(project_id, read))


@projects_bp.route("/<project_id>/outputs/raster", methods=["GET"])
@require_auth
def get_output_raster(project_id: str):
    """``/raster`` for a raster on this dataflow's canvas."""
    from utk_curio.backend.app.api.routes import relay_raster

    read, error = _output_read(project_id)
    return error or relay_raster(read.file_name, read.session, **_relayed(project_id, read))


@projects_bp.route("/<project_id>/outputs/output-file", methods=["GET"])
@require_auth
def get_output_file(project_id: str):
    """``/output-file`` for the file an output on this dataflow's canvas
    names, a Data Export's. One that is no result of this dataflow, as a copy
    shows its original's, is read as ``/output-file`` reads it."""
    from utk_curio.backend.app.api.routes import relay_output_file
    from utk_curio.backend.app.runs import kept

    read, error = _output_read(project_id)
    if error:
        return error
    session = read.session if read.last else kept.read_session(g.user.id, read.file_name, get_current_token())
    return relay_output_file(read.file_name, session)


# ---------------------------------------------------------------------------
# /api/projects/:id/map-tiles - an output on this canvas as map tiles
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/map-tiles", methods=["POST"])
@require_auth
def link_map_tiles(project_id: str):
    """``{fileName, part}``: a link to the map tiles of a raster, or of a
    table of a raster collection's files, on this dataflow's canvas
    (``map_tiles.linked`` says what it answers)."""
    from utk_curio.backend.app.projects import map_tiles

    return map_tiles.linked(
        lambda asked: map_tiles.on_a_canvas(g.user, project_id, asked, sign_in=get_current_token())
    )


@projects_bp.route("/<project_id>/map-tiles/<z>/<x>/<y>", methods=["GET"])
def map_tile(project_id: str, z: str, x: str, y: str):
    """One map tile of a link given on this dataflow's canvas or dashboard,
    opened by the link's token alone, ``?t=``: a map sends no sign-in with a
    tile (``map_tiles.tile``)."""
    from utk_curio.backend.app.projects import map_tiles

    return map_tiles.tile(project_id, z, x, y)


# ---------------------------------------------------------------------------
# GET /api/projects/:id/dashboard - everything a standalone dashboard carries
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/dashboard", methods=["GET"])
def get_dashboard_payload(project_id: str):
    """The spec and the rows for one dashboard, in a single response.

    Unauthenticated for the same reason ``/shared`` is: a dashboard is opened by
    whoever holds the link, and this serves exactly what that page would have
    fetched piecemeal anyway.

    A dashboard whose rows will not fit in a page is a 413 carrying the
    breakdown, not a truncated payload. Falling back to fetching would produce a
    page that looks standalone and is not, and the owner would only find out
    when somebody opened it where the server is unreachable.

    A tile whose saved output, or a raster of it, could not be read is a 503
    that says to try again, not a page with that tile drawn without it (#941).

    Every refusal names the dataflow too: the page server carries a refusal in
    the page instead of the data (``cli/static_server.py``), and the page shows
    it under the dataflow's name.

    ``copy_id`` names a hosted guest's own copy of a dataflow every guest
    opens, made or not yet, as ``GET /api/projects/<id>`` answers it: the page
    names it in its requests from then on. ``null`` for anyone else.

    ``signed_out`` is whether the page was asked for with no sign-in. Such a
    page sends none for as long as it is open (``src/utils/authApi.ts``,
    ``getToken``): another tab can sign its visitor in as a hosted guest
    meanwhile, whose copy the page does not name.

    ``hosted_guest`` is whether the page is a hosted guest's own: of their
    copy of an example, made or not yet, or of a new dataflow of theirs. Such
    a page goes on sending that guest's sign-in, which alone opens what it
    shows, until it is over: another tab can sign its visitor in to an account
    meanwhile. A guest's page of an account's dataflow is as anyone's.
    """
    from utk_curio.backend.app.projects.dashboard_payload import (
        DashboardCannotBeStandaloneError,
        DashboardOutputUnreadableError,
        DashboardTooLargeError,
    )

    try:
        payload = services.build_standalone_dashboard(project_id)
    except NotFoundError:
        return _error("Project not found", 404)
    except DashboardCannotBeStandaloneError as exc:
        # A tile that loads its own data cannot be published as a page that
        # needs no server. Named here so the owner can move the data upstream,
        # where its output is saved and travels with the page.
        return jsonify({"error": exc.describe(), "tiles": exc.offenders, "name": exc.name}), 409
    except DashboardOutputUnreadableError as exc:
        return jsonify({"error": exc.describe(), "nodes": exc.offenders, "name": exc.name}), 503
    except DashboardTooLargeError as exc:
        return jsonify({
            "error": exc.describe(),
            "name": exc.name,
            "totalBytes": exc.total_bytes,
            "limitBytes": exc.limit_bytes,
            "heaviest": [
                {
                    "nodeId": w.node_id,
                    "bytes": w.bytes,
                    "dataType": w.data_type,
                }
                for w in exc.weights[:10]
            ],
        }), 413
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    payload["signed_out"] = get_current_token() is None
    payload["hosted_guest"] = bool(payload["copy_id"]) or visitor_copies.dashboard_new(project_id) is not None

    # Not jsonify, which sorts every key: the payload puts each embedded
    # frame's columns back in the frame's own order (#1166), and sorting them
    # again here would show a table's columns alphabetically.
    return current_app.response_class(
        current_app.json.dumps(payload, sort_keys=False, separators=(",", ":")),
        status=200, mimetype=current_app.json.mimetype,
    )


def _a_media_file(value) -> bool:
    """Whether *value* names one file as a dashboard's page asks a link for it."""
    return (
        isinstance(value, dict)
        and isinstance(value.get("datasetId"), str) and isinstance(value.get("fileId"), str)
        and (value.get("kept") is None or isinstance(value.get("kept"), str))
    )


# ---------------------------------------------------------------------------
# POST /api/projects/:id/dashboard/media - links to the files a tile's rows show
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/dashboard/media", methods=["POST"])
def get_dashboard_media_links(project_id: str):
    """``{fileName, files: [{datasetId, fileId, kept}]}``: links to the files
    of *files* that the rows of *fileName*, an output a pinned tile of this
    dashboard reads, name, which its page reads them through
    (``services.dashboard_media_links``): ``GET /api/media/<token>``, with
    ``?variant=`` for a thumbnail or a poster. 200 with ``{links: [{datasetId,
    fileId, kept, url}], expiresIn}``, a file the rows do not name left out;
    404 for an output no tile of the dashboard reads; 400 for another body.

    Unauthenticated, as the payload is: whoever holds the dashboard's link
    sees its tiles, their images and videos among them. A hosted guest's
    links name the visitor who asked, as their own links do."""
    from flask import url_for

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.users.dependencies import get_current_user

    body = request.get_json(silent=True) or {}
    file_name, files = body.get("fileName"), body.get("files")
    if (
        not isinstance(file_name, str) or not file_name or not isinstance(files, list)
        or len(files) > services.MAX_DASHBOARD_MEDIA_FILES or not all(_a_media_file(f) for f in files)
    ):
        return _error(
            f"Name an output as fileName and at most {services.MAX_DASHBOARD_MEDIA_FILES} files "
            "as files, each with its datasetId, fileId and kept.", 400,
        )
    visitor = visitor_copies.visitor_of() if visitor_copies.copies_for(get_current_user()) else None
    try:
        signed = services.dashboard_media_links(project_id, file_name, files, visitor=visitor)
    except NotFoundError as exc:
        return _error(str(exc), 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)
    return jsonify({
        "links": [
            {"datasetId": dataset_id, "fileId": file_id, "kept": kept,
             "url": url_for("collection_media.signed_media", token=token)}
            for dataset_id, file_id, kept, token in signed
        ],
        "expiresIn": media.LINK_TTL_SECONDS,
    }), 200


# ---------------------------------------------------------------------------
# GET /api/projects/:id/dashboard/can-edit - may this session edit the layout
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/dashboard/can-edit", methods=["GET"])
@require_auth
def can_edit_dashboard(project_id: str):
    """Whether this session may edit the dashboard's layout: yes or no.

    A dashboard page served with its data has no session of its own, and names
    no account. A browser that holds a session asks here, and the page offers
    Edit layout, Save layout and Arrange on a yes. The answer is the gate a
    save of the layout passes (``services.may_save``), so the controls appear
    exactly where Save layout would be accepted, and it says nothing else about
    the dataflow: an unknown one is a no.
    """
    return jsonify({"canEdit": services.may_save(g.user, project_id)}), 200


# ---------------------------------------------------------------------------
# DELETE /api/projects/:id
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>", methods=["DELETE"])
@require_auth
def delete_project(project_id: str):
    try:
        services.delete_project(g.user, project_id)
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return "", 204


# ---------------------------------------------------------------------------
# POST /api/projects/:id/duplicate
# ---------------------------------------------------------------------------
@projects_bp.route("/<project_id>/duplicate", methods=["POST"])
@require_auth
def duplicate_project(project_id: str):
    try:
        detail = services.duplicate_project(g.user, project_id)
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)

    return jsonify(asdict(detail)), 201


# ---------------------------------------------------------------------------
# /api/projects/:id/history - the dataflow's history, for its owner and the
# editors the owner invited (services.project_history and the rest)
# ---------------------------------------------------------------------------
def _history_answer(answer, status: int = 200):
    try:
        return jsonify(answer()), status
    except NotFoundError:
        return _error("Project not found", 404)
    except ProjectError as exc:
        return _error(str(exc), exc.status)


@projects_bp.route("/<project_id>/history", methods=["GET"])
@require_auth
def get_history(project_id: str):
    """The dataflow's versions, the one on the canvas, and whether you may
    clear the history."""
    return _history_answer(lambda: services.project_history(g.user, project_id))


@projects_bp.route("/<project_id>/history/nodes/<node_id>", methods=["GET"])
@require_auth
def get_node_history(project_id: str, node_id: str):
    """A node's runs and edits, each with its code."""
    return _history_answer(lambda: services.node_history(g.user, project_id, node_id))


@projects_bp.route("/<project_id>/history/nodes/<node_id>/runs", methods=["POST"])
@require_auth
def post_node_run(project_id: str, node_id: str):
    """A run of the node: ``{code, inputs, outputs, startTime, endTime}``."""
    body = request.get_json(silent=True) or {}
    return _history_answer(lambda: services.record_run(g.user, project_id, node_id, body), 201)


@projects_bp.route("/<project_id>/history/nodes/<node_id>/edits", methods=["POST"])
@require_auth
def post_node_edit(project_id: str, node_id: str):
    """An edit made in the node's body: ``{label, code}``, *code* the code it made."""
    body = request.get_json(silent=True) or {}
    return _history_answer(lambda: services.record_edit(g.user, project_id, node_id, body), 201)


@projects_bp.route("/<project_id>/history/nodes/<node_id>/code", methods=["POST"])
@require_auth
def post_node_code(project_id: str, node_id: str):
    """Put code back in the node if it still holds what you saw:
    ``{from, code, label}``; 409 when someone changed it after."""
    body = request.get_json(silent=True) or {}
    return _history_answer(lambda: services.write_node_code(g.user, project_id, node_id, body))


@projects_bp.route("/<project_id>/changes", methods=["POST"])
@require_auth
def post_changes(project_id: str):
    """A program's change: ``{from, to, label}``, parts of the dataflow as it
    read them and as it wants them; 409 when someone changed one after."""
    body = request.get_json(silent=True)
    return _history_answer(lambda: services.change_dataflow(g.user, project_id, body if isinstance(body, dict) else {}))


@projects_bp.route("/<project_id>/history/saved", methods=["POST"])
@require_auth
def post_saved_version(project_id: str):
    """File > Save: a version named Saved."""
    return _history_answer(lambda: services.record_saved(g.user, project_id), 201)


@projects_bp.route("/<project_id>/history/<point_id>/put-back", methods=["POST"])
@require_auth
def post_put_back(project_id: str, point_id: str):
    """Put a version back on the canvas, for every tab."""
    return _history_answer(lambda: services.put_back_version(g.user, project_id, point_id))


@projects_bp.route("/<project_id>/history/clear", methods=["POST"])
@require_auth
def post_clear_history(project_id: str):
    """The owner clears the history before a version: ``{before}``."""
    body = request.get_json(silent=True) or {}
    before = body.get("before")
    if not isinstance(before, str) or not before:
        return _error("Name the version to keep the history from (before).")
    return _history_answer(lambda: services.clear_history(g.user, project_id, before))

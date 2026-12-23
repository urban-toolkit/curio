"""Auth blueprint: /api/auth/* endpoints and /api/config/public."""

from __future__ import annotations

from urllib.parse import urlsplit

from flask import Blueprint, g, jsonify, request

from utk_curio.backend.config import (
    ALLOW_GUEST_LOGIN,
    BACKEND_URL,
    COLLAB_CORS_ORIGINS,
    COLLAB_NAMESPACE,
    CURIO_NO_AUTH,
    CURIO_NO_PROJECT,
    CURIO_DEFAULT_SAVE_NODE_OUTPUT,
    CURIO_ENV,
    CURIO_SHARED_GUEST_USERNAME,
)
from utk_curio.backend.app.users.dependencies import get_current_token, require_auth
from utk_curio.backend.app.users.schemas import SignInIn, SignUpIn, UserPatchIn
from utk_curio.backend.app.users.services import (
    AuthError,
    get_me,
    patch_me,
    signin_shared_guest,
    signin_guest,
    signin_password,
    signout,
    signup,
)
from utk_curio.backend.app.users import rate_limit

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
config_bp = Blueprint("config_public", __name__, url_prefix="/api/config")


@auth_bp.route("/<path:path>", methods=["OPTIONS"])
@auth_bp.route("/", methods=["OPTIONS"], defaults={"path": ""})
def auth_preflight(path):
    return "", 204


@config_bp.route("/<path:path>", methods=["OPTIONS"])
@config_bp.route("/", methods=["OPTIONS"], defaults={"path": ""})
def config_preflight(path):
    return "", 204


def _ip() -> str:
    return request.remote_addr or "0.0.0.0"


def _auth_disabled_response():
    return jsonify({"error": "User auth is disabled."}), 403


def _own_page(origin: str | None) -> bool:
    """Whether *origin*, a request's ``Origin`` header, is Curio's own page's.
    A program sends none, and passes too."""
    if origin is None:
        return True
    host = urlsplit(origin).hostname
    if not host:  # "null", from a page whose browser names no address
        return False
    return (
        host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", urlsplit(BACKEND_URL).hostname)
        or origin in [listed.strip() for listed in COLLAB_CORS_ORIGINS.split(",")]
    )


@auth_bp.route("/signup", methods=["POST"])
def signup_route():
    if CURIO_NO_AUTH:
        return _auth_disabled_response()
    body = request.get_json(silent=True) or {}
    data = SignUpIn(
        name=body.get("name", ""),
        username=body.get("username", ""),
        password=body.get("password", ""),
        email=body.get("email"),
    )
    try:
        result = signup(data)
        return jsonify(result.to_dict()), 201
    except AuthError as e:
        return jsonify({"error": e.message}), e.status


@auth_bp.route("/signin", methods=["POST"])
def signin_route():
    if CURIO_NO_AUTH:
        return _auth_disabled_response()
    body = request.get_json(silent=True) or {}
    raw_identifier = body.get("identifier")
    # A username holds no spaces, so spaces around one are a slip; a value that
    # is not text (null, a number) is no identifier, not the text it prints as.
    identifier = raw_identifier.strip() if isinstance(raw_identifier, str) else ""
    password = body.get("password", "")

    if not rate_limit.can_attempt(_ip(), identifier):
        return jsonify({"error": "Too many attempts. Try again later."}), 429

    data = SignInIn(identifier=identifier, password=password)
    try:
        result = signin_password(data)
        rate_limit.record_attempt(_ip(), identifier, success=True)
        return jsonify(result.to_dict()), 200
    except AuthError as e:
        rate_limit.record_attempt(_ip(), identifier, success=False)
        return jsonify({"error": e.message}), e.status


@auth_bp.route("/signin/guest", methods=["POST"])
def signin_guest_route():
    if CURIO_NO_AUTH:
        return _auth_disabled_response()
    try:
        result = signin_guest(
            ALLOW_GUEST_LOGIN, existing_token=get_current_token()
        )
        return jsonify(result.to_dict()), 200
    except AuthError as e:
        return jsonify({"error": e.message}), e.status


@auth_bp.route("/signin/auto-guest", methods=["POST"])
def signin_auto_guest_route():
    if not CURIO_NO_AUTH or not _own_page(request.headers.get("Origin")):
        return jsonify({"error": "Auto guest signin is unavailable."}), 403
    try:
        result = signin_shared_guest(existing_token=get_current_token())
        return jsonify(result.to_dict()), 200
    except AuthError as e:
        return jsonify({"error": e.message}), e.status


@auth_bp.route("/signout", methods=["POST"])
@require_auth
def signout_route():
    if CURIO_NO_AUTH:
        return jsonify({"error": "Sign out is disabled while user auth is off."}), 403
    auth_header = request.headers.get("Authorization", "")
    token = auth_header[7:] if auth_header.startswith("Bearer ") else auth_header
    signout(token)
    return jsonify({"message": "Signed out."}), 200


@auth_bp.route("/me", methods=["GET"])
@require_auth
def me_get_route():
    user_out = get_me(g.user)
    return jsonify(user_out.to_dict()), 200


#: The single LLM configuration the account row used to hold. Its fields are
#: refused by name, so an old client learns where they went.
_LLM_FIELDS = ("llm_api_type", "llm_base_url", "llm_api_key", "llm_model")


@auth_bp.route("/me", methods=["PATCH"])
@require_auth
def me_patch_route():
    body = request.get_json(silent=True) or {}
    retired = sorted(k for k in _LLM_FIELDS if k in body)
    if retired:
        return jsonify({"error": (
            f"{', '.join(retired)} are not account fields: LLM settings are LLM "
            "configurations, managed in API Settings (/api/agents/llm)."
        )}), 400
    data = UserPatchIn(
        name=body.get("name"),
        email=body.get("email"),
        type=body.get("type"),
        source_keys=body.get("source_keys"),
    )
    try:
        user_out = patch_me(g.user, data)
        return jsonify(user_out.to_dict()), 200
    except AuthError as e:
        return jsonify({"error": e.message}), e.status


@config_bp.route("/public", methods=["GET"])
def public_config_route():
    return jsonify(
        {
            "allow_guest_login": ALLOW_GUEST_LOGIN,
            "curio_no_auth": CURIO_NO_AUTH,
            "curio_no_project": CURIO_NO_PROJECT,
            "skip_project_page": CURIO_NO_PROJECT,
            "curio_env": CURIO_ENV,
            "shared_guest_username": CURIO_SHARED_GUEST_USERNAME,
            "collab_namespace": COLLAB_NAMESPACE,
            "default_save_node_output": CURIO_DEFAULT_SAVE_NODE_OUTPUT,
        }
    ), 200

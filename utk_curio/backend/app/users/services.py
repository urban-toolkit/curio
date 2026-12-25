"""Business logic for authentication and user management."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from utk_curio.backend.extensions import commit_with_retry, db
from utk_curio.backend.app.users.models import CURIO_TYPE, User
from utk_curio.backend.app.users.schemas import (
    AuthOut,
    SignInIn,
    SignUpIn,
    UserOut,
    UserPatchIn,
)
from utk_curio.backend.app.users import repositories as repo
from utk_curio.backend.app.users import security
from utk_curio.backend.app.users import source_keys
from utk_curio.backend.app.users.capabilities import token_refusal
from utk_curio.backend.config import (
    CURIO_SHARED_GUEST_NAME,
    CURIO_SHARED_GUEST_USERNAME,
)


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _user_out(u: User) -> UserOut:
    return UserOut(
        id=u.id,
        username=u.username,
        name=u.name,
        email=u.email,
        profile_image=u.profile_image,
        type=u.type,
        is_guest=u.is_guest,
        has_source_keys={secret_id: True for secret_id in source_keys.saved_for(u)},
    )


def _auth_out(u: User) -> AuthOut:
    session = repo.create_session(u.id)
    return AuthOut(user=_user_out(u), token=session.token)


def _auth_out_with_token(u: User, token: str) -> AuthOut:
    return AuthOut(user=_user_out(u), token=token)


def _shared_guest_user() -> User:
    user = repo.user_by_username(CURIO_SHARED_GUEST_USERNAME)
    if user and not user.is_guest:
        raise AuthError(
            f"Shared guest username {CURIO_SHARED_GUEST_USERNAME!r} is already in use.",
            500,
        )
    if user:
        if user.type != "guest" or user.name != CURIO_SHARED_GUEST_NAME:
            def _normalize() -> None:
                user.type = "guest"
                user.name = CURIO_SHARED_GUEST_NAME
                user.is_guest = True

            commit_with_retry(_normalize)
        return user
    return repo.create_user(
        username=CURIO_SHARED_GUEST_USERNAME,
        name=CURIO_SHARED_GUEST_NAME,
        is_guest=True,
        type="guest",
    )


#: The username of Curio's own account, which sign-up refuses whatever its
#: case, and the one it has where a person's account already holds that name:
#: no sign-up makes it (``schemas.USERNAME_RE``).
CURIO_USERNAME = "curio"
_CURIO_OTHER_USERNAME = "curio-examples"


def ensure_curio_account() -> User:
    """Curio's own account, made when there is none: the owner of the
    dataflows Curio ships (``projects/seed.py``), which a start with
    ``--with-examples`` makes. It has no password, so nobody signs in to it
    (:func:`signin_password`), and it is no guest: it has its own store, as an
    account's, under its id. Found by its marker, never by its name."""
    account = repo.curio_account()
    if account is not None:
        return account
    held = repo.user_by_username(CURIO_USERNAME) is not None
    return repo.create_user(
        username=_CURIO_OTHER_USERNAME if held else CURIO_USERNAME, name="Curio", type=CURIO_TYPE,
    )


def signup(data: SignUpIn) -> AuthOut:
    errors = data.validate()
    if errors:
        raise AuthError("; ".join(errors))

    if data.username.lower() == CURIO_USERNAME or repo.user_by_identifier(data.username):
        raise AuthError("Username already taken.", 409)

    if data.email and repo.user_by_identifier(data.email.strip()):
        raise AuthError("Email already registered.", 409)

    try:
        user = repo.create_user(
            username=data.username,
            name=data.name,
            email=data.email.strip() if data.email else None,
            password_hash=security.hash_password(data.password),
            type="programmer",
        )
    except IntegrityError:
        db.session.rollback()
        raise AuthError("Username or email already taken.", 409)
    # The agents every account has by default. Never raises. No dataflow comes
    # with them: the account's gallery lists Curio's (projects/seed.py).
    from utk_curio.backend.app.projects.services import seed_default_agents

    seed_default_agents(user)
    return _auth_out(user)


def signin_password(data: SignInIn) -> AuthOut:
    errors = data.validate()
    if errors:
        raise AuthError("; ".join(errors))

    user = repo.user_by_identifier(data.identifier)
    if not user or not user.password_hash:
        raise AuthError("Invalid credentials.", 401)

    if not security.verify_password(user.password_hash, data.password):
        raise AuthError("Invalid credentials.", 401)

    return _auth_out(user)


def signin_shared_guest(existing_token: str | None = None) -> AuthOut:
    user = _shared_guest_user()
    if existing_token:
        session = repo.session_by_token(existing_token)
        if session and not session.is_expired and session.user_id == user.id:
            repo.touch_session(session)
            return _auth_out_with_token(user, session.token)
    return _auth_out(user)


def signin_guest(allowed: bool, existing_token: str | None = None) -> AuthOut:
    if not allowed:
        raise AuthError("Guest login is not available.", 403)
    return signin_shared_guest(existing_token=existing_token)


def signout(token: str) -> None:
    repo.invalidate_session(token)


def get_me(user: User) -> UserOut:
    return _user_out(user)


def patch_me(user: User, data: UserPatchIn) -> UserOut:
    if data.email and data.email.strip():
        holder = repo.user_by_identifier(data.email.strip())
        if holder is not None and holder.id != user.id:
            raise AuthError("Email already registered.", 409)

    # An account's type is its own to write, but this one is what Curio finds
    # its own account by, whose code runs for everyone who opens its dataflows.
    if data.type == CURIO_TYPE:
        raise AuthError("That type is Curio's own account's.", 400)

    if data.source_keys is not None:
        _save_source_keys(user, data.source_keys)

    # The assignments are inside the retried unit: a rollback reverts them
    # along with the transaction, so committing a second time without
    # re-applying them would silently save nothing.
    def _apply() -> None:
        _apply_profile_patch(user, data)

    commit_with_retry(_apply)
    return _user_out(user)


def _save_source_keys(user: User, changes: object) -> None:
    """Save or remove the account's Data source keys, by the secret id a
    Discovery Catalog source declares. All of them are checked before any is
    written."""
    from utk_curio.backend.app.discovery import service as discovery

    try:
        checked = source_keys.check_changes(changes)
    except source_keys.SourceKeyError as exc:
        raise AuthError(str(exc), exc.status)
    if not checked:
        return
    # A key is kept only for a key some source sends.
    declared = discovery.declared_keys()
    unknown = sorted(secret_id for secret_id in checked if secret_id not in declared)
    if unknown:
        raise AuthError(f"No Discovery Catalog source on this Curio sends {', '.join(unknown)}.", 400)
    # Refused out loud rather than quietly dropped: a UI that accepts the
    # value and discards it leaves the user believing they are authenticated
    # when they are not.
    refusal = token_refusal(user, " and ".join(f"the {declared[secret_id]}" for secret_id in sorted(checked)))
    if refusal:
        raise AuthError(refusal, 403)
    try:
        source_keys.save_for(user, changes)
    except source_keys.SourceKeyError as exc:
        raise AuthError(str(exc), exc.status)


def _apply_profile_patch(user: User, data: UserPatchIn) -> None:
    if data.name is not None:
        user.name = data.name
    if data.email is not None:
        user.email = data.email.strip() or None
    if data.type is not None:
        user.type = data.type

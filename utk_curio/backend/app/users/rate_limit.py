"""IP / identifier-based rate limiting backed by the AuthAttempt table."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from utk_curio.backend.extensions import commit_with_retry, db
from utk_curio.backend.app.users.models import AuthAttempt

WINDOW_SECONDS = 600  # 10 minutes
MAX_FAILURES = 5


def can_attempt(ip: str, identifier: str) -> bool:
    """Whether this address may try this identifier now: fewer than
    ``MAX_FAILURES`` failures in the window since its last successful sign-in.
    Every attempt stays on record, since the monitor counts them."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=WINDOW_SECONDS)
    last_success = (
        db.session.query(func.max(AuthAttempt.id))
        .filter(
            AuthAttempt.ip == ip,
            AuthAttempt.identifier == identifier,
            AuthAttempt.success == True,  # noqa: E712
            AuthAttempt.created_at >= cutoff,
        )
        .scalar()
    ) or 0
    count = (
        AuthAttempt.query.filter(
            AuthAttempt.ip == ip,
            AuthAttempt.identifier == identifier,
            AuthAttempt.success == False,  # noqa: E712
            AuthAttempt.created_at >= cutoff,
            AuthAttempt.id > last_success,
        ).count()
    )
    return count < MAX_FAILURES


def record_attempt(ip: str, identifier: str, success: bool) -> None:
    def _apply() -> None:
        attempt = AuthAttempt(ip=ip, identifier=identifier, success=success)
        db.session.add(attempt)

    # Reads the recent attempts, then writes one: the shape that loses the
    # race under concurrent sign-ins (see extensions.commit_with_retry).
    commit_with_retry(_apply)

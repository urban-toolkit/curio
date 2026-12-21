"""Tests for rate limiting via AuthAttempt table."""

import pytest

from utk_curio.backend.app.users.rate_limit import (
    MAX_FAILURES,
    can_attempt,
    record_attempt,
)


class TestRateLimit:
    def test_allows_under_threshold(self, app):
        with app.app_context():
            for _ in range(MAX_FAILURES - 1):
                record_attempt("127.0.0.1", "alice", success=False)
            assert can_attempt("127.0.0.1", "alice") is True

    def test_blocks_at_threshold(self, app):
        with app.app_context():
            for _ in range(MAX_FAILURES):
                record_attempt("127.0.0.1", "alice", success=False)
            assert can_attempt("127.0.0.1", "alice") is False

    def test_success_does_not_count(self, app):
        with app.app_context():
            for _ in range(MAX_FAILURES):
                record_attempt("127.0.0.1", "alice", success=True)
            assert can_attempt("127.0.0.1", "alice") is True

    def test_success_clears_earlier_failures(self, app):
        with app.app_context():
            for _ in range(MAX_FAILURES - 1):
                record_attempt("127.0.0.1", "alice", success=False)
            record_attempt("127.0.0.1", "alice", success=True)
            for _ in range(MAX_FAILURES - 1):
                record_attempt("127.0.0.1", "alice", success=False)
            assert can_attempt("127.0.0.1", "alice") is True

    @pytest.mark.parametrize(
        "ip, identifier",
        [("127.0.0.1", "mallory"), ("10.0.0.9", "alice")],
        ids=["another-account", "another-address"],
    )
    def test_a_sign_in_elsewhere_leaves_the_count_alone(self, app, ip, identifier):
        # Only a sign-in to this name from this address starts its count over.
        with app.app_context():
            for _ in range(MAX_FAILURES):
                record_attempt("127.0.0.1", "alice", success=False)
            record_attempt(ip, identifier, success=True)
            assert can_attempt("127.0.0.1", "alice") is False

    def test_failures_after_a_sign_in_still_lock_it(self, app):
        with app.app_context():
            record_attempt("127.0.0.1", "alice", success=False)
            record_attempt("127.0.0.1", "alice", success=True)
            for _ in range(MAX_FAILURES):
                record_attempt("127.0.0.1", "alice", success=False)
            assert can_attempt("127.0.0.1", "alice") is False

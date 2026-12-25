"""The sandbox session that tags what a kept run makes, the folder an account's
is in, and the header a read's session goes to the sandbox in.

A node's artifacts carry the session that made them (``sandbox/util/parsers.py``
``save_to_duckdb``). A run whose outputs are kept (``backend/app/runs/kept.py``),
a dashboard viewer's among them, runs each step in a session of its own, in
this shape, and the backend asks the sandbox to forget that session when the
kept output expires. The sandbox forgets only sessions of this shape, so no
mistake can reach a sign-in's artifacts.

The session of a run of a dataflow by its owner or an editor ends with the key
of the account its result goes in, the shared guest's (``guest``) or a user's
id. It names the folder of that account that holds the result and nothing else
(:func:`results_folder`), which the sandbox writes and reads
(``sandbox/util/results.py``). A path is made of nothing but the exact shape
:func:`new_session_id` writes.

The session a read is made under, a sign-in's or a kept run's, goes to the
sandbox in :data:`SESSION_HEADER`, never in the URL, which a request line, a
log line and a transport's error name (``backend/app/execution/
sandbox_client.sandbox_request``, ``sandbox/app/api.py``).
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from utk_curio.common.state_folder import state_folder

PREFIX = "kept-"
#: A kept run's session: its 32 digits, then, for a result in an account, a dot
#: and the account's storage key, as ``sandbox/isolation/accounts.uid_of``
#: reads one.
_PATTERN = re.compile(r"kept-([0-9a-f]{32})(?:\.(guest|[1-9][0-9]{0,15}))?")

#: The folder of an account's that holds its results, a folder each.
RESULTS = "results"

#: The header the backend names the session a read of the sandbox is made
#: under in.
SESSION_HEADER = "X-Curio-Session"


def new_session_id(account: str | None = None) -> str:
    """A fresh session for one step of a kept run. *account* is the storage key
    of the account its result goes in (:func:`results_folder`); with none, it
    goes in the store every other output is in."""
    session = PREFIX + uuid.uuid4().hex
    if account is None:
        return session
    if not isinstance(account, str) or account_of(f"{session}.{account}") is None:
        raise ValueError(f"not an account's storage key: {account!r}")
    return f"{session}.{account}"


def _read(value: object) -> re.Match | None:
    return _PATTERN.fullmatch(value) if isinstance(value, str) else None


def is_kept_session(value: object) -> bool:
    """Whether *value* is a session :func:`new_session_id` made."""
    return _read(value) is not None


def account_of(value: object) -> str | None:
    """The key of the account the result of the kept session *value* is in;
    None for a session that names none."""
    read = _read(value)
    return read[2] if read is not None else None


def results_folder(session: object) -> Path:
    """The folder of the result the kept session *session* made, in the account
    it names: ``<state>/users/<key>/results/<its 32 digits>/``. ValueError for
    a session that names no account."""
    read = _read(session)
    if read is None or read[2] is None:
        raise ValueError("not a session that names an account")
    return accounts_folder() / read[2] / RESULTS / read[1]


def accounts_folder() -> Path:
    """The folder that holds each account's, by its storage key
    (``user_storage.users_base`` is the backend's word for it)."""
    return state_folder() / "users"

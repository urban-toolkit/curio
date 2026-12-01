"""Accounts, dataflows and sockets for the collaboration tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from utk_curio.backend import extensions as _ext

NAMESPACE = "/collab"


def make_user(username: str, *, is_guest: bool = False):
    """Create a User + active UserSession; return ``(user, session)``."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), is_guest=is_guest)
    _ext.db.session.add(user)
    _ext.db.session.commit()
    session = UserSession(
        user_id=user.id,
        token=f"tok-{username}-{user.id}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        last_seen_at=datetime.now(timezone.utc),
        active=True,
    )
    _ext.db.session.add(session)
    _ext.db.session.commit()
    return user, session


def make_project(owner, project_id: str | None = None) -> str:
    """A dataflow *owner* owns, as its row alone; its id."""
    from utk_curio.backend.app.projects.models import Project

    project = Project(
        id=project_id or str(uuid4()), user_id=owner.id,
        name="Shared", slug=f"shared-{uuid4().hex[:8]}", folder_path="",
    )
    _ext.db.session.add(project)
    _ext.db.session.commit()
    return project.id


def invite(project_id: str, owner, editor) -> None:
    """*owner* invites *editor* to edit the dataflow, as the Share menu does."""
    from utk_curio.backend.app.projects import access

    access.add_editor(owner, project_id, editor.username)


def connect(socketio, application, token: str):
    client = socketio.test_client(application, namespace=NAMESPACE, auth={"token": token})
    assert client.is_connected(namespace=NAMESPACE)
    return client


def join(client, project_id: str) -> dict:
    return client.emit("join_session", {"projectId": project_id}, namespace=NAMESPACE, callback=True)


def drain(*clients) -> None:
    for client in clients:
        client.get_received(namespace=NAMESPACE)


def received(client, name: str) -> list:
    """The payloads of the *name* events *client* got since it last read."""
    return [e["args"][0] for e in client.get_received(namespace=NAMESPACE) if e["name"] == name]


def _record_end(data: bytes) -> int:
    """Where the first record of a log's *data* ends: a length, as a varint,
    then that many bytes (``dataflow_docs._records``)."""
    length = shift = at = 0
    while True:
        byte = data[at]
        at += 1
        length |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return at + length


def log_fails(monkeypatch, docs, *, appends: int = 1, skip: int = 0, records: int | None = None,
              truncate_fails: bool = False) -> list:
    """The doc server *docs*' next *appends* appends to a doc's update log,
    after the next *skip*, fail as a full disk fails a write: nothing of the
    append reaches the file, or, with *records*, that many of its records
    whole and one byte of the next, and then the write raises ``ENOSPC``.
    With *truncate_fails*, the append's own taking off of what reached the
    file fails too (``EIO``), so what reached it stays there.
    Only the doc module's own ``open`` is patched, which the log's append
    alone calls; every other file of the doc is written through ``pathlib``.
    The paths the failed appends wrote to, in order."""
    import builtins
    import errno

    appended = [0]
    failed: list = []

    class _Full:
        """A file of the log whose disk fills as *records* says."""

        def __init__(self, real):
            self._real = real
            self._written = 0
            #: How many bytes of the append reach the file: known from its
            #: first record's length, once the append's first bytes come.
            self._room = 0 if records is None else None

        def __getattr__(self, name):
            return getattr(self._real, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return self._real.__exit__(*exc)

        def write(self, data) -> int:
            data = bytes(data)
            if self._room is None:
                end = 0
                for _ in range(records):
                    end += _record_end(data[end:])
                self._room = end + 1
            fits = data[:max(self._room - self._written, 0)]
            if fits:
                self._real.write(fits)
                self._real.flush()
                self._written += len(fits)
            if len(fits) < len(data):
                raise OSError(errno.ENOSPC, "No space left on device")
            return len(fits)

        def truncate(self, *args):
            if truncate_fails:
                raise OSError(errno.EIO, "Input/output error")
            return self._real.truncate(*args)

    def opened(file, mode="r", *args, **kwargs):
        real = builtins.open(file, mode, *args, **kwargs)
        if str(file).endswith(".updates") and "a" in mode:
            appended[0] += 1
            if skip < appended[0] <= skip + appends:
                failed.append(file)
                return _Full(real)
        return real

    monkeypatch.setattr(docs, "open", opened, raising=False)
    return failed


def point_syncs_fail(monkeypatch) -> list:
    """From now on, each disk sync a point of the history waits for
    (``storage.sync_when_free``) fails, as on a disk that takes no more
    writes: its file is closed and ``EIO`` raised. Every other file is
    written and synced as before. The descriptors each failed sync was for."""
    import errno
    import os

    from utk_curio.backend.app.projects import storage

    tried: list = []

    def failing(descriptor: int) -> None:
        tried.append(descriptor)
        os.close(descriptor)
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(storage, "_sync", failing)
    return tried

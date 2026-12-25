"""The sandbox's ``/read``, answered in this process, for the backend's tests
whose isolation is on: a read the backend sends the sandbox is made by the
sandbox's own route, with the sandbox's isolation off, as a sandbox whose
zygote this process does not see would make it in a process of its own.

The backend's isolation stays on meanwhile, on every thread: only a thread
that is answering a read opens files as a read's own process does, so a
backend thread that opened one itself would still be refused
(``geo_open.require``). Every other call of the sandbox is passed on as it
was.

:func:`every_call_answered_here` has the sandbox's own routes answer every
request of the backend's in this process, for a test of what the two say to
each other."""

from __future__ import annotations

import threading
from json import loads
from types import SimpleNamespace
from urllib.parse import urlsplit

import requests

_answering = threading.local()


def _the_routes_answer(path, *, client=None, **asked) -> requests.models.Response:
    """What the sandbox's own route answers a request of *path*, or the route
    of the app *client* calls, as ``requests`` hands it on."""
    from utk_curio.sandbox.app import api

    response = (client or api.app.test_client()).open(path, **asked)
    try:
        answered = requests.models.Response()
        answered.status_code = response.status_code
        answered.headers.update(dict(response.headers))
        answered._content = response.get_data()
        answered._content_consumed = True
        answered.url = path
    finally:
        response.close()
    return answered


def answered_here(monkeypatch) -> list:
    """Answer each ``/read`` the backend sends the sandbox with the
    sandbox's route, in this process and on the thread that sent it; returns
    the kind of each read asked, in the order they were asked."""
    from utk_curio.backend.app.execution import sandbox_auth, sandbox_client
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open

    kinds = []
    passed_on = sandbox_client.sandbox_request
    required = geo_open.require

    def require(kind):
        if not getattr(_answering, "read", False):
            required(kind)

    def answer(method, path, *, label=None, timeout=None, **kwargs):
        if path != "/read":
            return passed_on(method, path, label=label, timeout=timeout, **kwargs)
        body = kwargs.get("json")
        kinds.append(body.get("kind") if isinstance(body, dict) else None)
        _answering.read = True
        try:
            return _the_routes_answer(
                path, method=method.upper(), json=body, query_string=kwargs.get("params"),
                headers=sandbox_auth.sandbox_headers(kwargs.get("headers")),
            )
        finally:
            _answering.read = False

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setattr(geo_open, "require", require)
    monkeypatch.setattr(sandbox_client, "sandbox_request", answer)
    return kinds


class _SessionHere:
    """The backend's HTTP session of the sandbox, whose requests the sandbox's
    own routes answer in this process. *asked* holds each one: its *path*, the
    *session* and the *account* its headers name, what its URL asks, *params*,
    and what it sends, *body*, read as JSON."""

    def __init__(self):
        self.asked = []

    @staticmethod
    def _sent(sent, data):
        """What a request sends, *sent* as ``json`` or *data* as text."""
        return loads(data) if sent is None and data else sent

    def get(self, url, **asked):
        return self._answer("GET", url, **asked)

    def post(self, url, **asked):
        return self._answer("POST", url, **asked)

    def _answer(self, method, url, *, params=None, headers=None, json=None, data=None, **_sent):
        from utk_curio.common.kept_sessions import SESSION_HEADER
        from utk_curio.sandbox.isolation.accounts import ACCOUNT_HEADER

        path, headers = urlsplit(url).path, dict(headers or {})
        self.asked.append(SimpleNamespace(
            path=path, session=headers.get(SESSION_HEADER), account=headers.get(ACCOUNT_HEADER),
            params=dict(params or {}), body=self._sent(json, data),
        ))
        return _the_routes_answer(
            path, method=method, query_string=params, headers=headers, json=json, data=data,
        )


def every_call_answered_here(monkeypatch) -> list:
    """Answer each request the backend sends the sandbox
    (``sandbox_client.sandbox_request``, ``sandbox_artifacts``) with the
    sandbox's own route, in this process, its isolation off, from the store
    the test wires; returns what each asked, in the order they were asked
    (:class:`_SessionHere`)."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    here = _SessionHere()
    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setattr(sandbox_client, "_sandbox_session", here)
    monkeypatch.setattr(sandbox_artifacts, "_session", here)
    return here.asked


def browser_reads_answered_here(monkeypatch, client) -> None:
    """Answer the reads a browser test makes by itself
    (``test_frontend/utils/sandbox.py``) in this process: the backend's
    testing routes with *client*, and the sandbox's with its own."""
    def get(url, *, params=None, headers=None, timeout=None, stream=False):
        path = urlsplit(url).path
        return _the_routes_answer(
            path, client=client if path.startswith("/api/") else None, query_string=params, headers=headers,
        )

    monkeypatch.setattr(requests, "get", get)


def answering_a_read() -> bool:
    """Whether this thread is answering a read the backend sent the sandbox
    (:func:`answered_here`) now: a stand-in of a test that fails an open of
    the backend's own tells the opens of the read's own folder by it."""
    return bool(getattr(_answering, "read", False))


#: What requests raises for a stream cut short, as the tests' streams break.
BROKEN_OFF = "Connection broken: IncompleteRead(8 bytes read, 1 more expected)"


def files_sent_break_off(monkeypatch) -> None:
    """Each file the sandbox's ``/read`` sends, as the stand-in a test put
    in place of the backend's client answers it (:func:`answered_here`, or
    the test's own), breaks off after its first 8 bytes, as a stream cut
    short does: reading on raises ``requests``' error for it,
    :data:`BROKEN_OFF`. Other answers are as they were."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution import sandbox_client

    answered = sandbox_client.sandbox_request

    def answer(method, path, **kwargs):
        response = answered(method, path, **kwargs)
        if path == "/read" and reads.ANSWER_HEADER in response.headers:
            sent = response.content

            def broken_off(chunk_size=1, decode_unicode=False):
                yield sent[:8]
                raise requests.exceptions.ChunkedEncodingError(BROKEN_OFF)

            response.iter_content = broken_off
        return response

    monkeypatch.setattr(sandbox_client, "sandbox_request", answer)

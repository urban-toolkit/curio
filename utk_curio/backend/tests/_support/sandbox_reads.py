"""The sandbox's ``/read``, answered in this process, for the backend's tests
whose isolation is on: a read the backend sends the sandbox is made by the
sandbox's own route, with the sandbox's isolation off, as a sandbox whose
zygote this process does not see would make it in a process of its own.

The backend's isolation stays on meanwhile, on every thread: only a thread
that is answering a read opens files as a read's own process does, so a
backend thread that opened one itself would still be refused
(``geo_open.require``). Every other call of the sandbox is passed on as it
was."""

from __future__ import annotations

import threading

import requests

_answering = threading.local()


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
            response = api.app.test_client().open(
                path, method=method.upper(), json=body, query_string=kwargs.get("params"),
                headers=sandbox_auth.sandbox_headers(kwargs.get("headers")),
            )
            try:
                answered = requests.models.Response()
                answered.status_code = response.status_code
                answered.headers.update(dict(response.headers))
                answered._content = response.get_data()
                answered._content_consumed = True
                answered.url = path
            finally:
                response.close()
        finally:
            _answering.read = False
        return answered

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setattr(geo_open, "require", require)
    monkeypatch.setattr(sandbox_client, "sandbox_request", answer)
    return kinds

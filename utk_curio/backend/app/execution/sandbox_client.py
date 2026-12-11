"""The backend's HTTP client for the sandbox.

One pooled session, the sandbox's address, and :func:`sandbox_request`, which
attaches the shared secret and turns a transport failure into a
:class:`SandboxTransportError`. The API routes answer that error as JSON
(``api/routes.py`` ``_sandbox_call``); a caller with no request, such as a node
run on a thread of its own, reads it as the sandbox being unavailable.
"""

from __future__ import annotations

import os

import requests
from urllib3.exceptions import ReadTimeoutError

from utk_curio.backend.app.execution.sandbox_auth import sandbox_headers
from utk_curio.common.kept_sessions import SESSION_HEADER

_sandbox_session = requests.Session()

# Sandbox address
api_address = 'http://' + os.getenv('FLASK_SANDBOX_HOST', '127.0.0.1')
api_port = int(os.getenv('FLASK_SANDBOX_PORT', 2000))

#: How long the sandbox may take to store what a page made: a node's rows
#: (``/storeOutput``) or a dashboard step's result (``runs/viewer.py``).
SANDBOX_STORE_TIMEOUT = 120

#: The sandbox's routes that run a node's code. A timeout of one of these
#: says the node is likely still running; another call's does not
#: (:func:`timeout_words`).
NODE_RUN_PATHS = frozenset({'/exec', '/execJs'})


class SandboxTransportError(Exception):
    """The sandbox could not be asked: it timed out, was unreachable, or
    refused the backend's shared secret.

    ``payload`` is the JSON body the routes answer with and ``status`` its HTTP
    status, so every caller reports the same words the browser has always seen.
    """

    def __init__(self, payload: dict, status: int):
        super().__init__(payload.get('message') or payload.get('error'))
        self.payload = payload
        self.status = status


def read_timed_out(exc: Exception) -> bool:
    """Whether a request to the sandbox failed on its read timeout.

    requests counts the timeout on every gap between the reply's bytes. A gap
    before the headers raises ``requests.Timeout``; a gap inside the body
    raises ``requests.ConnectionError`` around urllib3's ``ReadTimeoutError``.
    ``/exec`` and ``/execJs`` answer at once and keep the connection busy while
    a run waits for its place (#889), so a run that outlasts its timeout ends
    as the second.
    """
    if isinstance(exc, requests.Timeout):
        return True
    return isinstance(exc, requests.ConnectionError) and any(
        isinstance(cause, ReadTimeoutError) for cause in exc.args
    )


def timeout_words(path: str, timeout: int) -> str:
    """The words of a call of the sandbox's *path* that sent nothing for
    *timeout* seconds: which call did not answer and after how long, and for
    a node's run (:data:`NODE_RUN_PATHS`) that the node is likely still
    running, with the advice for large data loads. Another call, such as
    ``/get`` or a store of rows, runs no node, and a read's timeout has
    words of its own (``reads._timed_out``)."""
    words = f'The sandbox did not respond within {timeout}s on {path}.'
    if path not in NODE_RUN_PATHS:
        return words
    return (f'{words} The node is likely still running - check the sandbox log. '
            'For large data loads, consider trimming columns or rows before returning from the node.')


def sandbox_request(
    method: str, path: str, *, label: str, timeout: int, account: str | None = None, owners=(), **kwargs,
) -> requests.Response:
    """Call the sandbox over the pooled session with consistent error handling.

    Raises :class:`SandboxTransportError` for a timeout (:func:`read_timed_out`,
    in :func:`timeout_words`),
    ``requests.ConnectionError`` and a reply cut short instead of letting them
    escape (which would otherwise surface to the browser as an opaque
    'NetworkError when attempting to fetch resource').

    Also attaches the sandbox shared secret, and translates the sandbox's 401
    into a clear error rather than letting callers hit it as an unparseable
    body (`/get` would report it as 'Error loading artifact', `/exec` as
    'sandbox returned non-JSON' plus a 500).

    Returns the `requests.Response` on success, so callers can parse the JSON
    or forward it as before.

    A read's session, which callers name as ``sessionId`` in ``params`` (a
    sign-in's token or a kept run's session), goes in the
    ``kept_sessions.SESSION_HEADER`` header, never in the URL: the URL is
    what the sandbox's request line, a log line and a transport's error
    name. A read under no session sends none.

    A read made for an account, *account*, its storage key, and for the
    accounts whose files it reads for it, *owners*, as a node run of the same
    request names them (``node_exec.library_keys_of``), names them in the
    ``accounts.ACCOUNT_HEADER`` header: the sandbox makes the read as that
    account's system account. A read that names none is made as no
    account's.
    """
    from utk_curio.sandbox.isolation import accounts

    url = api_address + ":" + str(api_port) + path
    fn = getattr(_sandbox_session, method)
    params = kwargs.get('params')
    if isinstance(params, dict) and 'sessionId' in params:
        params = dict(params)
        session = params.pop('sessionId')
        kwargs['params'] = params
        if session is not None:
            kwargs['headers'] = {**(kwargs.get('headers') or {}), SESSION_HEADER: str(session)}
    if account:
        kwargs['headers'] = {**(kwargs.get('headers') or {}), accounts.ACCOUNT_HEADER: accounts.header_of(account, owners)}
    kwargs['headers'] = sandbox_headers(kwargs.get('headers'))
    try:
        response = fn(url, timeout=timeout, **kwargs)
    except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as e:
        if read_timed_out(e):
            print(f"[backend {label}] sandbox call timed out after {timeout}s: {e}", flush=True)
            raise SandboxTransportError({
                'error': 'sandbox_timeout',
                'message': timeout_words(path, timeout),
                'path': path,
                'timeout_seconds': timeout,
            }, 504) from e
        # Unreachable, or a reply cut short: the sandbox went away mid-run
        # (#889). Its address goes to this process's log, not to the words a
        # page or a node's error shows.
        print(f"[backend {label}] sandbox connection error on {path} at {api_address}:{api_port}: {e}", flush=True)
        raise SandboxTransportError({
            'error': 'sandbox_unreachable',
            'message': (f'Could not reach the sandbox on {path}. '
                        'Check that the sandbox process is running.'),
            'path': path,
        }, 502) from e

    if response.status_code == 401:
        print(f"[backend {label}] sandbox rejected the shared secret on {path}", flush=True)
        # A streamed call holds its pooled connection until the body is read.
        response.close()
        raise SandboxTransportError({
            'error': 'sandbox_unauthorized',
            'message': (f'The sandbox rejected the backend on {path}. The two '
                        'processes disagree about CURIO_SANDBOX_TOKEN - this '
                        "usually means one of them was started outside "
                        "'curio start' or was restarted without the other."),
            'path': path,
        }, 502)

    return response

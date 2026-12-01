"""Policy-gated HTTP egress for agents (memo dev/67-4, DEC-053).

THE one module that speaks HTTP on an agent's behalf - no other agents-side
code may open a connection.

The **address policy** (scheme allowlist, post-DNS SSRF refusal, the redirect
re-check, the peer-rebinding confirmation, ``CallBudget``) now lives in
``app/common/egress_policy.py`` so non-agent callers can reuse it without
importing this module, and every one of those names is re-exported here.
Unchanged for existing callers: ``egress.check_url``, ``egress.EgressRefused``,
``egress.CallBudget`` and friends are the same objects they always were.

What stays here is the agent-shaped transport on top of that policy:

- response bodies are capped at :data:`MAX_BODY_BYTES` (truncation is marked);
- every call is auditable: the caller may pass an ``audit`` list that
  receives ``{url, finalUrl, status, bytes}`` per fetch.

The transport and the resolver are injectable for tests - CI never touches
the network, and since the socket guard landed
(``utk_curio/backend/tests/netguard.py``) a test that forgets to inject one
fails loudly instead of quietly reaching a third party.

Two byte bounds, deliberately separate:

- :data:`MAX_BODY_BYTES` (256 KiB) is the DEFAULT for :func:`fetch`. It is a
  *model-context* bound, not an address-policy one: it exists because a tool
  result becomes prompt text. That is exactly why it is a per-call parameter -
  raising it for a caller who is not feeding a model loosens nothing about
  who may be contacted.
- :func:`download` takes an explicit ``max_bytes`` and streams to a sink
  rather than returning a body, because a dataset file is not prompt text and
  must never be held in a string. Its cap is the caller's to choose and is
  enforced against bytes actually written.
"""

from __future__ import annotations

import functools
import hashlib
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

from utk_curio.backend.app.common.egress_policy import (  # noqa: F401 - re-exported
    ALLOWED_SCHEMES,
    MAX_CALLS_PER_RUN,
    MAX_REDIRECTS,
    CallBudget,
    EgressRefused,
    EgressTooLarge,
    _address_is_public,
    _default_resolver,
    _peer_address,
    check_url,
    confirm_peer,
    trusted_host_of,
    url_host,
    url_origin,
)
from utk_curio.backend.app.agents.domain import agent_text

MAX_BODY_BYTES = 256 * 1024
TIMEOUT_S = 10
#: Who Curio's agents are to a server they ask, as a usage policy asks of a
#: client (Overpass's, most portals'). A caller sends it; ``fetch`` adds no
#: header of its own.
USER_AGENT = "Curio (https://curio.urbantk.org) agents"
# A dataset download is not a metadata probe: portals are slow and the payload
# is orders of magnitude larger, so it gets its own timeout rather than
# stretching the one that bounds an agent's verification call.
DOWNLOAD_TIMEOUT_S = 120
_STREAM_CHUNK = 64 * 1024


@dataclass
class EgressResult:
    url: str
    final_url: str
    status: int
    content_type: str
    body: str
    truncated: bool = False
    redirects: int = 0
    elapsed_ms: int = 0
    audit: dict = field(default_factory=dict)
    #: The final response's headers. A paginated API (a ``Link: rel="next"``)
    #: needs them; every other caller ignores them.
    headers: dict = field(default_factory=dict)


@dataclass
class DownloadResult:
    """What :func:`download` wrote, and what it was told it was writing.

    No ``body``: the bytes went to the caller's sink. ``sha256`` is computed
    over what was actually written, which is what makes "have I already got
    this exact resource?" answerable without re-reading the file.
    """

    url: str
    final_url: str
    status: int
    content_type: str
    bytes_written: int
    sha256: str
    headers: dict = field(default_factory=dict)
    redirects: int = 0
    elapsed_ms: int = 0
    audit: dict = field(default_factory=dict)


@functools.cache
def _session_type():
    """The ``requests.Session`` every egress request is sent with, built on
    first use so the import stays local.

    It reads no answer as a redirect. :func:`fetch` and :func:`download`
    follow each redirect themselves, every hop through the policy, so an
    answer comes back as it came: its body unread and its connection held,
    for the peer check to read where it came from, and for the caller to be
    the first to read its body, up to the caller's own bound.
    """
    import requests

    class NoRedirectSession(requests.Session):
        def get_redirect_target(self, resp):  # noqa: ARG002 - no answer is a redirect here
            return None

    return NoRedirectSession


def _session_request(method: str, url: str, **kwargs):
    """One request as ``requests.request`` sends it, on a session of its own
    that no cookie or connection outlives, but with :func:`_session_type`'s
    session: no redirect followed, no body read. A test with no socket
    stands in for it."""
    with _session_type()() as session:
        return session.request(method, url, allow_redirects=False, stream=True, **kwargs)


def send(method: str, url: str, *, trusted_host=None, **kwargs):
    """One egress request (:func:`_session_request`), handed back once the
    address its connection reached passes the peer check
    (:func:`confirm_peer`), before any of its body is read; refused
    otherwise, with its connection closed. ``kwargs`` are ``requests``'
    own (``timeout``, ``headers``).

    The one way an egress request is sent: each transport here and the
    Discovery Catalog's metadata transport send through it."""
    resp = _session_request(method, url, **kwargs)
    try:
        confirm_peer(resp, url, trusted_host)
    except BaseException:
        resp.close()
        raise
    return resp


def _default_request(
    method: str, url: str, *, trusted_host=None, headers=None, max_bytes=MAX_BODY_BYTES
):
    """One non-redirecting HTTP request (:func:`send`); returns (status,
    headers, body_bytes, location).

    ``headers`` (dev/116): a keyed probe's ``Authorization``/API-key header —
    sent, never logged.

    ``max_bytes`` is the caller's bound, not this module's. Reading a fixed
    256 KiB here while :func:`fetch` was asked for more made ``max_bytes`` a
    lie for the default transport: the body arrived pre-truncated, and
    ``truncated`` then compared a 256 KiB body against a larger bound and
    reported False. A caller got a silently cut document and no indication of
    it - which is how a 425 KB WFS capabilities response turned into an XML
    parse error a long way from here.
    """
    resp = send(
        method, url, trusted_host=trusted_host, timeout=TIMEOUT_S,
        headers=dict(headers) if headers else None,
    )
    try:
        body = b""
        for chunk in resp.iter_content(chunk_size=8192):
            # Checked BEFORE appending: appending first let a whole extra chunk
            # past the bound on every iteration, so the cap overshot by up to a
            # chunk (and ``chunk_size`` is only a hint, so possibly more). One
            # byte past the bound is read deliberately, so ``fetch`` can tell
            # "exactly at the bound" from "truncated".
            if len(body) + len(chunk) > max_bytes:
                body += chunk[: max(0, max_bytes + 1 - len(body))]
                break
            body += chunk
        return resp.status_code, dict(resp.headers), body, resp.headers.get("Location")
    finally:
        # ``stream=True`` leaves the connection open until the body is drained;
        # breaking out of the loop above skipped that and leaked it.
        resp.close()


def with_params(url: str, params: dict | None) -> str:
    """*url* with *params* appended to its query string (``urlencode``, the
    encoding ``requests`` uses) — the request a keyed probe actually makes."""
    if not params:
        return url
    from urllib.parse import urlencode

    return url + ("&" if "?" in url else "?") + urlencode(params)


def _default_stream_request(
    method: str, url: str, *, trusted_host=None, headers=None, timeout_s=DOWNLOAD_TIMEOUT_S
):
    """One non-redirecting request whose body is left UNREAD.

    Returns ``(status, headers, location, chunks)`` where ``chunks`` is an
    iterator and ``close`` is its companion. Separate from
    :func:`_default_request` rather than an extra parameter on it, so the
    ``fetch`` transport seam keeps the exact two-argument shape every existing
    test double implements.

    ``Accept-Encoding: identity`` because the cap counts bytes written to the
    sink: a server that gzips a 10 GB file into a 40 MB response would
    otherwise sail past a byte bound that was meant to protect the disk.
    """
    sent = {"Accept-Encoding": "identity"}
    sent.update(headers or {})
    resp = send(method, url, trusted_host=trusted_host, timeout=timeout_s, headers=sent)
    return (
        resp.status_code,
        dict(resp.headers),
        resp.headers.get("Location"),
        _ResponseStream(resp),
    )


class _ResponseStream:
    """A closeable chunk iterator over a streamed response."""

    def __init__(self, resp):
        self._resp = resp

    def __iter__(self):
        return self._resp.iter_content(chunk_size=_STREAM_CHUNK)

    def close(self):
        self._resp.close()


def _accepted_kwargs(request_fn, candidates: dict) -> dict:
    """The subset of *candidates* that *request_fn* will actually accept.

    Test doubles take ``(method, url)``; the real transport takes keyword-only
    extras. Decided by signature rather than by catching TypeError, which would
    also swallow a TypeError raised INSIDE the callable and then call it a
    second time.
    """
    import inspect

    try:
        params = inspect.signature(request_fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(candidates)
    return {k: v for k, v in candidates.items() if k in params}


def _policy_hop(url: str, *, resolver, trusted_host, budget) -> None:
    """Clear one hop through the policy, or raise.

    The single implementation of "check this URL, then charge it", shared by
    :func:`fetch` and :func:`download` so the SSRF walk, the scheme allowlist
    and the budget accounting cannot drift between the two.
    """
    ok, reason = check_url(url, resolver=resolver, trusted_host=trusted_host)
    if not ok:
        raise EgressRefused(reason)
    # Charged per hop, so a redirect chain costs what it actually costs.
    if budget is not None:
        budget.spend()


def _next_redirect(status, location, current: str, redirects: int) -> str | None:
    if status in (301, 302, 303, 307, 308) and location:
        if redirects + 1 > MAX_REDIRECTS:
            raise EgressRefused(f"more than {MAX_REDIRECTS} redirects")
        return urljoin(current, location)
    return None


def _next_hop(status, location, current: str, redirects: int, first: str, keys: list) -> str | None:
    """Where a redirect sends the request next (:func:`_next_redirect`), or
    None for an answer that is no redirect.

    *keys* are the request's keys (its ``params``' values and its
    ``secret_headers``' values), which go only to the origin *first* is on:
    a redirect to any other origin whose URL carries one of them
    (:func:`_carries`) is refused, never followed. Shared by :func:`fetch`
    and :func:`download`."""
    following = _next_redirect(status, location, current, redirects)
    if following is not None and keys and url_origin(following) != url_origin(first) and _carries(following, keys):
        raise EgressRefused(
            "the answer redirects to another origin with the request's key in its URL: not followed"
        )
    return following


def _keys_of(params: dict | None, secret_headers: dict | None) -> list:
    """The values a request's keys are: its ``params``' and its
    ``secret_headers``'."""
    return [str(value) for value in (*(params or {}).values(), *(secret_headers or {}).values())]


def _content_type(headers: dict) -> str:
    return str(headers.get("Content-Type") or headers.get("content-type") or "")


def _carries(url: str, values) -> bool:
    """Whether *url* holds one of *values*, or a long word of one such as
    the token of ``Bearer <token>``: as written, or as a URL or JSON writes
    it, read as written and decoded again and again
    (``redaction.holds``)."""
    from utk_curio.common.redaction import holds

    return holds(url, [str(value) for value in values])


def _hop_headers(headers: dict | None, secret_headers: dict | None, current: str, first: str) -> dict:
    """What one hop sends: *headers* always, *secret_headers* only while the
    hop is on the origin the request started at.

    A redirect to another host (a CDN, a signed-URL bucket) never needs the
    source's key and must not receive it, as a browser drops ``Authorization``
    on a cross-origin redirect.
    """
    sent = dict(headers or {})
    here = url_origin(current)
    if secret_headers and here is not None and here == url_origin(first):
        sent.update(secret_headers)
    return sent


def fetch(
    url: str,
    *,
    method: str = "GET",
    request_fn=None,
    resolver=None,
    audit: list | None = None,
    trusted_host: tuple[str, str, int | None] | None = None,
    budget: "CallBudget | None" = None,
    headers: dict | None = None,
    params: dict | None = None,
    max_bytes: int = MAX_BODY_BYTES,
    secret_headers: dict | None = None,
) -> EgressResult:
    """Fetch one URL under the full policy. Raises :class:`EgressRefused` on
    a policy violation (any hop); transport errors propagate (the caller maps
    them to an unreachable/infrastructure outcome).

    ``trusted_host`` (dev/90 A2): the operator-declared provider key from
    :func:`trusted_host_of` - every hop is still re-checked, so a redirect
    off the provider host falls back to the full default-deny policy.

    ``max_bytes`` defaults to :data:`MAX_BODY_BYTES`, so every existing caller
    is unchanged. A caller whose result is not going into a prompt may raise
    it - a portal's ``package_search`` page routinely exceeds 256 KiB - and
    doing so loosens nothing about *who* may be contacted.

    ``secret_headers`` (a source's key) go only to hops on the origin *url*
    starts at; a redirect elsewhere gets ``headers`` alone.

    ``params`` are a keyed query, which holds a key: they join *url*. The
    values of both are keys, which go only to *url*'s origin: a redirect to
    another origin whose URL carries one of them is refused, never followed
    (:func:`_next_hop`).
    """
    request_fn = request_fn or _default_request
    started = time.monotonic()
    # dev/116: a keyed probe's query parameters join the URL BEFORE the policy
    # check, so every hop is judged on the request actually made.
    url = with_params(url, params)
    keys = _keys_of(params, secret_headers)
    current = url
    redirects = 0
    while True:
        _policy_hop(current, resolver=resolver, trusted_host=trusted_host, budget=budget)
        # ``trusted_host`` so the peer check knows which host the operator
        # exempted; ``max_bytes`` so the transport stops reading at the bound
        # the CALLER set rather than this module's default; ``headers`` so a
        # keyed probe sends its credential (dev/116). Only the kwargs a given
        # request_fn declares are passed, so every two-argument test double
        # keeps working unchanged.
        candidates = {"trusted_host": trusted_host, "max_bytes": max_bytes}
        hop_headers = _hop_headers(headers, secret_headers, current, url)
        if hop_headers:
            candidates["headers"] = hop_headers
        extra = _accepted_kwargs(request_fn, candidates)
        # Unpacked as ``resp_headers``: ``headers`` is this call's REQUEST
        # headers, and rebinding it here would send the previous response's
        # headers on the next hop of a redirect chain.
        status, resp_headers, body, location = request_fn(method, current, **extra)
        following = _next_hop(status, location, current, redirects, url, keys)
        if following is not None:
            redirects += 1
            current = following
            continue
        truncated = len(body) > max_bytes
        text = body[:max_bytes].decode("utf-8", errors="replace")
        if truncated:
            text += "\n" + agent_text.message("egress.body-truncated")
        result = EgressResult(
            url=url,
            final_url=current,
            status=int(status),
            content_type=_content_type(resp_headers),
            body=text,
            truncated=truncated,
            redirects=redirects,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            headers=dict(resp_headers or {}),
        )
        result.audit = {
            "url": url,
            "finalUrl": current,
            "status": result.status,
            "bytes": len(body),
        }
        if audit is not None:
            audit.append(result.audit)
        return result


def download(
    url: str,
    *,
    sink,
    max_bytes: int,
    method: str = "GET",
    request_fn=None,
    resolver=None,
    audit: list | None = None,
    trusted_host: tuple[str, str, int | None] | None = None,
    budget: "CallBudget | None" = None,
    headers: dict | None = None,
    timeout_s: int = DOWNLOAD_TIMEOUT_S,
    progress=None,
    secret_headers: dict | None = None,
    before_body=None,
    params: dict | None = None,
) -> DownloadResult:
    """Stream one URL to *sink* under the same policy :func:`fetch` uses.

    ``sink`` is any callable taking ``bytes`` - a file object's ``.write`` is
    one. Nothing is buffered in memory beyond a chunk, which is the whole
    point: a dataset file must not become a Python string on its way to disk.

    ``max_bytes`` is required, not defaulted. A download without a byte bound
    is a way to fill the disk, and there is no sensible universal value: the
    caller knows what it is fetching.

    Refusals, both :class:`EgressTooLarge`:

    - ``Content-Length`` already exceeds ``max_bytes`` - refused before a
      single body byte is read;
    - the stream exceeds it anyway (a lying or absent ``Content-Length``) -
      refused at the chunk that would cross the line, so the sink never
      receives more than the bound.

    ``secret_headers`` go only to hops on *url*'s origin, and ``params`` join
    *url*, as in :func:`fetch`; a redirect to another origin whose URL
    carries a value of either is refused, never followed.

    ``before_body(headers, final_url)``, when given, is called with the last
    hop's response headers before a single body byte is read, and with its
    ``status`` too when it takes that keyword; whatever it raises ends the
    download there.
    """
    request_fn = request_fn or _default_stream_request
    started = time.monotonic()
    url = with_params(url, params)
    keys = _keys_of(params, secret_headers)
    current = url
    redirects = 0
    while True:
        _policy_hop(current, resolver=resolver, trusted_host=trusted_host, budget=budget)
        status, response_headers, location, chunks = request_fn(
            method, current, trusted_host=trusted_host,
            headers=_hop_headers(headers, secret_headers, current, url), timeout_s=timeout_s,
        )
        try:
            following = _next_hop(status, location, current, redirects, url, keys)
        except BaseException:
            _close(chunks)
            raise
        if following is not None:
            _close(chunks)
            redirects += 1
            current = following
            continue

        if before_body is not None:
            try:
                # The status only to a callable that takes it, so every
                # two-argument one keeps working unchanged.
                before_body(
                    dict(response_headers or {}), current,
                    **_accepted_kwargs(before_body, {"status": int(status)}),
                )
            except BaseException:
                _close(chunks)
                raise

        declared = _declared_length(response_headers)
        if declared is not None and declared > max_bytes:
            _close(chunks)
            raise EgressTooLarge(
                f"the response declares {declared} bytes, over the {max_bytes}-byte bound"
            )

        digest = hashlib.sha256()
        written = 0
        try:
            for chunk in chunks:
                if not chunk:
                    continue
                # Checked BEFORE writing, so the sink never sees a byte past
                # the bound even when Content-Length lied or was absent.
                if written + len(chunk) > max_bytes:
                    raise EgressTooLarge(
                        f"the response exceeded the {max_bytes}-byte bound while streaming"
                    )
                sink(chunk)
                digest.update(chunk)
                written += len(chunk)
                if progress is not None:
                    progress(written, declared)
        finally:
            _close(chunks)

        result = DownloadResult(
            url=url,
            final_url=current,
            status=int(status),
            content_type=_content_type(response_headers),
            bytes_written=written,
            sha256=digest.hexdigest(),
            headers=dict(response_headers),
            redirects=redirects,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
        result.audit = {
            "url": url,
            "finalUrl": current,
            "status": result.status,
            "bytes": written,
        }
        if audit is not None:
            audit.append(result.audit)
        return result


def _declared_length(headers: dict) -> int | None:
    raw = headers.get("Content-Length") or headers.get("content-length")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _close(chunks) -> None:
    closer = getattr(chunks, "close", None)
    if closer is not None:
        closer()

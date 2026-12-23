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

Each connection the egress session opens, but a SOCKS proxy's, goes only to
an address the address check passed (:func:`_connect`): it looks its host
up, and dials nothing unless every address that lookup gives passes
``public_addresses``, the check :func:`check_url` runs. The one exemption is
the web search provider's origin (``trusted_host``): the one
``--agent-search-url`` names, or DuckDuckGo's API when none is set. Through
an HTTP proxy the environment names, the proxy looks the URL's host up: the
connection dials the proxy, whose addresses are the ones checked. A SOCKS
proxy's connection is dialled by urllib3 its own way, with no such check.
The peer check (``confirm_peer``) then reads the address each answer came
from, before any of its body is read.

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

Every body is read through http.client's reader, a read at a time, and
decoded no further than each read asks (:func:`_read`): an answer coded
otherwise than one gzip layer is refused (:func:`_check_coding`). Every
request has a deadline (:class:`Deadline`), every hop and the body's read
together, each name lookup and connection attempt among them:
:data:`DEADLINE_S` for a :func:`fetch`, :data:`DOWNLOAD_DEADLINE_S` for a
:func:`download`. No request carries a credential of the server's
environment (:func:`_own_credentials`).
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

from utk_curio.backend.app.common.egress_policy import (  # noqa: F401 - re-exported
    ALLOWED_SCHEMES,
    MAX_CALLS_PER_RUN,
    MAX_REDIRECTS,
    CallBudget,
    EgressBudgetSpent,
    EgressRefused,
    EgressTooLarge,
    _address_is_public,
    _default_resolver,
    _peer_address,
    _read as _read_url,
    _trusted_key,
    check_url,
    confirm_peer,
    public_addresses,
    trusted_host_of,
    url_host,
    url_origin,
)
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.common import sink_keys
from utk_curio.common import redaction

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
#: The longest a :func:`fetch` takes, every hop and its body's read together
#: (:class:`Deadline`). A timeout bounds each wait for the server's next
#: bytes; this bounds the whole, however the server paces them.
DEADLINE_S = 60
#: The longest a :func:`download` takes, the same way. A dataset or a model's
#: weights can take a long time to come, so it is hours, not a minute.
DOWNLOAD_DEADLINE_S = 6 * 60 * 60
#: The longest line http.client reads of an answer's framing, a chunk-size
#: line among them (its ``_MAXLINE``).
_LONGEST_LINE = 64 * 1024
#: The one coding egress reads a body in (``Content-Encoding``): one gzip
#: layer, which urllib3 2.6 and later decode a read at a time. A fetch asks
#: for it, a download and Discovery's metadata for none, and a server may
#: still send it. Through an older urllib3 none is asked for or read
#: (:func:`_reads_gzip`).
_READ_CODINGS = ("gzip", "x-gzip")
#: The first urllib3 that decodes a gzip body no further than each read
#: asks, the backend's floor (``requirements.txt``, ``pyproject.toml``).
_GZIP_READ_FROM = (2, 6)


def _reads_gzip() -> bool:
    """Whether the urllib3 this process holds decodes a gzip body no
    further than each read asks (:data:`_GZIP_READ_FROM`). A start that
    installs no libraries (``CURIO_SKIP_DEP_INSTALL=1``) may hold an older
    one, which decodes it whole. Read at each call."""
    import urllib3

    version = re.match(r"(\d+)\.(\d+)", str(getattr(urllib3, "__version__", "")))
    return bool(version) and (int(version.group(1)), int(version.group(2))) >= _GZIP_READ_FROM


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


class EgressDeadlinePassed(EgressRefused):
    """The request was still running at its deadline (:class:`Deadline`): no
    answer came in time, which asking again later may get. A subclass, so
    every ``except EgressRefused`` keeps catching it, while a caller that
    tells "no answer this time" from "refused" can."""


class EgressRedirectRefused(EgressRefused):
    """The answer is a redirect the request does not follow: one past
    :data:`MAX_REDIRECTS`, or one to another host, for a :func:`download` held
    to its own (``own_host``). ``status`` is the answer's. A subclass, so every
    ``except EgressRefused`` keeps catching it, while a caller that tells "it
    answered with a redirect" from "the policy refused" can."""

    def __init__(self, *args, status: int | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.status = status


class Deadline:
    """When one egress request must have ended: every hop of it, a redirect's
    included, and its body's read, together.

    A hop's name lookups are waited for no longer than what is left of it
    (:func:`_looked_up`), and each address its connections dial is dialled
    with no more than that (:func:`_connect`). Each connection a hop opens is
    then watched (:meth:`watch`, called as the egress session's connections
    open their sockets, :func:`_opened`): at the deadline it is shut, so a read
    still waiting for the server's next bytes ends then, however the server
    paces them, and the request is refused (:meth:`check`, which
    :func:`send` and every read of a body run). :meth:`stop` lets the
    connections go once the request is over."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._ends = time.monotonic() + seconds
        self._lock = threading.Lock()
        self._watched: list = []
        self._timer = None
        self._shut = False

    def remaining(self) -> float:
        """The seconds left before the deadline, 0 once it has passed."""
        return max(0.0, self._ends - time.monotonic())

    @property
    def passed(self) -> bool:
        return self._shut or time.monotonic() >= self._ends

    def check(self) -> None:
        """Refuse the request once its deadline has passed: no answer came in
        time."""
        if self.passed:
            raise EgressDeadlinePassed(
                f"the request was still running at its deadline of {_seconds(self.seconds)} seconds, "
                "every hop and its body together"
            )

    def watch(self, sock) -> None:
        """Shut *sock*'s connection at the deadline, through a duplicate of
        the socket: TLS takes over the socket itself, so a handshake still in
        progress ends then too. A socket that cannot be duplicated is
        refused: the deadline could not end its connection. One that cannot
        be duplicated now, out of open files or memory, carries the number of
        its error (``not_opened_now``, ``reads.cannot_open_now``), as a
        lookup's refusal does."""
        try:
            held = sock.dup()
        except Exception as exc:  # noqa: BLE001 - any socket the deadline cannot hold is refused
            from utk_curio.backend.app import reads

            unopened = reads.cannot_open_now(exc)
            raise EgressRefused(
                f"the connection could not be watched for its deadline ({exc}): refused",
                not_opened_now=unopened.errno if unopened is not None else None,
            ) from None
        with self._lock:
            if not self._shut:
                self._watched.append(held)
                if self._timer is None:
                    self._timer = threading.Timer(self.remaining(), self._pass)
                    self._timer.daemon = True
                    self._timer.start()
                return
        _shut_down(held)

    def _pass(self) -> None:
        with self._lock:
            self._shut = True
            watched, self._watched = self._watched, []
        for held in watched:
            _shut_down(held)

    def let_go(self) -> None:
        """Let the connections watched so far go, while the deadline still
        runs: their hops' answers are closed."""
        with self._lock:
            watched, self._watched = self._watched, []
        for held in watched:
            held.close()

    def stop(self) -> None:
        """Let the watched connections go: the request is over."""
        with self._lock:
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        self.let_go()


def _seconds(value: float) -> str:
    """*value* seconds as a deadline says them: to a tenth of a second, or
    to two digits under one second, as a deadline nested in a request with
    little time left is."""
    return f"{round(value, 1):g}" if value >= 1 else f"{value:.2g}"


def _shut_down(held) -> None:
    """End the connection *held*, the deadline's duplicate of a socket, is
    on, both ways, and close *held*."""
    with contextlib.suppress(OSError):
        held.shutdown(socket.SHUT_RDWR)
    held.close()


#: The deadline of the egress request the code running now is within: the
#: one :func:`fetch` or :func:`download` set, or :func:`send`'s while it
#: sends, which :func:`_opened` reads.
_DEADLINE: contextvars.ContextVar = contextvars.ContextVar("egress_deadline", default=None)

#: Whether the egress request the code running now sends is to the web
#: search provider's origin (``trusted_host``), whose connections dial the
#: addresses their lookup gives unchecked: :func:`send` sets it while it
#: sends, as it sets :data:`_DEADLINE`, and :func:`_connect` reads it. Off
#: everywhere else, so a connection opened outside :func:`send` is checked.
_PROVIDERS_ORIGIN: contextvars.ContextVar = contextvars.ContextVar("egress_providers_origin", default=False)


@contextlib.contextmanager
def deadline_of(seconds: float):
    """The deadline of the egress request the block is within
    (:class:`Deadline`): the one a :func:`fetch` or :func:`download` it runs
    in set, or else one of *seconds* of its own, which the block's end lets
    go."""
    current = _DEADLINE.get()
    if current is not None:
        yield current
        return
    with _deadline_for(seconds) as deadline:
        yield deadline


@contextlib.contextmanager
def _deadline_for(seconds: float):
    """A deadline of *seconds* for the block, a :func:`fetch` or a
    :func:`download`, or what is left of the one it runs within when that
    is sooner: every request the block sends keeps to it
    (:func:`deadline_of`), and the block's end lets it go."""
    outer = _DEADLINE.get()
    deadline = Deadline(seconds if outer is None else min(seconds, outer.remaining()))
    token = _DEADLINE.set(deadline)
    try:
        yield deadline
    finally:
        _DEADLINE.reset(token)
        deadline.stop()


def _looked_up(lookup, deadline: Deadline):
    """``lookup()``, a name lookup, waited for no longer than what is left
    of *deadline*: on a thread of its own, which the system's resolver ends
    in its own time. Past the deadline the request is refused."""
    outcome: dict = {}
    done = threading.Event()

    def _look() -> None:
        try:
            outcome["found"] = lookup()
        except Exception as exc:  # noqa: BLE001 - handed to the thread that waits
            outcome["failed"] = exc
        finally:
            done.set()

    threading.Thread(target=_look, name="egress-lookup", daemon=True).start()
    while not done.wait(deadline.remaining()):
        deadline.check()
    if "found" in outcome:
        return outcome["found"]
    raise outcome.get("failed") or EgressRefused("the name lookup ended with no answer: refused")


def _resolver_within(resolver, deadline: Deadline, cut: list | None = None, unopened: list | None = None):
    """*resolver*, or the address policy's own, asked within *deadline*
    (:func:`_looked_up`). A lookup the deadline cuts short adds its refusal
    to *cut*, and one this process cannot make now, out of open files or
    memory, adds the number of its error to *unopened*
    (``egress_policy.not_looked_up_now``)."""
    from utk_curio.backend.app.common import egress_policy

    def _resolve(host: str):
        try:
            return _looked_up(lambda: (resolver or egress_policy._default_resolver)(host), deadline)
        except EgressDeadlinePassed as passed:
            if cut is not None:
                cut.append(passed)
            raise
        except OSError as exc:
            number = egress_policy.not_looked_up_now(exc)
            if number is not None and unopened is not None:
                unopened.append(number)
            raise

    return _resolve


def _opened(sock) -> None:
    """Called by each connection of an egress session as it opens its
    socket: the deadline of the request being sent watches it."""
    deadline = _DEADLINE.get()
    if deadline is not None:
        deadline.watch(sock)


def _connect(connection):
    """The socket of *connection*, a urllib3 connection, connected as urllib3
    connects one (its ``create_connection``), but only to an address the
    address check passed: the host looked up, every address the lookup
    gives checked (``public_addresses``, the check :func:`check_url` runs),
    and each dialled in the lookup's order, the next when one cannot be
    reached. When any address is not public, or the host does not resolve
    or cannot be looked up now, nothing is dialled, and the request is
    refused with the check's words (:class:`EgressRefused`), never with a
    connection error. A request to
    the web search provider's origin (:data:`_PROVIDERS_ORIGIN`), the one
    ``--agent-search-url`` names, or DuckDuckGo's API when none is set,
    dials the addresses its lookup gives unchecked.

    Each address is dialled as the lookup gave it (:func:`_dial`): in its
    family, and whole, an IPv6 address's scope among it, which the address's
    text alone loses.

    The host is the one the connection dials: the URL's, or the proxy's,
    through an HTTP proxy the environment names, which looks the URL's host
    up itself. A SOCKS proxy's connection, which urllib3 dials its own way,
    never comes here.

    Within the deadline of the request being sent (:data:`_DEADLINE`), when
    there is one: the host looked up for no longer than what is left of it
    (:func:`_looked_up`), and each address dialled with no more than what is
    left of it, where urllib3 dials each with the whole timeout. Both are
    read here, on the thread the connection opens on: the lookup's own
    thread sees neither."""
    from urllib3.exceptions import ConnectTimeoutError, NameResolutionError, NewConnectionError
    from urllib3.util.connection import allowed_gai_family

    deadline = _DEADLINE.get()
    checked = not _PROVIDERS_ORIGIN.get()
    host = connection._dns_host.strip("[]")
    port = connection.port
    family = allowed_gai_family()
    # The lookup's answers, each whole, as :func:`_dial` dials it: the check
    # reads their addresses.
    answers: list = []

    def _lookup(name: str) -> list:
        answers[:] = list(dict.fromkeys(socket.getaddrinfo(name, port, family, socket.SOCK_STREAM)))
        return [answer[4][0] for answer in answers]

    def _resolve(name: str) -> list:
        return _lookup(name) if deadline is None else _looked_up(lambda: _lookup(name), deadline)

    try:
        if checked:
            public_addresses(host, resolver=_resolve)
        else:
            _resolve(host)
    except socket.gaierror as exc:
        raise NameResolutionError(connection.host, connection, exc) from exc
    timeout = connection.timeout if isinstance(connection.timeout, (int, float)) else None
    failure: OSError | None = None
    for answer in answers:
        if deadline is None:
            wait = connection.timeout
        else:
            left = deadline.remaining()
            if left <= 0:
                break
            wait = left if timeout is None else min(timeout, left)
        try:
            sock = _dial(answer, wait, connection)
        except OSError as exc:
            failure = exc
            continue
        sys.audit("http.client.connect", connection, connection.host, connection.port)
        return sock
    passed = deadline is not None and deadline.passed
    if failure is not None and not isinstance(failure, TimeoutError) and not passed:
        raise NewConnectionError(connection, f"Failed to establish a new connection: {failure}") from failure
    if not answers:
        raise NewConnectionError(connection, "Failed to establish a new connection: the name has no address")
    raise ConnectTimeoutError(connection, f"Connection to {connection.host} timed out")


def _dial(answer, wait, connection):
    """A socket connected to *answer*, one answer of a name lookup
    (``socket.getaddrinfo``'s), as the lookup gave it: in its family, to its
    address whole, an IPv6 address's scope among it. Made as urllib3's
    ``create_connection`` makes the socket of each answer of its own
    lookup: *connection*'s socket options set, *wait* its timeout unless
    *wait* is urllib3's default, which leaves the socket's own, bound to
    *connection*'s source address when it names one; closed when it does
    not connect."""
    family, kind, protocol, _, address = answer
    sock = socket.socket(family, kind, protocol)
    try:
        for option in connection.socket_options or ():
            sock.setsockopt(*option)
        if wait is None or isinstance(wait, (int, float)):
            sock.settimeout(wait)
        if connection.source_address:
            sock.bind(connection.source_address)
        sock.connect(address)
    except BaseException:
        sock.close()
        raise
    return sock


@functools.cache
def _watched_pool(pool):
    """*pool*, a urllib3 connection pool class, whose connections dial as
    :func:`_connect` does, only addresses the address check passed for any
    URL but one on the web search provider's origin, within the deadline of
    the request being sent, unless they connect their own way, as a SOCKS
    proxy's do, with the peer check alone (``confirm_peer``); and are
    watched by that deadline as each opens its socket (:func:`_opened`).
    *pool* itself when it is one."""
    if getattr(pool, "_egress_watched", False):
        return pool
    from urllib3.connection import HTTPConnection

    own_way = pool.ConnectionCls._new_conn is not HTTPConnection._new_conn

    class Connection(pool.ConnectionCls):
        def _new_conn(self):
            sock = super()._new_conn() if own_way else _connect(self)
            try:
                _opened(sock)
            except BaseException:
                sock.close()
                raise
            return sock

    return type(pool.__name__, (pool,), {"ConnectionCls": Connection, "_egress_watched": True})


def _watching(manager):
    """*manager*, a urllib3 pool manager, with pools whose connections each
    call :func:`_opened` as they open their socket (:func:`_watched_pool`)."""
    manager.pool_classes_by_scheme = {
        scheme: _watched_pool(pool) for scheme, pool in manager.pool_classes_by_scheme.items()
    }
    return manager


def _own_credentials(request):
    """The egress session's ``auth``: the credentials *request*'s URL names
    (``user:password@``), as requests sends them for a request that names
    none, and no credential of the server's environment, such as a
    ``.netrc`` entry, which requests reads only for a session with no
    ``auth`` of its own. A request's own ``auth`` stands before the
    session's."""
    from requests.auth import HTTPBasicAuth
    from requests.utils import get_auth_from_url

    user, password = get_auth_from_url(request.url)
    return HTTPBasicAuth(user, password)(request) if user or password else request


@functools.cache
def _session_type():
    """The ``requests.Session`` every egress request is sent with, built on
    first use so the import stays local.

    It reads no answer as a redirect. :func:`fetch` and :func:`download`
    follow each redirect themselves, every hop through the policy, so an
    answer comes back as it came: its body unread and its connection held,
    for the peer check to read where it came from, and for the caller to be
    the first to read its body, through :func:`read_body` or
    :func:`body_chunks` (:func:`_read`): a line of its framing ends at
    64 KiB, and a compressed body is decoded no further than each read asks.

    It sends no credential of its environment: its own ``auth``
    (:func:`_own_credentials`) stands where requests would read ``.netrc``.
    It keeps the rest of its environment (``trust_env``): the proxies and the
    CA bundle the operator set.

    Its connections, all but a SOCKS proxy's, dial as :func:`_connect` does:
    only addresses the address check passed, for any URL but one on the web
    search provider's origin. Each calls :func:`_opened` as it opens its
    socket, for the deadline of the request being sent (:func:`_watching`).
    """
    import requests
    from requests.adapters import HTTPAdapter

    class WatchedAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            _watching(self.poolmanager)

        def proxy_manager_for(self, proxy, **proxy_kwargs):
            return _watching(super().proxy_manager_for(proxy, **proxy_kwargs))

    class NoRedirectSession(requests.Session):
        def __init__(self) -> None:
            super().__init__()
            self.auth = _own_credentials
            # The coding egress reads (:data:`_READ_CODINGS`), and no other:
            # none through a urllib3 that decodes a gzip body whole.
            self.headers["Accept-Encoding"] = "gzip" if _reads_gzip() else "identity"
            for prefix in ("https://", "http://"):
                self.mount(prefix, WatchedAdapter())

        def get_redirect_target(self, resp):  # noqa: ARG002 - no answer is a redirect here
            return None

    return NoRedirectSession


def _session_request(method: str, url: str, **kwargs):
    """One request as ``requests.request`` sends it, on a session of its own
    that no cookie or connection outlives, but with :func:`_session_type`'s
    session: no redirect followed, no body read, no credential of the
    environment sent. A test with no socket stands in for it."""
    with _session_type()() as session:
        return session.request(method, url, allow_redirects=False, stream=True, **kwargs)


def send(method: str, url: str, *, deadline: Deadline, trusted_host=None, **kwargs):
    """One egress request (:func:`_session_request`), handed back once the
    address its connection reached passes the peer check
    (:func:`confirm_peer`), before any of its body is read; refused
    otherwise, with its connection closed. ``kwargs`` are ``requests``'
    own (``timeout``, ``headers``).

    Each connection the request opens, but a SOCKS proxy's, goes only to an
    address the address check passed (:func:`_connect`), unless *url* is on
    the web search provider's origin, the one ``--agent-search-url`` names,
    or DuckDuckGo's API when none is set: *trusted_host*, read as
    :func:`check_url` and :func:`confirm_peer` read it. A connection whose
    lookup gives an address that is not public, or none, dials nothing, and
    the request is refused with the check's words (:class:`EgressRefused`),
    never with a connection error.

    *deadline* watches each connection the request opens, and is checked
    before it is sent and once its answer's headers have come; a
    ``timeout`` is cut to what is left of it. An answer coded otherwise than
    one gzip layer (:data:`_READ_CODINGS`) is refused too, before any of its
    body is read.

    A request that fails raises its own failure (:func:`_refusal_of`): its
    refusal, or else the network's error as it came, never an exception its
    caller was handling as it called, in an ``except`` or a ``finally``.

    The one way an egress request is sent: each transport here and the
    Discovery Catalog's metadata transport send through it, and read its
    body through :func:`read_body` or :func:`body_chunks`."""
    # What the caller is handling as it sends, if anything: what the
    # request raises is chained to it, and it is none of the request's.
    handled = sys.exc_info()[1]
    deadline.check()
    # Every earlier hop's answer is closed before the next hop is sent.
    deadline.let_go()
    if kwargs.get("timeout") is not None:
        kwargs["timeout"] = min(kwargs["timeout"], max(deadline.remaining(), 0.001))
    # The web search provider's origin, read once as the check and the peer
    # check read it: the one request whose connections dial unchecked.
    read = _read_url(url)
    providers = trusted_host is not None and read is not None and _trusted_key(read) == trusted_host
    token, exempt = _DEADLINE.set(deadline), _PROVIDERS_ORIGIN.set(providers)
    try:
        resp = _session_request(method, url, **kwargs)
    except Exception as exc:
        refused = _refusal_of(exc, deadline, handled)
        if refused is None:
            raise
        raise refused from None
    finally:
        _PROVIDERS_ORIGIN.reset(exempt)
        _DEADLINE.reset(token)
    try:
        deadline.check()
        confirm_peer(resp, url, trusted_host)
        _check_coding(resp)
    except BaseException:
        resp.close()
        raise
    return resp


def _check_coding(resp) -> None:
    """Refuse an answer urllib3 would decode otherwise than as one gzip
    layer (:data:`_READ_CODINGS`), read from its ``Content-Encoding`` as
    urllib3 reads it (``HTTPResponse._init_decoder``): a value with a comma,
    which urllib3 decodes in a layer for each word of it, the empty ones
    and those it does not know among them; or deflate, br or zstd. Any
    other single word urllib3 decodes nothing for, and the body is read as
    it came, as before. One gzip layer is refused too through a urllib3
    older than the backend's floor (:func:`_reads_gzip`), which decodes it
    whole."""
    coding = str((resp.headers or {}).get("Content-Encoding") or "").lower()
    if coding in _READ_CODINGS:
        if not _reads_gzip():
            raise EgressRefused(f"the answer is coded as {coding}, which this urllib3 decodes whole: refused")
        return
    if "," in coding:
        raise EgressRefused("the answer is coded as more than one layer, which egress does not read: refused")
    if coding in ("deflate", "br", "zstd"):
        raise EgressRefused(f"the answer is coded as {coding}, which egress does not read: refused")


def read_body(resp, max_bytes: int, deadline: Deadline) -> bytes:
    """*resp*'s body (:func:`_read`), up to one byte past *max_bytes*: that
    byte tells an answer exactly at the bound from a longer one."""
    parts: list[bytes] = []
    size = 0
    while size <= max_bytes:
        chunk = _read(resp, min(_STREAM_CHUNK, max_bytes + 1 - size), deadline)
        if not chunk:
            break
        parts.append(chunk)
        size += len(chunk)
    return b"".join(parts)


def body_chunks(resp, deadline: Deadline):
    """*resp*'s body (:func:`_read`), :data:`_STREAM_CHUNK` bytes at most at
    a time, to its end."""
    while True:
        chunk = _read(resp, _STREAM_CHUNK, deadline)
        if not chunk:
            return
        yield chunk


def _read(resp, amount: int, deadline: Deadline) -> bytes:
    """Up to *amount* bytes of *resp*'s body, decoded as its
    ``Content-Encoding`` says.

    Read through urllib3's ``read``, over http.client's reader, which ends a
    line of the answer's framing, a chunk-size line among them, at 64 KiB.
    urllib3 2.6 and later, the backend's floor, decode no more than a read
    asks. *deadline* is checked after the read, which ends at once when the
    deadline shuts the connection. A read that fails raises its own failure,
    as :func:`send` does (:func:`_refusal_of`)."""
    # What the caller is handling as it reads, if anything: what the read
    # raises is chained to it, and it is none of the read's.
    handled = sys.exc_info()[1]
    try:
        chunk = resp.raw.read(amount, decode_content=True)
    except Exception as exc:
        refused = _refusal_of(exc, deadline, handled)
        if refused is None:
            raise
        raise refused from None
    deadline.check()
    return chunk or b""


def _refusal_of(
    exc: BaseException, deadline: Deadline, handled: BaseException | None = None,
) -> EgressRefused | None:
    """The refusal a request or a read that raised *exc* is, or None when it
    is the network's own failure: an :class:`EgressRefused` in *exc*'s
    chain (:func:`_in_chain`), *exc* itself or one that an error of the
    chain was raised from, was raised during or carries, such as the
    address check's refusal of what a connection's lookup gave
    (:func:`_connect`); else the deadline's, once it has passed (it shut the
    connection); else that of a line of the answer's framing longer than
    64 KiB (http.client's ``LineTooLong``, which urllib3 and requests wrap).

    *handled* is the exception the caller was handling as the request or
    the read began (``sys.exc_info()``, which :func:`send` and :func:`_read`
    read first), in an ``except`` or in a ``finally`` an exception passes
    through; None when there was none. What the request or the read raises
    is chained to it, last of all, since it was being handled when their
    first error was raised. It is the caller's, and so is all it holds:
    neither a refusal nor a line found only through it is the request's, and
    the walk never goes through it."""
    import http.client

    refused = _in_chain(exc, EgressRefused, handled)
    if refused is not None:
        return refused
    if deadline.passed:
        try:
            deadline.check()
        except EgressRefused as passed:
            return passed
    if _in_chain(exc, http.client.LineTooLong, handled) is not None:
        return EgressRefused(f"the answer's framing has a line longer than {_LONGEST_LINE // 1024} KiB: refused")
    return None


def _in_chain(exc: BaseException, kind, handled: BaseException | None = None) -> BaseException | None:
    """The first exception of *kind* in *exc*'s chain: *exc*, then the
    exception each was raised from, or else the one it was raised during,
    or else one it carries among its arguments, as urllib3 and requests wrap
    an error; None when there is none.

    The chain never goes through *handled*, the exception the caller was
    handling as the request or the read that raised *exc* began
    (:func:`_refusal_of`): a link to it is passed over for the exception's
    next link, if it has one. So nothing found only through *handled*
    counts, and a refusal that an error raised during the caller's handling
    carries is found."""
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and cause is not handled and id(cause) not in seen:
        if isinstance(cause, kind):
            return cause
        seen.add(id(cause))
        links = [cause.__cause__, cause.__context__]
        links += [arg for arg in getattr(cause, "args", ()) if isinstance(arg, BaseException)]
        cause = next((link for link in links if link is not None and link is not handled), None)
    return None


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
    parse error a long way from here. The body is read to one byte past the
    bound (:func:`read_body`), so ``fetch`` can tell "exactly at the bound"
    from "truncated".

    Within the deadline of the :func:`fetch` it runs in, or one of
    :data:`DEADLINE_S` of its own (:func:`deadline_of`).
    """
    with deadline_of(DEADLINE_S) as deadline:
        resp = send(
            method, url, deadline=deadline, trusted_host=trusted_host, timeout=TIMEOUT_S,
            headers=dict(headers) if headers else None,
        )
        try:
            body = read_body(resp, max_bytes, deadline)
            return resp.status_code, dict(resp.headers), body, resp.headers.get("Location")
        finally:
            # ``stream=True`` leaves the connection open until the body is
            # drained, which a read that stops at the bound does not do.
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

    Within the deadline of the :func:`download` it runs in, or one of
    :data:`DOWNLOAD_DEADLINE_S` of its own, which the stream's ``close``
    lets go.
    """
    sent = {"Accept-Encoding": "identity"}
    sent.update(headers or {})
    deadline = _DEADLINE.get()
    own = deadline is None
    if own:
        deadline = Deadline(DOWNLOAD_DEADLINE_S)
    try:
        resp = send(method, url, deadline=deadline, trusted_host=trusted_host, timeout=timeout_s, headers=sent)
    except BaseException:
        if own:
            deadline.stop()
        raise
    return (
        resp.status_code,
        dict(resp.headers),
        resp.headers.get("Location"),
        _ResponseStream(resp, deadline, own=own),
    )


class _ResponseStream:
    """A closeable chunk iterator over a streamed response
    (:func:`body_chunks`). Its ``close`` closes the response, and lets go of
    a deadline the request had of its own."""

    def __init__(self, resp, deadline: Deadline, *, own: bool = False):
        self._resp = resp
        self._deadline = deadline
        self._own = own

    def __iter__(self):
        return body_chunks(self._resp, self._deadline)

    def close(self):
        try:
            self._resp.close()
        finally:
            if self._own:
                self._deadline.stop()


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


def _policy_hop(url: str, *, resolver, trusted_host, budget, deadline: Deadline) -> None:
    """Clear one hop through the policy, or raise.

    The single implementation of "check this URL, then charge it", shared by
    :func:`fetch` and :func:`download` so the SSRF walk, the scheme allowlist
    and the budget accounting cannot drift between the two. Its name lookup
    keeps to *deadline* (:func:`_resolver_within`). A refusal at a lookup
    this process could not make now carries the number of its error
    (``not_opened_now``), as the check's own refusal does.
    """
    cut: list = []
    unopened: list = []
    ok, reason = check_url(
        url, resolver=_resolver_within(resolver, deadline, cut, unopened), trusted_host=trusted_host,
    )
    if not ok:
        if cut:
            # The deadline cut the lookup short: the deadline's refusal. Any
            # other is the policy's, though the deadline passed since.
            raise cut[0]
        raise EgressRefused(reason, not_opened_now=unopened[0] if unopened else None)
    # Charged per hop, so a redirect chain costs what it actually costs.
    if budget is not None:
        budget.spend()


def _next_redirect(status, location, current: str, redirects: int) -> str | None:
    if status in (301, 302, 303, 307, 308) and location:
        if redirects + 1 > MAX_REDIRECTS:
            raise EgressRedirectRefused(f"more than {MAX_REDIRECTS} redirects", status=int(status))
        return urljoin(current, location)
    return None


def _next_hop(status, location, current: str, redirects: int, first: str, keys: list, *,
              own_host: bool = False) -> str | None:
    """Where a redirect sends the request next (:func:`_next_redirect`), or
    None for an answer that is no redirect.

    *keys* are the request's keys (its ``params``' values and its
    ``secret_headers``' values), which go only to the origin *first* is on:
    a redirect to any other origin whose URL carries one of them
    (:func:`_carries`) is refused, never followed. With *own_host*, so is
    every redirect to another host than *first*'s
    (:class:`EgressRedirectRefused`). Shared by :func:`fetch` and
    :func:`download`."""
    following = _next_redirect(status, location, current, redirects)
    if following is not None and own_host and url_host(following) != url_host(first):
        raise EgressRedirectRefused("the answer redirects to another host: not followed", status=int(status))
    if following is not None and keys and url_origin(following) != url_origin(first) and _carries(following, keys):
        raise EgressRefused(
            "the answer redirects to another origin with the request's key in its URL: not followed"
        )
    return following


def _keys_of(params: dict | None, secret_headers: dict | None) -> list:
    """The values a request's keys are: its ``params``' and its
    ``secret_headers``'."""
    return [str(value) for value in (*(params or {}).values(), *(secret_headers or {}).values())]


def keys_sent(params: dict | None, secret_headers: dict | None) -> dict:
    """The keys a request sends, by the name of the parameter or header that
    carries each: every value of *params* and *secret_headers*. A name two
    carry is told apart by a ``'``."""
    keys: dict = {}
    for name, value in (*(params or {}).items(), *(secret_headers or {}).items()):
        label = str(name)
        while label in keys:
            label += "'"
        keys[label] = str(value)
    return keys


def _sent(params: dict | None, secret_headers: dict | None, mark: str | None = None, *,
          scope: bool = False) -> redaction.Scrubber | redaction.Scrubbers:
    """The scrubber of the keys a request sends (:func:`keys_sent`), each
    marked by *mark*, or by the name of what carries it when None
    (``«redacted:<name>»``): what it returns or raises holds none of them,
    whole, before anything cuts it. With *scope*, then of every key of the
    scope it is made in and this Curio's own too (``sink_keys.keys``), each
    by its own name."""
    sent = redaction.Scrubber(keys_sent(params, secret_headers).items(), template=mark or redaction.REDACTED_TEMPLATE)
    return redaction.Scrubbers(sent, sink_keys.keys()) if scope else sent


def without_sent_keys(text, *, params: dict | None = None, secret_headers: dict | None = None,
                      key_mark: str | None = None):
    """*text* as :func:`fetch` and :func:`download` hand a text back: without
    the keys a request with *params* and *secret_headers* sends, each marked
    by *key_mark* (:func:`_sent`)."""
    return _sent(params, secret_headers, key_mark)(text)


def _keys_kept_out(call):
    """*call*, a request of this module's: what it raises holds none of the
    keys it sends (``sink_keys.failure_without``), nor the scope's when it
    asks for that (``scope_keys``), whole, as what it returns holds none
    (:func:`fetch`, :func:`download`). Raised without its chain, a failure
    keeps the number of the error of an open this process could not make
    now that it met, out of open files or memory, as its
    ``not_opened_now`` (``reads.cannot_open_now``), which holds no words of
    it."""
    @functools.wraps(call)
    def request(*args, **kwargs):
        try:
            return call(*args, **kwargs)
        except Exception as exc:
            sent = _sent(kwargs.get("params"), kwargs.get("secret_headers"), kwargs.get("key_mark"),
                         scope=bool(kwargs.get("scope_keys")))
            if not sent:
                raise
            from utk_curio.backend.app import reads

            unopened = reads.cannot_open_now(exc)
            if unopened is not None:
                try:
                    exc.not_opened_now = unopened.errno
                except AttributeError:
                    # A failure that takes no attribute keeps none.
                    pass
            raise sink_keys.failure_without(exc, sent) from None

    return request


def _cut_bytes(text: str, max_bytes: int) -> str:
    """*text*'s first *max_bytes* bytes in UTF-8, read back as text."""
    return text.encode("utf-8", errors="surrogatepass")[:max_bytes].decode("utf-8", errors="replace")


def _content_type(headers: dict) -> str:
    return str(headers.get("Content-Type") or headers.get("content-type") or "")


def _carries(url: str, values) -> bool:
    """Whether *url* holds one of *values*, by the one redactor's rule
    (``redaction.holds``), which a probe's evidence and the Discovery
    Catalog's transport are redacted by too: a value of
    ``redaction.MIN_REDACT_CHARS`` characters or more anywhere in it, or a
    long word of one such as the token of ``Bearer <token>``; a shorter
    value, which is a part of many words, only where it stands as a whole
    piece of it (its user name or password, a label of its host, a path
    segment or one of its parameters, a query or fragment piece, its name or
    its value). Each as written, or as a URL, JSON or HTML writes it, read
    as written and decoded to the end, a few times however many pieces the
    URL has; a URL whose escapes still change it after the redactor's bound
    carries them all."""
    from utk_curio.common.redaction import holds

    return holds(url, [str(value) for value in values if str(value)])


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


@_keys_kept_out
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
    deadline_s: float | None = None,
    key_mark: str | None = None,
    scope_keys: bool = False,
    follow_redirects: bool = True,
) -> EgressResult:
    """Fetch one URL under the full policy. Raises :class:`EgressRefused` on
    a policy violation (any hop); transport errors propagate (the caller maps
    them to an unreachable/infrastructure outcome).

    ``follow_redirects`` False returns a redirect's own answer, its
    ``Location`` not asked: for a check that asks only whether a host answers
    (/monitor's status row).

    ``deadline_s`` (:data:`DEADLINE_S` when None): when the request must
    have ended, every hop and the body's read together (:class:`Deadline`);
    it is refused then.

    ``trusted_host`` (dev/90 A2): the key of the web search provider's
    origin, from :func:`trusted_host_of`: the one ``--agent-search-url``
    names, or DuckDuckGo's API when none is set. Every hop is checked, so a
    redirect off that origin gets the full default-deny policy.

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

    What it returns and raises holds none of those keys, whole: its URLs,
    content type, headers and body, the body scrubbed whole before it is cut
    to ``max_bytes``. Each stands as ``key_mark``, or as the mark of the
    parameter's or header's name when None (:func:`_sent`). With
    ``scope_keys``, for a page a model reads, it holds none of the scope's
    keys either (``sink_keys``); without it, an answer is as it came but for
    the keys sent, as its caller reads it, and a text that leaves the server
    is scrubbed of every other key where it leaves.
    """
    request_fn = request_fn or _default_request
    started = time.monotonic()
    # dev/116: a keyed probe's query parameters join the URL BEFORE the policy
    # check, so every hop is judged on the request actually made.
    url = with_params(url, params)
    keys = _keys_of(params, secret_headers)
    current = url
    redirects = 0
    with _deadline_for(DEADLINE_S if deadline_s is None else deadline_s) as deadline:
        while True:
            deadline.check()
            _policy_hop(current, resolver=resolver, trusted_host=trusted_host, budget=budget, deadline=deadline)
            # ``trusted_host`` so the peer check knows the web search
            # provider's origin, which it exempts; ``max_bytes`` so the
            # transport stops reading at the bound the CALLER set rather than
            # this module's default;
            # ``headers`` so a keyed probe sends its credential (dev/116).
            # Only the kwargs a given request_fn declares are passed, so every
            # two-argument test double keeps working unchanged.
            candidates = {"trusted_host": trusted_host, "max_bytes": max_bytes}
            hop_headers = _hop_headers(headers, secret_headers, current, url)
            if hop_headers:
                candidates["headers"] = hop_headers
            extra = _accepted_kwargs(request_fn, candidates)
            # Unpacked as ``resp_headers``: ``headers`` is this call's REQUEST
            # headers, and rebinding it here would send the previous
            # response's headers on the next hop of a redirect chain.
            status, resp_headers, body, location = request_fn(method, current, **extra)
            following = _next_hop(status, location, current, redirects, url, keys) if follow_redirects else None
            if following is not None:
                redirects += 1
                current = following
                continue
            truncated = len(body) > max_bytes
            sent = _sent(params, secret_headers, key_mark, scope=scope_keys)
            text = _cut_bytes(sent(body.decode("utf-8", errors="replace")), max_bytes) if sent else (
                body[:max_bytes].decode("utf-8", errors="replace"))
            if truncated:
                text += "\n" + agent_text.message("egress.body-truncated")
            result = EgressResult(
                url=sent(url),
                final_url=sent(current),
                status=int(status),
                content_type=sent(_content_type(resp_headers)),
                body=text,
                truncated=truncated,
                redirects=redirects,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                headers=sent(dict(resp_headers or {})),
            )
            result.audit = {
                "url": result.url,
                "finalUrl": result.final_url,
                "status": result.status,
                "bytes": len(body),
            }
            if audit is not None:
                audit.append(result.audit)
            return result


@_keys_kept_out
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
    deadline_s: float | None = None,
    key_mark: str | None = None,
    own_host: bool = False,
) -> DownloadResult:
    """Stream one URL to *sink* under the same policy :func:`fetch` uses,
    with a deadline of ``deadline_s``, :data:`DOWNLOAD_DEADLINE_S` when None.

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
    carries a value of either is refused, never followed. With *own_host*, a
    redirect to any other host than *url*'s is refused before it is followed
    (:class:`EgressRedirectRefused`).

    An answer that ends before its declared length, or in the middle of a
    chunk, raises what urllib3 raises for it (its ``ProtocolError``), once what
    came of it is in the sink: the caller drops what it wrote.

    ``before_body(headers, final_url)``, when given, is called with the last
    hop's response headers before a single body byte is read, and with its
    ``status`` too when it takes that keyword; whatever it raises ends the
    download there.

    What it returns and raises holds none of the keys it sent, whole, each
    marked as :func:`fetch` marks it (``key_mark``).
    """
    request_fn = request_fn or _default_stream_request
    started = time.monotonic()
    url = with_params(url, params)
    keys = _keys_of(params, secret_headers)
    current = url
    redirects = 0
    with _deadline_for(DOWNLOAD_DEADLINE_S if deadline_s is None else deadline_s) as deadline:
        while True:
            deadline.check()
            _policy_hop(current, resolver=resolver, trusted_host=trusted_host, budget=budget, deadline=deadline)
            status, response_headers, location, chunks = request_fn(
                method, current, trusted_host=trusted_host,
                headers=_hop_headers(headers, secret_headers, current, url), timeout_s=timeout_s,
            )
            try:
                following = _next_hop(status, location, current, redirects, url, keys, own_host=own_host)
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
                    # Checked BEFORE writing, so the sink never sees a byte
                    # past the bound even when Content-Length lied or was
                    # absent.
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

            # What it returns holds none of the keys it sent.
            sent = _sent(params, secret_headers, key_mark)
            result = DownloadResult(
                url=sent(url),
                final_url=sent(current),
                status=int(status),
                content_type=sent(_content_type(response_headers)),
                bytes_written=written,
                sha256=digest.hexdigest(),
                headers=sent(dict(response_headers)),
                redirects=redirects,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            result.audit = {
                "url": result.url,
                "finalUrl": result.final_url,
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

"""The address policy every outbound request in Curio passes through.

Extracted from ``agents/egress.py``, whose docstring opens "THE one module
that speaks HTTP **on an agent's behalf**". That is still true of that module,
and it is why this one exists: the Discovery Catalog's transport is not an
agent, so it needs the policy without inheriting the agent framing or the
agent-shaped body bound. ``agents/egress.py`` re-exports every name defined
here, so its own callers are unchanged and see the same objects.

Default-deny:

- ``https``/``http`` only (no other schemes, ever);
- private, loopback, link-local, IPv6 site-local, reserved, and multicast
  addresses are refused AFTER DNS resolution (a hostname that resolves to
  169.254.169.254 is refused even though the URL looks public - the classic
  SSRF shapes);
- redirects are followed manually by the caller, each hop re-checked here,
  capped at :data:`MAX_REDIRECTS`.

:class:`PinnedTransport` applies the same check inside an httpx2 client: each
request's host is resolved once, and the connection goes to an address that
lookup returned and the check passed. The agents' egress session applies it
to each connection it opens, but a SOCKS proxy's, for any URL but one on
the web search provider's origin (``agents/infrastructure/egress.py``): the
connection's own lookup goes through :func:`public_addresses`, and only an
address it passed is dialled.

A refusal's words are for whoever asked. A refusal of an address says the
host and the policy's reason, with no address but the host's own text. It
carries the address as data (:class:`EgressRefused`'s ``host`` and
``address``), and one line of the server's log names the host and the
address (:func:`_refused_address`).

The resolver is injectable so tests never touch the network.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import threading
from urllib.parse import unquote, urlsplit

log = logging.getLogger(__name__)

ALLOWED_SCHEMES = ("https", "http")
DEFAULT_PORTS = {"https": 443, "http": 80}
MAX_REDIRECTS = 5
# The per-run tool budget (enforced by the agent run loop, named here).
MAX_CALLS_PER_RUN = 4


class EgressRefused(ValueError):
    """The egress policy refuses the request: before it connects, at its
    connection, or at its answer, as the peer check (:func:`confirm_peer`)
    does once the request has gone out.

    Its words (its one argument) are for whoever asked. A refusal of an
    address says the host and the policy's reason, and no address but the
    host's own text. It carries the address as data, for tests, never for
    words: ``host``, the name looked up, and ``address``, what its lookup
    gave or the peer its connection reached. The check's one line of the
    server's log names both (:func:`_refused_address`). Every other refusal
    carries None, and so does one made again from its words: a fetch's or a
    download's refusal at the check's lookup, made from :func:`check_url`'s
    reason; Discovery's transport's, made without a source's key; and
    :class:`PinnedTransport`'s.
    """

    host: str | None = None
    address: str | None = None

    def __init__(self, *args, host: str | None = None, address: str | None = None) -> None:
        super().__init__(*args)
        self.host = host
        self.address = address


class EgressTooLarge(EgressRefused):
    """The response is larger than the caller's byte bound.

    A subclass so every existing ``except EgressRefused`` keeps catching it,
    while a caller that wants to tell "too big" from "policy said no" can.
    They deserve different HTTP statuses: an oversized dataset is the user's
    request being too big (4xx), not the server refusing an address (5xx).
    """


class CallBudget:
    """Counts the HTTP requests a run has actually made.

    The per-run bound used to be counted by the *caller*, one tick per
    candidate row, while a single row could issue a dozen real requests: a
    Socrata verification fetched twice and each fetch followed up to
    ``MAX_REDIRECTS`` hops. Counting here, at the one place a request is
    issued, makes ``MAX_CALLS_PER_RUN`` mean what it says.
    """

    __slots__ = ("limit", "used")

    def __init__(self, limit: int = MAX_CALLS_PER_RUN) -> None:
        self.limit = limit
        self.used = 0

    @property
    def exhausted(self) -> bool:
        return self.used >= self.limit

    def spend(self) -> None:
        if self.exhausted:
            raise EgressRefused(
                f"the per-run egress budget of {self.limit} requests is spent"
            )
        self.used += 1


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None)
    return sorted({info[4][0] for info in infos})


def trusted_host_of(url: str) -> tuple[str, str, int | None] | None:
    """The ``(scheme, hostname, port)`` key of the web search provider's
    origin (dev/90 A2): the one ``--agent-search-url`` names, or
    DuckDuckGo's API when none is set.

    Only the web search provider's URL mints this key, never model output,
    and never a catalog manifest. The URL is read as :func:`check_url` reads
    the URL it compares with this key (:func:`_trusted_key`): its scheme,
    its host lowercased in the form DNS is asked it, and its port as
    written. So the same host and port over another scheme is not the
    provider's origin. None when the URL has no usable host or no single
    reading; a port that is not a number raises ``ValueError``, as
    ``urlsplit`` reads it.
    """
    parts = split_unambiguous(url)
    if parts is None or not parts.hostname:
        return None
    host = _dns_name(parts.hostname)
    return None if host is None else (parts.scheme, host, parts.port)


def _trusted_key(read) -> tuple[str, str, int | None]:
    """The key :func:`trusted_host_of` mints, of a URL as :func:`_read` read it."""
    return (read[0].scheme, read[1], read[2])


def url_origin(url: str) -> tuple[str, str, int | None] | None:
    """``(scheme, host, port)`` of *url* as every HTTP client Curio sends
    through reads it (:func:`_read`), the port defaulted by its scheme, or
    None for a URL that has none or no single reading (which then matches
    nothing).

    Where a key may go is decided by this one comparison: a redirect keeps a
    secret header only on the origin it started at, a redirect elsewhere
    never carries a request's key in its URL, a Discovery source's token goes
    only to its own origin, and a saved connection key only to the one it is
    saved for (``source_grounding.key_for``).
    """
    read = _read(url)
    if read is None or not read[0].scheme:
        return None
    scheme, host, port = read[0].scheme, read[1], read[2]
    return (scheme, host, port if port is not None else DEFAULT_PORTS.get(scheme))


def origin_text(origin: tuple[str, str, int | None]) -> str:
    """*origin* (:func:`url_origin`) as a URL writes it: ``https://host``,
    with its port only when it is not its scheme's."""
    scheme, host, port = origin
    shown = f"[{host}]" if ":" in host else host
    default = port is None or port == DEFAULT_PORTS.get(scheme)
    return f"{scheme}://{shown}" + ("" if default else f":{port}")


def url_host(url: str) -> str | None:
    """The host of *url*, lowercased, in the form DNS is asked it, as every
    HTTP client Curio sends through reads it (:func:`_read`); None for a URL
    with no host or no single reading.

    The host a check that keeps a URL to a list of hosts compares
    (``mapillary.host_allowed``).
    """
    read = _read(url)
    return None if read is None else read[1]


def _read(url: str):
    """*url* as every HTTP client Curio sends through reads it: its parts
    (:func:`split_unambiguous`), its host lowercased in the form DNS is asked
    it (:func:`_dns_name`), and its port as written, None when it names none.
    None for a URL with no single reading, no host, a host the clients encode
    two ways or refuse, or a port that is not a number.

    The one reading of a URL's host: a key is picked by it (:func:`url_origin`),
    the address policy resolves it (:func:`check_url`), and a check of a URL
    against a base (:func:`on_base`) or a list of hosts (:func:`url_host`)
    compares it."""
    parts = split_unambiguous(url)
    if parts is None or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    host = _dns_name(parts.hostname)
    return None if host is None else (parts, host, port)


#: An ASCII control character. ``urlsplit`` drops a tab or a line break from
#: anywhere in a URL, and strips control characters in front of one, before it
#: reads it; the HTTP clients keep them.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def split_unambiguous(url: str):
    """``urlsplit(url)``, or None when an HTTP client Curio sends through
    (requests, over urllib3, and ``urllib.request``) could read *url*
    otherwise than ``urlsplit`` does, or *url* does not parse.

    They read most URLs alike, and differ in five ways. ``urlsplit`` drops a
    tab or a line break, and strips control characters in front, before it
    reads. ``urllib.request`` strips whitespace at either end first. urllib3
    ends an authority at a backslash, where ``urlsplit`` reads on to the next
    ``/``. ``urllib.request`` takes the fragment from the last ``#``, where
    ``urlsplit`` takes it from the first. And requests decodes a
    percent-escape of a letter, a digit or ``-._~`` in a host, and
    ``urllib.request`` every escape in it, where ``urlsplit`` keeps the
    escape. So a URL holding a control character, whitespace at either end,
    more than one ``#``, a backslash in its authority, or a ``%`` in its host
    has no single reading.
    """
    if not isinstance(url, str) or _CONTROL.search(url) or url != url.strip() or url.count("#") > 1:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return None if "\\" in parts.netloc or "%" in (parts.hostname or "") else parts


def on_base(url: str, base: str) -> bool:
    """Whether *url* is on the site *base* names, compared by their parts and
    never by their text: the same scheme; the same host, lowercased, in the
    form DNS is asked it (:func:`_dns_name`); the same port, one not written
    being its scheme's; no user name or password; and, when *base* has a path,
    a path at it or under it, segment by segment (:func:`_at_or_under`). A URL
    with no single reading (:func:`split_unambiguous`) is on no base.

    The one check of a URL against a base: a Discovery source's
    (``BaseProvider.assert_on_base``, a CKAN file, a Hugging Face listing's
    next page, Overture's catalog, a bucket's file) and a package build's
    registry (``packages/builder/deps.py``), where remote data names the URL.
    """
    here, there = _site(url), _site(base)
    if here is None or there is None or here[:3] != there[:3]:
        return False
    root = there[3].rstrip("/")
    return not root or _at_or_under(here[3], root)


def _site(url: str) -> tuple[str, str, int | None, str] | None:
    """*url*'s scheme, host as DNS is asked it and port (:func:`url_origin`),
    and its path; or None for a URL with no single reading, with a user name
    or password, or whose host IDNA refuses."""
    parts = split_unambiguous(url)
    origin = url_origin(url) if parts is not None and "@" not in parts.netloc else None
    return None if origin is None else (*origin, parts.path)


def _dns_name(host: str) -> str | None:
    """*host*, lowercased, with each label that is not ASCII in its IDNA
    form, or None for a label the HTTP clients encode two ways or refuse.

    urllib3 encodes a label by IDNA 2008, and the standard library's
    ``socket`` and ``ssl``, under ``urllib.request``, by IDNA 2003, which maps
    some labels onto others (``ß`` onto ``ss``). So a label is taken only
    when both encode it, to the same name."""
    if host.isascii():
        return host
    try:
        import idna  # what urllib3 encodes a host with; requests depends on it
    except ImportError:
        return None
    labels = []
    for label in host.split("."):
        if not label.isascii():
            try:
                encoded = idna.encode(label, strict=True, std3_rules=True)
                if label.encode("idna") != encoded:
                    return None
            except UnicodeError:  # idna.IDNAError is one
                return None
            label = encoded.decode("ascii")
        labels.append(label)
    return ".".join(labels)


def _at_or_under(path: str, root: str) -> bool:
    """Whether *path* is *root* or under it, segment by segment, holding no
    segment that a client or a server resolves to another place: ``.`` or
    ``..``, percent-encoded or not, followed by ``;`` parameters or not
    (Tomcat reads ``..;`` as ``..``), or set off by an encoded slash or a
    backslash."""
    if path != root and not path.startswith(root + "/"):
        return False
    return not any(
        segment.split(";", 1)[0] in (".", "..")
        for segment in re.split(r"[/\\]", unquote(path))
    )


def check_url(
    url: str, *, resolver=None,
    trusted_host: tuple[str, str, int | None] | None = None,
) -> tuple[bool, str]:
    """``(ok, reason)`` - scheme allowlist + post-DNS address policy, on the
    host every HTTP client Curio sends through reads in *url* (:func:`_read`):
    a URL with no single reading is refused before anything is resolved, and
    the name resolved is the one the client asks DNS.

    ``trusted_host`` (dev/90 A2) exempts EXACTLY that (scheme, hostname, port)
    from the address policy: the web search provider's origin, the one
    ``--agent-search-url`` names, or DuckDuckGo's API when none is set, so a
    loopback/private search provider (local SearXNG) is reachable. The
    scheme allowlist still applies, and any OTHER scheme, host or port -
    including every redirect hop off the provider - gets the full
    default-deny policy.
    """
    resolver = resolver or _default_resolver
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        return False, f"unparseable URL: {exc}"
    if parts.scheme not in ALLOWED_SCHEMES:
        return False, f"scheme {parts.scheme!r} is not allowed (https/http only)"
    if not parts.hostname:
        return False, "the URL has no host"
    read = _read(url)
    if read is None:
        return False, "the URL's host or port has no single reading"
    host = read[1]
    if trusted_host is not None and _trusted_key(read) == trusted_host:
        return True, ""  # the web search provider's origin (dev/90 A2)
    try:
        public_addresses(host, resolver=resolver)
    except EgressRefused as refused:
        return False, str(refused)
    return True, ""


def public_addresses(host: str, *, resolver=None) -> list[str]:
    """Every address *host* resolves to, each one public; raises
    :class:`EgressRefused` with the reason when the host does not resolve or
    any of its addresses is not public.

    The one check of a host's addresses: :func:`check_url` runs it, and so
    does each connection that dials only an address it returned, so no other
    lookup of the name can send that connection elsewhere: a connection the
    agents' egress session opens, but a SOCKS proxy's, for any URL but one
    on the web search provider's origin, on that connection's own lookup
    (``agents/infrastructure/egress.py``), :class:`PinnedTransport`'s, and
    the bucket mount proxy's (``discovery/infrastructure/mount_proxy.py``).

    A refusal of an address names the host and the reason, and carries the
    first address the check refuses (:func:`_refused_address`), whose one
    line of the server's log names it. A host that does not resolve is
    refused with no line.
    """
    resolver = resolver or _default_resolver
    try:
        addresses = list(resolver(host))
    except OSError as exc:
        raise EgressRefused(f"the host does not resolve: {exc}") from None
    if not addresses:
        raise EgressRefused("the host does not resolve")
    for address in addresses:
        ok, reason = _address_is_public(address, host)
        if not ok:
            raise _refused_address(host, address, reason)
    return addresses


def _refused_address(host: str, address: str, reason: str, *, peer: bool = False) -> EgressRefused:
    """The refusal of *host*, whose lookup gave *address*, or whose
    connection reached it (*peer*), which the check refused for *reason*:
    the reason as its words, and the host and the address as its data
    (:class:`EgressRefused`). The one place an address the check read is
    written: one warning on the server's log names the host and the
    address."""
    reached = "its connection reached" if peer else "it resolves to"
    log.warning("The egress policy refused host %r: %s %r, which the check refuses", host, reached, address)
    return EgressRefused(reason, host=host, address=address)


def _address_is_public(address: str, host: str) -> tuple[bool, str]:
    """``(ok, reason)`` for one resolved address.

    An ALLOWLIST (``is_global``) rather than a denylist of the private ranges.
    A denylist has to enumerate every non-public range and stay correct as new
    ones are assigned, and it was already missing one: RFC 6598 carrier-grade
    NAT space ``100.64.0.0/10`` is not private, loopback, link-local, reserved,
    multicast or unspecified, so it passed every check while being directly
    reachable internal space on CGNAT and cloud-NAT deployments. ``is_global``
    is the property actually wanted, and CPython keeps it current.

    ``is_global`` passes multicast addresses and IPv6 site-local ones
    (``fec0::/10``), so the check refuses those itself (:func:`_public`), in
    the address and in an IPv4 address it carries.

    The reason names *host*, and no address but the host's own text (an
    address only when the host is written as one): neither *address*, nor
    an IPv4 address it carries, nor the text of one the check cannot read.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False, f"host {host!r} resolves to an address the check cannot read - refused"
    # IPv4-mapped IPv6 (``::ffff:169.254.169.254``) is unwrapped first. Modern
    # CPython delegates the address properties for these, but the floor in
    # requires-python does not, and the mapped form is a classic bypass.
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    inside = _ipv4_inside(ip)
    if not _public(ip) or (inside is not None and not _public(inside)):
        return False, f"host {host!r} resolves to a non-public address - refused"
    return True, ""


def _public(ip) -> bool:
    """Whether the address *ip* is public: global (``is_global``), and
    neither multicast nor IPv6 site-local."""
    return ip.is_global and not ip.is_multicast and not (ip.version == 6 and ip.is_site_local)


#: The IPv6 ranges whose addresses carry an IPv4 address in their last 32
#: bits: NAT64's well-known prefix and its local-use block (RFC 6052, RFC
#: 8215), the IPv4-compatible addresses (RFC 4291) and the IPv4-translated
#: ones (RFC 2765).
_IPV4_INSIDE = tuple(
    ipaddress.IPv6Network(network) for network in ("64:ff9b::/96", "64:ff9b:1::/48", "::/96", "::ffff:0:0:0/96")
)


def _ipv4_inside(ip) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address of :data:`_IPV4_INSIDE` carries,
    which the check reads as well as the IPv6 address itself; None for any
    other address."""
    if ip.version != 6 or not any(ip in network for network in _IPV4_INSIDE):
        return None
    return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)


def _dial_directly(host: str):
    """The transport :class:`PinnedTransport` sends a request for *host*
    through when no dialer is given: httpx2's own, with no proxy."""
    import httpx2

    return httpx2.HTTPTransport()


def _refused_by_policy(host: str, reason: str) -> BaseException:
    """What :class:`PinnedTransport` raises for a refused *host* when no
    ``refused`` is given: :class:`EgressRefused` with the check's reason."""
    return EgressRefused(reason)


class PinnedTransport:
    """An httpx2 transport that sends each request only to an address the
    policy passed, the request's host resolved once for it.

    For every request it is handed, every hop of a redirect among them, it
    reads the host the client would dial (``request.url.raw_host``), resolves
    it once through :func:`public_addresses` and raises ``refused(host,
    reason)`` when any address is not public or none resolves, before any
    connection. Otherwise it sends a copy of the request to the first
    address, the URL's host replaced by that address and the request's own
    headers, its ``Host`` among them, its stream and its extensions (the
    timeouts) kept, with ``sni_hostname`` set to the host for https, so TLS
    names and verifies the host as it would have. A connection that cannot
    be made tries the next address. Each host has a transport of its own
    (``dialer(host)``, httpx2's own by default), so a connection made for one
    name never carries another's request. The response is the inner
    transport's, untouched.

    It mounts no proxy: a client made with it is made with ``trust_env``
    off, and its own transports take no proxy. *resolver*, *dialer* and
    *refused* are seams for tests and callers; it is an httpx2 transport by
    its methods, so this module imports httpx2 only once one is used.
    """

    def __init__(self, *, resolver=None, dialer=None, refused=None) -> None:
        self._resolver = resolver
        self._dialer = dialer or _dial_directly
        self._refused = refused or _refused_by_policy
        self._transports: dict = {}
        self._lock = threading.Lock()

    def handle_request(self, request):
        import httpx2

        host = request.url.raw_host.decode("ascii")
        try:
            addresses = public_addresses(host, resolver=self._resolver)
        except EgressRefused as exc:
            raise self._refused(host, str(exc)) from None
        transport = self._transport_for(host)
        extensions = dict(request.extensions)
        if request.url.scheme == "https":
            extensions["sni_hostname"] = host
        *others, last = addresses
        for address in others:
            try:
                return transport.handle_request(_pinned(request, address, extensions))
            except (httpx2.ConnectError, httpx2.ConnectTimeout):
                continue  # the next address the check passed
        return transport.handle_request(_pinned(request, last, extensions))

    def _transport_for(self, host: str):
        with self._lock:
            transport = self._transports.get(host)
            if transport is None:
                transport = self._transports[host] = self._dialer(host)
            return transport

    def close(self) -> None:
        with self._lock:
            transports, self._transports = list(self._transports.values()), {}
        for transport in transports:
            transport.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __del__(self) -> None:
        # As an SDK's own client does once nothing holds it: its connections
        # close with it.
        try:
            self.close()
        except Exception:  # noqa: BLE001 - a close that fails here has no one to tell
            return


def _pinned(request, address: str, extensions: dict):
    """A copy of *request* sent to *address*: the same method, URL but its
    host, headers, stream and *extensions*."""
    import httpx2

    host = f"[{address}]" if ":" in address else address
    return httpx2.Request(
        request.method, request.url.copy_with(host=host), headers=request.headers,
        stream=request.stream, extensions=extensions,
    )


def _connection_socket(resp):
    """The socket urllib3's connection of *resp* holds."""
    return resp.raw._connection.sock  # type: ignore[attr-defined]


def _response_socket(resp):
    """The socket the stream *resp* reads from holds (``socket.makefile``'s
    reader, under http.client's response)."""
    return resp.raw._fp.fp.raw._sock  # type: ignore[attr-defined]


def _peer_address(resp) -> str | None:
    """The IP this response is actually connected to, or None if unavailable.

    Reaches through requests into the socket: urllib3's connection holds it,
    unless the response closes the connection (HTTP/1.0, or ``Connection:
    close``), when http.client hands the socket to the response and the
    stream the response reads from holds it. The attribute chains are
    private and vary by version, so a None means "could not confirm", which
    :func:`confirm_peer` refuses.
    """
    for reach in (_connection_socket, _response_socket):
        try:
            sock = reach(resp)
            if sock is not None:
                return sock.getpeername()[0]
        except Exception:  # noqa: BLE001 - any failure means "unknown"
            continue
    return None


def confirm_peer(resp, url: str, trusted_host=None) -> None:
    """Re-check the address we actually connected to, after connecting.

    The second check of a connection the agents' egress session makes:
    each connection it opens, but a SOCKS proxy's, for any URL but one on
    the web search provider's origin, looks the host up again and dials
    only an address :func:`public_addresses` passed on that lookup
    (``agents/infrastructure/egress.py``'s ``_connect``), and this check
    reads the address the answer came from, before any of its body is read.
    Through an HTTP proxy the environment names, the proxy looks the host
    up, and the address read is the proxy's. A SOCKS proxy's connection,
    which urllib3 dials its own way, has this check alone, made once its
    request line and headers have gone out.

    A response whose peer cannot be read (:func:`_peer_address`) is refused
    too: the check passes only an address it read and found public.

    A refused peer is refused in words that name the host and the reason,
    and the refusal carries the peer it read (:func:`_refused_address`),
    whose one line of the server's log names it.

    The web search provider's origin, *trusted_host*, is exempt: the one
    ``--agent-search-url`` names, or DuckDuckGo's API when none is set. It
    is exempt only as :func:`check_url` reads *url* (:func:`_read`,
    :func:`_trusted_key`): a URL with no single reading is exempt from
    nothing.
    """
    read = _read(url)
    host = read[1] if read is not None else ""
    if trusted_host is not None and read is not None and _trusted_key(read) == trusted_host:
        return
    peer = _peer_address(resp)
    if peer is None:
        raise EgressRefused("the address this answer came from could not be read - refused")
    ok, reason = _address_is_public(peer, host)
    if not ok:
        raise _refused_address(host, peer, f"{reason} (connected peer differed from the checked address)", peer=True)

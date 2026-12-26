"""The static server for the built frontend, with deep links and dashboard pages."""

import json
import os
import re
import socket
import urllib.error
import urllib.request

from html import escape as html_escape
from http import HTTPStatus
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

from utk_curio.common.backend_address import backend_base_url
from utk_curio.common.request_deadline import RequestHeadDeadline


# How long the page server waits for the backend to assemble a dashboard before
# serving the page without its data. Generous because assembling reads every
# artifact behind a tile, and mean because a visitor is sitting on a blank tab:
# past this the page loads and fetches for itself, which is what it did before.
DASHBOARD_EMBED_TIMEOUT = 30

# How ``GET /api/projects/<id>/dashboard`` refuses to build a dashboard as a page
# of its own: 413, its data is over the page's size limit; 409, a pinned tile
# loads its own data; 503, a tile's saved output could not be read, so try
# again. The page then carries the backend's reason instead of the data
# (``_refused_page``), shows it, and fetches nothing.
DASHBOARD_REFUSALS = (409, 413, 503)

# ``/dashboard/<uuid>`` is the only route whose HTML carries data. Matched here
# rather than "any path under /dashboard" so a typo serves an ordinary page
# instead of asking the backend about a project id that cannot exist.
DASHBOARD_PATH_RE = re.compile(
    r"^/dashboard/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/?$"
)

# A name the build made from what the file holds: a hash of 20 hex digits, alone
# (a font's, a picture's) or after the name of the part of the page it is
# (``canvas.<hash>.js``, webpack.config.js).
NAMED_BY_CONTENT_RE = re.compile(r"(?:^|\.)[0-9a-f]{20}\.\w")


def kept_by_the_browser(path: str) -> str:
    """The ``Cache-Control`` of the built file a request's *path* names.

    One named by its content is kept a year and not asked about again: a build
    that changes the file gives it another name, which the page then asks for.
    Any other, an icon's among them, is asked about each time, and sent again
    only when it has changed.
    """
    name = path.partition("?")[0].rpartition("/")[2]
    return "public, max-age=31536000, immutable" if NAMED_BY_CONTENT_RE.search(name) else "no-cache"


def sign_in_cookie(base_path: str) -> str:
    """The cookie a page under *base_path* keeps its visitor's sign-in in, as
    ``authApi.ts``'s ``tokenCookie`` names it: after the base path, so two
    instances on one host (``/app`` and ``/app-dev``) keep two sign-ins."""
    return "session_token" + base_path.replace("/", "_")


# What a sign-in's token can be made of (``users/security.new_session_token``):
# a value with any other character is no sign-in, and never reaches a header.
_SIGN_IN_RE = re.compile(r"^[A-Za-z0-9._~+/=-]+$")


def _cookie(header, name: str) -> str:
    """The sign-in the cookie *name* holds in a request's ``Cookie`` *header*,
    or "". Read by hand: a malformed cookie beside it must not hide it."""
    for part in (header or "").split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key.strip() == name:
            value = value.strip()
            return value if _SIGN_IN_RE.match(value) else ""
    return ""


def _refused_page(project_id: str, answer: urllib.error.HTTPError) -> dict:
    """What the page of a dashboard the backend refused carries instead of its
    data: the backend's reason, in its own words (it names the nodes or tiles
    to change), and the dataflow's name for the page's bar.

    Read as ``src/standalone/dashboardPayload.ts`` reads a payload: ``meta``,
    and ``refused`` in place of the spec and the rows.
    """
    try:
        body = json.loads(answer.read().decode("utf-8"))
    except Exception:
        body = None
    body = body if isinstance(body, dict) else {}
    reason = body.get("error")
    name = body.get("name")
    return {
        "meta": {"projectId": project_id, "name": name if isinstance(name, str) else None},
        "refused": {
            "status": answer.code,
            "message": reason if isinstance(reason, str) and reason
            else f"The server would not build this dashboard (HTTP {answer.code}).",
        },
    }


def _payload_backend(backend_url: str) -> str:
    """Where this server asks for a dashboard's data, given ``--backend-url``.

    An http(s) address is asked as a browser would ask it. A path, such as the
    hosted stacks' ``/api``, is on whichever host serves the page, where a
    proxy hands it to the backend with the prefix stripped; this server sits
    behind that proxy, so it asks the backend the launcher started, at the
    address the launcher hands its children (``backend_base_url``), as the
    sandbox does. No ``--backend-url``, no data.
    """
    if not backend_url:
        return ""
    if backend_url.startswith(("http://", "https://")):
        return backend_url.rstrip("/")
    return backend_base_url()


def _server_class(host: str):
    """The server that listens on *host*: ``ThreadingHTTPServer``, whose
    socket is IPv4, or for an IPv6 address such as ``::1`` the same server on
    an IPv6 socket, which the IPv4 one cannot bind."""
    if ":" not in host:
        return ThreadingHTTPServer
    return type("IPv6ThreadingHTTPServer", (ThreadingHTTPServer,), {"address_family": socket.AF_INET6})


def run_spa_static_server(
    directory: str, port: int, base_path: str = "", backend_url: str = "", host: str = "0.0.0.0",
) -> None:
    """Serve a built SPA with index.html fallback for deep links.

    ``python -m http.server`` returns 404 for routes like ``/auth/signup`` or
    ``/workflow/<id>`` because those files do not exist on disk. Our frontend
    is a client-side router, so non-asset GETs should fall back to
    ``index.html`` instead.

    The page is written for the instance serving it, so one build serves any:
    *base_path* (``--base-path``, such as ``/app``) becomes its ``<base>``,
    which the bundle loads its assets relative to and the router reads its
    basename from, and *backend_url* (``--backend-url``) goes into a
    ``<meta name="curio-backend-url">`` that ``backendUrl.ts`` reads. A request
    that still carries the prefix, because no proxy in front strips it, is
    served too.

    A dashboard's page is served with its data, which this server asks the
    backend for itself (``_payload_backend``), with the sign-in of the
    visitor who opens it (:func:`sign_in_cookie`): a hosted guest's dashboard
    of an example is their own copy of it, which the backend builds for that
    sign-in alone (``projects/visitor_copies.py``).

    It listens on *host*: the launcher's ``--frontend-host`` (``localhost``
    unless a container asks for ``0.0.0.0``, ``services.start_frontend``).
    """

    dist_dir = os.path.abspath(directory)
    index_file = os.path.join(dist_dir, "index.html")
    base_tag = f'<base href="{base_path}/">'
    backend_tag = f'<meta name="curio-backend-url" content="{html_escape(backend_url)}">' if backend_url else ""
    payload_backend = _payload_backend(backend_url)
    token_cookie = sign_in_cookie(base_path)

    def index_html(extra_head: str = "") -> bytes:
        with open(index_file, encoding="utf-8") as fh:
            html = fh.read()
        if base_path or backend_tag or extra_head:
            tags = base_tag + backend_tag + extra_head
            # Replacement FUNCTION, not a replacement string: `re.sub` expands
            # escapes in a string replacement, and an embedded payload is full
            # of `<`. As a string this raises "bad escape \u" from inside
            # the request handler, which the browser sees as the connection
            # dropping on a page that was working a moment ago.
            html, found = re.subn(r"<base\b[^>]*>", lambda m: tags, html, count=1)
            if not found:
                html, found = re.subn(r"<head\b[^>]*>", lambda m: m.group(0) + tags, html, count=1)
            if not found:
                html = tags + html
        return html.encode("utf-8")

    def dashboard_payload_tag(project_id: str, sign_in: str = "") -> str:
        """A dashboard's spec and rows, or why it has none, inlined so the page
        fetches nothing.

        The whole point of the page is that it stands on its own, so the
        fetching happens here, once, on the server, instead of a dozen times in
        the browser. This process has no database, so it asks the backend for
        the assembled payload, at ``payload_backend``, as the visitor signed in
        as *sign_in* (no one when it is empty), as the page's own requests ask.

        A dashboard the backend refuses to build (``DASHBOARD_REFUSALS``)
        carries the backend's reason in its place, and the page says why and
        fetches nothing: a page that fetched its rows itself would look
        standalone and not be. Any other failure, the backend down, failing or
        slower than ``DASHBOARD_EMBED_TIMEOUT``, returns "", which leaves an
        ordinary SPA page that fetches for itself.
        """
        if not payload_backend:
            return ""
        asked = urllib.request.Request(
            f"{payload_backend}/api/projects/{project_id}/dashboard",
            headers={"Authorization": f"Bearer {sign_in}"} if sign_in else {},
        )
        try:
            with urllib.request.urlopen(asked, timeout=DASHBOARD_EMBED_TIMEOUT) as resp:
                if resp.status != 200:
                    return ""
                payload = resp.read().decode("utf-8")
        except urllib.error.HTTPError as answer:
            if answer.code not in DASHBOARD_REFUSALS:
                return ""
            payload = json.dumps(_refused_page(project_id, answer))
        except Exception:
            return ""
        # `</script>` anywhere inside the JSON would close this tag early, and
        # the rest of the payload would be parsed as markup. JSON escapes of the
        # same characters mean the identical value to JSON.parse.
        safe = (
            payload.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace(" ", "\\u2028")
            .replace(" ", "\\u2029")
        )
        return f'<script id="curio-dashboard-payload" type="application/json">{safe}</script>'

    class SpaStaticHandler(RequestHeadDeadline, SimpleHTTPRequestHandler):
        # The 1.0 default closes the socket after every response, so one page
        # load opens hundreds of connections. Safe: every response here carries
        # a Content-Length. A kept connection that sends no request for
        # ``request_start_timeout`` seconds is closed (RequestHeadDeadline).
        protocol_version = "HTTP/1.1"
        # Whether this request is answered with a built file, not with the page.
        _sends_a_file = False

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=dist_dir, **kwargs)

        def _serves_index(self) -> bool:
            """Drop the base path from ``self.path``; True when the answer is index.html."""
            path, sep, query = self.path.partition("?")
            path = path.split("#", 1)[0]
            if base_path and (path == base_path or path.startswith(base_path + "/")):
                path = path[len(base_path):] or "/"
                self.path = path + sep + query
            if path in ("", "/", "/index.html"):
                return True
            # Fall back on what the client asked for, not on whether the path
            # looks like it has a file extension. ``splitext`` reads a dotted
            # dataset id - ``data.utk.acs-neighborhood-profile`` - as the
            # extension ``.acs-neighborhood-profile``, so an extension test
            # refuses exactly the deep links this fallback exists to serve. A
            # browser navigation sends ``Accept: text/html``; a missing bundle
            # fetched with ``Accept: */*`` still gets its 404.
            accepts_html = "text/html" in (self.headers.get("Accept") or "")
            return accepts_html and not os.path.exists(os.path.join(dist_dir, path.lstrip("/")))

        def _send_index(self, with_body: bool) -> None:
            # Only a real navigation gets the payload. A HEAD, or any other
            # probe, would pay the assembly cost for a body nobody reads.
            extra = ""
            sign_in = ""
            if with_body:
                path = self.path.partition("?")[0].split("#", 1)[0]
                match = DASHBOARD_PATH_RE.match(path)
                if match:
                    sign_in = _cookie(self.headers.get("Cookie"), token_cookie)
                    extra = dashboard_payload_tag(match.group(1), sign_in)
            body = index_html(extra)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # A page built for a sign-in can be that visitor's own: no cache on
            # the way keeps it for anyone else. The browser keeps no page that
            # holds a dashboard's data, so Back asks for it again: by then the
            # dataflow can have changed, and Open dataflow signs a visitor in.
            kept = "no-store" if extra else "no-cache"
            self.send_header("Cache-Control", f"private, {kept}" if sign_in else kept)
            self.end_headers()
            if with_body:
                self.wfile.write(body)

        def send_response(self, code, message=None):
            super().send_response(code, message)
            # A file, sent or unchanged since the browser's copy of it. An error
            # says nothing: a file that is missing now must not stay missing.
            if self._sends_a_file and code in (HTTPStatus.OK, HTTPStatus.NOT_MODIFIED):
                self.send_header("Cache-Control", kept_by_the_browser(self.path))

        def do_GET(self):
            self._sends_a_file = not self._serves_index()
            if not self._sends_a_file:
                return self._send_index(with_body=True)
            return super().do_GET()

        def do_HEAD(self):
            self._sends_a_file = not self._serves_index()
            if not self._sends_a_file:
                return self._send_index(with_body=False)
            return super().do_HEAD()

    with _server_class(host)((host, port), SpaStaticHandler) as httpd:
        httpd.serve_forever()

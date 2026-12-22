"""Which pages a Curio without accounts signs in with no password.

Its own page, at an address this Curio is opened at: one of this computer's, on
any port; one on the host ``--frontend-host`` or ``--backend-url`` names; or one
``--collab-origins`` lists. The browser says which page asks, in the request's
``Origin`` header. A program sends none, and is signed in.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from utk_curio.backend import config
from utk_curio.backend.app.users.services import AuthError
from utk_curio.common.backend_address import is_loopback

#: The hosts a server that listens on every address is started with. The
#: launcher's log then prints the page's address with one of them, and a browser
#: on the same computer opens it there.
_EVERY_ADDRESS = ("0.0.0.0", "::")


def _host(address: str) -> str | None:
    """The host of an http(s) *address*, in lower case and without brackets,
    or None for any other text."""
    try:
        url = urlsplit(address)
        return url.hostname if url.scheme in ("http", "https") else None
    except ValueError:
        return None


def _page_host() -> str:
    """The one host ``--frontend-host`` serves the page on, in lower case and
    without brackets, or "" where it opens at ``localhost``."""
    host = config.CURIO_FRONTEND_HOST.strip("[]").lower()
    return "" if is_loopback(host) or host in _EVERY_ADDRESS else host


def _is_own(origin: str, host: str) -> bool:
    if is_loopback(host) or host in _EVERY_ADDRESS:
        return True
    if host in (_page_host(), _host(config.BACKEND_URL)):
        return True
    return origin in [listed.strip() for listed in config.COLLAB_CORS_ORIGINS.split(",")]


def check(origin: str | None) -> None:
    """Refuse a page that is not Curio's own, in words that say what to do.

    *origin* is the request's ``Origin`` header: None from a program, and
    ``null`` from a page whose browser does not say where it is."""
    if origin is None:
        return
    host = _host(origin)
    if host is None:
        raise AuthError(
            "This page does not say which address it is at, so Curio did not sign it in. "
            "Open Curio at its own address, in a tab of its own.",
            403,
        )
    if not _is_own(origin, host):
        elsewhere = (f"You can open it at {config.CURIO_FRONTEND_HOST} instead." if _page_host()
                     else "On the computer it runs on, you can open it at localhost instead.")
        raise AuthError(
            f"Curio was not started for a page at {origin}. To open it there, start it again with "
            f"--collab-origins {origin}, and list every other address you open it at too, with "
            f"commas between them. {elsewhere}",
            403,
        )

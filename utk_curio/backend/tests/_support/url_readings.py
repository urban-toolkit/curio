"""Where an HTTP client sends a URL, and URLs that Python's ``urlsplit``
reads as on a host the client does not send them to.

Curio reads a URL's host one way, the way every HTTP client it sends through
reads it (``common/egress_policy.py``), before it picks a key for the URL or
lets it through a check of its host. Tests hold each such reading to
:func:`dialed`, where requests sends the URL, on the URLs :func:`misread_as`
makes, and on the URLs the recorded corpus holds (:func:`recorded_urls`).
"""

from __future__ import annotations

import json
from pathlib import Path

#: Where requests sends the first :func:`misread_as` URLs instead.
ELSEWHERE = "elsewhere.example"

#: The Discovery Catalog's recorded corpus.
FIXTURES = Path(__file__).resolve().parents[1] / "test_discovery" / "fixtures"


def dialed(url: str) -> tuple[str, str, int] | None:
    """The scheme, host and port requests sends a GET of *url* to, as urllib3
    reads the URL requests prepares; None when it sends nothing."""
    import requests
    from urllib3.util import parse_url

    try:
        prepared = requests.Request("GET", url).prepare().url
    except (requests.exceptions.RequestException, ValueError):
        return None
    sent = parse_url(prepared)
    scheme = sent.scheme or ""
    return scheme, sent.host or "", sent.port or {"https": 443, "http": 80}.get(scheme)


def misread_as(host: str, path: str = "/x") -> list[str]:
    """URLs that ``urlsplit`` reads as on *host* (over https, on its port),
    each of which requests sends to another host."""
    return [
        f"https://{ELSEWHERE}\\@{host}{path}",
        f"https://{ELSEWHERE}\\@{host}:443{path}",
        f"https://{host[:2]}\t{host[2:]}{path}",
    ]


def recorded_urls() -> list[str]:
    """Every URL the recorded corpus answers, a Range entry's without its range."""
    index = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
    return sorted({key.split(" bytes=")[0] for key in index})

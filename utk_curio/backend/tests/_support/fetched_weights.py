"""A Hugging Face and a file host that the tests of the weights a model package's ``fetch`` names control.

Curio downloads those weights the first time a node runs the model
(``packages/infrastructure/fetched_weights.py``), through the transport seams a
pip install's left-out files use (``left_out_files.request_fn`` and
``resolver``). No test may open a socket (``tests/netguard.py``), so
``FakeHuggingFace`` stands in for both. As Hugging Face does, it answers
``GET https://huggingface.co/<repo>/resolve/<revision>/<path>`` with the file's
bytes, sends a big file through a redirect to another host, answers a
``Range`` with the rest of a file, and refuses a gated or gone repository
with a status and an ``x-error-code``. It keeps every request, with the
headers and the timeout it was sent with.

``FakeFileHost`` stands in for the hosts a ``fetch`` that names a URL for each
file downloads from (``url_fetch``): as figshare does, it answers the URL with
a redirect to a URL signed for a few seconds on another host, which sends the
file.

The module under test is imported inside the functions that need it.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from urllib.parse import quote, unquote

from utk_curio.backend.tests._support.left_out_files import answer_with

HUGGING_FACE = "https://huggingface.co"
#: Where a big file is served from after the redirect, as Hugging Face's CDN.
CDN = "https://cdn.example-hf.co/xet-bridge"
#: An address both hosts resolve to: public, so the egress policy lets it through.
ADDRESS = "18.244.28.8"
#: The host each URL of :func:`url_fetch` names.
DOWNLOADS = "https://downloads.example.org"
#: Where :data:`DOWNLOADS` sends each file, as figshare sends one to a bucket.
STORAGE = "https://storage.example.net"


def file_url(name: str) -> str:
    """The URL :func:`url_fetch` names for the file *name*."""
    return f"{DOWNLOADS}/files/{name}"


def signed_url(name: str) -> str:
    """Where :data:`DOWNLOADS` sends the file *name*: a URL signed for a few seconds."""
    return f"{STORAGE}/signed/{name}?expires=10"


def url_fetch(files: dict) -> dict:
    """The ``fetch`` block that names a URL for each of *files* (``{name: bytes}``),
    with its size and its sha256, in their order."""
    return {"files": [
        {"path": name, "url": file_url(name), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in files.items()
    ]}


def resolve_url(repository: str, revision: str, path: str) -> str:
    return f"{HUGGING_FACE}/{repository}/resolve/{revision}/{quote(path)}"


class FakeHuggingFace:
    """Serves *files* (``{path: bytes}``) of *repository* at *revision*.

    *redirect* names the paths served from :data:`CDN` after a 302. *status*,
    with *error_code*, refuses every file of the repository. *fail*, an
    exception, is raised instead of answering; *cut* sends the first half of
    a body, then raises it, as a dropped connection does, for the paths
    *cut_only* names, or every path. A ``Range: bytes=<n>-`` gets the rest of
    the file, 206, or 416 past its end, as Hugging Face's CDN answers one;
    with *ranges* False the fake sends the whole file instead. *chunk_size*
    sends a body in chunks of that many bytes. *before*, when given, is called
    with each URL before it is answered."""

    def __init__(self, repository: str, revision: str, files: dict, *, redirect=(), status=None,
                 error_code=None, fail=None, cut=None, cut_only=None, before=None, ranges=True,
                 chunk_size=None):
        self.prefix = f"{HUGGING_FACE}/{repository}/resolve/{revision}/"
        self.files = dict(files)
        self.redirect = set(redirect)
        self.status = status
        self.error_code = error_code
        self.fail = fail
        self.cut = cut
        self.cut_only = None if cut_only is None else set(cut_only)
        self.before = before
        self.ranges = ranges
        self.chunk_size = chunk_size
        self.requests: list[SimpleNamespace] = []
        self.hosts: list[str] = []

    @property
    def urls(self) -> list[str]:
        return [request.url for request in self.requests]

    def resolver(self, host: str) -> list[str]:
        self.hosts.append(host)
        return [ADDRESS]

    def _body(self, path: str, headers=None):
        cut = self.cut if self.cut_only is None or path in self.cut_only else None
        return answer_with(self.files[path], headers, ranges=self.ranges, cut=cut, chunk_size=self.chunk_size)

    def request(self, method, url, *, trusted_host=None, headers=None, timeout_s=None):
        self.requests.append(SimpleNamespace(method=method, url=url, headers=dict(headers or {}), timeout_s=timeout_s))
        if self.before is not None:
            self.before(url)
        if self.fail is not None:
            raise self.fail
        if method == "GET" and url.startswith(f"{CDN}/"):
            return self._body(unquote(url[len(CDN) + 1:]), headers)
        if method != "GET" or not url.startswith(self.prefix):
            return 404, {"x-error-code": "RepoNotFound"}, None, iter([b'{"error":"Repository not found"}'])
        path = unquote(url[len(self.prefix):])
        if self.status is not None:
            answer = {"x-error-code": self.error_code} if self.error_code else {}
            return self.status, answer, None, iter([b'{"error":"refused"}'])
        if path not in self.files:
            return 404, {"x-error-code": "EntryNotFound"}, None, iter([b'{"error":"Entry not found"}'])
        if path in self.redirect:
            location = f"{CDN}/{quote(path)}"
            return 302, {"Location": location}, location, iter([])
        return self._body(path, headers)

    def serve(self, monkeypatch) -> "FakeHuggingFace":
        """Make this the Hugging Face the code under test downloads from."""
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        monkeypatch.setattr(left_out_files, "request_fn", self.request)
        monkeypatch.setattr(left_out_files, "resolver", self.resolver)
        return self


class FakeFileHost:
    """Serves *files* (``{name: bytes}``) at the URLs :func:`url_fetch` names.

    ``GET`` of :func:`file_url` answers with a redirect, and each redirect
    after it, *redirects* in all, through ``DOWNLOADS/hop/<n>/<name>``, ends
    at :func:`signed_url`, which sends the file as :func:`answer_with` sends
    one; with *redirects* 0, :data:`DOWNLOADS` sends it itself. *addresses*
    (``{host: [address]}``) is what a host resolves to, :data:`ADDRESS` for
    any other. *status* refuses every file at :data:`DOWNLOADS`; *fail*, an
    exception, is raised instead of answering. *cut* sends the first half of
    a body, then raises it, for the files *cut_only* names, or every file;
    *ranges* and *chunk_size* are :func:`answer_with`'s. With *no_length* a
    file is sent with no ``Content-Length``, as a chunked answer is.

    Keeps every request with the headers and the timeout it was sent with,
    each host looked up, and the URL of each body a byte of which was read
    (``read``)."""

    def __init__(self, files: dict, *, redirects=1, addresses=None, status=None, fail=None, cut=None,
                 cut_only=None, ranges=True, chunk_size=None, no_length=False):
        self.files = dict(files)
        self.redirects = redirects
        self.addresses = dict(addresses or {})
        self.status = status
        self.fail = fail
        self.cut = cut
        self.cut_only = None if cut_only is None else set(cut_only)
        self.ranges = ranges
        self.chunk_size = chunk_size
        self.no_length = no_length
        self.requests: list[SimpleNamespace] = []
        self.hosts: list[str] = []
        self.read: list[str] = []

    @property
    def urls(self) -> list[str]:
        return [request.url for request in self.requests]

    def resolver(self, host: str) -> list[str]:
        self.hosts.append(host)
        return list(self.addresses.get(host, [ADDRESS]))

    def _redirect(self, name: str, number: int):
        """The *number*-th redirect of the way to the file *name*."""
        location = f"{DOWNLOADS}/hop/{number}/{name}" if number < self.redirects else signed_url(name)
        return 302, {"Location": location}, location, iter([])

    def _body(self, url: str, name: str, headers):
        cut = self.cut if self.cut_only is None or name in self.cut_only else None
        status, answer, location, chunks = answer_with(
            self.files[name], headers, ranges=self.ranges, cut=cut, chunk_size=self.chunk_size,
        )
        if self.no_length:
            answer.pop("Content-Length", None)

        def sent():
            for index, chunk in enumerate(chunks):
                if index == 0:
                    self.read.append(url)
                yield chunk

        return status, answer, location, sent()

    def request(self, method, url, *, trusted_host=None, headers=None, timeout_s=None):
        self.requests.append(SimpleNamespace(method=method, url=url, headers=dict(headers or {}), timeout_s=timeout_s))
        if self.fail is not None:
            raise self.fail
        first, hop, signed = f"{DOWNLOADS}/files/", f"{DOWNLOADS}/hop/", f"{STORAGE}/signed/"
        if method == "GET" and url.startswith(first) and url[len(first):] in self.files:
            name = url[len(first):]
            if self.status is not None:
                return self.status, {"Content-Length": "7"}, None, iter([b"refused"])
            return self._redirect(name, 1) if self.redirects else self._body(url, name, headers)
        if method == "GET" and url.startswith(hop):
            number, _, name = url[len(hop):].partition("/")
            if number.isdigit() and name in self.files:
                return self._redirect(name, int(number) + 1)
        if method == "GET" and url.startswith(signed):
            name = url[len(signed):].partition("?")[0]
            if name in self.files:
                return self._body(url, name, headers)
        return 404, {"Content-Length": "9"}, None, iter([b"not found"])

    def serve(self, monkeypatch) -> "FakeFileHost":
        """Make this the host the code under test downloads from."""
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        monkeypatch.setattr(left_out_files, "request_fn", self.request)
        monkeypatch.setattr(left_out_files, "resolver", self.resolver)
        return self

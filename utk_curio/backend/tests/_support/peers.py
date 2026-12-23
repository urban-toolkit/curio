"""What the egress peer check reads of a response
(``egress_policy._peer_address``), for a stand-in transport that opens no
socket: the socket its connection holds, and the address that socket is
connected to; and the body egress reads (``egress._read``)."""

from __future__ import annotations

import http.client
import io
import types

import urllib3

#: A public address, which the address policy lets through.
PUBLIC = "93.184.216.34"


def connected_to(address: str = PUBLIC, body: bytes = b""):
    """A response's ``raw`` whose connection reached *address*, and whose
    ``read`` gives *body*, as urllib3's does."""
    sock = types.SimpleNamespace(getpeername=lambda: (address, 443))
    stream = io.BytesIO(body)
    return types.SimpleNamespace(
        _connection=types.SimpleNamespace(sock=sock),
        read=lambda amount=None, decode_content=None: stream.read(amount),
    )


def as_urllib3_reads(answer: bytes, address: str = PUBLIC):
    """The response, as egress takes one of requests, of *answer*: every byte
    an HTTP server sent before its connection ended, status line, headers and
    body, read by http.client and urllib3 themselves. So what they do with an
    answer cut short is what a real one meets. Its connection reached
    *address*."""
    sock = types.SimpleNamespace(makefile=lambda _mode: io.BytesIO(answer), getpeername=lambda: (address, 443))
    plain = http.client.HTTPResponse(sock, method="GET")
    plain.begin()
    headers = dict(plain.headers)
    raw = urllib3.HTTPResponse(
        body=plain, headers=headers, status=plain.status, preload_content=False, decode_content=False,
        original_response=plain, request_method="GET",
    )
    raw._connection = types.SimpleNamespace(sock=sock, close=lambda: None)
    return types.SimpleNamespace(status_code=plain.status, headers=headers, raw=raw, close=raw.close)

"""What the egress peer check reads of a response
(``egress_policy._peer_address``), for a stand-in transport that opens no
socket: the socket its connection holds, and the address that socket is
connected to; and the body egress reads (``egress._read``)."""

from __future__ import annotations

import io
import types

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

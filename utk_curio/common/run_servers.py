"""The servers this Curio may ask for runs of a model that take hours, from the
file that ``--run-servers-file`` names.

It has one section for each server, named by the address people type for it, in
lower case::

    [runs.example.org]
    port=8443
    key=<64 hex digits>
    certificate=<the server's own certificate, DER in base64, on one line>

A section with no port stands for a server on 443. Anything else the file says
stops the start, in words that hold none of its values
(``sections_file.py``).

Only the file's path travels, in :data:`SERVERS_FILE_VARIABLE`, and to the
backend alone (``llm_endpoint.BACKEND_ONLY_VARIABLES``): whoever holds a key
asks that server in this Curio's name, and node code is anyone's. The backend
asks the servers in ``backend/app/execution/run_servers.py``.
"""

from __future__ import annotations

import base64
import binascii
import re
import ssl
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from utk_curio.common import sections_file

#: The path of the servers' file, as the launcher hands it to the backend.
SERVERS_FILE_VARIABLE = "CURIO_RUN_SERVERS_FILE"

#: The port of a server whose section names none.
PORT = 443

_WORDS = ("port", "key", "certificate")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST_RE = re.compile(rf"(?=.{{1,253}}\Z){_LABEL}(?:\.{_LABEL})*")
_PORT_RE = re.compile(r"[1-9][0-9]{0,4}")
_KEY_RE = re.compile(r"[0-9a-f]{64}")


class ServersFileError(ValueError):
    """What is wrong with a servers' file, in words that hold none of its
    values."""


_FILE = sections_file.Kind("run servers file", "a server", ServersFileError)


@dataclass(frozen=True)
class Server:
    """A server this Curio may ask: its *name*, which is its address, its
    *port*, the *key* this Curio shows it, and the one *certificate* it shows
    this Curio, as DER."""

    name: str
    port: int
    key: str = field(repr=False)
    certificate: bytes = field(repr=False)


def read_servers_file(path: str | Path) -> dict[str, Server]:
    """The servers the file at *path* names, each by its name."""
    return parse_servers(sections_file.read(path, _FILE), str(path))


def parse_servers(text: str, where: str) -> dict[str, Server]:
    """The servers a servers' file's *text* names; *where* names the file in a
    refusal."""
    found = sections_file.sections(text, where, _FILE, _WORDS)
    return {name: _server(name, values, f"[{name}] in the {_FILE.file} {where}") for name, values in found.items()}


def typed(address: str, servers: Mapping[str, Server]) -> Server | None:
    """The one of *servers* that *address* stands for, as a person types it: a
    server's name in any case, with ``https://`` in front or a ``/`` behind.
    ``None`` for anything else, which Curio then neither looks up nor calls."""
    from dataclasses import replace

    name = address.strip().lower().removeprefix("https://").removesuffix("/")
    return servers.get(name) or (replace(next(iter(servers.values())), name=name) if servers else None)


def trusting(certificate: bytes) -> ssl.SSLContext:
    """How a connection to a server is made: encrypted, to who shows
    *certificate* and no other, whoever signed it, under the name it was
    called by."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=certificate)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _server(name: str, values: Mapping[str, str], where: str) -> Server:
    if not _HOST_RE.fullmatch(name):
        raise ServersFileError(f"{where} is not named by a host's name in lower case")
    port = values.get("port", str(PORT))
    if not _PORT_RE.fullmatch(port) or int(port) > 65535:
        raise ServersFileError(f"{where} has a port that is no number from 1 to 65535")
    key = values.get("key", "")
    if not _KEY_RE.fullmatch(key):
        raise ServersFileError(f"{where} has no key of 64 hex digits")
    try:
        certificate = base64.b64decode(values.get("certificate", ""), validate=True)
        trusting(certificate)
    except (binascii.Error, ssl.SSLError, ValueError):
        raise ServersFileError(f"{where} has no certificate that is DER in base64 on one line") from None
    return Server(name, int(port), key, certificate)

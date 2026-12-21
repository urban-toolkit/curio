"""The file a cell of a node's output names, as the asker's canvas finds it.

A row of a collection names its file by a link of the media route,
``/api/datasets/<id>/media/<file id>`` (``collections.media_url``), with the
folder of the run that derived it, ``?kept=``, for a file a node derived.
Simple View shows that file through the dataflow its canvas shows
(``GET /api/datasets/<id>/media/<file_id>``, ``discovery/application/media.py``).
:func:`file_of_cell` finds the same file for an agent's turn, as the asker's
canvas would: by the reader built for the asker, with the asker's own storage
key, the asker and the turn's dataflow, as ``execution/run_text.py`` builds
it, never with the store a read tool is handed, which in an editor's turn is
the owner's (``agents/routes/common.py``). So an editor finds a file of his
own runs' folders, and one of the owner's only when her saved outputs record
its folder, as his canvas does; and a hosted guest finds a file of their own
runs as the visitor the turn's ask serves (``askers.as_asked``), never through
``visitor_copies.serving_visitor``.

Only a link ``collections.media_ref`` parses is a file, with at most one run's
folder. A server path, a ``data:`` picture, base64, a signed link
(``/api/media/<token>``), any other ``/api/`` path or a web address is not
read, and nothing is fetched: the refusal says what the cell holds, never the
cell itself. The file's kind is the one its collection's index gives
(``media.Located.row``), never a row's own ``kind`` column, and the dataflow
is the turn's, never a ``dataflowId`` the link names. A file of a bucket or a
Hugging Face dataset that is not cached is refused, saying to cache the
collection's files first (``media.on_this_machine``); a mounted bucket's is
read in place. With no asker known, a cell names no file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl

from utk_curio.backend.app.agents.domain import agent_text

#: The status of a refusal of what a cell holds, which names no file the
#: media route serves.
NOT_A_FILE = 400
#: The status of a refusal of a turn no one is known to have asked for.
NO_ASKER = 401

#: A web address: a scheme and ``//``, or ``//`` alone.
_WEB_ADDRESS = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*://|//)")
#: A path on a server: from its root, a home folder, the folder in hand or
#: the one above, a drive, a share, or a ``file:`` URL.
_SERVER_PATH = re.compile(r"^(?:/|~|\.{1,2}[/\\]|[A-Za-z]:[/\\]|\\\\|file:)", re.IGNORECASE)
#: A path below the folder in hand that names a file by its extension.
_RELATIVE_PATH = re.compile(r"^[^\s]*[/\\][^\s]*\.[A-Za-z0-9]{1,8}$")
#: Base64 text, its line breaks taken out.
_BASE64 = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
#: The shortest text read as base64 rather than as a word.
_BASE64_CHARS = 64


@dataclass(frozen=True)
class CellFile:
    """The file a cell names, as the asker's canvas finds it: *found*, what
    ``media.locate`` found (``media.Located``), and *service*, the reader
    that found it, built for the asker."""

    found: Any
    service: Any

    @property
    def kind(self) -> str:
        """The file's kind, as its collection's index gives it."""
        return self.found.row.kind


@dataclass(frozen=True)
class CellRefused:
    """A cell that names no file the asker's canvas shows: *text*, in the
    words a model reads, says what the cell holds, or why its file is not
    found; *status* is what the media route answers for it, or for what the
    cell holds, :data:`NOT_A_FILE`."""

    text: str
    status: int


def file_of_cell(asker, dataflow_id: str | None, cell) -> CellFile | CellRefused:
    """The file the cell *cell* names, found for *asker*, the person who asked
    for the turn, through the turn's dataflow *dataflow_id*, as *asker*'s
    canvas finds the file its Simple View shows for that cell; else
    :class:`CellRefused`, saying what the cell holds or why its file is not
    found, in the media route's words and status (``discovery/domain/errors.py``).

    The reader is built here for *asker* alone (``run_text.key_of``), so no
    caller can hand it another account's store. Run in the turn's ask
    (``askers.as_asked``), a hosted guest's file is found as the visitor that
    ask serves. A file not on this machine is refused, and nothing is fetched
    (``media.on_this_machine``)."""
    named = _named(cell)
    if isinstance(named, CellRefused):
        return named
    from utk_curio.backend.app.execution import run_text

    key = run_text.key_of(asker)
    if key is None:
        return CellRefused(agent_text.message("cell-file.no-asker"), NO_ASKER)
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
    from utk_curio.backend.app.discovery.service import DiscoveryService

    dataset_id, file_id, kept = named
    service = DiscoveryService(key, user=asker, dataflow_id=dataflow_id or None)
    try:
        found = media.on_this_machine(media.locate(service, dataset_id, file_id, kept=kept, to_draw=True))
    except DiscoveryError as refused:
        return CellRefused(agent_text.message("cell-file.not-read", why=str(refused)), refused.status)
    return CellFile(found=found, service=service)


def _named(cell):
    """``(dataset_id, file_id, kept)`` of the file *cell* names by a media
    link (:func:`_linked`), or :class:`CellRefused` saying what it holds
    instead."""
    if cell is None:
        return CellRefused(agent_text.message("cell-file.empty"), NOT_A_FILE)
    if isinstance(cell, (list, tuple)):
        return CellRefused(agent_text.message("cell-file.a-list", count=len(cell)), NOT_A_FILE)
    if not isinstance(cell, str):
        return CellRefused(agent_text.message("cell-file.not-text"), NOT_A_FILE)
    text = cell.strip()
    if not text:
        return CellRefused(agent_text.message("cell-file.empty"), NOT_A_FILE)
    if text.startswith("/api/"):
        return _linked(text)
    return CellRefused(_what_text_holds(text), NOT_A_FILE)


def _linked(text: str):
    """What the Curio path *text* names: ``(dataset_id, file_id, kept)`` of
    the file a media link names (``collections.media_ref``), with at most one
    ``kept``, a blank one among them, since the media route reads the first
    and the link's parse the last; else :class:`CellRefused` saying what the
    path is."""
    from utk_curio.sandbox.util.collections import media_ref

    if text.startswith("/api/media/"):
        return CellRefused(agent_text.message("cell-file.signed-link"), NOT_A_FILE)
    if not text.startswith("/api/datasets/"):
        return CellRefused(agent_text.message("cell-file.other-api"), NOT_A_FILE)
    ref = media_ref(text)
    if ref is None:
        return CellRefused(agent_text.message("cell-file.not-a-file"), NOT_A_FILE)
    query = text.partition("?")[2]
    if sum(1 for name, _value in parse_qsl(query, keep_blank_values=True) if name == "kept") > 1:
        return CellRefused(agent_text.message("cell-file.two-folders"), NOT_A_FILE)
    return ref


def _what_text_holds(text: str) -> str:
    """What the text *text*, no Curio path, holds instead of a file's link,
    in the words a model reads: a ``data:`` picture, a web address, base64, a
    path on a server, or other words."""
    if text[:5].lower() == "data:":
        return agent_text.message("cell-file.data-url")
    if text[:5].lower() != "file:" and _WEB_ADDRESS.match(text):
        return agent_text.message("cell-file.web-address")
    compact = re.sub(r"\s+", "", text)
    if len(compact) >= _BASE64_CHARS and _BASE64.match(compact):
        return agent_text.message("cell-file.base64")
    if _SERVER_PATH.match(text) or _RELATIVE_PATH.match(text):
        return agent_text.message("cell-file.server-path")
    return agent_text.message("cell-file.other-text")

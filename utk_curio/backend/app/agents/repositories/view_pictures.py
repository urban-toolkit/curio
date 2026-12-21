"""The pictures an agent's turn saw, kept for the person who asked: of charts and maps (``view.picture``), and of the images a node made (``node.output.picture``).

Each is the PNG a tab of the asker's drew of a view, or the JPEG the server
drew of a file a node's output names, kept beside the dataflow's chats:

    .curio/users/<key>/projects/<pid>/agent-pictures/<pictureId>.png (or .jpg)
    .curio/users/<key>/projects/<pid>/agent-pictures/<pictureId>.json

the record saying who asked (their account, and on the guest account their
sign-in), the attachment and chat it was asked in, the node and view it
shows, its size, its media type (a PNG when the record names none) and when
it was kept. Only the asker reads it (:func:`read`): a turn's events, a
chat's file and an ask as a tab reads it carry its id, never its bytes. Its
bytes are kept as they were sent: nothing here decodes one.

A picture goes with its chat, as the chat is cleared (:func:`forget_chat`),
with its attachment (:func:`forget_attachments`), with its dataflow, whose
folder holds it (a hosted guest's copy's at the next start), and after
``pictures.KEPT_DAYS`` days (:func:`read` refuses it from then on, and
:func:`sweep` removes it).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Iterable, Optional

from utk_curio.backend.app.agents.domain import pictures
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.common.user_storage import users_base
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)

#: A picture's id: service-minted ``uuid4().hex``, a single safe path segment.
PICTURE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
#: The folder of a dataflow's pictures, beside its chats.
FOLDER = "agent-pictures"
#: How long a picture is kept, in seconds.
KEPT_S = pictures.KEPT_DAYS * 24 * 3600
#: The extension of a picture's file, by its media type: the PNG a tab drew,
#: the JPEG the server drew.
EXTENSIONS = {pictures.MEDIA_TYPE: ".png", pictures.JPEG_TYPE: ".jpg"}


class NotKept(LookupError):
    """No such picture is kept: never kept, removed, or past its days."""


class NotYours(PermissionError):
    """The picture is kept for someone else: only its asker reads it."""


def pictures_dir(user_key: str, project_id: str) -> Path:
    return projects_storage.project_dir(user_key, project_id) / FOLDER


def _paths(user_key: str, project_id: str, picture_id: str,
           media_type: str = pictures.MEDIA_TYPE) -> tuple[Path, Path]:
    if not (isinstance(picture_id, str) and PICTURE_ID_RE.fullmatch(picture_id)) or media_type not in EXTENSIONS:
        raise NotKept(picture_id)
    folder = pictures_dir(user_key, project_id)
    return folder / f"{picture_id}{EXTENSIONS[media_type]}", folder / f"{picture_id}.json"


def _media_type(record: Optional[dict]) -> str:
    """The media type a picture's record names: a PNG when it names none, as
    a record kept before the server drew pictures does."""
    return str((record or {}).get("mediaType") or pictures.MEDIA_TYPE)


def _write(path: Path, data: bytes) -> None:
    """Write *data* to *path* whole, through a temporary file of this write's
    own, so a reader finds the file whole or not at all."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def keep(user_key: str, project_id: str, data: bytes, *, width: int, height: int, asked_by: dict,
         sign_in: Optional[str], attachment_id: str, session_id: Optional[str], node_id: str,
         view: Optional[str], now: Optional[float] = None, media_type: str = pictures.MEDIA_TYPE) -> str:
    """Keep the picture *data*, *width* by *height* pixels, a PNG a tab of
    the asker's drew of the view *view* of node *node_id*, or of
    *media_type* another the server drew (a JPEG of a file a node's output
    names, :data:`EXTENSIONS`), for the asker alone (*asked_by*, ``{account,
    name}``, and *sign_in* on the guest account), in the chat of
    *attachment_id*; returns its id. The picture is written first, so a
    record always names a whole file."""
    picture_id = uuid.uuid4().hex
    picture, record = _paths(user_key, project_id, picture_id, media_type)
    picture.parent.mkdir(parents=True, exist_ok=True)
    _write(picture, bytes(data))
    _write(record, json.dumps({
        "pictureId": picture_id,
        "askedBy": {"account": (asked_by or {}).get("account"), "name": (asked_by or {}).get("name")},
        "signIn": sign_in,
        "attachmentId": attachment_id,
        "sessionId": session_id,
        "nodeId": node_id,
        "view": view,
        "width": int(width),
        "height": int(height),
        **({"mediaType": media_type} if media_type != pictures.MEDIA_TYPE else {}),
        "keptAt": time.time() if now is None else now,
    }).encode("utf-8"))
    return picture_id


def _record(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _expired(record: dict, now: float) -> bool:
    kept_at = record.get("keptAt")
    return not isinstance(kept_at, (int, float)) or now - kept_at >= KEPT_S


def _remove(picture, record: Path) -> None:
    """Remove a picture, its record first, so no record names a file gone:
    *picture* is its file, or each file it may be when its record cannot
    be read."""
    for path in (record, *(picture if isinstance(picture, (list, tuple)) else [picture])):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove picture file %s", path, exc_info=True)


def read(user_key: str, project_id: str, picture_id: str, *, attachment_id: str, account: Optional[str],
         sign_in: Optional[str], now: Optional[float] = None) -> bytes:
    """The bytes of the picture *picture_id* of the chat of *attachment_id*,
    for its asker alone (:func:`read_kept`)."""
    return read_kept(user_key, project_id, picture_id, attachment_id=attachment_id, account=account,
                     sign_in=sign_in, now=now)[0]


def read_kept(user_key: str, project_id: str, picture_id: str, *, attachment_id: str, account: Optional[str],
              sign_in: Optional[str], now: Optional[float] = None) -> tuple[bytes, str]:
    """The bytes and the media type of the picture *picture_id* of the chat
    of *attachment_id*, for its asker alone: *account*, and on the guest
    account *sign_in*, as the record names them. :class:`NotKept` for a
    picture never kept, removed, of another chat or past its days (removed
    now), :class:`NotYours` for anyone but its asker."""
    _picture, path = _paths(user_key, project_id, picture_id)
    record = _record(path)
    if record is None or record.get("attachmentId") != attachment_id:
        raise NotKept(picture_id)
    media_type = _media_type(record)
    picture, path = _paths(user_key, project_id, picture_id, media_type)
    if _expired(record, time.time() if now is None else now):
        _remove(picture, path)
        raise NotKept(picture_id)
    asker = (record.get("askedBy") or {}).get("account")
    if asker is None or str(asker) != str(account) or record.get("signIn") != sign_in:
        raise NotYours(picture_id)
    try:
        return picture.read_bytes(), media_type
    except OSError:
        raise NotKept(picture_id) from None


def _records(folder: Path) -> Iterable[tuple[object, Path, Optional[dict]]]:
    """Each picture of *folder*: its file (each file it may be, when its
    record cannot be read), its record's path and its record."""
    try:
        paths = sorted(folder.glob("*.json"))
    except OSError:
        return []
    found = []
    for path in paths:
        if not PICTURE_ID_RE.fullmatch(path.stem):
            continue
        record = _record(path)
        extension = EXTENSIONS.get(_media_type(record))
        picture = path.with_suffix(extension) if record is not None and extension else [
            path.with_suffix(suffix) for suffix in EXTENSIONS.values()]
        found.append((picture, path, record))
    return found


def forget_chat(user_key: str, project_id: str, attachment_id: str) -> None:
    """Remove the pictures of the chat of *attachment_id*, as the chat is
    cleared (``sessions.when_cleared``)."""
    forget_attachments(user_key, project_id, [attachment_id])


def forget_attachments(user_key: str, project_id: str, attachment_ids) -> None:
    """Remove the pictures of the chats of *attachment_ids*, attachments that
    left the dataflow (``sessions.when_removed``)."""
    gone = set(attachment_ids or ())
    folder = pictures_dir(user_key, project_id)
    for png, path, record in _records(folder):
        if record is not None and record.get("attachmentId") in gone:
            _remove(png, path)


def sweep(now: Optional[float] = None) -> int:
    """Remove every picture past its days, in every dataflow's folder, and
    each picture's file no record names once it is as old (a keep cut
    short); returns how many went."""
    now = time.time() if now is None else now
    removed = 0
    base = users_base()
    try:
        folders = sorted(base.glob(f"*/projects/*/{FOLDER}"))
    except OSError:
        return 0
    for folder in folders:
        for picture, path, record in _records(folder):
            if record is None or _expired(record, now):
                _remove(picture, path)
                removed += 1
        try:
            loose = [picture for suffix in EXTENSIONS.values() for picture in folder.glob(f"*{suffix}")
                     if not picture.with_suffix(".json").exists() and now - picture.stat().st_mtime >= KEPT_S]
        except OSError:
            loose = []
        for picture in loose:
            _remove(picture, picture.with_suffix(".json"))
            removed += 1
    return removed


sessions.when_cleared(forget_chat)
sessions.when_removed(forget_attachments)

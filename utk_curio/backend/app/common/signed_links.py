"""Links that are read with no sign-in, since what reads them sends none: a
``<video>`` and an ``<audio>`` (``discovery/application/media.py``) and a map
that draws tiles (``projects/map_tiles.py``).

A link's token is signed with a key only this deployment holds
(:func:`link_secret`), each kind of link under a salt of its own
(:func:`serializer`), so a token of one kind is none of another's.

Whoever holds a link reads what it names while it lasts, so no log keeps one.
:func:`without_tokens` takes every link's token out of a text: every log
record goes through it as it is made (``sink_keys.install_log_scrub``), the
request log's among them, and so does everything the monitor's error log
keeps (``monitor/errors.record``). The nginx in front of several backend
processes writes no error of a request whose URL holds a token
(``cli/backend_group.SIGNED_LINK_ROUTES``, which a new kind of link joins).
"""

from __future__ import annotations

import os
import re
import tempfile
from typing import TYPE_CHECKING

from utk_curio.common.redaction import REDACTED_TEMPLATE

if TYPE_CHECKING:
    from itsdangerous import URLSafeTimedSerializer

LINK_KEY_BYTES = 32

#: What a text holds where a link's token was.
TOKEN_MARK = REDACTED_TEMPLATE.format(name="link")

#: A map tile's link holds its token in the query, so all of the query goes:
#: up to a white space, a quote or an angle bracket, which end an address in
#: a log line, a traceback, a JSON text and a page.
_TILE_QUERY = re.compile(r"""(map-tiles/[^\s?"'<>]{1,200}\?)[^\s"'<>]+""")
#: A media link holds its token as the last part of the path.
_MEDIA_PATH = re.compile(r"""(api/media/)[^\s?#/"'<>]+""")
#: A token wherever it stands, by its form: a payload, which is JSON
#: (``eyJ``) or its zlib form (``.eJ``) in URL-safe base64, a time and a
#: signature. It starts where a run of its letters does, but for the digits
#: of an escape before it (``%3D``), so a long run is read once, and a dotted
#: name of code, which has no such payload, is none.
_TOKEN = re.compile(r"(?<![\w-])([0-9A-Fa-f]{2,8})?(?:eyJ|eJ)[\w-]*\.[\w-]{6}\.[\w-]{27,}", re.ASCII)


def without_tokens(text: str) -> str:
    """*text* with every link's token in it replaced by :data:`TOKEN_MARK`:
    a map tile's, in its address's query, a media link's, in its path, one
    the text cuts short among them, and a whole one wherever it stands."""
    if "map-tiles/" in text:
        text = _TILE_QUERY.sub(rf"\g<1>{TOKEN_MARK}", text)
    if "api/media/" in text:
        text = _MEDIA_PATH.sub(rf"\g<1>{TOKEN_MARK}", text)
    if "eJ" in text or "eyJ" in text:
        text = _TOKEN.sub(rf"\g<1>{TOKEN_MARK}", text)
    return text


def link_secret() -> bytes:
    """A key only this deployment holds, kept beside its other state.

    Not ``SECRET_KEY``: that falls back to a well-known placeholder when unset,
    and a link signed with a public key is no link at all. Generated once and
    shared by every worker on the host.
    """
    from utk_curio.backend.app.common.user_storage import curio_root

    path = curio_root() / "media-link.key"
    try:
        secret = path.read_bytes()
    except FileNotFoundError:
        secret = b""
    if len(secret) >= LINK_KEY_BYTES:
        return secret
    # Written whole beside the key, then linked into place: a worker reading
    # at the same moment finds no key or the whole key, never part of one,
    # and of two workers making one at once, the first link wins for both.
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".media-link.", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(os.urandom(LINK_KEY_BYTES))
        if secret:
            # Shorter than a key: left by an interrupted write, and unusable.
            os.replace(tmp, path)
        else:
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass  # another worker's link came first, and its key serves both
            except OSError:
                # A filesystem without hard links: renamed into place instead.
                if not path.exists():
                    os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return path.read_bytes()


def serializer(salt: str) -> URLSafeTimedSerializer:
    """What signs and reads the tokens of one kind of link, by its *salt*."""
    from itsdangerous import URLSafeTimedSerializer

    return URLSafeTimedSerializer(link_secret(), salt=salt)

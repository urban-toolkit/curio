"""Where the file of each map tile Curio has fetched lies, and how much one run
of a node may ask of them.

The backend keeps the tiles (``discovery/infrastructure/tile_store.py``), and
the sandbox gives a run its links to them (``sandbox/util/staging.py``). Each
works out a tile's place by itself, so both ask this module: a tile the one has
written is where the other looks. The most tiles a run takes, and how much code
is read for them, are here for the same reason.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from utk_curio.common import env_flags
from utk_curio.common.tile_grid import Tile

#: The folder of the state folder the tiles are in.
FOLDER = "source-tiles"

#: The endings a tile's file may have, by what its picture is
#: (``providers/request.check_tile``).
EXTS = ("jpg", "png")

#: The most tiles one run of a node takes, those that are here already among
#: them. A source's manifest may name fewer (``TileLimits.per_run``).
MOST_A_RUN = 2_000

#: The longest code, in characters, that Curio reads for what it asks
#: ``curio_load_tiles`` for, and the most calls of the function it reads in one
#: (``backend/app/execution/tile_calls.py``). The function itself names both,
#: in the sandbox, where the code is past one of them.
MOST_CODE = 200_000
MOST_CALLS = 20

_DIGEST_RE = re.compile(r"[0-9a-f]{64}")


def store_root() -> Path:
    """The folder every tile is in, in Curio's state folder: ``CURIO_STATE_DIR``,
    or ``.curio`` where Curio was started, and in it the test rig's own when
    this process is one. ``user_storage.curio_root`` is the backend's word for
    the same folder."""
    state = os.environ.get("CURIO_STATE_DIR") or os.path.join(
        os.environ.get("CURIO_LAUNCH_CWD") or os.getcwd(), ".curio",
    )
    return Path(state, "test", FOLDER) if env_flags.testing() else Path(state, FOLDER)


def is_digest(text: object) -> bool:
    """Whether *text* has the form of a request's digest
    (``request_form.request_digest``), which names the folder of its tiles."""
    return isinstance(text, str) and _DIGEST_RE.fullmatch(text) is not None


def shard(tile: Tile) -> str:
    """The name of the folder a tile belongs in, inside its request's: the last
    two digits of its file id, which spread neighbors as no other two do."""
    return tile.file_id[-2:]


def file_name(tile: Tile, ext: str) -> str:
    """The name of a tile's file, wherever it is: in the store, in a
    collection's folder and in a run's."""
    return f"{tile.file_id}.{ext}"

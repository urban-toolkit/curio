"""Where Curio's state folder is, for the code both servers run.

The backend and the sandbox each work out by themselves where a map tile
(``tile_files.py``) and the results of an account (``kept_sessions.py``) lie, so
both ask this module. ``user_storage.curio_root`` is the backend's word for the
same folder.
"""

from __future__ import annotations

import os
from pathlib import Path

from utk_curio.common import env_flags


def state_folder() -> Path:
    """Curio's state folder: ``CURIO_STATE_DIR``, or ``.curio`` where Curio was
    started, and in it the test rig's own when this process is one. Read at
    each call."""
    state = os.environ.get("CURIO_STATE_DIR") or os.path.join(
        os.environ.get("CURIO_LAUNCH_CWD") or os.getcwd(), ".curio",
    )
    return Path(os.path.abspath(state), *(["test"] if env_flags.testing() else []))

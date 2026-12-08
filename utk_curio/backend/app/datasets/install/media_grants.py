"""The runs' folders an account's saved outputs record, opened to the runs of
the editors it invited.

Where each account runs as a system account of its own
(``sandbox/isolation/accounts.py``), what a run derives in its run's folder
(``media_dirs.derived_root``) is its account's alone. The runs of an editor
the account invited carry the account's group, and read the files its saved
outputs' rows name by those names once the run's folder is opened to that
group (``account_folders.open_run_folders``): as each output's record is
written (:func:`open_to_invited_editors`, from ``media_records.write_record``),
and, for what was saved before, once at the home backend's start
(:func:`start_opening_saved_outputs`), after the sandbox's start has handed
every account's folders to its system account (``account_folders.handed_over``).
Anywhere else they do nothing.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

#: In the state folder (``user_storage.curio_root``): written once a start
#: opened the runs' folders every saved output records
#: (:func:`open_saved_outputs`).
MARK = ".saved-outputs-opened"

#: How long the start waits for the sandbox's start to hand the accounts'
#: folders to their system accounts, in seconds: a day, as long as that
#: first hand-over may take on a large server; and how often it looks.
WAIT_FOR_HAND_OVER = 24 * 60 * 60
LOOK_EVERY = 2.0

_thread = None


def _account_uid(key) -> int | None:
    """The system account of the account *key*, where each account runs as
    one of its own (``media_dirs.account_uid_of``); None anywhere else, and
    for a key that names no account."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    try:
        return media_dirs.account_uid_of(key)
    except ValueError:
        return None


def _store_key(data_path) -> str | None:
    """The key of the account's store that holds the file *data_path*; None
    for a file of no account's store, such as the shared catalog's."""
    from utk_curio.backend.app.common.user_storage import users_base

    try:
        relative = Path(os.path.abspath(data_path)).relative_to(users_base())
    except ValueError:
        return None
    return relative.parts[0] if len(relative.parts) > 1 else None


def _open(key, uid, folders) -> int:
    """``account_folders.open_run_folders`` for the account *key*, whose
    system account is *uid*, in the folders beside the sandbox's shared data
    folder; how many entries it opened."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.sandbox.isolation import account_folders

    return account_folders.open_run_folders(
        str(backend_runtime.shared_data_dir()), key, uid, folders, most=media_dirs.RUN_FOLDER_ENTRIES,
    )


def open_to_invited_editors(data_path, folders) -> int:
    """Open the runs' folders *folders* that the saved output's data file
    *data_path* records to the group of the account whose store holds it,
    which the runs of the editors it invited carry, where each account runs
    as a system account of its own; nothing anywhere else, nor for a file of
    no account's store. A folder that cannot be opened is named in the log,
    and the save goes on. How many entries it opened."""
    if not folders:
        return 0
    key = _store_key(data_path)
    uid = _account_uid(key) if key is not None else None
    if uid is None:
        return 0
    try:
        return _open(key, uid, folders)
    except OSError:
        logger.warning(
            "The runs' folders %s that a saved output of the account %s records were not opened to the "
            "editors it invited", ", ".join(sorted(folders)), key, exc_info=True,
        )
        return 0


def open_saved_outputs(*, wait=WAIT_FOR_HAND_OVER, look_every=LOOK_EVERY, clock=time.monotonic,
                       sleep=time.sleep) -> bool | None:
    """Open the runs' folders the saved outputs of every account's store
    record to the editors each account invited, as a save opens them
    (:func:`open_to_invited_editors`), once: after the sandbox's start has
    handed the accounts' folders to their system accounts, waited for up to
    *wait* seconds, looked at every *look_every*. :data:`MARK` is written
    only when every account's folders were opened. None where each account
    does not run as a system account of its own, or when a start did it
    already; else whether it opened them all."""
    from utk_curio.backend.app.common.user_storage import curio_root, users_base
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    if exec_folders.confined_uid() is None:
        return None
    mark = curio_root() / MARK
    if mark.is_file():
        return None
    shared = str(backend_runtime.shared_data_dir())
    deadline = clock() + wait
    while not account_folders.handed_over(shared):
        if clock() >= deadline:
            logger.warning(
                "The runs' folders saved outputs record were not opened to the editors each account invited: "
                "the sandbox's start had not handed the accounts' folders to their system accounts after %d s; "
                "the next start tries again", wait,
            )
            return False
        sleep(look_every)
    opened = left = 0
    for key in exec_folders.folders_in(str(users_base())):
        uid = _account_uid(key)
        folders = media_records.account_folders(key) if uid is not None else set()
        if not folders:
            continue
        try:
            opened += _open(key, uid, folders)
        except FileNotFoundError:
            continue  # no folder of the account's: no run of it kept a folder
        except OSError:
            left += 1
            logger.warning(
                "The runs' folders the saved outputs of the account %s record were not opened to the editors "
                "it invited; the next start tries again", key, exc_info=True,
            )
    if left:
        return False
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps({"opened": opened}) + "\n", encoding="utf-8")
    logger.info("Opened %d entries of the runs' folders saved outputs record to the editors each account invited",
                opened)
    return True


def start_opening_saved_outputs(app) -> None:
    """Run :func:`open_saved_outputs` on a thread of its own, in the process
    that does the startup work, so the backend serves while it waits for the
    sandbox's start. Off under ``--testing``, whose tests call it
    themselves, and where each account does not run as a system account of
    its own."""
    from utk_curio.backend.config import _is_testing
    from utk_curio.sandbox.isolation import exec_folders

    global _thread
    if _is_testing() or _thread is not None or exec_folders.confined_uid() is None:
        return

    def _run():
        with app.app_context():
            try:
                open_saved_outputs()
            except Exception:  # noqa: BLE001 - the backend serves on; the next start tries again
                logger.warning("The runs' folders saved outputs record were not opened", exc_info=True)

    _thread = threading.Thread(target=_run, name="curio-saved-outputs-opened", daemon=True)
    _thread.start()

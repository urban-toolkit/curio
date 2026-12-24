"""The runs' folders an account's saved outputs record, opened to the runs of
the editors it invited, and those the results of a dataflow name, opened to
a run of another of its members that reads them (:func:`open_to_a_run`).

Where each account runs as a system account of its own
(``sandbox/isolation/accounts.py``), what a run derives in its run's folder
(``media_dirs.derived_root``) is its account's alone. The runs of an editor
the account invited carry the account's group, and read the files its saved
outputs' rows name by those names once the run's folder is opened to that
group (``account_folders.open_run_folders``): once the install of each
output that records them has succeeded (:func:`open_to_invited_editors`, from
``take_back.Written.finish``), so a failed install opens none of them, and,
for what was saved before, once the account's folder is its own
(:func:`open_saved_outputs`), as for what a save could not open
(:data:`AGAIN`). The sandbox's start hands each account's
folders to its system account; the home backend looks for the accounts it
handed over as it starts (:func:`start_opening_saved_outputs`), and once
that look is over, again at each round of the kept outputs' sweep
(``runs/kept.py``); an account whose folder is not its own yet holds no
other back. Anywhere else they do nothing.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

#: In the state folder (``user_storage.curio_root``): the accounts whose
#: runs' folders their saved outputs record were opened once their folders
#: were their own (:func:`open_saved_outputs`), which no later look opens
#: again.
MARK = ".saved-outputs-opened"

#: In the state folder: a folder holding an empty file named by the key of
#: each account a save could not open all the runs' folders of
#: (:func:`open_to_invited_editors`), which the next look opens again though
#: :data:`MARK` names it (:func:`_look`).
AGAIN = ".saved-outputs-open-again"

#: How long the start looks for the accounts the sandbox's start hands
#: over, in seconds: a day, as long as that first hand-over may take on a
#: large server; and how often it looks. Once that look is over, the kept
#: outputs' sweep looks again at each of its rounds.
WAIT_FOR_HAND_OVER = 24 * 60 * 60
LOOK_EVERY = 2.0

#: The longest, in seconds, the looks of one :func:`open_saved_outputs`
#: wait before they walk again an account that still waits once a look
#: walked it, as its records could not all be read or it opened only what
#: it could of its runs' folders (:class:`_Later`).
WALK_AGAIN_AT_MOST = 10 * 60

#: Why an account's runs' folders are not opened yet while its folder is
#: another owner's, in the log's words.
NOT_HANDED_OVER = "its folder is not its system account's yet, until the sandbox's start hands it over"

#: Why an account's runs' folders are not opened yet while whether its
#: folder is its own cannot be read now (``account_folders.handed_over``),
#: in the log's words.
FOLDER_NOT_READ = "whether its folder is its system account's could not be read now"

#: Why an account's runs' folders are not opened yet while the records of
#: its saved outputs cannot all be read (``media_records.account_folders``),
#: in the log's words.
RECORDS_NOT_READ = "the records of its saved outputs could not all be read"

#: Why an account's runs' folders are not all opened yet while its folder,
#: or one of the runs' folders its saved outputs record, or a folder or a
#: file in one, cannot be opened or changed now, or one holds more than a
#: look opens, or a folder no look opens, deeper than a look goes or on
#: another filesystem, which keeps the account waiting at every look
#: (``account_folders.open_run_folders``), in the log's words.
RUNS_NOT_OPENED = (
    "the runs' folders its saved outputs record could not all be opened: one could not be opened now, holds "
    "more than a look opens, or holds a folder deeper than a look goes or on another filesystem"
)

#: The most accounts one line of the log names.
NAMED = 20

#: What a look does past what no read follows where a dataset's folder or a
#: record of an account's store belongs, in the log's words (:func:`_tell_links`).
LINKS_PASSED = (
    "No look follows them, so the runs' folders a record there would name stay as they are; the look opens the "
    "others"
)

#: What a look does while a link, or anything else that is not a folder, is
#: where an account's folder belongs, in the log's words (:func:`_tell_not_a_folder`).
NOT_A_FOLDER = (
    "is a link, or something else that is not a folder: no folder handed over, so the look opens nothing through "
    "it and holds no look for it; a later look looks at it again"
)

_thread = None
#: Held through each look (:func:`_look`), so the start's and the sweep's
#: never read and write :data:`MARK` at once.
_looking = threading.Lock()
#: What the log has named of the links, or anything else that is not a
#: folder, where an account's folder belongs, as ``(key, path)``
#: (:func:`_tell_not_a_folder`), changed under :data:`_looking`.
_told_not_folders = set()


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


def _open(key, uid, folders, sweep) -> int | None:
    """``account_folders.open_run_folders`` for the account *key*, whose
    system account is *uid*, in the folders beside the sandbox's shared data
    folder, through *sweep* (``exec_folders.Sweep``), which counts what it
    could not open: how many entries it opened, None when the account's
    folder could not be opened."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.sandbox.isolation import account_folders

    return account_folders.open_run_folders(
        str(backend_runtime.shared_data_dir()), key, uid, folders, most=media_dirs.RUN_FOLDER_ENTRIES, sweep=sweep,
    )


def open_to_invited_editors(data_path, folders) -> int:
    """Open the runs' folders *folders* that the saved output's data file
    *data_path* records to the group of the account whose store holds it,
    which the runs of the editors it invited carry, where each account runs
    as a system account of its own; nothing anywhere else, nor for a file of
    no account's store. What it cannot open is left as it is, and it goes on
    to the next (:func:`_open`); when it could not open all of them, the log
    names the folders, the next look opens the account's runs' folders again
    though :data:`MARK` names it (:func:`_open_again`,
    ``test_a_runs_folder_a_save_could_not_open_is_opened_by_the_next_look``),
    and the save goes on. How many entries it opened."""
    from utk_curio.sandbox.isolation import exec_folders

    if not folders:
        return 0
    key = _store_key(data_path)
    uid = _account_uid(key) if key is not None else None
    if uid is None:
        return 0
    sweep = exec_folders.Sweep()
    opened = _open(key, uid, folders, sweep)
    if opened is None or sweep.unread[0]:
        logger.warning(
            "The runs' folders %s that a saved output of the account %s records were not all opened to the "
            "editors it invited: %s. The next look opens them again", ", ".join(sorted(folders)), key,
            "its folder could not be opened" if opened is None else
            f"{sweep.unread[0]} folder(s) or file(s) could not be opened",
        )
        _open_again(key)
    return opened or 0


def open_to_a_run(keys, folders) -> list:
    """The accounts among *keys*, the storage keys of a dataflow's members,
    whose media folders hold one of the runs' folders *folders*, which the
    rows of a run's inputs name, each opened to its account's group as a save
    opens it (:func:`_open`): the run carries those groups
    (``node_exec.library_keys_of``), so it opens the files of a result
    another member's run made by their paths. None where node code does not
    run as a system account of its own. What it cannot open is left as it
    is, and the run then says what it could not read."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    uids = {key: _account_uid(key) for key in keys}
    held = media_dirs.holders([key for key, uid in uids.items() if uid is not None], folders)
    for key, names in held.items():
        _open(key, uids[key], names, exec_folders.Sweep())
    return list(held)


def _open_again(key) -> None:
    """Ask the next look to open again the runs' folders the saved outputs
    of the account *key* record, though :data:`MARK` names it: an empty file
    named by its key in the folder :data:`AGAIN` (:func:`_look`). An ask
    that cannot be written is logged."""
    from utk_curio.backend.app.common.user_storage import curio_root

    asks = curio_root() / AGAIN
    try:
        asks.mkdir(parents=True, exist_ok=True)
        (asks / key).touch()
    except OSError:
        logger.warning("No look was asked to open the runs' folders of the account %s again", key, exc_info=True)


def open_saved_outputs(*, wait=WAIT_FOR_HAND_OVER, look_every=LOOK_EVERY, clock=time.monotonic,
                       sleep=time.sleep) -> bool | None:
    """Open the runs' folders the saved outputs of each account's store
    record to the editors the account invited, as a save opens them
    (:func:`open_to_invited_editors`), for each account whose folder is its
    own (``account_folders.handed_over``) that no earlier look opened
    (:data:`MARK`), or that a save asked to open again (:data:`AGAIN`). An
    account whose folder the sandbox's start has not handed over yet, whose
    folder's owner cannot be read now, whose saved outputs' records cannot
    all be read, or whose runs' folders cannot all be opened now, waits for
    a later look and holds no other back; no look waits for one where a
    link, or anything else that is not a folder, is where its folder
    belongs, which the log names once (:func:`_tell_not_a_folder`). A look goes on
    past a folder or a file of the accounts' stores, or of a run's folder,
    it cannot read or open, and counts it (:func:`_look`,
    ``test_a_look_goes_on_past_a_listing_of_the_accounts_stores_that_breaks_off``,
    ``test_a_look_goes_on_past_a_runs_folder_it_cannot_open``).
    Looks at once, then every *look_every* seconds while an account waits or
    a look could not read all it went through, for up to *wait* seconds, and
    then names in the log each account that still waits, and why, and how
    many things the last look could not read. An account that still waits
    once a look walked it, as its saved outputs' records could not all be
    read (:data:`RECORDS_NOT_READ`) or it opened only what it could of its
    runs' folders (:data:`RUNS_NOT_OPENED`), is walked again *look_every*
    seconds later, then twice as long after each walk as after the one
    before, up to :data:`WALK_AGAIN_AT_MOST` seconds (:class:`_Later`). None where each
    account does not run as a system account of its own; else whether no
    account waits and the last look read all it went through."""
    from utk_curio.sandbox.isolation import exec_folders

    if exec_folders.confined_uid() is None:
        return None
    deadline = clock() + wait
    later = _Later(look_every)
    while True:
        now = clock()
        waiting, unread = _look(later=later, now=now)
        if not waiting and not unread:
            return True
        if now >= deadline:
            _name_the_waiting(waiting, unread)
            return False
        sleep(look_every)


class _Later:
    """When the looks of one :func:`open_saved_outputs` walk again an
    account that still waits once a look walked it, as its saved outputs'
    records could not all be read or it opened only what it could of its
    runs' folders: *every* seconds after that first walk,
    then twice as long after each walk as after the one before, up to
    :data:`WALK_AGAIN_AT_MOST` seconds
    (``test_an_account_that_still_waits_is_walked_again_less_and_less_often``)."""

    def __init__(self, every):
        self.every = every
        #: Each account walked that still waits, by its key: when it is
        #: walked again, how long it waited for that, and why it waits.
        self.accounts = {}

    def why(self, key, now):
        """Why the account *key* waits while its time to be walked again
        has not come at *now*; None once it has, and for one no look
        walked."""
        held = self.accounts.get(key)
        return held[2] if held is not None and now < held[0] else None

    def waits(self, key, now, why):
        """Note that the account *key*, walked at *now*, still waits, for
        *why*, and when it is walked again: *why*."""
        held = self.accounts.get(key)
        gap = self.every if held is None else min(held[1] * 2, WALK_AGAIN_AT_MOST)
        self.accounts[key] = (now + gap, gap, why)
        return why


def _look(*, later=None, now=0.0) -> tuple:
    """One look of :func:`open_saved_outputs`: the runs' folders of each
    account :data:`MARK` does not name whose folder is its own, opened, and
    the account added to it. An account it names that a save asked to open
    again (:data:`AGAIN`) is taken out of it first, written, and then its ask
    removed, so a look stopped between leaves it to the next, and is looked
    at as one it does not name
    (``test_a_runs_folder_a_save_could_not_open_is_opened_by_the_next_look``).
    The folder of the accounts' stores is opened and listed, and for each
    account it looks whether its folder is its own
    (``account_folders.handed_over``), reads its records
    (``media_records.account_folders``) and opens its runs' folders
    (:func:`_open`), through one ``exec_folders.Sweep``, by descriptor: a
    listing that breaks off gives the accounts it listed until then; an
    account whose folder's owner it cannot read now waits
    (:data:`FOLDER_NOT_READ`), never told as one not handed over yet, and so
    does one whose records it cannot read whole (:data:`RECORDS_NOT_READ`),
    and one whose folder, or one of whose runs' folders, or a folder or a
    file in one, it cannot open or change, or one of whose runs' folders
    holds more than it opens, or a folder no look opens, deeper than a look
    goes or on another filesystem, once it opened the others
    (:data:`RUNS_NOT_OPENED`,
    ``test_a_look_goes_on_past_a_runs_folder_it_cannot_open``,
    ``test_a_look_that_cannot_open_a_whole_runs_folder_leaves_its_account_waiting``).
    Those last two are walked again only once *later* (:class:`_Later`, one
    of its own when none is given) says their time has come at *now*, and
    wait for the same reason meanwhile. What no read follows where a
    dataset's folder or a record of an account's store belongs, a link
    among it, holds no account: the look names it in the log once
    (:func:`_tell_links`) and opens the rest
    (``test_a_link_in_an_accounts_store_holds_no_account_and_the_look_opens_the_rest``).
    A link, or anything else that is not a folder, where an account's folder
    belongs is no folder handed over: the look names it in the log once
    (:func:`_tell_not_a_folder`), opens nothing through it and holds no look
    for it, and a later look looks at it again
    (``test_an_accounts_folder_that_is_a_link_is_named_once_and_nothing_is_opened_through_it``).
    ``(waiting, unread)``: each account that waits, with why, and how many
    folders or files the sweep could not read."""
    from utk_curio.backend.app.common.user_storage import curio_root, users_base
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    later = _Later(LOOK_EVERY) if later is None else later
    with _looking:
        mark = curio_root() / MARK
        done = _accounts_done(mark)
        asked = _asked_again(curio_root() / AGAIN, done)
        if asked:
            # Out of the mark before their asks go, so a look stopped between leaves them to the next.
            done -= asked
            _keep_done(mark, done)
            _forget_asks(curio_root() / AGAIN, asked)
        shared = str(backend_runtime.shared_data_dir())
        waiting, now_done, opened = {}, [], 0
        sweep, keys = exec_folders.Sweep(), []
        stores = sweep.opened(exec_folders.open_base, str(users_base()))
        if stores:
            with stores:
                keys = sorted(sweep.folder_names(stores))
        for key in keys:
            uid = None if key in done else _account_uid(key)
            if uid is None:
                continue
            not_a_folder = []
            handed = account_folders.handed_over(shared, key, uid, sweep=sweep, links=not_a_folder)
            if not_a_folder:
                _tell_not_a_folder(key, not_a_folder)
                continue  # no folder handed over: nothing is opened through it, and it holds no look
            if handed is exec_folders.NOT_READ:
                waiting[key] = FOLDER_NOT_READ
                continue
            if not handed:
                waiting[key] = NOT_HANDED_OVER
                continue
            why = later.why(key, now)
            if why is not None:
                waiting[key] = why  # walked again once its time comes
                continue
            links = []
            folders = media_records.account_folders(key, sweep=sweep, links=links)
            _tell_links(key, links)
            if folders is None:
                waiting[key] = later.waits(key, now, RECORDS_NOT_READ)
                continue
            before = sweep.unread[0]
            opened_now = _open(key, uid, folders, sweep)
            if opened_now is None or sweep.unread[0] > before:
                # What it could open is open; a later look opens the rest.
                waiting[key] = later.waits(key, now, RUNS_NOT_OPENED)
                continue
            opened += opened_now
            now_done.append(key)
        if now_done:
            _keep_done(mark, done | set(now_done))
            logger.info(
                "Opened %d entries of the runs' folders the saved outputs of %d account(s) record to the editors "
                "each invited", opened, len(now_done),
            )
        return waiting, sweep.unread[0]


def _tell_links(key, links) -> None:
    """Name in the log, once each, with how many, what no read follows that
    a look found where a dataset's folder or a record of the store of the
    account *key* belongs (*links*, ``media_records.account_folders``): the
    runs' folders a record behind one would name stay as they are, and the
    look opens the others (``media_records.tell_links``)."""
    from utk_curio.backend.app.datasets.install import media_records

    media_records.tell_links(key, links, "look", LINKS_PASSED)


def _tell_not_a_folder(key, where) -> None:
    """Name in the log, once each (:data:`_told_not_folders`), the link, or
    anything else that is not a folder, found where the folder of the
    account *key* belongs (*where*, ``account_folders.handed_over``): no
    folder handed over, so the look opens nothing through it and holds no
    look for it (:data:`NOT_A_FOLDER`)."""
    for path in where:
        if (key, path) in _told_not_folders:
            continue
        _told_not_folders.add((key, path))
        logger.warning("The folder of the account %s, %s, %s", key, path, NOT_A_FOLDER)


def _asked_again(asks, keys) -> set:
    """The accounts of *keys* a save asked a look to open again
    (:func:`_open_again`): those with a file in the folder *asks*
    (:data:`AGAIN`)."""
    return {key for key in keys if os.path.lexists(asks / key)}


def _forget_asks(asks, keys) -> None:
    """Remove the files in the folder *asks* (:data:`AGAIN`) of the accounts
    *keys*, which a look opens again. One that cannot be removed stays, and
    a later look opens its account again too."""
    for key in keys:
        try:
            (asks / key).unlink(missing_ok=True)
        except OSError:
            logger.warning("The ask to open the runs' folders of the account %s again stays", key, exc_info=True)


def _accounts_done(mark) -> set:
    """The accounts the file *mark* (:data:`MARK`) names; none when it is
    not there or does not read as :func:`_keep_done` writes it."""
    try:
        named = json.loads(mark.read_text(encoding="utf-8")).get("accounts")
    except (OSError, ValueError, AttributeError):
        return set()
    if not isinstance(named, list):
        return set()
    return {key for key in named if isinstance(key, str)}


def _keep_done(mark, accounts) -> None:
    """Write the file *mark* (:data:`MARK`) naming *accounts*, whole or not
    at all: under a name of its own, then renamed over it."""
    mark.parent.mkdir(parents=True, exist_ok=True)
    partial = mark.with_name(f"{mark.name}.partial")
    partial.write_text(json.dumps({"accounts": sorted(accounts)}) + "\n", encoding="utf-8")
    partial.replace(mark)


def _name_the_waiting(waiting, unread=0) -> None:
    """Name in the log each account of *waiting* (``{key: why}``) whose
    runs' folders its saved outputs record are not open to its invited
    editors yet, a line for each why, at most :data:`NAMED` accounts on
    each, and *unread*, how many folders or files of the accounts' stores
    and of their runs' folders the look could not read or open, when there
    are any."""
    if unread:
        logger.warning(
            "The look that opens the runs' folders saved outputs record to the editors each account invited could "
            "not read %d folder(s) or file(s) of the accounts' stores and runs' folders. The kept outputs' sweep "
            "looks again", unread,
        )
    keys_by_why = {}
    for key, why in sorted(waiting.items()):
        keys_by_why.setdefault(why, []).append(key)
    for why, keys in sorted(keys_by_why.items()):
        more = f" and {len(keys) - NAMED} more" if len(keys) > NAMED else ""
        logger.warning(
            "The runs' folders the saved outputs of the account(s) %s%s record are not open to the editors each "
            "invited yet: %s. The kept outputs' sweep looks again", ", ".join(keys[:NAMED]), more, why,
        )


def open_saved_outputs_quietly() -> None:
    """One look of :func:`open_saved_outputs`, for a round of the kept
    outputs' sweep (``kept.start_prune_scheduler``), logging a failure
    rather than raising it: the next round looks again. It looks at nothing
    while the start's look (:func:`start_opening_saved_outputs`) still runs,
    which looks every :data:`LOOK_EVERY` seconds and names each account that
    still waits as it ends."""
    if _thread is not None and _thread.is_alive():
        return  # the start's look still looks, and names the accounts that wait as it ends
    try:
        open_saved_outputs(wait=0)
    except Exception:  # noqa: BLE001 - the next round looks again
        logger.warning("The runs' folders saved outputs record were not opened", exc_info=True)


def start_opening_saved_outputs(app) -> None:
    """Run :func:`open_saved_outputs` on a thread of its own, in the process
    that does the startup work, so the backend serves while the sandbox's
    start hands the accounts' folders over. Off under ``--testing``, whose
    tests call it themselves, and where each account does not run as a
    system account of its own."""
    from utk_curio.backend.config import _is_testing
    from utk_curio.sandbox.isolation import exec_folders

    global _thread
    if _is_testing() or _thread is not None or exec_folders.confined_uid() is None:
        return

    def _run():
        with app.app_context():
            try:
                open_saved_outputs()
            except Exception:  # noqa: BLE001 - the backend serves on; the kept outputs' sweep looks again
                logger.warning("The runs' folders saved outputs record were not opened", exc_info=True)

    _thread = threading.Thread(target=_run, name="curio-saved-outputs-opened", daemon=True)
    _thread.start()

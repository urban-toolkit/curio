"""Where a collection's derived files live, and who can reach them.

Two places, for two readers:

- ``media_cache_dir``: thumbnails, posters and spectrograms the backend draws
  and serves. Only the backend reads them, so they sit in the user's own store,
  ``.curio/users/<key>/media-cache/<datasetId>/``, those of a run's files in a
  folder named after the run's (``<datasetId>/<name>/``).
- ``media_work_root``: files a node must read or write as well as the
  backend, a bucket collection's cached objects and the files a node derives
  from a collection's files (frames, videos, audio windows, overlays). Under
  fork isolation these sit in the account's folder of the execution scratch,
  ``.curio/exec-scratch/users/<key>/media/``, beside the ``work`` folder its
  runs work in. Where each account runs as a system account of its own
  (``isolation/accounts.py``), a node runs as its account's, or as the hosted
  guests' for a hosted guest's run, ``.curio/users`` is closed to it, and the
  folder is the account's own, which the runs of an editor it invited read
  by name through its group; anywhere else a node runs as the sandbox's own
  user. With isolation off they sit in the user's store. The server reaches
  what is in it by descriptor, following no link (:func:`media_folder`).

Every run derives in a folder of its own, ``<media>/kept/<name>/``
(:func:`derived_root`), named after its kept session or a fresh one
(:func:`kept_media_name`), which the URLs of the rows it derives name: no two
runs write one file, whoever made them. Every hosted guest signs in to one
shared account, so a run that serves a hosted guest derives in a folder of
that guest's own, ``<media>/visitors/<visitor>/kept/<name>/``, named as their
datasets are, which goes when the server starts (:func:`forget_visitors`): a
step of their own copy's or own new dataflow's dashboard among them. An
example's dashboard's step serves none and derives in the account's: its kept
output serves every visitor. Where each account runs as a system account of
its own, ``<media>/visitors/`` is the hosted guests' account's, which their
runs work in (``exec_folders.prepare_visitors_work``).

A run's folder goes once no kept output and no saved output names it
(:func:`forget_kept`, ``runs/kept.py``), or once nothing has been written in
it for the days a kept output lives when nothing ever named it
(``kept.sweep_kept_media``), and its thumbnails go with it. Both open,
list, read the status of and remove what they go through by an
``exec_folders.Sweep``: what they cannot read stays, counted, and they go on
to the next guest and the next account.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import logging
import os
import stat
from pathlib import Path

from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.backend.app.common.safe_paths import PathTraversalError, validate_component
from utk_curio.backend.app.common.user_storage import user_key_segment, users_base

log = logging.getLogger(__name__)


def isolation_on() -> bool:
    """Whether node code runs forked: as its account's own system account
    where it has one (:func:`account_uid_of`), else as the sandbox's own
    user."""
    return (os.environ.get("CURIO_ISOLATION") or "").strip().lower() == "fork"


def _exec_uid() -> int | None:
    user = (os.environ.get("CURIO_EXEC_USER") or "").strip()
    if not user or not hasattr(os, "getuid") or os.getuid() != 0:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_uid
    except (ImportError, KeyError):
        return None


def account_uid_of(user_key: str) -> int | None:
    """The system account the node code of the account *user_key* runs as,
    where each account runs as one of its own (``isolation/accounts.py``):
    fork isolation with an execution account, on a server that can switch
    accounts (``exec_folders.confined_uid``). None anywhere else. A key that
    names no account raises ValueError."""
    from utk_curio.sandbox.isolation import accounts, exec_folders

    if exec_folders.confined_uid() is None:
        return None
    return accounts.uid_of(user_key)


#: Why a request that meets an account whose folder is not its system
#: account's yet is refused (``exec_folders.NotHandedOver``), in the words its
#: answer gives: a copy's (``carry.files_not_copied``) and a media file's.
#: The same while the server's start hands the folders over and after a
#: start that left the account's.
HANDING_OVER = "an account's files are not ready yet. The server hands each account its files as it starts"


def handed_over(user_key: str, *, strict: bool = False) -> bool:
    """Whether the folder of the account *user_key* is its own, where each
    account runs as a system account of its own (:func:`account_uid_of`):
    False while it is still another owner's, or the server's own holding
    anything while the start's pass is not over, until the server's start
    hands it over (``exec_folders.NotHandedOver``); True anywhere else, and
    for an account with no folder. A look that cannot be made now
    (``reads.cannot_open_now``: out of open files or memory among them)
    tells neither, and answers True as well without *strict*, the form
    these call: a caller whose own open met such an error and refuses as
    one that cannot be made now (``cache_collection.reaching``,
    ``media._looked_up_now``), a look-up that found no file
    (``media._cached``, ``media._locate_derived``), and a delete and a
    start's drop before their removal (``mutations.delete_dataset``,
    ``user_store.drop_uploads``), which, when it removes, opens the media
    folder again and raises there for a folder not handed over
    (:func:`forget_media`). With
    *strict* its error is raised, for a caller about to act on the folder
    (``service_acquire.ServiceAcquire.acquire``)."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.isolation import exec_folders

    try:
        media_folder(user_key).close()
    except exec_folders.NotHandedOver:
        return False
    except (OSError, ValueError) as exc:  # no folder, or none reached without a link: nothing waits for the start
        if strict and reads.cannot_open_now(exc) is not None:
            raise
        return True
    return True


def _dataset_segment(dataset_id: str) -> str:
    return validate_component(dataset_id, field="dataset id")


def media_cache_dir(user_key: str, dataset_id: str) -> Path:
    path = users_base() / user_key_segment(user_key) / "media-cache" / _dataset_segment(dataset_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_lock(user_key: str, dataset_id: str) -> Path:
    """The lock file a cache of one collection holds (``cache_collection``).

    In the account's own store, where no node reaches it: a node that could
    open it could hold it, and no cache of the collection would run again.
    Beside the collection's thumbnails, not among them, since
    :func:`forget_media` removes their folder.
    """
    folder = users_base() / user_key_segment(user_key) / "media-cache"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f".{_dataset_segment(dataset_id)}.cache.lock"


def room_files(user_key: str) -> tuple[Path, Path]:
    """The account's room in its media cache (``cache_collection.check_room``):
    the file of what its running caches and adds have still to land, and the
    lock it is read and written under. Beside the collections' cache locks,
    for the same reasons (:func:`cache_lock`)."""
    folder = users_base() / user_key_segment(user_key) / "media-cache"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / ".room.json", folder / ".room.lock"


@contextlib.contextmanager
def objects_held(user_key: str, dataset_id: str):
    """Hold the folder of one dataset's cached files, ``objects/<dataset>``,
    across threads and backend processes: a run holds it while it links a few
    map tiles into it (``application/photo_links.py``), and
    :func:`forget_media` while it removes it. So a removal meets no link on
    its way in, and no run makes the folder again once its dataset is gone.
    Whoever holds it asks nothing of anyone and waits for nothing else.

    The lock's file is beside the collection's cache lock, for the same
    reasons (:func:`cache_lock`), and not that one, which a cache holds until
    it ends."""
    folder = users_base() / user_key_segment(user_key) / "media-cache"
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / f".{_dataset_segment(dataset_id)}.objects.lock"
    with exclusive_lock(lock, namespace="media-objects", key=f"{user_key}/{dataset_id}"):
        yield


def forget_media(user_key: str, dataset_id: str) -> None:
    """Remove what Curio made from one dataset's files: its thumbnails, its
    cached bucket files, and the files nodes derived from it, in the folder of
    each derived row's kind (``DERIVED_FOLDERS``) in every run's folder, the
    account's and each hosted guest's (:func:`derived_root`).

    Never the files themselves, which are the source's. What is in the media
    folder goes by descriptor, following no link (:func:`media_folder`).
    What is not there is taken as removed, so a removal that failed partway
    can be made again (``user_store.drop_uploads``).

    The media folder is opened before the thumbnails go: one not handed to
    its system account yet raises ``exec_folders.NotHandedOver``, and the
    thumbnails and the media folder's files stay
    (``test_a_delete_whose_look_cannot_be_made_now_answers_409_for_a_folder_not_handed_over``).
    The thumbnails' folder, or an entry of the media folder, still there
    once removed raises OSError (:func:`_removed_in`), for the dataset's
    callers to keep it
    (``test_a_delete_whose_removal_leaves_a_file_in_place_keeps_the_collection_whole``).
    """
    import shutil

    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import DERIVED_FOLDERS, KEPT_MEDIA, KEPT_NAME_RE

    segment = _dataset_segment(dataset_id)
    key = user_key_segment(user_key)
    derived = sorted(set(DERIVED_FOLDERS.values()))
    with contextlib.ExitStack() as held:
        try:
            media = held.enter_context(media_folder(user_key))
        except exec_folders.NotHandedOver:
            raise  # not the account's own yet: its thumbnails stay too
        except (FileNotFoundError, exec_folders.LinkRefused):  # no media folder to remove in
            media = None
        thumbnails = users_base() / key / "media-cache" / segment
        shutil.rmtree(thumbnails, ignore_errors=True)
        if thumbnails.exists():
            raise OSError(errno.ENOTEMPTY, f"the thumbnails of {segment} stay")
        if media is None:
            return
        _remove_objects(media, user_key, segment)
        for home in held.enter_context(contextlib.closing(_open_homes(media))):
            runs = _folder_of(media, [*home, KEPT_MEDIA])
            if runs is None:
                continue
            with runs:
                # Each run's files go as its folder is read, one at a time.
                for run in runs.folders():
                    if KEPT_NAME_RE.match(run):
                        for folder in derived:
                            _removed_in(runs, [run, folder], [segment])


def _open_media(user_key: str):
    """The media folder of *user_key*, open by descriptor
    (:func:`media_folder`); None when it has none, or none that is reached
    without following a link."""
    from utk_curio.sandbox.isolation import exec_folders

    try:
        return media_folder(user_key)
    except (FileNotFoundError, exec_folders.LinkRefused):  # nothing to remove there
        return None


def _folder_of(folder, names):
    """The folder *names*, one below the other, of the folder *folder*, open
    by descriptor; None when it is not there or not reached without
    following a link."""
    from utk_curio.sandbox.isolation import exec_folders

    try:
        return folder.reach(names)
    except (FileNotFoundError, exec_folders.LinkRefused):  # nothing to reach there
        return None


def _remove_objects(media, user_key: str, segment: str) -> None:
    """Remove the folder of the dataset *segment*'s cached files from
    *user_key*'s media folder *media*, held while it goes
    (:func:`objects_held`), for :func:`forget_media`. Nothing is made where
    there are none, and where the lock's file cannot be made, as on a full
    disk, they go all the same, which makes room."""
    objects = _folder_of(media, ["objects"])
    if objects is None:
        return
    with objects:
        if objects.stat_entry(segment) is None:
            return
    with contextlib.ExitStack() as held:
        with contextlib.suppress(OSError):
            held.enter_context(objects_held(user_key, segment))
        _removed_in(media, ["objects"], [segment])


def _removed_in(folder, names, entries) -> None:
    """Remove each of *entries*, with everything in it, from the folder
    *names* of the folder *folder*, by descriptor, for :func:`forget_media`;
    nothing when that folder is not there or not reached without following
    a link. Raises OSError when one of *entries* is still there once
    removed: a removal leaves what it cannot remove without raising
    (``exec_folders.Folder.remove``), whose False also means the entry was
    gone already, so the entry is looked up again
    (``exec_folders.Folder.stat_entry``)."""
    inside = _folder_of(folder, names)
    if inside is None:
        return
    with inside:
        for entry in entries:
            inside.remove(entry)
            if inside.stat_entry(entry) is not None:
                raise OSError(errno.ENOTEMPTY, f"{'/'.join([*names, entry])} stays")


def _open_homes(media):
    """The folders of the media folder *media*, open by descriptor, that
    hold runs' folders, as their names below it: its own, then each hosted
    guest's (:data:`VISITORS`), given as the guests' folder is read, one
    entry at a time (``exec_folders.Folder.folders``)."""
    yield []
    visitors = _folder_of(media, [VISITORS])
    if visitors is None:
        return
    with visitors:
        for name in visitors.folders():
            yield [VISITORS, name]


def _shared_data() -> str:
    """The sandbox's shared data folder, beside which the accounts' work
    folders are (``supervisor.user_work_dir``), read as the rest of the
    backend reads it (``backend_runtime.shared_data_dir``)."""
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    return str(backend_runtime.shared_data_dir())


def media_work_root(user_key: str) -> Path:
    """The user's shared media directory, without creating it."""
    key = user_key_segment(user_key)
    if isolation_on():
        from utk_curio.sandbox.isolation.supervisor import user_work_dir

        return Path(user_work_dir(_shared_data(), key)) / "media"
    return users_base() / key / "media"


def media_folder(user_key: str, *parts: str, create: bool = False):
    """The media folder of *user_key* (:func:`media_work_root`), or the
    folder *parts* in it, open by descriptor (``isolation/exec_folders``):
    reached from the account's work folder, or its store with isolation off,
    one plain name at a time, following no link. With *create* each folder
    that is not there is made: where each account runs as a system account
    of its own (:func:`account_uid_of`), handed to that account, with what
    is made in it, at ``exec_folders.MEDIA_MODES``; anywhere else handed to
    the execution user where this server can hand files to it, else left
    this process's own. A file of several names is opened there only when it
    is the account's (``exec_folders.Folder.open_fd``): in the shared guest
    account's :data:`VISITORS` folder, where each account runs as a system
    account of its own, the hosted guests' (``accounts.VISITORS``), whose
    runs write there. A link on the way raises
    ``exec_folders.LinkRefused``, a folder that is not there
    ``FileNotFoundError``."""
    from utk_curio.sandbox.isolation import accounts, exec_folders

    key = user_key_segment(user_key)
    names = ["media", *(validate_component(part, field="media folder") for part in parts)]
    owner = _exec_uid()
    uid = account_uid_of(key)
    if uid is not None:
        # Each account runs as a system account of its own: what is made
        # here is its own, which its invited editors' runs read by name
        # (exec_folders.MEDIA_MODES).
        account = exec_folders.account_own_folder(_shared_data(), key, uid, create=create)
    elif isolation_on():
        account = exec_folders.account_folder(_shared_data(), key, owner=owner, create=create)
    else:
        with exec_folders.open_base(users_base(), create=create) as base:
            account = base.child(key, create=create)
        # The account's store stays the server's; what is made in its media
        # folder is handed over, as in a work folder.
        account.owner = owner
    with account:
        reached = account.reach(names, create=create)
    if uid is not None and key == accounts.GUEST_KEY and names[1:2] == [VISITORS]:
        reached.account = accounts.VISITORS
    return reached


def media_file_status(user_key: str, *names: str) -> os.stat_result | None:
    """The status of the file *names*, its folders then its name, below
    *user_key*'s media folder, read by descriptor without following a link
    (:func:`media_folder`), when it is a regular file there; None when it is
    not there, is anything else, or is not reached without following one.
    None too in a folder not handed to its system account yet
    (``exec_folders.NotHandedOver``), which reads here as a file that is not
    there
    (``test_a_cached_file_in_an_account_not_handed_over_yet_reads_as_not_there_to_the_media_folders_helpers``):
    a caller that tells them apart asks :func:`handed_over` when it finds no
    file, as ``media._cached`` and ``media._locate_derived`` do, a look that
    cannot be made now reading there as handed over."""
    from utk_curio.sandbox.isolation import exec_folders

    *folders, name = names
    try:
        with media_folder(user_key, *folders) as folder:
            status = folder.stat_entry(name)
    except (FileNotFoundError, NotADirectoryError, exec_folders.LinkRefused, PathTraversalError):
        return None
    return status if status is not None and stat.S_ISREG(status.st_mode) else None


def open_media_file(user_key: str, *names: str):
    """The file *names*, its folders then its name, below *user_key*'s
    media folder, open to read as a binary file: reached by descriptor,
    following no link, and only a regular file of the account the folder is
    checked against (the account's own where it has one, the hosted guests'
    in their folder, else this process's own) or one with a single name
    (``exec_folders.Folder.open_fd``, :func:`media_folder`).
    Anything else raises FileNotFoundError, as a file that is not there
    does, a folder not handed to its system account yet
    (``exec_folders.NotHandedOver``) among it
    (``test_a_cached_file_in_an_account_not_handed_over_yet_reads_as_not_there_to_the_media_folders_helpers``):
    ``media._open_held`` opens a file a look-up found there
    (``Located.held``), which tells that hand-over when it finds no file
    (``media._cached``, ``media._locate_derived``), a look that cannot be
    made now reading there as handed over (:func:`handed_over`)."""
    from utk_curio.sandbox.isolation import exec_folders

    *folders, name = names
    try:
        with media_folder(user_key, *folders) as folder:
            return folder.open_file(name)
    except (NotADirectoryError, exec_folders.LinkRefused, exec_folders.NotARegularFile,
            PathTraversalError) as refused:
        raise FileNotFoundError(errno.ENOENT, f"no file {'/'.join(names)} in a media folder") from refused


def media_file_beneath(user_key: str, *names: str) -> tuple[Path, Path]:
    """The file *names*, its folders then its name, below *user_key*'s
    media folder, as a read takes it open (``reads.held_file``): ``(path,
    beneath)``, its path and the folder it is opened below, from which each
    folder on the way is reached without following a link. That folder is
    one node code cannot change: ``exec-scratch``, which holds
    every account's work folder, with isolation on, else the folder of the
    accounts' stores. Each name must be a plain name
    (``validate_component``)."""
    from utk_curio.sandbox.isolation import exec_folders

    key = user_key_segment(user_key)
    names = ("media", *(validate_component(name, field="media file") for name in names))
    if isolation_on():
        beneath = Path(exec_folders.scratch_base(_shared_data()))
        return beneath.joinpath(exec_folders.USERS, key, *names), beneath
    beneath = users_base()
    return beneath.joinpath(key, *names), beneath


#: In the shared guest account's media folder: a folder of each hosted
#: guest's own, holding the folders of the runs that serve them
#: (:func:`derived_root`).
VISITORS = "visitors"


def derived_names(visitor: str | None = None, *, kept: str) -> tuple[str, ...]:
    """The folders below a media folder that lead to one run's own folder
    (:func:`derived_root`): ``kept/<kept>``, or, for a run that serves the
    hosted guest *visitor*, ``visitors/<visitor>/kept/<kept>``. *kept* is
    the folder's name (:func:`kept_media_name`); a name of any other shape
    raises ValueError."""
    from utk_curio.sandbox.util.collections import KEPT_MEDIA, KEPT_NAME_RE

    if not isinstance(kept, str) or not KEPT_NAME_RE.match(kept):
        raise ValueError("not the name of a run's folder")
    if visitor:
        return (VISITORS, validate_component(visitor, field="visitor"), KEPT_MEDIA, kept)
    return (KEPT_MEDIA, kept)


def derived_root(user_key: str, visitor: str | None = None, *, kept: str) -> Path:
    """The folder of one run's own, where it writes the files it derives from
    a collection's files, without creating it: ``<media>/kept/<kept>/`` in
    *user_key*'s media folder, or in *visitor*'s own folder in it,
    ``<media>/visitors/<visitor>/kept/<kept>/``, for a run that serves a
    hosted guest, named as ``visitor_copies.visitor_of`` names them, never by
    the sign-in (:func:`derived_names`). A node makes the folder as it writes
    there, so under isolation it is the system account's the node runs as:
    the account's own where it has one, the hosted guests' for a hosted
    guest's folder, and the sandbox's own user's anywhere else."""
    names = derived_names(visitor, kept=kept)
    return media_work_root(user_key).joinpath(*names)


def kept_media_name(session_id: str) -> str:
    """The name of the folder of the run in the session *session_id*
    (:func:`derived_root`): its kept session, or a session made for it alone
    when it keeps none (``node_exec``, ``exec_collections.media_dir_for``). A
    digest of the session, never the session itself, since the URLs of the
    rows the run derives name the folder (``collections.KEPT_NAME_RE``)."""
    return "k" + hashlib.sha256(f"curio-kept-media:{session_id}".encode("utf-8")).hexdigest()[:32]


def forget_kept(user_key: str, names, *, sweep=None) -> None:
    """Remove the runs' folders *names* (:func:`kept_media_name`) in
    *user_key*'s media folder, the account's and each hosted guest's of each
    name, with what the runs derived and the thumbnails drawn of it
    (``media.thumbnail``): no kept output and no saved output names them any
    more, or their run kept none (``runs/kept.py``). Opened, listed and
    removed by *sweep* (``exec_folders.Sweep``, one of its own when none is
    given), by descriptor, following no link (:func:`media_folder`): the
    media folder, the hosted guests' folder (:func:`_homes`), each folder of
    runs' folders, the stores' folder and each collection's folder of
    thumbnails. A folder on the way it cannot open or list, a hosted guest's
    among them, counts in *sweep* and stays as it is, and a run's folder or
    a folder of thumbnails it cannot remove whole counts there too and stays
    as the removal left it (``exec_folders.Sweep.removed``); the removal
    goes on to the next guest and the next collection
    (``test_the_removal_of_runs_folders_goes_on_past_a_hosted_guest_it_cannot_read``,
    ``test_each_removal_counts_a_runs_folder_it_cannot_remove_whole_and_goes_on``).
    The thumbnails of each name go from each collection's folder of
    thumbnails it reads, whether or not its run's folder was read. With a
    sweep of its own, as a failed run's folder goes (``node_exec``,
    ``runs/viewer.py``), the log says how many things it could not read or
    remove, when it could not read or remove all
    (``test_a_runs_folder_removed_with_a_sweep_of_its_own_logs_what_it_could_not_remove``)."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA, KEPT_NAME_RE

    wanted = sorted({name for name in names or () if isinstance(name, str) and KEPT_NAME_RE.match(name)})
    if not wanted:
        return
    key = user_key_segment(user_key)
    own = sweep is None
    sweep = exec_folders.Sweep() if own else sweep
    media = sweep.opened(media_folder, key)
    if media:
        with media, contextlib.closing(_homes(sweep, media)) as homes:
            for home in homes:
                runs = sweep.reached(media, [*home, KEPT_MEDIA])
                if not runs:
                    continue  # no runs' folders there, or a folder not read: the next guest
                with runs:
                    for name in wanted:
                        sweep.removed(runs, name)
    # No stores yet, no thumbnails, or a folder on the way not read: no
    # thumbnails go.
    stores = sweep.opened(exec_folders.open_base, users_base())
    if stores:
        with stores:
            cache = sweep.reached(stores, [key, "media-cache"])
        if cache:
            with cache:
                for dataset in sweep.folder_names(cache):
                    folder = sweep.reached(cache, [dataset])
                    if not folder:
                        continue  # gone, or not read: its thumbnails stay
                    with folder:
                        for name in wanted:
                            sweep.removed(folder, name)
    if own and sweep.unread[0]:
        log.warning("The removal of runs' folders no output names could not read or remove %d folder(s) or "
                    "file(s), and kept what it did not read or remove", sweep.unread[0])


def _accounts(sweep) -> list[str]:
    """The storage keys of the accounts that have a work folder, or with
    isolation off a store, where their media folders are
    (:func:`media_work_root`), sorted: the folders of ``exec-scratch/users``
    (or of the stores' folder), opened and listed by *sweep*
    (``exec_folders.Sweep``), by descriptor. No key when that folder is not
    there or cannot be opened, and only those listed before a listing that
    stops; *sweep* counts what it could not read."""
    from utk_curio.sandbox.isolation import exec_folders

    if isolation_on():
        path = os.path.join(exec_folders.scratch_base(_shared_data()), exec_folders.USERS)
        account = exec_folders.confined_uid()
    else:
        path, account = users_base(), None
    folder = sweep.opened(exec_folders.open_base, path, account=account)
    if not folder:
        return []  # not there, or not opened
    keys = []
    with folder:
        for name in sweep.folder_names(folder):
            try:
                keys.append(user_key_segment(name))
            except ValueError:
                continue  # no account's folder
    return sorted(keys)


def _homes(sweep, media):
    """The folders of the media folder *media*, open by descriptor, that
    hold runs' folders, as their names below it: its own, then each hosted
    guest's (:data:`VISITORS`), given as *sweep* reads the guests' folder,
    one entry at a time (``exec_folders.Sweep.folder_names``). A guests'
    folder it cannot open or list gives the guests it gave until then."""
    yield []
    visitors = sweep.reached(media, [VISITORS])
    if not visitors:
        return
    with visitors:
        for name in sweep.folder_names(visitors):
            yield [VISITORS, name]


def run_folders(*, sweep=None):
    """``(account, names)`` of every run's folder there is, in every
    account's media folder, the hosted guests' among them
    (:func:`derived_root`), for the sweep of those nothing names
    (``kept.sweep_kept_media``): *account* is the storage key of the account
    whose media folder holds it, *names* the folders below that media folder
    that lead to it (:func:`derived_names`). Opened and listed by *sweep*
    (``exec_folders.Sweep``), by descriptor, following no link
    (:func:`media_folder`), so a link where a folder belongs lists nothing
    of what it leads to; each is given as its folder is read, one entry at a
    time. Its caller may remove the folder it was just given (the sweep);
    one a filesystem skips then is found at the next sweep.

    The folder of the accounts' folders, an account's media folder, or a
    folder in it that holds runs' folders (``kept``, the hosted guests'
    folder, one guest's own or its ``kept``), that cannot be opened or
    listed for another reason than that it is not there or is not reached
    without following a link, out of open files or refused among them,
    counts one in *sweep*, and the listing goes on to the next guest and the
    next account, having given the folders it read before, so the sweep
    keeps the rest
    (``test_the_sweep_goes_on_past_an_account_whose_runs_folders_it_cannot_read``,
    ``test_the_sweep_goes_on_past_a_hosted_guest_whose_runs_folders_it_cannot_read``,
    ``test_the_sweep_goes_on_when_the_folder_of_the_accounts_cannot_be_listed``).
    Given no *sweep*, it lists through one of its own and, once it gave all
    it read, raises ``exec_folders.NotReadWhole`` when that sweep could not
    read all: ``carry._holders`` lists them so, as a start that makes the
    files publishing kept fixed copies points the accounts' names of a file
    at its copy and does not make a fixed copy of that file again at the
    next start, so it makes none while an account's runs' folders are not
    known."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA, KEPT_NAME_RE

    own = sweep is None
    sweep = exec_folders.Sweep() if own else sweep
    for account in _accounts(sweep):
        media = sweep.opened(media_folder, account)
        if not media:
            continue  # no media folder, or one not read: what it holds stays for a later sweep
        with media, contextlib.closing(_homes(sweep, media)) as homes:
            for home in homes:
                runs = sweep.reached(media, [*home, KEPT_MEDIA])
                if not runs:
                    continue  # no runs' folders there, or a folder not read: the next guest
                with runs:
                    for name in sweep.folder_names(runs):
                        if KEPT_NAME_RE.match(name):
                            yield account, (*home, KEPT_MEDIA, name)
    if own and sweep.unread[0]:
        raise exec_folders.NotReadWhole(f"{sweep.unread[0]} folder(s) of the runs' folders could not be read")


def forget_gone_runs_thumbnails(*, sweep=None) -> int:
    """Remove the thumbnails of every run's folder that is gone, in every
    account's media cache (``media-cache/<datasetId>/<name>/``,
    ``media.thumbnail``), however it went: the start's drop of the hosted
    guests' folders, a dataflow's delete, a sweep. The stores' folder, each
    store's media cache and each collection's folder of thumbnails are
    opened, listed and removed from by *sweep* (``exec_folders.Sweep``, one
    of its own when none is given), by descriptor, one entry at a time; each
    run's folder is looked up by its name in the account's media folder
    (:func:`_runs_there`), and no folder that holds runs' folders is listed.
    Every thumbnail of an account whose media folder is refused, not reached
    without following a link or not the account's own yet, or whose runs'
    folders it could not all look up, stays: its runs' folders are not known
    to be gone. What it cannot open, list, look up or remove counts in
    *sweep*, and the pass goes on to the next collection and the next
    account
    (``test_the_thumbnails_sweep_goes_on_past_a_run_it_cannot_look_up``).
    Returns how many folders of thumbnails went."""
    from utk_curio.sandbox.isolation import exec_folders

    sweep = exec_folders.Sweep() if sweep is None else sweep
    stores = sweep.opened(exec_folders.open_base, users_base())
    if not stores:
        return 0  # no stores yet, or their folder is not read
    gone = 0
    with stores:
        for key in sweep.folder_names(stores):
            try:
                user_key_segment(key)
            except ValueError:
                continue  # no account's store
            cache = sweep.reached(stores, [key, "media-cache"])
            if not cache:
                continue  # no thumbnails, or their folder is not read
            with cache:
                gone += _forget_gone_in(sweep, key, cache)
    return gone


def _forget_gone_in(sweep, account: str, cache) -> int:
    """Remove from *cache*, the media cache of the account whose storage key
    is *account*, open by descriptor, the thumbnails of each run's folder
    that is gone (:func:`forget_gone_runs_thumbnails`): each collection's
    folder of thumbnails listed by *sweep*, then each of its folders named
    after a run that :func:`_runs_there` does not find removed through it.
    How many went."""
    from utk_curio.sandbox.util.collections import KEPT_NAME_RE

    thumbnails: dict = {}
    for dataset in sweep.folder_names(cache):
        folder = sweep.reached(cache, [dataset])
        if not folder:
            continue  # gone, or not read: its thumbnails stay
        with folder:
            for name in sweep.folder_names(folder):
                if KEPT_NAME_RE.match(name):
                    thumbnails.setdefault(name, []).append(dataset)
    there = _runs_there(sweep, account, set(thumbnails))
    if there is None:
        return 0  # which runs' folders are there is not known: every thumbnail stays
    gone = 0
    for name, datasets in thumbnails.items():
        if name in there:
            continue
        for dataset in datasets:
            folder = sweep.reached(cache, [dataset])
            if not folder:
                continue
            with folder:
                gone += sweep.removed(folder, name)
    return gone


def _runs_there(sweep, account: str, names: set) -> set | None:
    """Those of the runs' folders *names* (:func:`kept_media_name`) that are
    in the media folder of the account whose storage key is *account*, the
    account's own or a hosted guest's (:func:`derived_root`): each looked up
    by its name by *sweep* (``exec_folders.Sweep.status``), by descriptor,
    following no link (:func:`media_folder`). The guests' folders are read
    one entry at a time, and only while a name is not found. None when the
    media folder is refused, not reached without following a link or not
    the account's own yet (``exec_folders.LinkRefused``), and when *sweep*
    could not read a folder on the way to the runs' folders or a look-up of
    one: which are there is not known."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    found: set = set()
    if not names:
        return found
    before = sweep.unread[0]
    media = sweep.opened(media_folder, account)
    if media is exec_folders.GONE:
        return found  # no media folder: none of them is there
    if not media:
        return None
    with media, contextlib.closing(_homes(sweep, media)) as homes:
        for home in homes:
            runs = sweep.reached(media, [*home, KEPT_MEDIA])
            if not runs:
                continue
            with runs:
                for name in names - found:
                    status = sweep.status(runs, name)
                    if status and stat.S_ISDIR(status.st_mode):
                        found.add(name)
            if found == names:
                break
    return None if sweep.unread[0] != before else found


#: The most entries the size or the last write of one run's folder reads
#: (:func:`kept_bytes`, :func:`last_written`): of a folder that holds more,
#: its size is not known, and its last write is the newest time read. A
#: run's folder more than ``exec_folders.DEPTH`` folders deep counts as one
#: that holds more.
RUN_FOLDER_ENTRIES = 100_000


def kept_bytes(user_key: str | None, names) -> int | None:
    """The bytes of the regular files in one run's folder, *names* the
    folders below *user_key*'s media folder that lead to it
    (:func:`derived_names`), every level down: read by descriptor, following
    no link, through a sweep of its own (``exec_folders.Sweep.walked``), so
    a link and what it leads to count nothing. 0 when there is no such
    folder, or none reached without following a link or on the media
    folder's filesystem (``exec_folders.LinkRefused``): the removal of the run's output
    (:func:`forget_kept`) takes away a link where the run's folder belongs,
    alone, and leaves whole a run's folder behind a link on the way or on
    another filesystem, so it frees none of those bytes
    (``test_a_runs_folder_behind_a_link_or_on_another_filesystem_sizes_0_as_its_removal_frees_none_of_it``).
    None when it holds more than
    :data:`RUN_FOLDER_ENTRIES` entries, the most it reads, or a folder more
    than ``exec_folders.DEPTH`` folders deep, and when a folder on the way
    to it, or in it, cannot be opened or listed, or a file in it whose
    details cannot be read, out of open files or refused
    (``test_a_runs_size_is_not_known_when_a_folder_cannot_be_opened_or_listed``,
    ``test_a_runs_size_is_not_known_when_a_files_details_cannot_be_read``):
    ``kept.keep`` counts None as more than ``kept.MAX_KEPT_BYTES``, so a
    viewer's step whose run's folder is not read whole keeps no output
    (``test_a_runs_folder_holding_a_folder_that_cannot_be_listed_counts_past_the_dashboards_budget``).
    0 too in a folder not handed to its system account yet (``exec_folders.NotHandedOver``), read as one
    with no such folder
    (``test_a_cached_file_in_an_account_not_handed_over_yet_reads_as_not_there_to_the_media_folders_helpers``):
    its callers size the folder of a run that ran
    (``node_exec._run_folder_bytes``, ``viewer``), and a run of an account
    whose folder is not handed over stops as its folder is prepared
    (``exec_folders.prepare_account_work``, ``prepare_visitors_work``)."""
    from utk_curio.sandbox.isolation import exec_folders

    names = list(names or ())
    if not user_key or not names:
        return 0
    sweep = exec_folders.Sweep()
    media = sweep.opened(media_folder, user_key)
    if not media:
        return None if sweep.unread[0] else 0  # not read: its size is not known; else none there
    with media:
        folder = sweep.reached(media, names)
    if not folder:
        return None if sweep.unread[0] else 0
    budget = [RUN_FOLDER_ENTRIES]
    total = 0
    with folder:
        for _names, status in sweep.walked(folder, budget=budget, too_deep_spends=True):
            if stat.S_ISREG(status.st_mode):
                total += status.st_size
    return None if budget[0] < 0 or sweep.unread[0] else total


def run_folder_beside(media_dir: str | None) -> str | None:
    """A fresh run's folder beside the run's folder *media_dir*, in the same
    account's or hosted guest's media folder (:func:`derived_root`), for one
    more run of the same caller: each node of a slice that Solve or an agent
    runs (``runner.run_through_node``). *media_dir* itself when it is no
    run's folder, which ``curio_derived_file`` refuses."""
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.util.collections import kept_of

    if not kept_of(media_dir):
        return media_dir
    return str(Path(media_dir).parent / kept_media_name(new_session_id()))


def last_written(account: str, names, *, sweep=None) -> float | None:
    """When anything in the run's folder *names*, one :func:`run_folders`
    lists in the media folder of the account whose storage key is *account*,
    or the folder itself, was last written: a step writes deep in its folder,
    which leaves the folder's own time alone. Read by descriptor from that
    media folder, following no link, through *sweep*
    (``exec_folders.Sweep.walked``, one of its own when none is given), so a
    link and what it leads to count no time. Of a folder that holds more
    than :data:`RUN_FOLDER_ENTRIES` entries, the most it reads, or a folder
    more than ``exec_folders.DEPTH`` folders deep, the newest of the times it
    read and of the folder's own change time, which only moves on:
    a run writes in its folder while it lasts, so the sweep
    (``kept.sweep_kept_media``) takes it days after its run, as any other.
    None when the folder is not there or is not reached without following a
    link; and when it, or a folder on the way to it, cannot be opened, or a
    folder in it cannot be opened or listed, or the details of a file in it
    cannot be read, out of open files or refused, which *sweep* counts: its
    last write is not known, and the sweep keeps the folder
    (``test_the_sweep_keeps_a_runs_folder_whose_last_write_it_cannot_read``)."""
    from utk_curio.sandbox.isolation import exec_folders

    names = tuple(names or ())
    if not names:
        return None
    sweep = exec_folders.Sweep() if sweep is None else sweep
    before = sweep.unread[0]
    media = sweep.opened(media_folder, account)
    if not media:
        return None  # it, or a folder on the way, is not there or not read: its last write is not known
    with media:
        run = sweep.reached(media, list(names))
    if not run:
        return None
    budget = [RUN_FOLDER_ENTRIES]
    own = newest = None
    with run:
        for _names, status in sweep.walked(run, budget=budget, too_deep_spends=True):
            if own is None:
                own = status
            newest = status.st_mtime if newest is None else max(newest, status.st_mtime)
    if own is None or sweep.unread[0] != before:
        return None  # what the walk could not read may hold its newest write
    if budget[0] < 0:
        return max(newest, own.st_ctime)
    return newest


def forget_visitors(user_key: str) -> None:
    """Remove every visitor's own folder in *user_key*'s media folder, with
    the folders of the runs that served them and what those derived: the
    server does when it starts (``visitor_copies.drop_all``). Their
    thumbnails go with the sweep (:func:`forget_gone_runs_thumbnails`). By
    descriptor, following no link (:func:`media_folder`)."""
    media = _open_media(user_key)
    if media is not None:
        with media:
            media.remove(VISITORS)


def forget_run_folder(account: str, names, *, sweep=None) -> bool:
    """Remove the run's folder *names*, one :func:`run_folders` lists in the
    media folder of the account whose storage key is *account*, with
    everything in it, by descriptor from that media folder, following no
    link (:func:`media_folder`), through *sweep* (``exec_folders.Sweep``,
    one of its own when none is given). Whether it is gone: not while it
    stays, which *sweep* counts as what it could not remove, the folder left
    as the removal left it
    (``test_each_removal_counts_a_runs_folder_it_cannot_remove_whole_and_goes_on``),
    nor when the media folder, a folder on the way, the removal or the
    look-up after it meets an error, which *sweep* counts
    (``test_the_sweep_goes_on_past_a_runs_folder_it_cannot_look_up_to_remove``)."""
    from utk_curio.sandbox.isolation import exec_folders

    parts = tuple(names or ())
    if not parts:
        return False
    sweep = exec_folders.Sweep() if sweep is None else sweep
    media = sweep.opened(media_folder, account)
    if not media:
        return False
    with media:
        home = sweep.reached(media, list(parts[:-1]))
    if not home:
        return False
    with home:
        return sweep.removed(home, parts[-1])

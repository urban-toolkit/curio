"""Each account's folders, handed to its system account, and opened to its
invited editors' runs where a saved output names them.

Where each account runs as a system account of its own (``accounts.py``), an
account's folder, ``exec-scratch/users/<key>/``, and everything its runs and
the server made in it belong to that account's uid
(``exec_folders.account_own_folder``). What was made before belongs to the
execution account. Once, as the sandbox starts and before any run,
:func:`hand_over_at_start` hands it over, by descriptor, following no link:

1. What past runs left goes: their folders and pip's in ``exec-scratch``, and
   the execution account's entries at the top of the system's temporary
   folders (``hardening.TEMPORARY_FOLDERS``).
2. What an account's runs made at the top of its folder moves into its
   ``work`` folder, where its runs work now, so their relative paths keep
   working; its media folder stays. The shared guest account's hosted guests'
   folders go, as each start removes them, and what of them cannot go is
   left as it is: it is never handed to the guest account
   (``exec_folders.VISITORS``).
3. Each entry of the execution account is handed to the account, its group
   the account's, with no rights for group or others but those of its media
   folder, the folders on the way to its cached objects and its runs'
   folders, and its cached objects, which its group reads as the server makes
   them (``exec_folders.MEDIA_MODES``). A run's folder stays its own until a
   saved output records it (:func:`open_run_folders`). A link is handed over
   as a link, and a pipe, socket or device goes, as does a copy an earlier
   start stopped writing (step 4).
4. A file of several names whose names are in more than one account's folder
   stays with the account that owns it, or else the lowest-numbered one, and
   each other account's name of it becomes a copy of its own. One with a
   name outside the accounts' folders, as a dataset published before its
   files were kept as fixed copies has, is no account's: each account's name
   becomes a copy, and the file is left to the backend's start, which makes
   the published name a fixed copy (``carry.fixed_copies_at_start``), in
   whichever order the two starts reach it.
5. The account's folder is handed over last, which says it is done.

No run starts before the pass ends: the sandbox serves only then. While it
runs, :data:`PROGRESS` in ``exec-scratch`` says how far it has come, which
the deploy's wait for the stack to serve reads, and each line it says is
added to :data:`LOG` there, which no start empties.

The folder of an account the pass cannot finish stays its earlier owner's,
the execution account's, the server's or another's, and the others go on.
Its runs, and the requests that need its files, are refused until a later
start finishes it: by ``exec_folders.settle_account_folder`` for another
owner's, and by ``exec_folders._account_folder_in`` for the server's own,
which only the pass hands over while :data:`MARK` is not written, unless it
holds nothing: the first run or request that opens such a folder hands it
over. The backend opens to each account's invited
editors the runs' folders its saved outputs record as soon as that account's
folder is its own (:func:`handed_over`, ``media_grants.open_saved_outputs``),
whatever another account's. A folder of ``users`` whose name is no account's
is left as it is, and named in the log. Once every account is done and
nothing past runs left stays, the mark :data:`MARK` says so, and later
starts do nothing; until then each start tries again what is left, and its
log names each account and each entry of past runs that keeps the mark from
being written, and why, and each folder where what past runs left could not
all be listed, read or removed, while the pass goes on past it
(:func:`_remove_leftovers`), and the accounts' folders when they could not
all be listed or read, while the pass goes on with those it read
(:func:`_accounts_to_hand_over`).

With isolation off there is no hand-over, but node code runs in the
sandbox's process, and each DuckDB database it opens spills in a folder of
its own at the top of ``exec-scratch``
(``node_code_environment.NODE_SPILL_FOLDER``), which DuckDB removes as the
database closes. A stop ends the sandbox on its signal before DuckDB
closes, so the folders of the databases still open stay. As the sandbox
starts, before any run, :func:`remove_spill_leftovers` removes those that
processes which ended left.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import stat
import sys
import time
import uuid

from utk_curio.common.node_code_environment import spill_folder_left_behind
from utk_curio.sandbox.isolation import accounts, exec_folders

#: In ``exec-scratch``: written by :func:`hand_over_at_start` once every
#: account's folders are their system accounts' and nothing past runs left
#: stays.
MARK = ".accounts"

#: How the name the work folder is made under, before it takes its own,
#: starts (:func:`_move_into_work`).
WORK_BEING_MADE = ".curio-work-moving-"

#: The folders of an account's media folder (``exec_folders.MEDIA``, the
#: folder of an account's folder that stays where it is) its group passes
#: through, below the account's folder, and where its cached objects are.
_WAY = ((exec_folders.MEDIA,), (exec_folders.MEDIA, "objects"), (exec_folders.MEDIA, "kept"))
_OBJECTS = (exec_folders.MEDIA, "objects")

#: The prefixes of the folders past runs and pip builds used in
#: ``exec-scratch`` (``exec_folders.new_folder``).
PAST_RUNS = ("exec-", "pip-")

#: The most entries below one run's folder one call opens to its group
#: (:func:`open_run_folders`), those open already costing nothing
#: (:func:`_open_below`), as ``media_dirs.RUN_FOLDER_ENTRIES`` bounds a walk
#: of one.
RUN_FOLDER_ENTRIES = 100_000

#: The most entries of past runs that could not be removed one start's log
#: names, a line each (:func:`_tell`).
NAMED = 20

#: In ``exec-scratch``: how far the start's pass has come, one line, while
#: it runs (:meth:`_Pass.tick`): written as it starts, written again as it
#: goes once :data:`PROGRESS_EVERY` seconds have gone by since it last was,
#: and removed as it ends. The deploy's wait for the stack to serve reads it
#: (``.github/workflows/deploy.yml``).
PROGRESS = ".accounts-progress"

#: In ``exec-scratch``: every line the start's passes said, each progress
#: line among them, each pass's after those of the passes before; no start
#: empties it.
LOG = ".accounts.log"

#: How long, in seconds, the pass goes before it writes :data:`PROGRESS`
#: again and says how far it has come: it looks between the entries it
#: reads, walks, moves, removes, copies or hands over, between the parts of
#: a copy, and between the lines that name the accounts it left
#: (:meth:`_Pass.tick`), and writes once this long has gone by since it last
#: did.
PROGRESS_EVERY = 30.0

#: How the name a copy is written under, beside the name it replaces,
#: before it takes it, starts (:func:`_copy_over`).
COPY_BEING_MADE = ".curio-copy-"

_READ = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_REWRITE = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_ADD = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_CHUNK = 1024 * 1024


def _say(line) -> None:
    print(f"[accounts] {line}", file=sys.stderr, flush=True)


class _Pass:
    """What one start's pass did and left, for its log, and how far it has
    come while it runs. Each line it tells goes to *say* and is added to
    :data:`LOG` in *base*, ``exec-scratch`` open by descriptor, where
    :data:`PROGRESS` says how far it has come (:meth:`tick`); *clock* tells
    the seconds."""

    def __init__(self, base, say, clock=time.monotonic):
        self.accounts = 0
        self.entries = 0
        self.copies = 0
        self.copied_bytes = 0
        self.copying = 0
        self.removed = 0
        self.not_removed = []
        self.not_read = []
        #: How many things the listing of the accounts' folders could not
        #: read (:func:`_accounts_to_hand_over`).
        self.accounts_not_read = 0
        self.left = {}
        self.other_names = []
        self.to_walk = None
        self.walked = 0
        self._base = base
        self._say = say
        self._clock = clock
        self.started = clock()
        self._ticked = None

    def seconds(self) -> float:
        """How long the pass has run, in seconds."""
        return self._clock() - self.started

    def tell(self, line) -> None:
        """Say *line*, and add it to :data:`LOG`."""
        self._say(line)
        self.log(line)

    def log(self, line) -> None:
        """Add *line* to :data:`LOG`, after what is there, with the time: a
        log that is a link, or that cannot be written, takes nothing."""
        stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        try:
            fd = os.open(LOG, _ADD, 0o600, dir_fd=self._base.fd)
        except OSError:
            return  # a link, or no room: the line goes to *say* alone
        try:
            os.write(fd, f"{stamp} {line}\n".encode("utf-8"))
        except OSError:
            pass  # no room: the line goes to *say* alone
        finally:
            os.close(fd)

    def tick(self, *, now=False) -> None:
        """Tell how far the pass has come (:meth:`progress`) and write it in
        :data:`PROGRESS`, under a name of its own and then renamed over it,
        when :data:`PROGRESS_EVERY` seconds have gone by since it last did,
        or *now*. The pass calls it before each entry and each account's
        folder it reads, walks, moves, removes, copies or hands over, every
        level down, between the parts of a copy, and before each line that
        names an account it left."""
        at = self._clock()
        if not now and self._ticked is not None and at - self._ticked < PROGRESS_EVERY:
            return
        self._ticked = at
        line = self.progress()
        self.tell(line)
        partial = f"{PROGRESS}.new"
        try:
            fd = os.open(partial, _REWRITE, 0o600, dir_fd=self._base.fd)
            try:
                os.write(fd, f"{line}\n".encode("utf-8"))
            finally:
                os.close(fd)
            os.replace(partial, PROGRESS, src_dir_fd=self._base.fd, dst_dir_fd=self._base.fd)
        except OSError:
            pass  # a link, or no room: what was there stays, and the log has the line

    def progress(self) -> str:
        """How far the pass has come, in one line: the accounts walked of
        those it hands over, the entries handed over, and the bytes
        copied."""
        if self.to_walk is None:
            walked = "the accounts not counted yet"
        else:
            walked = f"{self.walked} of {self.to_walk} account(s) walked"
        return (
            f"handing the accounts' folders over, {self.seconds():.0f} s so far: {walked}, "
            f"{self.entries} entries handed over, {self.copies} copies ({self.copied_bytes + self.copying} bytes "
            f"copied), {self.removed} entries left by past runs removed"
        )

    def end(self) -> None:
        """Remove :data:`PROGRESS`, as the pass ends."""
        for name in (PROGRESS, f"{PROGRESS}.new"):
            with contextlib.suppress(OSError):  # not there, or it stays until the next pass writes it
                os.unlink(name, dir_fd=self._base.fd)


def hand_over_at_start(shared_data_dir, *, execution, temporary_folders=(), say=None) -> bool:
    """Hand each account's folders in ``exec-scratch``, beside the shared
    data folder *shared_data_dir*, to its system account, once, as the module
    says. *execution* is ``(uid, gid)`` of the execution account, whose
    entries are handed over; *temporary_folders* are the system's temporary
    folders whose top entries of it go. Each line for the log goes to *say*,
    standard error by default, and to :data:`LOG`, which no start empties;
    while the pass runs, :data:`PROGRESS` says how far it has come. Whether
    the pass is over for good, every account done and nothing past runs
    left staying: the mark :data:`MARK` is there."""
    if not exec_folders.BY_DESCRIPTOR:
        return False
    execution_uid = execution[0]
    scratch = exec_folders.scratch_base(shared_data_dir)
    with exec_folders.open_base(scratch, account=execution_uid) as base:
        if base.stat_entry(MARK) is not None:
            return True
        done = _Pass(base, say or _say)
        try:
            return _the_pass(base, scratch, execution_uid, temporary_folders, done)
        except Exception as error:
            done.log(f"the hand-over stopped: {type(error).__name__}: {error}; the next start tries again")
            raise
        finally:
            done.end()


def _the_pass(base, scratch, execution_uid, temporary_folders, done: _Pass) -> bool:
    """The pass :func:`hand_over_at_start` makes in ``exec-scratch``, *base*,
    at the path *scratch*, counted in *done*: whether it wrote the mark."""
    done.tick(now=True)
    _remove_leftovers(base, execution_uid, temporary_folders, done)
    with exec_folders.users_folder(scratch, account=execution_uid) as users:
        todo = _accounts_to_hand_over(users, execution_uid, done)
        ready = []
        for uid, key in todo:
            done.tick()
            try:
                with users.child(key) as folder:
                    _move_into_work(folder, uid, done)
                    if key == accounts.GUEST_KEY:
                        _remove_visitors(folder, done)
                ready.append((uid, key))
            except OSError as error:
                done.left[key] = _words(error)
        done.to_walk = len(ready)
        shared = {}
        walked = []
        for uid, key in ready:
            try:
                with users.child(key) as folder:
                    _hand_over_tree(folder, (), uid, execution_uid, shared, key, done)
                walked.append((uid, key))
            except OSError as error:
                done.left[key] = _words(error)
            done.walked += 1
            done.tick()
        _settle_shared_files(users, shared, execution_uid, done)
        for uid, key in walked:
            done.tick()
            if key in done.left:
                continue
            try:
                with users.child(key) as folder:
                    _hand_over_folder(folder, uid, execution_uid, exec_folders.ACCOUNT_FOLDER_MODE)
                done.accounts += 1
            except OSError as error:
                done.left[key] = _words(error)
    finished = not done.left and not done.not_removed and not done.not_read and not done.accounts_not_read
    if finished:
        _write_mark(base, done)
    _tell(scratch, done)
    return finished


def _remove_leftovers(base, execution_uid, temporary_folders, done: _Pass) -> None:
    """Remove the folders of past runs and pip builds of the execution
    account in ``exec-scratch``, *base*, and its entries at the top of each
    of *temporary_folders*, by descriptor: no run is held as the sandbox
    starts, and where each account runs as a system account of its own no
    process runs as the execution account itself (``accounts.py``). Each
    folder is opened, listed and gone through by a sweep of its own
    (``exec_folders.Sweep``), which goes on past what it cannot open, list,
    read or remove: a folder where it counted any is put in the pass's
    ``not_read``, which keeps :data:`MARK` from being written, and the next
    start tries it again
    (``test_a_start_goes_on_past_a_temporary_folder_it_cannot_list_and_is_not_over``).
    A temporary folder that is not there is left out and counts nothing."""
    sweep = exec_folders.Sweep()
    _remove_entries_of(base, execution_uid, done, prefixes=PAST_RUNS, sweep=sweep)
    if sweep.unread[0]:
        done.not_read.append(base.path)
    for path in temporary_folders:
        sweep = exec_folders.Sweep()
        folder = sweep.opened(exec_folders.open_base, path)
        if folder:
            with folder:
                _remove_entries_of(folder, execution_uid, done, sweep=sweep)
        if sweep.unread[0]:
            done.not_read.append(path)


def _remove_entries_of(folder, owner, done: _Pass, *, prefixes=None, sweep) -> None:
    """Remove each entry of *folder* that *owner* owns, of those whose names
    start with *prefixes* when it is given, through *sweep*
    (``exec_folders.Sweep``), and put in the pass's ``not_removed`` each that
    stays with no error, with why (:func:`_why_it_stays`), rather than in the
    sweep's count (``Sweep.removed``'s *stays*). Its names are read whole
    before any goes, so no removal makes the listing skip one. What the
    sweep cannot list or read, or meets an error removing, it counts, and
    the pass goes on to the next entry. The pass *done* tells how far it has
    come between the entries it reads, and between those it removes inside
    each folder it removes."""
    with contextlib.closing(sweep.listed(folder)) as listing:
        names = sorted(entry.name for entry in listing)
    for name in names:
        done.tick()
        if prefixes is not None and not name.startswith(prefixes):
            continue
        status = sweep.status(folder, name)
        if not status or status.st_uid != owner:
            continue  # gone since it was listed, not read now (counted), or another owner's
        stays = []
        if sweep.removed(folder, name, each=done.tick, stays=stays):
            done.removed += 1
        elif stays:  # it stays with no error: named with why, not counted
            why = _why_it_stays(folder, name)
            if why is None:
                done.removed += 1
            else:
                done.not_removed.append((folder.at(name), why))


def _why_it_stays(folder, name) -> str | None:
    """Why the entry *name* of *folder* is still there once
    ``exec_folders.Folder.remove`` has emptied it, in the log's words: what
    removing it once more says, and for a folder that still holds something,
    that a removal goes no deeper than ``exec_folders.DEPTH`` folders and
    never into another filesystem, or what reading its status says. None
    when it is gone now."""
    try:
        status = folder.stat_entry(name)
    except OSError as error:
        return error.strerror or str(error)
    if status is None:
        return None
    try:
        if stat.S_ISDIR(status.st_mode):
            os.rmdir(name, dir_fd=folder.fd)
        else:
            os.unlink(name, dir_fd=folder.fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno in (errno.ENOTEMPTY, errno.EEXIST):
            return (f"it holds what could not be removed: a removal goes no deeper than {exec_folders.DEPTH} "
                    "folders, and never into another filesystem")
        return error.strerror or str(error)
    return None


def remove_spill_leftovers(shared_data_dir, *, say=None) -> None:
    """With isolation off, as the sandbox starts and before any run, remove
    from ``exec-scratch``, beside the shared data folder *shared_data_dir*,
    each folder that node code's DuckDB spilled in and a process which ended
    left (``node_code_environment.spill_folder_left_behind``): by
    descriptor, following no link, each that this process's account owns,
    through a sweep of its own (``exec_folders.Sweep``), which goes on past
    what it cannot read or remove. Where the platform has no
    descriptor-relative calls (Windows), by path instead, following no link
    and no junction, with no owner to compare (which folders are this
    account's there is :func:`_spill_leftovers_removed_by_path`'s rule),
    counted in the same sweep. A folder of a running process stays: another sandbox
    started beside this one, or a process that runs node code itself, can
    use the same ``exec-scratch``. How many folders it removed, and how many
    things it could not read or remove, go to *say*, standard error by
    default, a line each; the next start tries those again."""
    say = say or _sandbox_says
    scratch = exec_folders.scratch_base(shared_data_dir)
    sweep = exec_folders.Sweep()
    removed = 0
    if not exec_folders.BY_DESCRIPTOR:
        removed = _spill_leftovers_removed_by_path(scratch, sweep.unread)
    else:
        base = sweep.opened(exec_folders.open_base, scratch)
        if base:
            with base:
                removed = _spill_leftovers_removed(base, sweep)
    if removed:
        say(f"removed {removed} folder(s) node code's DuckDB spilled in, left by processes that ended, from {scratch}")
    if sweep.unread[0]:
        say(f"{sweep.unread[0]} thing(s) in {scratch} could not be read or removed while the folders processes "
            "that ended left were removed; the next start tries again")


def _sandbox_says(line) -> None:
    print(f"[sandbox] {line}", file=sys.stderr, flush=True)


def _spill_leftovers_removed(base, sweep) -> int:
    """How many folders :func:`remove_spill_leftovers` removed from
    ``exec-scratch``, *base*, through *sweep* (``exec_folders.Sweep``): its
    names are read whole before any goes, and each folder of this process's
    account that a process which ended left is removed with everything in
    it. What the sweep cannot read or remove it counts, and it goes on."""
    with contextlib.closing(sweep.listed(base)) as listing:
        names = sorted(entry.name for entry in listing if spill_folder_left_behind(entry.name))
    removed = 0
    for name in names:
        status = sweep.status(base, name)
        if not status or status.st_uid != os.geteuid() or not stat.S_ISDIR(status.st_mode):
            continue  # gone since it was listed, not read now (counted), not this account's, or no folder
        if sweep.removed(base, name):
            removed += 1
    return removed


def _spill_leftovers_removed_by_path(scratch, unread) -> int:
    """How many folders :func:`remove_spill_leftovers` removed from
    ``exec-scratch``, at the path *scratch*, where the platform has no
    descriptor-relative calls (Windows), by path. Its names are read whole
    before any goes. Each that ``spill_folder_left_behind`` accepts and that
    is a real folder (:func:`_real_folder`) is removed with everything in it
    (:func:`_empty_by_path`); a link, a junction, or anything else of such a
    name stays as it is.

    Which folders are this account's is the process's to say there, not an
    owner's: Windows gives Python no owner of a file to compare with this
    process's account (``os.lstat``'s ``st_uid`` is 0), and node code runs
    in the sandbox's own process, as the account that started it. A folder a
    running process named stays, whoever's that process is, and one a
    process that ended named goes as far as this account may remove it.

    What cannot be read or removed counts one in *unread*, a list of one
    number, as a sweep counts it (``exec_folders.Sweep``), once for each
    folder that stays, whatever in it stays, a file something still holds
    (``PermissionError``) among it; and the start goes on."""
    try:
        with os.scandir(scratch) as listing:
            names = sorted(entry.name for entry in listing if spill_folder_left_behind(entry.name))
    except (FileNotFoundError, NotADirectoryError):
        return 0  # no exec-scratch there: nothing to remove
    except OSError:
        unread[0] += 1
        return 0  # it cannot be listed: the next start tries again
    removed = 0
    for name in names:
        path = os.path.join(scratch, name)
        try:
            if not _real_folder(path):
                continue  # a link, a junction, or no folder: left as it is
        except (FileNotFoundError, NotADirectoryError):
            continue  # gone since it was listed
        except OSError:
            unread[0] += 1
            continue  # its status cannot be read
        with contextlib.suppress(OSError):  # what stays is looked up below
            _empty_by_path(path, 1)
            os.rmdir(path)
        try:
            os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            removed += 1
            continue
        except OSError:
            pass  # it cannot be looked up: counted as what stays
        unread[0] += 1
    return removed


def _real_folder(path) -> bool:
    """Whether *path* is a folder itself, by its own status (``os.lstat``):
    not a link, and not a junction (``os.path.isjunction``) or any other
    reparse point, a volume's mount point among them, which Windows reads as
    a folder that leads elsewhere. Raises what reading its status raises."""
    status = os.lstat(path)
    return (
        stat.S_ISDIR(status.st_mode)
        and not getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and not os.path.isjunction(path)
    )


def _empty_by_path(path, depth) -> None:
    """Remove what the real folder *path*, *depth* folders below
    ``exec-scratch``, holds, by path, as far as it can: its names read
    whole, each entry by its own status (:func:`_real_folder`), a real
    folder emptied the same way and then removed, down to
    ``exec_folders.DEPTH`` folders below ``exec-scratch`` as a walk by
    descriptor goes, and anything else, a file, a link or a junction,
    removed as it is (``os.unlink``, which removes a link or a junction
    itself, never what it leads to). What cannot be read or removed stays,
    and the folders that hold it with it. Raises what listing *path*
    raises."""
    with os.scandir(path) as listing:
        names = [entry.name for entry in listing]
    for name in names:
        inner = os.path.join(path, name)
        with contextlib.suppress(OSError):  # it stays, as the rest is removed
            if not _real_folder(inner):
                os.unlink(inner)
            elif depth < exec_folders.DEPTH:
                _empty_by_path(inner, depth + 1)
                os.rmdir(inner)


def _accounts_to_hand_over(users, execution_uid, done: _Pass) -> list:
    """``(uid, key)`` of each account whose folder in *users* is not its
    system account's yet, by uid: the execution account's, or this
    process's. A folder of any other owner is left, and so is one whose name
    names no account. *users* is listed, and each folder's status read,
    through a sweep of its own (``exec_folders.Sweep``), which goes on past
    what it cannot list or read: how many things it counted goes in the
    pass's ``accounts_not_read``, which keeps :data:`MARK` from being
    written, and the next start reads them again
    (``test_a_start_goes_on_past_the_accounts_folders_it_cannot_list_or_read_and_is_not_over``).
    The pass *done* tells how far it has come between the folders it
    reads."""
    sweep = exec_folders.Sweep()
    with contextlib.closing(sweep.folder_names(users)) as listing:
        names = sorted(listing)
    todo = []
    for name in names:
        done.tick()
        try:
            uid = accounts.uid_of(name)
        except accounts.NotAnAccount:
            done.other_names.append(name)
            continue
        status = sweep.status(users, name)
        if not status or status.st_uid == uid:
            continue  # gone, not read now (counted), or the account's already
        if status.st_uid not in (execution_uid, os.geteuid()):
            done.left[name] = f"its folder belongs to uid {status.st_uid}"
            continue
        todo.append((uid, name))
    done.accounts_not_read += sweep.unread[0]
    return sorted(todo)


def _move_into_work(account, uid, done: _Pass) -> None:
    """Move every entry of the account's folder *account* but its media
    folder into its ``work`` folder, made for it under a name of its own
    that starts with :data:`WORK_BEING_MADE`, or the one an earlier start
    stopped in, and then given its name, by renames in the one filesystem:
    a ``work`` of this process's or of the account says an earlier pass did
    it, and one of the execution account's is one the account's runs made,
    which moves in too, as does an entry of theirs whose name starts so. The
    pass *done* tells how far it has come between the entries it reads."""
    here = os.geteuid()
    status = account.stat_entry(exec_folders.WORK)
    if status is not None and stat.S_ISDIR(status.st_mode) and status.st_uid in (here, uid):
        return
    being_made = _work_being_made(account, here, done)
    if being_made is None:
        being_made = f"{WORK_BEING_MADE}{uuid.uuid4().hex}"
        os.mkdir(being_made, 0o700, dir_fd=account.fd)
    with account.child(being_made, owner=None, group=None) as work:
        if work.opened is None or work.opened.st_uid != here:
            raise exec_folders.LinkRefused(errno.EPERM, f"{work.path} is not this process's folder")
        for entry in account.entries():
            done.tick()
            name = entry.name
            if name == being_made or (name == exec_folders.MEDIA and entry.is_dir(follow_symlinks=False)):
                continue
            if work.stat_entry(name) is not None:
                raise FileExistsError(errno.EEXIST, f"{work.at(name)} is there already")
            account.rename_entry(name, work, name)
    account.rename_entry(being_made, account, exec_folders.WORK)


def _work_being_made(account, here, done: _Pass):
    """The name of the folder of the account's folder *account* an earlier
    start began its work folder in: this process's own, *here*, whose name
    starts with :data:`WORK_BEING_MADE`. None when there is none. The pass
    *done* tells how far it has come between the entries it reads."""
    for entry in account.entries():
        done.tick()
        if not entry.name.startswith(WORK_BEING_MADE):
            continue
        try:
            status = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue  # gone since it was listed
        if stat.S_ISDIR(status.st_mode) and status.st_uid == here:
            return entry.name
    return None


def _remove_visitors(account, done: _Pass) -> None:
    """Remove the hosted guests' folders of the shared guest account's media
    folder, by descriptor, as each start does. The pass *done* tells how far
    it has come between the entries it removes."""
    try:
        media = account.child(exec_folders.MEDIA)
    except (FileNotFoundError, exec_folders.LinkRefused):
        return  # no media folder, or none reached without following a link
    with media:
        media.remove(exec_folders.VISITORS, each=done.tick)


def _hand_over_tree(folder, names, uid, execution_uid, shared, key, done: _Pass) -> None:
    """Hand over what *folder*, the folder *names* below the account's own,
    holds, every level down, each entry as it is read (the module's step 3),
    each counted in the pass *done* as it is handed over, and put in
    *shared* each file of several names of the execution account, and each
    file of another account of the range, for :func:`_settle_shared_files`.
    A copy an earlier start stopped writing before it took its name
    (:data:`COPY_BEING_MADE`, this process's own) goes. A folder more than
    ``exec_folders.DEPTH`` deep, or on another filesystem, is left as it
    is."""
    with contextlib.closing(folder.scan()) as listing:
        for entry in listing:
            done.tick()
            name = entry.name
            below = (*names, name)
            if key == accounts.GUEST_KEY and below == (exec_folders.MEDIA, exec_folders.VISITORS):
                continue  # the hosted guests' own: what of it was not removed stays as it is
            try:
                status = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue  # gone since it was listed
            if stat.S_ISDIR(status.st_mode):
                try:
                    inner = folder.child(name, owner=None, group=None)
                except (FileNotFoundError, exec_folders.LinkRefused):
                    continue  # gone, too deep, or on another filesystem: left as it is
                with inner:
                    done.entries += _hand_over_folder_below(inner, below, uid, execution_uid)
                    _hand_over_tree(inner, below, uid, execution_uid, shared, key, done)
            elif stat.S_ISREG(status.st_mode):
                if name.startswith(COPY_BEING_MADE) and status.st_uid == os.geteuid():
                    with contextlib.suppress(FileNotFoundError):  # gone since it was listed
                        os.unlink(name, dir_fd=folder.fd)
                elif status.st_uid == execution_uid and status.st_nlink == 1:
                    done.entries += _hand_over_file(folder, name, status, uid, _file_mode(below, status))
                elif status.st_uid == execution_uid or (accounts.in_range(status.st_uid) and status.st_uid != uid):
                    shared.setdefault((status.st_dev, status.st_ino), []).append((uid, key, below, status))
                elif status.st_uid == uid:
                    done.entries += _hand_over_file(folder, name, status, uid, _file_mode(below, status))
            elif stat.S_ISLNK(status.st_mode):
                if status.st_uid == execution_uid:
                    os.chown(name, uid, uid, dir_fd=folder.fd, follow_symlinks=False)
                    done.entries += 1
            elif status.st_uid == execution_uid:
                os.unlink(name, dir_fd=folder.fd)


def _hand_over_folder_below(inner, names, uid, execution_uid) -> int:
    """Hand the folder *inner*, *names* below the account's own, to the
    account when it is the execution account's, the account's, or one of
    this process's on the way to the media folder's (:data:`_WAY`) or the
    work folder; 1 when it did."""
    owner = inner.opened.st_uid if inner.opened is not None else None
    structural = names in _WAY or names == (exec_folders.WORK,)
    if owner not in (execution_uid, uid) and not (structural and owner == os.geteuid()):
        return 0
    _hand_over_folder(inner, uid, execution_uid, _folder_mode(names, inner.opened))
    return 1


def _folder_mode(names, status) -> int:
    if names == (exec_folders.WORK,):
        return 0o700
    if names in _WAY or names[:2] == _OBJECTS:
        return exec_folders.MEDIA_MODES[0]
    return stat.S_IMODE(status.st_mode) & 0o700


def _file_mode(names, status) -> int:
    if names[:2] == _OBJECTS:
        return exec_folders.MEDIA_MODES[1]
    return stat.S_IMODE(status.st_mode) & 0o700


def _hand_over_folder(folder, uid, execution_uid, mode) -> None:
    """Make the folder *folder*, open by descriptor, the account *uid*'s,
    its group too, at *mode*: one of the execution account's, the
    account's, or this process's; any other owner raises
    ``exec_folders.LinkRefused``."""
    status = os.fstat(folder.fd)
    if status.st_uid not in (execution_uid, uid, os.geteuid()):
        raise exec_folders.LinkRefused(errno.EPERM, f"{folder.path} belongs to uid {status.st_uid}")
    if (status.st_uid, status.st_gid) != (uid, uid):
        os.fchown(folder.fd, uid, uid)
    if stat.S_IMODE(status.st_mode) != mode:
        os.fchmod(folder.fd, mode)


def _hand_over_file(folder, name, status, uid, mode) -> int:
    """Make the file *name* of *folder*, of the status *status* as it was
    listed, the account *uid*'s, its group too, at *mode*, through a
    descriptor of it: nothing when it is no longer that file. 1 when it
    did."""
    fd = os.open(name, _READ, dir_fd=folder.fd)
    try:
        now = os.fstat(fd)
        if (now.st_dev, now.st_ino) != (status.st_dev, status.st_ino) or not stat.S_ISREG(now.st_mode):
            return 0  # another file since it was listed: left as it is
        if (now.st_uid, now.st_gid) != (uid, uid):
            os.fchown(fd, uid, uid)
        if stat.S_IMODE(now.st_mode) != mode:
            os.fchmod(fd, mode)
        return 1
    finally:
        os.close(fd)


def _settle_shared_files(users, shared, execution_uid, done: _Pass) -> None:
    """Settle each file of *shared* (the module's step 4): with every name in
    one account's folder, it is handed to that account; else the account of
    the range that owns it, or the lowest-numbered of those whose folders
    name it, keeps it, and each other account's name becomes a copy of its
    own. A file of the execution account with a name outside the accounts'
    folders, such as one a dataset published before its files were kept as
    fixed copies still names (``datasets/install/carry.py``,
    ``fixed_copies_at_start``), is kept by none: each account's name becomes
    a copy, and the file stays as it is for that start's pass. A name no
    longer of that file is left. An account one of whose names could not be
    settled is left for the next start."""
    for (dev, ino), names in sorted(shared.items(), key=lambda item: item[0]):
        owner = names[0][3].st_uid
        named_elsewhere = owner == execution_uid and max(status.st_nlink for *_, status in names) > len(names)
        if named_elsewhere:
            keeper = None
        elif accounts.in_range(owner):
            keeper = owner
        else:
            keeper = min(uid for uid, _key, _below, _status in names)
        mode = 0
        for uid, _key, below, status in names:
            if uid == keeper:
                mode |= _file_mode(below, status)
        kept = False
        for uid, key, below, status in sorted(names, key=lambda name: name[:3]):
            if key in done.left:
                continue
            done.tick()
            try:
                with _parent_of(users, key, below) as parent:
                    if uid == keeper and owner == execution_uid:
                        if not kept:
                            kept = _hand_over_file(parent, below[-1], status, uid, mode) == 1
                    elif uid != keeper:
                        done.copied_bytes += _copy_over(
                            parent, below[-1], (dev, ino), uid, _file_mode(below, status), done,
                        )
                        done.copies += 1
            except OSError as error:
                done.left[key] = _words(error)


@contextlib.contextmanager
def _parent_of(users, key, below):
    """The folder that holds the entry *below* of the account *key*'s
    folder in *users*, open by descriptor, following no link."""
    with users.child(key, owner=None, group=None) as account:
        with account.reach(below[:-1]) as parent:
            yield parent


def _copy_over(parent, name, inode, uid, mode, done: _Pass) -> int:
    """Replace the name *name* of *parent*, while it is of the file *inode*
    (``(dev, ino)``), by a copy of that file of the account *uid*'s own, at
    *mode*: written beside it under a name of its own that starts with
    :data:`COPY_BEING_MADE`, then renamed over it, the bytes it has written
    so far in the pass *done*'s progress as it goes. How many bytes it
    copied."""
    fd = os.open(name, _READ, dir_fd=parent.fd)
    temporary = f"{COPY_BEING_MADE}{uuid.uuid4().hex}"
    made = False
    try:
        status = os.fstat(fd)
        if (status.st_dev, status.st_ino) != inode or not stat.S_ISREG(status.st_mode):
            return 0  # no longer that file
        out = os.open(temporary, _NEW, 0o600, dir_fd=parent.fd)
        made = True
        copied = 0
        try:
            while True:
                chunk = os.read(fd, _CHUNK)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    written = os.write(out, view)
                    view = view[written:]
                copied += len(chunk)
                done.copying = copied
                done.tick()
            os.fchown(out, uid, uid)
            os.fchmod(out, mode)
        finally:
            os.close(out)
        now = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
        if (now.st_dev, now.st_ino) != inode:
            return 0  # no longer that file
        os.replace(temporary, name, src_dir_fd=parent.fd, dst_dir_fd=parent.fd)
        made = False
        return copied
    finally:
        done.copying = 0
        os.close(fd)
        if made:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=parent.fd)


def _write_mark(base, done: _Pass) -> None:
    """Write :data:`MARK` in *base*, this process's own and only its, with
    what the pass did."""
    fd = os.open(MARK, _NEW, 0o600, dir_fd=base.fd)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump({"accounts": done.accounts, "entries": done.entries, "copies": done.copies,
                   "copied_bytes": done.copied_bytes, "removed": done.removed}, handle)
        handle.write("\n")


def handed_over(shared_data_dir, key, uid, *, sweep=None, links=None):
    """Whether the folder of the account *key* beside the shared data folder
    *shared_data_dir* waits for no hand-over: True when it is the account's
    system account *uid*'s, which the start's pass makes it last, once all
    it holds is handed over, or when no folder has its name; False while it
    is another owner's, and while a link, or anything else that is not a
    folder, is where it belongs, which is no folder handed over: with
    *links*, a list, its path then goes there, so the look names it, opens
    nothing through it and holds no look for it (``media_grants._look``,
    ``test_an_accounts_folder_that_is_a_link_is_named_once_and_nothing_is_opened_through_it``).
    Read by descriptor, following no link, and changing nothing, through
    *sweep* (``exec_folders.Sweep``, one of its own when none is given):
    ``exec_folders.NOT_READ`` when its status, or a folder on the way to it,
    cannot be read now, which the sweep counts but for a link on the way,
    never read as another owner's
    (``test_an_account_whose_folders_owner_cannot_be_read_waits_in_words_that_say_so``)."""
    sweep = exec_folders.Sweep() if sweep is None else sweep
    base = sweep.opened(exec_folders.open_base, exec_folders.scratch_base(shared_data_dir))
    if not base:
        return True if base is exec_folders.GONE else base  # gone: no folder of the accounts' yet, nothing waits
    with base:
        users = sweep.reached(base, [exec_folders.USERS])
    if not users:
        return True if users is exec_folders.GONE else users
    with users:
        status = sweep.status(users, key)
    if not status:
        return True if status is exec_folders.GONE else status
    if not stat.S_ISDIR(status.st_mode):
        if links is not None:
            links.append(users.at(key))
        return False
    return status.st_uid == uid


def _words(error: OSError) -> str:
    if error.filename:
        return f"{error.strerror or error}: {error.filename}"
    return error.strerror or str(error)


def _tell(scratch, done: _Pass) -> None:
    """Tell what the pass *done* in ``exec-scratch``, at the path *scratch*,
    did and left (:meth:`_Pass.tell`): each account it left and each entry
    of past runs it could not remove, with why, at most :data:`NAMED` of
    those, each folder where what past runs left could not all be read or
    removed, whether the accounts' folders could not all be listed or read
    (:func:`_accounts_to_hand_over`), and what keeps :data:`MARK` from being
    written. It tells how far
    it has come (:meth:`_Pass.tick`) before each line that names an account
    it left."""
    for key, why in sorted(done.left.items()):
        done.tick()
        done.tell(
            f"the folder of the account {key} in {scratch} was not handed to its system account ({why}); "
            "its runs are refused until a start hands it over, unless it is the server's own and holds "
            "nothing, when the first run or request that opens it hands it over"
        )
    if done.other_names:
        shown = ", ".join(done.other_names[:20])
        more = f" and {len(done.other_names) - 20} more" if len(done.other_names) > 20 else ""
        done.tell(f"folders in {scratch}/users that name no account are left as they are: {shown}{more}")
    for path, why in done.not_removed[:NAMED]:
        done.tell(f"{path}, left by a past run, could not be removed ({why})")
    if len(done.not_removed) > NAMED:
        done.tell(f"{len(done.not_removed) - NAMED} more entries left by past runs could not be removed")
    for path in done.not_read:
        done.tell(
            f"what past runs left in {path} could not all be read or removed: the folder, or an entry in it, "
            "could not be opened, listed, read or removed now"
        )
    if done.accounts_not_read:
        done.tell(
            f"the accounts' folders in {scratch}/users could not all be listed or read now "
            f"({done.accounts_not_read} not read): the accounts it did not read wait for the next start, and the "
            "others go on"
        )
    holding = []
    if done.left:
        holding.append(f"{len(done.left)} account(s) not handed over")
    if done.not_removed:
        holding.append(f"{len(done.not_removed)} entr(ies) left by past runs not removed")
    if done.not_read:
        holding.append(f"{len(done.not_read)} folder(s) where what past runs left could not all be read or removed")
    if done.accounts_not_read:
        holding.append("the accounts' folders not all listed or read")
    if holding:
        done.tell(
            f"the hand-over is not over: {' and '.join(holding)}; each start tries them again, and writes "
            f"{scratch}/{MARK} once none is left"
        )
    done.tell(
        f"handed {done.accounts} account(s)' folders to their system accounts in {done.seconds():.1f} s: "
        f"{done.entries} entries, {done.copies} copies of files several accounts named "
        f"({done.copied_bytes} bytes), {done.removed} folder(s) and file(s) of past runs removed"
    )


# -- the folders a saved output records ------------------------------------


def open_run_folders(shared_data_dir, key, uid, names, *, most=RUN_FOLDER_ENTRIES, sweep=None) -> int | None:
    """Open the runs' folders *names* (``media/kept/<name>``) of the account
    *key*, whose system account is *uid*, to its group, which the runs of
    the editors it invited carry, as a saved output records them: each of
    their folders and the folders on the way, ``media`` and ``media/kept``,
    at ``exec_folders.MEDIA_MODES``' folders' mode, and each regular file of
    the account's at its files' mode, the group the account's; by
    descriptor, following no link, opening at most *most* entries below
    each, where an entry already open, the account's with its group and its
    mode, costs nothing (:func:`_open_below`). A folder or a file of another
    owner, a fixed copy among them, a link and anything else is left as it
    is, and so is a folder that is not there.

    Each open, listing and change goes through *sweep*
    (``exec_folders.Sweep``, one of its own when none is given): a run's
    folder, or a folder or a file in it, that it cannot open, list or change
    is left as it is and counted in the sweep's ``unread``, and it goes on to
    the next (``test_a_look_goes_on_past_a_runs_folder_it_cannot_open``). So
    is the rest of a run's folder once it opened *most* entries below it,
    which a later call opens, past those this one opened
    (``test_a_runs_folder_larger_than_one_look_opens_is_opened_over_two_looks``),
    and a folder in one that no walk takes, deeper than
    ``exec_folders.DEPTH`` or on another filesystem: what it did not open is
    counted, so the look's account waits
    (``test_a_look_that_cannot_open_a_whole_runs_folder_leaves_its_account_waiting``),
    and for such a folder, which no later call opens either, it waits at
    every look.
    How many entries it opened; None when the account's folder is there but
    could not be opened, which the sweep counts but for a link there or a
    folder not handed over yet."""
    from utk_curio.sandbox.util.collections import KEPT_MEDIA, KEPT_NAME_RE

    wanted = sorted({name for name in names or () if isinstance(name, str) and KEPT_NAME_RE.match(name)})
    if not wanted:
        return 0
    sweep = exec_folders.Sweep() if sweep is None else sweep
    account = sweep.opened(exec_folders.account_own_folder, shared_data_dir, key, uid)
    if not account:
        return 0 if account is exec_folders.GONE else None  # gone: no run of the account kept a folder
    with account:
        media = sweep.reached(account, [exec_folders.MEDIA])
    if not media:
        return 0
    with media:
        opened = int(sweep.grouped(media.fd, uid, exec_folders.MEDIA_MODES[0]))
        kept = sweep.reached(media, [KEPT_MEDIA])
    if not kept:
        return opened
    with kept:
        opened += sweep.grouped(kept.fd, uid, exec_folders.MEDIA_MODES[0])
        for name in wanted:
            run = sweep.reached(kept, [name])
            if not run:
                continue  # not there, a link, or one it cannot open, which the sweep counts
            with run:
                opened += sweep.grouped(run.fd, uid, exec_folders.MEDIA_MODES[0])
                budget = [most]
                opened += _open_below(sweep, run, uid, budget)
                if budget[0] < 0:
                    sweep.unread[0] += 1  # more entries than it opens: the rest stay as they are, counted
    return opened


def _open_below(sweep, folder, uid, budget) -> int:
    """Open each folder below *folder*, every level down, and each regular
    file of the account *uid*'s there, as :func:`open_run_folders` says,
    through *sweep*, one entry at a time (``exec_folders.Sweep.statuses``).
    *budget*, a list of one number, counts the entries it opens: one its
    status shows open already, the account's with its group and its mode,
    costs nothing, so a later call opens what an earlier one left. Once it
    is spent, below zero, it opens no more. A folder no walk takes, which
    the sweep does not count, is counted here, as it is not opened, by this
    call or any later one. How many it opened."""
    opened = 0
    with contextlib.closing(sweep.statuses(folder)) as listing:
        for name, status in listing:
            if budget[0] < 0:
                break  # spent below: no more opened
            if stat.S_ISDIR(status.st_mode):
                if _to_open(status, uid, exec_folders.MEDIA_MODES[0]) and not _spend(budget):
                    break
                before = sweep.unread[0]
                inner = sweep.reached(folder, [name])
                if inner is exec_folders.NOT_READ and sweep.unread[0] == before:
                    sweep.unread[0] += 1  # too deep, or on another filesystem: not opened, counted
                if not inner:
                    continue  # gone since it was listed, or not opened, which is counted
                with inner:
                    opened += sweep.grouped(inner.fd, uid, exec_folders.MEDIA_MODES[0])
                    opened += _open_below(sweep, inner, uid, budget)
            elif stat.S_ISREG(status.st_mode) and status.st_uid == uid:
                if not _to_open(status, uid, exec_folders.MEDIA_MODES[1]):
                    continue  # open already: costs nothing
                if not _spend(budget):
                    break
                opened += _open_file(sweep, folder, name, uid)
    return opened


def _to_open(status, uid, mode) -> bool:
    """Whether the entry whose status is *status* is the account *uid*'s
    and lacks its group or *mode*: one :func:`_open_below` opens."""
    return status.st_uid == uid and (status.st_gid != uid or stat.S_IMODE(status.st_mode) != mode)


def _spend(budget) -> bool:
    """Spend one entry of *budget*, a list of one number: whether one was
    left. When none was, it is set below zero, spent."""
    if budget[0] <= 0:
        budget[0] = -1
        return False
    budget[0] -= 1
    return True


def _open_file(sweep, folder, name, uid) -> int:
    """Open the regular file *name* of *folder*, the account *uid*'s, as
    :func:`open_run_folders` says, through *sweep*: 1 when it changed it."""
    handle = sweep.held(folder, name)
    if not handle:
        return 0  # gone since it was listed, or not opened, which the sweep counts
    with handle:
        return int(sweep.grouped(handle.fileno(), uid, exec_folders.MEDIA_MODES[1]))

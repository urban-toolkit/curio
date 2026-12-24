"""The system account each of Curio's accounts runs its node code as.

Where accounts apply, every process that runs node code, a pip build or a
read for one of Curio's accounts runs as a system account of its own: a
number from a fixed range, its group the same number, with no entry in the
system's list of users. The backend and the sandbox take every number from
here.

==============================  =============================================
uid, and gid                    whose
==============================  =============================================
2,000,000                       the shared guest account (key ``guest``)
2,000,000 + n                   the account whose user id is n (key ``"n"``)
18,777,215 (:data:`NO_ACCOUNT`)  a pip build or a read no account asked for
18,777,216 (:data:`VISITORS`)    every hosted guest's runs and reads (:func:`visitors`)
18,777,217 to 35,554,431        kept for hosted guests' runs
==============================  =============================================

Every hosted guest, a guest of a Curio started with ``--deploy``, signs in to
the shared guest account. Their runs run as :data:`VISITORS`, all of them,
apart from the account's own runs, an example's dashboard's steps, which run
as the account; the backend says which run is a hosted guest's
(``exec_collections.visitors_run``). So do the reads made for them, which
name the hosted guests' account by :data:`VISITORS_KEY`, so they open what
those runs wrote.

Accounts apply where node code runs forked with an execution account
(``CURIO_EXEC_USER``, looked up by name) and the server can switch accounts.
The execution account stays what turns them on, and its group stays on
every run of node code and every read (:func:`groups_for`,
:func:`no_account`), so what an operator opened to that group stays open to
node code; no process runs as the execution account itself. A pip build and
the import check after it carry no group at all: each runs as the uid of the
account it is for, or as :data:`NO_ACCOUNT` for one no account asked for
(``pip_runner._pip_bounds``).

A process with no entry in the list of users is given HOME, TMPDIR, USER and
LOGNAME (:func:`run_environment`): libraries ask for them.

Standard library only: the backend, the sandbox and the zygote import it.
"""

from __future__ import annotations

import os

#: The uid of the shared guest account, and the first of the range.
BASE = 2_000_000

#: The storage key of the shared guest account.
GUEST_KEY = "guest"

#: The largest user id that has a uid of its own.
LAST_USER_ID = 16_777_214

#: The uid of a pip build or a read that no account asked for.
NO_ACCOUNT = BASE + LAST_USER_ID + 1

#: The uid every hosted guest's run switches to (:func:`visitors`).
VISITORS = NO_ACCOUNT + 1

#: The last uid of the range, the hosted guests' part included.
LAST = 35_554_431

#: The most accounts whose files one run reads besides its own: those of
#: the dataflow's owner, for a run of an editor she invited, and of the
#: members whose files its inputs name (``supervisor.library_keys``).
MAX_OWNERS = 4


class NotAnAccount(ValueError):
    """A storage key that names no account of the range."""


def uid_of(key) -> int:
    """The uid of the account whose storage key is *key*: ``guest``, or a
    user id from 1 to :data:`LAST_USER_ID` written as Curio writes it, in
    plain digits with no leading zero. Anything else raises
    :class:`NotAnAccount`."""
    if key == GUEST_KEY:
        return BASE
    if (not isinstance(key, str) or not 0 < len(key) <= len(str(LAST_USER_ID))
            or not key.isascii() or not key.isdigit() or key != str(int(key))):
        raise NotAnAccount(f"not an account's storage key: {key!r}")
    number = int(key)
    if not 1 <= number <= LAST_USER_ID:
        raise NotAnAccount(f"not an account's storage key: {key!r}")
    return BASE + number


def in_range(uid) -> bool:
    """Whether *uid*, a number, is one of the range's."""
    return isinstance(uid, int) and not isinstance(uid, bool) and BASE <= uid <= LAST


def execution_account() -> tuple[int, int] | None:
    """``(uid, gid)`` of the execution account ``CURIO_EXEC_USER`` names,
    looked up by name; None when none is named or the system has no account
    of that name."""
    name = (os.environ.get("CURIO_EXEC_USER") or "").strip()
    if not name:
        return None
    try:
        import pwd

        entry = pwd.getpwnam(name)
    except (ImportError, KeyError):
        return None
    return entry.pw_uid, entry.pw_gid


def groups_for(key, owners=(), *, execution_gid) -> list[int]:
    """The groups a run of the account *key* carries besides its own: the
    execution account's group, *execution_gid*, then the group of each of
    *owners*, the accounts whose files the run reads by name (the dataflow
    owner's, for a run of an editor she invited), at most
    :data:`MAX_OWNERS`. Its own key, a key that names no account and a
    repeat are left out."""
    groups = [execution_gid]
    for owner in owners or ():
        if owner == key:
            continue
        try:
            gid = uid_of(owner)
        except NotAnAccount:
            continue
        if gid not in groups:
            groups.append(gid)
        if len(groups) > MAX_OWNERS:
            break
    return groups


def identity(key, owners=(), *, execution_gid) -> dict:
    """What a run of the account *key* switches to: ``{"uid", "gid",
    "groups"}`` (:func:`uid_of`, :func:`groups_for`). A key that names no
    account raises :class:`NotAnAccount`."""
    uid = uid_of(key)
    return {"uid": uid, "gid": uid, "groups": groups_for(key, owners, execution_gid=execution_gid)}


def no_account(*, execution_gid) -> dict:
    """What a read no account asked for switches to: :data:`NO_ACCOUNT`,
    with the execution account's group. A pip build no account asked for
    runs as :data:`NO_ACCOUNT` too, with no group (``pip_runner._pip_bounds``)."""
    return {"uid": NO_ACCOUNT, "gid": NO_ACCOUNT, "groups": [execution_gid]}


def visitors(*, execution_gid) -> dict:
    """What a hosted guest's run, or a read made for one, switches to:
    :data:`VISITORS`, with the execution account's group and the shared
    guest account's, whose files it reads by name as an invited editor's run
    reads its owner's (:func:`groups_for`)."""
    return {"uid": VISITORS, "gid": VISITORS, "groups": [execution_gid, BASE]}


def hosted_guests_run(mark, key) -> bool:
    """Whether a run is a hosted guest's, which runs as :data:`VISITORS`
    (:func:`visitors`): the backend marks it so (*mark*, the ``visitor`` of
    the body ``/exec`` or ``/execJs`` is sent, which counts only when it is
    exactly ``True``), and it is a run of the shared guest account
    (:data:`GUEST_KEY`, *key*). Any other run is its own account's."""
    return mark is True and key == GUEST_KEY


def refusal(given, *, execution) -> str | None:
    """Why a run may not switch to *given*, an identity as :func:`identity`
    makes one, in words; None when it may. *execution* is ``(uid, gid)`` of
    the execution account. Its uid must be of the range and not the
    execution account's, its gid the same number, and each of its groups the
    execution account's group or one of the range, at most
    :data:`MAX_OWNERS` besides that group."""
    if not isinstance(given, dict):
        return "the run names no account to run as"
    uid, gid, groups = given.get("uid"), given.get("gid"), given.get("groups")
    if not in_range(uid):
        return f"the run's uid {uid!r} is not one of the accounts' range"
    if uid == execution[0]:
        return f"the run's uid {uid!r} is the execution account's"
    if gid != uid:
        return f"the run's gid {gid!r} is not its uid {uid}"
    if not isinstance(groups, list) or len(groups) > MAX_OWNERS + 1:
        return "the run's groups are not a list of the accounts' groups"
    for group in groups:
        if group != execution[1] and not in_range(group):
            return f"the run's group {group!r} is neither the execution account's nor one of the accounts' range"
    return None


def user_name(uid) -> str:
    """The name a run of *uid* goes by in USER and LOGNAME."""
    return f"curio-{uid}"


def run_environment(uid, folder) -> dict:
    """The variables a process of *uid* runs with: HOME and TMPDIR, the run's
    own folder *folder*, and USER and LOGNAME (:func:`user_name`)."""
    folder = os.fspath(folder)
    name = user_name(uid)
    return {"HOME": folder, "TMPDIR": folder, "USER": name, "LOGNAME": name}


#: The header the backend names the account a read of the sandbox is made
#: for in: its key, then the key of each account whose files it reads for
#: it, as a node run of the same request names them, separated by commas.
ACCOUNT_HEADER = "X-Curio-Account"

#: The key a read the backend makes for a hosted guest names in
#: :data:`ACCOUNT_HEADER`: the hosted guests' own account, whose runs made
#: what it reads (:func:`visitors`, ``exec_collections.read_account``). It
#: names no account's folder, and no run names it.
VISITORS_KEY = "visitors"


def header_of(key, owners=()) -> str:
    """The value of :data:`ACCOUNT_HEADER` for a read of the account *key*
    that reads the files of the accounts *owners* too."""
    return ",".join([str(key), *(str(owner) for owner in owners)])


def read_for(value) -> tuple:
    """``(key, owners)``, what the value *value* of :data:`ACCOUNT_HEADER`
    names: the account a read is made for and the accounts whose files it
    reads for it; ``(None, [])`` for a read that names none."""
    keys = [key.strip() for key in str(value or "").split(",") if key.strip()]
    return (keys[0], keys[1:]) if keys else (None, [])

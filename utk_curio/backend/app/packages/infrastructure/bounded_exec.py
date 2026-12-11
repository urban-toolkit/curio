"""Start a bounded child without running Python between fork and exec.

``subprocess``'s ``preexec_fn`` runs in the forked child before exec, and that
child is a copy of a process with other threads. A lock one of them held at the
fork stays held in the child for good, so the child never reaches exec and the
parent waits on it forever. CI showed exactly that: an invocation that never
returned, whose child was still a copy of pytest parked on a futex.

So the child execs a fresh interpreter straight away, through subprocess's own C
fork/exec path. That interpreter has one thread. It sets the rlimits, switches
to the account it is given when asked and started as uid 0, then execs the real
command, so the command still starts bounded.

The switch is checked: the command starts only once ``getresuid``,
``getresgid`` and ``getgroups`` show the account's uid and gid and no
supplementary group. A switch that fails, does not take, or names uid or gid 0
ends the interpreter with exit 126 and one line on stderr, and the command
never starts. So does a limit it cannot set before a switch: a command that
runs as another account starts with every limit it is given or not at all.
Without a switch each limit is set where it can be.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence

from utk_curio.common import json_text

#: Run as ``python -I -S -c _TRAMPOLINE <spec json> <argv...>``.
_TRAMPOLINE = r"""
import json, os, resource, sys
spec = json.loads(sys.argv[1])
drop = spec.get("drop")
switching = bool(drop) and os.getuid() == 0
for key, value in spec.get("rlimits", []):
    try:
        resource.setrlimit(key, (value, value))
    except (ValueError, OSError) as exc:
        if switching:
            name = next((n for n in sorted(dir(resource)) if n.startswith("RLIMIT_")
                         and getattr(resource, n) == key), str(key))
            sys.stderr.write(
                "Curio did not start the command: it could not set its limit %s to %s (%s)\n"
                % (name, value, getattr(exc, "strerror", None) or exc)
            )
            os._exit(126)
if switching:
    uid, gid = drop
    try:
        if uid == 0 or gid == 0:
            raise OSError("a command never switches to uid 0 or gid 0")
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
        took = (os.getresuid(), os.getresgid(), os.getgroups())
        if took != ((uid, uid, uid), (gid, gid, gid), []):
            raise OSError("the switch did not take: uids %s, gids %s, groups %s" % took)
    except Exception as exc:
        sys.stderr.write(
            "Curio did not start the command: it could not switch to its account, uid %s and gid %s (%s)\n"
            % (uid, gid, getattr(exc, "strerror", None) or exc)
        )
        os._exit(126)
argv = sys.argv[2:]
try:
    os.execvp(argv[0], argv)
except OSError as exc:
    sys.stderr.write("cannot start %s: %s\n" % (argv[0], exc.strerror))
    os._exit(127)
"""

_PREFIX = ("-I", "-S", "-c", _TRAMPOLINE)


def bounded_argv(argv: Sequence[str], bounds: Mapping) -> list[str]:
    """*argv*, run under *bounds* once the child has exec'd.

    *bounds* holds ``rlimits``, a list of ``[resource.RLIMIT_*, value]`` set as
    both soft and hard limit, and optionally ``drop``, ``[uid, gid]`` to become
    when the child starts as uid 0. Limits are set first: as uid 0 they can be
    raised as well as lowered, and after the drop only lowered. A drop that
    fails, does not take, or names uid or gid 0, or a limit that cannot be
    set before a drop, ends the child with exit 126 and one line on stderr
    before *argv* starts. Without a drop a limit that cannot be set is left
    as it is.
    """
    spec = {"rlimits": [[int(key), int(value)] for key, value in bounds.get("rlimits", [])]}
    drop = bounds.get("drop")
    if drop is not None:
        spec["drop"] = [int(drop[0]), int(drop[1])]
    return [sys.executable, *_PREFIX, json.dumps(spec), *argv]


def bounds_of(argv: Sequence[str]) -> dict | None:
    """The bounds a :func:`bounded_argv` command carries, or ``None``."""
    argv = list(argv)
    if tuple(argv[1:5]) != _PREFIX or len(argv) < 7:
        return None
    return json_text.loads(argv[5])


def command_of(argv: Sequence[str]) -> list[str]:
    """The command a :func:`bounded_argv` command runs (*argv* itself otherwise)."""
    argv = list(argv)
    return argv[6:] if bounds_of(argv) is not None else argv

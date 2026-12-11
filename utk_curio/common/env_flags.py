"""The rule the backend's settings read a flag of the environment by
(``config._env_flag``), and the launcher, the backend and the sandbox's
reads read ``CURIO_TESTING`` by. Every other reader of a flag in Curio's
Python, in ``utk_curio/``, ``scripts/`` and ``curio.py``, reads it by this
rule too: the launcher's (``cli/``, ``main.py``), the servers' reloader
switch, the sandbox's check of a hosted launch
(``sandbox/app/auth.hosted_mode``,
``sandbox/isolation/mode.mode_from_environment``), the agents' text under
``--dev``, a package build's policy, the skills' evaluations and the test
rigs'. A search of the code finds any reader that does not, a test of a
flag's truth or presence among them, a flag named through a value too
(``backend/tests/_support/flag_readers.py``), but for the flags of other
programs, read by their word (``WERKZEUG_RUN_MAIN``, ``GITHUB_ACTIONS``),
the package backend's worker entry, which has no Curio to import, the e2e
trace, which takes ``full`` too, and the checks of variables Curio no
longer reads, which ask only whether one is set. A reader in JavaScript or
a shell script is not Python, and the search reads none.

A flag is on when its variable holds a word of :data:`YES`, and off when it
holds one of :data:`NO`, whatever its case and the spaces around it; a
variable that is not set, or that holds another word, leaves the flag at its
default (:func:`flag`). ``CURIO_TESTING`` declares a test rig by that rule
(:func:`testing`): the launcher's start (``cli/environment._is_testing``),
the backend's settings (``config._is_testing``) and the folders the
sandbox's reads take a file from (``sandbox/reads.read_folders``) ask it, so
all three agree on each word it may hold.
"""
from __future__ import annotations

import os
from typing import Mapping

#: The words that turn a flag on, whatever their case.
YES = frozenset({"1", "true", "yes", "on"})
#: The words that turn a flag off, whatever their case.
NO = frozenset({"0", "false", "no", "off"})


def flag(name: str, default: bool = False, env: Mapping | None = None) -> bool:
    """Whether the flag the environment's variable *name* holds is on: True
    for a word of :data:`YES`, False for one of :data:`NO`, whatever its
    case and the spaces around it, and *default* for a variable that is not
    set or that holds another word. *env* is the environment it reads,
    ``os.environ`` when None."""
    raw = (os.environ if env is None else env).get(name)
    if raw is None:
        return default
    value = str(raw).strip().lower()
    if value in YES:
        return True
    if value in NO:
        return False
    return default


def testing() -> bool:
    """Whether this process is a test rig's: ``CURIO_TESTING``, which
    ``--testing`` sets, read by :func:`flag`, off by default."""
    return flag("CURIO_TESTING")

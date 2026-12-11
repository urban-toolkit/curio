"""The rule the backend's settings read a flag of the environment by
(``config._env_flag``), and the launcher, the backend and the sandbox's
reads read ``CURIO_TESTING`` by. The launcher's skip of the dependency
install (``cli/dependencies._skip_dep_install``), the sandbox's check of a
hosted launch (``sandbox/app/auth.hosted_mode``,
``sandbox/isolation/mode.mode_from_environment``), the opt-in of a live
evaluation (``agents/evaluation/live.require_opt_in``) and the e2e helpers'
flags (``test_frontend/utils/environment.env_flag``) read theirs by it too.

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

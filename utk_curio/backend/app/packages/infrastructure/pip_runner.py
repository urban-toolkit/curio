"""Per-package Python dependency installation via ``pip``.

A package's ``manifest.dependencies.python`` declares the libraries the
package's behavior hooks need at runtime. The catalog install flow calls
:func:`install_python_deps` after copying the package files; a package's
removal (``application/prune.py``) uninstalls from this interpreter only
libraries Curio's pip installed into it (:func:`installed_here`) that
nothing else still asks for.

Design choices:

- **Runs synchronously** in the install request. A heavy first-time
  install of ``torch`` can take many minutes, but the v1 UX is "blocks
  the Install button until done." Async-with-job-progress is the future
  upgrade, not the current contract.
- **Uses ``sys.executable -m pip``** so the install lands in whichever
  interpreter the Curio backend is running under (conda env or venv).
- **Idempotent.** Deps already present at a matching version are detected
  with ``importlib.metadata`` and skipped — repeat installs of the same
  package are essentially no-ops. Note that metadata presence is not
  importability: see :func:`import_failure`.
- **Takes back only what it put in.** :func:`install_python_deps` notes each
  library it installs that this interpreter did not hold, and a removal
  uninstalls nothing else. What the interpreter held before is left alone:
  Curio's requirements, the image's torch, the shipped catalog's libraries
  the launcher installs, and the user's own. Package manifests name several
  of those too, so a manifest is no evidence that Curio put a library here.
  The record is a file of pip's folder, by interpreter and Curio's version,
  which every backend process reads and writes and a restart of that
  version keeps, so a removal any of them serves, after such a restart too,
  takes back what another's pip installed. Another version of Curio starts
  it anew: its requirements, or a new image's, may hold a library the
  record names, which then stays. A new image of the same version, under
  the same ``sys.prefix``, reads what was noted before it.
- **The image's libraries win in an account's tree.** Under isolation an
  account's node libraries are a ``--target`` tree its nodes import in front
  of this interpreter, the image's. ``--target`` ignores what this
  interpreter holds, so an install into such a tree (*in_front*) resolves
  with the tree in front of this interpreter, as node code imports them, and
  puts into the tree only what neither holds at a version the requirements
  accept: a package's ``torch>=2.6`` keeps the image's CUDA torch.
- **pip runs as the account it installs for.** Where each account's node
  code runs as a system account of its own, pip's runs into an account's
  trees, and the checks of them, run as that account's, in a block for it
  (:func:`for_account`), with a HOME and TMPDIR of their own, under the
  limit on that account's processes its runs share (:func:`_pip_bounds`).
- **One run at a time per environment.** A pip run that changes this
  interpreter, or a ``--target`` tree, holds that environment's lock across
  threads and backend processes (:func:`_one_run_into`), and an install
  decides what to install inside it, after any run another process made. A
  change of a tree that is no pip run, a wipe or a removal, holds the same
  lock (:func:`holding_tree`).
- **Captures pip's stderr/stdout** so failures surface in the install
  response with enough context to debug, not an opaque 500.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from importlib.metadata import PackageNotFoundError, version as installed_version
from typing import Callable, Iterable, Mapping, Optional

import utk_curio
from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.common import node_code_environment

from .bounded_exec import bounded_argv

log = logging.getLogger(__name__)

#: Hard cap on one import probe. Generous enough for a slow cold import of a
#: large library, short enough that a hung extension cannot stall a page load.
_IMPORT_PROBE_TIMEOUT = 60

# Hard cap on a single pip invocation. Torch on a cold conda env without
# a wheel cache can take ~10 minutes on a moderate connection — 30 minutes
# is generous but not infinite.
_PIP_TIMEOUT_SECONDS = 30 * 60

#: Forbids building from source, so pip only unpacks wheels and no ``setup.py``
#: runs (#309). Gating decides who may install; this decides what the install is
#: allowed to execute, which gating cannot touch: ``pip install`` is a
#: subprocess of the backend, outside the sandbox's isolation, so an sdist's
#: build script runs with no seccomp filter and no memory limit, under the
#: limits and as the account :func:`_pip_bounds` gives it, whatever
#: ``CURIO_ISOLATION`` says.
WHEEL_ONLY_ARG = "--only-binary=:all:"

#: pip's wording when nothing installable was found. A wheel-only attempt that
#: fails this way is the case the fallback exists for; any other failure is a
#: real one and is not retried.
_NO_DISTRIBUTION_MARKERS = (
    "could not find a version that satisfies",
    "no matching distribution found",
)

#: What the sdist build, if it happens, is bounded by. Deliberately not seccomp:
#: pip needs network and fork, so a syscall filter would have to allow exactly
#: what an attacker wants anyway. This is a uid and rlimit boundary and is worth
#: describing as one rather than as a sandbox.
_BUILD_CPU_SECONDS = 30 * 60
_BUILD_MAX_FILE_BYTES = 8 * 1024 * 1024 * 1024


def _resolve_exec_uid(user):
    """uid for the configured execution user, or None when not applicable."""
    if not user:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_uid
    except (ImportError, KeyError):
        return None


def _resolve_exec_gid(user):
    """gid for the configured execution user, or None when not applicable."""
    if not user:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_gid
    except (ImportError, KeyError):
        return None


class _Block:
    """A block of :func:`for_account`: *key*, the storage key of the account
    its runs are for, and *home*, the folder their HOME and TMPDIR name, made
    at the first run that needs it (:func:`_home_of_the_block`)."""

    __slots__ = ("key", "home")

    def __init__(self, key):
        self.key = key
        self.home = None


#: The block pip's runs, and the checks of a tree after them, are made in on
#: this thread (:func:`for_account`); None outside any.
_FOR_ACCOUNT: contextvars.ContextVar = contextvars.ContextVar("curio_pip_for_account", default=None)

#: True in the block of :func:`checks_must_answer` on this thread.
_MUST_ANSWER: contextvars.ContextVar = contextvars.ContextVar("curio_pip_checks_must_answer", default=False)

#: :func:`_pip_bounds`' account when none is given: the one of the block
#: it runs in (:func:`for_account`).
_THE_BLOCKS = object()


def _system_account_of(account: Optional[str]) -> Optional[int]:
    """The system account pip runs as for *account*, a storage key, where
    each account runs as a system account of its own: node code runs
    confined (``exec_folders.confined_uid``), as the backend's media folders
    decide it (``media_dirs.account_uid_of``). Its uid
    (``accounts.uid_of``), or ``accounts.NO_ACCOUNT`` for a run no account
    asked for or whose key names none, as a read that names no account runs.
    None anywhere else."""
    from utk_curio.sandbox.isolation import accounts, exec_folders

    if exec_folders.confined_uid() is None:
        return None
    try:
        return accounts.uid_of(account)
    except accounts.NotAnAccount:
        return accounts.NO_ACCOUNT


def _account_processes() -> int:
    """How many processes and threads the runs of one account may have at
    once, together: the ``nproc`` of the sandbox's runs
    (``runner.IsolationConfig``, ``CURIO_EXEC_NPROC``), the limit an
    isolated child of the account and its JavaScript run's Node start
    under too."""
    from utk_curio.sandbox.isolation import runner as sandbox_runner

    return int(sandbox_runner.IsolationConfig.from_environment().limits["nproc"])


def _pip_bounds(account=_THE_BLOCKS) -> dict | None:
    """The limits a pip run starts under, and the account it drops to.

    Returns ``None`` off POSIX, where there are no rlimits and no uid to drop to.

    Where each account runs as a system account of its own
    (:func:`_system_account_of`), a run for *account*, the storage key of the
    account it is for (by default the one of its block, :func:`for_account`),
    drops to that account's, with no other group, under the limit on that
    account's processes, which its runs share (:func:`_account_processes`),
    set before the drop as Node's exec wrapper sets it. Anywhere else it
    drops to the execution account where one is configured.

    A local launch configures no execution user, which is not a failure: there
    is no lesser account to become, and refusing to install without one would
    break every local run. The limits still apply.
    """
    if os.name != "posix":
        return None

    import resource

    if account is _THE_BLOCKS:
        block = _FOR_ACCOUNT.get()
        account = block.key if block is not None else None
    bounds: dict = {"rlimits": [
        [resource.RLIMIT_CPU, _BUILD_CPU_SECONDS],
        [resource.RLIMIT_FSIZE, _BUILD_MAX_FILE_BYTES],
    ]}
    uid = _system_account_of(account)
    if uid is not None:
        bounds["rlimits"].append([resource.RLIMIT_NPROC, _account_processes()])
        bounds["drop"] = [uid, uid]
        return bounds
    user = (os.environ.get("CURIO_EXEC_USER") or "").strip()
    uid = _resolve_exec_uid(user)
    gid = _resolve_exec_gid(user)
    if uid is not None and gid is not None:
        bounds["drop"] = [uid, gid]
    return bounds


def _bounded(cmd: list[str]) -> list[str]:
    """*cmd*, hardened: bounded, and unprivileged where an execution user exists.

    Applied after exec by :mod:`bounded_exec` rather than in a ``preexec_fn``,
    which can deadlock the forked child of a threaded process before exec.
    """
    bounds = _pip_bounds()
    return bounded_argv(cmd, bounds) if bounds is not None else list(cmd)


def _node_code_env() -> dict[str, str] | None:
    """Where node code runs confined
    (``exec_folders.confined_uid``), node code's environment
    (``node_code_environment.for_node_code``), which pip and the check after
    it start with there; None anywhere else, where they start with this
    process's own.

    Where they run as the system account of an account
    (:func:`_home_of_the_block`), HOME and TMPDIR are a folder of theirs,
    and USER and LOGNAME name that account (``accounts.run_environment``);
    pip keeps no cache there, as it keeps none where its HOME is not its own
    to write."""
    from utk_curio.sandbox.isolation import accounts, exec_folders

    if exec_folders.confined_uid() is None:
        return None
    env = node_code_environment.for_node_code(os.environ)
    home = _home_of_the_block()
    if home is not None:
        env.update(accounts.run_environment(home[0], home[1]))
        env["PIP_NO_CACHE_DIR"] = "1"
    return env


def _home_of_the_block() -> Optional[tuple[int, str]]:
    """``(uid, folder)``: the system account pip's runs in this thread's
    block run as (:func:`for_account`), where they run as one that is not
    this process's (:func:`_pip_account`), and the folder their HOME and
    TMPDIR name: a new folder of that account's (``exec_folders.pip_folder``),
    never the one pip installs into, made at the block's first run and
    removed when the block ends. None anywhere else."""
    block = _FOR_ACCOUNT.get()
    if block is None or _system_account_of(block.key) is None:
        return None
    drop = _pip_account(block.key)
    if drop is None:
        return None
    if block.home is None:
        folder, block.home = _pip_folder(drop[0], drop[1])
        folder.close()
    return drop[0], block.home


def _pip_folder(owner: int, group: int):
    """``(folder, path)``: a new folder of pip's for the account *owner* and
    *group* (``exec_folders.pip_folder``). One that cannot be made, as where
    a folder on the way to it is one node code could change, is a pip that
    cannot run: :class:`PipInstallError`, which says why."""
    from utk_curio.sandbox.isolation import exec_folders

    from .backend_runtime import shared_data_dir

    try:
        return exec_folders.pip_folder(shared_data_dir(), owner=owner, group=group)
    except OSError as exc:
        raise PipInstallError(f"pip's own folder could not be made: {exc}") from exc


def _as_node_code(cmd: list[str], *, in_front: str | None = None,
                  pip: bool = True) -> tuple[list[str], dict[str, str] | None]:
    """How *cmd* starts: its arguments, and its environment, None for this
    process's own. *cmd* is a run of pip into a tree or, with *pip* False,
    the import check after it; *in_front* is a tree that goes first on its
    ``PYTHONPATH``.

    Where node code runs confined (``exec_folders.confined_uid``), each
    starts as the system account of the account it is for
    (:func:`_system_account_of`), with no other group, under limits on its
    CPU time, on the size of a file it writes and on the processes of that
    account, which the account's runs share (:func:`_pip_bounds`), with node
    code's environment (:func:`_node_code_env`); no seccomp filter and no
    memory limit apply to it. Anywhere else pip starts under the limits on
    CPU time and file size, as the execution account where one is configured
    and this process can switch to it, and the import check under none, each
    with this process's environment."""
    node_env = _node_code_env()
    args = _bounded(cmd) if pip or node_env is not None else list(cmd)
    if in_front is None:
        return args, node_env
    env = dict(os.environ) if node_env is None else node_env
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{in_front}{os.pathsep}{existing}" if existing else str(in_front)
    return args, env


def _pip_account(account=_THE_BLOCKS) -> tuple[int, int] | None:
    """``(uid, gid)`` of the account pip runs as for *account* when it is
    not this process's: the account :func:`_bounded` drops to, which
    ``bounded_exec`` does only from root. None when pip runs as this process."""
    if os.name != "posix" or os.getuid() != 0:
        return None
    drop = (_pip_bounds(account) or {}).get("drop")
    return (int(drop[0]), int(drop[1])) if drop else None


@contextlib.contextmanager
def for_account(user_key: Optional[str]):
    """pip's runs into a tree, and the checks of a tree, that this block
    makes on this thread are for the account whose storage key is
    *user_key*. Where each account runs as a system account of its own
    (:func:`_system_account_of`), they run as that account's
    (:func:`_pip_bounds`), with HOME and TMPDIR a folder of theirs, removed
    when the block ends (:func:`_home_of_the_block`). A block in a block for
    the same account is that block. Outside any block they are for no
    account."""
    block = _FOR_ACCOUNT.get()
    if block is not None and block.key == user_key:
        yield
        return
    block = _Block(user_key)
    entered = _FOR_ACCOUNT.set(block)
    try:
        yield
    finally:
        _FOR_ACCOUNT.reset(entered)
        if block.home is not None:
            _remove_pip_folder(block.home)


@contextlib.contextmanager
def checks_must_answer():
    """In this block, on this thread, a check of a tree never answers
    nothing for a library it could not check (:func:`import_failures_in`):
    a check whose probe cannot start or does not end in its time raises
    ``PipInstallError``, and a library whose own probe gives no answer
    fails. Before an install, an answer of nothing reads as every library
    already there."""
    entered = _MUST_ANSWER.set(True)
    try:
        yield
    finally:
        _MUST_ANSWER.reset(entered)


def _remove_pip_folder(path: str) -> None:
    """Remove *path*, a folder of pip's (``exec_folders.pip_folder``), by
    descriptor, following no link; what cannot be removed stays, the
    account's own folder."""
    from utk_curio.sandbox.isolation import exec_folders

    with contextlib.suppress(OSError):  # what stays is the account's own folder
        with exec_folders.open_base(os.path.dirname(path), account=exec_folders.confined_uid()) as base:
            base.remove(os.path.basename(path))


def _looks_like_no_wheel(output: str) -> bool:
    lowered = (output or "").lower()
    return any(marker in lowered for marker in _NO_DISTRIBUTION_MARKERS)



class PipInstallError(RuntimeError):
    """Pip failed (non-zero exit). Carries the tail of stderr/stdout."""


@dataclass(frozen=True)
class InstallReport:
    installed: list[str]
    skipped: list[str]


@dataclass(frozen=True)
class UninstallReport:
    removed: list[str]
    kept: list[str]
    #: Of *kept*, those a ``--target`` tree holds with a RECORD that could not
    #: be read, each left as it was (:func:`uninstall_python_deps_from_target`).
    unread: list[str] = field(default_factory=list)


#: A PEP 508 distribution name: alphanumeric ends, ``.``/``-``/``_`` inside.
#: Anything else is not a package name, and the argv entry built from it is not
#: a package either.
_PY_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")

#: A version constraint: comparators, digits, dots, wildcards, commas, and the
#: npm-ish ``^`` / bare-version forms ``_spec_argv`` accepts. No whitespace, no
#: shell metacharacters, no URLs.
_PY_SPEC_RE = re.compile(r"^[\^~=<>!]{0,2}[A-Za-z0-9.*+!_-]+(?:\s*,\s*[~=<>!]{1,2}[A-Za-z0-9.*+!_-]+)*$")


class PipSpecError(ValueError):
    """A requirement that is not a package name plus an optional constraint."""


def sandbox_interpreter() -> str:
    """The §0.1 Option-3 seam: operator-pinnable worker interpreter."""
    return (os.environ.get("CURIO_BACKEND_SANDBOX_PYTHON") or "").strip() or sys.executable


def validate_python_requirement(name: str, spec: str = "") -> None:
    """Refuse anything that is not ``name`` + an optional version constraint.

    Nothing else validates this. The requirement reaches ``pip install`` as one
    argv element, and pip is happy to read an argv element as a URL to download
    and build (``https://host/x.tar.gz`` runs that sdist's ``setup.py``) or as
    an option (``--index-url=http://attacker/simple`` repoints the whole
    resolve). Neither is shell injection - every call site passes a list argv
    with no ``shell=True`` - but both are arbitrary code execution on the host,
    reachable by any authenticated user through ``POST /api/packages/libraries``
    and by any package manifest's ``dependencies.python``.

    Checked here rather than only at the route because the route is one of
    seven call paths: catalog install, install repair, build promotion, overlay
    build and the launcher all reach pip through manifest-declared names that
    never pass a request handler.
    """
    if not isinstance(name, str) or not _PY_NAME_RE.match(name.strip()):
        raise PipSpecError(
            f"{name!r} is not a Python package name. Requirements are a name "
            f"plus an optional version, not a URL, path or pip option."
        )
    spec = (spec or "").strip()
    if spec and spec != "*" and not _PY_SPEC_RE.match(spec):
        raise PipSpecError(f"{spec!r} is not a valid version constraint for {name!r}")


def _spec_argv(name: str, spec: str) -> str:
    """Build a ``pip install`` argv entry from a manifest ``{name, spec}`` pair.

    Accepts:

    - PEP 440 comparators (``>=2.0``, ``~=4.30``, ``==1.5.0``, ``!=2.0``)
      — passed through verbatim.
    - Bare versions (``1.2.3``) — treated as exact match.
    - npm-style carets (``^0.14``) — rewritten to PEP 440's
      compatible-release ``~=0.14`` so manifests authored in an
      npm-influenced style still install.
    - Empty spec — install latest.

    Every requirement passes :func:`validate_python_requirement` first, so a
    URL, path or pip option cannot become an argv entry.
    """
    validate_python_requirement(name, spec)
    spec = (spec or "").strip()
    if not spec or spec == "*":
        return name
    if spec[0] == "^":
        # ``^X.Y`` ≈ ``~=X.Y``: same major (and same minor for 0.x), any
        # patch. Good-enough approximation; documented in EXTENDING.md so
        # future package authors don't expect strict semver caret rules.
        return f"{name}~={spec[1:]}"
    if spec[0] in "=<>~!":
        return f"{name}{spec}"
    # Bare "1.2.3" → treat as exact match (== prefix is PEP 440-canonical).
    return f"{name}=={spec}"


def _is_satisfied(name: str, spec: str) -> bool:
    """Return True if *name* is installed at a version that satisfies *spec*.

    Uses ``packaging.specifiers`` so the version constraint is actually
    evaluated — not just whether the package is importable. Falls back to
    True (let pip decide) if the installed version string can't be parsed.
    """
    try:
        ver_str = installed_version(name)
    except PackageNotFoundError:
        return False
    return accepts(name, spec, ver_str)


def accepts(name: str, spec: str, version: str) -> bool:
    """Whether *spec*, a manifest's range for *name*, accepts *version* of it:
    any version when it names none, and, when the version or the range does
    not parse, yes, so that pip is the authority (:func:`_is_satisfied`)."""
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version, InvalidVersion

    spec = (spec or "").strip()
    if not spec or spec == "*":
        return True

    # Derive the PEP 440 specifier string from the manifest spec the same
    # way _spec_argv does, then strip the package name prefix.
    full = _spec_argv(name, spec)        # e.g. "pyproj>=3.7.3" or "pandas==3.0.2"
    pep440 = full[len(name):]            # e.g. ">=3.7.3"  or  "==3.0.2"

    try:
        return Version(version) in SpecifierSet(pep440)
    except (InvalidVersion, Exception):
        return True  # unparseable — let pip be the authority


def _libraries_in(target_dir) -> list:
    """The distributions a ``--target`` tree holds, those of its
    ``*.dist-info`` folders, the tree listed now. Python's own listing,
    ``importlib.metadata.distributions``, is kept by the folder's time, which
    two changes within one tick of the disk's clock leave the same."""
    from importlib.metadata import Distribution

    return [Distribution.at(info) for info in Path(target_dir).glob("*.dist-info")]


def tree_versions(target_dir) -> dict[str, str]:
    """The version of each distribution a ``--target`` tree holds, by PEP 503
    name: those its ``*.dist-info`` folders record. A folder whose metadata
    does not read is left out."""
    found: dict[str, str] = {}
    for dist in _libraries_in(target_dir):
        try:
            name, version = dist.metadata["Name"], dist.version
        except Exception:  # noqa: BLE001 - a broken dist-info records no version to go by
            continue
        if name and version:
            found.setdefault(_canonical_dist_name(name), version)
    return found


def version_in_front(name: str, target_dir, in_tree: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The version of *name* node code imports with the tree *target_dir* in
    front of this interpreter: the tree's copy when it holds one, else this
    interpreter's, the image's; None when neither holds it. *in_tree* is the
    tree's :func:`tree_versions`, when the caller has read them."""
    in_tree = tree_versions(target_dir) if in_tree is None else in_tree
    version = in_tree.get(_canonical_dist_name(name))
    return version if version is not None else interpreter_version(name)


def interpreter_version(name: str) -> Optional[str]:
    """The version of *name* this interpreter, the image's, holds, or None."""
    try:
        return installed_version(name)
    except PackageNotFoundError:
        return None


def copies_this_interpreter_meets(declared: Mapping[str, Iterable[str]], target_dir, *, keep=()) -> list[str]:
    """The names of *declared*, each with the ranges asked of it, whose copy
    in the tree *target_dir* stands in front of this interpreter's, the
    image's, where the image's meets every one of those ranges and every
    requirement on it of the distributions the tree keeps, sorted; *keep*
    names libraries whose copies stay whatever their versions. A copy that a
    distribution the tree keeps needs at a version the image's is not stays."""
    from packaging.requirements import InvalidRequirement, Requirement

    in_tree = tree_versions(target_dir)
    kept = {_canonical_dist_name(name) for name in keep}
    # Each distribution of the tree, with what it requires here (its
    # requirements whose markers hold, none of an extra).
    needs: list[tuple[str, str, object]] = []
    for dist in _libraries_in(target_dir):
        try:
            requirer, lines = _canonical_dist_name(dist.metadata["Name"] or ""), dist.requires or []
        except Exception:  # noqa: BLE001 - a broken dist-info requires nothing to go by
            continue
        for line in lines:
            try:
                requirement = Requirement(line)
            except InvalidRequirement:
                continue  # a line pip would not read either
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                needs.append((requirer, _canonical_dist_name(requirement.name), requirement.specifier))
    # A library this interpreter lacks keeps the tree's copy, node code's only one.
    image = {}
    for name in declared:
        version = interpreter_version(name)
        if version is not None:
            image[name] = version
    # A copy that goes no longer needs what it required: so on until no
    # other copy can go.
    going: set[str] = set()
    while True:
        more = []
        for name, ranges in declared.items():
            canonical = _canonical_dist_name(name)
            if canonical not in in_tree or canonical in kept or canonical in going or name not in image:
                continue
            if not all(accepts(name, spec, image[name]) for spec in ranges):
                continue
            if all(specifier.contains(image[name], prereleases=True)
                   for requirer, needed, specifier in needs if needed == canonical and requirer not in going):
                more.append(canonical)
        if not more:
            break
        going.update(more)
    return sorted(name for name in declared if _canonical_dist_name(name) in going)


def outside_their_ranges_in_front(deps: Mapping[str, str], target_dir) -> list[str]:
    """The names of *deps* that node code, with the tree *target_dir* in front
    of this interpreter, imports at a version their range does not accept,
    sorted. A library neither holds is not one: whether it imports is the
    import probe's question."""
    in_tree = tree_versions(target_dir)
    outside = []
    for name, spec in deps.items():
        version = version_in_front(name, target_dir, in_tree)
        if version is not None and not accepts(name, spec, version):
            outside.append(name)
    return sorted(outside)


#: The record of each library :func:`install_python_deps` installed into an
#: interpreter where it held none, by PEP 503 name: the only ones a package's
#: removal may uninstall from it (:func:`installed_here`). A file of pip's
#: folder, by interpreter (its ``sys.prefix``, resolved), each interpreter's
#: names under the version of Curio that noted them: every backend process
#: of a start reads and writes it, and a restart of that version keeps it.
#: Another version reads that interpreter's names as none and writes its own
#: over them, since its requirements, or its image's under the same
#: ``sys.prefix``, may hold a library the record names. A new image of the
#: same version under the same ``sys.prefix`` reads the names noted before
#: it, as a restart does, so a library that image holds and the record names
#: is one a removal may uninstall. Changed holding its lock's file beside it,
#: a leaf of the locks' order, and written whole, a temporary file moved over
#: it. A name is noted only when Curio's pip
#: installed it where the interpreter held none (:func:`_note_installed_here`),
#: outside :func:`not_noted`, which the launcher's install at a start runs in.
_INSTALLED_HERE = "installed-here.json"
_INSTALLED_HERE_LOCK = "installed-here.lock"

#: Whether this thread's installs go unnoted now (:func:`not_noted`).
_unnoted = threading.local()


@contextlib.contextmanager
def not_noted():
    """While the block runs, what :func:`install_python_deps` installs on
    this thread is not noted in the record of what Curio's pip installed
    (:func:`installed_here`), so no removal takes it back: the launcher's
    install at a start, of what every installed manifest declares, the
    shipped catalog's libraries among it
    (``cli/dependencies.install_manifest_dependencies``)."""
    before = getattr(_unnoted, "on", False)
    _unnoted.on = True
    try:
        yield
    finally:
        _unnoted.on = before


def _this_interpreter() -> str:
    """The key of this interpreter in the record: its ``sys.prefix``, resolved."""
    return str(Path(sys.prefix).resolve())


def _this_curio() -> str:
    """The version of Curio running, which the record's names are noted under."""
    return str(utk_curio.__version__)


def _read_the_record(path: Path) -> dict:
    """The record's entries by interpreter, each ``{"curio": version,
    "names": [...]}``; empty when there is no record, and when it does not
    parse, which is logged. Raises ``OSError`` when it is there and cannot
    be read."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        log.warning("%s does not parse, and is read as empty", path)
        return {}
    interpreters = raw.get("interpreters") if isinstance(raw, dict) else None
    if not isinstance(interpreters, dict):
        return {}
    entries = {}
    for where, entry in interpreters.items():
        if not isinstance(where, str) or not isinstance(entry, dict):
            continue
        curio, names = entry.get("curio"), entry.get("names")
        if isinstance(curio, str) and isinstance(names, list):
            entries[where] = {"curio": curio, "names": sorted({name for name in names if isinstance(name, str)})}
    return entries


@contextlib.contextmanager
def _the_record():
    """The names the record holds for this interpreter under this version of
    Curio, held under its lock, which no process reads or changes until the
    block ends, and written whole when the block changed them, over what
    another version noted. Raises ``OSError`` when the record cannot be
    read, locked or written."""
    folder = _pip_state()
    path = folder / _INSTALLED_HERE
    with exclusive_lock(folder / _INSTALLED_HERE_LOCK, namespace="pip", key="installed-here"):
        interpreters = _read_the_record(path)
        here, curio = _this_interpreter(), _this_curio()
        entry = interpreters.get(here)
        names = set(entry["names"]) if entry is not None and entry["curio"] == curio else set()
        noted = set(names)
        yield noted
        if noted == names:
            return
        if noted:
            interpreters[here] = {"curio": curio, "names": sorted(noted)}
        else:
            interpreters.pop(here, None)
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
        try:
            partial.write_text(json.dumps({"version": 1, "interpreters": interpreters}, indent=2, sort_keys=True),
                               encoding="utf-8")
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)


def _is_installed(name: str) -> bool:
    """Whether a distribution named *name* is installed in this interpreter."""
    try:
        installed_version(name)
    except PackageNotFoundError:
        return False
    return True


def installed_here(names: Iterable[str]) -> list[str]:
    """The names among *names* that :func:`install_python_deps` installed into
    this interpreter where it held none before, in any backend process, before
    a restart of this version of Curio too, and that are installed still,
    sorted.

    A package's removal uninstalls from the shared interpreter only these
    (``application/prune.py``). A library that was there before is not
    Curio's to take back, whoever declares it: Curio's requirements, the
    image's torch, the shipped catalog's libraries, the user's own. Nor is one
    pip only upgraded: uninstalling it would remove it, not put back the
    version it replaced. Raises ``OSError`` when the record cannot be read
    or locked: the removal's take-back then takes nothing back, and keeps
    what it would decide on for the next (``libraries.names_to_take_back``).
    """
    with _the_record() as record:
        noted = set(record)
    return sorted(
        name for name in set(names)
        if _canonical_dist_name(name) in noted and _is_installed(name)
    )


def _note_installed_here(names: Iterable[str]) -> None:
    """Note *names*, which Curio's pip just installed fresh, but inside
    :func:`not_noted`. When the record cannot be written they go unnoted, and
    stay installed through a removal."""
    names = {_canonical_dist_name(name) for name in names}
    if not names or getattr(_unnoted, "on", False):
        return
    try:
        with _the_record() as record:
            record.update(names)
    except OSError as exc:
        log.warning("Could not note %s in the record of what Curio's pip installed: %s", sorted(names), exc)


def _forget_installed_here(names: Iterable[str]) -> None:
    """Take *names*, which pip just uninstalled, off the record."""
    names = {_canonical_dist_name(name) for name in names}
    try:
        with _the_record() as record:
            record.difference_update(names)
    except OSError as exc:
        log.warning("Could not take %s off the record of what Curio's pip installed: %s", sorted(names), exc)


#: Top-level modules a distribution ships that are never the import people mean.
#: ``pythermalcomfort`` maps to ``['pythermalcomfort', 'tests']``; probing
#: ``tests`` would be meaningless and, worse, could pass while the real module
#: is broken.
_NON_LIBRARY_MODULES = frozenset({"tests", "test", "docs", "doc", "examples", "example"})

#: Probing costs a subprocess, and a broken install does not heal on its own, so
#: the verdict is memoised per (distribution, version). An install bumps or adds
#: a version, which changes the key; ``forget_import_probes`` covers a
#: same-version repair (``--force-reinstall``).
_import_probe_cache: dict[tuple[str, str], Optional[str]] = {}


def forget_import_probes() -> None:
    """Drop memoised import verdicts, after anything that may have repaired one."""
    _import_probe_cache.clear()


#: Where pip runs are kept one at a time: a folder of Curio's state that only
#: its own account can enter, since node code may ``flock`` any file it can
#: open, and one that held a lock file would stop every install.
_PIP_STATE = "pip"

#: Beside the interpreter's lock: a new value after each pip run that changed
#: the interpreter (:func:`_pip_ran`).
_RUNS_FILE = "interpreter.runs"

#: The pip run the memoised import verdicts were asked after
#: (:func:`_last_pip_run`).
_probes_after: Optional[str] = None


def _pip_state(*, create: bool = True) -> Path:
    from utk_curio.backend.app.common.user_storage import curio_root

    folder = curio_root() / _PIP_STATE
    if create:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


#: The environments each thread holds now (:func:`_one_run_into`).
_holding = threading.local()


def _tree_lock_name(target_dir) -> str:
    """The name of the lock of the ``--target`` tree *target_dir* in pip's
    own folder (:func:`_one_run_into`)."""
    return hashlib.sha256(str(Path(target_dir).resolve()).encode("utf-8")).hexdigest()[:32]


def tree_lock_file_is_there(target_dir) -> bool:
    """Whether anything stands where the lock's file of the ``--target``
    tree *target_dir* belongs, in pip's own folder. Each hold of the tree, a
    pip run's or :func:`holding_tree`'s, opens that file before it changes
    the tree, and nothing in Curio removes it. Makes nothing."""
    return os.path.lexists(_pip_state(create=False) / f"{_tree_lock_name(target_dir)}.lock")


@contextlib.contextmanager
def _one_run_into(target_dir: Optional[str] = None):
    """Hold the environment a pip run changes, across threads and processes:
    the ``--target`` tree *target_dir*, or with none this interpreter. Two
    runs at once into one environment each decide from what they saw before
    the other's, and land their files over each other's.

    A thread that holds it already holds it on, so a rebuild's pip run inside
    the hold of its wipe (:func:`holding_tree`) does not wait for itself."""
    name = "interpreter" if target_dir is None else _tree_lock_name(target_dir)
    held = getattr(_holding, "names", None)
    if held is None:
        held = _holding.names = set()
    if name in held:
        yield
        return
    with exclusive_lock(_pip_state() / f"{name}.lock", namespace="pip", key=name):
        held.add(name)
        try:
            yield
        finally:
            held.discard(name)


def holding_tree(target_dir) -> contextlib.AbstractContextManager:
    """Hold the ``--target`` tree *target_dir* as a pip run into it does, for a
    change of it that is no pip run: a wipe, a removal, or a rebuild from its
    wipe to the check of what pip left. A pip run into it from inside the hold,
    on the same thread, holds it on."""
    return _one_run_into(str(target_dir))


def holding_the_interpreter() -> contextlib.AbstractContextManager:
    """Hold this interpreter as a pip run into it does, for a decision a
    change of it is made on, as :func:`install_python_deps` decides what to
    install inside its hold: a removal's take-back of the libraries nothing
    asks for now. A pip run from inside the hold, on the same thread, holds
    it on."""
    return _one_run_into()


def _pip_ran() -> None:
    """Pip changed this interpreter. Each process drops its memoised import
    verdicts at its next question (:func:`import_failures`), this one now: a
    run that adds or removes what a library needs changes no version of it,
    the memo's key. Called holding the interpreter's lock."""
    path = _pip_state() / _RUNS_FILE
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(uuid.uuid4().hex, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        log.warning("Could not tell the other backend processes of a pip run", exc_info=True)
    finally:
        tmp.unlink(missing_ok=True)
    forget_import_probes()


def _last_pip_run() -> Optional[str]:
    """What :func:`_pip_ran` last wrote, or None before any run."""
    try:
        return (_pip_state(create=False) / _RUNS_FILE).read_text(encoding="utf-8")
    except OSError:
        return None


def _remember(name: str, version: str, reason: Optional[str], asked_after: Optional[str]) -> None:
    """Memoise *name*'s verdict, unless a pip run landed while it was asked:
    such a verdict may be of neither state, so the next question asks again."""
    if _probes_after == asked_after == _last_pip_run():
        _import_probe_cache[(name, version)] = reason


def _canonical_dist_name(name: str) -> str:
    """PEP 503 normalisation — ``PyYAML``, ``py-yaml`` and ``py_yaml`` are one name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _module_for_distribution(name: str) -> str:
    """The top-level module *name* is imported as.

    A distribution's name is not its module: ``pillow`` imports as ``PIL``,
    ``scikit-learn`` as ``sklearn``. ``packages_distributions()`` carries the
    real mapping, so use it and fall back to the PEP 503-ish normalisation only
    when the distribution is not installed (where the probe will fail anyway).

    Matched by PEP 503 normalisation, NOT by equality. A requirement names a
    distribution the way pip accepts it - ``pyyaml`` - while the mapping keys it
    the way its metadata spells it - ``PyYAML``. An exact-match lookup missed,
    fell through to ``name.replace("-", "_")``, and reported a working library
    as ``No module named 'pyyaml'``: a fabricated failure, on the surface whose
    whole job is telling the user which library is broken.
    """
    try:
        from importlib.metadata import packages_distributions
    except ImportError:  # pragma: no cover - Python < 3.10
        return name.replace("-", "_")

    try:
        mapping = packages_distributions()
    except Exception:  # pragma: no cover - defensive; probe falls back
        return name.replace("-", "_")

    wanted = _canonical_dist_name(name)
    candidates = [
        mod for mod, dists in mapping.items()
        if any(_canonical_dist_name(d) == wanted for d in dists)
    ]
    if not candidates:
        return name.replace("-", "_")
    normalized = name.replace("-", "_").lower()
    for mod in candidates:
        if mod.lower() == normalized:
            return mod
    real = [m for m in candidates if m.lower() not in _NON_LIBRARY_MODULES]
    # A private accelerator module is not what the requirement means: PyYAML
    # ships ``yaml`` and ``_yaml``, and sorting alone picks the underscore.
    public = [m for m in (real or candidates) if not m.startswith("_")]
    return sorted(public or real or candidates)[0]


def distributions_for_module(module: str) -> list[str]:
    """Every installed distribution that provides top-level *module*.

    The inverse of :func:`_module_for_distribution`, over the same
    ``packages_distributions()`` map, and answering a different question: not
    "what does this requirement import as" but "is anything already providing
    this import". The node-run missing-import detector asks it to tell a library
    that is genuinely absent (pip would fix it) apart from one that is installed
    and still will not import (pip would report it satisfied and change
    nothing) - a distinction ``test_broken_library_stub`` exists to witness.

    Metadata only: it imports nothing and spawns nothing, so it is cheap enough
    to sit on a failed execution's response path. An empty list is the common
    case and the one that means "offer to install it".
    """
    try:
        from importlib.metadata import packages_distributions
    except ImportError:  # pragma: no cover - Python < 3.10
        return []

    try:
        mapping = packages_distributions()
    except Exception:  # pragma: no cover - defensive
        return []

    return sorted(dict.fromkeys(mapping.get(module, [])))


#: Imports every requested module in ONE interpreter and reports each verdict.
#: Reads the ``{distribution: module}`` map on stdin so no name has to survive
#: shell quoting, and writes ``{distribution: reason}`` for the failures.
#: ``BaseException`` because a broken extension is not restricted to raising
#: ``Exception`` — some abort with ``SystemExit`` on import.
#: Its first lines take a copy of its stdout for its answer, then send its
#: stdout, the descriptor and ``sys.stdout``, to its stderr: a library that
#: writes to its stdout as it imports, a banner it prints or a native part's
#: write to descriptor 1, gets its verdict, not named when it imports and
#: named with its error when it then fails (``test_pip_runner.py``'s
#: ``test_a_library_that_writes_as_it_imports_gets_its_verdict``). A library
#: that closes the probe's descriptors above 2 as it imports closes that copy
#: too, and leaves the probe no answer. A ``sitecustomize`` or
#: ``usercustomize`` module runs as the interpreter starts, before those
#: lines, and one that writes to descriptor 1 unbuffered spoils the answer.
_PROBE_SRC = """
import os, sys
answer = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)
sys.stdout = sys.stderr
import importlib, json
mapping = json.load(sys.stdin)
out = {}
for dist, module in mapping.items():
    try:
        importlib.import_module(module)
    except BaseException as exc:
        out[dist] = "{}: {}".format(type(exc).__name__, exc)
answer.write(json.dumps(out))
answer.close()
"""


def _run_probe(mapping: Mapping[str, str]) -> Optional[dict[str, str]]:
    """Verdicts for *mapping* from one subprocess, or None if it could not run.

    None means "no answer", never "all fine" — the caller falls back rather than
    reporting a clean bill of health it did not earn.
    """
    if not mapping:
        return {}
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _PROBE_SRC],
            input=json.dumps(mapping),
            capture_output=True,
            text=True,
            timeout=min(300, _IMPORT_PROBE_TIMEOUT * len(mapping)),
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        log.warning("import probe for %s failed to run: %s", sorted(mapping), exc)
        return None
    # A module that hard-crashes the interpreter (segfault in a native
    # extension) takes the whole batch's output with it, so a non-zero exit or
    # unparseable stdout is treated as "no answer" and retried one at a time.
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        return None
    try:
        parsed = json.loads(proc.stdout)
    except ValueError:
        return None
    return {k: v for k, v in parsed.items() if isinstance(v, str)}


def import_failures(deps: Iterable[str]) -> dict[str, str]:
    """``{distribution: reason}`` for every dep in *deps* that cannot be imported.

    Metadata presence is not importability. A wheel whose native extension
    cannot load — the common case for GDAL/CUDA-backed builds — records a
    perfectly good version, so a version check alone reports it satisfied and
    the failure only surfaces later, as a raw ``ImportError`` from whichever
    node happens to run first.

    Probed in a SUBPROCESS, deliberately: importing an arbitrary library into
    the backend process to test it would load torch-sized dependencies into a
    long-lived server, and a segfaulting extension would take the server with it
    rather than being reported.

    **One subprocess for the whole set.** Probing per dep cost 4.7 s for
    ``curio.weather``'s three libraries (pythermalcomfort 1.9 + rasterio 1.0 +
    rasterstats 1.8) because each paid its own interpreter start and re-imported
    the shared GDAL stack; batched they overlap. The verdict is memoised per
    ``(distribution, version)``, so the cost is paid once per backend process —
    but it is paid on a dataflow load, which is why it is worth batching.

    Uses ``sys.executable``, matching :func:`install_python_deps` — the probe
    asks about the interpreter the installs land in.

    The memo starts over after any process's pip run into the interpreter
    (:func:`_pip_ran`).
    """
    global _probes_after
    ran = _last_pip_run()
    if ran != _probes_after:
        _import_probe_cache.clear()
        _probes_after = ran
    failures: dict[str, str] = {}
    to_probe: dict[str, str] = {}     # distribution -> module
    versions: dict[str, str] = {}

    for name in deps:
        try:
            ver = installed_version(name)
        except PackageNotFoundError:
            failures[name] = f"{name} is not installed"
            continue
        key = (name, ver)
        if key in _import_probe_cache:
            cached = _import_probe_cache[key]
            if cached:
                failures[name] = cached
            continue
        versions[name] = ver
        to_probe[name] = _module_for_distribution(name)

    if not to_probe:
        return failures

    verdicts = _run_probe(to_probe)
    if verdicts is None:
        # The batch gave no answer. Retry singly so one hard-crashing module
        # cannot hide the verdict for every other dep in the set.
        for name, module in to_probe.items():
            one = _run_probe({name: module})
            if one is None:
                continue          # still no answer: report nothing, cache nothing
            reason = one.get(name)
            _remember(name, versions[name], reason, ran)
            if reason:
                failures[name] = reason
        return failures

    for name in to_probe:
        reason = verdicts.get(name)
        _remember(name, versions[name], reason, ran)
        if reason:
            failures[name] = reason
    return failures


#: Same question as :data:`_PROBE_SRC`, asked inside an interpreter that can see
#: an OVERLAY. Resolution moves into the child because it has to: an overlay's
#: distributions are invisible to the parent, so the parent's
#: ``installed_version`` would answer "not installed" for every one of them and
#: invent a failure that isn't there. The module-name rule mirrors
#: :func:`_module_for_distribution`; the one constant they share is passed in
#: rather than restated. Its first lines take a copy of its stdout for its
#: answer, then send its stdout, the descriptor and ``sys.stdout``, to its
#: stderr: a library in the tree that writes to its stdout as it imports, a
#: banner it prints or a native part's write to descriptor 1, gets its
#: verdict (the tests :func:`import_failures_in` names). A library that
#: closes the probe's descriptors above 2 as it imports closes that copy
#: too, and leaves the probe no answer. The tree is first on the probe's
#: path (:func:`_as_node_code`), so a ``sitecustomize`` or ``usercustomize``
#: module in it runs as the interpreter starts, before those lines, and one
#: that writes to descriptor 1 unbuffered spoils the answer.
_TARGET_PROBE_SRC = """
import os, sys
answer = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)
sys.stdout = sys.stderr
import importlib, json, re
from importlib.metadata import PackageNotFoundError, packages_distributions, version

payload = json.load(sys.stdin)
names = payload["names"]
non_library = set(payload["nonLibrary"])
try:
    dists = packages_distributions()
except BaseException:
    dists = {}
out = {}
for name in names:
    try:
        version(name)
    except PackageNotFoundError:
        out[name] = name + " is not installed"
        continue
    fallback = name.replace("-", "_")
    wanted = re.sub(r"[-_.]+", "-", name).lower()
    candidates = [
        m for m, ds in dists.items()
        if any(re.sub(r"[-_.]+", "-", d).lower() == wanted for d in ds)
    ]
    module = None
    for mod in candidates:
        if mod.lower() == fallback.lower():
            module = mod
            break
    if module is None:
        real = [m for m in candidates if m.lower() not in non_library]
        public = [m for m in (real or candidates) if not m.startswith("_")]
        module = sorted(public or real or candidates)[0] if candidates else fallback
    try:
        importlib.import_module(module)
    except BaseException as exc:
        out[name] = "{}: {}".format(type(exc).__name__, exc)
answer.write(json.dumps(out))
answer.close()
"""


def import_failures_in(deps: Iterable[str], search_path: str,
                       interpreter: Optional[str] = None) -> dict[str, str]:
    """``{distribution: reason}`` for deps that cannot be imported with
    *search_path* on ``sys.path`` — the OVERLAY's environment, not the host's.

    :func:`install_python_deps_to_target` installs into a directory the backend
    process never imports from; workers receive it on ``PYTHONPATH``. So the
    only interpreter that can answer "does this library work" for an overlay is
    one configured the way a worker is, which is what this spawns.

    Deliberately not memoised. :func:`~.backend_runtime.build_overlay` wipes and
    rebuilds, so a repair can land without the version moving, and the answer is
    wanted once per install — after a pip run that already cost seconds.

    A library whose probe gives no answer is left out, a failure never made
    up. In the block of :func:`checks_must_answer`, where an answer of
    nothing reads as every library there, a probe that cannot start or does
    not end in its time raises ``PipInstallError`` instead, and a library
    whose own probe gives no answer fails, "its check gave no answer". A
    probe answers what it finds, ``{}`` when each library imports
    (``test_pip_runner.py``'s
    ``test_where_checks_must_answer_a_probe_that_runs_answers_for_each_library``),
    unless a library closes the probe's descriptors above 2 as it imports,
    which leaves its batch, and its own probe, no answer, or a
    ``sitecustomize`` or ``usercustomize`` module in the tree writes to
    descriptor 1 unbuffered as the interpreter starts, which spoils the
    answer. A library that writes to its stdout as it imports, which goes
    to the probe's stderr (:data:`_TARGET_PROBE_SRC`), gets its verdict: it
    is not handed to pip when it imports, and it is named after an install
    when it then fails (``test_user_node_envs.py``'s
    ``test_a_library_that_writes_as_it_imports_and_imports_is_not_handed_to_pip``
    and
    ``test_a_library_that_writes_as_it_imports_then_fails_is_named_after_an_install``).
    """
    names = sorted({d for d in deps})
    if not names or not search_path:
        return {}
    verdicts = _run_target_probe(names, search_path, interpreter)
    if verdicts is not None:
        return verdicts
    # The batch gave no answer. Retry one at a time, exactly as the host probe
    # does: a module whose native extension aborts the interpreter takes the
    # whole batch's stdout with it, and without this one such dep turns every
    # OTHER dep's verdict into silence — which the caller reads as "all fine".
    failures: dict[str, str] = {}
    must_answer = _MUST_ANSWER.get()
    for name in names:
        one = _run_target_probe([name], search_path, interpreter)
        if one:
            failures.update(one)
        elif one is None and must_answer:
            # Before an install, no answer would read as the library there:
            # it goes to pip, which leaves out what the tree or the image
            # holds.
            failures[name] = "its check gave no answer"
    return failures


def _run_target_probe(names, search_path,
                      interpreter: Optional[str] = None) -> Optional[dict[str, str]]:
    """Verdicts for *names* from one overlay-aware subprocess, or None.

    None means "no answer", never "all fine" — same contract as
    :func:`_run_probe`, so the caller can fall back rather than report a clean
    bill of health it did not earn: the probe cannot start, does not end in
    its time, exits with a code other than 0, as where its start as the
    account it is for is refused before it runs (``bounded_exec``, exit
    126) or a library closes the probe's descriptors above 2 as it imports,
    prints nothing, or prints what is not JSON. Otherwise it answers the
    probe's verdicts, ``{}`` when each library imports: the probe writes
    them to a copy of its stdout its first lines take, and a library's
    writes to its stdout as it imports go to its stderr (the tests
    :func:`import_failures_in` names); a ``sitecustomize`` or
    ``usercustomize`` module in the tree runs before those lines, and one
    that writes to descriptor 1 unbuffered spoils the answer
    (:data:`_TARGET_PROBE_SRC`). In the block of
    :func:`checks_must_answer`, a probe that cannot start or does not end in
    its time raises ``PipInstallError`` instead, and
    :func:`import_failures_in` counts a library whose own probe gave no
    answer as one that fails.

    Where node code runs confined
    (``exec_folders.confined_uid``), the check runs as node code does:
    started as pip is, as the system account of the account it is for
    (:func:`for_account`), with node code's environment
    (:func:`_as_node_code`). Anywhere else it runs as this process, with
    this process's environment.
    """
    payload = json.dumps({"names": names, "nonLibrary": sorted(_NON_LIBRARY_MODULES)})
    # The WORKER's interpreter, not this process's. An overlay exists to be
    # imported by a backend handler, and handlers run under
    # ``sandbox_interpreter()`` - which an operator can pin
    # elsewhere with CURIO_BACKEND_SANDBOX_PYTHON. Probing sys.executable would
    # then answer for an interpreter nothing imports the overlay from. Identical
    # to sys.executable in the default configuration, so this changes nothing
    # until someone pins it, which is exactly when it would have been wrong.
    # Whoever imports the tree answers for it. A HANDLER overlay is read by a
    # package-backend worker, which runs under ``sandbox_interpreter()`` and so
    # follows CURIO_BACKEND_SANDBOX_PYTHON if an operator pinned one. A node
    # overlay (#332) is read by the sandbox, which the launcher starts with
    # this process's own interpreter - so that caller passes it explicitly
    # rather than inheriting a pin meant for handlers, which would answer for
    # an interpreter nothing imports the tree from.
    interpreter = interpreter or sandbox_interpreter()
    args, env = _as_node_code([interpreter, "-c", _TARGET_PROBE_SRC], in_front=search_path, pip=False)

    try:
        proc = subprocess.run(
            args,
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            timeout=min(300, _IMPORT_PROBE_TIMEOUT * len(names)),
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        log.warning("overlay import probe for %s failed to run: %s", names, exc)
        if _MUST_ANSWER.get():
            raise PipInstallError(f"the check of {', '.join(names)} could not run: {exc}") from exc
        return None
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        log.warning(
            "overlay import probe for %s gave no answer (rc=%s)", names, proc.returncode,
        )
        return None
    try:
        parsed = json.loads(proc.stdout)
    except ValueError:
        return None
    return {k: v for k, v in parsed.items() if isinstance(v, str)}


def import_failure(name: str) -> Optional[str]:
    """Why importing *name* fails, or ``None`` if it imports cleanly.

    Convenience wrapper over :func:`import_failures`; prefer that when checking
    more than one dep, so they share a single interpreter start.
    """
    return import_failures([name]).get(name)


def is_satisfied(name: str, spec: str) -> bool:
    """Public wrapper over :func:`_is_satisfied` for callers outside this
    module (e.g. the review of a package's draft, ``builder/deps.py``). It
    reads this interpreter alone: where an account's node code finds a
    library is ``provisioning.node_code_finds``."""
    return _is_satisfied(name, spec)


def pip_requirement(name: str, spec: str) -> str:
    """Public wrapper over :func:`_spec_argv`: the ``pip install`` argument
    :func:`install_python_deps` passes for one manifest ``{name: spec}`` pair
    (the launcher's ``manifest_requirements``)."""
    return _spec_argv(name, spec)


def install_python_deps(
    deps: Mapping[str, str],
    *,
    on_line: Optional[Callable[[str], None]] = None,
) -> InstallReport:
    """Pip-install every dep in *deps* that isn't already present at a
    satisfying version.

    "Present" means ``importlib.metadata`` knows it and the version matches -
    NOT that it imports. A wheel whose native extension is broken is skipped
    here, correctly: pip would report "already satisfied" and change nothing.
    :func:`import_failure` is what notices that case, and the workflow-deps
    check reports it rather than pretending an install would repair it.

    If *on_line* is supplied, pip's stdout+stderr are streamed live: each
    line is passed to the callback as it arrives, and nothing is buffered.
    The launcher uses this to gate pip's chatter behind ``--verbose 2``
    while still surfacing progress live for long downloads.

    Without *on_line*, pip's output is captured (the legacy API behaviour
    used by ``/api/packages/libraries`` and the catalog install path —
    those return errors via HTTP responses, not terminal output).

    Raises :class:`PipInstallError` if pip exits non-zero. Returns an
    :class:`InstallReport` describing what was installed vs. skipped so
    the caller can include it in the install-API response.

    Holds this interpreter's lock (:func:`_one_run_into`), and decides what
    to install inside it: a library another process's run installed while
    this one waited is skipped. An ``OSError`` of taking the lock, as one
    where the lock's file opens (``file_locks.interprocess_lock``), fails
    the install as pip failing does, :class:`PipInstallError`, which says
    why: a build's Apply then puts back the prior version
    (``test_build_promotion.py``'s
    ``test_an_interpreter_whose_lock_cannot_be_taken_restores_the_prior_version``).
    What the install itself raises goes on as it is.
    """
    if not deps:
        return InstallReport(installed=[], skipped=[])
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(_one_run_into())
        except OSError as exc:
            raise PipInstallError(f"this interpreter's libraries could not be locked: {exc}") from exc
        return _install_python_deps(deps, on_line)


def _install_python_deps(
    deps: Mapping[str, str], on_line: Optional[Callable[[str], None]],
) -> InstallReport:
    """:func:`install_python_deps`, holding this interpreter's lock."""
    skipped: list[str] = []
    to_install: list[str] = []
    # What pip installs fresh, as opposed to upgrading or downgrading a
    # library the interpreter already held: only these may a removal take
    # back out (:func:`installed_here`).
    absent: list[str] = []
    for name, spec in deps.items():
        if _is_satisfied(name, spec):
            skipped.append(name)
        else:
            to_install.append(_spec_argv(name, spec))
            if not _is_installed(name):
                absent.append(name)

    if not to_install:
        log.info("All Python deps already satisfied; skipping pip: %s", skipped)
        return InstallReport(installed=[], skipped=skipped)

    cmd = [sys.executable, "-m", "pip", "install", "--no-input", *to_install]
    log.info("Running %s", " ".join(cmd))

    if on_line is not None:
        # Streaming path: Popen + readline so the caller sees progress in
        # near-real time (heavy installs like ``torch`` take minutes).
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        last_lines: list[str] = []  # tail kept for the error message
        if proc.stdout is not None:
            for line in proc.stdout:
                stripped = line.rstrip()
                on_line(stripped)
                last_lines.append(stripped)
                if len(last_lines) > 40:
                    last_lines.pop(0)
        # The buffered branch below bounds pip with _PIP_TIMEOUT_SECONDS; this
        # one used a bare wait(), so a mirror that accepts the connection and
        # then never sends EOF pinned the calling thread forever. Reachable
        # over HTTP, not just from the CLI: build_overlay streams, and it sits
        # on the promotion and catalog-install paths.
        try:
            rc = proc.wait(timeout=_PIP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise PipInstallError(
                f"pip timed out after {_PIP_TIMEOUT_SECONDS}s and was killed"
            )
        if rc != 0:
            tail = "\n".join(last_lines)[-2000:]
            raise PipInstallError(
                f"pip install failed (exit {rc}): {tail.strip()}"
            )
        # pip ran: a repair may have landed without the version changing, which
        # the (name, version) memo key would otherwise hide, in every process.
        _pip_ran()
        _note_installed_here(absent)
        return InstallReport(installed=to_install, skipped=skipped)

    # Buffered path (API consumers): capture, surface tail on failure.
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=_PIP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise PipInstallError(
            f"pip install timed out after {_PIP_TIMEOUT_SECONDS}s "
            f"(packages: {to_install})"
        ) from exc

    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise PipInstallError(
            f"pip install failed (exit {proc.returncode}): {tail.strip()}"
        )
    _pip_ran()
    _note_installed_here(absent)
    return InstallReport(installed=to_install, skipped=skipped)


def install_python_deps_to_target(
    deps: Mapping[str, str],
    target_dir: str,
    *,
    on_line: Optional[Callable[[str], None]] = None,
    in_front: bool = False,
) -> InstallReport:
    """dev/97: pip-install *deps* (and their transitive closure) into
    *target_dir* via ``pip install --target`` — the backend sandbox's
    per-package OVERLAY primitive. The shared host interpreter is never
    touched; workers receive the overlay on ``PYTHONPATH``.

    No skip logic ON PURPOSE: the caller wipes the target first (the dev/97
    wipe-before-build discipline — a fresh dir has nothing to skip, and pip's
    ``--target`` semantics over an existing tree are overwrite-ish rather
    than idempotent). Same timeout/error posture as the siblings; the
    report's ``installed`` lists every requested spec.

    Holds the tree's lock (:func:`_one_run_into`): a user's node libraries
    are one tree that the libraries dialog and a package's install both
    change, perhaps in two backend processes.

    Where pip runs as an account that is not this process's
    (:func:`_pip_account`): the system account of the account the install
    is for (:func:`for_account`), or the execution account, the target is not
    that account's to write: an account's node libraries belong to this
    process, so the nodes that import them cannot rewrite them
    (``backend_runtime.user_node_overlay_dir``), and a package's handler
    overlay sits in the account's own 0700 store. pip then installs into a
    folder the account owns, and this process moves what it installed into
    *target_dir* and makes it its own (:func:`_install_into`).

    With *in_front*, *target_dir* is a tree node code imports in front of this
    interpreter, an account's own node libraries, and the image's libraries
    win wherever they meet a range (:func:`_install_in_front`): only what
    neither holds at a version the requirements accept goes into the tree,
    ``installed`` names the requested specs pip installed and ``skipped``
    the requirements already met."""
    if not deps:
        return InstallReport(installed=[], skipped=[])
    with _one_run_into(target_dir):
        if in_front:
            return _install_in_front(deps, target_dir, on_line)
        return _install_into(deps, target_dir, on_line)


def _install_into(
    deps: Mapping[str, str], target_dir: str, on_line: Optional[Callable[[str], None]], *, no_deps: bool = False,
) -> InstallReport:
    """:func:`_install_to_target` into *target_dir*, for
    :func:`install_python_deps_to_target`, which holds the tree's lock.

    Where pip runs as an account that is not this process's
    (:func:`_pip_account`), the system account of the account it is for or
    the execution account, it installs into a new folder of that account's
    (``exec_folders.pip_folder``): where node code runs confined, in
    ``exec-scratch``, beside the shared data folder
    (``backend_runtime.shared_data_dir``), where the accounts' work folders
    are, on the filesystem of the trees it installs for; in the system's
    temporary folder anywhere else. What it put there is then moved into
    *target_dir* and made this process's own, with no write for group or
    others, by descriptor, following no link (``exec_folders.take_tree``): an
    item *target_dir* already holds stays as it is, as pip's own ``--target``
    leaves it, since pip replaces one only with ``--upgrade``, which Curio
    never passes, and a link, a file of several names, or anything else that
    is neither a folder nor a regular file is left out. The folder is removed
    after."""
    account = _pip_account()
    if account is None:
        return _install_to_target(deps, target_dir, on_line, no_deps=no_deps)
    from utk_curio.sandbox.isolation import exec_folders

    folder, staging = _pip_folder(account[0], account[1])
    try:
        with folder:
            report = _install_to_target(deps, staging, on_line, no_deps=no_deps)
            for name in exec_folders.take_tree(folder, target_dir):
                log.warning("%s already exists; left as it is, as pip's --target leaves it",
                            os.path.join(target_dir, name))
        return report
    finally:
        _remove_pip_folder(staging)


def _install_in_front(
    deps: Mapping[str, str], target_dir: str, on_line: Optional[Callable[[str], None]],
) -> InstallReport:
    """*deps* into the tree *target_dir*, which node code imports in front of
    this interpreter, for :func:`install_python_deps_to_target`, which holds
    the tree's lock.

    ``pip install --target`` ignores what this interpreter holds, so it put
    every requirement and every library they need into the tree, the image's
    CUDA torch among them, in front of the image's copy. Here a requirement
    the tree or this interpreter already meets is skipped
    (:func:`version_in_front`), pip resolves the others with the tree in
    front of this interpreter, as node code imports them, and only the
    distributions it would install go into the tree, each at the version pip
    chose and without its own requirements, which that resolution met. A
    distribution the tree holds at another version is taken out first, since
    ``--target`` leaves one it holds as it is; so is a requirement's copy in
    the tree at a version its range does not accept where this interpreter's
    meets it, which then wins. When one of them cannot be taken out, its
    RECORD unread, the install fails, naming it, and none of the copies to
    be taken out with it goes (:func:`_take_out_of_the_tree`)."""
    in_tree = tree_versions(target_dir)
    wanted, hiding = {}, []
    for name, spec in deps.items():
        version = version_in_front(name, target_dir, in_tree)
        if version is not None and accepts(name, spec, version):
            continue
        image = interpreter_version(name)
        if _canonical_dist_name(name) in in_tree and image is not None and accepts(name, spec, image):
            hiding.append(name)
            continue
        wanted[name] = spec
    if hiding:
        _take_out_of_the_tree(hiding, target_dir)
        in_tree = tree_versions(target_dir)
    plan = _resolved_in_front(wanted, target_dir) if wanted else []
    planned = {_canonical_dist_name(name) for name, _version in plan}
    skipped = sorted(name for name in deps if _canonical_dist_name(name) not in planned)
    if not plan:
        return InstallReport(installed=[], skipped=skipped)
    replaced = [name for name, _version in plan if _canonical_dist_name(name) in in_tree]
    if replaced:
        _take_out_of_the_tree(replaced, target_dir)
    _install_into({name: f"=={version}" for name, version in plan}, target_dir, on_line, no_deps=True)
    return InstallReport(
        installed=[_spec_argv(name, spec) for name, spec in sorted(deps.items())
                   if _canonical_dist_name(name) in planned],
        skipped=skipped,
    )


def _take_out_of_the_tree(names: list[str], target_dir: str) -> None:
    """Take *names* out of the tree *target_dir* for :func:`_install_in_front`,
    which holds the tree's lock (:func:`uninstall_python_deps_from_target`).
    A copy whose RECORD cannot be read would stay as it was, where node code
    would import it in front of the image's copy, or beside the version the
    install puts in, so every RECORD of every name is read first
    (:func:`_records_of`), and when one cannot be read this raises
    ``PipInstallError``, naming each such copy, before any copy goes out or
    anything goes in."""
    tree = Path(target_dir).resolve()
    unread = []
    for name in names:
        try:
            _records_of(tree, name)
        except OSError:
            unread.append(name)
    if not unread:
        unread = uninstall_python_deps_from_target(names, target_dir).unread
    if unread:
        raise PipInstallError(
            f"{', '.join(unread)} could not be taken out of the folder of this account's libraries: "
            "the list of its files (its RECORD) could not be read")


def _resolved_in_front(deps: Mapping[str, str], target_dir: str) -> list[tuple[str, str]]:
    """``(name, version)`` of each distribution pip would install for *deps*
    in an environment of the tree *target_dir* in front of this interpreter:
    those the requirements and what they need ask for that neither holds at
    an accepted version. pip's dry run, bounded as an install is: wheels
    only first, then, where one has no wheel, with builds, whose metadata a
    build backend makes."""
    specs = [_spec_argv(name, spec) for name, spec in sorted(deps.items())]
    base = [sys.executable, "-m", "pip", "install", "--no-input", "--dry-run", "--quiet", "--report", "-"]

    def dry_run(cmd):
        log.info("Running %s", " ".join(cmd))
        args, env = _as_node_code(cmd, in_front=target_dir)
        try:
            return subprocess.run(
                args, capture_output=True, text=True, env=env, timeout=_PIP_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise PipInstallError(
                f"pip install --dry-run timed out after {_PIP_TIMEOUT_SECONDS}s (packages: {specs})"
            ) from exc

    proc = dry_run([*base, WHEEL_ONLY_ARG, *specs])
    if proc.returncode != 0 and _looks_like_no_wheel((proc.stderr or "") + (proc.stdout or "")):
        proc = dry_run([*base, *specs])
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise PipInstallError(f"pip install --dry-run failed (exit {proc.returncode}): {tail.strip()}")
    try:
        report = json.loads(proc.stdout)
        return [(item["metadata"]["name"], item["metadata"]["version"]) for item in report.get("install") or []]
    except (ValueError, KeyError, TypeError) as exc:
        raise PipInstallError(f"pip's report of what it would install did not read: {exc}") from exc


def _install_to_target(
    deps: Mapping[str, str], target_dir: str, on_line: Optional[Callable[[str], None]], *, no_deps: bool = False,
) -> InstallReport:
    """``pip install --target`` *target_dir* for
    :func:`install_python_deps_to_target`, which holds the tree's lock:
    wheels only, then a build where a dependency has no wheel. With
    *no_deps*, the requirements alone, none of what they need. Where node
    code runs confined, each run starts as node code does
    (:func:`_as_node_code`)."""
    specs = [_spec_argv(name, spec) for name, spec in sorted(deps.items())]
    base = [sys.executable, "-m", "pip", "install", "--no-input",
            "--target", str(target_dir), *(["--no-deps"] if no_deps else [])]

    # Wheels first, so no setup.py runs at all in the common case (#309). A
    # dependency with no wheel for this platform still has to install, so a
    # wheel-only miss falls back to a build - bounded, and as the account pip
    # drops to where it drops to one (_pip_bounds).
    cmd = [*base, WHEEL_ONLY_ARG, *specs]
    log.info("Running %s", " ".join(cmd))
    args, env = _as_node_code(cmd)
    if on_line is not None:
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
        )
        last_lines: list[str] = []
        if proc.stdout is not None:
            for line in proc.stdout:
                stripped = line.rstrip()
                on_line(stripped)
                last_lines.append(stripped)
                if len(last_lines) > 40:
                    last_lines.pop(0)
        # The buffered branch below bounds pip with _PIP_TIMEOUT_SECONDS; this
        # one used a bare wait(), so a mirror that accepts the connection and
        # then never sends EOF pinned the calling thread forever. Reachable
        # over HTTP, not just from the CLI: build_overlay streams, and it sits
        # on the promotion and catalog-install paths.
        try:
            rc = proc.wait(timeout=_PIP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise PipInstallError(
                f"pip timed out after {_PIP_TIMEOUT_SECONDS}s and was killed"
            )
        if rc != 0:
            tail = "\n".join(last_lines)[-2000:]
            if _looks_like_no_wheel(tail):
                log.warning(
                    "No wheel for %s; rebuilding from source. An sdist's "
                    "setup.py executes, so this runs bounded and as the "
                    "account pip drops to, where it drops to one.", sorted(deps),
                )
                return _install_to_target_allowing_builds(
                    base, specs, deps, on_line=on_line,
                )
            raise PipInstallError(
                f"pip install --target failed (exit {rc}): {tail.strip()}"
            )
        return InstallReport(installed=specs, skipped=[])
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=_PIP_TIMEOUT_SECONDS, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise PipInstallError(
            f"pip install --target timed out after {_PIP_TIMEOUT_SECONDS}s "
            f"(packages: {specs})"
        ) from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        if _looks_like_no_wheel(tail):
            log.warning(
                "No wheel for %s; rebuilding from source. An sdist's setup.py "
                "executes, so this runs bounded and as the account pip drops "
                "to, where it drops to one.", sorted(deps),
            )
            return _install_to_target_allowing_builds(base, specs, deps)
        raise PipInstallError(
            f"pip install --target failed (exit {proc.returncode}): {tail.strip()}"
        )
    return InstallReport(installed=specs, skipped=[])


def _install_to_target_allowing_builds(base, specs, deps, *, on_line=None):
    """The fallback: the same install with sdists permitted.

    Reached only when the wheel-only attempt reported that nothing installable
    exists, so this is the case where a build is the only way to get the
    dependency at all. Refusing here would mean Curio could not install a
    dependency that has no wheel for the platform, which is a real and ordinary
    situation, not an attack.

    The build runs through :func:`_bounded`, so it is bounded by rlimits
    and, when the backend is root, runs as the account :func:`_pip_bounds`
    drops to: the system account of the account it is for, where each
    account runs as one of its own, else the execution user when one is
    configured. That is the whole of the containment: it is a uid boundary, not a
    sandbox, and it does not stop a malicious setup.py from using the network.
    """
    cmd = [*base, *specs]
    log.info("Running %s", " ".join(cmd))
    args, env = _as_node_code(cmd)
    if on_line is not None:
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
        )
        last_lines: list[str] = []
        if proc.stdout is not None:
            for line in proc.stdout:
                stripped = line.rstrip()
                on_line(stripped)
                last_lines.append(stripped)
                if len(last_lines) > 40:
                    last_lines.pop(0)
        try:
            rc = proc.wait(timeout=_PIP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise PipInstallError(
                f"pip timed out after {_PIP_TIMEOUT_SECONDS}s and was killed"
            )
        if rc != 0:
            tail = "\n".join(last_lines)[-2000:]
            raise PipInstallError(
                f"pip install --target failed (exit {rc}): {tail.strip()}"
            )
        return InstallReport(installed=specs, skipped=[])

    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=_PIP_TIMEOUT_SECONDS, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise PipInstallError(
            f"pip install --target timed out after {_PIP_TIMEOUT_SECONDS}s "
            f"(packages: {specs})"
        ) from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise PipInstallError(
            f"pip install --target failed (exit {proc.returncode}): {tail.strip()}"
        )
    return InstallReport(installed=specs, skipped=[])


def uninstall_python_deps(names: Iterable[str]) -> UninstallReport:
    """Pip-uninstall *names*. Best-effort — already-missing packages are
    silently ignored (pip exits 0 for "not installed" with --yes).

    The caller decides what may go: a package's removal passes only
    libraries Curio's pip installed (:func:`installed_here`) that nothing
    still asks for (``application/prune.py``).
    """
    names = [n for n in names if n]
    if not names:
        return UninstallReport(removed=[], kept=[])
    # Same argv, same exposure: ``pip uninstall`` also reads ``-r`` and friends.
    for name in names:
        validate_python_requirement(name)
    with _one_run_into():
        return _uninstall_python_deps(names)


def _uninstall_python_deps(names: list[str]) -> UninstallReport:
    """:func:`uninstall_python_deps`, holding this interpreter's lock."""
    cmd = [sys.executable, "-m", "pip", "uninstall", "-y", *names]
    log.info("Running %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=_PIP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise PipInstallError(
            f"pip uninstall timed out after {_PIP_TIMEOUT_SECONDS}s "
            f"(packages: {names})"
        ) from exc

    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise PipInstallError(
            f"pip uninstall failed (exit {proc.returncode}): {tail.strip()}"
        )
    _pip_ran()
    _forget_installed_here(names)
    return UninstallReport(removed=list(names), kept=[])


def _target_dist_infos(target_dir: Path, name: str) -> list[Path]:
    """Every ``*.dist-info`` in *target_dir* whose distribution is *name*.

    Plural deliberately. ``pip install --target`` over an existing tree
    overwrites files but can leave the previous version's dist-info behind, and
    a surviving stale one makes :func:`import_failures_in` report a library as
    installed after it has been removed.
    """
    wanted = _canonical_dist_name(name)
    found: list[Path] = []
    for dist in _libraries_in(target_dir):
        try:
            dist_name = dist.metadata["Name"]
        except Exception:
            dist_name = None
        if not dist_name:
            # No parseable METADATA: fall back to the directory's own name,
            # which pip writes as "<name>-<version>.dist-info".
            base = getattr(dist, "_path", None)
            dist_name = base.name.split("-")[0] if base is not None else None
        if dist_name and _canonical_dist_name(dist_name) == wanted:
            base = getattr(dist, "_path", None)
            if base is not None:
                found.append(Path(base))
    return found


def uninstall_python_deps_from_target(
    names: Iterable[str], target_dir: str,
) -> UninstallReport:
    """Remove *names* from a ``--target`` tree, the way pip does it internally.

    ``pip uninstall`` has no ``--target``. Pointed at one through PYTHONPATH it
    either refuses with "outside environment" and exits 0 - a silent no-op the
    caller reads as success - or, outside a venv, removes the HOST copy. So the
    files come from each distribution's own ``RECORD``, which is the only thing
    that knows which paths belong to which distribution in a target tree
    (``pip._internal.req.req_uninstall`` does the same).

    ``removed`` names distributions whose RECORD was walked; ``kept`` names
    those not found, or found without a readable RECORD, so the caller can log
    rather than claim something it did not do. ``unread`` names those of
    *kept* found with a RECORD that could not be read: each stays as it was,
    its files and its metadata, every dist-info of it, since each RECORD of a
    name is read before any of its files goes (:func:`_records_of`), so a
    later call finds it again and reads its RECORD then
    (``libraries.take_back_after_a_removal`` keeps it in the record of what
    take-backs left for that). Transitive dependencies stay, as they do for
    ``pip uninstall``.

    Holds the tree's lock, as an install into it does (:func:`_one_run_into`).
    """
    from utk_curio.backend.app.common.safe_paths import is_within

    tree = Path(target_dir).resolve()
    removed: list[str] = []
    kept: list[str] = []
    unread: list[str] = []
    with _one_run_into(target_dir):
        for name in names:
            validate_python_requirement(name)
            try:
                records = _records_of(tree, name)
            except OSError:
                unread.append(name)
                kept.append(name)
                continue
            for dist_info, rows in records:
                _remove_one_distribution(dist_info, rows, tree, is_within)
            (removed if any(rows is not None for _dist_info, rows in records) else kept).append(name)
        _prune_empty_dirs(tree)
    return UninstallReport(removed=removed, kept=kept, unread=unread)


def _record_rows(dist_info: Path) -> Optional[list[list[str]]]:
    """The rows of *dist_info*'s RECORD, the list of its files; None when it
    has none (pip killed mid-install). Raises ``OSError`` when it is there
    and cannot be read."""
    import csv

    record = dist_info / "RECORD"
    if not record.is_file():
        return None
    return list(csv.reader(record.read_text(encoding="utf-8", errors="replace").splitlines()))


def _records_of(tree: Path, name: str) -> list[tuple[Path, Optional[list[list[str]]]]]:
    """Each dist-info of *name* in the ``--target`` tree *tree* with its
    RECORD's rows (:func:`_record_rows`), read before any of them goes.
    Raises ``OSError`` when a RECORD of one is there and cannot be read."""
    return [(dist_info, _record_rows(dist_info)) for dist_info in _target_dist_infos(tree, name)]


def _remove_one_distribution(dist_info: Path, rows: Optional[list[list[str]]], tree: Path, is_within) -> None:
    """Unlink one distribution's files in the tree *tree*, as *rows*, its
    RECORD's, list them, then its dist-info.

    A dist-info with no RECORD (*rows* None: pip killed mid-install) still
    gets removed, so the metadata stops claiming an install, but its files
    are left alone: there is no safe way to guess them. Deleting
    ``<tree>/<name>/`` would take a namespace sibling with it. ``pip
    uninstall`` refuses such a distribution too, and with its metadata gone
    nothing names it any more.
    """
    for row in rows or ():
        if not row or not row[0]:
            continue           # a truncated final line has no path
        rel = row[0]
        if os.path.isabs(rel):
            continue
        target = (dist_info.parent / rel)
        try:
            resolved = target.resolve()
        except OSError:
            continue
        if not is_within(resolved, tree):
            continue           # a "../../" row never escapes the tree
        with contextlib.suppress(OSError, IsADirectoryError):
            resolved.unlink()
    shutil.rmtree(dist_info, ignore_errors=True)


def _prune_empty_dirs(root: Path) -> None:
    """Drop ``__pycache__`` leftovers and any directory left empty, bottom-up.

    Only ever removes a directory that is already empty, so a namespace package
    shared with a distribution that is still installed survives.
    """
    for path in sorted(root.rglob("__pycache__"), key=lambda p: -len(p.parts)):
        shutil.rmtree(path, ignore_errors=True)
    for path in sorted(
        (p for p in root.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)
    ):
        try:
            path.rmdir()
        except OSError:
            pass               # not empty, which is the common case

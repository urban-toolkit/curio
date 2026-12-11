"""Filesystem-backed agent **definition** store.

Agent definitions are immutable artifacts on disk, exactly like node packages —
Curio keeps catalog state on the filesystem (datasets, packages), reserving the
database for users and the project index only. A definition lives in a directory
named ``<agentId>@<major>``, the major of its version, holding ``manifest.json``
(validated by ``app/agents/manifest.py``) and a ``prompts/`` directory.

This module resolves and lists definitions under a user's store, and writes
each one whole (:func:`write_definition_atomic`) under the account's lock
(:func:`writing`), reusing the same ``.curio/users/<user_key>/`` root as node
packages and the shared path-containment guard in
``app/common/safe_paths.py``. Companion modules:
``imports.py`` (the account-level "My Imports" registry) and ``project_agents.py``
(the per-project installed-template lockfile).

User-facing overview: ``docs/AGENT-CATALOG.md``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.backend.app.common.safe_paths import PathTraversalError, is_within, resolve_base
from utk_curio.backend.app.common.user_storage import (
    user_key_segment as _user_key_segment,
    users_base as _users_base,
)

from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain.manifest import (
    AGENT_ID_RE,
    MAJOR_RE,
    AgentManifest,
    AgentManifestError,
    load_agent_manifest,
)
from utk_curio.common import json_text

log = logging.getLogger(__name__)

#: ``common.file_locks`` namespace of the lock a write of an account's store
#: holds (:func:`writing`).
_WRITE_LOCK_NAMESPACE = "agent-store"

# On-disk directory for one definition: ``<agentId>@<major>`` (the id and the
# major grammars come straight from the manifest module so the dir name and
# the manifest can never disagree on what a valid coordinate looks like).
AGENT_DIR_RE = re.compile(
    AGENT_ID_RE.pattern[:-1] + r"@" + MAJOR_RE.pattern[1:]
)


def parse_agent_dir_name(dir_name: str) -> tuple[str, int]:
    """Split ``<agentId>@<major>`` into ``(agent_id, major)``; validate first."""
    if not isinstance(dir_name, str) or not AGENT_DIR_RE.match(dir_name):
        raise AgentManifestError(
            f"invalid agent directory name {dir_name!r}; expected '<agentId>@<major>' "
            f"matching {AGENT_DIR_RE.pattern}"
        )
    agent_id, major = dir_name.rsplit("@", 1)
    return agent_id, int(major)


def user_agents_dir(user_key: str) -> Path:
    """Return ``.../users/<user_key>/agents/`` (may not exist yet)."""
    return _users_base() / _user_key_segment(user_key) / "agents"


def agent_definition_dir(user_key: str, dir_name: str) -> Path:
    """Resolve a single ``<agentId>@<major>`` under a user's agent store.

    Validates the directory name against :data:`AGENT_DIR_RE` and the shared
    containment check before returning, mirroring ``packages.storage.package_dir``.
    """
    parse_agent_dir_name(dir_name)  # raises on malformed names
    base = resolve_base(user_agents_dir(user_key))
    target = (base / dir_name).resolve()
    # The store is resolved once per account (resolve_base), the folder on
    # every lookup; is_within would resolve each again, a walk of every
    # component with an lstat each, on every lookup of an agent.
    if not target.is_relative_to(base):
        raise PathTraversalError(
            f"Path traversal blocked: agent path {target!s} escapes base {base!s}"
        )
    return target


@contextmanager
def writing(user_key: str) -> Iterator[None]:
    """Hold the account's lock for writing its store: one write of a copy of
    an agent at a time, the check of what the store holds and the write that
    follows it together, across every backend process (``exclusive_lock``).
    Two rewrites of one copy at once would otherwise swap its folder
    together, and one of them would fail.

    A reader takes no lock: every write lands whole
    (:func:`write_definition_atomic`). Nothing done under it takes another
    lock, and an account's seeding of its default agents takes it inside its
    own (``imports.seeding``), never the other way round."""
    folder = _users_base() / _user_key_segment(user_key)
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(folder / ".agents.lock", namespace=_WRITE_LOCK_NAMESPACE, key=str(user_key)):
        yield


def read_definition_bundle(user_key: str, dir_name: str) -> dict | None:
    """The full on-disk definition: its manifest and every prompt asset.

    The inverse of :func:`write_definition_atomic`, and the thing the product
    had no way to do at all. There was an import path for agents
    (``POST /api/agents/imports/upload``) with no export on the other side, so a
    definition could go into a Curio and never come back out, and the "View
    details" screen could describe an agent's prompts only by not showing them.

    Returns ``{"manifest": {...}, "prompts": {"prompts/x.txt": "..."}}`` with
    prompt keys relative to the definition directory - the exact shape
    ``write_definition_atomic`` and ``upload_import`` consume, so the two
    round-trip. ``None`` when there is no such definition.
    """
    return read_definition_bundle_from_dir(agent_definition_dir(user_key, dir_name))


def read_definition_bundle_from_dir(target: Path, *, carry_shared: bool = True) -> dict | None:
    """The bundle for a definition directory wherever it lives.

    Factored out of :func:`read_definition_bundle` so the shared published
    catalog can be read the same way (#275); the user store is one location a
    definition may be in, not the only one. A page the manifest names as
    Curio's (``curio:<path>``) travels as a file of its own, its rendered text
    (``builtin.carry_shared_prompts``), as every other prompt does, unless
    *carry_shared* is false: a copy that stays in this Curio keeps the name.
    """
    manifest_path = target / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json_text.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    prompts: dict[str, str] = {}
    for path in sorted(target.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        # Skip anything that is not text we could hand back to an import.
        if path.suffix.lower() not in {".txt", ".md"}:
            continue
        try:
            prompts[path.relative_to(target).as_posix()] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    if not carry_shared or not isinstance(manifest, dict):
        return {"manifest": manifest, "prompts": prompts}
    return builtin.carry_shared_prompts(manifest, prompts)


def load_installed_agent_definition(user_key: str, dir_name: str) -> AgentManifest | None:
    """Load one installed definition by dir name, or ``None`` if absent."""
    target = agent_definition_dir(user_key, dir_name)
    if not (target / "manifest.json").is_file():
        return None
    return load_agent_manifest(target)


def list_installed_agent_definitions(user_key: str) -> list[AgentManifest]:
    """Load every valid definition in the user's store, sorted by id then major.

    A directory whose manifest is missing or invalid is skipped with a warning
    rather than raising — one bad artifact must never make the whole store
    unreadable (same tolerance the packages/defaults readers use).
    """
    base = user_agents_dir(user_key)
    if not base.is_dir():
        return []
    out: list[AgentManifest] = []
    for child in base.iterdir():
        if not child.is_dir() or not AGENT_DIR_RE.match(child.name):
            continue
        try:
            out.append(load_agent_manifest(child))
        except AgentManifestError:
            log.warning("Skipping invalid agent definition at %s", child, exc_info=True)
    out.sort(key=lambda m: (m.agent_id, m.major))
    return out


def write_definition_atomic(
    user_key: str,
    dir_name: str,
    manifest: dict,
    prompt_files: dict[str, str],
    *,
    replace: bool = False,
) -> Path:
    """Write a definition into the user store whole: ``manifest.json`` and its
    prompt assets. Every copy in a store is written so: an upload (memo
    dev/36), a copy of a published agent and a copy of one Curio ships
    (``catalog._materialize_definition``).

    Stages the definition in a temp directory inside the user's agents store and
    ``os.replace``s it into place, so a failed or interrupted write never leaves
    a partially visible artifact (``RISK-IMPORT-001``), and a request that reads
    the store meanwhile finds no copy, the old one or the new one. Refuses to
    replace an existing definition unless *replace*: one ``<agentId>@<major>``
    folder holds one version at a time, so a newer version of the same major
    takes it, as a node package's Update takes its own, and the caller decides
    when (a version itself is immutable, ``DEC-029``). The old folder is moved
    aside first and put back if the swap fails. The caller holds the account's
    lock (:func:`writing`) across its look at the store and this write.
    """
    target = agent_definition_dir(user_key, dir_name)  # validated + contained
    files = {"manifest.json": json_text.dumps(manifest, indent=2, ensure_ascii=False) + "\n", **prompt_files}
    return write_folder_atomic(user_agents_dir(user_key), target, files, replace=replace)


def write_folder_atomic(base: Path, target: Path, files: dict[str, str | bytes], *,
                        replace: bool = False) -> Path:
    """Write *files*, each a path inside the folder to its text or bytes, as
    the folder *target* of *base*, all at once: an agent definition
    (:func:`write_definition_atomic`) or a skill an account brought
    (``user_skills.py``).

    The folder is staged in a hidden folder of *base* and ``os.replace``d into
    place, so a failed or interrupted write never leaves a part of it visible
    (``RISK-IMPORT-001``). An existing *target* is refused with
    ``FileExistsError`` unless *replace*; it is then moved aside first and put
    back if the swap fails. Each path must stay inside the folder."""
    import errno
    import os
    import shutil
    import tempfile

    if target.exists() and not replace:
        raise FileExistsError(f"{target.name!r} already exists")
    base.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".upload-", dir=base))
    retired = Path(tempfile.mkdtemp(prefix=".replaced-", dir=base))
    try:
        for rel, content in files.items():
            dest = (staging / rel).resolve()
            if not is_within(dest, staging.resolve()):
                raise PathTraversalError(
                    f"Path traversal blocked: {rel!r} escapes {staging!s}"
                )
            dest.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                dest.write_bytes(content)
            else:
                dest.write_text(content, encoding="utf-8")
        old = retired / "old"
        if target.exists():
            os.replace(target, old)
        try:
            os.replace(staging, target)
        except Exception as exc:
            if old.exists():
                os.replace(old, target)
            if not replace and isinstance(exc, OSError) and exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                # Another write put the folder there after the check above.
                raise FileExistsError(f"{target.name!r} already exists") from exc
            raise
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(retired, ignore_errors=True)
    return target

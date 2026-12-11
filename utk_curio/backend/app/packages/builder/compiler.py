"""Pinned deterministic behavior compiler (memo dev/89 §3.5).

Compiles a draft's JS/TS/TSX behavior entries into ONE
``scripts/behaviors.js`` inside a restricted build workspace, offline, using
the deployment-pinned toolchain — never the repository's ambient Node.

**Toolchain pinning.** ``CURIO_BUILD_ESBUILD`` names the pinned esbuild
binary for this deployment; its probed version is recorded in the build
provenance. No toolchain configured = an honest failed compile ("toolchain
not configured"), the same fail-closed posture as the JS registry
(build_deps) — never a fallback to whatever ``node`` happens to be on PATH.

**Runtime externals contract** (docs/EXTENDING.md §5, one truth with
``webpack.packages.config.js``): ``react`` / ``react-dom`` / ``reactflow``
resolve to the HOST's ``window.React`` / ``window.ReactDOM`` /
``window.ReactFlow``, and ``@curio/package-runtime`` resolves to
``window.curio`` — via generated shim modules aliased into the bundle, so a
package can never ship a second React copy (the rules-of-hooks failure the
contract exists to prevent). A lockfile that somehow carries an external is
refused here again (defence in depth over build_deps' block).

**Determinism.** Fixed flags (iife, es2020, utf8 charset, no sourcemap, no
legal comments, production define), entry ordering = the request's declared
``behaviorEntries`` order, and dependencies materialized ONLY from the
resolver's SRI-verified tarball cache. Identical inputs + identical
toolchain version → byte-identical bundles.
"""

from __future__ import annotations

import itertools
import logging
import os
import subprocess
import tarfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from utk_curio.backend.app.common import safe_archive
from utk_curio.backend.app.packages.builder.deps import RUNTIME_EXTERNALS
from utk_curio.backend.app.packages.infrastructure.workspace import system_path_env
from utk_curio.backend.app.packages.builder.models import PackageBuildRequest
from utk_curio.backend.app.packages.infrastructure.workspace import (
    BuildWorkspace,
    WorkerLimits,
    collect_outputs,
    run_worker,
)

log = logging.getLogger(__name__)

BUNDLE_ARCHIVE_PATH = "scripts/behaviors.js"

# Host-global shims (the EXTENDING.md §5 contract). Aliased into the bundle
# so bare imports of the externals resolve to the host singletons at runtime.
_EXTERNAL_SHIMS: dict[str, str] = {
    "react": "module.exports = window.React;\n",
    "react-dom": "module.exports = window.ReactDOM;\n",
    "reactflow": "module.exports = window.ReactFlow;\n",
    "@curio/package-runtime": "module.exports = window.curio;\n",
}

# Extraction bounds for cached dependency tarballs (mirrors the installer's
# per-file/total posture; a dependency is code + small assets, never data).
_MAX_TAR_MEMBER_BYTES = 8 * 1024 * 1024
_MAX_TAR_TOTAL_BYTES = 64 * 1024 * 1024
#: The most bytes a dependency tarball's tar may hold once its gzip is
#: decompressed: its files, within :data:`_MAX_TAR_TOTAL_BYTES`, and as much
#: again for their headers. The tar reader holds each header whole in
#: memory, a PAX header among them, so the tar is bounded before it is read
#: (:func:`_tar_of`).
_MAX_TAR_STREAM_BYTES = 2 * _MAX_TAR_TOTAL_BYTES
#: The most members a dependency tarball's tar may hold, its folders among
#: them. A member with no bytes takes only its 512-byte header, so within
#: :data:`_MAX_TAR_STREAM_BYTES` a tar could hold about 260,000 empty files,
#: each written as a file of its own. The members are listed up to this many
#: and one more, and a tar that holds more is refused before any of its
#: files is written (:func:`_extract_tarball`).
_MAX_TAR_MEMBERS = 50_000


class CompileError(ValueError):
    """Raised on compiler misuse or unsafe dependency materialization."""


@dataclass(frozen=True)
class CompilerToolchain:
    """The deployment-pinned compiler (dev/89 §3.5)."""

    esbuild_path: str
    version: str


@dataclass(frozen=True)
class CompileResult:
    status: str  # "ok" | "failed"
    bundle: bytes | None
    toolchain_version: str
    log_tail: str = ""
    warnings: tuple[str, ...] = ()


def toolchain_from_env() -> CompilerToolchain | None:
    """Resolve the pinned toolchain from ``CURIO_BUILD_ESBUILD``, probing its
    version for provenance. Returns None when unconfigured or unusable."""
    path = (os.environ.get("CURIO_BUILD_ESBUILD") or "").strip()
    if not path:
        return None
    try:
        probe = subprocess.run(  # noqa: S603 — operator-pinned binary, fixed argv
            [path, "--version"],
            capture_output=True, text=True, timeout=10,
            env=system_path_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("CURIO_BUILD_ESBUILD %r is not runnable: %s", path, exc)
        return None
    version = (probe.stdout or probe.stderr or "").strip().splitlines()[:1]
    if probe.returncode != 0 or not version:
        log.warning("CURIO_BUILD_ESBUILD %r failed the version probe", path)
        return None
    return CompilerToolchain(esbuild_path=path, version=f"esbuild/{version[0]}")


# ---------------------------------------------------------------------------
# Dependency materialization (offline, from the verified cache)
# ---------------------------------------------------------------------------

def _module_dir(node_modules: Path, name: str) -> Path:
    target = node_modules.joinpath(*name.split("/"))
    resolved_base = node_modules.resolve()
    if not str(target.resolve()).startswith(str(resolved_base) + os.sep):
        raise CompileError(f"dependency name {name!r} escapes node_modules")
    return target


def _tar_of(name: str, cached: Path, target: Path) -> Path:
    """The tar of dependency *name*'s cached tarball *cached*: its gzip
    decompressed at *target*, up to :data:`_MAX_TAR_STREAM_BYTES` and
    refused past them (``safe_archive.gunzip``); or *cached* itself when it
    is no gzip, a tar no bigger than its fetch."""
    with open(cached, "rb") as handle:
        head = handle.read(len(safe_archive.GZIP_MAGIC))
    if head != safe_archive.GZIP_MAGIC:
        return cached
    caps = safe_archive.Caps(max_member_bytes=_MAX_TAR_STREAM_BYTES, max_total_bytes=_MAX_TAR_STREAM_BYTES)
    try:
        safe_archive.gunzip(cached, target, caps, name=name)
    except safe_archive.ArchiveRefused as exc:
        raise CompileError(f"cached dependency tarball is refused: {exc}") from exc
    return target


def _unreadable(name: str, why) -> CompileError:
    """The refusal of dependency *name*'s tarball whose tar cannot be read,
    for *why*, in words that name *name*, as its gzip's refusal does
    (:func:`_tar_of`)."""
    return CompileError(f"cached dependency tarball is unreadable: {name!r} could not be read as tar ({why})")


def _listed(name: str, tf: tarfile.TarFile) -> list[tarfile.TarInfo]:
    """The members of dependency *name*'s tar *tf*, listed up to
    :data:`_MAX_TAR_MEMBERS` and one more. A header the listing cannot read
    refuses the tarball (:func:`_unreadable`), one tarfile raises for, as a
    bad header after a GNU long name or a PAX header (``ReadError``), or a
    PAX header's sparse size that is no number or a size past what a file
    can seek to (``ValueError``), and one at which tarfile ends the listing
    with no error, as it does for any other bad header past the first. So
    where the listing ends, the 512 bytes of the next header
    (``tf.offset``) must be zeros, the end of the archive, or past the end
    of the tar."""
    try:
        members = list(itertools.islice(tf, _MAX_TAR_MEMBERS + 1))
    except (tarfile.TarError, ValueError) as exc:
        raise _unreadable(name, exc) from exc
    if len(members) <= _MAX_TAR_MEMBERS:
        tf.fileobj.seek(tf.offset)
        if tf.fileobj.read(tarfile.BLOCKSIZE).strip(tarfile.NUL):
            raise _unreadable(name, f"the header at byte {tf.offset:,} could not be read")
    return members


def _extract_tarball(package: str, tar: Path, dest: Path) -> None:
    """Extract dependency *package*'s npm tarball's tar, *tar*
    (:func:`_tar_of`), safely: regular files only, no links, no traversal,
    the conventional ``package/`` prefix stripped, size caps, and at most
    :data:`_MAX_TAR_MEMBERS` members, listed before any file is written: a
    tar that holds more is refused in words that name the cap, and one with
    a header its open or its listing cannot read in words that name
    *package* (:func:`_listed`)."""
    total = 0
    try:
        tf = tarfile.open(tar, mode="r:")
    except (tarfile.TarError, ValueError) as exc:
        raise _unreadable(package, exc) from exc
    with tf:
        members = _listed(package, tf)
        if len(members) > _MAX_TAR_MEMBERS:
            raise CompileError(f"dependency tarball holds more than {_MAX_TAR_MEMBERS:,} members")
        for member in members:
            if member.isdir():
                continue
            if not member.isfile():
                raise CompileError(
                    f"dependency tarball member {member.name!r} is not a regular "
                    "file (links/devices refused)"
                )
            name = member.name
            parts = [p for p in name.split("/") if p]
            if not parts or any(p in (".", "..") for p in parts) or name.startswith("/"):
                raise CompileError(f"dependency tarball member {name!r} is unsafe")
            if parts[0] == "package":
                parts = parts[1:]  # npm convention
            if not parts:
                continue
            if member.size > _MAX_TAR_MEMBER_BYTES:
                raise CompileError(f"dependency tarball member {name!r} exceeds the size cap")
            total += member.size
            if total > _MAX_TAR_TOTAL_BYTES:
                raise CompileError("dependency tarball exceeds the total size cap")
            out = dest.joinpath(*parts)
            resolved_dest = dest.resolve()
            if not str(out.resolve()).startswith(str(resolved_dest) + os.sep):
                raise CompileError(f"dependency tarball member {name!r} escapes its module dir")
            out.parent.mkdir(parents=True, exist_ok=True)
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            out.write_bytes(extracted.read())


def materialize_node_modules(
    workspace: BuildWorkspace, js_lock: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Extract every SRI-verified cached tarball into ``work/node_modules/``.

    Only entries the resolver cached are materialized; an entry without a
    ``cached`` path is a resolver-phase bug surfaced loudly, and a runtime
    external in the lock is refused outright (defence in depth).
    """
    node_modules = workspace.work_dir / "node_modules"
    materialized: list[str] = []
    for name in sorted(js_lock):
        if name.lower() in RUNTIME_EXTERNALS:
            raise CompileError(
                f"lockfile carries runtime external {name!r} — refused; host "
                "singletons are never bundled"
            )
        entry = js_lock[name]
        cached_rel = entry.get("cached")
        if not isinstance(cached_rel, str) or not cached_rel:
            raise CompileError(
                f"lock entry {name!r} has no verified cached tarball — the "
                "resolve phase must run (with a cache dir) before compiling"
            )
        cached = (workspace.cache_dir / cached_rel).resolve()
        if not str(cached).startswith(str(workspace.cache_dir.resolve()) + os.sep):
            raise CompileError(f"lock entry {name!r} cache path escapes the cache dir")
        if not cached.is_file():
            raise CompileError(f"lock entry {name!r} cached tarball is missing")
        dest = _module_dir(node_modules, name)
        dest.mkdir(parents=True, exist_ok=True)
        tar = _tar_of(name, cached, workspace.work_dir / f"dependency-{len(materialized):06d}.tar")
        try:
            _extract_tarball(name, tar, dest)
        finally:
            if tar != cached:
                tar.unlink(missing_ok=True)
        materialized.append(name)
    return materialized


# ---------------------------------------------------------------------------
# Compile
# ---------------------------------------------------------------------------

def _write_shims(workspace: BuildWorkspace) -> dict[str, Path]:
    shim_dir = workspace.work_dir / "__shims__"
    shim_dir.mkdir(exist_ok=True)
    out: dict[str, Path] = {}
    for name, body in _EXTERNAL_SHIMS.items():
        path = shim_dir / (name.replace("/", "__") + ".js")
        path.write_text(body, encoding="utf-8")
        out[name] = path
    return out


def _write_generated_entry(workspace: BuildWorkspace, request: PackageBuildRequest) -> Path:
    """One generated entry importing each behavior entry in DECLARED order —
    the fixed source ordering the determinism contract requires."""
    lines = [
        "// generated by the Curio package builder — imports each behavior",
        "// entry in the request's declared order (deterministic).",
    ]
    for rel in request.behavior_entries:
        source = workspace.input_dir / rel
        lines.append(f"import {json_string(str(source))};")
    entry = workspace.work_dir / "__entry__.gen.js"
    entry.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entry


def json_string(value: str) -> str:
    import json

    return json.dumps(value)


def compile_behavior_bundle(
    workspace: BuildWorkspace,
    request: PackageBuildRequest,
    js_lock: Mapping[str, Mapping[str, Any]],
    *,
    toolchain: CompilerToolchain | None,
    limits: WorkerLimits | None = None,
    cancel: threading.Event | None = None,
) -> CompileResult:
    """Compile the request's behavior entries into one deterministic bundle.

    Returns a :class:`CompileResult` — a compile failure is data for the job
    record, never an exception (misuse and unsafe materialization DO raise
    :class:`CompileError`). The workspace's inputs must already be populated
    and the resolver's verified cache in place.
    """
    if not request.behavior_entries:
        raise CompileError("request has no behavior entries — nothing to compile")
    if toolchain is None:
        return CompileResult(
            status="failed", bundle=None, toolchain_version="unconfigured",
            log_tail=(
                "no pinned compiler toolchain is configured for this deployment "
                "(CURIO_BUILD_ESBUILD) — custom behavior cannot be built; the "
                "ambient Node installation is never used"
            ),
        )

    materialize_node_modules(workspace, js_lock)
    shims = _write_shims(workspace)
    entry = _write_generated_entry(workspace, request)
    outfile = workspace.output_dir / "scripts" / "behaviors.js"
    outfile.parent.mkdir(parents=True, exist_ok=True)

    argv = [
        toolchain.esbuild_path,
        str(entry),
        "--bundle",
        "--format=iife",
        "--platform=browser",
        "--target=es2020",
        "--charset=utf8",
        "--legal-comments=none",
        # No --sourcemap flag AT ALL = no sourcemap (the fixed policy);
        # "--sourcemap=false" is not a valid esbuild value (found against
        # the real 0.28 binary — the fake toolchain could never catch it).
        "--log-level=warning",
        '--define:process.env.NODE_ENV="production"',
        f"--outfile={outfile}",
    ]
    for name, shim_path in sorted(shims.items()):
        argv.append(f"--alias:{name}={shim_path}")

    worker = run_worker(
        workspace, argv,
        limits=limits or WorkerLimits(),
        cancel=cancel,
        extra_env={"NODE_ENV": "production"},
    )
    log_tail = (worker.stderr_tail or "") + (worker.stdout_tail or "")
    if worker.status != "ok":
        # A refused worker never started: its words alone say why.
        return CompileResult(
            status="failed", bundle=None, toolchain_version=toolchain.version,
            log_tail=log_tail if worker.status == "refused"
            else f"compiler {worker.status} (exit {worker.exit_code}): {log_tail}",
        )

    outputs = collect_outputs(workspace)
    bundle = outputs.pop(BUNDLE_ARCHIVE_PATH, None)
    if bundle is None or not bundle.strip():
        return CompileResult(
            status="failed", bundle=None, toolchain_version=toolchain.version,
            log_tail=f"compiler exited 0 but produced no {BUNDLE_ARCHIVE_PATH}: {log_tail}",
        )
    if outputs:
        # A pinned compiler with fixed flags writes exactly one file; anything
        # else is refused rather than silently packaged (dev/89 §3.6).
        return CompileResult(
            status="failed", bundle=None, toolchain_version=toolchain.version,
            log_tail=(
                "compiler produced unexpected outputs "
                f"{sorted(outputs)} alongside {BUNDLE_ARCHIVE_PATH} — refused"
            ),
        )
    warnings = tuple(
        line for line in (worker.stderr_tail or "").splitlines() if line.strip()
    )[:20]
    return CompileResult(
        status="ok", bundle=bundle, toolchain_version=toolchain.version,
        log_tail=log_tail, warnings=warnings,
    )

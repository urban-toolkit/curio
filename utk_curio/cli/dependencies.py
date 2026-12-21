"""Dependencies installed at launch: pip, package manifests, the sandbox's
Node.js packages, and DuckDB's extensions."""

import os
import shutil
import subprocess
import sys
import threading

from pathlib import Path

from utk_curio.cli.frontend_build import (
    NODE_MAJOR,
    _node_tree_is_stale,
    _read_node_version,
    _write_node_stamp,
)
from utk_curio.cli.lifecycle import shell_required
from utk_curio.cli.logs import (
    COLOR_BACKEND,
    COLOR_SANDBOX,
    log_always,
    log_error,
    log_info,
    log_warning,
)
from utk_curio.common import env_flags


#: The one Python Curio runs on: ``requires-python`` in ``pyproject.toml``.
PYTHON_VERSION = (3, 12)


def require_supported_python():
    """Refuse to set up or start Curio on another Python than
    :data:`PYTHON_VERSION`.

    ``pip install utk-curio`` refuses it already, but a clone does not: on
    3.11 every library installs, and the start then fails in its database
    migration with a ``SyntaxError`` in the backend's code, which reads as a
    bug in Curio. Exits 1 before anything is installed or started.
    """
    running = tuple(sys.version_info[:2])
    if running == PYTHON_VERSION:
        return
    supported = "%d.%d" % PYTHON_VERSION
    log_error(
        f"Python {running[0]}.{running[1]} detected; Curio requires Python {supported}. "
        f"Make an environment with it, for example 'conda create -n curio python={supported}' "
        f"or 'uv venv --seed -p {supported}', then retry."
    )
    sys.exit(1)


def seed_duckdb_extensions():
    """Put Curio's copy of DuckDB's spatial extension where duckdb-wasm looks.

    autk-db's ``init()`` runs ``INSTALL spatial; LOAD spatial;``. In Node,
    duckdb-wasm keeps installed extensions under
    ``~/.duckdb/extensions/<repository>/<version>/<platform>/`` and only
    downloads one that is not there — so seeding that directory from
    Curio's copy (``node_runtime.duckdb_extensions_dir``) means a node never reaches
    extensions.duckdb.org: no 23 MB download on a cold container, nothing to
    flake (#318), and an offline install still runs Autark nodes.

    Copies only what is missing, and never fails a launch: without it the
    extension is downloaded exactly as before.
    """
    import shutil
    from pathlib import Path

    from utk_curio.sandbox.util import node_runtime

    source_root = node_runtime.duckdb_extensions_dir()
    if not source_root.is_dir():
        return
    target_root = Path.home() / node_runtime.DUCKDB_EXTENSIONS_HOME
    seeded = []
    try:
        for source in source_root.rglob("*.wasm"):
            target = target_root / source.relative_to(source_root)
            if target.is_file() and target.stat().st_size == source.stat().st_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            seeded.append(str(target.relative_to(target_root)))
    except OSError as exc:
        log_warning(f"[DuckDB] could not seed the spatial extension ({exc}); "
                    f"it will be downloaded on demand instead")
        return
    if seeded:
        log_always(f"[DuckDB] seeded extension(s) into {target_root}: {', '.join(seeded)}")


def _skip_dep_install() -> bool:
    """``CURIO_SKIP_DEP_INSTALL=1``: trust the environment as it is.

    The parallel e2e driver starts several backend+sandbox pairs from one
    checkout. Without this every launcher would run ``pip install`` into the
    same interpreter and ``npm install`` into the same ``node_modules`` at the
    same time. The driver does one warm-up (``curio.py setup`` and a root
    ``npm install``) before the first pair starts.

    Read by the rule the backend's settings read a flag by
    (``env_flags.flag``), off by default.
    """
    return env_flags.flag("CURIO_SKIP_DEP_INSTALL")


def _seeds_examples() -> bool:
    """Whether this launch seeds the bundled examples: ``CURIO_SEED_EXAMPLES``
    is ``1``, as ``--with-examples`` writes it. Every other word is off, as
    it always was here: one the backend's rule takes for on
    (``env_flags.flag``), ``true`` or ``yes``, does not turn it on."""
    return os.environ.get("CURIO_SEED_EXAMPLES") == "1"


#: What fails without the sandbox's Node.js packages.
_WITHOUT_NODE_PACKAGES = "Autark data nodes and OpenStreetMap downloads will fail"


def _ensure_root_node_modules(project_root: str) -> None:
    """Install the sandbox's Node.js packages (``@urban-toolkit/autk-db``),
    which Autark data nodes and OpenStreetMap downloads run, with ``npm install
    --prefix`` the folder ``node_runtime.nodejs_dir`` names for *project_root*,
    the folder that holds ``utk_curio/``.

    npm runs only in a folder that holds Curio's package.json: pointed at
    site-packages, npm takes the nearest folder above with a package.json or a
    node_modules as its project (``<env>/lib`` in a conda environment) and
    empties its node_modules.
    """
    if shutil.which("npm") is None:
        log_warning(
            "[Sandbox] npm not found in PATH, so the sandbox's Node.js packages are not "
            f"installed and {_WITHOUT_NODE_PACKAGES}. Install Node.js {NODE_MAJOR}."
        )
        return

    folder = _sandbox_nodejs_folder(Path(project_root))
    if folder is None:
        return

    # An unreadable version leaves the tree alone rather than wiping it on a
    # guess. An out-of-date one never reaches here: _require_supported_node
    # stops the launch before any server starts.
    node_version_raw, node_major = _read_node_version()
    if node_version_raw and _node_tree_is_stale(str(folder), node_major):
        log_info(
            f"[Sandbox] {folder / 'node_modules'} was installed by a different Node.js "
            f"major; reinstalling for Node.js {node_major}...",
            COLOR_SANDBOX, 0,
        )
        shutil.rmtree(folder / "node_modules", ignore_errors=True)

    # Run npm install unconditionally (mirrors the frontend's check_install_build):
    # it's idempotent and fast when the lockfile is already satisfied, and it
    # self-heals when Curio's package.json bumps @urban-toolkit/autk-db. Gating
    # on the autk-db directory merely *existing* (the previous behavior) skipped
    # the update and left the sandbox on a stale version whose API differs,
    # silently breaking server-side data loading.
    log_info(
        f"[Sandbox] Ensuring the sandbox's Node.js packages (@urban-toolkit/autk-db) in {folder}...",
        COLOR_SANDBOX, 0,
    )
    try:
        subprocess.run(
            ["npm", "install", "--prefix", str(folder), "--no-audit", "--no-fund"],
            check=True, cwd=str(folder), shell=shell_required,
        )
    except subprocess.CalledProcessError as e:
        log_error(
            f"[Sandbox] 'npm install' failed in {folder} (exit code {e.returncode}). "
            f"{_WITHOUT_NODE_PACKAGES}."
        )
    except Exception as e:
        log_error(f"[Sandbox] Failed to run 'npm install' in {folder}: {e}")
    else:
        if node_major:
            _write_node_stamp(str(folder), node_major)


def _sandbox_nodejs_folder(root: Path) -> Path | None:
    """The folder npm installs the sandbox's Node.js packages in, or None after
    logging why there is none: *root* when it holds Curio's package.json, else
    ``nodejs/`` in Curio's state directory, not a link, with the package.json
    and package-lock.json the package ships written into it, and beside them
    each file that package.json installs a package from (the vendored autk-db),
    taken from where the package holds it under *root*."""
    from utk_curio.sandbox.util import node_runtime

    folder = node_runtime.nodejs_dir(root)
    if folder == root:
        return root.resolve()
    shipped = root / node_runtime.SHIPPED_PACKAGE_FILES
    for name in node_runtime.PACKAGE_FILES:
        if not (shipped / name).is_file():
            log_error(
                f"[Sandbox] {shipped / name} is missing, so npm is not run and "
                f"{_WITHOUT_NODE_PACKAGES}. Install Curio from its release on PyPI, or start "
                f"it from a clone."
            )
            return None
    if not node_runtime.is_curio_package_json(shipped / "package.json"):
        log_error(
            f"[Sandbox] {shipped / 'package.json'} is not Curio's, so npm is not run and "
            f"{_WITHOUT_NODE_PACKAGES}."
        )
        return None
    try:
        local = node_runtime.local_package_files(shipped / "package.json")
    except ValueError as exc:
        log_error(f"[Sandbox] {exc}, so npm is not run and {_WITHOUT_NODE_PACKAGES}.")
        return None
    for relative in local:
        if not (root / relative).is_file():
            log_error(
                f"[Sandbox] {root / relative}, which Curio's package.json installs a package from, "
                f"is missing, so npm is not run and {_WITHOUT_NODE_PACKAGES}. Install Curio from "
                f"its release on PyPI, or start it from a clone."
            )
            return None
    links = [path for path in (folder, folder / "node_modules") if path.is_symlink()]
    if links:
        log_error(
            f"[Sandbox] {links[0]} is a link to {links[0].resolve()}, so npm is not run and "
            f"{_WITHOUT_NODE_PACKAGES}. Remove the link; the next start creates the folder."
        )
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        copies = [(shipped / name, folder / name) for name in node_runtime.PACKAGE_FILES]
        copies += [(root / relative, folder / relative) for relative in local]
        for source, target in copies:
            data = source.read_bytes()
            if target.is_file() and not target.is_symlink() and target.read_bytes() == data:
                continue
            _make_folders_inside(folder, target.parent)
            partial = target.parent / f".{target.name}.partial"
            partial.write_bytes(data)
            os.replace(partial, target)
    except OSError as exc:
        log_error(
            f"[Sandbox] Could not write Curio's package.json into {folder} ({exc}), so npm is "
            f"not run and {_WITHOUT_NODE_PACKAGES}."
        )
        return None
    _remove_vendored_autark(folder, local)
    return folder.resolve()


def _make_folders_inside(folder: Path, inner: Path) -> None:
    """Make *inner*, a folder under *folder*, and the folders between them;
    raise OSError for one of those that is a link, which could lead out."""
    path = folder
    for part in inner.relative_to(folder).parts:
        path = path / part
        if path.is_symlink():
            raise OSError(f"{path} is a link to {path.resolve()}")
        path.mkdir(exist_ok=True)


#: Where a launcher writes the vendored Autark's tarballs in ``nodejs/`` of
#: Curio's state (about 19 MB each), beside the package.json that installs
#: from them. One that package.json no longer names, an older launcher left.
_VENDORED_AUTARK = Path("utk_curio", "frontend", "urban-workflows", "vendor", "autark")


def _remove_vendored_autark(folder: Path, local=()) -> None:
    """Remove what an older launcher left of the vendored Autark in *folder*,
    Curio's state copy (``_VENDORED_AUTARK``). When Curio's package.json
    installs from a file there (*local*, as ``node_runtime.local_package_files``
    names them), everything else the folder holds goes; when it installs from
    none, the folder goes, with each folder above it that then holds nothing.
    A link is never followed: one on the way leaves everything as it is, and
    the vendored folder as a link is removed itself unless Curio installs
    from it. Never fails a launch."""
    leftover = folder / _VENDORED_AUTARK
    parts = _VENDORED_AUTARK.parts
    on_the_way = [folder.joinpath(*parts[:depth]) for depth in range(1, len(parts))]
    named = {folder / relative for relative in local}
    try:
        if any(path.is_symlink() for path in on_the_way) or not (leftover.is_symlink() or leftover.exists()):
            return
        if any(path.parent == leftover for path in named):
            if leftover.is_symlink():
                return
            removed = [path for path in sorted(leftover.iterdir()) if path not in named]
            for path in removed:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
        else:
            removed = [leftover]
            if leftover.is_dir() and not leftover.is_symlink():
                shutil.rmtree(leftover)
            else:
                leftover.unlink()
            for path in reversed(on_the_way):
                if any(path.iterdir()):
                    break
                path.rmdir()
    except OSError as exc:
        log_warning(f"[Sandbox] Could not remove what an older Curio left in {leftover} ({exc}).")
        return
    for path in removed:
        log_info(f"[Sandbox] Removed {path}, which an older Curio left.", COLOR_SANDBOX, 0)


def _run_pip(cmd: list[str], failure_label: str) -> None:
    """Stream ``pip``'s stdout+stderr line-by-line, gating each line on
    verbosity >= 2 via ``log_info``. The ``[Setup]`` banners around this
    call print unconditionally; pip's own chatter ("Requirement already
    satisfied", "Collecting …", "Successfully installed …") stays silent
    at the default verbosity. On non-zero exit, surface ``failure_label``
    via ``log_error`` and abort startup.
    """
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if process.stdout is not None:
        for line in process.stdout:
            log_info(f"[pip] {line.rstrip()}", COLOR_BACKEND, 2)
    rc = process.wait()
    if rc != 0:
        if _has_no_pip(cmd[0]):
            log_error(
                f"{failure_label}: {cmd[0]} has no pip, which Curio installs its libraries "
                f"with. A venv that 'uv venv' makes has none. Add pip with "
                f"'{cmd[0]} -m ensurepip', or make the venv with 'uv venv --seed', then retry."
            )
        else:
            log_error(f"{failure_label} (exit {rc}). Re-run with --verbose 2 to see pip's output.")
        sys.exit(1)


def _has_no_pip(python: str) -> bool:
    """*python* cannot import pip. Asked only once a pip run failed."""
    return subprocess.run(
        [python, "-c", "import pip"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode != 0


def install_framework_requirements() -> None:
    """``pip install -r requirements.txt`` for Curio's framework deps —
    the libraries the backend + sandbox Flask apps need at module load.
    Data-ops libs (pandas, geopandas, …) live in each node
    package's manifest and get installed by
    ``install_manifest_dependencies`` below.

    Idempotent: pip exits in ~1 s when every line is already satisfied,
    so we run unconditionally at ``curio start``.
    """
    req = Path(__file__).resolve().parent.parent.parent / "requirements.txt"
    if not req.is_file():
        return
    log_info(f"[Setup] Ensuring framework deps from {req.name}...", COLOR_BACKEND, 0)
    _run_pip(
        [sys.executable, "-m", "pip", "install", "-r", str(req)],
        f"[Setup] pip install -r {req.name} failed",
    )


def _install_user_node_deps_at_boot(user_key: str, entries) -> None:
    """Provision one user's node libraries into their own tree (#332).

    Best-effort per user, unlike the host install below, which exits non-zero.
    One account's unsatisfiable manifest must not stop an instance booting for
    everybody else - the failure belongs to whoever installed that package, and
    they get a plain ImportError naming it the first time a node runs. Nor
    does a tree that cannot be made (``make_user_node_overlay_dir``), nor any
    other error of one account's install, as an ``OSError`` of its tree's
    lock: that account's libraries are left out of the start, with an error
    in the log that names the account, and the start goes on to the next
    account (:func:`install_manifest_dependencies`).

    The tree is in front of this interpreter, the image's, whose libraries win
    wherever they meet a package's range: a copy an earlier start put in front
    of one goes (``give_way_to_the_image``; one whose RECORD does not read
    stays, named in a warning, for a later give-way), and only what neither
    holds at an accepted version is installed (*in_front*), so a start whose
    libraries are all there runs no pip, and a package's ``torch>=2.6`` keeps
    the image's CUDA torch.
    """
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.service import give_way_to_the_image, merge_python_deps
    from utk_curio.backend.app.packages.infrastructure.pip_runner import for_account, install_python_deps_to_target
    from utk_curio.backend.app.packages.service import PipInstallError

    merged, conflicts = merge_python_deps(entries)
    for c in conflicts:
        log_warning(
            f"Dependency range conflict for {c.package} (user {user_key}): "
            + ", ".join(f"{dn}={rng}" for dn, rng in c.ranges)
        )
    if not merged:
        return
    try:
        overlay = backend_runtime.make_user_node_overlay_dir(user_key)
    except OSError as exc:
        log_error(f"[Setup] Could not make the node deps tree of user {user_key}: {exc}")
        return
    try:
        taken_out = give_way_to_the_image(user_key)
    except (PipInstallError, OSError) as exc:
        log_error(f"[Setup] Could not look over the node deps of user {user_key}: {exc}")
        taken_out = []
    if taken_out:
        log_info(
            f"[Setup] Took out of user {user_key}'s node deps the copies that hid the image's: "
            + ", ".join(taken_out),
            COLOR_BACKEND, 0,
        )
    log_info(
        f"[Setup] Installing node deps for user {user_key}: "
        + ", ".join(sorted(merged)),
        COLOR_BACKEND, 0,
    )
    try:
        with for_account(user_key):
            install_python_deps_to_target(
                merged, str(overlay),
                on_line=lambda line: log_info(f"[pip] {line}", COLOR_BACKEND, 2),
                in_front=True,
            )
    except Exception as exc:  # noqa: BLE001 - one account's failure, as an OSError of its tree's lock, is logged
        log_error(f"[Setup] Node dep install failed for user {user_key}: {exc}")


def install_manifest_dependencies(*, block_on_verify: bool = False) -> None:
    """Walk every installed package manifest — catalog source-of-truth at
    the shipped ``packages/`` (``utk_curio/shipped.py``) PLUS every user store under
    ``$CURIO_LAUNCH_CWD/.curio/users/<u>/packages/`` — collect their
    ``dependencies.python`` maps, merge into a single conflict-aware
    union via ``resolver.merge_python_deps``, and pip-install the result
    through ``pip_runner.install_python_deps``.

    Why this lives in the launcher: the sandbox process imports
    ``pandas`` / ``geopandas`` at module load (``sandbox/app/api.py``
    triggers ``worker.py::_worker_init``), so those libs must already be
    present in the shared interpreter before the sandbox's ``Popen``
    lands. Running here — synchronously, sequenced before
    ``start_sandbox`` — is the simplest race-free order. (rasterio is
    optional: provided by raster-capable packages like curio.weather and
    imported lazily by the sandbox's raster code paths.)

    All helpers are reused from the backend:
    - ``manifest.load_package_manifest`` to parse each
      ``manifest.json`` into a typed dataclass with ``.python_deps``.
    - ``resolver.merge_python_deps`` to surface incompatible ranges as
      warnings instead of silently last-write-wins.
    - ``pip_runner.install_python_deps`` to do the pip work
      (PEP 440 + ``^X.Y`` caret rewrite + already-satisfied skip + batched
      pip + stderr-tail surfacing on failure).

    The walk itself is :func:`_walk_manifests`, which
    :func:`manifest_requirements` shares to list the same libraries without
    installing them.
    """
    from utk_curio.backend.app.packages.infrastructure.pip_runner import not_noted
    from utk_curio.backend.app.packages.service import (
        PipInstallError,
        install_python_deps,
    )

    per_pkg, per_user = _walk_manifests()

    for user_key, entries in sorted(per_user.items()):
        try:
            _install_user_node_deps_at_boot(user_key, entries)
        except Exception as exc:  # noqa: BLE001 - one account's error does not stop the start for the others
            log_error(f"[Setup] Node dep install failed for user {user_key}: {exc}")

    if not per_pkg:
        return
    merged = _merge_host_deps(per_pkg)
    if not merged:
        return
    log_info(
        f"[Setup] Installing manifest python deps for: {', '.join(sorted(merged))}",
        COLOR_BACKEND, 0,
    )
    try:
        # What a start installs here, the shipped catalog's libraries among
        # it, is not Curio's pip's to take back (pip_runner.not_noted).
        with not_noted():
            install_python_deps(
                merged,
                on_line=lambda line: log_info(f"[pip] {line}", COLOR_BACKEND, 2),
            )
    except PipInstallError as exc:
        log_error(f"[Setup] Manifest dep install failed: {exc}")
        sys.exit(1)

    _report_unimportable_deps(merged, block=block_on_verify)


def manifest_requirements(*, whole_catalog: bool = False) -> list[str]:
    """The libraries :func:`install_manifest_dependencies` installs into this
    interpreter, one ``pip install`` requirement each and sorted, without
    installing anything.

    The same walk and merge, so the two cannot drift. scripts/ci_requirements.py
    writes it to scripts/ci-requirements.txt, which CI's image installs in a
    layer of its own before the source is copied (the Dockerfile's
    ``CURIO_CI_SETUP``). Per-user installs under fork isolation go to each
    user's own tree, not this interpreter, so they are not in it.

    With *whole_catalog*, the walk takes every package the shipped catalog
    holds, not only the built-in and the examples' packages: CI's suites run
    the code of every package Curio ships, one no example uses among them,
    which setup installs only when someone adds it.
    """
    from utk_curio.backend.app.packages.infrastructure.pip_runner import pip_requirement

    per_pkg, _per_user = _walk_manifests(whole_catalog=whole_catalog)
    if not per_pkg:
        return []
    merged = _merge_host_deps(per_pkg)
    return sorted(pip_requirement(name, spec) for name, spec in merged.items())


def _merge_host_deps(per_pkg: list[tuple[str, dict[str, str]]]) -> dict[str, str]:
    """One conflict-aware union of *per_pkg*, warning about each conflict."""
    from utk_curio.backend.app.packages.service import merge_python_deps

    merged, conflicts = merge_python_deps(per_pkg)
    for c in conflicts:
        log_warning(
            f"Dependency range conflict for {c.package}: "
            + ", ".join(f"{dn}={rng}" for dn, rng in c.ranges)
        )
    return merged


def _walk_manifests(
    *, whole_catalog: bool = False,
) -> tuple[list[tuple[str, dict[str, str]]], dict[str, list[tuple[str, dict]]]]:
    """Every manifest :func:`install_manifest_dependencies` reads, as
    ``(per_pkg, per_user)``: the ``(dir_name, python deps)`` pairs bound for
    this interpreter, and, under fork isolation, each user's own pairs. With
    *whole_catalog*, every package of the shipped catalog is bound for this
    interpreter (:func:`manifest_requirements`)."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import ManifestError
    from utk_curio.backend.app.packages.service import example_dep_package_ids
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.service import dep_destinations
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio import shipped

    catalog = shipped.path("packages")
    # Asked of the backend rather than spelled out again: under CURIO_TESTING
    # the per-user tree is ``.curio/test/users/``, and this walk feeding off a
    # different root than the one the backend seeds into is a boot that
    # installs no dependencies at all while looking like it worked.
    users = users_base()

    per_pkg: list[tuple[str, dict[str, str]]] = []
    seen: set[str] = set()  # dir_name dedupe across users
    # The libraries of each package this walk binds for this interpreter, for
    # every account's nodes: the built-in, the examples' and the guest packages.
    for_everyone: dict[str, dict[str, str]] = {}

    def bind_for_everyone(pkg_dir) -> None:
        try:
            m = load_package_manifest(pkg_dir)
        except (ManifestError, OSError):
            return
        if m.dir_name in seen:
            return
        seen.add(m.dir_name)
        for_everyone[m.dir_name] = dict(m.python_deps or {})
        if m.python_deps:
            per_pkg.append((m.dir_name, dict(m.python_deps)))

    # Catalog walk is scoped to ``curio.builtin@*`` by default — the
    # catalog lists every *available* package, but only the built-in is
    # auto-seeded for every user. Other catalog entries (UHVI,
    # weather, the model packages, …) are opt-in via the /catalog drawer;
    # their deps come along when the user installs them, via the
    # per-user-store walk below. When example seeding is on
    # (--with-examples => CURIO_SEED_EXAMPLES=1), also walk the
    # packages the bundled examples declare as dependencies — derived from
    # their dataflow.packages lockfiles (see example_dep_package_ids in
    # backend/app/packages/seed.py), NOT a full catalog walk. This
    # first-boot walk matters because it runs BEFORE the backend seeds those
    # packages into the user store; on later starts the user-store walk
    # below covers them.
    catalog_globs = ["curio.builtin@*"]
    if _seeds_examples():
        catalog_globs += [f"{pid}@*" for pid in example_dep_package_ids()]
    if whole_catalog:
        catalog_globs.append("*@*")
    if catalog.is_dir():
        for pattern in catalog_globs:
            for pkg_dir in sorted(catalog.glob(pattern)):
                bind_for_everyone(pkg_dir)
    # The packages --guest-packages names, with every package they need, by
    # folder in the catalog the backend copies them from (--packages-root),
    # which the start puts in the shared guest's account: their libraries
    # install here with the examples', so no hosted guest installs any.
    for pkg_dir in _guest_package_dirs():
        bind_for_everyone(pkg_dir)

    # Per-user store walk — every package any user has actually installed.
    #
    # Routed, not unioned. ``dep_destinations`` is the one rule deciding where a
    # package's deps belong (backend_runtime, dev/97): "overlay" means a
    # backend-bearing package whose handlers read a private overlay and whose
    # promotion deliberately left the shared interpreter alone. Host-installing
    # those here at every boot silently undoes that boundary, and a version pin
    # in one user's manifest can then move a library every other user's nodes
    # depend on — merge_python_deps only warns, pip has the last word. Only
    # "host" and "both" name the shared interpreter as a destination.
    #
    # The glob is narrowed to the package-store layout for the same reason it is
    # walked at all: rglob would also match manifests nested inside a package's
    # own payload, which are not installed packages.
    #
    # #332: under fork isolation a node's libraries live in the calling
    # user's own tree, so this walk stops being one merged host install and
    # becomes one install per user. The dedupe below has to go with it: two
    # users who both installed curio.weather each need rasterio, in two
    # different directories, and ``seen`` would have given it to whichever of
    # them the glob reached first.
    per_user: dict[str, list[tuple[str, dict]]] = {}
    scoped = backend_runtime.per_user_node_envs()
    if users.is_dir():
        for mf in sorted(users.glob("*/packages/*/manifest.json")):
            try:
                m = load_package_manifest(mf.parent)
            except ManifestError:
                continue
            if not scoped and m.dir_name in seen:
                continue
            seen.add(m.dir_name)
            destination, why = dep_destinations(m)
            if destination not in ("host", "both"):
                log_info(
                    f"[Setup] Skipping {m.dir_name} deps: {why}",
                    COLOR_BACKEND, 2,
                )
                continue
            if not m.python_deps:
                continue
            if scoped:
                # A store's copy of a package bound above for every account,
                # with the same libraries, adds nothing to its account's tree:
                # node code imports this interpreter behind that tree, and
                # pip --target ignores what this interpreter holds, so each
                # start would download them into the tree again.
                if for_everyone.get(m.dir_name) == dict(m.python_deps):
                    continue
                user_key = mf.parent.parent.parent.name
                per_user.setdefault(user_key, []).append(
                    (m.dir_name, dict(m.python_deps))
                )
            else:
                per_pkg.append((m.dir_name, dict(m.python_deps)))

    return per_pkg, per_user


def _guest_package_dirs() -> list[Path]:
    """The folders of the packages ``--guest-packages`` names
    (``CURIO_GUEST_PACKAGES``) and of every package they need, in the shared
    catalog the backend copies them from (``--packages-root``)."""
    names = [name.strip() for name in os.environ.get("CURIO_GUEST_PACKAGES", "").split(",") if name.strip()]
    if not names:
        return []
    from utk_curio.backend.app.packages.service import PACKAGE_DIR_RE, catalog_packages_to_add, catalog_root

    root = catalog_root()
    return [root / dir_name for dir_name in catalog_packages_to_add([name for name in names if PACKAGE_DIR_RE.match(name)])]


def _report_unimportable_deps(merged, *, block: bool) -> None:
    """Warn about deps that installed cleanly but cannot be imported.

    pip exiting 0 is not the same as the library working. A wheel whose native
    extension cannot load - the ordinary GDAL/CUDA case, and what a broken
    ``rasterio`` looks like on Windows - records a perfectly good version, so
    pip reports "already satisfied" and changes nothing on every subsequent
    start. This is the drifted env the caller above says it exists to catch, and
    without this check the first sign of it is a raw ``ImportError`` from
    whichever node happens to run first, long after a setup that looked clean.

    A warning, never a fatal: the stack is still useful and the nodes that avoid
    the library work normally. The fix is usually outside pip - a matching GDAL,
    a conda-forge build - so the decision is the operator's, and this line is
    what lets them make it.

    ``block=False`` runs the probe on a daemon thread, because it costs real
    time: importing the twelve builtin data-ops libraries in one subprocess
    takes ~19 s on a developer machine, which is too much to add to every
    ``start``. The warning then lands while the servers are coming up, which is
    early enough to be read. ``curio setup`` passes ``block=True``: it exits as
    soon as it returns, so a background thread would be killed before it
    reported, and waiting is the point of running setup explicitly.
    """
    def _probe() -> None:
        # Imported here, not at module scope: the launcher keeps backend
        # imports lazy, and resolving the attribute at call time
        # is also what lets a test stand in for the probe.
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        try:
            broken = pip_runner.import_failures(merged)
        except Exception as exc:  # noqa: BLE001 - never stop a boot over a probe
            log_warning(f"[Setup] Could not verify manifest deps import: {exc}")
            return
        for name, reason in sorted(broken.items()):
            log_warning(
                f"[Setup] {name} is installed but cannot be imported: {reason}. "
                f"Nodes that need it will fail when run."
            )

    if block:
        _probe()
    else:
        threading.Thread(target=_probe, name="dep-import-probe", daemon=True).start()

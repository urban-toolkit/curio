"""How Curio runs autk-db in Node, shared by every caller.

The launcher (``cli/dependencies.py::_ensure_root_node_modules``) installs the
sandbox's Node.js packages in the folder :func:`nodejs_dir` names, and the
sandbox's JS nodes (``app/worker.py::execute_js_code``) and the Discovery
Catalog's OpenStreetMap loader (``backend/app/discovery/providers/autark_osm.py``)
run Node against that folder's ``node_modules`` and identify themselves to
Overpass the same way.
"""

import contextlib
import json
import os
import pathlib

from utk_curio import shipped
from utk_curio.common.node_code_environment import for_node_code

#: The folder that holds ``utk_curio/``: the repository root in a clone, the
#: Docker image and CI; site-packages in a pip install.
REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

#: The files that name the Node.js packages the sandbox runs.
PACKAGE_FILES = ('package.json', 'package-lock.json')

#: Where the pip package carries the repository's ``PACKAGE_FILES`` (``setup.py``
#: copies them there), under the folder that holds ``utk_curio/``.
SHIPPED_PACKAGE_FILES = pathlib.PurePosixPath('utk_curio', 'sandbox', 'nodejs')

#: The folder of Curio's state directory where a pip install keeps the
#: sandbox's Node.js packages.
NODEJS_FOLDER = 'nodejs'

#: Curio's copy of DuckDB's extensions: its path in the repository, and in the
#: ``/file/`` URL the backend serves it at. A pip install keeps it in
#: ``utk_curio/`` (``utk_curio/shipped.py``).
DUCKDB_EXTENSIONS = pathlib.PurePosixPath('vendor', 'duckdb-extensions')

#: Where duckdb-wasm's Node worker looks for an extension, under HOME:
#: ``<version>/<platform>/<file>`` below it, the layout of Curio's copy. It
#: downloads only one that is not there, into the same place.
DUCKDB_EXTENSIONS_HOME = pathlib.PurePosixPath('.duckdb', 'extensions', 'extensions.duckdb.org')

AUTK_DB = '@urban-toolkit/autk-db'

#: What every Overpass request from Curio's Node processes says it is. The
#: Overpass usage policy asks a client to identify itself.
OVERPASS_USER_AGENT = 'Curio (https://curio.urbantk.org) autk-db'


def is_curio_package_json(path):
    """Whether *path* is a package.json of Curio's own: named ``curio``, with
    autk-db among its dependencies."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    dependencies = data.get('dependencies')
    return data.get('name') == 'curio' and isinstance(dependencies, dict) and AUTK_DB in dependencies


def local_package_files(path):
    """The files Curio's package.json at *path* installs packages from, by
    their paths beside it: the ``file:`` spec of each dependency, such as the
    vendored autk-db's tarball (``utk_curio/frontend/urban-workflows/vendor/autark/``).
    A pip install's launcher writes each beside the package.json it writes.
    Raises ValueError for a path that leaves that folder."""
    data = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    files = []
    for spec in (data.get('dependencies') or {}).values():
        if not isinstance(spec, str) or not spec.startswith('file:'):
            continue
        relative = pathlib.PurePosixPath(spec[len('file:'):])
        if not relative.parts or relative.is_absolute() or '..' in relative.parts:
            raise ValueError(f'{spec!r} in {path} names no file beside it')
        files.append(relative)
    return files


def state_dir():
    """Curio's state directory: ``CURIO_STATE_DIR``, or ``.curio`` in the
    folder Curio was started from (``CURIO_LAUNCH_CWD``)."""
    override = os.environ.get('CURIO_STATE_DIR')
    if override:
        return pathlib.Path(override)
    return pathlib.Path(os.environ.get('CURIO_LAUNCH_CWD') or os.getcwd()) / '.curio'


def nodejs_dir(root=None):
    """The folder that holds Curio's package.json for the sandbox's Node.js
    packages, and their ``node_modules``.

    *root* is the folder that holds ``utk_curio/`` (``REPO_ROOT`` when None):
    that folder when it holds Curio's package.json (a clone, the Docker image,
    CI), else ``nodejs/`` in Curio's state directory (a pip install).
    """
    root = pathlib.Path(REPO_ROOT if root is None else root)
    if is_curio_package_json(root / 'package.json'):
        return root
    return state_dir() / NODEJS_FOLDER


def node_modules_dir(root=None):
    """The ``node_modules`` the sandbox's Node.js packages are installed in."""
    return nodejs_dir(root) / 'node_modules'


def duckdb_extensions_dir():
    """Curio's copy of DuckDB's extensions: the launcher seeds the duckdb-wasm
    of the sandbox's and the backend's Node from it, and the backend serves it
    to the browser's."""
    return shipped.path(DUCKDB_EXTENSIONS, REPO_ROOT)


def link_duckdb_extensions(home, *, uid=None, gid=None):
    """Put a link to each of Curio's DuckDB extensions
    (:func:`duckdb_extensions_dir`) where duckdb-wasm's Node worker looks
    under the folder *home*, open by descriptor (``exec_folders.Folder``,
    :data:`DUCKDB_EXTENSIONS_HOME`), and return the links' paths.

    For a JavaScript run whose Node runs as the system account of the account
    it is for, in a HOME of the run's own (``worker._node_home``), *uid* and
    *gid* that account's: its node loads them as the
    sandbox's own Node loads the launcher's copies, and downloads nothing.
    The worker reads a file there with ``readFileSync``, which follows a link.
    The folders made are ``0700`` and *uid*'s and *gid*'s when given, so an
    extension missing from Curio's copy still downloads into them. Each
    folder is made and handed over, and each link made, by descriptor from
    *home*, following no link (``exec_folders``).
    """
    from utk_curio.sandbox.isolation import exec_folders

    source_root = duckdb_extensions_dir()
    if not source_root.is_dir():
        return []
    made = []
    for source in sorted(source_root.rglob('*.wasm')):
        relative = DUCKDB_EXTENSIONS_HOME / source.relative_to(source_root).as_posix()
        with contextlib.ExitStack() as held:
            folder = home
            for part in relative.parent.parts:
                folder = held.enter_context(
                    folder.child(part, create=True, mode=0o700, owner=uid, group=None if uid is None else gid)
                )
            exec_folders.make_link(folder, relative.name, os.path.abspath(source))
            made.append(folder.at(relative.name))
    return made


def node_env(base=None, node_modules=None):
    """The environment for a Node child: *base* (default ``os.environ``)
    without what node code may not hold, the sandbox's token among it, and
    with what node code starts with, ``USE_HUB_KERNELS=NO``
    (``common/node_code_environment.for_node_code``), with *node_modules*
    (default :func:`node_modules_dir`) first on ``NODE_PATH``.

    ``NODE_PATH`` is consulted only by the CommonJS ``require()`` resolver, not
    by ESM, so it does not resolve a top-level autk-db import (callers rewrite
    that to an absolute file URL with ``resolve_pkg_entry_url``). It still helps
    any CJS ``require()`` autk-db's worker threads perform.
    """
    env = for_node_code(os.environ if base is None else base)
    node_modules = pathlib.Path(node_modules) if node_modules is not None else node_modules_dir()
    if node_modules.is_dir():
        existing = env.get('NODE_PATH', '')
        env['NODE_PATH'] = str(node_modules) + (os.pathsep + existing if existing else '')
    return env


# Conditions a dynamic ``import()`` in Node matches, see _pick_export_entry.
_ACTIVE_CONDITIONS = ('node', 'import', 'default')
# Not conditions Node resolves an ``import()`` with, but where a package with no
# active one keeps its entry; tried only after every active condition failed.
_FALLBACK_CONDITIONS = ('module', 'require')


def _pick_export_entry(node):
    """Resolve a package.json ``exports`` subtree down to a relative path string.

    Node's export conditions NEST: ``exports["."]["import"]`` is frequently
    another condition object (``{"types": ..., "default": "./x.mjs"}``) rather
    than a path. Walking only one level and handing the resulting dict to
    ``pathlib`` raises TypeError, which the caller used to swallow - silently
    degrading to the bare specifier, which then resolves only when the Node
    subprocess cwd happens to sit inside the repo.

    The pick is Node's own: the first key, in the order the package lists
    them, that is a condition this import satisfies. The js_wrapper runs under
    ``--input-type=commonjs`` but reaches packages through dynamic ``import()``
    in Node, so ``node``, ``import`` and ``default`` are active. A fixed
    priority of our own picked ``import`` over ``node``, which for autk-db 3
    (``browser``, ``node``, ``import``, ``default``) is its browser build: it
    needs a ``Worker`` that Node does not have.
    """
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return None
    for key, value in node.items():
        if key in _ACTIVE_CONDITIONS:
            entry = _pick_export_entry(value)
            if entry:
                return entry
    for key in _FALLBACK_CONDITIONS:
        if key in node:
            entry = _pick_export_entry(node[key])
            if entry:
                return entry
    return None


def resolve_pkg_entry_url(specifier, root_node_modules):
    """Map a bare package specifier to an absolute ``file://`` URL, or None.

    A specifier with a subpath (``@urban-toolkit/autk-grammar/data``) resolves
    as Node resolves it: to the entry the package's ``exports`` map gives
    ``./<subpath>``, its conditions picked as :func:`_pick_export_entry` picks
    them, or, for a package with no ``exports``, to that file in the package.

    Returns None for anything that is not a bare specifier (relative, absolute,
    URL, ``node:`` builtin), for a package that isn't installed under
    ``root_node_modules``, for a subpath the package's ``exports`` do not
    export, or for an entry that escapes ``root_node_modules``.
    """
    # Only bare specifiers (not relative / absolute / URL / node: builtin).
    if not specifier or specifier[0] in './' or ':' in specifier:
        return None
    root_node_modules = pathlib.Path(root_node_modules)
    seg = specifier.split('/')
    name_segments = 2 if specifier.startswith('@') else 1
    pkg = '/'.join(seg[:name_segments])
    subpath = '/'.join(seg[name_segments:])
    pkg_dir = root_node_modules / pkg
    pj = pkg_dir / 'package.json'
    if not pj.is_file():
        return None
    try:
        meta = json.loads(pj.read_text(encoding='utf-8'))
    except Exception:
        return None
    exp = meta.get('exports')
    entry = None
    if subpath:
        # Only a subpath map's own "./<subpath>" key exports a subpath: a string
        # or a bare condition map exports the root alone.
        if exp is None:
            entry = subpath
        elif isinstance(exp, dict):
            entry = _pick_export_entry(exp.get('./' + subpath))
    else:
        if isinstance(exp, str):
            entry = exp
        elif isinstance(exp, dict):
            # A subpath map keys on "."; a bare condition map has no "." and
            # applies to the root itself.
            entry = _pick_export_entry(exp.get('.', exp))
        entry = entry or meta.get('module') or meta.get('main') or 'index.js'
    if not isinstance(entry, str):
        return None
    try:
        entry_path = (pkg_dir / entry).resolve()
    except Exception:
        return None
    if not entry_path.is_file() or root_node_modules.resolve() not in entry_path.parents:
        return None
    return entry_path.as_uri()

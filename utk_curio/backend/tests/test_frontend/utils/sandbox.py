"""Calls that go to the sandbox directly: its token and URL, reading an artifact
back, and running a dataflow's code nodes without a browser.
"""

import os
import json
import math
import re
import textwrap
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from ..workflow_spec import seed_node_code
from .environment import REPO_ROOT, _backend_base_url_for_config


SANDBOX_CONNECT_TIMEOUT_S = 30
SANDBOX_GET_TIMEOUT_S = int(os.environ.get("CURIO_E2E_SANDBOX_GET_TIMEOUT", "300"))



def get_shared_data_dir() -> str:
    """Directory where Curio writes its DuckDB artifact store.

    Matches ``utk_curio/sandbox/util/db.py`` (``CURIO_LAUNCH_CWD`` +
    ``CURIO_SHARED_DATA``). Defaults ``CURIO_LAUNCH_CWD`` to the repo root
    so host-side Playwright resolves the same path as ``curio start`` when the
    subprocess uses ``cwd`` = repo root (and matches Docker once ``./.curio`` is
    bind-mounted to ``/app/.curio``).

    The directory holds ``curio_data.duckdb``;
    """
    launch_dir = Path(
        os.environ.get("CURIO_LAUNCH_CWD", REPO_ROOT)
    ).resolve()
    shared_disk_path = os.environ.get("CURIO_SHARED_DATA", "./.curio/data/")
    lod_dir = (launch_dir / Path(shared_disk_path)).resolve()
    return str(lod_dir)


# ---------------------------------------------------------------------------
# DuckDB artifact helpers
# ---------------------------------------------------------------------------

def sandbox_auth_header() -> dict:
    """Header proving to the sandbox that a caller may use its guarded routes.

    /exec, /execJs, /get and /install require a shared secret rather than a
    user token (utk_curio/sandbox/app/auth.py); the backend attaches the same
    one in ``_sandbox_call``. Empty when unset, matching the sandbox's
    unauthenticated local-dev mode.
    """
    token = os.environ.get('CURIO_SANDBOX_TOKEN', '').strip()
    return {'X-Curio-Sandbox-Token': token} if token else {}


def sandbox_base_url() -> str:
    """``http://host:port`` for the sandbox these tests should talk to.

    A couple of helpers below bypass the backend and call the sandbox directly
    (deliberately - DuckDB wants a single writer). They used to read only
    ``FLASK_SANDBOX_PORT``, which nothing sets in the ``CURIO_E2E_USE_EXISTING``
    path: ``e2e_existing_servers`` honours ``CURIO_E2E_SANDBOX_PORT`` and that
    is the variable the README documents. So on any non-default port the direct
    callers silently addressed **port 2000** - some other session's sandbox, or
    nothing - and the failure surfaced as an unexplained ``401`` from a URL the
    test never mentioned.

    Precedence, most specific first:

    1. ``CURIO_E2E_SANDBOX_PORT`` / ``CURIO_E2E_HOST`` - the documented knobs
       for "test the servers already running".
    2. ``FLASK_SANDBOX_PORT`` / ``FLASK_SANDBOX_HOST`` - what ``curio.py start``
       exports into the sandbox's own process, and what
       ``test_large_dataframe_e2e`` sets for the children it spawns.
    3. The stock ``127.0.0.1:2000``.
    """
    host = (
        os.environ.get('CURIO_E2E_HOST')
        or os.environ.get('FLASK_SANDBOX_HOST')
        or '127.0.0.1'
    )
    port = (
        os.environ.get('CURIO_E2E_SANDBOX_PORT')
        or os.environ.get('FLASK_SANDBOX_PORT')
        or '2000'
    )
    return f'http://{host}:{int(port)}'


def _explain_sandbox_auth_failure(resp, route: str) -> None:
    """Turn a sandbox 401/403 into the sentence that actually unblocks you.

    The guarded routes answer 401 when the shared secret does not match, and
    nothing in the response says which secret it wanted. In the use-existing
    path the running stack minted its own token unless the operator pinned one,
    so "export the same CURIO_SANDBOX_TOKEN the stack was started with" is the
    fix roughly every time - and it is not guessable from the status line.
    """
    if resp.status_code not in (401, 403):
        return
    have = 'set' if os.environ.get('CURIO_SANDBOX_TOKEN', '').strip() else 'UNSET'
    raise AssertionError(
        f"sandbox {route} -> {resp.status_code}: the shared secret was rejected. "
        f"CURIO_SANDBOX_TOKEN is {have} in this pytest process, and the sandbox "
        f"at {sandbox_base_url()} expects the value it was started with. "
        "Start the stack with an explicit CURIO_SANDBOX_TOKEN and export the "
        "same one here (curio.py start mints a random one otherwise)."
    )


def _ask_the_backend(route: str, artifact_id: str, **how):
    """What the backend's testing route *route* answers of the output
    *artifact_id*: ``output-session`` or ``output-file``."""
    import requests as _req
    return _req.get(
        f'{_backend_base_url_for_config()}/api/testing/{route}',
        params={'name': artifact_id},
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
        **how,
    )


def sandbox_read_headers(artifact_id: str) -> dict:
    """The headers of a read of the output *artifact_id* that asks the sandbox
    itself: its token's (:func:`sandbox_auth_header`), and the session the
    output is read under, when one made it. What a run of a saved dataflow made
    is in a folder of an account, which the sandbox finds only by that session
    (``common/kept_sessions.py``), and the backend alone knows it."""
    from utk_curio.common.kept_sessions import SESSION_HEADER

    resp = _ask_the_backend('output-session', artifact_id)
    if not resp.ok:
        raise AssertionError(
            f"/api/testing/output-session name={artifact_id} -> {resp.status_code}. The stack must "
            "expose the testing stubs (CURIO_TESTING=1, and CURIO_ENV != 'prod'); the CI overlays "
            "set it, see docker-compose.ci.yml."
        )
    session = resp.json()['session']
    return {**sandbox_auth_header(), **({SESSION_HEADER: session} if session else {})}


def load_artifact_as_dict(artifact_id: str) -> dict:
    """Fetch a stored artifact from the sandbox and return its parsed representation."""
    import requests as _req
    resp = _req.get(
        f'{sandbox_base_url()}/get',
        params={'fileName': artifact_id},
        headers=sandbox_read_headers(artifact_id),
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
    )
    _explain_sandbox_auth_failure(resp, f'/get fileName={artifact_id}')
    if not resp.ok:
        # Surface the sandbox's structured error body (added in api.py /get)
        # so pytest shows *why* the load failed.
        raise AssertionError(
            f"sandbox /get fileName={artifact_id} -> {resp.status_code}\n"
            f"{resp.text[:2000]}"
        )
    result = resp.json()
    # No `json.loads(json.dumps(result, default=str))` round-trip here. It was
    # a no-op that cost two extra copies of the whole artifact: `resp.json()`
    # has already parsed the body, so every value is JSON-native and `default`
    # can never fire. The largest example dataflow
    # (09-heterogeneous-data-linked-views) died with MemoryError *inside* that
    # round-trip - it holds the parsed object, the serialized string and the
    # re-parsed copy at once, on top of the programmatic run's expected map.
    result.pop('filename', None)  # artifact ID varies per execution run
    return result


# ---------------------------------------------------------------------------
# Two runs' outputs, compared without their JSON envelopes
# ---------------------------------------------------------------------------

#: Kinds whose value is a parquet table, which /get's Arrow route streams a
#: batch at a time.
_TABLE_KINDS = ("dataframe", "geodataframe")
#: Kinds stored as zlib-compressed JSON in a file ``value_str`` names, or as
#: JSON in ``value_json`` in older rows.
_JSON_KINDS = ("list", "dict")
#: Kinds that only name other artifacts, in ``value_json``: a tuple's values,
#: or a list or dict whose values are frames.
_PARENT_KINDS = ("outputs", "list_of_ids", "dict_of_ids")
#: Kinds whose whole value is one column of the stored row.
_ROW_COLUMNS = {
    "null": None,
    "bool": "value_int",
    "int": "value_int",
    "float": "value_float",
    "str": "value_str",
    "raster": "value_str",
}
#: A run's own folder in a stored path: each Python run writes the files it
#: returns in ``outputs/<the id its output is stored as>/``
#: (``sandbox/util/output_files.py``), so two runs of one node name the same
#: file in two folders, in a raster's row or in a text output that names a
#: path. Such a path is compared with the folder's id left out.
_RUN_FOLDER_ID = re.compile(r"(?<=/outputs/)[0-9]{1,20}_[0-9a-f]{8}(?=/)")
_PATH_KINDS = ("str", "raster")
#: The result of an account (``common/kept_sessions.results_folder``), up to
#: the folder of its run's files. The runs of a saved dataflow write theirs
#: there and a run the sandbox alone is asked for, in the common store's
#: folder, so of two such paths only the file's place in its run's folder is
#: compared (:func:`_same_file_of_a_run`).
_IN_A_RESULT = re.compile(r"/users/(?:guest|[1-9][0-9]{0,15})/results/[0-9a-f]{32}(?=/)")
#: What a raster is called in the result of a run in a process of its own, its
#: output's id (``sandbox/util/staging.persist_output``), which says nothing of
#: what it holds: it is compared by its bytes.
_SECOND_NAME = re.compile(_IN_A_RESULT.pattern + r"/[0-9]{1,20}_[0-9a-f]{8}\.\w+$")
#: A run's own folder of the files it derives: each run writes a frame, a
#: clip or an overlay in ``<media>/kept/<name>/`` (``media_dirs.derived_root``),
#: whose name a derived row's ``path`` holds and its URLs name
#: (``&kept=<name>``), so two runs of one node name the same file in two
#: folders. Such a text is compared with the folder's name left out.
_RUN_MEDIA_FOLDER = re.compile(r"(?<=/kept/)k[0-9a-f]{32}(?=/)|(?<=[?&]kept=)k[0-9a-f]{32}(?![0-9a-f])")
#: The Arrow route's headers that say what a table is. X-Curio-Filename is
#: left out: it names the artifact, so it differs between any two.
_TABLE_HEADERS = (
    "X-Curio-Kind",
    "X-Curio-Rows",
    "X-Curio-Schema",
    "X-Curio-Encoded-Object-Columns",
    "X-Curio-Frame-Metadata",
    "X-Curio-Crs",
    "X-Curio-Index-Columns",
    "X-Curio-Resettable-Index-Columns",
)
_ARROW_STREAM = "application/vnd.apache.arrow.stream"


def artifact_meta(artifact_id: str) -> dict:
    """The sandbox's stored row for an artifact (``/artifact-meta``): its kind,
    and where its value is, without reading the value."""
    import requests as _req
    resp = _req.get(
        f'{sandbox_base_url()}/artifact-meta',
        params={'fileName': artifact_id},
        headers=sandbox_read_headers(artifact_id),
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
    )
    _explain_sandbox_auth_failure(resp, f'/artifact-meta fileName={artifact_id}')
    if not resp.ok:
        raise AssertionError(
            f"sandbox /artifact-meta fileName={artifact_id} -> {resp.status_code}\n"
            f"{resp.text[:2000]}"
        )
    return resp.json()


def _artifact_table(artifact_id: str):
    """A table artifact as /get's Arrow route streams it, with its headers."""
    import pyarrow as pa
    import requests as _req
    resp = _req.get(
        f'{sandbox_base_url()}/get',
        params={'fileName': artifact_id},
        headers={
            **sandbox_read_headers(artifact_id),
            'Accept': _ARROW_STREAM,
            # A GeoDataFrame's geometry comes as WKB, which is only sent on request.
            'X-Curio-Accept-Geometry': 'wkb',
        },
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
    )
    _explain_sandbox_auth_failure(resp, f'/get (Arrow) fileName={artifact_id}')
    if not resp.ok:
        raise AssertionError(
            f"sandbox /get (Arrow) fileName={artifact_id} -> {resp.status_code}\n"
            f"{resp.text[:2000]}"
        )
    table = pa.ipc.open_stream(resp.content).read_all()
    headers = {name: resp.headers.get(name) for name in _TABLE_HEADERS}
    # A stream cut short still decodes, to fewer rows.
    if str(table.num_rows) != headers["X-Curio-Rows"]:
        raise AssertionError(
            f"sandbox /get (Arrow) fileName={artifact_id} streamed {table.num_rows} "
            f"rows of {headers['X-Curio-Rows']}"
        )
    return table, headers


def _stored_file(rel_path: str) -> Path | None:
    """Where a file the sandbox stored as ``rel_path`` is, seen from here.

    In the shared data directory this process is given (``get_shared_data_dir``:
    a shard's own, or the one a stack these tests start uses), else in the one
    a stack started without ``CURIO_SHARED_DATA`` uses: ``.curio/data`` under
    the repo, which CI's container bind-mounts for its first stack while this
    process's conftest points at ``.curio/test/data``. An artifact's file name
    is its id, so a file found in either is that artifact's. None when neither
    has it, as for a stack on another machine, or for a file in an account's
    result, whose folder no other system account opens.
    """
    for root in _store_folders():
        path = root / rel_path
        if os.path.isfile(path):  # False, too, for one this process may not look for
            return path
    return None


def _store_folders() -> tuple[Path, Path]:
    """The folders the sandbox's common store can be in, seen from here
    (:func:`_stored_file`)."""
    return Path(get_shared_data_dir()), Path(REPO_ROOT) / ".curio" / "data"


def lose_from_the_common_store(*artifact_ids: str) -> None:
    """Remove each file the sandbox's common store keeps the outputs
    *artifact_ids* in, as if that store were gone. The result of a run of a
    dataflow is in its owner's account, and has none there."""
    for artifact_id in artifact_ids:
        for root in _store_folders():
            for path in sorted((root / "artifacts").glob(f"{artifact_id}.*")):
                path.unlink()


def _file_digest(artifact_id: str) -> str | None:
    """The digest of the file that keeps an artifact, read through the
    backend, which opens every folder of the stack's; None when none does."""
    import hashlib
    digest = hashlib.sha256()
    with _ask_the_backend("output-file", artifact_id, stream=True) as resp:
        if not resp.ok:
            return None
        for chunk in resp.iter_content(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _stored_json(artifact_id: str, meta: dict) -> dict | None:
    """A list or dict artifact's stored JSON, by the digest of its bytes.

    The file is the sandbox's own, which this process sees through the stack's
    ``.curio`` (``_stored_file``), or, one it does not see there, as the
    backend sends it (:func:`_file_digest`). None when it is in neither.
    """
    import hashlib
    if meta.get("value_str"):
        path = _stored_file(meta["value_str"])
        if path is None:
            sent = _file_digest(artifact_id)
            return {"digest": sent, "sent": artifact_id} if sent is not None else None
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        return {"digest": digest.hexdigest(), "path": str(path)}
    text = meta.get("value_json") or ""
    return {"digest": hashlib.sha256(text.encode("utf-8")).hexdigest(), "inline": text}


def snapshot_artifact(artifact_id: str) -> dict:
    """What an artifact holds, read so two runs' outputs compare without its
    JSON envelope.

    ``load_artifact_as_dict`` asks ``/get`` for the envelope the canvas reads,
    where a list becomes one ``{"data", "dataType"}`` object per element, built
    in the sandbox and parsed again here. Example 09's grid of UTCI values took
    7.3 GiB in the sandbox and 8.5 GiB in pytest that way (#1154's runs). This
    reads the stored row (``/artifact-meta``) and then, by its kind:

    * a table: the Arrow route, which streams the stored parquet a batch at a
      time, kept as a pyarrow Table with the headers that describe it;
    * a list or dict: the digest of its stored JSON;
    * a tuple, or a list or dict of frames: each value it names, the same way;
    * anything else in the row: the row's value, a path in a run's own folder
      with that folder's id left out (``_RUN_FOLDER_ID``), and of a raster its
      id too, by which its file's bytes are read when its name says nothing
      (``_SECOND_NAME``).

    A kind this does not know, or a JSON file neither this process nor the
    backend can see, is read as the envelope, as before.
    """
    meta = artifact_meta(artifact_id)
    kind = meta.get("kind")
    if kind in _ROW_COLUMNS:
        column = _ROW_COLUMNS[kind]
        value = meta.get(column) if column else None
        if kind in _PATH_KINDS and isinstance(value, str):
            value = _RUN_FOLDER_ID.sub("<run>", value)
        return {"kind": kind, "value": value, **({"raster": artifact_id} if kind == "raster" else {})}
    if kind in _TABLE_KINDS:
        table, headers = _artifact_table(artifact_id)
        return {"kind": kind, "table": table, "headers": headers}
    if kind in _PARENT_KINDS:
        named = json.loads(meta.get("value_json") or "[]")
        if isinstance(named, dict):
            return {"kind": kind, "parts": {key: snapshot_artifact(part) for key, part in named.items()}}
        return {"kind": kind, "parts": [snapshot_artifact(part) for part in named]}
    if kind in _JSON_KINDS:
        stored = _stored_json(artifact_id, meta)
        if stored is not None:
            return {"kind": kind, **stored}
        # Said, not silent: the envelope of a large list is what this replaces
        # (14 GiB for example 09).
        import warnings
        warnings.warn(
            f"artifact {artifact_id}'s stored JSON ({meta.get('value_str')}) is in neither "
            f"{get_shared_data_dir()} nor {Path(REPO_ROOT) / '.curio' / 'data'}, and the backend sends none; "
            "reading its JSON envelope instead"
        )
    return {"kind": kind, "envelope": load_artifact_as_dict(artifact_id)}


def _without_run_folders(value):
    """*value* with the name of every run's folder its texts name left out
    (``_RUN_MEDIA_FOLDER``), through nested lists and dicts."""
    if isinstance(value, str):
        return _RUN_MEDIA_FOLDER.sub("<run>", value)
    if isinstance(value, dict):
        return {key: _without_run_folders(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_run_folders(item) for item in value]
    return value


def _same_value(a, b) -> bool:
    """Equal, with NaN equal to NaN, through nested lists and dicts, and two
    texts equal but for the name of the run's folder they name
    (``_RUN_MEDIA_FOLDER``)."""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    if isinstance(a, str) and isinstance(b, str):
        return a == b or _RUN_MEDIA_FOLDER.sub("<run>", a) == _RUN_MEDIA_FOLDER.sub("<run>", b)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_value(a[key], b[key]) for key in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same_value(x, y) for x, y in zip(a, b))
    return a == b


def _same_column(a, b) -> bool:
    """Two Arrow columns hold the same values, NaN equal to NaN, however chunked.

    pyarrow's own ``equals`` calls two NaNs different, where the JSON envelope
    sent both as null, so a float column with NaN in it is compared value by
    value instead.
    """
    import pyarrow as pa
    import pyarrow.compute as pc
    if a.equals(b):
        return True
    if a.type != b.type or len(a) != len(b):
        return False
    if pa.types.is_floating(a.type):
        if not pc.all(pc.equal(pc.is_null(a), pc.is_null(b))).as_py():
            return False
        # Null where either is null, and those places already match.
        same = pc.or_kleene(pc.equal(a, b), pc.and_kleene(pc.is_nan(a), pc.is_nan(b)))
        return pc.all(pc.fill_null(same, True)).as_py()
    # A nested type can carry floats too.
    return _same_value(a.to_pylist(), b.to_pylist())


def _parsed(raw):
    """A header or metadata value, as JSON when it is JSON."""
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _schema_metadata(table) -> dict:
    return {
        key.decode(): _parsed(value.decode())
        for key, value in (table.schema.metadata or {}).items()
    }


def _table_differences(actual: dict, expected: dict, where: str) -> list[str]:
    out = []
    for name in _TABLE_HEADERS:
        if _parsed(actual["headers"].get(name)) != _parsed(expected["headers"].get(name)):
            out.append(f"{where}: {name} is {actual['headers'].get(name)!r}, "
                       f"expected {expected['headers'].get(name)!r}")
    a, e = actual["table"], expected["table"]
    if a.schema.names != e.schema.names:
        return out + [f"{where} has the columns {a.schema.names}, expected {e.schema.names}"]
    if not a.schema.equals(e.schema):
        out.append(f"{where}: the column types differ ({a.schema} against {e.schema})")
        return out
    if not _same_value(_schema_metadata(a), _schema_metadata(e)):
        out.append(f"{where}: the table's metadata (pandas, GeoParquet) differs")
    if a.num_rows != e.num_rows:
        return out + [f"{where} has {a.num_rows} rows, expected {e.num_rows}"]
    differing = [name for name in a.schema.names if not _same_column(a.column(name), e.column(name))]
    if differing:
        out.append(f"{where}: the values differ in the columns {differing}")
    return out


_UNREADABLE = object()


def _json_value(snapshot: dict):
    """The value a list or dict snapshot's JSON holds, or _UNREADABLE."""
    import zlib
    if "inline" in snapshot:
        return json.loads(snapshot["inline"] or "null")
    try:
        if "sent" in snapshot:
            stored = _ask_the_backend("output-file", snapshot["sent"]).content
        else:
            stored = Path(snapshot["path"]).read_bytes()
        return json.loads(zlib.decompress(stored).decode("utf-8"))
    except (OSError, zlib.error, ValueError):
        return _UNREADABLE


def _same_file_of_a_run(a, b) -> bool:
    """Whether two paths name one file, at the same place in its run's folder,
    one of them in an account's result (``_IN_A_RESULT``)."""
    if not (isinstance(a, str) and isinstance(b, str)) or not (_IN_A_RESULT.search(a) or _IN_A_RESULT.search(b)):
        return False
    (in_a_run, file), other = (path.partition("/outputs/<run>/")[1:] for path in (a, b))
    return bool(in_a_run) and (in_a_run, file) == other


def _same_raster(actual: dict, expected: dict) -> bool:
    """Whether two rasters' files hold the same bytes, when a result gave one a
    name of its own (``_SECOND_NAME``)."""
    if not any(_SECOND_NAME.search(str(each["value"])) for each in (actual, expected)):
        return False
    digest = _file_digest(actual["raster"])
    return digest is not None and digest == _file_digest(expected["raster"])


def _short(value) -> str:
    text = repr(value)
    return text if len(text) <= 200 else text[:200] + "..."


def artifact_differences(actual: dict, expected: dict, where: str = "the output") -> list[str]:
    """How two ``snapshot_artifact`` results differ, one line per place;
    empty when they hold the same value.

    As strict as comparing the JSON envelopes was, and stricter where the
    envelope lost something: a table's values are compared as stored, its
    metadata and column types included. A list or dict whose stored bytes
    differ is read back and compared as values, so the same values written in
    another key order still match.
    """
    kind = expected.get("kind")
    if actual.get("kind") != kind:
        return [f"{where} is a {actual.get('kind')}, expected a {kind}"]
    if "envelope" in actual or "envelope" in expected:
        if "envelope" not in actual or "envelope" not in expected:
            return [f"{where}: one run's {kind} was read as stored, the other's as JSON"]
        a, e = _without_run_folders(actual["envelope"]), _without_run_folders(expected["envelope"])
        if a == e:
            return []
        keys = sorted(k for k in set(a) | set(e) if a.get(k) != e.get(k))
        return [f"{where}: the JSON differs in its top-level keys {keys}"]
    if "value" in expected:
        a, e = actual["value"], expected["value"]
        if _same_value(a, e) or _same_file_of_a_run(a, e) or kind == "raster" and _same_raster(actual, expected):
            return []
        return [f"{where} is {_short(a)}, expected {_short(e)}"]
    if "parts" in expected:
        a, e = actual["parts"], expected["parts"]
        if isinstance(e, dict):
            if not isinstance(a, dict) or a.keys() != e.keys():
                return [f"{where} has the keys {sorted(a)}, expected {sorted(e)}"]
            return [line for key in e for line in artifact_differences(a[key], e[key], f"{where}[{key!r}]")]
        if len(a) != len(e):
            return [f"{where} has {len(a)} values, expected {len(e)}"]
        return [line for i, (x, y) in enumerate(zip(a, e))
                for line in artifact_differences(x, y, f"{where}[{i}]")]
    if "table" in expected:
        return _table_differences(actual, expected, where)
    if actual.get("digest") == expected.get("digest"):
        return []
    a, e = _json_value(actual), _json_value(expected)
    if a is _UNREADABLE or e is _UNREADABLE:
        return [f"{where}: the stored {kind} differs (sha256 {actual.get('digest')} "
                f"against {expected.get('digest')}), and one of them can no longer be read"]
    if _same_value(a, e):
        return []
    return [f"{where}: the {kind} differs from the expected one"]


def load_raster_cells(artifact_id: str):
    """A raster artifact as the sandbox serves it to an Autark map (``/raster``,
    GeoTIFF bytes): ``(grid, bands)``. *grid* is its grid as an envelope names
    it (``crs``, ``width``, ``height``, ``originX``, ``originY``, ``resX``,
    ``resY``); *bands* is a float32 array of its bands, rows from north to
    south, NaN where a cell has no value."""
    import numpy as np
    import requests as _req
    from rasterio.io import MemoryFile

    resp = _req.get(
        f'{sandbox_base_url()}/raster',
        params={'fileName': artifact_id},
        headers=sandbox_read_headers(artifact_id),
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
    )
    _explain_sandbox_auth_failure(resp, f'/raster fileName={artifact_id}')
    if not resp.ok:
        raise AssertionError(
            f"sandbox /raster fileName={artifact_id} -> {resp.status_code}\n"
            f"{resp.text[:2000]}"
        )
    with MemoryFile(resp.content) as memory, memory.open() as dataset:
        bands = dataset.read(masked=True).astype("float32").filled(np.nan)
        t = dataset.transform
        grid = {
            "crs": dataset.crs.to_string() if dataset.crs is not None else None,
            "width": dataset.width, "height": dataset.height,
            "originX": t.c, "originY": t.f, "resX": t.a, "resY": t.e,
        }
    return grid, bands


def _catalog_dataset_paths(code: str) -> dict[str, str]:
    """Map every ``curio_data_path("<id>")`` in *code* to its data file.

    The browser path gets this mapping from the backend
    (``resolve_dataset_paths`` in ``backend/app/execution/node_exec.py``), which
    posts it to the sandbox as ``dataset_paths``. This helper talks to the
    sandbox directly -- deliberately, so DuckDB keeps a single writer -- so the
    mapping has to come from somewhere.

    Ask the running backend for it, via ``/api/testing/dataset-paths``, rather
    than scanning ``datasets/`` in this process. The path has to be valid in
    the SANDBOX's filesystem, and under ``CURIO_E2E_USE_EXISTING`` against a
    compose stack that is not this one: resolving here produced host paths like
    ``/home/runner/work/curio/curio/datasets/...`` for a sandbox that sees the
    same committed files at ``/app/datasets/...``, and all six curated examples
    whose loaders resolve a dataset by id failed on FileNotFoundError. Asking
    the backend also means the harness goes through the real catalog service,
    so hub, imported and computed datasets all resolve the way they do in the
    app instead of only the committed tree this used to know about.

    Falls back to nothing rather than raising when the backend cannot answer --
    the sandbox's injected resolver already raises a clear per-id error, and
    the assertion below still names an id the catalog does not have.
    """
    return _catalog_resolution(code)["paths"]


def _catalog_resolution(code: str, username: str | None = None, node_type: str | None = None, **on_circles) -> dict:
    """``{"paths", "formats", "collections", "mediaDir", "models", "modelWeights",
    "packageModules", "documentRules", "tiles", "serverRuns"}`` for *code*, as the backend resolves them for
    ``/processPythonCode``, as *username* when given; see ``_catalog_dataset_paths``.
    ``modelWeights`` are the fetched weights a model reads in place,
    ``packageModules`` what the node of *node_type* may import from its package,
    ``documentRules`` the rules of the document it holds, when a function of
    that package takes it, and ``tiles`` the map tiles its ``curio_load_tiles`` calls ask for, of a
    photo that comes in *on_circles* too: the node's input, its ``filePath``,
    ``dataType`` and ``inputSlots``. So are ``serverRuns``, what servers have of the
    runs its ``curio_load_runs`` calls load.

    Asked for every node, not only one that names a dataset: ``mediaDir`` is
    where a node downstream of a collection writes the files it derives.

    It waits as long as for the node's run, which begins with the same work: the
    tiles that come with Curio are written to the disk one by one, each synced,
    and example 42's 1,216 took 69 s on utk-desktop-01 (run 52213034723).
    """
    url = f"{_backend_base_url_for_config()}/api/testing/dataset-paths"
    body = {
        "code": code,
        **({"username": username} if username else {}),
        **({"nodeType": node_type} if node_type else {}),
        **on_circles,
    }
    payload = json.dumps(body).encode("utf-8")
    req = Request(
        url, data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(req, timeout=_node_limit_s() + _PAST_THE_NODE_LIMIT_S) as resp:  # noqa: S310
            answer = json.loads(resp.read().decode("utf-8")) or {}
            resolved = answer.get("paths") or {}
    except HTTPError as exc:
        raise AssertionError(
            f"POST {url} answered {exc.code}. The stack must expose the testing "
            "stubs (CURIO_TESTING=1, and CURIO_ENV != 'prod'); the CI overlays "
            "set it, see docker-compose.ci.yml."
        ) from exc

    # Fail loudly rather than letting the sandbox report a generic runtime
    # error: a typo'd id, or one carrying an ``@major`` the catalog lookup does
    # not use, is a test-authoring bug and should name itself.
    from utk_curio.backend.app.datasets.domain.code_refs import DATASET_PATH_CALL_RE

    referenced = {
        dataset_id for _quote, dataset_id in DATASET_PATH_CALL_RE.findall(code)
    }
    missing = sorted(referenced - set(resolved))
    assert not missing, (
        f"curio_load_data() / curio_data_path() reference {missing}, which the backend's "
        f"catalog could not resolve (it resolved: {sorted(resolved)}). Note the "
        f"call takes the bare manifest id with no '@major'."
    )
    assert not answer.get("tilesRefused"), f"a run of the node gets no map tiles: {answer['tilesRefused']}"
    assert not answer.get("serverRunsRefused"), f"a run of the node gets no runs: {answer['serverRunsRefused']}"
    return {
        "paths": resolved,
        "formats": answer.get("formats") or {},
        "collections": answer.get("collections") or {},
        "mediaDir": answer.get("mediaDir"),
        "models": answer.get("models") or {},
        "modelWeights": answer.get("modelWeights") or {},
        "packageModules": answer.get("packageModules"),
        "documentRules": answer.get("documentRules"),
        "tiles": answer.get("tiles") or {},
        "serverRuns": answer.get("serverRuns") or {},
    }


#: How long past the sandbox's limit for a node the ground-truth call still
#: waits for its answer: the supervisor's backstop grace (30 s), and more.
_PAST_THE_NODE_LIMIT_S = 60


def _node_limit_s() -> int:
    """How long the sandbox lets a node run, read as ``isolation/runner.py``
    reads it: ``CURIO_EXEC_TIMEOUT``, else the sandbox's default."""
    from utk_curio.sandbox.isolation.supervisor import DEFAULT_WALL_TIMEOUT_SECONDS

    try:
        return int(os.environ.get("CURIO_EXEC_TIMEOUT", DEFAULT_WALL_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        return DEFAULT_WALL_TIMEOUT_SECONDS


def _picked_values(spec, node, outputs: dict) -> dict:
    """What a run reads of the circles a dataset widget of *node* is picked
    by, before it writes the node's code, as the headless runner reads them
    (``runner._picked_values``): the output of the node on each such circle,
    read back from the sandbox as a run reads an input (``node_exec.plain_value``)."""
    from utk_curio.backend.app.execution.node_exec import plain_value
    from utk_curio.backend.app.execution.workflow_spec import picked_inputs

    if not node.widgets:
        return {}
    refs = {
        slot: outputs.get(upstream)
        for slot, upstream in zip(spec.input_slots(node.id), spec.upstream_nodes(node.id))
    }
    return picked_inputs(
        node.widgets, refs, lambda _slot, ref: plain_value(load_artifact_as_dict(str(ref.get("path") or ""))),
    )


MAP_EDITOR = "curio.builtin/edit-features"


def execute_workflow_programmatically(
    spec, seed: int = 42, username: str | None = None
) -> dict[str, dict]:
    """Execute every code node and Map Editor via the sandbox HTTP API and
    return {node_id: ``snapshot_artifact`` of its output}.

    *username* is the account the browser run signs in as, so datasets and the
    files nodes derive from them resolve the same way in both runs.

    Routes all execution through the sandbox's /exec endpoint so the sandbox's
    persistent DuckDB connection remains the sole writer throughout the test.
    The returned snapshots are what Playwright tests compare browser-produced
    outputs with (``artifact_differences``).
    """
    import requests as _req

    sandbox_url = sandbox_base_url()

    from utk_curio.backend.app.execution.autk_spec_kind import classify_autk_spec_string

    from ..workflow_spec import (
        PACKAGE_DOCUMENT,
        PY_CODE_TYPES,
        propagate_node_input,
        resolve_node_input,
    )

    outputs: dict[str, dict] = {}   # node_id → {"path": artifact_id, "dataType": ...}
    expected: dict[str, dict] = {}  # node_id → snapshot of its output, taken at once (see below)
    # Nodes that give this runner no output: one only the browser runs (an
    # Autark data or compute step) and every Python node below one.
    browser_only: set[str] = set()

    for node in spec.topo_sorted_nodes():
        # Non-code nodes — and code nodes whose content is JavaScript
        # (JS_COMPUTATION) — propagate upstream output without execution: the
        # Python-exec path below would parse-error on JS source. A Map Editor
        # has no code editor, and runs the Python its edits are written in, and a
        # document that a function of its package takes runs as the call of it.
        runs = node.type in (*PY_CODE_TYPES, PACKAGE_DOCUMENT) and node.category == "code"
        if node.type != MAP_EDITOR and not runs:
            # An Autark compute step, a package's too, hands on what it makes on
            # a graphics card: what it was given is no ground truth of that.
            computes = node.type == "AUTK_GRAMMAR" and classify_autk_spec_string(node.content) == "compute"
            propagated = None if computes else propagate_node_input(spec, node.id, outputs)
            if propagated is not None:
                outputs[node.id] = propagated
            else:
                browser_only.add(node.id)
            continue

        # A Python node reading such a node has no input here, so it has no
        # ground truth either; the browser run is checked without one (#662:
        # example 06's Sunlight change reads its Autark maps). Any other
        # missing upstream is still the KeyError below.
        unrun = [uid for uid in spec.upstream_nodes(node.id) if uid not in outputs]
        if unrun and all(uid in browser_only for uid in unrun):
            browser_only.add(node.id)
            continue

        # Resolve input as the backend does (node_exec.parse_input_ref): a fan-in
        # is a list of refs, passed as the list itself, which the worker takes
        # as it is; one upstream whose node returned several values is its
        # outputs artifact, read as a file and expanded by the worker.
        from utk_curio.backend.app.execution.node_exec import parse_input_ref

        ref = resolve_node_input(spec, node.id, outputs)
        if ref["dataType"] == "outputs" and isinstance(ref["path"], list):
            parsed = parse_input_ref({"dataType": "outputs", "data": ref["path"]})
        else:
            parsed = parse_input_ref({"path": ref["path"], "dataType": ref["dataType"]})
        data_type = parsed["dataType"]
        file_path = parsed["path"]

        # Sandbox /exec expects code already indented as a function body. A
        # dataset widget an input picks writes the dataset that input's value
        # picks, the value read first, as a run on the server reads it.
        resolved = spec.node_code(node, "python", picked=_picked_values(spec, node, outputs))
        seeded = seed_node_code(resolved, seed)
        indented_code = textwrap.indent(seeded, "    ")
        slots = spec.input_slots(node.id)
        resolution = _catalog_resolution(
            indented_code, username, node.raw_type, filePath=file_path, dataType=data_type, inputSlots=slots,
        )

        resp = _req.post(
            f'{sandbox_url}/exec',
            json={
                "code": indented_code,
                "file_path": file_path,
                # The on-the-wire namespaced id (`curio.builtin/...`), as the
                # browser posts it: the sandbox tags the artifact and its log
                # lines with it (no type dispatch happens on it — dev/120).
                "nodeType": node.raw_type,
                "dataType": data_type,
                # The backend resolves these for the browser path; this runner
                # bypasses the backend, so it resolves them itself.
                "dataset_paths": resolution["paths"],
                "dataset_formats": resolution["formats"],
                "collections": resolution["collections"],
                "media_dir": resolution["mediaDir"],
                "models": resolution["models"],
                **({"model_weights": resolution["modelWeights"]}
                   if resolution.get("modelWeights") else {}),
                **({"package_modules": resolution["packageModules"]}
                   if resolution["packageModules"] else {}),
                **({"document_rules": resolution["documentRules"]}
                   if resolution.get("documentRules") is not None else {}),
                **({"tiles": resolution["tiles"]} if resolution.get("tiles") else {}),
                **({"server_runs": resolution["serverRuns"]} if resolution.get("serverRuns") else {}),
                # The wired circles, as the backend's runner sends them: each
                # circle k is the code's input_k.
                **({"input_slots": slots} if slots else {}),
            },
            headers=sandbox_auth_header(),
            # The sandbox sends nothing while a node runs and ends it at its
            # own limit. A shorter wait gave up on example 28's training on a
            # loaded runner and left it running beside the next test's nodes
            # (run 42230248452).
            timeout=_node_limit_s() + _PAST_THE_NODE_LIMIT_S,
        )
        _explain_sandbox_auth_failure(resp, '/exec')
        resp.raise_for_status()
        result = resp.json()

        # Treat the exec as failed only when the worker produced no output path.
        # The worker's redirect_stderr captures Python warnings (e.g. geopandas
        # UserWarning) on otherwise-successful runs, so a non-empty stderr
        # alone is not a failure signal — but a real exception leaves
        # result['output']['path'] empty (see worker.py).
        out = result.get('output') or {}
        if not out.get('path'):
            raise RuntimeError(
                f"Node {node.id} ({node.type}) failed:\n{result.get('stderr', '')}"
            )

        outputs[node.id] = {"path": out['path'], "dataType": out['dataType']}
        # Snapshot the artifact *now* - it may be invisible later when the
        # browser run uses a different session_id, or may have been
        # overwritten/evicted from DuckDB by then. A snapshot holds a table as
        # Arrow and a list or dict by its digest, never the JSON envelope. Every
        # node that reaches here but a Map Editor is a PY_CODE_TYPES node, and
        # those are exactly the ones that get inline data-content comparison.
        expected[node.id] = snapshot_artifact(out['path'])

    return expected

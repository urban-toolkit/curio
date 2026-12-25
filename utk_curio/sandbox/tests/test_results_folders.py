"""The folders an account's results are in (``util/results.py``).

A kept run whose session names an account (``common/kept_sessions.py``) keeps
what it makes in a folder of that account's, ``<state>/users/<key>/results/``,
instead of the store every other output is in: the files, and a
``record.json`` that says what each output is, written last. A result is read
under its own session alone.

- A session names a folder only in the exact shape Curio writes it.
- Every kind of value reads back as it was, from the folder alone.
- A copy is a folder of its own, of the same outputs, sharing their files'
  bytes, and reads once the original is forgotten.
- A keep that fails leaves no folder, and one that adds to a result leaves
  that as it was.
- The sweep takes old folders no kept run holds, by the folder's own time. One
  it cannot remove, or an account whose folders it cannot list, is in no
  other's way, and goes later.
- A run's own files, a Data Export's among them, are in the folder from the
  start.
- A raster in a folder of Curio's gets a second name in the folder of the run
  that hands it on, with the files read beside it, and so does a file another
  run wrote whose path it returns, wherever its output is kept; one of a
  person's own stays where it is.
- What was prepared of a raster for a map is ready for its copy too.

What is new here is imported by each test, so a checkout without it fails each
on its own.
"""
from __future__ import annotations

import errno
import json
import math
import os
import time
from pathlib import Path

import pandas as pd
import pytest

from .test_map_tile_routes import _large, _near, here  # noqa: F401 - here is a fixture

ANA, BEN = "7", "8"
#: A sweep's time after everything these tests make, past the day a kept run's
#: results are left longer.
LATER = int(time.time() * 1000) + 48 * 3600 * 1000


@pytest.fixture
def state(workspace, monkeypatch):
    """Curio's state folder, beside the store of a test's own."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(workspace / "state"))
    monkeypatch.delenv("CURIO_TESTING", raising=False)
    return workspace / "state"


def _session(account=ANA):
    from utk_curio.common.kept_sessions import new_session_id

    return new_session_id(account)


def _folder(session) -> Path:
    from utk_curio.common.kept_sessions import results_folder

    return results_folder(session)


def _keep(value, session):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="n", session_id=session)


def _read(art_id, session):
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    return load_from_duckdb(art_id, session_id=session)


def _in_the_common_store() -> int:
    from utk_curio.sandbox.util.db import get_connection

    return get_connection().execute("SELECT count(*) FROM artifacts").fetchone()[0]


def _asked(path, status=200, **sent):
    """The JSON the sandbox's route *path* answers *sent*."""
    from utk_curio.sandbox.app import app

    with app.test_client().open(path, method="POST", json=sent) as answer:
        assert answer.status_code == status, answer.get_data(as_text=True)
        return answer.get_json()


def _copied(session, *art_ids, to=BEN) -> str:
    """The session of a copy, in the account *to*, of the outputs *art_ids* read under *session*."""
    copy = _session(to)
    answer = _asked("/artifact-sessions/copy", copies=[{"ids": list(art_ids), "session": session, "to": copy}])
    assert set(answer["copied"]) == {copy}, answer
    return copy


def _forget(*sessions):
    return _asked("/artifact-sessions/forget", sessionIds=list(sessions))["forgotten"]


def _exec(code, session, *, reads=None, inputs=None, route="/exec", **more):
    """What the sandbox answers a run of *code* that keeps its output in
    *session*, its input *inputs* read as *reads* says."""
    lines = "".join(f"    {line}\n" for line in code.splitlines())
    return _asked(route, code=lines, file_path=inputs or "", nodeType="PYTHON_COMPUTATION",
                  dataType="dataframe" if inputs else "str", session_id=session, saved_paths=reads or {}, **more)


def _made(answer) -> str:
    assert answer["output"]["path"], answer["stderr"]
    return answer["output"]["path"]


def _geotiff(path: Path, value=1) -> Path:
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=4, height=3, count=1, dtype="float32",
                       crs="EPSG:32616", transform=from_origin(440000, 4640000, 30, 30)) as raster:
        raster.write(np.full((1, 3, 4), value, dtype="float32"))
    return path


def _places():
    import geopandas as gpd

    places = gpd.GeoDataFrame({"tree": ["elm", "oak"]}, geometry=gpd.points_from_xy([0, 1], [0, 1]), crs="EPSG:4326")
    places.__dict__["metadata"] = {"name": "trees", "layerType": "points"}
    return places


#: A value of each kind a run keeps.
VALUES = {
    "nothing": lambda: None,
    "yes": lambda: True,
    "whole-number": lambda: 7,
    "number": lambda: 2.5,
    "infinity": lambda: math.inf,
    "text": lambda: "outputs/elm.csv",
    "list": lambda: [1, {"tree": "elm"}],
    "dict": lambda: {"tree": ["elm", None]},
    "table": lambda: pd.DataFrame({"n": [1, 2], "seen": [{"a": 1}, None]}),
    "map-table": _places,
    "several": lambda: (pd.DataFrame({"n": [3]}), [1, 2], "elm"),
    "list-of-tables": lambda: [pd.DataFrame({"n": [4]}), _places()],
    "dict-of-tables": lambda: {"a": pd.DataFrame({"n": [5]}), "b": 6},
}
EVERY_VALUE = pytest.mark.parametrize("kind", list(VALUES))


def _sent(value):
    """*value* as a page is sent it, which every kind compares by."""
    from utk_curio.sandbox.util.parsers import parseOutput

    return json.loads(json.dumps(parseOutput(value), default=str))


# ---------------------------------------------------------------------------
# The session, and the folder it names
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["guest", "1", "7", "16777214"])
def test_a_session_names_the_account_its_results_go_in(state, key):
    from utk_curio.common.kept_sessions import account_of, is_kept_session

    session = _session(key)

    assert is_kept_session(session) and account_of(session) == key and len(session) <= 64
    folder = _folder(session)
    assert folder.parent == state / "users" / key / "results" and session == f"kept-{folder.name}.{key}"


def test_a_session_of_no_account_names_no_folder(state):
    from utk_curio.common.kept_sessions import account_of, is_kept_session, new_session_id

    session = new_session_id()

    assert is_kept_session(session) and account_of(session) is None
    with pytest.raises(ValueError):
        _folder(session)


@pytest.mark.parametrize("ending", [
    ".0", ".07", ".-1", ".7 ", ".7\n", "\n", ".", ".guests", ".Guest", ".7.8", ".7/../8", "/../../x", ".\u0667", ".7\0",
])
def test_text_that_is_not_quite_a_session_names_nothing(state, ending):
    """A path is made of it, so nothing but the exact shape is one."""
    from utk_curio.common.kept_sessions import account_of, is_kept_session

    text = f"kept-{'0123456789abcdef' * 2}{ending}"

    assert not is_kept_session(text) and account_of(text) is None
    with pytest.raises(ValueError):
        _folder(text)


@pytest.mark.parametrize("key", ["", "0", "07", "ana", "../8", "7/results", 7, "7\n"])
def test_a_session_is_made_for_no_key_that_names_no_account(key):
    from utk_curio.common.kept_sessions import new_session_id

    with pytest.raises(ValueError):
        new_session_id(key)


# ---------------------------------------------------------------------------
# What is kept, and read back
# ---------------------------------------------------------------------------

@EVERY_VALUE
def test_a_result_is_in_the_accounts_folder_and_reads_back_as_it_was(state, kind):
    value, session = VALUES[kind](), _session()

    art_id = _keep(value, session)

    assert _sent(_read(art_id, session)) == _sent(value)
    assert _in_the_common_store() == 0 and not (state.parent / "data" / "artifacts").exists()
    folder = _folder(session)
    assert (folder / "record.json").is_file()
    if hasattr(os, "getuid"):
        assert {(path.stat().st_mode & 0o777) for path in (folder, folder.parent)} == {0o700}
        assert {path.stat().st_mode & 0o777 for path in folder.iterdir()} == {0o644}


def test_a_result_is_read_under_its_own_session_alone(state):
    session = _session()
    art_id = _keep(pd.DataFrame({"n": [1]}), session)

    from utk_curio.sandbox.util import parsers

    others = [_session(), _session(BEN), "a-sign-in", None]
    for other in others:
        with pytest.raises(KeyError):
            _read(art_id, other)
    assert parsers.readable_artifacts({art_id: others[:3]}) == []
    assert parsers.readable_artifacts({art_id: [*others[:3], session]}) == [art_id]


def test_a_run_reads_an_input_under_its_session_then_from_its_saved_file(state, scratch):
    """In this process and staged for a run of its own: a table, whose index
    its file alone says, and the JSON a read parses in a process of its own."""
    from utk_curio.sandbox.util import parsers, staging

    session, run = _session(), _session()
    table = pd.DataFrame({"n": [1, 2]}, index=pd.Index(["a", "b"], name="tree"))
    art_id = _keep(table, session)
    saved = state.parent / "saved.parquet"
    os.link(_folder(session) / f"{art_id}.parquet", saved)
    named = {art_id: {"session": session, "path": str(saved), "dataType": "dataframe"}}
    assert parsers.shape_saved_paths(named) == named

    for place in ("its session", "its saved file"):
        assert parsers.load_artifact(art_id, session_id=run, saved_paths=named)["n"].tolist() == [1, 2], place
        assert parsers.stored_table_levels(art_id, session_id=run, saved_paths=named) == (["tree"], ["tree"]), place
        folder = scratch / place.replace(" ", "-")
        folder.mkdir()
        assert staging.stage_input(art_id, folder, session_id=run, saved_paths=named)["kind"] == "dataframe", place
        _forget(session)

    with pytest.raises(KeyError):
        parsers.load_artifact(art_id, session_id=run, saved_paths={art_id: {"session": session}})


def test_a_run_names_a_thousand_inputs():
    from utk_curio.sandbox.util.parsers import shape_saved_paths

    named = {f"17000000000{n:02d}_0000000{n % 10}{n}": {"path": f"/saved/{n}", "dataType": "list"} for n in range(1000)}

    assert len(shape_saved_paths(named)) == 1000


def test_a_result_tells_its_outputs_and_what_they_take_and_goes_whole(state):
    session, other = _session(), _session(BEN)
    whole = _keep((pd.DataFrame({"n": list(range(500))}), [1, 2]), session)
    kept = _keep(1, other)

    [told] = _asked("/artifact-sessions/describe", sessionIds=[session])["sessions"].values()

    assert whole in told["ids"] and len(told["ids"]) == 3
    assert told["bytes"] >= sum(path.stat().st_size for path in _folder(session).glob("*.parquet")) > 0
    assert _forget(session) == 3 and not _folder(session).exists() and _read(kept, other) == 1


# ---------------------------------------------------------------------------
# Copies
# ---------------------------------------------------------------------------

@EVERY_VALUE
def test_a_copy_reads_once_the_original_is_forgotten(state, kind):
    session = _session()
    art_id = _keep(VALUES[kind](), session)
    files = {path.name: path.stat().st_ino for path in _folder(session).iterdir() if path.name != "record.json"}

    copy = _copied(session, art_id)
    assert {path.name: path.stat().st_ino for path in _folder(copy).iterdir() if path.name != "record.json"} == files
    _forget(session)

    assert _sent(_read(art_id, copy)) == _sent(VALUES[kind]())


@EVERY_VALUE
def test_a_copy_of_what_a_sign_in_made_is_the_accounts_own(state, kind):
    """What the copier's tab computed, which the store every sign-in's outputs are in holds."""
    art_id = _keep(VALUES[kind](), "bens-sign-in")

    copy = _copied("bens-sign-in", art_id)
    from utk_curio.sandbox.util.parsers import forget_made_before

    forget_made_before(LATER, keep=[copy])

    assert _in_the_common_store() == 0 and _sent(_read(art_id, copy)) == _sent(VALUES[kind]())


def test_only_what_could_be_copied_is_answered(state):
    """A result that is gone, one another sign-in made, and a copy that would
    go in no account's folder, or in one that holds a result already."""
    session, there = _session(), _session(BEN)
    art_id, elsewhere = _keep([1], session), _keep([2], "anas-sign-in")
    _keep([3], there)
    good, gone, foreign = (_session(BEN) for _ in range(3))

    answer = _asked("/artifact-sessions/copy", copies=[
        {"ids": [art_id], "session": session, "to": good},
        {"ids": ["1700000000000_0123abcd"], "session": session, "to": gone},
        {"ids": [elsewhere], "session": "bens-sign-in", "to": foreign},
        {"ids": [art_id], "session": session, "to": there},
    ])

    assert set(answer["copied"]) == {good} and answer["copied"][good]["ids"] == [art_id]
    assert set(answer["failed"]) == {gone, foreign, there}
    assert not _folder(gone).exists() and not _folder(foreign).exists()
    _asked("/artifact-sessions/copy", 400, copies=[{"ids": [art_id], "session": session, "to": "bens-sign-in"}])


def test_where_no_link_can_be_made_a_copy_has_bytes_of_its_own(state, monkeypatch):
    session = _session()
    art_id = _keep(pd.DataFrame({"n": [1]}), session)

    def refused(*_args, **_kwargs):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(os, "link", refused)
    copy = _copied(session, art_id)

    assert (_folder(copy) / f"{art_id}.parquet").stat().st_nlink == 1
    assert _read(art_id, copy)["n"].tolist() == [1]


def test_a_copy_that_does_not_fit_leaves_no_folder(state, monkeypatch):
    session, copy = _session(), _session(BEN)
    art_id = _keep(pd.DataFrame({"n": [1]}), session)

    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(os, "fsync", full)
    answer = _asked("/artifact-sessions/copy", copies=[{"ids": [art_id], "session": session, "to": copy}])

    assert answer["copied"] == {} and not _folder(copy).exists()


def test_a_result_forgotten_as_it_is_copied_is_not_copied(state, monkeypatch):
    """A Data Export's file goes after the record that says it: a copy that
    finds no file finds no record either."""
    from utk_curio.sandbox.util import results

    session, copy = _session(), _session(BEN)
    art_id = _made(_exec("return curio_export(pd.DataFrame({'tree': ['elm']}), 'trees')", session))
    listed = results._run_files

    def once_it_is_gone(folder, art_id):
        results.forget(session)
        return listed(folder, art_id)

    monkeypatch.setattr(results, "_run_files", once_it_is_gone)
    answer = _asked("/artifact-sessions/copy", copies=[{"ids": [art_id], "session": session, "to": copy}])

    assert answer == {"copied": {}, "failed": {copy: "it is gone"}} and not _folder(copy).exists()


def test_the_records_read_last_are_held_within_their_bytes(state, monkeypatch):
    from utk_curio.sandbox.util import results

    kept = [(_keep([n], session), session) for n, session in enumerate(_session() for _ in range(4))]
    monkeypatch.setattr(results, "HELD_BYTES", (_folder(kept[0][1]) / "record.json").stat().st_size * 5 // 2)

    for art_id, session in [*kept, kept[-1]]:
        assert results.row(art_id, session) is not None

    held = {path: mark[2] for path, (mark, _rows) in results._held.items()}
    assert list(held) == [str(_folder(session) / "record.json") for _art_id, session in kept[2:]]
    assert results._held_bytes == sum(held.values())


# ---------------------------------------------------------------------------
# A keep that fails
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fails", ["the-second-table", "the-record"])
def test_a_keep_that_fails_leaves_no_result(state, monkeypatch, fails):
    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten

    session, written = _session(), []
    real = parsers._write_dataframe_parquet

    def full(*args, **kwargs):
        written.append(args)
        if fails == "the-second-table" and len(written) == 2:
            raise TableNotWritten(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real(*args, **kwargs)

    def unsynced(_fd):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(parsers, "_write_dataframe_parquet", full)
    if fails == "the-record":
        monkeypatch.setattr(os, "fsync", unsynced)

    with pytest.raises(TableNotWritten):
        _keep((pd.DataFrame({"n": [1]}), pd.DataFrame({"n": [2]})), session)

    assert len(written) == 2 and not _folder(session).exists() and _in_the_common_store() == 0


def test_a_keep_that_adds_to_a_result_and_fails_leaves_it_as_it_was(state, monkeypatch):
    """As a JavaScript run's second keep does, of the table its list is."""
    from utk_curio.sandbox.util.codec import TableNotWritten

    session = _session()
    first = _keep([{"n": 1}], session)
    before = {path.name: path.read_bytes() for path in _folder(session).iterdir()}
    with monkeypatch.context() as full:
        full.setattr(os, "fsync", lambda _fd: (_ for _ in ()).throw(OSError(errno.EIO, os.strerror(errno.EIO))))
        with pytest.raises(TableNotWritten):
            _keep(pd.DataFrame({"n": [1]}), session)

    assert {path.name: path.read_bytes() for path in _folder(session).iterdir()} == before
    second = _keep(pd.DataFrame({"n": [1]}), session)
    assert _read(first, session) == [{"n": 1}] and _read(second, session)["n"].tolist() == [1]


def test_a_javascript_nodes_list_and_the_table_it_is_are_one_result(state):
    session = _session()

    answer = _exec("return [{n: 1}, {n: 2}];", session, route="/execJs", save_dataset=True)

    listed, table = _made(answer), answer["output"]["dataset"]
    assert _read(listed, session) == [{"n": 1}, {"n": 2}] and _read(table, session)["n"].tolist() == [1, 2]
    assert _in_the_common_store() == 0


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------

def _stopped_midway(session) -> Path:
    """The folder a sandbox stopped in a keep left: files, and no record."""
    folder = _folder(session)
    folder.mkdir(parents=True)
    (folder / "1700000000000_0123abcd.parquet").write_bytes(b"half")
    return folder


def test_the_sweep_takes_old_results_no_kept_run_holds(state, monkeypatch):
    """A result's age is its folder's own, so one copied just now stays though
    its outputs are old. A folder with no record is no result, and goes as
    late as one. What is no result's folder is left."""
    from utk_curio.sandbox.util import parsers

    monkeypatch.setattr(parsers, "_make_id", lambda: "1500000000000_0123abcd")
    old, held = _session(), _session("guest")
    ids = {session: _keep([1], session) for session in (old, held)}
    midway = _stopped_midway(_session())
    left = state / "users" / ANA / "results" / "notes"
    left.mkdir()

    parsers.forget_made_before(int(time.time() * 1000) - 3600 * 1000)
    assert _read(ids[old], old) == [1] and midway.is_dir(), "a result made just now went for its outputs' age"

    assert parsers.forget_made_before(LATER, keep=[held]) == 1

    assert not _folder(old).exists() and not midway.exists() and left.is_dir()
    assert _read(ids[held], held) == [1]


def test_a_result_that_cannot_be_removed_keeps_no_other_from_going_and_goes_later(state, monkeypatch):
    """As its dataflow is deleted with others, and at the next sweep."""
    from utk_curio.sandbox.util import parsers

    stuck, *others = _session(), _session(), _session()
    ids = {session: _keep([1], session) for session in (stuck, *others)}
    unlink = Path.unlink

    def refused(path, *args, **kwargs):
        if path.parent == _folder(stuck):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as held:
        held.setattr(Path, "unlink", refused)
        assert _forget(stuck, others[0]) == 1 and parsers.forget_made_before(LATER) == 1
        assert [_folder(session).exists() for session in (stuck, *others)] == [True, False, False]
        assert _read(ids[stuck], stuck) == [1]

    assert parsers.forget_made_before(LATER) == 1 and not _folder(stuck).exists()


def test_an_account_whose_results_cannot_be_listed_keeps_no_others_from_the_sweep(state, monkeypatch):
    from utk_curio.sandbox.util import parsers

    anas, bens = _session(), _session(BEN)
    _keep([1], anas)
    _keep([2], bens)
    listed = Path.iterdir

    def refused(path):
        if path.parts[-2:] == (ANA, "results"):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return listed(path)

    monkeypatch.setattr(Path, "iterdir", refused)

    assert parsers.forget_made_before(LATER) == 1
    assert [_folder(session).exists() for session in (anas, bens)] == [True, False]


# ---------------------------------------------------------------------------
# The files a run writes for its output, and rasters
# ---------------------------------------------------------------------------

def _downloaded(art_id, session) -> bytes:
    from utk_curio.common.kept_sessions import SESSION_HEADER
    from utk_curio.sandbox.app import app

    with app.test_client().get("/output-file", query_string={"fileName": art_id},
                               headers={SESSION_HEADER: session}) as answer:
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return answer.get_data()


@pytest.mark.parametrize("returned", ["path", "'notes.txt'"], ids=["its-path", "its-name"])
def test_a_runs_file_is_in_the_result_and_in_its_copy(state, returned):
    session = _session()
    code = f"path = curio_output_file('notes.txt')\nwith open(path, 'w') as notes:\n    notes.write('elm')\nreturn {returned}"

    art_id = _made(_exec(code, session))

    assert not (state.parent / "data" / "outputs").exists()
    copy = _copied(session, art_id)
    assert _downloaded(art_id, session) == b"elm"
    _forget(session)
    assert _downloaded(art_id, copy) == b"elm"
    if returned == "path":
        assert Path(_read(art_id, copy)).is_relative_to(_folder(copy)), "the copy's text names the original's file"


def test_a_path_a_dict_holds_of_its_runs_own_file_stays_right(state):
    """The run writes the file where it stays."""
    session = _session()
    art_id = _made(_exec(
        "path = curio_output_file('notes.txt')\nwith open(path, 'w') as notes:\n    notes.write('elm')\n"
        "return {'notes': path}", session,
    ))

    assert Path(_read(art_id, session)["notes"]).read_text() == "elm"


def test_a_run_that_fails_leaves_none_of_its_files(state):
    session = _session()

    answer = _exec("open(curio_output_file('notes.txt'), 'w').close()\nraise ValueError('no trees')", session)

    assert not answer["output"]["path"] and not _folder(session).exists()


@pytest.mark.parametrize("held_in", ["a-result", "a-dataset", "its-own-files"])
def test_a_raster_in_a_folder_of_curios_gets_a_name_in_the_result(state, held_in):
    """It reads on once what it was opened from is gone, and shares its bytes."""
    session, made_from = _session(), _session()
    if held_in == "its-own-files":
        opens = ("import rasterio\nimport shutil\n"
                 f"shutil.copy({str(_geotiff(state.parent / 'made.tif'))!r}, curio_output_file('dem.tif'))\n"
                 "return rasterio.open(curio_output_file('dem.tif'))")
        source = None
    else:
        source = _geotiff(state / "users" / ANA / "datasets" / "dem@1" / "data" / "dem.tif")
        opens = f"import rasterio\nreturn rasterio.open({str(source)!r})"
    if held_in == "a-result":
        first = _made(_exec(opens, made_from))
        art_id = _made(_exec("return input_0", session, inputs=first, reads={first: {"session": made_from}}))
        _forget(made_from)
    else:
        art_id = _made(_exec(opens, session))
    if source is not None:
        source.unlink()

    copy = _copied(session, art_id)
    for place in (session, copy):
        with _read(art_id, place) as raster:
            assert raster.read(1).sum() == 12 and Path(raster.name).is_relative_to(_folder(place))
        _forget(place)


def test_a_raster_of_a_persons_own_stays_where_it_is(state):
    """Whatever its size, no copy of it is made, and none is linked."""
    source, session = _geotiff(state.parent / "my-data" / "dem.tif"), _session()

    art_id = _made(_exec(f"import rasterio\nreturn rasterio.open({str(source)!r})", session))

    assert sorted(path.name for path in _folder(session).iterdir()) == ["record.json"]
    copy = _copied(session, art_id)
    _forget(session)
    with _read(art_id, copy) as raster:
        assert Path(raster.name) == source
    assert source.stat().st_nlink == 1


MOSAIC = (
    '<VRTDataset rasterXSize="4" rasterYSize="3"><SRS>EPSG:32616</SRS>'
    "<GeoTransform>440000, 30, 0, 4640000, 0, -30</GeoTransform>"
    '<VRTRasterBand dataType="Float32" band="1"><SimpleSource>'
    '<SourceFilename relativeToVRT="{relative}">{source}</SourceFilename><SourceBand>1</SourceBand>'
    "</SimpleSource></VRTRasterBand></VRTDataset>"
)
#: A run that writes a tile, a raster of two files, and texts, in the folder of its output.
WRITES = (
    "import rasterio.shutil\ntile, grid = curio_output_file('tile.tif'), curio_output_file('grid.ers')\n"
    "rasterio.shutil.copyfiles({made!r}, tile)\nrasterio.shutil.copy(tile, grid, driver='ERS')\n"
    "for name, text in {texts!r}.items():\n    beside = curio_output_file(name)\n"
    "    with open(beside, 'w') as held:\n        held.write(text.replace('TILE', tile))\n"
    "return {returned}"
)
#: What such a run returns: its texts, by their names, and the code that returns it.
HANDED_ON = {
    "a-mosaic-of-a-tile-beside-it": (
        {"mosaic.vrt": MOSAIC.format(relative=1, source="tile.tif")}, "rasterio.open(beside)"),
    "a-mosaic-that-names-it-by-its-whole-path": (
        {"mosaic.vrt": MOSAIC.format(relative=0, source="TILE")}, "rasterio.open(beside)"),
    "a-mosaic-of-a-mosaic": (
        {"west.vrt": MOSAIC.format(relative=1, source="tile.tif"),
         "mosaic.vrt": MOSAIC.format(relative=1, source="west.vrt")}, "rasterio.open(beside)"),
    "a-raster-with-a-file-beside-it": (
        {"tile.tif.aux.xml": '<PAMDataset><Metadata><MDI key="tree">elm</MDI></Metadata></PAMDataset>'},
        "rasterio.open(tile)"),
    "a-raster-of-two-files": ({}, "rasterio.open(grid)"),
    "the-path-of-a-file": ({"notes.txt": "elm"}, "beside"),
}
#: The session of an account's result, of a dashboard visitor's, and of a tab.
KEEPS = {"in-an-account": _session, "a-visitors": lambda: _session(None), "a-tabs": lambda: "bens-sign-in"}
EVERY_KEEP = pytest.mark.parametrize("keep", list(KEEPS))


def _seen(value):
    """What a raster, or the file whose path a text is, holds: the first value
    of a tuple."""
    value = value[0] if isinstance(value, tuple) else value
    if isinstance(value, str):
        return Path(value).read_text("utf-8")
    with value as raster:
        return float(raster.read(1).sum()), raster.tags().get("tree")


@EVERY_KEEP
@pytest.mark.parametrize("returns", ["input_0", "input_0, 5"], ids=["alone", "in-a-tuple"])
@pytest.mark.parametrize("what", list(HANDED_ON))
def test_a_file_a_run_hands_on_outlives_the_result_that_wrote_it(state, what, returns, keep):
    """The run below keeps it as its own, wherever that is, and so does a copy
    of either."""
    from utk_curio.sandbox.util.parsers import forget_session_artifacts

    texts, returned = HANDED_ON[what]
    made = str(_geotiff(state.parent / "made.tif"))
    wrote, hands_on = _session(), KEEPS[keep]()
    first = _made(_exec(WRITES.format(made=made, texts=texts, returned=returned), wrote))
    seen = _seen(_read(first, wrote))
    assert seen == ("elm" if returned == "beside" else (12.0, "elm" if returned == "rasterio.open(tile)" else None))
    copied = _copied(wrote, first)

    second = _made(_exec(f"return {returns}", hands_on, inputs=first, reads={first: {"session": wrote}}))
    _forget(wrote)

    assert (_seen(_read(first, copied)), _seen(_read(second, hands_on))) == (seen, seen)
    copy = _copied(hands_on, second)
    forget_session_artifacts([hands_on])
    assert _seen(_read(second, copy)) == seen


def test_a_link_a_run_makes_to_a_file_it_was_given_is_kept_as_that_file(state):
    """One in its own folder, made to write no copy there."""
    wrote, links = _session(), _session()
    writes = "path = curio_output_file('notes.txt')\nwith open(path, 'w') as held:\n    held.write('elm')\nreturn path"
    first = _made(_exec(writes, wrote))

    second = _made(_exec(
        "import os\npath = curio_output_file('notes.txt')\nos.symlink(input_0, path)\nreturn path", links,
        inputs=first, reads={first: {"session": wrote}},
    ))
    _forget(wrote)

    assert _seen(_read(second, links)) == "elm"


@EVERY_KEEP
def test_a_persons_own_file_a_run_hands_on_stays_where_it_is(state, keep):
    """A virtual raster with the tile beside it, and a text that names one: no
    copy is made of either, and none is linked."""
    tile = _geotiff(state.parent / "my-data" / "tile.tif")
    mosaic = tile.with_name("mosaic.vrt")
    mosaic.write_text(MOSAIC.format(relative=1, source="tile.tif"), encoding="utf-8")
    session = KEEPS[keep]()

    laid = _made(_exec(f"import rasterio\nreturn rasterio.open({str(mosaic)!r})", session))
    named = _made(_exec(f"return {str(tile)!r}", session))

    with _read(laid, session) as raster:
        assert (Path(raster.name), raster.read(1).sum()) == (mosaic, 12)
    assert _read(named, session) == str(tile)
    assert {path.stat().st_nlink for path in tile.parent.iterdir()} == {1}


def test_with_isolation_on_a_text_that_names_a_file_gives_it_no_second_name(state, monkeypatch):
    """It is the word of code that may not open another account's file: this
    server, which may, would hand it over."""
    from utk_curio.sandbox.app import api

    hers = _made(_exec("path = curio_output_file('notes.txt')\nopen(path, 'w').close()\nreturn path", _session()))
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))
    [notes] = state.glob(f"users/{ANA}/results/*/outputs/{hers}/notes.txt")
    session = _session(BEN)

    art_id = _keep(str(notes), session)

    assert _read(art_id, session) == str(notes)
    assert notes.stat().st_nlink == 1 and [path.name for path in _folder(session).iterdir()] == ["record.json"]


def test_a_raster_a_run_of_its_own_made_is_moved_into_the_result(state, scratch):
    from utk_curio.sandbox.util import staging

    session = _session()
    made = _geotiff(scratch / "out.tif", 2)

    art_id = staging.persist_output({"kind": "raster", "path": str(made)}, session_id=session)

    assert not made.exists() and (_folder(session) / f"{art_id}.tif").is_file()
    folder = scratch / "next"
    folder.mkdir()
    assert staging.stage_input(art_id, folder, session_id=session)["kind"] == "raster"


def test_a_copied_raster_is_ready_for_a_map_and_stays_so_when_the_original_goes(here, state):  # noqa: F811
    """The smaller images made for a large one come with its copy: they are
    made once, and each goes with its own file."""
    from utk_curio.sandbox.util import staging

    session = _session()
    made = _large(state.parent / "city.tif", 30, 60, 90)
    art_id = staging.persist_output({"kind": "raster", "path": str(made)}, session_id=session)
    hers = here.ready(art_id, session=session)["key"]

    copy = _copied(session, art_id)
    status, answer = here.opening(art_id, session=copy)

    assert (status, answer.get("state")) == (200, "ready"), answer
    assert answer["key"] != hers and here.reads.kinds().count("map_tiles.overviews") == 1
    _forget(session)
    here.sweep()
    assert here.sources() == [answer["key"]] and _near(here.color(answer["key"]), (30, 60, 90))

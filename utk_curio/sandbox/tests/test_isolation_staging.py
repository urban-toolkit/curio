"""Artifacts crossing into and out of a child's scratch directory.

This is the data path minus the fork, and it runs on every platform. Two
round trips matter:

- **store -> scratch -> user code**: ``stage_input`` writes files a child can
  read, and ``child.rebuild_input`` turns them back into the object the node
  sees. If this loses a CRS or an object column, dataflows silently corrupt.
- **user code -> scratch -> store**: ``child.serialize_output`` writes files
  and ``persist_output`` files them away, after which ``load_from_duckdb``
  must return what the node returned.

Session scoping is tested here too, because it lives in the parent
deliberately: a compromised child cannot reach the check that stops it reading
another session's artifacts.
"""

import functools
import json
import os
import shutil
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point

from utk_curio.sandbox.isolation import child, protocol
from utk_curio.sandbox.util import staging
from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

from .conftest import _pool_raster, _raster, _rebuilt_rasters, _stored_bundle, _stored_with_rasters

# ``workspace`` and ``scratch`` are the suite's fixtures (conftest.py).


# ---------------------------------------------------------------------------
# store -> scratch
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected_kind", [
    (None, "null"),
    (True, "bool"),
    (7, "int"),
    (1.5, "float"),
    ("text", "str"),
])
def test_scalars_stage_inline(workspace, scratch, value, expected_kind):
    """Scalars ride in the request; no file is needed."""
    art_id = save_to_duckdb(value)
    spec = staging.stage_input(art_id, scratch)
    assert spec["kind"] == expected_kind
    if expected_kind != "null":
        assert spec["value"] == value
    assert child.rebuild_input(spec, scratch) == value or value is None


def test_dataframe_round_trips_into_user_code(workspace, scratch):
    frame = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    art_id = save_to_duckdb(frame)

    spec = staging.stage_input(art_id, scratch)
    assert spec["kind"] == "dataframe"
    assert (scratch / spec["file"]).exists()

    rebuilt = child.rebuild_input(spec, scratch)
    pd.testing.assert_frame_equal(rebuilt, frame)


def test_geodataframe_keeps_crs_and_geometry(workspace, scratch):
    gdf = gpd.GeoDataFrame(
        {"a": [1, 2]},
        geometry=[Point(0, 0), Point(1, 1)],
        crs="EPSG:4326",
    )
    art_id = save_to_duckdb(gdf)

    rebuilt = child.rebuild_input(staging.stage_input(art_id, scratch), scratch)
    assert isinstance(rebuilt, gpd.GeoDataFrame)
    assert rebuilt.crs == gdf.crs
    assert rebuilt.geometry.equals(gdf.geometry)


def test_object_columns_survive_the_trip(workspace, scratch):
    """These are JSON-encoded for parquet; the spec has to carry which ones."""
    frame = pd.DataFrame({"payload": [{"k": 1}, [1, 2]]})
    art_id = save_to_duckdb(frame)

    spec = staging.stage_input(art_id, scratch)
    assert spec["encoded_object_columns"] == ["payload"]

    rebuilt = child.rebuild_input(spec, scratch)
    assert rebuilt["payload"].tolist() == [{"k": 1}, [1, 2]]


@pytest.mark.parametrize("value", [[1, 2, 3], {"a": 1, "b": [2]}])
def test_containers_stage_as_json(workspace, scratch, value):
    art_id = save_to_duckdb(value)
    spec = staging.stage_input(art_id, scratch)
    assert spec["kind"] == "json"
    assert child.rebuild_input(spec, scratch) == value


def test_a_tuple_stages_as_a_sequence(workspace, scratch):
    art_id = save_to_duckdb((1, "two", pd.DataFrame({"a": [1]})))
    spec = staging.stage_input(art_id, scratch)

    assert spec["kind"] == "sequence"
    assert spec["container"] == "tuple"
    assert [item["kind"] for item in spec["items"]] == ["int", "str", "dataframe"]

    rebuilt = child.rebuild_input(spec, scratch)
    assert isinstance(rebuilt, tuple)
    assert rebuilt[0] == 1 and rebuilt[1] == "two"
    pd.testing.assert_frame_equal(rebuilt[2], pd.DataFrame({"a": [1]}))


def test_staged_filenames_are_distinct_per_slot(workspace, scratch):
    """A merge node's inputs must not overwrite each other."""
    ids = [save_to_duckdb(pd.DataFrame({"a": [n]})) for n in range(3)]
    spec = staging.stage_outputs_list([{"path": i} for i in ids], scratch)

    names = [item["file"] for item in spec["items"]]
    assert len(set(names)) == 3, names
    rebuilt = child.rebuild_input(spec, scratch)
    assert [int(frame["a"][0]) for frame in rebuilt] == [0, 1, 2]


def test_every_staged_filename_is_one_the_parent_would_accept(workspace, scratch):
    """Staged names are reused as output names, so they must satisfy the check."""
    art_id = save_to_duckdb((pd.DataFrame({"a": [1]}), [1, 2], 3))
    spec = staging.stage_input(art_id, scratch)

    def check(node):
        if "file" in node:
            protocol.validate_scratch_filename(node["file"])
        for item in node.get("items", []) or []:
            check(item)

    check(spec)


# ---------------------------------------------------------------------------
# Session scoping stays in the parent
# ---------------------------------------------------------------------------

def test_another_sessions_artifact_cannot_be_staged(workspace, scratch):
    art_id = save_to_duckdb(pd.DataFrame({"a": [1]}), session_id="session-a")

    with pytest.raises(KeyError):
        staging.stage_input(art_id, scratch, session_id="session-b")


def test_the_owning_session_can_stage_it(workspace, scratch):
    art_id = save_to_duckdb(pd.DataFrame({"a": [1]}), session_id="session-a")
    spec = staging.stage_input(art_id, scratch, session_id="session-a")
    assert spec["kind"] == "dataframe"


def test_a_pre_isolation_artifact_is_still_readable(workspace, scratch):
    """Rows written before session tagging have session_id NULL."""
    art_id = save_to_duckdb(pd.DataFrame({"a": [1]}))
    spec = staging.stage_input(art_id, scratch, session_id="any-session")
    assert spec["kind"] == "dataframe"


def test_a_missing_artifact_reports_as_missing(workspace, scratch):
    with pytest.raises(KeyError):
        staging.stage_input("no-such-artifact", scratch)


# ---------------------------------------------------------------------------
# A raster an input holds inline is staged from the output it was read from
# (the helpers are the suite's: conftest.py)
# ---------------------------------------------------------------------------

def test_a_raster_held_inline_is_staged_from_the_output_it_was_read_from(workspace, scratch):
    """The child reads the raster from the scratch directory, staged from
    the output and part the envelope names, as a stored raster is staged."""
    dem = _raster(workspace, "dem.tif", 4)
    other = _raster(workspace, "other.tif", 3)
    other.close()
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "mine", dem)

    spec = staging.stage_outputs_list([_pool_raster(art_id, 1, workspace / "other.tif")], scratch, session_id="mine")

    written = (scratch / spec["items"][0]["file"]).read_text(encoding="utf-8")
    assert "other.tif" not in written, written
    staged = scratch / json.loads(written)["data"]
    assert os.path.dirname(os.path.realpath(staged)) == os.path.realpath(scratch)
    assert staged.read_bytes() == (workspace / "dem.tif").read_bytes()
    [(name, width, metadata)] = _rebuilt_rasters(spec, scratch)
    assert os.path.dirname(os.path.realpath(name)) == os.path.realpath(scratch)
    assert (width, metadata) == (4, {"name": "dem"})


def test_a_raster_held_inline_counts_a_dicts_values_as_the_canvas_counts_them(workspace, scratch):
    """``part`` counts a dict's values in the order a page reads its keys,
    whole numbers first by their value (``rasters._parts``), as the Data
    Pool counts them."""
    later = _raster(workspace, "2021.tif", 4)
    earlier = _raster(workspace, "2020.tif", 3)
    art_id = _stored_with_rasters(
        {"roads": pd.DataFrame({"a": [1]}), "2021": later, "2020": earlier}, "mine", later, earlier,
    )

    spec = staging.stage_outputs_list(
        [_pool_raster(art_id, 0, workspace / "2021.tif"), _pool_raster(art_id, 1, workspace / "2020.tif")],
        scratch, session_id="mine",
    )

    assert [width for _name, width, _metadata in _rebuilt_rasters(spec, scratch)] == [3, 4]


def test_a_raster_held_inline_from_another_sessions_output_is_refused(workspace, scratch):
    dem = _raster(workspace, "dem.tif", 4)
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "session-a", dem)

    with pytest.raises(KeyError, match=f"No artifact with id {art_id}"):
        staging.stage_outputs_list([_pool_raster(art_id, 1, workspace / "dem.tif")], scratch, session_id="session-b")
    assert not list(scratch.glob("*.tif"))


def test_a_raster_held_inline_is_staged_under_the_session_the_backend_names_for_its_output(workspace, scratch):
    """A run that is not kept reads the kept output its input names under
    the session that made it, which the backend names (``saved_paths``): so
    does a raster held inline, which names that output."""
    dem = _raster(workspace, "dem.tif", 4)
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "kept-session", dem)

    spec = staging.stage_outputs_list(
        [_pool_raster(art_id, 1, workspace / "dem.tif")], scratch, session_id="sign-in",
        saved_paths={art_id: {"session": "kept-session"}},
    )

    [(name, width, _metadata)] = _rebuilt_rasters(spec, scratch)
    assert os.path.dirname(os.path.realpath(name)) == os.path.realpath(scratch)
    assert width == 4


def test_a_raster_held_inline_that_names_no_output_is_refused(workspace, scratch):
    dem = _raster(workspace, "dem.tif", 4)
    dem.close()

    with pytest.raises(KeyError, match="names no stored output"):
        staging.stage_outputs_list([{"dataType": "raster", "data": str(workspace / "dem.tif")}], scratch,
                                   session_id="mine")
    assert not list(scratch.glob("*.tif"))


@pytest.mark.parametrize("part", [0, 2, "1"])
def test_a_raster_held_inline_whose_part_holds_no_raster_is_refused(workspace, scratch, part):
    dem = _raster(workspace, "dem.tif", 4)
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "mine", dem)

    with pytest.raises(KeyError, match="is not a raster"):
        staging.stage_outputs_list([_pool_raster(art_id, part, workspace / "dem.tif")], scratch, session_id="mine")


def test_a_raster_in_an_envelope_held_inline_is_staged_and_the_request_keeps_what_it_sent(workspace, scratch):
    """A raster in an ``outputs`` envelope the input holds is read from the
    output it was read from too, written in a copy of its envelope, and the
    request's element is left as it came."""
    dem = _raster(workspace, "dem.tif", 4)
    other = _raster(workspace, "other.tif", 3)
    other.close()
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "mine", dem)
    element = {"dataType": "outputs", "data": [{"dataType": "int", "data": 7},
                                               _pool_raster(art_id, 1, workspace / "other.tif")]}
    sent = json.loads(json.dumps(element))

    spec = staging.stage_outputs_list([element], scratch, session_id="mine")

    assert element == sent
    written = (scratch / spec["items"][0]["file"]).read_text(encoding="utf-8")
    assert "other.tif" not in written, written
    [(number, raster)] = child.rebuild_input(spec, scratch)
    try:
        assert number == 7
        assert os.path.dirname(os.path.realpath(raster.name)) == os.path.realpath(scratch)
        assert raster.width == 4
    finally:
        raster.close()


def test_a_requests_list_holding_a_raster_inline_is_staged_from_the_output_it_names(workspace, scratch):
    """An ``outputs`` input the request carries as a list reaches
    ``runner._build_input_spec`` as that list: a Python node's raster it
    holds inline is read from the output it names."""
    from utk_curio.sandbox.isolation import runner

    dem = _raster(workspace, "dem.tif", 4)
    other = _raster(workspace, "other.tif", 3)
    other.close()
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "mine", dem)

    spec = runner._build_input_spec(
        str([_pool_raster(art_id, 1, workspace / "other.tif")]), "outputs", str(scratch), "mine",
    )

    [(name, width, _metadata)] = _rebuilt_rasters(spec, scratch)
    assert os.path.dirname(os.path.realpath(name)) == os.path.realpath(scratch)
    assert width == 4


@pytest.mark.parametrize("in_an_envelope", [False, True], ids=["raster", "raster-in-an-envelope"])
def test_an_isolated_run_refuses_a_stored_bundle_whose_raster_names_an_output(
    workspace, scratch, monkeypatch, in_an_envelope,
):
    """A bundle stored whole reaches a node as its wrapper's one id
    (``runner._build_input_spec``). A Python node's raster one of its
    elements holds, itself or in an ``outputs`` envelope, fails the input
    with ``STORED_RASTER_BY_NAME`` before anything of the bundle is staged,
    and the node's run gives that message without starting its child."""
    from utk_curio.sandbox.isolation import runner, supervisor

    dem = _raster(workspace, "dem.tif", 4)
    other = _raster(workspace, "other.tif", 3)
    other.close()
    art_id = _stored_with_rasters((pd.DataFrame({"a": [1]}), dem), "mine", dem)
    element = _pool_raster(art_id, 1, workspace / "other.tif")
    if in_an_envelope:
        element = {"dataType": "outputs", "data": [{"dataType": "int", "data": 7}, element]}
    bundle_id = _stored_bundle(element)

    try:
        runner._build_input_spec(bundle_id, "outputs", str(scratch), "mine")
    except KeyError as error:
        refused = error
    else:
        refused = None

    staged = sorted(path.name for path in scratch.iterdir())
    assert staged == [], f"the stored bundle was staged: {staged}"
    from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

    assert refused is not None and refused.args == (STORED_RASTER_BY_NAME,), refused

    started = []
    monkeypatch.setattr(supervisor, "ZygoteClient", lambda socket_path: started.append(socket_path))
    config = runner.IsolationConfig(socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5)
    result = runner.execute_isolated(
        "    return input_0\n", bundle_id, "curio.builtin/python-computation", "outputs",
        session_id="mine", config=config,
    )

    assert started == [], "the run started its child"
    assert result["stderr"] == f"This node's input could not be loaded: {KeyError(STORED_RASTER_BY_NAME)}"


# ---------------------------------------------------------------------------
# A value an input holds inline reaches the child as it came
# ---------------------------------------------------------------------------

def test_a_value_held_inline_with_a_lone_surrogate_reaches_the_child_as_it_came(workspace, scratch):
    """A request's JSON can hold a lone surrogate, which UTF-8 cannot: the
    element is staged all the same, and the child reads it as the in-process
    path reads it (``stored_inputs.read_element``). A list keeps its items as
    they came on both paths; a table cannot hold one on either."""
    from utk_curio.sandbox.util.stored_inputs import read_element

    name = "Caf" + chr(0xD800)
    element = {"dataType": "list", "data": [name, "Bar"]}

    spec = staging.stage_outputs_list([element], scratch)

    [rebuilt] = child.rebuild_input(spec, scratch)
    assert rebuilt == [name, "Bar"] == read_element(json.loads(json.dumps(element)))


# ---------------------------------------------------------------------------
# scratch -> store
# ---------------------------------------------------------------------------

def _node_run(code, scratch, *, input_spec=None, dataset_paths=None):
    """Run node code in-process, as the child runs it: its manifest. The
    Data Catalog files *dataset_paths* names, by their ids, are staged into
    *scratch* first, as the parent stages them (``stage_dataset_paths``)."""
    request = {
        "code": code,
        "node_type": "curio.builtin/python-computation",
        "data_type": "",
        "scratch_dir": str(scratch),
        "input": input_spec or {"kind": "none"},
        "dataset_paths": staging.stage_dataset_paths(dataset_paths or {}, scratch),
        "session_imports": [],
        "limits": {},
    }

    def namespace_factory():
        import numpy as np
        return {"__builtins__": __builtins__, "pd": pd, "gpd": gpd, "np": np}

    return child.run_node(request, namespace_factory)


def _run_and_persist(code, scratch, *, session_id=None, input_spec=None, dataset_paths=None):
    """Run node code in-process and file its output away, as the parent would."""
    manifest = _node_run(code, scratch, input_spec=input_spec, dataset_paths=dataset_paths)
    assert manifest["ok"], manifest["stderr"]

    child.write_result(manifest, scratch)
    from utk_curio.sandbox.isolation import supervisor
    validated = supervisor.read_child_manifest(scratch)

    art_id = staging.persist_output(validated["output"], session_id=session_id)
    return art_id


@pytest.mark.parametrize("code,expected", [
    ("    return 42\n", 42),
    ("    return 'hello'\n", "hello"),
    ("    return True\n", True),
    ("    return 2.5\n", 2.5),
    ("    return [1, 2, 3]\n", [1, 2, 3]),
    ("    return {'a': 1}\n", {"a": 1}),
])
def test_child_output_becomes_a_loadable_artifact(workspace, scratch, code, expected):
    art_id = _run_and_persist(code, scratch)
    assert load_from_duckdb(art_id) == expected


def test_a_dataframe_output_round_trips_through_the_store(workspace, scratch):
    art_id = _run_and_persist(
        "    return pd.DataFrame({'a': [1, 2], 'b': ['x', 'y']})\n", scratch
    )
    pd.testing.assert_frame_equal(
        load_from_duckdb(art_id), pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    )


def test_a_geodataframe_output_keeps_its_crs(workspace, scratch):
    art_id = _run_and_persist(
        "    from shapely.geometry import Point\n"
        "    return gpd.GeoDataFrame({'a': [1]}, geometry=[Point(3, 4)], crs='EPSG:4326')\n",
        scratch,
    )
    loaded = load_from_duckdb(art_id)
    assert isinstance(loaded, gpd.GeoDataFrame)
    assert loaded.crs == "EPSG:4326"
    assert loaded.geometry.iloc[0].x == 3


def test_what_a_map_editor_says_of_a_table_goes_through_an_isolated_run_apart_from_its_metadata(workspace, scratch):
    """The next node, isolated too, reads the metadata as the table gives it."""
    art_id = _run_and_persist(
        "    from shapely.geometry import Point\n"
        "    table = gpd.GeoDataFrame({'a': [1]}, geometry=[Point(3, 4)], crs='EPSG:4326')\n"
        "    table.__dict__['metadata'] = {'name': 'zones', 'curioMapEditor': {'name': 'districts'}}\n"
        "    return table\n",
        scratch,
    )
    downstream = scratch.parent / "scratch2"
    downstream.mkdir()

    read = child.rebuild_input(staging.stage_input(art_id, downstream), downstream)
    assert (read.__dict__["metadata"], read.__dict__.get("curioMapEditor")) == ({"name": "zones"}, {"name": "districts"})


def test_a_tuple_output_round_trips(workspace, scratch):
    art_id = _run_and_persist("    return (1, 'two')\n", scratch)
    loaded = load_from_duckdb(art_id)
    assert loaded == (1, "two")


def test_a_dict_of_frames_output_round_trips_through_the_store(workspace, scratch):
    """A dict holding frames, such as a layer group's layers, is stored as
    the in-process worker stores it: each value an artifact of its own,
    under its key, in order."""
    art_id = _run_and_persist(
        "    from shapely.geometry import Point\n"
        "    return {'points': gpd.GeoDataFrame({'a': [1]}, geometry=[Point(3, 4)], crs='EPSG:4326'),\n"
        "            'table': pd.DataFrame({'b': [2]}), 'count': 2}\n",
        scratch,
    )
    loaded = load_from_duckdb(art_id)
    assert list(loaded) == ["points", "table", "count"]
    assert isinstance(loaded["points"], gpd.GeoDataFrame)
    assert loaded["points"].crs == "EPSG:4326" and loaded["points"].geometry.iloc[0].x == 3
    pd.testing.assert_frame_equal(loaded["table"], pd.DataFrame({"b": [2]}))
    assert loaded["count"] == 2


def test_a_list_of_frames_output_round_trips_through_the_store(workspace, scratch):
    art_id = _run_and_persist(
        "    return [pd.DataFrame({'a': [1]}), pd.DataFrame({'a': [2]})]\n", scratch,
    )
    loaded = load_from_duckdb(art_id)
    assert isinstance(loaded, list)
    assert [int(frame["a"].iloc[0]) for frame in loaded] == [1, 2]


#: A table of forty runs, and for each run its row, a table and twelve rasters.
FORTY_RUNS = """
    import rasterio
    from rasterio.transform import from_origin

    def raster(run, hour):
        path = f"{SCRATCH}/run-{run}-{hour}.tif"
        with rasterio.open(path, "w", driver="GTiff", width=2, height=2, count=1, dtype="int16", crs="EPSG:3857",
                           transform=from_origin(0, 20, 10, 10)) as made:
            made.write(np.full((1, 2, 2), 100 * run + hour, dtype="int16"))
        return rasterio.open(path)

    return {
        "runs": pd.DataFrame({"run": range(40)}),
        "fields": [{"about": {"run": run}, "variables": pd.DataFrame({"hour": range(12)}),
                    **{f"hour {hour}": raster(run, hour) for hour in range(12)}} for run in range(40)],
    }
"""


def test_forty_runs_with_twelve_rasters_each_reach_the_store_from_a_run_of_their_own(workspace, scratch):
    """480 files in one result, three levels down: what the run hands back names
    each of them, and the store gives each back in its place."""
    art_id = _run_and_persist(FORTY_RUNS.replace("{SCRATCH}", str(scratch)), scratch)

    loaded = load_from_duckdb(art_id)
    rasters = [[run[f"hour {hour}"] for hour in range(12)] for run in loaded["fields"]]
    try:
        assert loaded["runs"]["run"].tolist() == [run["about"]["run"] for run in loaded["fields"]] == list(range(40))
        assert all(run["variables"]["hour"].tolist() == list(range(12)) for run in loaded["fields"])
        assert [[int(raster.read(1)[0, 0]) for raster in of_run] for of_run in rasters] == [
            [100 * run + hour for hour in range(12)] for run in range(40)
        ]
    finally:
        for raster in (each for of_run in rasters for each in of_run):
            raster.close()


def test_the_output_is_tagged_with_the_session(workspace, scratch):
    art_id = _run_and_persist("    return 1\n", scratch, session_id="session-a")
    # The owning session reads it; another session must not.
    assert load_from_duckdb(art_id, session_id="session-a") == 1
    with pytest.raises(KeyError):
        load_from_duckdb(art_id, session_id="session-b")


def test_a_full_input_to_output_cycle(workspace, scratch):
    """One node's output becomes the next node's input, all through staging."""
    first = _run_and_persist("    return pd.DataFrame({'a': [1, 2, 3]})\n", scratch)

    downstream_scratch = scratch.parent / "scratch2"
    downstream_scratch.mkdir()
    spec = staging.stage_input(first, downstream_scratch)
    second = _run_and_persist(
        "    return int(input_0['a'].sum())\n", downstream_scratch, input_spec=spec
    )
    assert load_from_duckdb(second) == 6


def test_persist_refuses_a_descriptor_naming_a_missing_file(workspace, scratch):
    with pytest.raises(staging.StagingError):
        staging.persist_output(
            {"kind": "dataframe", "file": "gone.parquet",
             "path": str(scratch / "gone.parquet")}
        )


def _a_link_to(text):
    """What makes a link at a path, to a file of its own that holds *text*."""

    def make(path):
        target = path.parent.parent / f"linked-{path.name}"
        target.write_text(text, encoding="utf-8")
        os.symlink(target, path)

    return make


@pytest.mark.parametrize("make,kind,name", [
    (os.mkfifo, "dataframe", "out.parquet"),
    (os.mkdir, "list", "out.json"),
    (_a_link_to("[1, 2]"), "list", "out.json"),
], ids=["a-named-pipe-as-a-frame", "a-folder-as-a-list", "a-link-as-a-list"])
def test_a_run_output_that_is_not_a_regular_file_is_refused(workspace, scratch, make, kind, name):
    """A named pipe named as a frame's file, or a folder or a link named as a
    list's, fails the persist as a file that is not there does: no row names
    it, and it stays where the child left it."""
    import stat

    from utk_curio.sandbox.util.db import get_connection

    source = scratch / name
    make(source)
    made = stat.S_IFMT(os.lstat(source).st_mode)

    with pytest.raises(staging.StagingError, match="child named an output that is not a regular file"):
        staging.persist_output({"kind": kind, "file": name, "path": str(source), "meta": {}})

    assert get_connection().execute("SELECT count(*) FROM artifacts").fetchone() == (0,)
    assert stat.S_IFMT(os.lstat(source).st_mode) == made


def _on_a_thread(call, pipe, *, seconds=5.0):
    """What *call* returned or raised, run on a thread of its own, and
    whether *pipe* was opened to write before it ended: *pipe* itself, never
    through a link."""
    import contextlib
    import threading
    import time

    outcome = {}

    def run():
        try:
            outcome["returned"] = call()
        except Exception as error:  # noqa: BLE001 - the test reads what it raised
            outcome["raised"] = error

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    opened = False
    until = time.monotonic() + seconds
    while worker.is_alive() and time.monotonic() < until:
        with contextlib.suppress(OSError):
            os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW))
            opened = True
        worker.join(0.1)
    return outcome, opened


@pytest.mark.parametrize("make", [
    os.mkfifo, os.mkdir, _a_link_to(json.dumps({"ok": True, "output": {"kind": "int", "value": 7}})),
], ids=["a-named-pipe", "a-folder", "a-link"])
def test_a_result_manifest_that_is_not_a_regular_file_is_refused(scratch, make):
    """A child whose result manifest is a named pipe, a folder or a link,
    even a link to a manifest, fails with a clear message, as one that left
    none does."""
    from utk_curio.sandbox.isolation import supervisor

    path = scratch / child.RESULT_FILENAME
    make(path)

    outcome, opened = _on_a_thread(lambda: supervisor.read_child_manifest(str(scratch)), path)

    assert isinstance(outcome.get("raised"), supervisor.IsolatedExecutionError), outcome
    assert "result manifest is not a regular file" in str(outcome["raised"])
    assert not opened


def _child_file(scratch, kind, *, mode=0o666):
    """The descriptor of a file a child left for *kind*, at *mode*: 0o666 is
    what a child's file is under ``umask 000``."""
    if kind == "raster":
        path = scratch / "out.tif"
        path.write_bytes(b"II*\x00")
        descriptor = {"kind": "raster", "file": path.name, "path": str(path)}
    else:
        path = scratch / "out.parquet"
        pd.DataFrame({"a": [1]}).to_parquet(path)
        descriptor = {"kind": "dataframe", "file": path.name, "path": str(path), "meta": {}}
    os.chmod(path, mode)
    return descriptor


def _stored_files(workspace):
    return sorted(path for path in (workspace / "data" / "artifacts").rglob("*") if path.is_file())


@pytest.mark.parametrize("kind", ["dataframe", "raster", "outputs"])
def test_a_file_a_child_wrote_becomes_the_sandboxes_own(workspace, scratch, monkeypatch, kind):
    """A move keeps a file's owner, the execution account every child runs
    as, and a later run's staged input is a hardlink to the stored file. So
    with an execution account each file the store takes from a child, a
    bundle's parts too, becomes the sandbox's own, readable by every child and
    writable by none."""
    import stat

    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown",
                        lambda fd, uid, gid: taken.append((os.fstat(fd).st_ino, uid, gid)))
    descriptor = _child_file(scratch, "raster" if kind == "raster" else "dataframe")
    if kind == "outputs":
        descriptor = {"kind": "outputs", "items": [descriptor]}

    staging.persist_output(descriptor, exec_uid=1000)

    stored = _stored_files(workspace)
    assert len(stored) == 1
    assert taken == [(stored[0].stat().st_ino, 0, os.getegid())]
    assert stat.S_IMODE(stored[0].stat().st_mode) == staging.STORED_FILE_MODE == 0o644


def test_without_an_execution_account_a_childs_file_is_left_as_it_was(workspace, scratch, monkeypatch):
    """Without one, a child runs as the sandbox's own account, or as root, so
    there is no one to take the file from, and the CI stacks that widen the
    creation mask keep their files as made."""
    import stat

    taken = []
    monkeypatch.setattr(staging.os, "fchown", lambda *args: taken.append(args))

    staging.persist_output(_child_file(scratch, "dataframe"))

    stored = _stored_files(workspace)
    assert len(stored) == 1
    assert taken == []
    assert stat.S_IMODE(stored[0].stat().st_mode) == 0o666


def test_a_file_that_cannot_be_taken_fails_the_persist_and_goes(workspace, scratch, monkeypatch):
    """Rather than stay where a later child could write it: no row names it,
    and the store does not keep it."""
    from utk_curio.sandbox.util.db import get_connection

    def refuse(*_args):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", refuse)

    with pytest.raises(staging.StagingError, match="could not take .* from the child"):
        staging.persist_output(_child_file(scratch, "dataframe"), exec_uid=1000)

    assert _stored_files(workspace) == []
    assert get_connection().execute("SELECT count(*) FROM artifacts").fetchone() == (0,)


def test_a_named_file_that_cannot_be_taken_leaves_no_folder_behind(workspace, scratch, monkeypatch):
    """A file a run's text output names that cannot be taken from the child
    fails as any file that cannot be taken does, and leaves no empty folder
    of the run's files behind."""
    from utk_curio.sandbox.util import output_files
    from utk_curio.sandbox.util.parsers import _make_id

    def refuse(*_args):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", refuse)
    (scratch / "trees.csv").write_text("tree\noak\n", encoding="utf-8")
    art_id = _make_id()

    with pytest.raises(staging.StagingError, match="could not take trees.csv from the child"):
        output_files.keep_named_file(
            {"kind": "str", "value": "trees.csv"}, str(scratch), ["trees.csv"], art_id, exec_uid=1000,
        )

    assert not os.path.lexists(output_files.run_output_dir(art_id))


def _inode_of(path, dir_fd):
    """``(device, inode)`` of *path* itself, in the folder *dir_fd* when one
    is given, or None when nothing is there."""
    try:
        status = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    except (OSError, TypeError):
        return None  # nothing there, or not a name: not the run's file
    return status.st_dev, status.st_ino


def _replacing_first(replaced, checked, swap, real, source, *args, **kwargs):
    """A move or a second name (*real*) of *source*, made just after *swap*
    when it is the first that reaches the file *checked*."""
    if not replaced and _inode_of(source, kwargs.get("src_dir_fd")) == checked:
        replaced.append(source)
        swap()
    return real(source, *args, **kwargs)


def test_a_run_file_is_kept_as_the_file_that_was_checked(workspace, scratch, monkeypatch, tmp_path):
    """The file a run's text output names is kept in the run's folder as the
    file that was checked, even when its name in the scratch directory leads
    to a link once the check is done, just as the file is moved into the
    run's folder: the folder holds the bytes the run wrote, and no link."""
    from utk_curio.sandbox.util import output_files
    from utk_curio.sandbox.util.parsers import _make_id

    elsewhere = tmp_path / "elsewhere.csv"
    elsewhere.write_text("elsewhere\n", encoding="utf-8")
    written = scratch / "trees.csv"
    written.write_text("tree\noak\n", encoding="utf-8")
    status = os.lstat(written)
    real_rename, real_symlink = os.rename, os.symlink

    def swap():
        real_rename(written, tmp_path / "aside.csv")
        real_symlink(elsewhere, written)

    replaced = []
    for name in ("rename", "replace", "link"):
        monkeypatch.setattr(os, name, functools.partial(
            _replacing_first, replaced, (status.st_dev, status.st_ino), swap, getattr(os, name),
        ))
    art_id = _make_id()

    kept = output_files.keep_named_file(
        {"kind": "str", "value": "trees.csv"}, str(scratch), ["trees.csv"], art_id,
    )

    assert replaced, "the file was never moved into the run's folder"
    folder = output_files.run_output_dir(art_id)
    assert not os.path.islink(folder / "trees.csv"), "the run's folder keeps a link"
    assert kept == folder / "trees.csv"
    assert kept.read_text(encoding="utf-8") == "tree\noak\n"
    assert os.listdir(folder) == ["trees.csv"]
    assert elsewhere.read_text(encoding="utf-8") == "elsewhere\n"


@pytest.mark.parametrize("make", [os.mkfifo, os.mkdir], ids=["a-named-pipe", "a-folder"])
def test_a_file_to_take_that_is_not_a_regular_file_fails_the_persist_and_goes(scratch, monkeypatch, make):
    """With an execution account, a file the store would take from a child
    that is not a regular file is not taken: it fails the persist as a file
    that cannot be taken does, and goes."""
    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", lambda *args: taken.append(args))
    path = scratch / "taken.parquet"
    make(path)

    outcome, opened = _on_a_thread(lambda: staging._take_from_child(str(path)), path)

    assert isinstance(outcome.get("raised"), staging.StagingError), outcome
    assert "could not take taken.parquet from the child: not a regular file" in str(outcome["raised"])
    assert not opened
    assert taken == []
    assert not os.path.lexists(path)


def test_a_stored_output_of_several_names_fails_the_persist(workspace, scratch, monkeypatch):
    """With an execution account, a stored output that has another name, and
    is not yet a file the store keeps (the sandbox's own at
    STORED_FILE_MODE), fails the persist as a file that cannot be taken does,
    and changes nothing else."""
    import stat

    from utk_curio.sandbox.util.db import get_connection

    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", lambda *args: taken.append(args))
    descriptor = _child_file(scratch, "dataframe", mode=0o600)
    other = scratch / "kept.parquet"
    os.link(descriptor["path"], other)
    before = os.lstat(other)

    with pytest.raises(staging.StagingError, match="could not take .* from the child"):
        staging.persist_output(descriptor, exec_uid=1000)

    after = os.lstat(other)
    assert (after.st_uid, stat.S_IMODE(after.st_mode)) == (before.st_uid, 0o600), (after.st_uid, oct(after.st_mode))
    assert taken == []
    assert _stored_files(workspace) == []
    assert get_connection().execute("SELECT count(*) FROM artifacts").fetchone() == (0,)


def _staged_raster(workspace, scratch, read, mode=staging.STORED_FILE_MODE):
    """A raster a run staged, the sandbox's own file at *mode*, by default
    STORED_FILE_MODE as the store keeps one: read from a stored output, or
    from a saved output of its dataflow (``stage_saved_output``). The file it
    was staged from, and the input spec."""
    if read == "stored":
        dem = _raster(workspace, "dem.tif", 4)
        art_id = _stored_with_rasters(dem, "mine", dem)
        os.chmod(workspace / "dem.tif", mode)
        return workspace / "dem.tif", staging.stage_input(art_id, scratch, session_id="mine")
    saved = workspace / "saved"
    saved.mkdir()
    _raster(saved, "dem.tif", 4).close()
    os.chmod(saved / "dem.tif", mode)
    return saved / "dem.tif", staging.stage_saved_output(
        {"path": str(saved / "dem.tif"), "dataType": "raster"}, scratch, name="dem",
    )


def _persisted_raster(scratch, spec):
    """What persisting, with an execution account, a run's raster output
    that names the file *spec* staged gives: the path its row names, or
    the error it raised."""
    from utk_curio.sandbox.util.db import get_connection

    descriptor = {"kind": "raster", "file": spec["file"], "path": str(scratch / spec["file"])}
    try:
        art_id = staging.persist_output(descriptor, exec_uid=1000)
    except staging.StagingError as error:
        return error
    return get_connection().execute("SELECT value_str FROM artifacts WHERE id = ?", [art_id]).fetchone()[0]


@pytest.mark.parametrize("read", ["stored", "saved"], ids=["a-stored-output", "a-saved-output"])
def test_a_raster_a_node_hands_on_as_it_got_it_is_stored(workspace, scratch, monkeypatch, read):
    """With an execution account, a raster a node hands on as it got it,
    staged as a second name of a file the store keeps, is stored as that
    file: a row names it at a new path, the one file stays the sandbox's own
    at STORED_FILE_MODE, and nothing is handed over."""
    import stat

    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", lambda *args: taken.append(args))
    kept, spec = _staged_raster(workspace, scratch, read)

    stored = _persisted_raster(scratch, spec)

    assert isinstance(stored, str), f"the raster handed on was not stored: {stored}"
    assert os.path.realpath(stored) != os.path.realpath(kept), "the row names the file it was staged from"
    status = os.lstat(stored)
    assert (status.st_dev, status.st_ino) == (os.lstat(kept).st_dev, os.lstat(kept).st_ino)
    assert stat.S_IMODE(status.st_mode) == staging.STORED_FILE_MODE, oct(status.st_mode)
    assert taken == []


@pytest.mark.parametrize("read", ["stored", "saved"], ids=["a-stored-output", "a-saved-output"])
def test_a_raster_a_node_hands_on_that_the_store_does_not_keep_yet_is_stored_as_a_copy(
    workspace, scratch, monkeypatch, read,
):
    """With an execution account, where the host's hard link protection is
    on (``exec_folders.protected_hardlinks`` 1), a raster a node hands on as
    it got it, staged as a second name of a stored file that is not yet one
    the store keeps (here at 0600), is stored as a copy of its own: a row
    names a new file, the sandbox's own at STORED_FILE_MODE, with the same
    bytes, and the file it was staged from stays as it was."""
    import stat

    from utk_curio.sandbox.isolation import exec_folders

    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown", lambda *args: taken.append(args))
    monkeypatch.setattr(exec_folders, "protected_hardlinks", lambda: 1)
    kept, spec = _staged_raster(workspace, scratch, read, mode=0o600)
    before = os.lstat(kept)

    stored = _persisted_raster(scratch, spec)

    assert isinstance(stored, str), f"the raster handed on was not stored: {stored}"
    status = os.lstat(stored)
    assert (status.st_dev, status.st_ino) != (before.st_dev, before.st_ino), "the row names the file it was staged from"
    assert stat.S_IMODE(status.st_mode) == staging.STORED_FILE_MODE, oct(status.st_mode)
    with open(stored, "rb") as copy:
        assert copy.read() == kept.read_bytes(), "the stored copy differs from the raster handed on"
    after = os.lstat(kept)
    assert (after.st_ino, stat.S_IMODE(after.st_mode), after.st_uid) == (before.st_ino, 0o600, before.st_uid)
    assert taken == []


# ---------------------------------------------------------------------------
# A raster a node returns from anywhere but its run's folder
# ---------------------------------------------------------------------------

#: The Data Catalog raster the tests below stage, by its id.
_DEM = "data.test.dem"


def _body(code):
    """*code*, written as an ordinary snippet, as a node's code: the body
    the child puts under its ``def userCode(...)`` header."""
    import textwrap

    return textwrap.indent(textwrap.dedent(code).strip("\n"), "    ") + "\n"


def _catalog_raster(workspace, *, nodata_beside=False, copies_in=None):
    """The Data Catalog raster :data:`_DEM`, ``dem.tif`` in its dataset's
    folder: a GeoTIFF of one band, 3 cells by 2, LZW-compressed, one cell
    nodata, in Milan's UTM zone. Its nodata is in the file, or with
    *nodata_beside* only in the ``dem.tif.aux.xml`` beside it, which then
    names the file *copies_in*, when given, for its smaller copies. Its
    path."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    folder = workspace / "datasets" / f"{_DEM}@1" / "data"
    folder.mkdir(parents=True)
    path = folder / "dem.tif"
    profile = {
        "driver": "GTiff", "width": 3, "height": 2, "count": 1, "dtype": "float32",
        "crs": "EPSG:32632", "transform": from_origin(514000, 5035000, 30, 30), "compress": "lzw",
    }
    if not nodata_beside:
        profile["nodata"] = -9999.0
    with rasterio.open(path, "w", **profile) as target:
        target.write(np.array([[[1.5, 2.5, -9999.0], [4.0, 5.0, 6.0]]], dtype="float32"))
    if nodata_beside:
        copies = "" if copies_in is None else (
            f'  <Metadata domain="OVERVIEWS">\n    <MDI key="OVERVIEW_FILE">{copies_in}</MDI>\n  </Metadata>\n')
        (folder / "dem.tif.aux.xml").write_text(
            f'<PAMDataset>\n{copies}  <PAMRasterBand band="1">\n    <NoDataValue>-9999</NoDataValue>\n'
            "  </PAMRasterBand>\n</PAMDataset>\n",
            encoding="utf-8",
        )
    return path


def _assert_stored_as(art_id, source, *, byte_for_byte=False):
    """The raster the store keeps as *art_id*, read as a later node reads it
    (``load_from_duckdb``), holds what the raster at *source* holds: its
    cells, coordinate system, transform and nodata, and with
    *byte_for_byte* its very bytes."""
    import numpy as np
    import rasterio

    stored = load_from_duckdb(art_id)
    try:
        with rasterio.open(source) as kept:
            assert (stored.crs, stored.transform, stored.nodata) == (kept.crs, kept.transform, kept.nodata)
            assert (stored.count, stored.dtypes, stored.shape) == (kept.count, kept.dtypes, kept.shape)
            np.testing.assert_array_equal(stored.read(), kept.read())
        if byte_for_byte:
            with open(stored.name, "rb") as handle:
                assert handle.read() == source.read_bytes(), "the stored file is not the raster's own bytes"
    finally:
        stored.close()


#: Node code that returns :data:`_DEM` from a file that is not directly in
#: its run's folder, in each way a node can, by its test id, and whether the
#: store then keeps the raster's own bytes: a GeoTIFF GDAL reads from its one
#: file on disk is copied as it is, any other is written whole by GDAL.
_RETURNED_RASTERS = {
    "curio_load_data": (f'return curio_load_data("{_DEM}")', True),
    "rasterio-open-of-curio_data_path": (f"""
        import rasterio

        return rasterio.open(curio_data_path("{_DEM}"))
    """, True),
    "closed-after-a-with-block": (f"""
        import rasterio

        with rasterio.open(curio_data_path("{_DEM}")) as dem:
            pass
        return dem
    """, True),
    "a-vrt-over-the-staged-raster": (f"""
        import os
        import rasterio
        import rasterio.shutil

        staged = curio_data_path("{_DEM}")
        view = os.path.join(os.path.dirname(staged), "dem.vrt")
        with rasterio.open(staged) as dem:
            rasterio.shutil.copy(dem, view, driver="VRT")
        return rasterio.open(view)
    """, False),
    "a-file-in-a-subfolder": (f"""
        import os
        import shutil
        import rasterio

        os.makedirs("rasters")
        shutil.copyfile(curio_data_path("{_DEM}"), os.path.join("rasters", "dem.tif"))
        return rasterio.open(os.path.join("rasters", "dem.tif"))
    """, True),
    "in-memory": (f"""
        from rasterio.io import MemoryFile

        with open(curio_data_path("{_DEM}"), "rb") as handle:
            memory = MemoryFile(handle.read())
        return memory.open()
    """, False),
}


@pytest.mark.parametrize("returned", list(_RETURNED_RASTERS))
def test_a_raster_a_node_returns_from_outside_its_runs_folder_is_stored_whole(
    workspace, scratch, monkeypatch, returned,
):
    """A raster a node returns whose file is not directly in its run's
    folder, a Data Catalog file staged in a folder of its own among them, is
    stored as one the node wrote there is: a later node reads the same
    cells, coordinate system, transform and nodata."""
    code, byte_for_byte = _RETURNED_RASTERS[returned]
    source = _catalog_raster(workspace)
    # The folder node code runs in, as its account's work folder is, where a
    # relative path lands.
    (workspace / "work").mkdir()
    monkeypatch.chdir(workspace / "work")

    art_id = _run_and_persist(_body(code), scratch, dataset_paths={_DEM: str(source)})

    _assert_stored_as(art_id, source, byte_for_byte=byte_for_byte)


@pytest.mark.parametrize("copies_in", [None, "smaller.tif"], ids=["nodata-alone", "and-its-smaller-copies"])
def test_a_raster_whose_nodata_sits_in_its_aux_xml_is_stored_with_it(workspace, scratch, copies_in):
    """A Data Catalog GeoTIFF whose nodata only the ``.aux.xml`` beside it
    holds, staged with it, is stored as one file that holds that nodata
    itself, with its cells, coordinate system, transform and compression,
    whether or not the ``.aux.xml`` names a file for its smaller copies."""
    import rasterio

    source = _catalog_raster(workspace, nodata_beside=True, copies_in=copies_in)

    art_id = _run_and_persist(_body(f'return curio_load_data("{_DEM}")'), scratch, dataset_paths={_DEM: str(source)})

    _assert_stored_as(art_id, source)
    [stored] = _stored_files(workspace)
    assert stored.name == f"{art_id}.tif"
    with rasterio.open(stored) as kept:
        assert (kept.nodata, kept.tags(ns="IMAGE_STRUCTURE").get("COMPRESSION")) == (-9999.0, "LZW")


def test_a_catalog_raster_a_node_returns_leaves_its_staged_file_as_it_was(workspace, scratch, monkeypatch):
    """With an execution account, a Data Catalog raster a node returns is
    stored as a file of the run's own, which the store takes over as it
    takes any file a node writes, holding the dataset's bytes; the file the
    run staged stays where it was, as it was, and so does the dataset's."""
    import stat

    source = _catalog_raster(workspace)
    before = os.lstat(source)
    manifest = _node_run(_body(f'return curio_load_data("{_DEM}")'), scratch, dataset_paths={_DEM: str(source)})
    assert manifest["ok"], manifest["stderr"]
    staged = scratch / "ds_0" / "dem.tif"
    linked = os.lstat(staged)
    taken = []
    monkeypatch.setattr(staging.os, "geteuid", lambda: 0)
    monkeypatch.setattr(staging.os, "fchown",
                        lambda fd, uid, gid: taken.append((os.fstat(fd).st_ino, uid, gid)))

    stored = _persisted_raster(scratch, manifest["output"])

    assert isinstance(stored, str), f"the raster was not stored: {stored}"
    status = os.lstat(stored)
    assert status.st_ino not in (before.st_ino, linked.st_ino), "the store took the dataset's own file"
    assert taken == [(status.st_ino, 0, os.getegid())]
    assert stat.S_IMODE(status.st_mode) == staging.STORED_FILE_MODE, oct(status.st_mode)
    with open(stored, "rb") as handle:
        assert handle.read() == source.read_bytes()
    after = os.lstat(staged)
    assert (after.st_ino, after.st_size, stat.S_IMODE(after.st_mode)) == (
        linked.st_ino, linked.st_size, stat.S_IMODE(linked.st_mode),
    )
    assert staged.read_bytes() == source.read_bytes()
    now = os.lstat(source)
    assert (now.st_ino, now.st_size, stat.S_IMODE(now.st_mode)) == (
        before.st_ino, before.st_size, stat.S_IMODE(before.st_mode),
    )


def test_a_catalog_raster_a_node_returns_and_its_own_out_tif_are_kept_apart(workspace, scratch):
    """A node that wrote ``out.tif`` in its run's folder itself and returns
    a Data Catalog raster: the raster is stored whole, and the node's own
    file is left as the node wrote it."""
    import rasterio

    source = _catalog_raster(workspace)

    art_id = _run_and_persist(_body(f"""
        import rasterio
        from rasterio.transform import from_origin

        with rasterio.open(
            curio_output_file("out.tif"), "w", driver="GTiff", width=1, height=1, count=1, dtype="uint8",
            crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30),
        ) as mine:
            mine.write(np.full((1, 1, 1), 7, dtype="uint8"))
        return curio_load_data("{_DEM}")
    """), scratch, dataset_paths={_DEM: str(source)})

    _assert_stored_as(art_id, source, byte_for_byte=True)
    with rasterio.open(scratch / "out.tif") as mine:
        assert (mine.width, mine.height, mine.read().tolist()) == (1, 1, [[[7]]])


def test_a_raster_whose_file_is_directly_in_its_runs_folder_is_named_as_it_is(workspace, scratch):
    """A raster a node returns whose file is directly in its run's folder,
    as the raster it got as its input is, staged there as ``in_0.tif``, is
    named as it is: the output names that file, left as it was, and no copy
    of it is written."""
    dem = _raster(workspace, "dem.tif", 4)
    spec = staging.stage_input(_stored_with_rasters(dem, "mine", dem), scratch, session_id="mine", slot="in_0")
    staged = scratch / "in_0.tif"
    before = (os.lstat(staged).st_ino, staged.read_bytes())

    manifest = _node_run("    return input_0\n", scratch, input_spec=spec)

    assert (manifest["ok"], manifest["output"]) == (True, {"kind": "raster", "file": "in_0.tif"}), manifest["stderr"]
    assert sorted(path.name for path in scratch.glob("out*")) == [], "the raster was copied"
    assert (os.lstat(staged).st_ino, staged.read_bytes()) == before


def test_a_map_editors_run_keeps_the_raster_beside_the_layer_it_edits(workspace, scratch):
    """A dict of a table and a raster a node returned, staged for a Map Editor
    and edited there: the store keeps the table as the edit leaves it, and a
    raster that reads as before once the run's folder and the file the node
    above made are gone."""
    dem = _raster(workspace, "dem.tif", 4)
    roads = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs="EPSG:3395")
    above = _stored_with_rasters({"roads": roads, "dem": dem}, "mine", dem)

    art_id = _run_and_persist(_body("""
        from utk_curio.sandbox.util.feature_edits import edit_features

        return edit_features(input_0, [{"op": "remove", "layer": "roads", "ids": [1]}], key="id")
    """), scratch, input_spec=staging.stage_input(above, scratch, session_id="mine", slot="in_0"))
    shutil.rmtree(scratch)
    (workspace / "dem.tif").unlink()

    kept = load_from_duckdb(art_id)
    try:
        assert list(kept) == ["roads", "dem"] and kept["roads"]["id"].tolist() == [2]
        assert kept["dem"].read().tolist() == [[[4.0] * 4] * 2]
    finally:
        kept["dem"].close()


@pytest.mark.parametrize("exec_uid", [None, 1000], ids=["no-account", "an-execution-account"])
def test_a_raster_a_node_returns_twice_is_stored_twice(workspace, scratch, monkeypatch, exec_uid):
    """As a Map Editor returns an Autark node's raster that two of its circles
    bring: each is an output of its own, with a file of its own that reads
    once the run's folder is gone, the sandbox's own with an execution
    account."""
    import stat

    from utk_curio.sandbox.isolation import supervisor

    manifest = _node_run(_body("""
        import rasterio
        from rasterio.transform import from_origin

        path = curio_output_file("out.tif")
        with rasterio.open(path, "w", driver="GTiff", width=2, height=1, count=1, dtype="uint8",
                           crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as made:
            made.write(np.full((1, 1, 2), 7, dtype="uint8"))
        dem = rasterio.open(path)
        return {"before": dem, "after": dem}
    """), scratch)
    assert manifest["ok"], manifest["stderr"]
    child.write_result(manifest, scratch)
    taken = []
    with monkeypatch.context() as as_root:
        as_root.setattr(staging.os, "geteuid", lambda: 0)
        as_root.setattr(staging.os, "fchown", lambda fd, uid, gid: taken.append((uid, gid)))
        art_id = staging.persist_output(supervisor.read_child_manifest(scratch)["output"], exec_uid=exec_uid)
    shutil.rmtree(scratch)

    kept = load_from_duckdb(art_id)
    try:
        assert {name: dem.read().tolist() for name, dem in kept.items()} == {"before": [[[7, 7]]], "after": [[[7, 7]]]}
        assert sorted(os.path.realpath(dem.name) for dem in kept.values()) == [
            os.path.realpath(path) for path in _stored_files(workspace)]
    finally:
        for dem in kept.values():
            dem.close()
    if exec_uid:
        assert taken == [(0, os.getegid())]
        assert {stat.S_IMODE(path.stat().st_mode) for path in _stored_files(workspace)} == {staging.STORED_FILE_MODE}


def _raster_copies_cut_short(monkeypatch, number):
    """Each file the child opens to write while it runs a node, opened
    through ``open`` as ``child`` names it, writes half of the first bytes
    it is handed, then fails for the error *number*, as a write out of room
    does. Returns the list of the files it cut short."""
    import builtins

    real = builtins.open
    cut = []

    class CutShort:
        def __init__(self, handle):
            self._handle = handle

        def write(self, data):
            if not data:
                return 0
            self._handle.write(data[: max(1, len(data) // 2)])
            self._handle.flush()
            raise OSError(number, os.strerror(number))

        def __enter__(self):
            return self

        def __exit__(self, *_raised):
            self._handle.close()
            return False

    def opened(file, mode="r", *args, **kwargs):
        handle = real(file, mode, *args, **kwargs)
        if "w" in mode:
            cut.append(file)
            return CutShort(handle)
        return handle

    monkeypatch.setattr(child, "open", opened, raising=False)
    return cut


@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
def test_a_catalog_raster_whose_copy_runs_out_of_room_fails_the_node_in_words(workspace, scratch, monkeypatch, error):
    """A Data Catalog raster a node returns, whose copy into its run's folder
    stops partway, its write out of room, past a quota, for an input or
    output error or past the largest file the process may write, fails the
    node in the words a table's or a JSON output's write fails it in
    (``codec.TableNotWritten``), not with a traceback, and leaves no part of
    the copy behind."""
    import errno

    number = getattr(errno, error)
    source = _catalog_raster(workspace)
    cut = _raster_copies_cut_short(monkeypatch, number)

    manifest = _node_run(_body(f'return curio_load_data("{_DEM}")'), scratch, dataset_paths={_DEM: str(source)})

    assert (manifest["ok"], manifest["stderr"], manifest["output"]) == (
        False, f"This node's output could not be written now: {os.strerror(number)}", None,
    )
    assert len(cut) == 1, cut
    assert sorted(path.name for path in scratch.iterdir()) == ["ds_0"], "the copy left a file behind"
    assert (scratch / "ds_0" / "dem.tif").read_bytes() == source.read_bytes()


#: A process of its own that returns a raster held in memory, which GDAL
#: writes into the run's folder it is handed, under a file size limit it sets
#: after its imports and the raster: what ``serialize_output`` raised, its
#: number and words, and the files left in that folder, as JSON.
_GDAL_WRITE_PAST_THE_LIMIT = """
import json
import os
import resource
import sys

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from utk_curio.sandbox.isolation import child
from utk_curio.sandbox.util import codec

memory = MemoryFile()
with memory.open(driver="GTiff", width=512, height=512, count=1, dtype="float32",
                 crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:
    target.write(np.random.default_rng(0).random((1, 512, 512), dtype="float32"))
raster = memory.open()
resource.setrlimit(resource.RLIMIT_FSIZE, (100_000, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
try:
    child.serialize_output(raster, sys.argv[1], numbers=codec.NOT_KEPT_NOW)
except codec.TableNotWritten as unwritten:
    outcome = {"raised": "TableNotWritten", "errno": unwritten.errno, "words": str(unwritten)}
except Exception as error:
    outcome = {"raised": type(error).__name__, "words": str(error)}
else:
    outcome = {"raised": None}
outcome["left"] = sorted(os.listdir(sys.argv[1]))
print(json.dumps(outcome))
"""


def test_a_raster_gdal_writes_past_the_largest_file_fails_the_node_in_words(tmp_path):
    """A raster held in memory, which GDAL writes whole into the run's
    folder, whose write stops past the largest file the process may write
    (``EFBIG``, which stops a write as a full disk does), fails the node in
    ``codec.TableNotWritten``'s words, though GDAL's own error names no
    number, and leaves no part of the file behind. Run in a process of its
    own, which lowers its own file size limit."""
    import errno
    import subprocess
    import sys
    from pathlib import Path

    run_folder = tmp_path / "run"
    run_folder.mkdir()
    repo = Path(__file__).resolve().parents[3]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(repo), os.environ.get("PYTHONPATH", "")) if part
    )

    finished = subprocess.run(
        [sys.executable, "-c", _GDAL_WRITE_PAST_THE_LIMIT, str(run_folder)],
        capture_output=True, text=True, env=environment, timeout=300,
    )

    assert finished.returncode == 0, finished.stderr[-4000:]
    outcome = json.loads(finished.stdout.strip().splitlines()[-1])
    assert outcome == {
        "raised": "TableNotWritten", "errno": errno.EFBIG,
        "words": f"This node's output could not be written now: {os.strerror(errno.EFBIG)}", "left": [],
    }, finished.stderr[-4000:]


#: A process of its own that returns a raster GDAL writes whole into the
#: run's folder it is handed (its first argument): a Data Catalog GeoTIFF
#: whose nodata the ``.aux.xml`` beside it holds, LZW-compressed, or a
#: raster held in memory, its second argument says which. It writes the
#: raster once with no limit, in a folder of its own in the work folder (its
#: third argument), to measure the whole file, then into the run's folder
#: under a file size limit that stops the write at a fraction of the whole
#: file (its fourth argument) less a count of bytes (its fifth): what
#: ``serialize_output`` returned or raised, its number and words, the files
#: left in the run's folder, and the two sizes, as JSON.
_GDAL_WRITE_CUT_AS_IT_CLOSES = """
import json
import os
import resource
import sys

import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from utk_curio.sandbox.isolation import child
from utk_curio.sandbox.util import codec

run_folder, shape, work = sys.argv[1], sys.argv[2], sys.argv[3]
fraction, short = float(sys.argv[4]), int(sys.argv[5])
placed = {"crs": "EPSG:32632", "transform": from_origin(514000, 5035000, 30, 30)}
if shape == "catalog":
    path = os.path.join(work, "classes.tif")
    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="uint8",
                       compress="lzw", **placed) as target:
        target.write(np.random.default_rng(4).integers(1, 3, (1, 512, 512), dtype="uint8"))
    with open(path + ".aux.xml", "w", encoding="utf-8") as handle:
        handle.write('<PAMDataset><PAMRasterBand band="1"><NoDataValue>0</NoDataValue></PAMRasterBand></PAMDataset>')
    raster = rasterio.open(path)
else:
    memory = MemoryFile()
    with memory.open(driver="GTiff", width=512, height=512, count=1, dtype="float32", **placed) as target:
        target.write(np.random.default_rng(0).random((1, 512, 512), dtype="float32"))
    raster = memory.open()
measured = os.path.join(work, "measured")
os.mkdir(measured)
whole = os.path.getsize(os.path.join(measured, child.serialize_output(raster, measured)["file"]))
outcome = {"whole": whole, "cut": int(whole * fraction) - short}
resource.setrlimit(resource.RLIMIT_FSIZE, (outcome["cut"], resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
try:
    outcome["output"] = child.serialize_output(raster, run_folder, numbers=codec.NOT_KEPT_NOW)
except codec.TableNotWritten as unwritten:
    outcome.update(raised="TableNotWritten", errno=unwritten.errno, words=str(unwritten))
except Exception as error:
    outcome.update(raised=type(error).__name__, words=str(error))
outcome["left"] = sorted(os.listdir(run_folder))
print(json.dumps(outcome))
"""


@pytest.mark.parametrize("shape,fraction,short", [
    pytest.param("catalog", 0.05, 0, id="catalog-a-twentieth-in"),
    pytest.param("catalog", 0.5, 0, id="catalog-halfway"),
    pytest.param("catalog", 0.9, 0, id="catalog-nine-tenths-in"),
    pytest.param("catalog", 1, 1, id="catalog-a-byte-short"),
    pytest.param("in-memory", 1, 64, id="in-memory-64-bytes-short"),
    pytest.param("in-memory", 1, 4096, id="in-memory-4096-bytes-short"),
    pytest.param("in-memory", 1, 32768, id="in-memory-32768-bytes-short"),
])
def test_a_raster_gdal_writes_cut_short_as_it_closes_the_file_fails_the_node_in_words(
    tmp_path, shape, fraction, short,
):
    """A raster GDAL writes whole into the run's folder, whose write stops
    past the largest file the process may write (``EFBIG``, which stops a
    write as a full disk does) in what GDAL writes as it closes the file,
    where GDAL raises nothing: a Data Catalog GeoTIFF whose nodata sits in
    its ``.aux.xml``, at cuts across its file, and a raster held in memory,
    cut just short of its whole size. Each fails the node in
    ``codec.TableNotWritten``'s words and leaves no part of the file behind.
    Run in a process of its own, which lowers its own file size limit."""
    import errno
    import subprocess
    import sys
    from pathlib import Path

    run_folder = tmp_path / "run"
    run_folder.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    repo = Path(__file__).resolve().parents[3]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(repo), os.environ.get("PYTHONPATH", "")) if part
    )

    finished = subprocess.run(
        [sys.executable, "-c", _GDAL_WRITE_CUT_AS_IT_CLOSES, str(run_folder), shape, str(work), str(fraction),
         str(short)],
        capture_output=True, text=True, env=environment, timeout=300,
    )

    assert finished.returncode == 0, finished.stderr[-4000:]
    outcome = json.loads(finished.stdout.strip().splitlines()[-1])
    sizes = {key: outcome.pop(key) for key in ("whole", "cut")}
    assert 0 < sizes["cut"] < sizes["whole"], sizes
    assert outcome == {
        "raised": "TableNotWritten", "errno": errno.EFBIG,
        "words": f"This node's output could not be written now: {os.strerror(errno.EFBIG)}", "left": [],
    }, (sizes, finished.stderr[-4000:])


# ---------------------------------------------------------------------------
# A GeoTIFF cut short as GDAL closes it, wherever a node's run writes one
# ---------------------------------------------------------------------------

#: What a node's run says when a GeoTIFF it returns, or one written for it,
#: was left cut short with no error that says why.
_NOT_WHOLE = "This node's output could not be written whole: GDAL's write of the raster stopped before its end"


def _not_written_now(number):
    """What a node's run says when the write of its output stopped for the
    error *number* (``codec.TableNotWritten``)."""
    return f"This node's output could not be written now: {os.strerror(number)}"


#: A process of its own that runs node code as the child runs it
#: (``child.run_node``): the request the JSON file its first argument names,
#: under a file size limit its second argument sets as the run starts (0 for
#: none), put back once the run ends, the node's namespace built first. It
#: prints the manifest's ok, stdout, stderr and output as JSON.
_RUN_THE_NODE = """
import json
import resource
import sys

from utk_curio.sandbox.isolation import child, zygote

with open(sys.argv[1], encoding="utf-8") as handle:
    request = json.load(handle)
zygote.build_namespace_template()
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
if int(sys.argv[2]):
    resource.setrlimit(resource.RLIMIT_FSIZE, (int(sys.argv[2]), limit[1]))
try:
    manifest = child.run_node(request, zygote.build_namespace_template)
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
print(json.dumps({key: manifest[key] for key in ("ok", "stdout", "stderr", "output")}))
"""


def _run_in_a_process_of_its_own(tmp_path, scratch, code, *, input_spec=None, dataset_paths=None,
                                 data_type="", package_modules=None, limit=0):
    """Run node *code* as the child runs it, in a process of its own
    (:data:`_RUN_THE_NODE`), under the file size *limit* when given, its
    inputs, Data Catalog files and package modules staged into *scratch* as
    the parent stages them, from a work folder of its own, where a relative
    path lands: the manifest's ok, stdout, stderr and output."""
    import subprocess
    import sys

    request = {
        "code": code, "node_type": "curio.builtin/python-computation", "data_type": data_type,
        "scratch_dir": str(scratch), "input": input_spec or {"kind": "none"},
        "dataset_paths": staging.stage_dataset_paths(dataset_paths or {}, scratch),
        "session_imports": [], "limits": {},
    }
    if package_modules:
        request["package_modules"] = staging.stage_package_modules(package_modules, str(scratch))
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    repo = Path(__file__).resolve().parents[3]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(repo), os.environ.get("PYTHONPATH", "")) if part
    )

    finished = subprocess.run(
        [sys.executable, "-c", _RUN_THE_NODE, str(tmp_path / "request.json"), str(limit)],
        capture_output=True, text=True, env=environment, cwd=work, timeout=300,
    )

    assert finished.returncode == 0, finished.stderr[-4000:]
    return json.loads(finished.stdout.strip().splitlines()[-1])


#: Node code's own count, once it wrote a GeoTIFF at *path*, of the file's
#: blocks that end past its end, as GDAL's items say: a cut the check of a
#: raster a node returns tells from a sparse file leaves one at least.
_BLOCKS_PAST_THE_END = """
def blocks_past_the_end(path):
    import os

    import rasterio

    size = os.path.getsize(path)
    past = 0
    with rasterio.open(path) as written:
        for (row, column), _window in written.block_windows(1):
            offset = written.get_tag_item(f"BLOCK_OFFSET_{column}_{row}", "TIFF", bidx=1)
            length = written.get_tag_item(f"BLOCK_SIZE_{column}_{row}", "TIFF", bidx=1)
            if offset and length and int(offset) + int(length) > size:
                past += 1
    return past
"""


def _blocks_left_past_the_end(outcome):
    """The count of blocks past the end of its file the node's code printed
    (``CUT <count>``) for the GeoTIFF it wrote cut short."""
    printed = [line for line in outcome["stdout"] if line.startswith("CUT ")]
    assert printed, ("the node printed no count of its blocks past the end", outcome)
    return int(printed[-1].split()[1])


#: Node code that writes a GeoTIFF of its own in its run's folder, 512 by
#: 512 float32 cells with no compression, and returns it open: first whole,
#: in a folder of the work folder, to measure it, then under a file size
#: limit 16 KiB short of that size, which stops what GDAL writes as it
#: closes the file, the limit put back after.
_A_GEOTIFF_OF_ITS_OWN_CUT_SHORT = """
import os
import resource

import numpy as np
import rasterio
from rasterio.transform import from_origin


def write(path):
    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="float32",
                       crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:
        target.write(np.random.default_rng(0).random((1, 512, 512), dtype="float32"))


os.makedirs("measured")
write(os.path.join("measured", "out.tif"))
whole = os.path.getsize(os.path.join("measured", "out.tif"))
path = curio_output_file("out.tif")
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (whole - 16384, limit[1]))
try:
    write(path)
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
print("CUT", blocks_past_the_end(path))
return rasterio.open(path)
"""


def test_a_geotiff_a_node_writes_and_returns_cut_short_as_gdal_closes_it_fails_the_node_in_words(
    workspace, scratch, tmp_path,
):
    """A GeoTIFF a node writes in its run's folder itself and returns, whose
    write stops past the largest file the process may write in what GDAL
    writes as it closes the file, where GDAL raises nothing, leaving a block
    past the file's end: the node fails in words, with no traceback, and its
    run has no output to store. Run in a process of its own, whose node
    code lowers its own file size limit."""
    outcome = _run_in_a_process_of_its_own(
        tmp_path, scratch, _body(_BLOCKS_PAST_THE_END + _A_GEOTIFF_OF_ITS_OWN_CUT_SHORT),
    )

    assert _blocks_left_past_the_end(outcome) > 0, (
        "GDAL left no block past the end of this cut, which then reads as a sparse GeoTIFF", outcome,
    )
    assert (outcome["ok"], outcome["stderr"], outcome["output"]) == (False, _NOT_WHOLE, None), outcome


#: The modules a run of the Rasterization package's nodes is handed, its
#: ``scout_rasters``, which Raster Calculator's code imports.
_RASTERIZATION_MODULES = {
    "root": str(Path(__file__).resolve().parents[3] / "packages" / "curio.rasterization@1" / "sources"),
    "names": ["scout_rasters"],
}

#: Raster Calculator's call on the raster its node got, ``input_0`` added to
#: itself, made first whole into a folder of the work folder to measure it,
#: then into the run's folder under a file size limit 8 KiB short of that
#: size, the limit put back after.
_RASTER_CALCULATOR_CUT_SHORT = """
import os
import resource

from scout_rasters.raster_algebra import raster_calculate

os.makedirs("measured")
measured = raster_calculate("add", [input_0, input_0], output_file=lambda name: os.path.join("measured", name))
whole = os.path.getsize(measured.name)
measured.close()
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (whole - 8192, limit[1]))
try:
    added = raster_calculate("add", [input_0, input_0], output_file=curio_output_file)
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
print("CUT", blocks_past_the_end(added.name))
return added
"""


def _a_raster_of_512_cells(path):
    """A GeoTIFF of one band, 512 by 512 float32 cells of random values, no
    band description and no nodata, in Milan's UTM zone, at *path*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="float32",
                       crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:
        target.write(np.random.default_rng(1).random((1, 512, 512), dtype="float32"))
    return path


def test_raster_calculators_geotiff_cut_short_as_gdal_closes_it_fails_the_node_in_words(
    workspace, scratch, tmp_path,
):
    """Raster Calculator's GeoTIFF of the raster its node got, staged in the
    run's folder, added to itself, whose write stops past the largest file
    the process may write in what GDAL writes as it closes the file, where
    GDAL raises nothing, leaving a block past the file's end: the node fails
    in words, with no traceback, and its run has no output to store. Run in
    a process of its own, whose node code lowers its own file size limit."""
    _a_raster_of_512_cells(scratch / "in_0.tif")

    outcome = _run_in_a_process_of_its_own(
        tmp_path, scratch, _body(_BLOCKS_PAST_THE_END + _RASTER_CALCULATOR_CUT_SHORT),
        input_spec={"kind": "raster", "file": "in_0.tif"}, package_modules=_RASTERIZATION_MODULES,
    )

    assert _blocks_left_past_the_end(outcome) > 0, (
        "GDAL left no block past the end of this cut, which then reads as a sparse GeoTIFF", outcome,
    )
    assert (outcome["ok"], outcome["stderr"], outcome["output"]) == (False, _NOT_WHOLE, None), outcome


#: A ``bounds=`` read of :data:`_DEM` (:func:`_a_catalog_raster_of_512_cells`),
#: the window of its cells 16 to 495 each way: read first whole to measure
#: the file it writes, which is then removed, then read again under a file
#: size limit 8 KiB short of that size, the limit put back after.
_A_WINDOW_CUT_SHORT = f"""
import os
import resource

bounds = (514480, 5020120, 528880, 5034520)
measured = curio_load_data("{_DEM}", bounds=bounds)
whole = os.path.getsize(measured.name)
measured.close()
os.remove(measured.name)
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (whole - 8192, limit[1]))
try:
    window = curio_load_data("{_DEM}", bounds=bounds)
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
return window
"""


def _a_catalog_raster_of_512_cells(workspace):
    """The Data Catalog raster :data:`_DEM`, ``dem.tif`` in its dataset's
    folder: a GeoTIFF of one band, 512 by 512 float32 cells of random
    values, LZW-compressed, nodata -9999, in Milan's UTM zone. Its path."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    folder = workspace / "datasets" / f"{_DEM}@1" / "data"
    folder.mkdir(parents=True)
    path = folder / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="float32",
                       crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30), nodata=-9999.0,
                       compress="lzw") as target:
        target.write(np.random.default_rng(5).random((1, 512, 512), dtype="float32"))
    return path


def test_a_bounds_read_cut_short_as_gdal_closes_it_fails_the_node_in_words_and_leaves_no_window(
    workspace, scratch, tmp_path,
):
    """``curio_load_data(<id>, bounds=...)``, whose window's write stops past
    the largest file the process may write in what GDAL writes as it closes
    the file, where GDAL raises nothing: the node fails in the words a
    table's write fails it in (``codec.TableNotWritten``), with no traceback,
    and no ``window-*.tif`` is left in the run's folder for a later read to
    take. Run in a process of its own, whose node code lowers its own file
    size limit."""
    import errno

    source = _a_catalog_raster_of_512_cells(workspace)

    outcome = _run_in_a_process_of_its_own(
        tmp_path, scratch, _body(_A_WINDOW_CUT_SHORT), dataset_paths={_DEM: str(source)},
    )

    assert (outcome["ok"], outcome["stderr"], outcome["output"]) == (
        False, _not_written_now(errno.EFBIG), None,
    ), outcome
    assert sorted(path.name for path in scratch.iterdir() if path.name.startswith("window-")) == []


def _a_raster_envelope(width=256, height=256):
    """An Autark raster envelope of one band, *width* by *height* float32
    cells of random values, made from the first case both sides run
    (``rasterWire.cases.json``), and its cells as rasterio reads them, rows
    from north to south."""
    import base64
    import copy

    import numpy as np

    from .test_rasters import cases

    envelope = copy.deepcopy(cases()[0]["envelope"])
    envelope["data"]["grid"].update(width=width, height=height)
    properties = envelope["data"]["features"][0]["properties"]
    [band] = properties["bands"]
    cells = np.random.default_rng(7).random((height, width), dtype="float32")
    properties.update(rasterResX=width, rasterResY=height)
    properties[band["id"]] = {"float32le": base64.b64encode(cells.astype("<f4").tobytes()).decode("ascii")}
    return envelope, cells[::-1]


#: A node's first lines when its run's file size limit was lowered before
#: the run started, for a raster written for it before its code runs: the
#: limit put back, as high as it may go.
_LIMIT_PUT_BACK = """
import resource

resource.setrlimit(resource.RLIMIT_FSIZE, (resource.getrlimit(resource.RLIMIT_FSIZE)[1],) * 2)
"""


def test_an_autark_raster_cut_short_as_gdal_closes_it_fails_the_node_in_words_and_takes_no_name(
    workspace, scratch, tmp_path,
):
    """An Autark raster handed to a Python node, whose GeoTIFF's write
    stops past the largest file the process may write in what GDAL writes
    as it closes the file, where GDAL raises nothing: the node fails in the
    words a table's write fails it in (``codec.TableNotWritten``), with no
    traceback, and no ``autark-raster-*.tif`` takes the name a later run
    would read again. Run in a process of its own, which lowers its file
    size limit before the run, as the raster is written before the node's
    code runs; the node's code puts it back."""
    import errno

    from utk_curio.sandbox.util import rasters

    envelope, _cells = _a_raster_envelope()
    measured = rasters.raster_from_envelope(envelope, tmp_path / "measured")
    whole = os.path.getsize(measured.name)
    measured.close()
    (scratch / "in_0.json").write_text(json.dumps(envelope), encoding="utf-8")

    outcome = _run_in_a_process_of_its_own(
        tmp_path, scratch, _body(_LIMIT_PUT_BACK + "return input_0\n"),
        input_spec={"kind": "json", "file": "in_0.json"}, data_type="dict", limit=whole - 8192,
    )

    assert (outcome["ok"], outcome["stderr"], outcome["output"]) == (
        False, _not_written_now(errno.EFBIG), None,
    ), outcome
    assert sorted(path.name for path in scratch.iterdir() if "autark-raster-" in path.name) == []


#: Node code that exports a raster held in memory (``curio_export``), 512 by
#: 512 float32 cells, as a GeoTIFF GDAL writes: first whole, to measure the
#: file, which is then removed, then under a file size limit 8 KiB short of
#: that size, the limit put back after.
_AN_EXPORT_CUT_SHORT = """
import os
import resource

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin


def cells():
    memory = MemoryFile()
    with memory.open(driver="GTiff", width=512, height=512, count=1, dtype="float32",
                     crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:
        target.write(np.random.default_rng(0).random((1, 512, 512), dtype="float32"))
    return memory.open()


measured = curio_output_file(curio_export(cells(), "measured"))
whole = os.path.getsize(measured)
os.remove(measured)
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (whole - 8192, limit[1]))
try:
    return curio_export(cells(), "cells")
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
"""


def test_an_export_of_a_raster_held_in_memory_cut_short_fails_the_node_in_words_and_leaves_no_file(
    workspace, scratch, tmp_path,
):
    """``curio_export`` of a raster held in memory, whose GeoTIFF's write
    stops past the largest file the process may write in what GDAL writes
    as it closes the file, where GDAL raises nothing: the node fails in the
    words a table's write fails it in (``codec.TableNotWritten``), with no
    traceback, and leaves no file. Run in a process of its own, whose node
    code lowers its own file size limit."""
    import errno

    outcome = _run_in_a_process_of_its_own(tmp_path, scratch, _body(_AN_EXPORT_CUT_SHORT))

    assert (outcome["ok"], outcome["stderr"], outcome["output"]) == (
        False, _not_written_now(errno.EFBIG), None,
    ), outcome
    assert sorted(path.name for path in scratch.iterdir() if path.suffix == ".tif") == []


def _a_tiled_geotiff(path, *, sparse):
    """A tiled GeoTIFF at *path*, 512 by 512 float32 cells in blocks of 256,
    nodata 0, its top left block 7 and every other cell 0: with *sparse*,
    written with ``SPARSE_OK=TRUE`` and its top left block alone, so GDAL
    leaves the other three unwritten, else every block written."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.windows import Window

    cells = np.zeros((1, 512, 512), dtype="float32")
    cells[:, :256, :256] = 7
    options = {"SPARSE_OK": "TRUE"} if sparse else {}
    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="float32", nodata=0,
                       tiled=True, blockxsize=256, blockysize=256, crs="EPSG:32632",
                       transform=from_origin(514000, 5035000, 30, 30), **options) as target:
        if sparse:
            target.write(cells[:, :256, :256], window=Window(0, 0, 256, 256))
        else:
            target.write(cells)


def _blocks_never_written(path):
    """How many blocks of the GeoTIFF at *path* GDAL says it never wrote:
    those with no offset in its ``TIFF`` items."""
    import rasterio

    with rasterio.open(path) as written:
        return sum(
            1 for (row, column), _window in written.block_windows(1)
            if not written.get_tag_item(f"BLOCK_OFFSET_{column}_{row}", "TIFF", bidx=1)
        )


def test_a_sparse_geotiff_a_node_writes_and_returns_is_stored_and_reads_as_written(workspace, scratch):
    """A tiled GeoTIFF a node writes in its run's folder with
    ``SPARSE_OK=TRUE``, three of its four blocks never written, and returns
    is stored as any GeoTIFF it writes there is: a later node reads every
    cell it wrote, and nodata where it wrote none."""
    import numpy as np

    art_id = _run_and_persist(_body("""
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
        from rasterio.windows import Window

        with rasterio.open(curio_output_file("sparse.tif"), "w", driver="GTiff", width=512, height=512, count=1,
                           dtype="float32", nodata=0, tiled=True, blockxsize=256, blockysize=256,
                           SPARSE_OK="TRUE", crs="EPSG:32632",
                           transform=from_origin(514000, 5035000, 30, 30)) as target:
            target.write(np.full((1, 256, 256), 7, dtype="float32"), window=Window(0, 0, 256, 256))
        return rasterio.open(curio_output_file("sparse.tif"))
    """), scratch)

    stored = load_from_duckdb(art_id)
    try:
        assert _blocks_never_written(stored.name) == 3
        expected = np.zeros((1, 512, 512), dtype="float32")
        expected[:, :256, :256] = 7
        np.testing.assert_array_equal(stored.read(), expected)
    finally:
        stored.close()


@pytest.mark.parametrize("sparse", [False, True], ids=["every-block-written", "sparse"])
def test_a_raster_a_node_hands_on_untouched_is_stored_with_no_copy_and_its_bytes_unchanged(
    workspace, scratch, sparse,
):
    """A tiled GeoTIFF a node got as its input, staged in its run's folder,
    and returns untouched, every block written or a sparse one
    (``SPARSE_OK=TRUE``, three of its four blocks never written), is named as
    it is, no copy of it written and its bytes as they were, and stored as
    it was: a later node reads the very bytes it was stored from."""
    import hashlib

    import rasterio

    from utk_curio.sandbox.isolation import supervisor

    source = workspace / "tiles.tif"
    _a_tiled_geotiff(source, sparse=sparse)
    assert _blocks_never_written(source) == (3 if sparse else 0)
    opened = rasterio.open(source)
    spec = staging.stage_input(_stored_with_rasters(opened, "mine", opened), scratch, session_id="mine", slot="in_0")
    staged = scratch / spec["file"]
    before = hashlib.sha256(staged.read_bytes()).hexdigest()

    manifest = _node_run("    return input_0\n", scratch, input_spec=spec)

    assert (manifest["ok"], manifest["output"]) == (True, {"kind": "raster", "file": staged.name}), manifest["stderr"]
    assert sorted(path.name for path in scratch.glob("out*")) == [], "the raster was copied"
    assert hashlib.sha256(staged.read_bytes()).hexdigest() == before
    child.write_result(manifest, scratch)
    art_id = staging.persist_output(supervisor.read_child_manifest(scratch)["output"], session_id="mine")
    _assert_stored_as(art_id, source, byte_for_byte=True)


def test_a_vrt_a_node_writes_in_its_runs_folder_is_named_as_it_is(workspace, scratch):
    """A VRT a node writes directly in its run's folder, over the raster it
    got, and returns is named as it is, as any raster there is, and left as
    the node wrote it."""
    dem = _raster(workspace, "dem.tif", 4)
    spec = staging.stage_input(_stored_with_rasters(dem, "mine", dem), scratch, session_id="mine", slot="in_0")

    manifest = _node_run(_body("""
        import rasterio
        import rasterio.shutil

        rasterio.shutil.copy(input_0, curio_output_file("view.vrt"), driver="VRT")
        return rasterio.open(curio_output_file("view.vrt"))
    """), scratch, input_spec=spec)

    assert (manifest["ok"], manifest["output"]) == (True, {"kind": "raster", "file": "view.vrt"}), manifest["stderr"]
    assert (scratch / "view.vrt").read_text(encoding="utf-8").lstrip().startswith("<VRTDataset")


def test_persist_moves_the_childs_file_and_copies_nothing(workspace, scratch):
    """The store's file is the very file the child wrote, which the Data
    Catalog then links as a saved output: no copy is made anywhere."""
    manifest_descriptor = {"kind": "dataframe", "file": "out.parquet", "meta": {}}
    pd.DataFrame({"a": [1]}).to_parquet(scratch / "out.parquet")
    manifest_descriptor["path"] = str(scratch / "out.parquet")
    written = os.stat(scratch / "out.parquet").st_ino

    staging.persist_output(manifest_descriptor)

    assert not (scratch / "out.parquet").exists()
    stored = _stored_files(workspace)
    assert [path.stat().st_ino for path in stored] == [written]
    assert [path.name for path in (workspace / "data").iterdir() if path.is_file()
            and not path.name.startswith("curio_data.duckdb")] == []


def test_staging_a_dataset_path_links_it_into_scratch(workspace, scratch):
    source = workspace / "some-dataset.parquet"
    pd.DataFrame({"a": [1]}).to_parquet(source)

    staged = staging.stage_dataset_paths({"my.dataset": str(source)}, scratch)
    assert "my.dataset" in staged
    assert (scratch / staged["my.dataset"]).exists()


def _read(path, fmt):
    """What `curio_load_data` hands a node for the file at *path* (#640)."""
    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    return read_dataset(str(path), fmt)


def test_a_parquet_is_staged_with_its_decode_sidecar(workspace, scratch):
    """#596: object columns are JSON-encoded on save, and the columns are named
    in ``<file>.decode.json`` beside the parquet. Staged alone, the parquet came
    back with those columns as JSON strings under isolation, and decoded in
    process (the shipped data.projectsidewalk.chicago-labels has one)."""
    folder = workspace / "datasets" / "imported.labels@1" / "data"
    folder.mkdir(parents=True)
    source = folder / "labels.parquet"
    pd.DataFrame({"tags": ['["curb", "ramp"]', "[]"], "n": [1, 2]}).to_parquet(source)
    (folder / "labels.parquet.decode.json").write_text(
        json.dumps({"encoded_object_columns": ["tags"]}), encoding="utf-8"
    )

    staged = staging.stage_dataset_paths({"imported.labels": str(source)}, scratch)
    frame = _read(scratch / staged["imported.labels"], "parquet")
    assert list(frame["tags"]) == [["curb", "ramp"], []]
    assert list(frame["tags"]) == list(_read(source, "parquet")["tags"])


def test_a_bundle_is_staged_with_the_parts_it_names(workspace, scratch):
    """A multi-output result saved as a dataset is ``data/bundle.json`` naming
    ``data/parts/*``, which the reader finds from the dataset's folder. Staged
    alone, the bundle's parts were all missing."""
    data = workspace / "datasets" / "computed.bundle@1" / "data"
    (data / "parts").mkdir(parents=True)
    pd.DataFrame({"a": [1, 2]}).to_parquet(data / "parts" / "00_frame.parquet")
    (data / "parts" / "01_value.json").write_text(json.dumps({"value": 7}), encoding="utf-8")
    (data / "bundle.json").write_text(json.dumps({"parts": [
        {"index": 0, "format": "parquet", "kind": "dataframe", "file": "data/parts/00_frame.parquet"},
        {"index": 1, "format": "json", "kind": "int", "file": "data/parts/01_value.json"},
    ]}), encoding="utf-8")

    staged = staging.stage_dataset_paths({"computed.bundle": str(data / "bundle.json")}, scratch)
    frame, value = _read(scratch / staged["computed.bundle"], "bundle")
    assert list(frame["a"]) == [1, 2]
    assert value == 7


def test_a_shapefile_is_staged_with_its_parts(workspace, scratch):
    """A ``.shp`` is read with its ``.shx``, ``.dbf`` and ``.prj`` beside it."""
    folder = workspace / "shapes"
    folder.mkdir()
    gpd.GeoDataFrame({"name": ["a"]}, geometry=[Point(-87.6, 41.8)], crs="EPSG:4326").to_file(
        folder / "points.shp"
    )

    staged = staging.stage_dataset_paths({"imported.points": str(folder / "points.shp")}, scratch)
    frame = _read(scratch / staged["imported.points"], "shp")
    assert list(frame["name"]) == ["a"]
    assert frame.crs.to_epsg() == 4326


def test_only_the_files_that_go_with_a_dataset_are_staged(workspace, scratch):
    """A dataset can sit in a folder it shares with others; only its own file
    and the files named after it travel, never the whole folder."""
    folder = workspace / "shared"
    folder.mkdir()
    source = folder / "trips.csv"
    source.write_text("a\n1\n", encoding="utf-8")
    (folder / "trips.csv.meta.json").write_text("{}", encoding="utf-8")
    (folder / "other.csv").write_text("b\n2\n", encoding="utf-8")

    staged = staging.stage_dataset_paths({"imported.trips": str(source)}, scratch)
    beside = sorted(p.name for p in (scratch / staged["imported.trips"]).parent.iterdir())
    assert beside == ["trips.csv", "trips.csv.meta.json"]


def test_a_bundle_part_outside_its_dataset_is_not_staged(workspace, scratch):
    """A bundle names its parts by path; one that climbs out of the dataset's
    folder is not linked into the child's scratch."""
    data = workspace / "datasets" / "computed.climb@1" / "data"
    data.mkdir(parents=True)
    (workspace / "secret.json").write_text(json.dumps({"value": 1}), encoding="utf-8")
    (data / "bundle.json").write_text(json.dumps({"parts": [
        {"index": 0, "format": "json", "kind": "int", "file": "../../secret.json"},
    ]}), encoding="utf-8")

    staging.stage_dataset_paths({"computed.climb": str(data / "bundle.json")}, scratch)
    assert not [p for p in scratch.rglob("*") if p.name == "secret.json"]


def test_staging_a_missing_dataset_path_is_dropped_not_raised(workspace, scratch):
    """Resolution is documented as fail-open; the child raises a clear error."""
    staged = staging.stage_dataset_paths({"gone": str(workspace / "nope.parquet")},
                                         scratch)
    assert staged == {}


def test_input_staging_does_not_duplicate_large_payloads(workspace, scratch):
    """Staging should hardlink rather than copy where the filesystem allows it.

    Asserted by inode identity where available. On a filesystem or platform
    without hardlinks the fallback copy is correct too, so this only checks the
    contents there.
    """
    frame = pd.DataFrame({"a": list(range(1000))})
    art_id = save_to_duckdb(frame)
    spec = staging.stage_input(art_id, scratch)
    staged = scratch / spec["file"]

    from utk_curio.sandbox.util.parsers import (
        _resolve_stored_artifact_path,
        _stored_artifact_rel_path,
    )
    original = _resolve_stored_artifact_path(_stored_artifact_rel_path(art_id))

    staged_stat = os.stat(staged)
    original_stat = os.stat(original)
    if staged_stat.st_nlink > 1:
        assert staged_stat.st_ino == original_stat.st_ino
    else:
        assert staged.read_bytes() == original.read_bytes()


# ---------------------------------------------------------------------------
# The DuckDB write handle stays with the sandbox
# ---------------------------------------------------------------------------

def test_persisting_keeps_the_duckdb_write_handle(workspace, scratch):
    """The sandbox owns the file now, and holds its connection.

    This used to be the opposite assertion. DuckDB allows one cross-process
    writer, and the backend opened the file read-only for auto-install and
    output resolution, so every execution had to hand the handle back. That
    negotiation cost a reopen per run, silently lost reads when the two
    collided, and closed the connection under requests that were still using
    it -- the last of which the stress tiers turned into failed Autark loads
    at ten users.

    The backend reads through the sandbox's /artifact-meta instead, so nothing
    else opens the file and the handle can simply stay. Pinned because
    reintroducing a release here would put the per-run reopen back.
    """
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util import db

    pd.DataFrame({"a": [1]}).to_parquet(scratch / "out.parquet")
    descriptor = {
        "kind": "dataframe",
        "file": "out.parquet",
        "path": str(scratch / "out.parquet"),
        "meta": {},
    }

    art_id = runner._persist_output(descriptor, node_type="n", session_id=None)

    assert art_id
    assert db._connection is not None, (
        "the isolated path dropped the DuckDB handle; every following run now "
        "pays a reopen, and a concurrent request can lose its connection"
    )
    pd.testing.assert_frame_equal(load_from_duckdb(art_id), pd.DataFrame({"a": [1]}))


def test_a_failed_persist_leaves_the_connection_usable(workspace, scratch):
    """A failure must not poison the shared connection for the next caller."""
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util import db

    with pytest.raises(staging.StagingError):
        runner._persist_output(
            {"kind": "dataframe", "file": "missing.parquet",
             "path": str(scratch / "missing.parquet")},
            node_type="n", session_id=None,
        )

    con = db.get_connection()
    assert con.execute("SELECT 1").fetchone() == (1,)


def test_the_runner_files_the_output_once(workspace, scratch):
    """``_persist_output`` hands back the artifact, the one file a saved
    output is, and writes no other: a run with Save on is no different."""
    from utk_curio.sandbox.isolation import runner

    pd.DataFrame({"a": [1]}).to_parquet(scratch / "out.parquet")
    descriptor = {
        "kind": "dataframe",
        "file": "out.parquet",
        "path": str(scratch / "out.parquet"),
        "meta": {},
    }
    art_id = runner._persist_output(descriptor, node_type="n", session_id=None)

    pd.testing.assert_frame_equal(load_from_duckdb(art_id), pd.DataFrame({"a": [1]}))
    assert [path.name for path in _stored_files(workspace)] == [f"{art_id}.parquet"]
    assert [path.name for path in (workspace / "data").iterdir() if path.is_file()
            and not path.name.startswith("curio_data.duckdb")] == []

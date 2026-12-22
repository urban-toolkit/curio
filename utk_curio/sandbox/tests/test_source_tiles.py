"""The map tiles node code reads with ``curio_load_tiles``, in process and
isolated.

A run's request names its tiles by their ids and by the digest their photo's
are kept under. The sandbox links them from where the backend keeps them into a
folder of the run's own, which goes when the run ends, and the function gives
them to the code as a table. The photo here has tiles of zoom 16, and the test
of the outlines reads those of zoom 1, whose boxes anyone can check.

The isolated path runs here up to its fork: the zygote's half is a stand-in
that takes the request over the wire and runs the child in this process.
``test_isolation_linux.py`` runs the real one.
"""

from __future__ import annotations

import errno
import json
import os
import textwrap
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, box

from utk_curio.common import tile_files
from utk_curio.common.tile_grid import Tile, call_key
from utk_curio.sandbox.isolation import exec_folders, protocol, supervisor
from utk_curio.sandbox.util import staging
from utk_curio.sandbox.util.collections import make_collection_helpers, tile_refs

#: The dataset of a photo kept as map tiles, and the digest those are under.
PHOTO, STORE = "imported.photo", "ab" * 32

#: Four tiles that share a corner, by where each lies.
NORTH_WEST, NORTH_EAST = Tile(16, 16816, 24357), Tile(16, 16817, 24357)
SOUTH_WEST, SOUTH_EAST = Tile(16, 16816, 24358), Tile(16, 16817, 24358)

NODE = "curio.builtin/python-computation"

#: What the function says, and the run, to the letter.
CHANGED = (
    "tiles must be a list in the code, or a name given one on a line above. "
    "Curio reads it before the node runs, so it cannot be worked out by the code."
)
NO_PHOTO = (
    "photo must be an input of the node, or curio_load_collection with the dataset's id, or a name given one of "
    "them on a line above. Curio reads it before the node runs, so it cannot be worked out by the code."
)
TOO_LONG = (
    "This node's code is longer than 200,000 characters, so Curio did not read what it asks curio_load_tiles for. "
    "Move the long text into a dataset, and read it from there."
)
GONE = "A map tile this node reads is no longer on Curio's server. Run this node again to download it again."


def named(*tiles, ext="jpg"):
    """*tiles* as a request names them, each with the ending *ext*."""
    return [[tile.tile_id, ext] for tile in tiles]


def asked(listed, *, photo=PHOTO, store=STORE, **arguments):
    """A run's request for one call of *arguments*, which comes to *listed*."""
    return {photo: {"store": store, "calls": {call_key(**arguments): listed}}}


def photo_row(dataset_id=PHOTO):
    """The one row of a photo, as a node hands it on."""
    return pd.DataFrame([{"file_id": "0" * 16, "ext": "tiles", "kind": "raster", "dataset_id": dataset_id}])


def loader(listed=None, *, code="", **arguments):
    """``curio_load_tiles`` of a run that holds *listed* for a call of
    *arguments*, with no file of any of them on this machine."""
    tiles = None if listed is None else {PHOTO: {"folder": "tiles/0", "calls": {call_key(**arguments): listed}}}
    return make_collection_helpers(None, {}, None, tiles=tiles, tiles_base="/run", code=code)["curio_load_tiles"]


@pytest.fixture
def keep(tmp_path, monkeypatch):
    """Keeps a tile where the backend keeps it, and gives its file."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))

    def keep_one(tile, ext="jpg", *, store=STORE, data=None):
        path = tile_files.store_root() / store / tile_files.shard(tile) / tile_files.file_name(tile, ext)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tile.tile_id.encode() if data is None else data)
        path.chmod(exec_folders.FIXED_MODE)
        return path

    return keep_one


def same_file(one, other) -> bool:
    """Whether two paths name one file: one device and one number."""
    first, second = os.stat(one), os.stat(other)
    return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


# ---- The table ----


def test_a_call_gives_a_row_per_tile_row_by_row_from_the_north():
    listed = [*named(SOUTH_EAST, SOUTH_WEST), *named(NORTH_EAST, ext="png"), *named(NORTH_WEST)]

    rows = loader(listed, bounds=(1, 2, 3, 4), zoom=16)(photo_row(), bounds=[1.0, 2, 3, 4], zoom=16.0)

    assert isinstance(rows, gpd.GeoDataFrame) and rows.crs.to_epsg() == 4326
    assert list(rows.columns) == [
        "tile_id", "tile_x", "tile_y", "zoom", "geometry", "kind", "file_id", "ext", "dataset_id", "path",
        "thumbnail", "image_url", "audio_url",
    ]
    assert rows.drop(columns="geometry").to_dict("records") == [
        {
            "tile_id": f"16/{x}/{y}", "tile_x": x, "tile_y": y, "zoom": 16, "kind": "image", "file_id": file_id,
            "ext": ext, "dataset_id": PHOTO, "path": f"/run/tiles/0/{file_id}.{ext}",
            "thumbnail": f"/api/datasets/{PHOTO}/media/{file_id}?variant=thumb",
            "image_url": f"/api/datasets/{PHOTO}/media/{file_id}?variant=original", "audio_url": None,
        }
        for x, y, file_id, ext in (
            (16816, 24357, "1000041b00005f25", "jpg"), (16817, 24357, "1000041b10005f25", "png"),
            (16816, 24358, "1000041b00005f26", "jpg"), (16817, 24358, "1000041b10005f26", "jpg"),
        )
    ]


def test_a_tiles_outline_is_its_box_in_longitude_and_latitude():
    """At zoom 1 four tiles are the whole map: the equator and the meridian of
    Greenwich part them, and it ends at 85.0511 degrees."""
    listed = named(Tile(1, 0, 1), Tile(1, 1, 0))

    outlines = list(loader(listed, zoom=1)(photo_row(), zoom=1).geometry)

    end = 85.0511287798066
    assert [outline.bounds for outline in outlines] == [
        pytest.approx((0, 0, 180, end)), pytest.approx((-180, -end, 0, 0)),
    ]
    assert all(outline.equals(box(*outline.bounds)) for outline in outlines)


def test_a_tile_the_service_has_no_picture_of_is_a_row_with_no_path():
    rows = loader([*named(NORTH_WEST), *named(NORTH_EAST, ext=None)])(photo_row())

    assert rows["tile_id"].tolist() == [NORTH_WEST.tile_id, NORTH_EAST.tile_id]
    assert rows["path"].tolist() == [f"/run/tiles/0/{NORTH_WEST.file_id}.jpg", None]
    assert rows["ext"].tolist() == ["jpg", None]
    assert [bool(row["path"]) for _, row in rows.iterrows()] == [True, False]


def test_a_call_that_comes_to_no_tile_gives_a_table_of_no_rows():
    rows = loader([])(photo_row())

    assert (len(rows), rows.crs.to_epsg()) == (0, 4326)
    assert list(rows.columns) == list(loader(named(NORTH_WEST))(photo_row()).columns)


@pytest.mark.parametrize("photo", [
    None, 7, "a.photo", ["tiles"], {"ext": "tiles", "dataset_id": PHOTO}, np.zeros((2, 2)),
    pd.Series({"ext": "tiles", "dataset_id": PHOTO}),
    pd.DataFrame(), pd.DataFrame({"ext": [], "dataset_id": []}), pd.DataFrame({"height": [1.5, 2]}),
    pd.DataFrame({"ext": ["jpg", "tiles"], "dataset_id": [PHOTO, PHOTO]}),
    pd.DataFrame({"ext": ["tiles"]}), pd.DataFrame({"ext": ["tiles"], "dataset_id": [None]}),
    pd.DataFrame({"ext": [1], "dataset_id": [PHOTO]}),
    pd.DataFrame([["tiles", "tiles", PHOTO]], columns=["ext", "ext", "dataset_id"]),
    gpd.GeoDataFrame({"name": ["a"]}, geometry=[Point(0, 0)], crs=4326),
], ids=lambda photo: type(photo).__name__)
def test_anything_but_a_photo_of_tiles_comes_back_as_it_is_whatever_the_other_arguments_hold(photo):
    for load in (loader(), loader(named(NORTH_WEST), zoom=16), loader(code="#" * 200_001)):
        assert load(photo) is photo
        assert load(photo, tiles=object(), bounds={"west": 1}, zoom="fine", most=[[1]]) is photo


def test_a_geotiff_comes_back_as_the_open_file_it_is(tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    path = tmp_path / "photo.tif"
    with rasterio.open(path, "w", driver="GTiff", width=2, height=2, count=1, dtype="uint8",
                       crs="EPSG:3857", transform=from_origin(0, 0, 1, 1)) as target:
        target.write(np.ones((1, 2, 2), dtype="uint8"))

    with rasterio.open(path) as photo:
        assert loader()(photo, tiles=[NORTH_WEST.tile_id], zoom=16) is photo
        assert photo.read().sum() == 4


# ---- What it finds, and what it says where it finds nothing ----


def test_a_list_changed_after_the_line_it_was_read_from_is_refused_in_words():
    picked = [NORTH_WEST.tile_id]
    load = loader(named(NORTH_WEST), tiles=[NORTH_WEST.tile_id], zoom=16)
    assert load(photo_row(), picked, zoom=16)["tile_id"].tolist() == picked

    picked.append(NORTH_EAST.tile_id)

    with pytest.raises(ValueError) as refused:
        load(photo_row(), picked, zoom=16)
    assert str(refused.value) == CHANGED


@pytest.mark.parametrize("arguments", [
    {}, {"zoom": 17}, {"zoom": 16, "most": 4}, {"zoom": 16, "bounds": (1, 2, 3, 4)}, {"zoom": np.int64(16)},
])
def test_arguments_other_than_those_that_were_read_are_refused_in_words(arguments):
    with pytest.raises(ValueError) as refused:
        loader(named(NORTH_WEST), zoom=16)(photo_row(), **arguments)

    assert str(refused.value) == CHANGED


@pytest.mark.parametrize("load, photo", [
    (loader(), PHOTO), (loader(code="#" * 200_000), PHOTO), (loader(named(NORTH_WEST), zoom=16), "imported.other"),
], ids=["no tiles came", "code of the greatest length", "those of another photo came"])
def test_a_photo_no_call_was_read_for_is_refused_in_words(load, photo):
    with pytest.raises(ValueError) as refused:
        load(photo_row(photo), zoom=16)

    assert str(refused.value) == NO_PHOTO


def test_in_code_too_long_to_be_read_the_function_says_so():
    with pytest.raises(ValueError) as refused:
        loader(code="#" * 200_001)(photo_row(), zoom=16)

    assert str(refused.value) == TOO_LONG


# ---- What a run's request may hold ----


KEY = call_key(zoom=16)

#: Requests of another shape than a run's, each wrong in one thing.
WRONG = {
    "a list": [asked(named(NORTH_WEST))],
    "a dataset that is no id": asked(named(NORTH_WEST), photo="../photo"),
    "a dataset with a line's end": asked(named(NORTH_WEST), photo=f"{PHOTO}\n"),
    "a photo of nothing": {PHOTO: None},
    "no store": {PHOTO: {"calls": {KEY: named(NORTH_WEST)}}},
    "a store that is a path": asked(named(NORTH_WEST), store="../" + "ab" * 32),
    "a store too short": asked(named(NORTH_WEST), store="ab" * 31),
    "a store in capitals": asked(named(NORTH_WEST), store="AB" * 32),
    "no calls": {PHOTO: {"store": STORE}},
    "a call by another key": {PHOTO: {"store": STORE, "calls": {"16": named(NORTH_WEST)}}},
    "a call that is no list": asked(NORTH_WEST.tile_id),
    "a tile alone": asked([NORTH_WEST.tile_id]),
    "a tile with no ending": asked([[NORTH_WEST.tile_id]]),
    "a tile with a third thing": asked([[NORTH_WEST.tile_id, "jpg", "/etc/hosts"]]),
    "a tile that is a path": asked([["../../16816", "jpg"]]),
    "a tile with a leading zero": asked([["16/016816/24357", "jpg"]]),
    "a tile outside its zoom": asked([["1/2/0", "jpg"]]),
    "a tile that is no text": asked([[7, "jpg"]]),
    "another ending": asked(named(NORTH_WEST, ext="gif")),
    "an ending with a path": asked(named(NORTH_WEST, ext="jpg/../../secret")),
    "an empty ending": asked(named(NORTH_WEST, ext="")),
}


@pytest.fixture(params=["in process", "isolated"])
def exec_route(request, monkeypatch):
    """``/exec`` of a sandbox that runs node code either way, with each run
    noted in place of running: the answer's status, and the runs."""
    from utk_curio.sandbox.app import api, app

    runs = []

    def ran(*_args, **options):
        runs.append(options)
        return {"stdout": [], "stderr": "", "output": {"path": "", "dataType": "str"}}

    monkeypatch.setattr(api, "_isolated_runner", lambda: (ran, None) if request.param == "isolated" else None)
    monkeypatch.setattr(api, "_restart_the_zygote_if_it_died", lambda: True)
    monkeypatch.setattr(api, "execute_code", ran)

    def post(**fields):
        answer = app.test_client().post("/exec", json={
            "code": "    return 1\n", "file_path": "", "nodeType": NODE, "dataType": "", "save_dataset": False,
            **fields,
        })
        answer.get_data()  # a run goes on while its reply is read
        answer.close()
        return answer.status_code, runs

    return post


@pytest.mark.parametrize("tiles", WRONG.values(), ids=WRONG.keys())
def test_a_request_of_another_shape_is_refused_before_anything_is_linked(tiles, keep, tmp_path):
    keep(NORTH_WEST)
    run = tmp_path / "run"
    run.mkdir()

    with pytest.raises(ValueError):
        tile_refs(tiles)
    with pytest.raises(ValueError):
        staging.stage_source_tiles(tiles, run)

    assert list(run.iterdir()) == []


@pytest.mark.parametrize("tiles", WRONG.values(), ids=WRONG.keys())
def test_the_route_refuses_a_request_of_another_shape_and_runs_nothing(tiles, exec_route):
    assert exec_route(tiles=tiles) == (400, [])


def test_the_route_hands_a_runs_tiles_on_and_nothing_where_there_are_none(exec_route):
    tiles = asked([*named(NORTH_WEST), *named(NORTH_EAST, ext=None)], zoom=16)

    assert exec_route(tiles=tiles)[0] == 200
    assert exec_route()[0] == 200
    status, runs = exec_route(tiles={})

    assert status == 200
    assert [run.get("tiles", "none given") for run in runs] == [tiles, "none given", "none given"]


def test_a_run_takes_two_thousand_tiles_of_all_its_photos_and_calls_and_not_one_more(exec_route):
    def of(first, second):
        listed = [[Tile(16, x, 24357).tile_id, "jpg" if x % 2 else None] for x in range(max(first, second))]
        return {
            PHOTO: {"store": STORE, "calls": {call_key(zoom=16): listed[:first], call_key(): []}},
            "imported.other": {"store": STORE, "calls": {call_key(zoom=16): listed[:second]}},
        }

    assert exec_route(tiles=of(1_000, 1_000))[0] == 200
    assert exec_route(tiles=of(1_000, 1_001))[0] == 400
    with pytest.raises(ValueError, match="at most 2,000 map tiles"):
        tile_refs(of(2_001, 0))


def test_a_run_holds_no_more_calls_than_tiles_however_few_those_name():
    def of(count):
        return {PHOTO: {"store": STORE, "calls": {call_key(most=n): [] for n in range(count)}}}

    assert len(tile_refs(of(2_000))[PHOTO]["calls"]) == 2_000
    with pytest.raises(ValueError):
        tile_refs(of(2_001))


# ---- The links ----


def test_a_runs_tiles_are_the_stores_own_files(keep, tmp_path):
    kept = [keep(NORTH_WEST), keep(NORTH_EAST, "png")]
    tiles = asked([*named(NORTH_WEST), *named(NORTH_EAST, ext="png"), *named(SOUTH_WEST, ext=None)], zoom=16)

    staged = staging.stage_source_tiles(tiles, tmp_path)

    assert staged == {PHOTO: {"folder": "tiles/0", "calls": tiles[PHOTO]["calls"]}}
    linked = sorted((tmp_path / "tiles" / "0").iterdir())
    assert [path.name for path in linked] == [f"{NORTH_WEST.file_id}.jpg", f"{NORTH_EAST.file_id}.png"]
    assert all(same_file(one, other) for one, other in zip(linked, kept, strict=True))
    folders = (tmp_path / "tiles", tmp_path / "tiles" / "0")
    assert [oct(path.stat().st_mode & 0o777) for path in folders] == ["0o755", "0o755"]


def test_each_photo_has_a_folder_and_a_tile_two_calls_name_is_linked_once(keep, tmp_path):
    other = "cd" * 32
    kept = [keep(NORTH_WEST), keep(NORTH_WEST, store=other, data=b"the other photo's")]
    tiles = {
        "imported.bare": {"store": STORE, "calls": {KEY: named(NORTH_WEST, ext=None)}},
        PHOTO: {"store": STORE, "calls": {KEY: named(NORTH_WEST), call_key(): named(NORTH_WEST)}},
        "imported.other": {"store": other, "calls": {KEY: named(NORTH_WEST)}},
    }

    staged = staging.stage_source_tiles(tiles, tmp_path)

    assert {photo: held["folder"] for photo, held in staged.items()} == {
        "imported.bare": None, PHOTO: "tiles/1", "imported.other": "tiles/2",
    }
    name = f"{NORTH_WEST.file_id}.jpg"
    assert sorted(path.relative_to(tmp_path).as_posix() for path in (tmp_path / "tiles").rglob("*.*")) == [
        f"tiles/1/{name}", f"tiles/2/{name}",
    ]
    assert same_file(tmp_path / "tiles" / "1" / name, kept[0]) and same_file(tmp_path / "tiles" / "2" / name, kept[1])


def test_a_run_whose_tiles_have_no_picture_gets_no_folder(keep, tmp_path):
    staged = staging.stage_source_tiles(asked(named(NORTH_WEST, NORTH_EAST, ext=None)), tmp_path)

    assert staged[PHOTO]["folder"] is None
    assert not (tmp_path / "tiles").exists()


def test_where_no_second_name_can_be_given_the_run_reads_a_copy(keep, tmp_path, monkeypatch):
    """Readable whatever the server's creation mask, as the store's file is."""
    kept = keep(NORTH_WEST)

    def no_link(*_args, **_options):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(exec_folders.os, "link", no_link)
    before = os.umask(0o077)
    try:
        staging.stage_source_tiles(asked(named(NORTH_WEST)), tmp_path)
    finally:
        os.umask(before)

    [copy] = (tmp_path / "tiles" / "0").iterdir()
    assert (copy.name, copy.read_bytes()) == (kept.name, kept.read_bytes())
    assert not same_file(copy, kept)
    assert copy.stat().st_mode & 0o777 == exec_folders.FIXED_MODE


def _made_a_link(path):
    path.with_suffix(".else").write_bytes(b"another file")
    path.unlink()
    path.symlink_to(path.with_suffix(".else"))


def _made_a_folder(path):
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize("change", [
    lambda path: path.unlink(),
    lambda path: path.write_bytes(b""),
    lambda path: path.rename(path.with_suffix(".png")),
    lambda path: path.parent.rename(path.parent.with_name("00")),
    lambda path: path.parent.parent.rename(path.parent.parent.with_name("cd" * 32)),
    lambda path: path.parent.parent.parent.rename(path.parent.parent.parent.with_name("elsewhere")),
    _made_a_link,
    _made_a_folder,
], ids=[
    "gone", "empty", "another ending", "in another folder", "under another digest", "no store", "a link", "a folder",
])
def test_a_tile_that_is_not_where_the_backend_keeps_it_is_not_linked_and_the_run_says_to_run_again(
    change, keep, tmp_path,
):
    change(keep(NORTH_WEST))

    with pytest.raises(staging.TilesNotStaged) as refused:
        staging.stage_source_tiles(asked(named(NORTH_WEST)), tmp_path)

    assert str(refused.value) == GONE
    assert list(tmp_path.glob("tiles/*/*")) == []


# ---- A run, either way ----


class _Zygote:
    """The zygote's half of an isolated run, with no fork: it takes the
    request over the wire, and the child runs in this process."""

    requests: list = []
    result: dict = {}

    def __init__(self, socket_path):
        self.socket_path = socket_path

    def run(self, request, wall_timeout=None):
        from utk_curio.sandbox.isolation import child
        from utk_curio.sandbox.tests.test_isolation_child import namespace_factory

        received = protocol.decode_request(protocol.encode_request(request))
        _Zygote.requests.append(received)
        _Zygote.result = child.run_node(received, namespace_factory)
        return 0, None, False


@pytest.fixture
def in_process(workspace):
    """Runs node code in this process: what the run answers."""
    from utk_curio.sandbox.app.worker import _worker_init, execute_code

    _worker_init()

    def run(code, **options):
        return execute_code(textwrap.indent(code, "    "), "", NODE, "", save_dataset=False, **options)

    return run


@pytest.fixture
def isolated(workspace, monkeypatch):
    """Runs node code as an isolated run, up to its fork: what the run answers."""
    from utk_curio.sandbox.isolation import runner

    config = runner.IsolationConfig.from_environment({
        "CURIO_EXEC_PARALLELISM": "1", "CURIO_EXEC_SOCKET": str(workspace / "exec-zygote.sock"),
        "CURIO_LAUNCH_CWD": str(workspace),
    })
    _Zygote.requests, _Zygote.result = [], {}
    monkeypatch.setattr(supervisor, "ZygoteClient", _Zygote)
    # As a run that failed is read: what it printed, and nothing to keep.
    monkeypatch.setattr(supervisor, "read_child_manifest", lambda _scratch_dir: {
        "ok": False, "stdout": _Zygote.result["stdout"], "stderr": _Zygote.result["stderr"],
    })

    def run(code, **options):
        return runner.execute_isolated(textwrap.indent(code, "    "), "", NODE, "", config=config, **options)

    return run


@pytest.fixture(params=["in_process", "isolated"])
def run(request):
    """Runs node code either way."""
    return request.getfixturevalue(request.param)


def left_of_runs(workspace) -> list[str]:
    """The folders of runs' own that are still there."""
    return sorted(path.name for path in (workspace / "exec-scratch").glob("exec-*"))


#: A node that says of each of its tiles what the file holds and which it is.
READS = f"""
import os
import pandas as pd

photo = pd.DataFrame([{{"ext": "tiles", "dataset_id": "{PHOTO}"}}])
rows = curio_load_tiles(photo, tiles=["{NORTH_WEST.tile_id}", "{NORTH_EAST.tile_id}"], zoom=16)
for tile_id, path in zip(rows["tile_id"], rows["path"]):
    if path is None:
        print(tile_id, "has no picture")
    else:
        status = os.stat(path)
        with open(path, "rb") as handle:
            print(tile_id, handle.read().decode(), status.st_dev, status.st_ino)
print(os.path.dirname(rows["path"][0]))
"""

ASKED = asked(
    [*named(NORTH_WEST), *named(NORTH_EAST, ext=None)], tiles=[NORTH_WEST.tile_id, NORTH_EAST.tile_id], zoom=16,
)


@pytest.mark.parametrize("ends", ["return 1\n", "raise RuntimeError('it ends here')\n"], ids=["returns", "raises"])
def test_a_node_reads_the_stores_own_files_from_a_folder_that_goes_when_it_ends(ends, run, keep, workspace):
    kept = keep(NORTH_WEST)

    result = run(READS + ends, tiles=ASKED)

    said = result["stdout"]
    assert said[:2] == [
        f"{NORTH_WEST.tile_id} {NORTH_WEST.tile_id} {kept.stat().st_dev} {kept.stat().st_ino}",
        f"{NORTH_EAST.tile_id} has no picture",
    ], result
    assert ("it ends here" in result["stderr"]) is ends.startswith("raise")
    folder = Path(said[2])
    assert (workspace / "exec-scratch").resolve() in folder.resolve().parents
    assert not folder.exists() and left_of_runs(workspace) == []
    assert (kept.read_bytes(), kept.stat().st_nlink) == (NORTH_WEST.tile_id.encode(), 1)


def test_both_kinds_of_run_give_the_same_table(in_process, isolated, keep):
    keep(NORTH_WEST)
    code = READS + (
        "print(rows.crs.to_epsg(), rows.dtypes.astype(str).to_dict())\n"
        "print(rows.drop(columns='path').to_json())\n"
        "return 1\n"
    )

    one, other = (each(code, tiles=ASKED)["stdout"] for each in (in_process, isolated))

    assert one[-2:] == other[-2:]
    assert [each["properties"]["tile_id"] for each in json.loads(one[-1])["features"]] == [
        NORTH_WEST.tile_id, NORTH_EAST.tile_id,
    ]


def test_an_isolated_runs_request_names_the_links_and_nothing_of_the_store(isolated, keep):
    keep(NORTH_WEST)

    isolated(READS + "return 1\n", tiles=ASKED)

    [request] = _Zygote.requests
    assert request["tiles"] == {PHOTO: {"folder": "tiles/0", "calls": ASKED[PHOTO]["calls"]}}
    assert STORE not in json.dumps(request)


def test_a_tile_that_left_the_store_ends_the_run_in_words_before_the_code_runs(run, keep, workspace):
    keep(NORTH_WEST).unlink()

    result = run("print('the code ran')\nreturn 1\n", tiles=ASKED)

    assert (result["stdout"], result["stderr"], result["output"]["path"]) == ([], GONE, "")
    assert left_of_runs(workspace) == []


def test_tiles_that_cannot_be_linked_end_the_run_in_the_systems_words_and_name_no_path(
    run, keep, workspace, monkeypatch,
):
    keep(NORTH_WEST)

    def full(self, source, name, _new_name):
        raise OSError(errno.ENOSPC, "No space left on device", source.at(name))

    monkeypatch.setattr(exec_folders.Folder, "link_in", full)

    result = run("return 1\n", tiles=ASKED)

    assert result["stderr"] == (
        "Curio could not give this node the map tiles it reads (No space left on device). Run this node again."
    )
    assert left_of_runs(workspace) == []


def test_a_run_in_process_with_nowhere_to_link_its_tiles_says_so_and_names_no_path(in_process, keep, monkeypatch):
    keep(NORTH_WEST)

    def full(*_args, **_options):
        raise OSError(errno.ENOSPC, "No space left on device", "/a/folder")

    monkeypatch.setattr(supervisor, "make_scratch_dir", full)

    assert in_process("return 1\n", tiles=ASKED)["stderr"] == (
        "Curio could not give this node the map tiles it reads (No space left on device). Run this node again."
    )


def test_a_run_in_process_that_reads_no_tile_makes_no_folder_for_them(in_process, monkeypatch):
    made = []
    monkeypatch.setattr(supervisor, "make_scratch_dir", lambda *args, **options: made.append(args))

    assert in_process("return 1\n")["stderr"] == ""

    assert made == []


def test_the_code_of_a_run_is_what_says_whether_it_was_read(run, keep):
    """The function measures the code that was sent, seen from inside a run."""
    keep(NORTH_WEST)
    code = f"import pandas as pd\ncurio_load_tiles(pd.DataFrame([{{'ext': 'tiles', 'dataset_id': '{PHOTO}'}}]))\n"

    assert NO_PHOTO in run(code)["stderr"]
    assert TOO_LONG in run(code + "#" * 200_000)["stderr"]

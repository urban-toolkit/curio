"""A run and a read open the files of the accounts they are made for, wherever
an output says those files are (``util/own_files.py``).

A copy of a dataflow has its original's outputs, which name each file in the
account that made them, and those files at the same places in its own account.
Here the account 7 made the outputs, the account 8 has the copy, and what each
file holds says whose it is. What this adds is imported by each test, so a
checkout without it fails each on its own.
"""
from __future__ import annotations

import json
import os
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd
import pytest

from .conftest import _pool_raster
from .test_confined_reads import _cells
from .test_isolation_accounts import (  # noqa: F401 - two_accounts is a fixture
    ACCOUNT_HEADER,
    LAYER,
    _cached_object,
    _geotiff,
    _said,
    _sandbox_of,
    _stored_raster,
    two_accounts,
)
from .test_map_tile_routes import _near, in_children  # noqa: F401 - in_children is a fixture
from .test_map_tiles import ZOOM, _placed, _write

#: A file a run wrote, a photo Curio downloaded of a collection, and a tile of
#: a mosaic, by their places in an account's media folder.
WRITTEN, DOWNLOADED = "kept/0f3a.mask/tree.txt", "objects/imported.trees/ab12.txt"
TILE = "objects/imported.scenes/a&b.tif"
#: Where a hosted guest's run wrote WRITTEN, in the guests' media folder.
BY_A_GUEST = f"visitors/v0a1b/{WRITTEN}"

#: What a cell of the raster of each account holds.
CELLS = {"7": 90, "8": 200}

#: An output that names a file at a path, for each kind of output that can,
#: and how node code reads that path out of its input.
NAMING = {
    "a table": (lambda path: pd.DataFrame({"name": ["oak"], "path": [path]}), "input_0['path'].iloc[0]"),
    "a list of rows": (lambda path: [{"name": "oak", "path": path}], "input_0[0]['path']"),
    "a dict": (lambda path: {"pictures": {"oak": [1, path]}}, "input_0['pictures']['oak'][1]"),
    "a text": (lambda path: path, "input_0"),
    "several values": (lambda path: (3, pd.DataFrame({"path": [path]})), "input_0[1]['path'].iloc[0]"),
}

#: A JavaScript node's code that says what its input is, and what the one file
#: that names holds.
JAVASCRIPT = r"""
const given = JSON.stringify(input_0);
console.log(given);
console.log(require('fs').readFileSync(JSON.parse(/"[^"]*tree\.txt"/.exec(given)[0]), 'utf8'));
return 1;
"""


def _in(folder, key, place) -> Path:
    """The file at *place* of the media folder of the account *key*, its
    folder made."""
    path = Path(folder) / "users" / key / "media" / place
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _held(folder, key, place) -> str:
    """A file of the account *key* that says whose it is; its path."""
    path = _in(folder, key, place)
    path.write_text(f"of {key}", encoding="utf-8")
    return str(path)


def _ran(code, key, name="", **body) -> dict:
    """The reply of a run of *code* for the account *key*, with the output
    *name* on its circle."""
    from utk_curio.sandbox.app import app

    with app.test_client().post("/exec", json={
        "code": textwrap.indent(code, "    "), "file_path": name, "nodeType": "curio.builtin/python-computation",
        "dataType": "", "input_slots": [0], "session_id": "mine", "save_dataset": False, "user_key": key, **body,
    }) as response:
        reply = json.loads(response.get_data(as_text=True))
    assert reply["stderr"] == "", reply["stderr"]
    return reply


def _opened(path, key, name="", **body) -> str:
    """What a run for the account *key* reads in the file at *path*, as its
    code writes that path."""
    return _ran(f"with open({path}) as held:\n    print(held.read())\nreturn 1\n", key, name, **body)["stdout"][0]


@pytest.fixture(params=["here", "in_a_child"])
def folder(request, monkeypatch):
    """The folder of a sandbox whose isolation is off, and of one that runs
    each node in a process of its own."""
    if request.param == "in_a_child":
        return request.getfixturevalue("read_children").folder
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.app.worker import _worker_init

    monkeypatch.setattr(api, "_isolation_state", False)
    _worker_init()
    return request.getfixturevalue("workspace")


# -- a run --------------------------------------------------------------------------

@pytest.mark.parametrize("place, own", [(WRITTEN, WRITTEN), (DOWNLOADED, DOWNLOADED), (BY_A_GUEST, WRITTEN)], ids=[
    "a-file-a-run-wrote", "a-photo-curio-downloaded", "a-file-a-hosted-guests-run-wrote",
])
def test_a_run_opens_its_own_file_where_an_input_names_another_accounts(folder, place, own):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    theirs = _held(folder, "7", place)
    _held(folder, "8", own)
    outputs = {kind: (save_to_duckdb(make(theirs), session_id="mine"), path) for kind, (make, path) in NAMING.items()}

    for key in ("8", "7"):
        assert {kind: _opened(path, key, name) for kind, (name, path) in outputs.items()} == \
            dict.fromkeys(NAMING, f"of {key}")


def test_a_run_opens_the_files_of_the_accounts_the_backend_names_with_its_own(folder):
    """An editor of the copy, the account 9, opens the copy's file. A run that
    may open the file where it is named opens that one, and so does one whose
    accounts hold none."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    name = save_to_duckdb(_held(folder, "7", WRITTEN), session_id="mine")
    _held(folder, "8", WRITTEN)

    assert {
        "an editor of the copy": _opened("input_0", "9", name, library_keys=["8"]),
        "an editor of the original": _opened("input_0", "8", name, library_keys=["7"]),
        "an account that holds none": _opened("input_0", "9", name),
        "no account": _opened("input_0", None, name),
    } == {
        "an editor of the copy": "of 8", "an editor of the original": "of 7",
        "an account that holds none": "of 7", "no account": "of 7",
    }


@pytest.mark.parametrize("place", [WRITTEN, BY_A_GUEST], ids=["an-accounts", "a-hosted-guests"])
def test_a_javascript_run_opens_its_own_file_where_an_input_names_another_accounts(folder, place):
    """Wherever its input names it, as a Python run does, and for an editor of
    the copy the copy's file. The rest of what it is given is as it was."""
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    theirs, own = _held(folder, "7", place), _held(folder, "8", WRITTEN)
    outputs = {kind: save_to_duckdb(make(theirs), session_id="mine") for kind, (make, _path) in NAMING.items()}

    def given(name, key, **body):
        """What a run for the account *key* is given, and reads in the file
        that names, wherever it names it."""
        with app.test_client().post("/execJs", json={
            "code": JAVASCRIPT, "file_path": name, "nodeType": "curio.builtin/js-computation", "dataType": "",
            "input_slots": [0], "session_id": "mine", "save_dataset": False, "user_key": key, **body,
        }) as response:
            reply = json.loads(response.get_data(as_text=True))
        assert reply["stderr"] == "", reply["stderr"]
        return reply["stdout"]

    for kind, name in outputs.items():
        as_it_was, read = given(name, "7")
        moved = as_it_was.replace(json.dumps(theirs), json.dumps(own))
        assert moved != as_it_was, (kind, as_it_was)
        assert {
            "the original's": read, "the copy's": given(name, "8"),
            "an editor of the copy": given(name, "9", library_keys=["8"]),
            "an account that holds none": given(name, "9"),
        } == {
            "the original's": "of 7", "the copy's": [moved, "of 8"], "an editor of the copy": [moved, "of 8"],
            "an account that holds none": [as_it_was, "of 7"],
        }, kind


def test_a_run_opens_its_own_file_where_a_dataset_it_loads_names_another_accounts(folder):
    table = folder / "trees.parquet"
    pd.DataFrame({"path": [_held(folder, "7", DOWNLOADED)]}).to_parquet(table)
    _held(folder, "8", DOWNLOADED)
    path = "curio_load_data('imported.oaks')['path'].iloc[0]"
    dataset = {
        "dataset_paths": {"imported.oaks": str(table)}, "dataset_formats": {"imported.oaks": {"format": "parquet"}},
    }

    assert {key: _opened(path, key, **dataset) for key in ("7", "8")} == {"7": "of 7", "8": "of 8"}


def test_a_run_of_another_system_account_opens_its_own_file(two_accounts):
    """Where each account's node code runs as a system account of its own, a
    run of 42 opens its own copy of a photo of 41, which it may not open at
    the path the row names."""
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    theirs, own = _cached_object("41"), _cached_object("42")
    name = save_to_duckdb(pd.DataFrame({"path": [theirs]}))
    code = (
        "    import os\n"
        "    path = input_0['path'].iloc[0]\n"
        "    open(path).close()\n"
        "    print(path)\n"
        f"    print(os.access({theirs!r}, os.R_OK))\n"
        "    return 1\n"
    )

    said = _said(runner.execute_isolated(
        code, name, "curio.builtin/python-computation", "dataframe", launch_dir=str(two_accounts.base),
        save_dataset=False, config=two_accounts.config, user_key="42", input_slots=[0],
    )).splitlines()

    assert said == [own, "False"]


# -- a mosaic -----------------------------------------------------------------------

def _mosaic(folder, width=256, height=256) -> Path:
    """A layer over a raster of the account 7, as Mosaic Rasters writes one,
    with the same raster in the account 8: each holds its account's
    :data:`CELLS`."""
    for key, value in CELLS.items():
        _write(_in(folder, key, TILE), np.full((1, height, width), value, "uint8"))
    theirs = str(_in(folder, "7", TILE))
    placed = ", ".join(str(value) for value in _placed().to_gdal())
    layer = Path(folder) / "mosaic.vrt"
    layer.write_text(
        f'<VRTDataset rasterXSize="{width}" rasterYSize="{height}"><SRS>EPSG:3857</SRS><GeoTransform>{placed}'
        '</GeoTransform><VRTRasterBand dataType="Byte" band="1"><SimpleSource>'
        f'<SourceFilename relativeToVRT="0">{escape(theirs)}</SourceFilename><SourceBand>1</SourceBand>'
        "</SimpleSource></VRTRasterBand></VRTDataset>", encoding="utf-8",
    )
    return layer


def _read_for(sandbox, route, name, key):
    """The body of the read *route* makes of the output *name* for *key*."""
    status, body, _sent = sandbox.ask(
        "GET", route, query_string={"fileName": name}, headers={"X-Curio-Session": "mine", ACCOUNT_HEADER: key},
    )
    assert status == 200, body
    return body


def _cell_for(sandbox, name, key) -> int:
    """What every cell of the raster *name* holds, as it is served for *key*."""
    [cell] = {cell for row in _cells(_read_for(sandbox, "/raster", name, key)) for cell in row}
    return cell


def test_a_mosaic_is_read_from_the_files_of_the_account_it_is_read_for(in_children):
    """By the page's read of it and by a run, on its own, as one of several
    values, and handed on by a Data Pool. It is named as it is stored for
    every account, and what is stored of it does not change."""
    layer = _mosaic(in_children.folder)
    stored = layer.read_bytes()
    alone, one_of_two = in_children.stored(layer), in_children.stored(layer, pd.DataFrame({"n": [1]}))
    cell = "print(int({}.read(1).max()))\nreturn 1\n"

    read = {key: {
        "by the page": _cell_for(in_children, alone, key),
        "by a run": int(_ran(cell.format("input_0"), key, alone)["stdout"][0]),
        "as one of two": int(_ran(cell.format("input_0[0]"), key, one_of_two)["stdout"][0]),
        "from a pool": int(_ran(
            cell.format("input_0[0]"), key, [_pool_raster(one_of_two, 0, layer)], dataType="outputs",
        )["stdout"][0]),
    } for key in CELLS}

    assert read == {key: dict.fromkeys(read["7"], value) for key, value in CELLS.items()}
    named = {key: _read_for(in_children, "/get", alone, key) for key in CELLS}
    assert named["8"] == named["7"] and named["7"]["data"] == str(layer)
    assert layer.read_bytes() == stored


def test_a_mosaic_a_run_returns_as_it_got_it_reads_the_files_of_its_own_account(in_children):
    """So it outlives those it was made from."""
    layer = _mosaic(in_children.folder)

    made = _ran("return input_0\n", "8", in_children.stored(layer))["output"]["path"]
    _in(in_children.folder, "7", TILE).unlink()

    assert _cell_for(in_children, made, "8") == CELLS["8"]


@pytest.mark.parametrize("width, height, zooms", [
    (256, 256, [ZOOM]), (2100, 700, [ZOOM - 3, ZOOM]),
], ids=["as-it-is-opened", "once-its-levels-are-made"])
def test_a_map_draws_a_mosaic_from_the_files_of_the_account_it_is_drawn_for(in_children, width, height, zooms):
    name = in_children.stored(_mosaic(in_children.folder, width, height))

    for key, value in CELLS.items():
        source = in_children.ready(name, account=key)["key"]
        seen = {zoom: in_children.color(source, zoom) for zoom in zooms}
        assert all(_near(pixel, (value,) * 3) for pixel in seen.values()), (key, seen)


def test_a_read_of_another_system_account_opens_its_own_file_of_a_mosaic(two_accounts, monkeypatch):
    """A layer over a photo Curio downloaded for 41 is read for 42 from its own
    copy, and for an account that holds none it cannot be read."""
    client = _sandbox_of(two_accounts, monkeypatch)
    photos = {key: _cached_object(key) for key in ("41", "42")}
    for key, photo in photos.items():
        _geotiff(photo)
        os.chown(photo, 2_000_000 + int(key), 2_000_000 + int(key))
        os.chmod(photo, 0o600)
    layer = two_accounts.base / "layer.vrt"
    layer.write_text(LAYER.format(source=escape(photos["41"])), encoding="utf-8")
    os.chmod(layer, 0o644)
    name = _stored_raster(layer)

    answered = {}
    for key in ("41", "42", "43"):
        with client.get("/raster", query_string={"fileName": name}, headers={ACCOUNT_HEADER: key}) as response:
            answered[key] = response.status_code
            response.get_data()

    assert answered == {"41": 200, "42": 200, "43": 422}


# -- the rule itself -----------------------------------------------------------------

def test_a_path_moves_only_to_a_file_one_of_the_accounts_holds(tmp_path):
    from utk_curio.sandbox.util.own_files import own_path

    theirs = {place: _held(tmp_path, "7", place) for place in (WRITTEN, DOWNLOADED, "kept/run/only-theirs.txt")}
    own = {place: _held(tmp_path, "8", place) for place in (WRITTEN, DOWNLOADED)}
    work = tmp_path / "users" / "7" / "work" / "notes.txt"
    _in(tmp_path, "8", "kept/run/a-folder/x").touch()

    for place, path in own.items():
        assert own_path(theirs[place], ["8"]) == path
        assert own_path(theirs[place], ["9", "8"]) == path
        assert own_path(theirs[place], ["8", "7"]) == theirs[place]
        assert own_path(path, ["8"]) == path
    for stays in (
        theirs["kept/run/only-theirs.txt"], str(work), "/data/media/kept/tree.txt", "tree.txt", "",
        str(_in(tmp_path, "7", "kept/run/a-folder")),
    ):
        assert own_path(stays, ["8"]) == stays


def test_a_file_a_hosted_guests_run_wrote_is_at_its_place_in_an_accounts_own_folder(tmp_path):
    """The guest's own folder in the guests' media folder is no part of it."""
    from utk_curio.sandbox.util.own_files import own_path

    theirs = _held(tmp_path, "guest", "visitors/v0a1b/kept/run/tree.png")
    assert own_path(theirs, ["8"]) == theirs
    own = _held(tmp_path, "8", "kept/run/tree.png")

    assert own_path(theirs, ["8"]) == own
    assert own_path(theirs, ["guest"]) == theirs


def test_a_run_finds_the_file_of_a_result_that_is_gone_in_its_copy(tmp_path):
    """One a run with isolation off wrote for its output, as a path in a dict
    or a table names it: where it is while the original's result is there, then
    in the result of the run's own account that holds the run's files."""
    from utk_curio.sandbox.util.own_files import owned

    def result(account, folder, run="1766622000000_ab12cd34"):
        file = tmp_path / "users" / account / "results" / (folder * 32) / "outputs" / run / "trees" / "elm.txt"
        file.parent.mkdir(parents=True)
        file.write_text(f"{account} {folder}", encoding="utf-8")
        return str(file)

    original, copy, _anothers = result("7", "a"), result("8", "b"), result("9", "c")
    _another_run = result("8", "d", run="1766622000000_ffffffff")

    def reads(value) -> str:
        with open(value, encoding="utf-8") as file:
            return file.read()

    def given() -> list:
        named = {"file": original, "files": [original], "table": pd.DataFrame({"path": [original, None]})}
        [value] = owned({"input_0": named}, ["8"]).values()
        return [value["file"], *value["files"], value["table"]["path"][0]]

    assert given() == [original] * 3
    os.remove(original)
    assert given() == [copy] * 3 and reads(copy) == "8 b"
    assert owned([original], ["6"]) == [original], "a run was given the file of an account that is not its own"
    os.remove(copy)
    assert given() == [original] * 3


def test_a_javascript_nodes_inputs_are_looked_into_only_where_they_name_a_file_of_another_account():
    """Most name none, and a large map's rows are not read for one."""
    from utk_curio.sandbox.util.own_files import for_node

    def looked_into_for(value, *of):
        return for_node(json.dumps({"input_0": value}), *of)["accounts"]

    theirs, own = (f"/data/users/{key}/media/kept/a/tree.png" for key in ("7", "8"))
    assert looked_into_for([{"path": own}, {"path": theirs}], "8") == ["8"]
    assert looked_into_for({"path": theirs.replace("/", "\\")}, "9", ["8"]) == ["9", "8"]
    for value, *of in (
        ([own], "8"), ([theirs, own], "8", ["7"]), ({"median": 3, "media": "a/b"}, "8"), ([theirs], None),
    ):
        assert looked_into_for(value, *of) == [], (value, of)


@pytest.mark.parametrize("kind", ["object", "string", "category"])
def test_the_paths_of_a_table_move_and_the_rest_of_it_stays(tmp_path, kind):
    from utk_curio.sandbox.util.own_files import owned

    theirs, own = _held(tmp_path, "7", WRITTEN), _held(tmp_path, "8", WRITTEN)
    elsewhere = "/data/oak.txt"
    table = pd.DataFrame(
        {"path": pd.array([theirs, None, elsewhere, theirs], dtype=kind), "other": [theirs, 1.5, None, "x"]},
        index=[4, 4, 7, 9],
    )
    table.__dict__["metadata"] = {"name": "trees"}
    before = table.copy()

    [given] = owned({"input_0": table}, ["8"]).values()

    assert given is table and given.__dict__["metadata"] == {"name": "trees"}
    assert [None if pd.isna(path) else path for path in given["path"]] == [own, None, elsewhere, own]
    pd.testing.assert_frame_equal(given.drop(columns="path"), before.drop(columns="path"))
    assert list(given.columns) == ["path", "other"]


def test_an_input_the_rule_cannot_look_into_is_left_as_it_came(tmp_path):
    """Values nested deeper than Python calls go, a table with two columns of
    the name, and every input of a run that names no account."""
    from utk_curio.sandbox.util.own_files import owned

    theirs = _held(tmp_path, "7", WRITTEN)
    _held(tmp_path, "8", WRITTEN)
    deep = theirs
    for _level in range(100_000):
        deep = [deep]
    twice = pd.DataFrame([[theirs, theirs]], columns=["path", "path"])

    assert owned({"input_0": deep}, ["8"])["input_0"] is deep
    assert owned(twice, ["8"]).iloc[0].tolist() == [theirs, theirs]
    assert owned([theirs], []) == [theirs]
    while isinstance(deep, list):  # freed a level at a time
        deep = deep.pop()


@pytest.mark.parametrize("name", ["in_0.vrt", "00_raster.tif"], ids=["as-it-was-made", "a-part-of-a-saved-output"])
def test_only_the_files_a_mosaic_reads_of_another_account_move(tmp_path, name):
    """In a copy beside the staged file, which stays as it is."""
    from utk_curio.sandbox.util.own_files import own_raster, staged_as

    theirs, own = _held(tmp_path, "7", "kept/a & b/1.tif"), _held(tmp_path, "8", "kept/a & b/1.tif")
    alone = _held(tmp_path, "7", "kept/a & b/2.tif")
    text = (
        '<VRTDataset>\r\n<Description>{0}</Description><SourceFilename relativeToVRT="0" shared="0">{1}</SourceFilename>'
        "<SourceFilename>{2}</SourceFilename>\u00e9</VRTDataset>"
    )
    staged = tmp_path / name
    staged.write_bytes(text.format(escape(theirs), escape(theirs), escape(alone)).encode("utf-8"))
    before = staged.read_bytes()

    copy = own_raster(str(staged), ["8"], str(tmp_path))

    assert Path(copy).read_bytes() == text.format(escape(theirs), escape(own), escape(alone)).encode("utf-8")
    assert staged.read_bytes() == before
    assert copy != str(staged) and staged_as(copy) == str(staged) == staged_as(str(staged))
    for accounts in (["7"], ["9"], ["8", "7"], []):
        assert own_raster(str(staged), accounts, str(tmp_path)) == str(staged)
    geotiff = tmp_path / "in_1.tif"
    geotiff.write_bytes(b"II*\0" + staged.read_bytes())
    for raster in (geotiff, tmp_path / "missing.tif"):
        assert own_raster(str(raster), ["8"], str(tmp_path)) == str(raster)

"""Where a map tile's file lies (``utk_curio/common/tile_files.py``): the backend
that writes it and the sandbox that links it look in one place."""

from __future__ import annotations

import pytest

from utk_curio.backend.app.discovery.domain.manifest import TileLimits
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import Tile

PHOTO = "ab" * 32

#: Tiles of three zooms, no two in one folder.
TILES = (Tile(19, 134528, 194864), Tile(14, 4194, 6091), Tile(0, 0, 0))


@pytest.mark.parametrize("variables, place", [
    ({}, ".curio"),
    ({"CURIO_STATE_DIR": "state"}, "state"),
    ({"CURIO_TESTING": "1"}, ".curio/test"),
    ({"CURIO_STATE_DIR": "state", "CURIO_TESTING": "1"}, "state/test"),
], ids=["nothing set", "a state folder", "a test rig", "a test rig with a state folder"])
@pytest.mark.parametrize("started", ["named", "the working folder"])
def test_the_backend_and_the_sandbox_look_for_the_tiles_in_one_folder(
    variables, place, started, tmp_path, monkeypatch,
):
    for name in ("CURIO_STATE_DIR", "CURIO_TESTING", "CURIO_LAUNCH_CWD"):
        monkeypatch.delenv(name, raising=False)
    if started == "named":
        monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    else:
        monkeypatch.chdir(tmp_path)
    for name, value in variables.items():
        monkeypatch.setenv(name, str(tmp_path / value) if name == "CURIO_STATE_DIR" else value)

    assert tile_files.store_root().resolve() == (tmp_path / place / "source-tiles").resolve()
    assert tile_store.root().resolve() == tile_files.store_root().resolve()


@pytest.mark.parametrize("ext", tile_files.EXTS)
def test_a_tile_the_backend_keeps_lies_where_the_sandbox_works_out(ext, tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    for tile in TILES:
        tile_store.keep(PHOTO, tile, tile.tile_id.encode(), ext)

    for tile in TILES:
        path = tile_files.store_root() / PHOTO / tile_files.shard(tile) / tile_files.file_name(tile, ext)
        assert path.read_bytes() == tile.tile_id.encode()


@pytest.mark.parametrize("text, said", [
    (PHOTO, True), ("0123456789abcdef" * 4, True),
    ("", False), ("ab" * 31, False), ("ab" * 33, False), ("AB" * 32, False), ("ag" * 32, False),
    (PHOTO + "\n", False), ("../" + "ab" * 32, False), (None, False), (7, False), (b"ab" * 32, False),
])
def test_a_digest_is_64_hex_digits_and_nothing_else(text, said):
    assert tile_files.is_digest(text) is said


def test_a_source_that_names_no_limit_gives_a_run_as_many_tiles_as_a_run_may_take():
    assert TileLimits().per_run == tile_files.MOST_A_RUN == 2_000

"""``/api/testing/source-tiles``: map tiles of a photo, put where a run finds
those Curio has downloaded.

No test may ask a photo's service for a tile, so the e2e of a dataflow whose
nodes read a photo plants the tiles they read (``test_frontend/utils/stand_ins.py``).
These tests hold the route to what its docstring says: a run reads the pictures
of a plant and asks no service, a run after the removal finds none of them, and
nothing but a picture of one of the photo's own tiles is written. Each rule of a
run is looked at on the two photos of ``test_run_tiles.py``.
"""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.infrastructure import storage, tile_store
from utk_curio.backend.app.execution.run_tiles import Brought
from utk_curio.backend.tests._support.tile_runs import asked_for, code_of, photo_of
from utk_curio.backend.tests._support.tile_service import PICTURE, picture_of
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    VISITOR,
    alice,
    bring,
    digest,
    photo,
    service,
    source,
    sources,
    tiles,
)


def _post(client, action: str, source, tiles, resource="photo"):
    return client.post("/api/testing/source-tiles",
                       json={"action": action, "source": source, "resource": resource, "tiles": tiles})


def _picture(size: int, shade: int, kind: str = "JPEG") -> bytes:
    drawn = io.BytesIO()
    Image.new("RGB", (size, size), (shade, shade, shade)).save(drawn, kind)
    return drawn.getvalue()


def _pictures(source: str, tiles, *, darker: int = 0) -> dict[str, bytes]:
    """A picture for each of *tiles*, no two alike, by the tile's id."""
    size = photo_of(source).tile.size
    return {tile.tile_id: _picture(size, 250 - darker - 10 * at) for at, tile in enumerate(tiles)}


def _written(pictures: dict[str, bytes]) -> dict[str, str]:
    return {tile_id: base64.b64encode(picture).decode("ascii") for tile_id, picture in pictures.items()}


def _held(digest: str, tiles) -> dict[str, bytes]:
    """What is there of *tiles*, by their ids."""
    return {tile.tile_id: picture_of(digest, tile)[0] for tile in tiles if picture_of(digest, tile)}


def test_a_run_reads_a_plants_pictures_and_one_after_the_removal_asks_the_service(
    client, alice, photo, source, tiles, digest, service,  # noqa: F811
):
    pictures, code = _pictures(source, tiles), code_of(photo, tiles)

    planted = _post(client, "plant", source, _written(pictures))

    assert (planted.status_code, planted.get_json()) == (200, {"there": len(tiles)})
    assert bring(alice, code, by=VISITOR) == Brought(asked_for(code, photo, digest, tiles))
    assert service.asked == [], "the service was asked for a tile that was planted"
    assert _held(digest, tiles) == pictures

    removed = _post(client, "remove", source, list(pictures))

    assert (removed.status_code, removed.get_json()) == (200, {"there": 0})
    assert _held(digest, tiles) == {}
    bring(alice, code, by=VISITOR)
    assert set(service.asked) == set(tiles) and _held(digest, tiles) == dict.fromkeys(pictures, PICTURE.data)


def test_a_plant_takes_the_place_of_what_is_there_of_its_tiles_and_of_no_other(
    client, source, tiles, digest,  # noqa: F811
):
    """What a download, or a plant that a killed run left, put there."""
    *planted, other = tiles
    size = photo_of(source).tile.size
    for tile in tiles:
        tile_store.keep(digest, tile, _picture(size, 0, "PNG"), "png")
    assert _post(client, "plant", source, _written(_pictures(source, planted))).status_code == 200
    again = _pictures(source, planted, darker=100)

    assert _post(client, "plant", source, _written(again)).get_json() == {"there": len(planted)}

    assert _held(digest, planted) == again
    assert {picture_of(digest, tile)[1] for tile in planted} == {"jpg"}
    assert _post(client, "remove", source, list(again)).get_json() == {"there": 0}
    assert _held(digest, tiles) == {other.tile_id: _picture(size, 0, "PNG")}


#: One tile of the photo with the shipped photo's numbers, and what it would be.
TILE = "19/134528/194864"
GOOD = {TILE: _picture(256, 200)}
REFUSED = {
    "no such action": (400, "action must be", {"action": "keep"}),
    "a list of ids to plant": (400, "tiles must map", {"tiles": [TILE]}),
    "pictures to remove": (400, "tiles must map", {"action": "remove", "tiles": _written(GOOD)}),
    "no tile": (400, "tiles must map", {"tiles": {}}),
    "a source there is none of": (404, "no Discovery Catalog source", {"source": "source.example.none@1"}),
    "a folder outside the catalog": (404, "", {"source": "../discovery"}),
    "a photo there is none of": (400, "has no photo of map tiles 'other'", {"resource": "other"}),
    "no id of a tile": (400, "a map tile's id", {"tiles": {"19/134528": ""}}),
    "a tile of another place": (400, "has no such tile", {"tiles": _written({"19/0/0": GOOD[TILE]})}),
    "a tile of a zoom the photo has not": (400, "has no such tile", {"tiles": _written({"21/538112/779456": GOOD[TILE]})}),
    "no base64": (400, TILE, {"tiles": {TILE: "a picture"}}),
    "no text": (400, TILE, {"tiles": {TILE: 7}}),
    "no picture": (400, "did not send a map tile", {"tiles": _written({TILE: b"no picture"})}),
    "a picture of another size": (400, "512 by 512 pixels, not 256", {"tiles": _written({TILE: _picture(512, 200)})}),
}


@pytest.mark.parametrize("what", REFUSED)
def test_nothing_but_a_picture_of_one_of_the_photos_tiles_is_written(client, sources, what):  # noqa: F811
    status, words, said = REFUSED[what]
    body = {"action": "plant", "source": sources["county"], "resource": "photo", "tiles": _written(GOOD), **said}

    answer = client.post("/api/testing/source-tiles", json=body)

    assert answer.status_code == status and words in answer.get_json()["error"], answer.get_json()
    assert not [path for path in tile_store.root().rglob("*") if path.is_file()]


def test_one_wrong_tile_among_several_leaves_what_is_there_as_it_is(client, sources):  # noqa: F811
    assert _post(client, "plant", sources["county"], _written(GOOD)).status_code == 200
    before = {path: path.read_bytes() for path in tile_store.root().rglob("*") if path.is_file()}

    for action, tiles in (("plant", {**_written({TILE: _picture(256, 0)}), "19/0/0": ""}), ("remove", [TILE, "19/0/0"])):
        assert _post(client, action, sources["county"], tiles).status_code == 400

    assert {path: path.read_bytes() for path in tile_store.root().rglob("*") if path.is_file()} == before != {}


def test_a_resource_that_is_no_photo_of_map_tiles_is_refused(client, monkeypatch):
    monkeypatch.setenv(storage.ENV_ROOT, str(SHIPPED_ROOT))
    other = next(each for each in DiscoveryCatalog().manifests() if each.resources and each.resources[0].request is None)

    answer = _post(client, "plant", other.dir_name, _written(GOOD), resource=other.resources[0].id)

    assert answer.status_code == 400 and "has no photo of map tiles" in answer.get_json()["error"], answer.get_json()

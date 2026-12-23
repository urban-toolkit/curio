"""The pictures of a photo's map tiles, as a page and an agent get them
(``discovery/application/media.py``, ``media_routes.py``), and as another
account does that has a copy of an output whose rows name them
(``datasets/install/carry.py``).

The server asks no service for a tile to show it. One a run brought is served as
its service sent it; for any other a page is told the address its service gives
it at, and asks there itself. The photos are those Curio ships, the tiles are
what their services once sent, and the service here is a stand-in that notes
what it is asked for.
"""

from __future__ import annotations

import functools
import json
import shutil
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from utk_curio.backend.app.agents.application import cell_files
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.common.user_storage import users_base
from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
from utk_curio.backend.app.datasets.install import carry
from utk_curio.backend.app.discovery.application import media, source_tiles
from utk_curio.backend.app.discovery.application.exec_collections import resolve_exec_collections
from utk_curio.backend.app.discovery.application.source_tiles import PhotoId
from utk_curio.backend.app.discovery.application.tile_home import Fetched
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.app.discovery.providers.mapillary import DownloadedImage, ImageSet
from utk_curio.backend.app.discovery.providers.request import check_tile
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.tile_service import KEPT_S, fetched_ago, load
from utk_curio.backend.tests.dataset_catalog_coverage import committed_photos
from utk_curio.backend.tests.test_datasets.test_carry_published_copy import ENTRY, _from_catalog, _into
from utk_curio.backend.tests.test_discovery.test_media_pictures import STORAGE
from utk_curio.backend.tests.test_discovery.test_request_sources import ASKED_AT as EACH_ASKED_AT
from utk_curio.backend.tests.test_discovery.test_request_sources import SOURCE, recorded
from utk_curio.backend.tests.test_discovery.test_storage_media import a_runs_folder, collection, kept_of
from utk_curio.common.tile_grid import tile_of_id
from utk_curio.sandbox.util.collections import make_collection_helpers, media_url

#: A tile of the county's photo that does not come with Curio, so a run asks for
#: it, and one that lies off the county, which its service sends as a blank PNG.
#: Its others are JPEGs.
TILE, BLANK = "19/134528/194860", "19/133620/195659"
#: A tile of each photo and what its service is asked for it, the county's
#: worked out by hand as the others.
ASKED_AT = {**EACH_ASKED_AT, SOURCE: (
    TILE,
    "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
    "?bbox=-9754587.801641%2C5142912.574112%2C-9754511.364613%2C5142989.01114&bboxSR=3857&imageSR=3857"
    "&size=256%2C256&bandIds=0%2C1%2C2&format=jpgpng&f=image",
)}


def file_of(tile_id: str) -> str:
    """The id a page asks for the tile by."""
    return tile_of_id(tile_id).file_id


@functools.cache
def sent(tile_id: str, source: str) -> Fetched:
    """A tile as the service of *source*'s photo once sent it."""
    data = recorded(tile_id, source)
    return Fetched(data, check_tile(data, size=256, source=source))


@pytest.fixture()
def service(monkeypatch, shipped_root, fixture_corpus):
    """The service of every photo: it sends a run a tile of each, and the blank
    one. Any other request the server makes fails the test."""
    answers = {tile_of_id(tile): sent(tile, source) for source, (tile, _address) in ASKED_AT.items()}
    answers[tile_of_id(BLANK)] = sent(BLANK, SOURCE)

    def ask(_self, url, *_args, **_kwargs):
        raise AssertionError(f"the server asked for {url}")

    for verb in ("json_get", "get_page", "download"):
        monkeypatch.setattr(FixtureDiscoveryTransport, verb, ask)
    with tile_runs.a_service(monkeypatch) as stand_in:
        stand_in.answers = answers
        yield stand_in


@pytest.fixture()
def alice(user_and_token):
    return user_and_token[0]


@pytest.fixture()
def bob(db):
    from utk_curio.backend.app.users.models import User

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def photo(alice, service) -> str:
    """The county's photo in alice's Data Catalog, by its id."""
    return tile_runs.add_photo(alice, SOURCE)["id"]


@pytest.fixture()
def signed_in(user_and_token) -> dict:
    return {"Authorization": f"Bearer {user_and_token[1]}"}


def by_a_link(client, user, dataset: str, file_id: str, variant: str = "thumb", **more):
    """The answer to a link of *user*'s to a file of a dataset, such as a
    dashboard's page has: it needs no sign-in."""
    link = media.sign(user.id, tile_runs.key_of(user), dataset, file_id, **more)
    return client.get(f"/api/media/{link}", query_string={"variant": variant})


@pytest.fixture(params=["signed in", "by a link"])
def page(request, client, alice, signed_in):
    """What a page of alice's is answered that asks for a file of a dataset."""
    def ask(dataset: str, file_id: str, variant: str = "thumb"):
        if request.param == "by a link":
            return by_a_link(client, alice, dataset, file_id, variant)
        return client.get(f"/api/datasets/{dataset}/media/{file_id}?variant={variant}", headers=signed_in)

    return ask


def bring(user, tile_id: str, source: str = SOURCE) -> None:
    """A run of *user*'s brings the tile from its service, and it is then on this
    machine."""
    asker = Asker(f"account:{tile_runs.key_of(user)}", False)
    begun = source_tiles.begin(PhotoId(source, "photo"), asker, [tile_of_id(tile_id)])
    assert begun.new, f"the service is not asked for {tile_id}"
    load(source_tiles, begun)


def drawn_over(user, photo: str, tile_id: str) -> dict:
    """The row of the picture a node of *user*'s drew over the tile, which is
    in the folder of its run."""
    from PIL import Image

    derived = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
    row = derived(photo, file_of(tile_id), 0, "jpg", kind="image", tag="0123abcd")
    Image.new("RGB", (256, 256), (30, 200, 30)).save(row["path"], "JPEG")
    return row


# -- a tile that is here ------------------------------------------------------


@pytest.mark.parametrize("variant", ["thumb", "original"])
@pytest.mark.parametrize("tile_id, its_type", [(TILE, "image/jpeg"), (BLANK, "image/png")])
def test_a_tile_that_is_here_comes_as_its_service_sent_it(alice, photo, service, page, tile_id, its_type, variant):
    """Its thumbnail too: none is drawn, and none is kept for the account."""
    bring(alice, tile_id)
    service.asked.clear()
    thumbnails = users_base() / tile_runs.key_of(alice) / "media-cache"
    before = sorted(thumbnails.rglob("*"))

    answer = page(photo, file_of(tile_id), variant)

    assert (answer.status_code, answer.mimetype) == (200, its_type)
    assert answer.data == sent(tile_id, SOURCE).data
    assert service.asked == [] and sorted(thumbnails.rglob("*")) == before
    assert page(photo, file_of(tile_id), "poster").status_code == 415


# -- one that is not ----------------------------------------------------------


@pytest.mark.parametrize("source", ASKED_AT)
def test_a_page_is_told_where_the_service_gives_a_tile_until_a_run_brings_it(alice, service, page, source):
    tile_id, address = ASKED_AT[source]
    photo = tile_runs.add_photo(alice, source)["id"]

    for variant in ("thumb", "original"):
        answer = page(photo, file_of(tile_id), variant)
        assert (answer.status_code, answer.get_json()) == (200, {"address": address})
        assert answer.headers["Cache-Control"] == "no-store"
    poster = page(photo, file_of(tile_id), "poster")
    assert poster.status_code == 415 and "address" not in poster.get_json()
    assert service.asked == []

    bring(alice, tile_id, source)
    assert page(photo, file_of(tile_id)).data == sent(tile_id, source).data


@pytest.mark.parametrize("file_id", [
    # The county's photo has zooms 8 to 20: the first two are above and below its tile downtown.
    file_of("7/32/47"), file_of("21/538112/779456"), file_of("19/199266/296424"), "f" * 16,
], ids=["a coarser zoom than it has", "a finer zoom than it has", "a tile off it", "no tile at all"])
def test_what_is_no_tile_of_the_photo_is_not_found_and_has_no_address(photo, service, page, file_id):
    answer = page(photo, file_id)

    assert answer.status_code == 404 and "address" not in answer.get_json()
    assert service.asked == []


def test_a_photo_of_another_account_gives_neither_a_tile_nor_an_address(bob, service, page):
    photo = tile_runs.add_photo(bob, SOURCE)["id"]

    before = page(photo, file_of(TILE))
    bring(bob, TILE)
    after = page(photo, file_of(TILE))

    for answer in (before, after):
        assert answer.status_code == 404 and "address" not in answer.get_json()


# -- an agent's picture, and a node's -----------------------------------------


def test_an_agent_sees_a_tile_that_is_here_and_is_refused_one_that_is_not(alice, photo, service):
    link = media_url(photo, file_of(TILE), "original")

    refused = cell_files.file_of_cell(alice, None, link)
    assert (refused.status, refused.text) == (415, f"no file: {TILE} is not on this machine")
    assert service.asked == []

    bring(alice, TILE)
    service.asked.clear()
    seen = cell_files.file_of_cell(alice, None, link)
    drawn = media.picture(seen.service, seen.found, max_side=1600, max_bytes=1 << 20)
    assert (seen.kind, media.jpeg_size(drawn)) == ("image", (256, 256))
    assert service.asked == []


def test_a_tile_whose_days_are_over_is_shown_and_refused_as_one_that_never_came(alice, photo, service, page):
    """A page of an older output still shows it, from its service, and an agent
    is told it is not here. The server asks for none of it."""
    bring(alice, TILE)
    fetched_ago(tile_runs.digest_of(SOURCE), [tile_of_id(TILE)], KEPT_S + 60)
    service.asked.clear()

    shown = page(photo, file_of(TILE))
    refused = cell_files.file_of_cell(alice, None, media_url(photo, file_of(TILE), "original"))

    assert (shown.status_code, shown.get_json()) == (200, {"address": ASKED_AT[SOURCE][1]})
    assert (refused.status, refused.text) == (415, f"no file: {TILE} is not on this machine")
    assert service.asked == []


def test_a_picture_a_node_drew_over_a_tile_comes_from_its_runs_folder(client, alice, signed_in, photo, service):
    """The tile itself is not on this machine."""
    row = drawn_over(alice, photo, TILE)
    assert row["file_id"] == f"{file_of(TILE)}@0-0123abcd.jpg"

    itself, thumbnail = (client.get(row[url], headers=signed_in) for url in ("image_url", "thumbnail"))

    assert itself.status_code == 200 and itself.data == Path(row["path"]).read_bytes()
    assert (thumbnail.status_code, thumbnail.mimetype) == (200, "image/jpeg")
    assert service.asked == []


# -- a copy of an output that names tiles -------------------------------------


def an_output(parent: Path, *urls: str) -> Path:
    """The folder of a saved output in *parent*: a row for each picture."""
    folder = parent / ENTRY
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "rows.json").write_text(json.dumps([{"image_url": url} for url in urls]), encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "id": ENTRY.split("@")[0], "name": "Sidewalks", "version": "1.0.0", "format": "json",
        "dataFile": "data/rows.json", "compatibility": {"major": 1},
    }), encoding="utf-8")
    return folder


@pytest.mark.parametrize("published", [False, True], ids=["copied into another account", "published and added"])
def test_an_output_that_names_tiles_brings_the_whole_photo_with_it(
    client, alice, bob, photo, service, tmp_path, published,
):
    """The photo's one row names none of those tiles."""
    row = drawn_over(alice, photo, TILE)
    pictures = [media_url(photo, file_of(TILE), "original"), row["image_url"]]
    bring(alice, TILE)
    alices, bobs = tile_runs.key_of(alice), tile_runs.key_of(bob)
    copy = an_output(tmp_path / "datasets" / "copy", *pictures)

    if published:
        carry.publish(alices, an_output(tmp_path / "datasets" / "catalog", *pictures))
        _from_catalog(ENTRY, bobs, copy)
    else:
        _into(carry.Account(alices), bobs, [copy])

    manifests, indexes = [], []
    for store in (alices, bobs):
        folder = carry.held(store, photo)
        manifests.append(json.loads((folder / "manifest.json").read_text(encoding="utf-8")))
        indexes.append(pd.read_parquet(folder / manifests[-1]["dataFile"]))
    assert manifests[0] == manifests[1] and len(indexes[1]) == 1
    pd.testing.assert_frame_equal(*indexes)
    assert tile_runs.add_photo(bob, SOURCE)["id"] == photo, "the copy was not taken for the photo"

    itself = by_a_link(client, bob, photo, file_of(TILE))
    drawn = by_a_link(client, bob, photo, row["file_id"], "original", kept=kept_of(row))
    assert itself.data == sent(TILE, SOURCE).data and drawn.data == Path(row["path"]).read_bytes()


# -- a photo added before its source gave tiles -------------------------------


def downloaded_whole(user) -> dict:
    """The county's photo as an add made it then: one GeoTIFF of a box a person
    drew, of a resource its source does not have any more."""
    adds = DiscoveryService(tile_runs.key_of(user), user=user)
    manifest = adds.get_manifest(SOURCE)
    spec = replace(manifest.resource("photo"), id="orthophotos", name="Aerial photo", request=None)
    folder = adds._service_acquire._work_dir()
    path = Path(shutil.copy(STORAGE / "orthos/2024/tile_0001.tif", folder / "orthophotos.tif"))
    came = DownloadedImage(relpath=path.name, path=path, size=path.stat().st_size, image_id="0" * 64)
    return adds._service_acquire._add_images(
        manifest, spec, spec.id, ImageSet(images=[came], found=1), {"area": {"label": "The Loop"}}, None,
        root=folder, title=None, stage=None, cancelled=None,
    )


def test_a_photo_downloaded_as_one_geotiff_stays_a_collection_as_any_other(client, alice, signed_in, service):
    """Its page, its thumbnail and what a node loads of it."""
    photo = downloaded_whole(alice)
    block = photo["collection"]
    assert (block["provider"], block["resource"], is_photo_of_tiles(block)) == ("request", "orthophotos", False)

    told = client.get(f"/api/discovery/collections/{photo['id']}", headers=signed_in).get_json()
    [shown] = told["samples"]
    assert (told["local"], told["fileCount"], told["cachedFiles"], shown["kind"]) == (True, 1, 1, "raster")
    assert not {"mapAddress", "tilesHere"} & set(told)

    drawn = client.get(f"/api/datasets/{photo['id']}/media/{shown['fileId']}?variant=thumb", headers=signed_in)
    assert (drawn.status_code, drawn.mimetype) == (200, "image/jpeg")

    code = f'return curio_load_collection("{photo["id"]}")'
    collections, _folder = resolve_exec_collections(code, tile_runs.key_of(alice), user=alice)
    loaders = make_collection_helpers(lambda _id: photo["path"], collections, None)
    loaded = loaders["curio_load_collection"](photo["id"])
    assert loaders["curio_load_tiles"](loaded) is loaded
    assert Path(loaded["path"].iloc[0]).read_bytes() == (STORAGE / "orthos/2024/tile_0001.tif").read_bytes()


def test_a_photo_of_tiles_is_counted_and_filtered_as_an_endpoint(client, alice, signed_in, photo):
    """Beside one downloaded whole and another source's rasters, which stay
    collections: what a row of the Data Catalog's rail counts is what it gives.
    The format of all three is ``collection``, by which node code loads them.
    The photo has its source's tags, so a search for its place finds it, as one
    for endpoints does."""
    whole = downloaded_whole(alice)["id"]
    other = collection(client, signed_in, "orthos")[0]["id"]

    def listing(**asked) -> dict:
        return client.get("/api/datasets/catalog", query_string=asked, headers=signed_in).get_json()

    counts = listing()["facets"]["format"]
    given = {shown: listing(format=shown)["items"] for shown in ("endpoint", "collection")}
    assert {shown: counts[shown] for shown in given} == {shown: len(items) for shown, items in given.items()}

    endpoints = {item["id"]: item for item in given["endpoint"]}
    assert set(endpoints) == {photo, *(shipped.dataset_id for shipped in committed_photos())}
    assert endpoints[photo]["format"] == "collection"
    assert endpoints[photo]["tags"][:3] == ["cook county", "chicago", "illinois"]
    for typed in ("illinois", "endpoint"):
        assert photo in {item["id"] for item in listing(q=typed)["items"]}
    collections = {item["id"]: item for item in given["collection"]}
    assert photo not in collections
    for dataset in (whole, other):
        assert (collections[dataset]["format"], collections[dataset]["tags"]) == ("collection", ["collection", "imported"])

"""``/api/testing/discovery-requests``: what the backend itself asked the services
of the Discovery Catalog for.

A map that draws an aerial photo asks the photo's service for its tiles from the
page, and the e2e tests of such maps read here that the backend asked the
service for none (``test_frontend/utils/photo_service.py``). A request missing
from the list would let them pass, so these tests hold it to what the backend
asks, by the very function it asks for a photo's tile with.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.discovery.application import source_tiles, tile_home
from utk_curio.backend.app.discovery.application.source_tiles import PhotoId
from utk_curio.backend.app.discovery.infrastructure import transport
from utk_curio.backend.app.testing import routes as testing_routes
from utk_curio.common.tile_grid import tile_of_id

ROUTE = "/api/testing/discovery-requests"
COOK_COUNTY = PhotoId("source.cookcounty.aerial-imagery-2025@1", "photo")
#: Two tiles of downtown Chicago, side by side.
TILES = [tile_of_id("19/134528/194864"), tile_of_id("19/134529/194864")]


def _listed(client) -> list[str]:
    answer = client.get(ROUTE)
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()["requests"]


def test_every_tile_the_backend_asks_a_photos_service_for_is_listed(client, shipped_root, fixture_corpus):
    """Each is asked for by a transport of its own, and none is left out."""
    photo = source_tiles._photo(COOK_COUNTY, TILES)
    before = _listed(client)
    came = [tile_home.fetch(photo, tile) for tile in TILES]
    assert [type(tile) for tile in came] == [tile_home.Fetched] * 2, came
    asked = [photo.address(tile) for tile in TILES]
    assert all(address.startswith("https://gis.cookcountyil.gov/") for address in asked), asked
    assert _listed(client) == [*before, *asked]


def test_a_request_no_answer_was_recorded_of_is_listed_too(client, fixture_corpus):
    address = "https://photos.example.test/tile/19/1/2"
    before = _listed(client)
    with pytest.raises(transport.FixtureMissing):
        transport.build_transport().json_get(address)
    assert _listed(client) == [*before, address]


def test_a_backend_that_asks_the_services_themselves_refuses(client, monkeypatch):
    """It keeps no list, and an empty one would say that it asked no one."""
    monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
    answer = client.get(ROUTE)
    assert answer.status_code == 409, answer.get_data(as_text=True)
    assert transport.ENV_FIXTURES in answer.get_json()["error"]


def test_only_a_test_rig_answers(client, fixture_corpus, monkeypatch):
    monkeypatch.setattr(testing_routes, "_is_testing", lambda: False)
    assert client.get(ROUTE).status_code == 404

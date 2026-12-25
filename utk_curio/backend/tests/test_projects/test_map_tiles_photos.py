"""A photo that comes as map tiles, on a map (``projects/photo_tiles.py``).

A node's table names the photo by its dataset's id, and the page gets the
address of the photo's own service, from the source's manifest as it is when
the page asks. Its browser asks the service, so Curio opens no file and signs
no link for the photo, asks the service for nothing and keeps no tile. Who
gets the address is who would get a raster collection's files
(``test_map_tiles_collections.py``): whoever holds the photo, and whoever
opens the dataflow, for one its owner put on it, or one that a table she ran
or saved names.

Each photo is added as the Discovery Catalog adds one, while every service is
down.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.discovery.application import source_tiles
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.domain.request_form import map_address
from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage
from utk_curio.backend.app.discovery.infrastructure import transport
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.app.projects import map_tiles, visitor_copies
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.backend.tests._support import tile_sources as S
from utk_curio.backend.tests._support.curio_account import CURIO_TOKEN
from utk_curio.backend.tests.dataset_catalog_coverage import committed_photos, photo_of
from utk_curio.backend.tests.test_discovery.conftest import write_source
from utk_curio.backend.tests.test_discovery.test_request_sources import ASKED_AT
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import VISITOR_A, VISITOR_B
from utk_curio.backend.tests.test_projects.test_map_tiles_guests import curio, example, guest  # noqa: F401 - fixtures
from utk_curio.common import tile_files

RUN_TOKEN = "X-Curio-Run-Token"

#: The photos the Data Catalog ships.
COMMITTED = committed_photos()

#: What a map gets for the photo of ``tile_sources.photo_source``, whose
#: service is asked by a tile's edges, and the address of one asked by a
#: tile's zoom, row and column.
BY_ITS_EDGES = (
    "https://maps.example.org/geoserver/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ortho%3A2025&STYLES="
    "&CRS=EPSG%3A3857&BBOX={bbox-epsg-3857}&WIDTH=256&HEIGHT=256&FORMAT=image%2Fpng"
)
BY_ITS_NUMBERS = "https://maps.example.org/geoserver/tile/{z}/{y}/{x}"
DRAWN = {
    "urlTemplate": BY_ITS_EDGES, "bounds": [-87.94, 41.64, -87.52, 42.03], "minZoom": 10, "maxZoom": 19,
    "tileSize": 256, "attribution": "Example WMS", "fromService": True,
}

NOT_READABLE = (403, "collection-not-readable",
                "it comes from a dataset that you cannot read in this dataflow")
NO_CARD = (404, "not-found", "no card of this dashboard reads it")


@pytest.fixture(autouse=True)
def asked(app, monkeypatch):
    """Every service is down: what Curio asks one is noted here, then fails.
    No test here ends with anything noted."""
    urls: list = []

    def ask(_transport, url, *_args, **_kwargs):
        urls.append(url)
        raise transport.DiscoveryTransportError("no service answers here", unanswered=True)

    for kind in (transport.HttpDiscoveryTransport, transport.FixtureDiscoveryTransport):
        for verb in ("json_get", "get_page", "download"):
            monkeypatch.setattr(kind, verb, ask)
    yield urls
    assert urls == [], "Curio asked a service for something"


@pytest.fixture()
def sandbox(app, monkeypatch):
    return tiles.stand_in(monkeypatch)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token


@pytest.fixture()
def bob(db):
    """Someone alice may invite to edit."""
    return tiles.account(db, "bob")


@pytest.fixture()
def carol(db):
    """Someone who opens alice's dataflow, and no more."""
    return tiles.account(db, "carol")


@pytest.fixture()
def flow(client, alice):
    """The id of alice's dataflow, with no card on its dashboard."""
    return tiles.dataflow(client, alice[1], pinned=False)


@pytest.fixture()
def photo(client, alice, flow):
    """A photo of alice's, which the dataflow lists."""
    user, token = alice
    item = _added(user, _source(S.photo_source()))
    tiles.add_to_dataflow(client, token, flow, item)
    return item


@pytest.fixture()
def table(alice, flow, photo, sandbox):
    """The name of a saved table that holds the photo's row."""
    return tiles.save(sandbox, alice[0], flow, tiles.Output("photo", collections=(photo["id"],)))


def _source(manifest: dict) -> Path:
    """The folder of the source *manifest* describes, in the Discovery
    Catalog, over what it said before."""
    return write_source(discovery_storage.instance_root(), f"{manifest['id']}@1", manifest)


def _added(user, source: Path) -> dict:
    """The photo of the source in the folder *source*, added to *user*'s Data
    Catalog as the Discovery Catalog adds it; the catalog's item."""
    service = DiscoveryService(tiles.store_key(user), user=user)
    return service._service_acquire.acquire(load_source_manifest(source), "photo")["dataset"]


def _canvas(project_id: str) -> str:
    return f"/api/projects/{project_id}/map-tiles"


def _dashboard(project_id: str) -> str:
    return f"/api/projects/{project_id}/dashboard/map-tiles"


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _not_available(item: dict) -> tuple:
    """The sandbox's words for a collection it is not given."""
    return 422, "not-available", f"its collection '{item['id']}' is not available in this environment"


def _with_no_file_opened(client, sandbox, route: str, name: str, **how):
    """The answer of the link route *route* for the table *name*, for which
    the sandbox reads the table alone: it is given no collection to open."""
    before = len(sandbox.openings)
    answer = tiles.ask(client, route, name, **how)
    given = [opening.collections for opening in sandbox.openings[before:]]
    assert given and all(each is None for each in given), f"a collection was opened: {given}"
    return answer


def _got(client, sandbox, route: str, name: str, **how) -> dict:
    """What the page gets for the photo the table *name* names."""
    answer = _with_no_file_opened(client, sandbox, route, name, **how)
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()


def _on_its_page(client, token: str, item: dict):
    """The address for maps the page of the dataset *item* shows, read under
    the sign-in *token*."""
    told = client.get(f"/api/discovery/collections/{item['id']}", headers=tiles.auth(token))
    assert told.status_code == 200, told.get_data(as_text=True)
    return told.get_json()["mapAddress"]


def _refused(client, sandbox, route: str, name: str, **how) -> tuple:
    """What the page is refused with for the table *name*."""
    return _refusal(_with_no_file_opened(client, sandbox, route, name, **how))


# ── what a map gets ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("source, address", [
    ("a WMS", BY_ITS_EDGES),
    ("a ready tile service", BY_ITS_NUMBERS),
])
def test_a_map_gets_the_services_own_address(client, alice, flow, sandbox, source, address):
    """With the photo's bounds, its zooms, its tiles' size and whom it
    credits, and nothing else: no token, and no time it ends at."""
    user, token = alice
    photo = _added(user, _source(S.TAKEN[source]))
    sandbox.made[(token, "photo")] = tiles.Output("photo", collections=(photo["id"],))

    said = _got(client, sandbox, _canvas(flow), "photo", token=token)

    assert said == {**DRAWN, "urlTemplate": address}
    assert said["fromService"] is True


@pytest.mark.parametrize("source", sorted(ASKED_AT))
def test_every_photo_of_the_catalog_is_drawn_from_its_own_service(client, alice, flow, sandbox, monkeypatch, source):
    """A map asks it for the very picture a node downloads, at the address the
    photo's page shows."""
    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(tiles.REPO / "discovery"))
    user, token = alice
    folder = discovery_storage.discovery_root() / source
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    [resource] = manifest["resources"]
    tile = resource["request"]["tile"]
    photo = _added(user, folder)
    sandbox.made[(token, "photo")] = tiles.Output("photo", collections=(photo["id"],))

    said = _got(client, sandbox, _canvas(flow), "photo", token=token)

    address = said.pop("urlTemplate")
    assert _on_its_page(client, token, photo) == address
    tile_id, by_a_node = ASKED_AT[source]
    by_a_map = S.autark_asks(address, tile_id)
    assert S.asks_alike(by_a_map, by_a_node), by_a_map
    assert said == {
        "bounds": tile["bounds"], "minZoom": tile["minZoom"], "maxZoom": tile["maxZoom"], "tileSize": tile["size"],
        "attribution": manifest["credit"], "fromService": True,
    }


def test_no_tile_is_asked_for_kept_or_counted(client, alice, flow, table, sandbox, asked, monkeypatch):
    """The sandbox reads the table once and opens no file, and nothing begins
    to download tiles, as a node's run does, which counts them."""
    def tiles_kept() -> list:
        return sorted(name for _folder, _folders, names in os.walk(tile_files.store_root()) for name in names)

    _user, token = alice
    begun: list = []
    monkeypatch.setattr(source_tiles, "begin", lambda *args: begun.append(args))
    sandbox.reads.clear()
    before = tiles_kept()

    assert tiles.link(client, _canvas(flow), table, token=token) == DRAWN

    [opening] = sandbox.openings
    assert (opening.collections, opening.indexes, opening.opensAs) == (None, None, None)
    assert (sandbox.tiles, sandbox.reads, begun, asked) == ([], [], [], [])
    assert tiles_kept() == before


def test_the_sandbox_tells_a_photo_by_its_datasets_id(photo):
    """From its one row as ``curio_load_collection`` gives it to a node, which
    is what the stand-in for the sandbox answers with here."""
    from utk_curio.sandbox.reads import map_tiles as reads
    from utk_curio.sandbox.util.collections import make_collection_helpers

    load = make_collection_helpers(
        lambda _id: photo["path"], {photo["id"]: {"kind": "rasters"}}, None,
    )["curio_load_collection"]

    said, made = reads.open_output([load(photo["id"])], {"part": None, "name": "it"}, None)

    assert (said["collections"], made) == ([photo["id"]], [])


def test_a_manifest_changed_since_the_add_is_what_a_map_gets(client, alice, flow, table, sandbox):
    """The dataset keeps the zooms and the bounds it was added with."""
    _user, token = alice
    assert _got(client, sandbox, _canvas(flow), table, token=token) == DRAWN

    _source(S.photo_source(
        S.a_request(
            query={**S.GET_MAP, "LAYERS": "ortho:2026"},
            tile=S.a_tile(size=512, zoom=17, minZoom=8, maxZoom=21, bounds=[-88.0, 41.5, -87.5, 42.1]),
        ),
        credit="City of Example, 2026", provider={"type": "request", "baseUrl": "https://tiles.example.org/ows"},
    ))

    assert _got(client, sandbox, _canvas(flow), table, token=token) == {
        "urlTemplate": (
            "https://tiles.example.org/ows/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ortho%3A2026&STYLES="
            "&CRS=EPSG%3A3857&BBOX={bbox-epsg-3857}&WIDTH=512&HEIGHT=512&FORMAT=image%2Fpng"
        ),
        "bounds": [-88.0, 41.5, -87.5, 42.1], "minZoom": 8, "maxZoom": 21, "tileSize": 512,
        "attribution": "City of Example, 2026", "fromService": True,
    }


# ── who gets it ─────────────────────────────────────────────────────────────

def test_everyone_who_reads_the_table_gets_the_photo(client, alice, bob, carol, guest, flow, table, sandbox):
    """The owner, an editor they invited, someone who only opens the dataflow,
    and a hosted guest who does."""
    _owner, token = alice
    tiles.invite(client, token, flow, "bob")

    for signed_in in (token, bob[1], carol[1], VISITOR_A):
        assert _got(client, sandbox, _canvas(flow), table, token=signed_in) == DRAWN, signed_in


def test_a_dashboard_draws_the_photo_with_no_sign_in(client, alice, flow, photo, table, sandbox):
    """From the table a run saved, and from one a run of the dashboard made
    for every page."""
    tiles.pin(client, alice[1], flow, True)
    tiles.keep(sandbox, flow, tiles.Output("filtered", collections=(photo["id"],)))

    for name in (table, "filtered"):
        assert _got(client, sandbox, _dashboard(flow), name) == DRAWN, name


def test_a_table_made_for_one_page_draws_no_photo(client, alice, flow, photo, sandbox):
    """It holds what that page sent, and may name any photo of the owner's."""
    tiles.pin(client, alice[1], flow, True)
    tiles.keep(sandbox, flow, tiles.Output("private", collections=(photo["id"],)), private_to=kept.digest("this-page"))

    refused = _refused(client, sandbox, _dashboard(flow), "private", headers={RUN_TOKEN: "this-page"})

    assert refused == (404, "not-found", "a table made on this page draws no files; one made by a node does")


def test_a_canvas_with_no_dataflow_draws_the_accounts_own_photos_alone(client, alice, bob, flow, photo, sandbox):
    _owner, token = alice
    _editor, editors = bob
    tiles.invite(client, token, flow, "bob")
    for signed_in in (token, editors):
        sandbox.made[(signed_in, "photo")] = tiles.Output("photo", collections=(photo["id"],))

    assert _got(client, sandbox, "/api/map-tiles", "photo", token=token) == DRAWN
    assert _refusal(tiles.ask(client, "/api/map-tiles", "photo", token=editors)) == _not_available(photo)
    assert (sandbox.openings[-1].collections, sandbox.openings[-1].indexes) == ({}, {})


def test_an_examples_photo_draws_for_everyone(client, curio, carol, example, sandbox):
    """For every guest, on their canvas and on its dashboard, for an account
    that opens it, and on its dashboard with no sign-in. The photo is Curio's
    account's own, which its owner alone finds in a Data Catalog."""
    photo = _added(curio, _source(S.photo_source()))
    tiles.add_to_dataflow(client, CURIO_TOKEN, example, photo)
    assert not visitor_copies.added_by(photo["id"])
    saved = tiles.save(sandbox, curio, example, tiles.Output("shipped", collections=(photo["id"],)))

    for route, signed_in in (
        (_canvas(example), VISITOR_A), (_canvas(example), VISITOR_B), (_canvas(example), carol[1]),
        (_dashboard(example), VISITOR_A), (_dashboard(example), None),
    ):
        assert _got(client, sandbox, route, saved, token=signed_in) == DRAWN, (route, signed_in)
    assert _on_its_page(client, CURIO_TOKEN, photo) == BY_ITS_EDGES


@pytest.fixture(params=COMMITTED, ids=[dataset.dataset_id for dataset in COMMITTED])
def committed(request, monkeypatch) -> tuple:
    """A photo the Data Catalog ships, by its id, and what a map gets for it."""
    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(tiles.REPO / "discovery"))
    source, photo = photo_of(request.param)
    tile = photo.request.tile
    return request.param.dataset_id, {
        "urlTemplate": map_address(source.provider.base_url, photo.request), "bounds": list(tile.bounds),
        "minZoom": tile.min_zoom, "maxZoom": tile.max_zoom, "tileSize": tile.size, "attribution": source.credit,
        "fromService": True,
    }


def test_a_shipped_photo_an_example_lists_draws_for_everyone(client, curio, carol, example, sandbox, committed):
    """As an example's own does, and its page, which anyone who signed in
    opens, a guest among them, shows the address a map asks."""
    photo, drawn = committed
    tiles.add_to_dataflow(client, CURIO_TOKEN, example, {"id": photo})
    saved = tiles.save(sandbox, curio, example, tiles.Output("shipped", collections=(photo,)))

    for route, signed_in in (
        (_canvas(example), VISITOR_A), (_canvas(example), VISITOR_B), (_canvas(example), carol[1]),
        (_dashboard(example), VISITOR_A), (_dashboard(example), None),
    ):
        assert _got(client, sandbox, route, saved, token=signed_in) == drawn, (route, signed_in)
    for signed_in in (VISITOR_A, carol[1]):
        assert _on_its_page(client, signed_in, {"id": photo}) == drawn["urlTemplate"], signed_in


def test_a_shipped_photo_draws_before_and_after_an_account_adds_it(client, alice, flow, sandbox, committed):
    """An add puts a copy of the dataset in the account's store."""
    photo, drawn = committed
    _user, token = alice
    sandbox.made[(token, "photo")] = tiles.Output("photo", collections=(photo,))

    before = _got(client, sandbox, _canvas(flow), "photo", token=token)
    tiles.add_to_dataflow(client, token, flow, {"id": photo})

    assert before == _got(client, sandbox, _canvas(flow), "photo", token=token) == drawn


def test_a_photo_a_guest_added_draws_for_them_alone(client, guest, example, sandbox):
    """On the canvas and the dashboard of a dataflow of their own."""
    with visitor_copies.serving(VISITOR_A):
        photo = _added(guest, _source(S.photo_source()))
    assert visitor_copies.added_by(photo["id"]) == visitor_copies.visitor_of(VISITOR_A)
    mine = tiles.dataflow(client, VISITOR_A, name="Mine")
    assert visitor_copies.is_new(mine)
    named = (photo["id"],)
    tiles.keep(sandbox, mine, tiles.Output("played", collections=named), made_by="owner", private_to=kept.OWNER_ONLY)
    tiles.keep(sandbox, mine, tiles.Output("shown", collections=named))
    sandbox.made[(VISITOR_B, "guess")] = tiles.Output("guess", collections=named)

    for route, name in ((_canvas(mine), "played"), (_dashboard(mine), "shown")):
        assert _got(client, sandbox, route, name, token=VISITOR_A) == DRAWN, name
        assert _refusal(tiles.ask(client, route, name, token=VISITOR_B))[:2] == (404, "not-found"), name
    # A table of another guest's own that names it, as a guess at its id would.
    for route in (_canvas(example), "/api/map-tiles"):
        assert _refusal(tiles.ask(client, route, "guess", token=VISITOR_B)) == _not_available(photo), route


# ── who does not ────────────────────────────────────────────────────────────

def test_nobody_gets_the_photo_from_a_table_they_do_not_read(client, alice, carol, flow, photo, sandbox):
    """The owner's own live table, and one that no card of the dashboard
    reads."""
    user, token = alice
    _viewer, carols = carol
    named = (photo["id"],)
    tiles.pin(client, token, flow, True)
    sandbox.made[(token, "live")] = tiles.Output("live", collections=named)
    aside = tiles.save(sandbox, user, flow, tiles.Output("aside", collections=named), node_id="aside")

    assert _refusal(tiles.ask(client, _canvas(flow), "live", token=carols)) == (404, "not-found", tiles.NOT_THERE)
    for name in ("live", aside):
        assert _refusal(tiles.ask(client, _dashboard(flow), name)) == NO_CARD, name
        assert tiles.ask(client, _canvas(flow), name).status_code == 401, name
        # Its owner reads it, and it names the photo.
        assert _got(client, sandbox, _canvas(flow), name, token=token) == DRAWN, name


@pytest.mark.parametrize("beside", ["nothing", "a photo the dataflow lists", "a photo of their own"])
def test_a_table_of_ones_own_gets_no_photo_the_dataflow_does_not_list(
    client, alice, bob, carol, flow, photo, sandbox, beside,
):
    """The owner reads every photo of their account. A viewer, or an editor,
    may write any id in a table of theirs, and gets none the owner did not put
    on the dataflow. Nor does anyone else from what an editor's run kept."""
    owner, token = alice
    tiles.invite(client, token, flow, "bob")
    not_listed = _added(owner, _source(S.photo_source(id="source.example.another")))
    sandbox.made[(token, "guess")] = tiles.Output("guess", collections=(not_listed["id"],))
    assert _got(client, sandbox, _canvas(flow), "guess", token=token) == DRAWN

    for reader, signed_in in (bob, carol):
        named = [not_listed["id"]]
        if beside == "a photo the dataflow lists":
            named.insert(0, photo["id"])
        elif beside == "a photo of their own":
            named.insert(0, _added(reader, _source(S.photo_source(id="source.example.own")))["id"])
        sandbox.made[(signed_in, "guess")] = tiles.Output("guess", collections=tuple(named))
        assert _refused(client, sandbox, _canvas(flow), "guess", token=signed_in) == NOT_READABLE, signed_in
        if reader is bob[0]:
            tiles.keep(sandbox, flow, tiles.Output("by-bob", collections=tuple(named)),
                       made_by=kept.account_private(reader.id))
        assert _refused(client, sandbox, _canvas(flow), "by-bob", token=signed_in) == NOT_READABLE, signed_in


def test_a_table_the_owner_saved_shows_everyone_a_photo_the_dataflow_does_not_list(
    client, alice, carol, flow, sandbox,
):
    """On the canvas, and on the dashboard once a card reads it."""
    owner, token = alice
    _viewer, carols = carol
    not_listed = _added(owner, _source(S.photo_source()))
    saved = tiles.save(sandbox, owner, flow, tiles.Output("photo", collections=(not_listed["id"],)))

    assert _got(client, sandbox, _canvas(flow), saved, token=carols) == DRAWN
    tiles.pin(client, token, flow, True)
    assert _got(client, sandbox, _dashboard(flow), saved) == DRAWN


def test_a_photo_taken_off_the_dataflow_is_its_viewers_no_more(client, alice, carol, flow, photo, table, sandbox):
    """From a table of theirs: the dataflow's list is read as it is when the
    page asks. What the owner saved goes on showing it."""
    _owner, token = alice
    _viewer, carols = carol
    sandbox.made[(carols, "theirs")] = tiles.Output("theirs", collections=(photo["id"],))
    # Another dataflow lists it too: the last one to let it go deletes it.
    tiles.add_to_dataflow(client, token, tiles.dataflow(client, token), photo)
    assert _got(client, sandbox, _canvas(flow), "theirs", token=carols) == DRAWN

    taken = client.delete(f"/api/dataflows/{flow}/datasets/{photo['id']}", headers=tiles.auth(token))
    assert taken.status_code == 200, taken.get_data(as_text=True)

    assert _refused(client, sandbox, _canvas(flow), "theirs", token=carols) == NOT_READABLE
    for signed_in in (token, carols):
        assert _got(client, sandbox, _canvas(flow), table, token=signed_in) == DRAWN, signed_in


def test_a_photo_only_an_editor_listed_draws_for_its_owner_alone(client, alice, bob, carol, flow, sandbox):
    """An editor's tab writes the dataflow's list too. The owner's photo it
    names there, which they never put on this dataflow, is nobody else's:
    neither from a table of their own nor from what the editor's run kept."""
    owner, token = alice
    editor, editors = bob
    _viewer, carols = carol
    tiles.invite(client, token, flow, "bob")
    photo = _added(owner, _source(S.photo_source()))
    another = tiles.dataflow(client, token)
    tiles.add_to_dataflow(client, token, another, photo)
    key = tiles.store_key(owner)
    refs = dataflow_docs.read(key, another)["dataflow"]["datasets"]
    with dataflow_docs.writing(key, flow, dataflow_docs.person(editor.id, "edit")) as spec:
        spec["dataflow"]["datasets"] = refs
    listed = dataflow_docs.read(key, flow)["dataflow"]["datasets"]
    assert [ref["datasetId"] for ref in listed] == [photo["id"]]
    for signed_in in (token, editors, carols):
        sandbox.made[(signed_in, "live")] = tiles.Output("live", collections=(photo["id"],))
    tiles.keep(sandbox, flow, tiles.Output("by-bob", collections=(photo["id"],)),
               made_by=kept.account_private(editor.id))

    for name in ("live", "by-bob"):
        for signed_in in (editors, carols):
            assert _refused(client, sandbox, _canvas(flow), name, token=signed_in) == NOT_READABLE, (name, signed_in)
        assert _got(client, sandbox, _canvas(flow), name, token=token) == DRAWN, name


def test_a_photo_its_reader_holds_is_not_looked_up_as_the_owners(client, carol, flow, sandbox, monkeypatch):
    """The owner's store is asked only for what the reader does not find."""
    viewer, carols = carol
    own = _added(viewer, _source(S.photo_source()))
    sandbox.made[(carols, "mine")] = tiles.Output("mine", collections=(own["id"],))
    monkeypatch.setattr(map_tiles.Reader, "owner_of", lambda *_args: pytest.fail("it was looked up as the owner's"))

    assert _got(client, sandbox, _canvas(flow), "mine", token=carols) == DRAWN


# ── what a map cannot draw ──────────────────────────────────────────────────

@pytest.mark.parametrize("gone", ["its source", "its photo"])
def test_a_photo_that_left_the_catalog_is_not_available(client, alice, carol, flow, photo, table, sandbox, gone):
    """In the sandbox's words, for whoever opens the dataflow or its
    dashboard."""
    _owner, token = alice
    _viewer, carols = carol
    if gone == "its source":
        shutil.rmtree(discovery_storage.instance_root() / photo["collection"]["sourceId"])
    else:
        _source(S.photo_source(resource={"id": "another"}))
        assert _on_its_page(client, token, photo) is None

    tiles.pin(client, token, flow, True)
    for route, signed_in in ((_canvas(flow), token), (_dashboard(flow), None), (_canvas(flow), carols)):
        assert _refusal(tiles.ask(client, route, table, token=signed_in)) == _not_available(photo), (route, signed_in)
        assert (sandbox.openings[-1].collections, sandbox.openings[-1].indexes) == ({}, {}), (route, signed_in)


@pytest.mark.parametrize("others", ["a collection of the owner's", "one that is there no more"])
@pytest.mark.parametrize("first", ["the photo", "the other images"])
def test_a_photo_beside_other_images_is_refused(
    client, alice, carol, flow, photo, sandbox, tmp_path, monkeypatch, first, others,
):
    """Even of a collection nobody has: the photo is never drawn as if the
    table's other rows were not there. To the owner, to a viewer and on the
    dashboard alike."""
    user, token = alice
    owners = others == "a collection of the owner's"
    other = tiles.raster_collection(user, tmp_path, monkeypatch)["id"] if owners else "imported.survey"
    named = (photo["id"], other) if first == "the photo" else (other, photo["id"])
    saved = tiles.save(sandbox, user, flow, tiles.Output("both", collections=named))
    tiles.pin(client, token, flow, True)

    for route, signed_in in ((_canvas(flow), token), (_canvas(flow), carol[1]), (_dashboard(flow), None)):
        assert _refused(client, sandbox, route, saved, token=signed_in) == (
            422, "one-at-a-time",
            "its rows are of a photo that comes as map tiles and of other images, and a map draws one of them at a "
            "time; keep the rows of one in a node before the map",
        ), (route, signed_in)


@pytest.mark.parametrize("number", [2, 3])
def test_several_photos_are_refused_with_how_many_they_are(client, alice, carol, flow, sandbox, number):
    """For the owner, and for a viewer, who gets each of them alone."""
    user, token = alice
    photos = [_added(user, _source(S.photo_source(id=f"source.example.photo-{place}"))) for place in range(number)]
    for each in photos:
        tiles.add_to_dataflow(client, token, flow, each)
    saved = tiles.save(sandbox, user, flow, tiles.Output("several", collections=tuple(each["id"] for each in photos)))

    for signed_in in (token, carol[1]):
        assert _refused(client, sandbox, _canvas(flow), saved, token=signed_in) == (
            422, "one-at-a-time",
            f"its rows are of {number} photos that come as map tiles, and a map draws one of them at a time; keep the "
            "rows of one in a node before the map",
        ), signed_in


# ── whom a raster collection credits ────────────────────────────────────────

@pytest.mark.parametrize("credit, shown", [
    ("City of Example, 2024", "City of Example, 2024"),
    (None, "Example storage, Curio"),
], ids=["as its source asks", "by its source's name and publisher"])
def test_a_raster_collection_credits_its_source(client, alice, flow, sandbox, tmp_path, monkeypatch, credit, shown):
    user, token = alice
    imagery = tiles.raster_collection(user, tmp_path, monkeypatch)
    source = imagery["collection"]["sourceId"]
    manifest = json.loads((tiles.REPO / "discovery" / source / "manifest.json").read_text(encoding="utf-8"))
    write_source(tmp_path / "discovery", source, S.changed(manifest, credit=credit))
    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(tmp_path / "discovery"))
    saved = tiles.save(sandbox, user, flow, tiles.Output("scenes", collections=(imagery["id"],)))

    assert tiles.link(client, _canvas(flow), saved, token=token)["attribution"] == shown

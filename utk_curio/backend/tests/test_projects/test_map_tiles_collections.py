"""The files of a raster collection as map tiles (``projects/map_tiles.py``).

A node's table names a collection by its id, and its files draw for whoever
may read them: the owner, the editors they invited, through the dataflow that
lists the collection, an account that holds the collection itself, and
everyone who opens the dataflow once a card of its dashboard reads the table.
Reading the table alone is not enough, and one collection its reader may not
read refuses the whole link before a file of any is opened.
"""
import errno
import json
import logging

import pytest

from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage
from utk_curio.backend.app.projects import map_tiles
from utk_curio.backend.tests._support import map_tiles as tiles

#: A collection Curio ships, which every account's Data Catalog lists.
SHIPPED = "data.curio.storage-orthos"

NOT_READABLE = (403, "collection-not-readable",
                "it is in files that only this dataflow's owner and the editors they invited can read")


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
def imagery(client, alice, flow, tmp_path, monkeypatch):
    """A raster collection of alice's own, which the dataflow lists."""
    user, token = alice
    item = tiles.raster_collection(user, tmp_path, monkeypatch)
    tiles.add_to_dataflow(client, token, flow, item)
    return item


@pytest.fixture()
def table(alice, flow, imagery, sandbox):
    """The name of a saved table of that collection's files."""
    return tiles.save(sandbox, alice[0], flow, tiles.Output("scenes", collections=(imagery["id"],)))


def _canvas(project_id: str) -> str:
    return f"/api/projects/{project_id}/map-tiles"


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _refused_link(answer) -> bool:
    return _refusal(answer)[:2] == (403, "link-refused")


def _drawn(client, template: str) -> bytes:
    answer = client.get(tiles.tile_url(template))
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.data


# ── how the sandbox is told of a collection ─────────────────────────────────

def test_a_table_opens_its_collections_as_a_run_reads_them(client, alice, flow, imagery, table, sandbox):
    """The table is opened first and names its collections alone; the files
    are opened the second time, each collection given as a node's run gets
    it, for the account whose store holds it."""
    from utk_curio.backend.app.discovery.application.exec_collections import resolve_collections
    from utk_curio.backend.app.execution.node_exec import resolve_dataset_ids

    user, token = alice

    link = tiles.link(client, _canvas(flow), table, token=token)

    first, second = sandbox.openings
    assert (first.collections, first.indexes, first.opensAs) == (None, None, None)
    ids = [imagery["id"]]
    assert second.collections == resolve_collections(ids, tiles.store_key(user), user=user, dataflow_id=flow)
    assert second.indexes == resolve_dataset_ids(ids, flow, user)
    assert list(second.collections) == list(second.indexes) == ids
    assert second.opensAs == {"account": tiles.store_key(user), "owners": []}
    for field in ("fileName", "part", "savedPath", "session", "account", "visitor", "address"):
        assert getattr(first, field) == getattr(second, field), field
    assert _drawn(client, link["urlTemplate"]) == tiles.picture("scenes")


def test_a_link_credits_the_source_a_collection_was_added_from(client, alice, flow, table, sandbox):
    _user, token = alice

    assert tiles.link(client, _canvas(flow), table, token=token)["attribution"] == "Example storage, Curio"


def test_a_token_names_the_account_and_the_collections_it_reads(client, alice, flow, imagery, table, sandbox):
    user, token = alice

    template = tiles.link(client, _canvas(flow), table, token=token)["urlTemplate"]

    said = tiles.said_by(template)
    assert set(said) == {"k", "b", "z", "d", "u", "c"}
    assert (said["d"], said["u"], said["c"]) == (flow, user.id, {imagery["id"]: tiles.store_key(user)})
    opening = sandbox.openings[-1]
    for secret in (token, table, opening.savedPath, opening.indexes[imagery["id"]]):
        assert secret not in json.dumps(said), secret


# ── who sees the files a table names ────────────────────────────────────────

def test_an_invited_editor_draws_the_collection_the_dataflow_lists(
    client, alice, bob, flow, imagery, table, sandbox,
):
    owner, token = alice
    editor, editors = bob
    tiles.invite(client, token, flow, "bob")

    template = tiles.link(client, _canvas(flow), table, token=editors)["urlTemplate"]

    # The table as bob reads it, the files as the account that holds them.
    assert sandbox.openings[-1].account.split(",")[0] == tiles.store_key(editor)
    assert sandbox.openings[-1].opensAs == {"account": tiles.store_key(owner), "owners": []}
    assert _drawn(client, template) == tiles.picture("scenes")


def test_an_editors_own_collection_beside_the_owners_is_opened_for_both(
    client, alice, bob, flow, imagery, sandbox, tmp_path, monkeypatch,
):
    owner, token = alice
    editor, editors = bob
    tiles.invite(client, token, flow, "bob")
    of_the_editor = tiles.raster_collection(editor, tmp_path, monkeypatch)
    sandbox.made[(editors, "both")] = tiles.Output("both", collections=(of_the_editor["id"], imagery["id"]))

    template = tiles.link(client, _canvas(flow), "both", token=editors)["urlTemplate"]

    assert sandbox.openings[-1].opensAs == {"account": tiles.store_key(owner), "owners": [tiles.store_key(editor)]}
    assert _drawn(client, template) == tiles.picture("both")


def test_someone_who_may_read_the_table_alone_gets_no_imagery(client, carol, flow, table, sandbox):
    _user, carols = carol

    refused = tiles.ask(client, _canvas(flow), table, token=carols)

    assert _refusal(refused) == NOT_READABLE
    assert [opening.collections for opening in sandbox.openings] == [None], "a file of the collection was opened"
    assert sandbox.openings[0].savedPath in sandbox.saved, "the table itself is theirs to read"


def test_one_collection_a_reader_may_not_read_refuses_them_all(
    client, alice, bob, flow, imagery, sandbox, tmp_path, monkeypatch,
):
    owner, token = alice
    _editor, editors = bob
    tiles.invite(client, token, flow, "bob")
    not_listed = tiles.raster_collection(owner, tmp_path, monkeypatch)
    both = tiles.save(sandbox, owner, flow, tiles.Output("both", collections=(imagery["id"], not_listed["id"])))

    refused = tiles.ask(client, _canvas(flow), both, token=editors)

    assert _refusal(refused) == NOT_READABLE
    assert [opening.collections for opening in sandbox.openings] == [None], "a file of a collection was opened"
    assert tiles.ask(client, _canvas(flow), both, token=token).status_code == 200


def test_an_account_that_holds_the_collection_itself_draws_it(client, alice, carol, flow, sandbox):
    user, _token = alice
    reader, carols = carol
    shipped = tiles.save(sandbox, user, flow, tiles.Output("shipped", collections=(SHIPPED,)))

    template = tiles.link(client, _canvas(flow), shipped, token=carols)["urlTemplate"]

    assert sandbox.openings[-1].opensAs == {"account": tiles.store_key(reader), "owners": []}
    assert _drawn(client, template) == tiles.picture("shipped")


def test_a_card_that_reads_the_table_shows_it_to_everyone(
    client, alice, carol, flow, imagery, table, sandbox, monkeypatch,
):
    owner, token = alice
    _user, carols = carol
    clock = tiles.Clock(monkeypatch)
    tiles.pin(client, token, flow, True)

    template = tiles.link(client, _canvas(flow), table, token=carols)["urlTemplate"]

    # The files as the owner reads them, for as long as the card reads the table.
    assert sandbox.openings[-1].opensAs == {"account": tiles.store_key(owner), "owners": []}
    said = tiles.said_by(template)
    assert (said["n"], said["u"], said["c"]) == ("scenes", owner.id, {imagery["id"]: tiles.store_key(owner)}), said
    assert _drawn(client, template) == tiles.picture("scenes")

    tiles.pin(client, token, flow, False)
    clock.now += 30
    assert _refused_link(client.get(tiles.tile_url(template)))
    assert _refusal(tiles.ask(client, _canvas(flow), table, token=carols)) == NOT_READABLE


def test_a_card_that_reads_another_output_shows_nobody_the_table(client, alice, carol, flow, imagery, table, sandbox):
    user, token = alice
    _carol, carols = carol
    aside = tiles.save(sandbox, user, flow, tiles.Output("aside", collections=(imagery["id"],)), node_id="aside")
    tiles.pin(client, token, flow, True)

    assert _refusal(tiles.ask(client, _canvas(flow), aside, token=carols)) == NOT_READABLE
    assert tiles.ask(client, _canvas(flow), table, token=carols).status_code == 200


def test_a_canvas_with_no_dataflow_draws_the_accounts_own_collections_alone(
    client, alice, bob, flow, imagery, sandbox,
):
    _owner, token = alice
    _editor, editors = bob
    tiles.invite(client, token, flow, "bob")
    for signed_in in (token, editors):
        sandbox.made[(signed_in, "scenes")] = tiles.Output("scenes", collections=(imagery["id"],))

    template = tiles.link(client, "/api/map-tiles", "scenes", token=token)["urlTemplate"]
    refused = tiles.ask(client, "/api/map-tiles", "scenes", token=editors)

    assert _drawn(client, template) == tiles.picture("scenes")
    assert _refusal(refused)[:2] == (422, "not-available")
    assert (sandbox.openings[-1].collections, sandbox.openings[-1].indexes) == ({}, {})


def test_the_owner_hears_which_collection_is_not_there(client, alice, flow, sandbox):
    user, token = alice
    gone = tiles.save(sandbox, user, flow, tiles.Output("gone", collections=("imported.survey",)))

    refused = tiles.ask(client, _canvas(flow), gone, token=token)

    assert _refusal(refused) == (
        422, "not-available", "its collection 'imported.survey' is not available in this environment")


def test_a_collection_whose_folder_cannot_be_reached_is_not_read_now(
    client, alice, flow, imagery, table, sandbox, tmp_path, monkeypatch, caplog,
):
    """Its owner, and a page with no sign-in whose card shows the table, hear
    that its source's folder is not mounted, and never where a folder is."""
    _user, token = alice
    tiles.pin(client, token, flow, True)
    pages = ((_canvas(flow), token), (f"/api/projects/{flow}/dashboard/map-tiles", None))
    source = imagery["collection"]["sourceId"]
    manifest = json.loads((tiles.REPO / "discovery" / source / "manifest.json").read_text(encoding="utf-8"))
    manifest["provider"]["root"] = "docs/examples/data/not-mounted"
    (tmp_path / "discovery" / source).mkdir(parents=True)
    (tmp_path / "discovery" / source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with monkeypatch.context() as not_mounted:
        not_mounted.setenv(discovery_storage.ENV_ROOT, str(tmp_path / "discovery"))
        for route, signed_in in pages:
            assert _refusal(tiles.ask(client, route, table, token=signed_in)) == (
                503, "unavailable",
                "its files cannot be read now (Example storage: its folder is not available on this machine)")

    def not_opened(_manifest):
        raise PermissionError(errno.EACCES, "Permission denied", "/mnt/a-folder-of-the-server")

    monkeypatch.setattr(discovery_storage, "storage_root", not_opened)
    caplog.set_level(logging.WARNING, logger=map_tiles.__name__)
    for route, signed_in in pages:
        assert _refusal(tiles.ask(client, route, table, token=signed_in)) == (
            503, "unavailable", "it cannot be read now; try again in a moment")
        assert "/mnt/a-folder-of-the-server" in caplog.text, "the operator is not told either"
        caplog.clear()
    assert [opening.collections for opening in sandbox.openings] == [None] * 4, "a file was opened"


# ── who loses them, within 30 seconds ───────────────────────────────────────

def test_a_removed_editors_tiles_are_refused_within_30_seconds(
    client, alice, bob, flow, table, sandbox, monkeypatch,
):
    _owner, token = alice
    editor, editors = bob
    clock = tiles.Clock(monkeypatch)
    tiles.invite(client, token, flow, "bob")
    of_the_editor = tiles.link(client, _canvas(flow), table, token=editors)["urlTemplate"]
    of_the_owner = tiles.link(client, _canvas(flow), table, token=token)["urlTemplate"]
    assert _drawn(client, of_the_editor) == _drawn(client, of_the_owner)

    removed = client.delete(f"/api/projects/{flow}/editors/{editor.id}", headers=tiles.auth(token))
    assert removed.status_code == 200, removed.get_data(as_text=True)
    clock.now += 30

    assert _refused_link(client.get(tiles.tile_url(of_the_editor)))
    assert _drawn(client, of_the_owner)
    assert _refusal(tiles.ask(client, _canvas(flow), table, token=editors)) == NOT_READABLE


def test_a_collection_taken_off_the_dataflow_stops_drawing_for_its_editors(
    client, alice, bob, flow, imagery, table, sandbox, monkeypatch,
):
    _owner, token = alice
    _editor, editors = bob
    clock = tiles.Clock(monkeypatch)
    tiles.invite(client, token, flow, "bob")
    # Another dataflow lists it too: the last one to let it go deletes it.
    tiles.add_to_dataflow(client, token, tiles.dataflow(client, token), imagery)
    of_the_editor = tiles.link(client, _canvas(flow), table, token=editors)["urlTemplate"]
    of_the_owner = tiles.link(client, _canvas(flow), table, token=token)["urlTemplate"]
    assert _drawn(client, of_the_editor) == _drawn(client, of_the_owner)

    taken = client.delete(f"/api/dataflows/{flow}/datasets/{imagery['id']}", headers=tiles.auth(token))
    assert taken.status_code == 200, taken.get_data(as_text=True)
    clock.now += 30

    assert _refused_link(client.get(tiles.tile_url(of_the_editor)))
    assert _drawn(client, of_the_owner)


def test_a_deleted_collection_draws_for_nobody(client, alice, flow, imagery, table, sandbox, monkeypatch):
    _owner, token = alice
    clock = tiles.Clock(monkeypatch)
    template = tiles.link(client, _canvas(flow), table, token=token)["urlTemplate"]
    assert _drawn(client, template)

    deleted = client.delete(f"/api/datasets/{imagery['id']}", headers=tiles.auth(token))
    assert deleted.status_code in (200, 204), deleted.get_data(as_text=True)
    clock.now += 30

    assert _refused_link(client.get(tiles.tile_url(template)))


def test_a_lookup_that_fails_loses_nobody_their_collection(client, alice, bob, flow, table, sandbox, monkeypatch):
    """A map asks no more for a tile it was refused, and again for one that
    failed. So while the database is busy a tile fails, and the next one
    draws; and nobody who asks for a link hears that the files are not
    theirs."""
    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    def busy(*_args, **_kwargs):
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))

    _owner, token = alice
    _editor, editors = bob
    clock = tiles.Clock(monkeypatch)
    tiles.invite(client, token, flow, "bob")
    links = {each: tiles.link(client, _canvas(flow), table, token=each)["urlTemplate"] for each in (token, editors)}
    assert [_drawn(client, template) for template in links.values()] == [tiles.picture("scenes")] * 2
    clock.now += 30
    opened, drawn = len(sandbox.openings), len(sandbox.tiles)

    with monkeypatch.context() as while_busy:
        for lookup in ("get_dataset", "listed_from_the_owners_store"):
            while_busy.setattr(DatasetCatalogService, lookup, busy)
        for signed_in, template in links.items():
            failed = client.get(tiles.tile_url(template))
            assert (failed.status_code, failed.headers.getlist("Cache-Control")) == (500, ["no-store"])
            assert tiles.ask(client, _canvas(flow), table, token=signed_in).status_code == 500
    assert [opening.collections for opening in sandbox.openings[opened:]] == [None, None]
    assert len(sandbox.tiles) == drawn

    assert [_drawn(client, template) for template in links.values()] == [tiles.picture("scenes")] * 2


def test_a_link_draws_a_collection_from_the_store_it_was_opened_from(client, alice, flow, imagery, table, sandbox):
    """An id may name another account's collection than the one the source
    was opened from: its tiles are not that one's."""
    _owner, token = alice
    template = tiles.link(client, _canvas(flow), table, token=token)["urlTemplate"]
    said = tiles.said_by(template)
    assert _drawn(client, template)

    again = template.replace(tiles.token_of(template), map_tiles._signer().dumps(said))
    of_another_store = map_tiles._signer().dumps({**said, "c": {imagery["id"]: "another-store"}})

    assert _drawn(client, again) == tiles.picture("scenes")
    assert _refused_link(client.get(tiles.tile_url(template.replace(tiles.token_of(template), of_another_store))))

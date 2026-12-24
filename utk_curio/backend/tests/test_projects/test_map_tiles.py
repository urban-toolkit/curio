"""A raster on a canvas as map tiles (``projects/map_tiles.py``): who gets a
link to it, what the link's token says, and what each tile of it answers.

A link opens an output as ``/raster`` opens it for the same page and the same
person. Its token has a salt of its own, names the one path it opens, and
says no sign-in, no read session and no output's name. Its tiles need no
sign-in, so whoever holds a link sees what it draws: each tile asks again,
30 seconds after the last time, whether whoever the link was made for may
still read it.

The files of a raster collection are ``test_map_tiles_collections.py``'s, a
dashboard's cards ``test_map_tiles_dashboard.py``'s, hosted guests
``test_map_tiles_guests.py``'s and the logs ``test_map_tiles_logs.py``'s.
"""
import json
import re
import threading
import time
from collections import Counter

import pytest
import requests

from utk_curio.backend.app.projects import map_tiles
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.common import map_tiles as grid
from utk_curio.common.kept_sessions import SESSION_HEADER

CORS = "Access-Control-Allow-Origin"


@pytest.fixture()
def sandbox(app, monkeypatch):
    return tiles.stand_in(monkeypatch)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token


@pytest.fixture()
def flow(client, alice):
    """The id of alice's dataflow."""
    return tiles.dataflow(client, alice[1])


def _canvas(project_id: str) -> str:
    return f"/api/projects/{project_id}/map-tiles"


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _refused_link(answer) -> bool:
    return _refusal(answer)[:2] == (403, "link-refused")


# ── a link, and the tiles behind it ─────────────────────────────────────────

def test_a_link_says_where_its_tiles_are_and_what_they_cover(client, alice, flow, sandbox):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")

    link = tiles.link(client, _canvas(flow), "flood", token=token, part=2)

    template = link.pop("urlTemplate")
    assert link == {
        "bounds": tiles.DEGREES, "minZoom": 3, "maxZoom": 15, "tileSize": 256,
        "attribution": "A city, 2024", "expiresIn": 8 * 60 * 60,
    }
    assert template == f"/api/projects/{flow}/map-tiles/{{z}}/{{x}}/{{y}}?t={tiles.token_of(template)}"

    (opening,) = sandbox.openings
    assert (opening.fileName, opening.part, opening.savedPath) == ("flood", 2, None)
    assert (opening.collections, opening.indexes, opening.opensAs, opening.visitor) == (None, None, None, False)
    assert re.fullmatch("[0-9a-f]{64}", opening.address), opening.address


def test_a_tile_needs_no_sign_in_and_comes_by_its_sources_key(client, alice, flow, sandbox):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    template = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]

    drawn = client.get(tiles.tile_url(template))

    assert (drawn.status_code, drawn.mimetype, drawn.data) == (200, "image/webp", tiles.picture("flood"))
    (asked,) = sandbox.tiles
    assert asked.place == tiles.INSIDE
    assert asked.key == tiles.said_by(template)["k"]
    assert asked.address == sandbox.openings[0].address, "one address counts as two"
    # The sandbox gets neither the reader nor a key where its log would write it.
    assert asked.visitor is None and asked.key not in asked.url
    assert SESSION_HEADER not in asked.headers and tiles.ACCOUNT_HEADER not in asked.headers


@pytest.mark.parametrize("where", tiles.OUTSIDE)
def test_a_tile_that_shows_nothing_is_empty_and_asks_the_sandbox_nothing(client, alice, flow, sandbox, where):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    template = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]

    empty = client.get(tiles.tile_url(template, tiles.OUTSIDE[where]))

    assert (empty.status_code, empty.mimetype, empty.data) == (200, "image/webp", grid.EMPTY_TILE)
    assert sandbox.tiles == []


@pytest.mark.parametrize("place", ["a/1/1", "1.5/0/0", "-1/0/0", "1e3/0/0", "3/\u00b2/1", "3/1/" + "9" * 10])
def test_what_names_no_tile_is_refused(client, alice, flow, sandbox, place):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    template = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]

    refused = client.get(template.replace("{z}/{x}/{y}", place))

    assert _refusal(refused)[:2] == (400, "bad-request")
    # A link that opens nothing says no more than that, whatever it asks.
    assert _refused_link(client.get(f"{_canvas(flow)}/{place}?t=nothing"))
    assert sandbox.tiles == []


def test_a_browser_keeps_a_tile_while_its_link_opens_and_no_longer(client, alice, flow, sandbox, monkeypatch):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    life = map_tiles.LINK_TTL_SECONDS

    fresh = client.get(tiles.tile_url(_signed(client, flow, token, monkeypatch, ago=0)))
    nearly_over = client.get(tiles.tile_url(_signed(client, flow, token, monkeypatch, ago=life - 100)))
    over = client.get(tiles.tile_url(_signed(client, flow, token, monkeypatch, ago=life + 5)))

    assert life - 60 <= _kept_for(fresh) <= life
    assert 40 <= _kept_for(nearly_over) <= 100
    assert _refused_link(over)
    assert over.headers["Cache-Control"] == "no-store"


def _signed(client, flow, token, monkeypatch, *, ago: int) -> str:
    """The template of a link to ``flood`` given *ago* seconds before now."""
    from itsdangerous import TimestampSigner

    with monkeypatch.context() as earlier:
        earlier.setattr(TimestampSigner, "get_timestamp", lambda _self: int(time.time()) - ago)
        return tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]


def _kept_for(drawn) -> int:
    assert drawn.status_code == 200, drawn.get_data(as_text=True)
    return int(re.fullmatch(r"private, max-age=(\d+)", drawn.headers["Cache-Control"]).group(1))


# ── a source that is not ready, or not there ────────────────────────────────

def test_a_source_being_prepared_is_a_202_until_its_link_is_given(client, alice, flow, sandbox):
    _user, token = alice
    source = sandbox.made[(token, "ortho")] = tiles.Output("ortho", state="preparing")

    for _again in range(2):
        waiting = tiles.ask(client, _canvas(flow), "ortho", token=token)
        assert (waiting.status_code, waiting.get_json()) == (202, {"state": "preparing"})
    source.state = "ready"

    assert client.get(tiles.tile_url(tiles.link(client, _canvas(flow), "ortho", token=token)["urlTemplate"])).data == (
        tiles.picture("ortho"))


@pytest.mark.parametrize("refusal", [
    (422, "rotated", "it is turned against the map's axes"),
    (503, "too-slow", "it could not be read in time; try again in a moment"),
])
def test_what_the_sandbox_refuses_to_open_is_refused_in_its_words(client, alice, flow, sandbox, refusal):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood", refusal=refusal)

    assert _refusal(tiles.ask(client, _canvas(flow), "flood", token=token)) == refusal


@pytest.mark.parametrize("answer", [
    requests.ConnectionError("refused"),
    requests.ReadTimeout("too long"),
    tiles.Reply(401, {"error": "unauthorized"}),
    tiles.Reply(500, content=b"<html>a server's own page</html>", kind="text/html"),
    tiles.Reply(500, {"error": "Internal Server Error"}),
    tiles.Reply(200, content=b"", kind="text/html"),
    tiles.Reply(200, {"state": "another state"}),
    tiles.Reply(200, ["ready"]),
], ids=["no answer", "no answer in time", "a secret it refuses", "a page", "a failure", "nothing", "an unknown state",
        "a list"])
def test_a_sandbox_that_cannot_say_is_asked_again_later(client, alice, flow, sandbox, answer):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    sandbox.answers = [answer]

    refused = tiles.ask(client, _canvas(flow), "flood", token=token)

    assert _refusal(refused) == (503, "unavailable", "it cannot be read now; try again in a moment")
    assert tiles.link(client, _canvas(flow), "flood", token=token)


def test_a_tile_the_sandbox_refuses_is_refused_in_its_words(client, alice, flow, sandbox):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])

    sandbox.answers = [tiles.refused(503, "too-busy", "too many of its map tiles are being drawn"),
                       tiles.refused(404, "gone", "it is not there any more"),
                       requests.ConnectionError("refused")]

    assert _refusal(client.get(url)) == (503, "too-busy", "too many of its map tiles are being drawn")
    assert _refusal(client.get(url)) == (404, "gone", "it is not there any more")
    assert _refusal(client.get(url)) == (503, "unavailable", "it cannot be read now; try again in a moment")
    assert client.get(url).status_code == 200


@pytest.mark.parametrize("body", [
    b"", b"not json", b"[]", b"{}", b'{"fileName": ""}', b'{"fileName": 7}', b'{"fileName": ["flood"]}',
    b'{"fileName": "flood", "part": "2"}', b'{"fileName": "flood", "part": -1}', b'{"fileName": "flood", "part": 1.5}',
    b'{"fileName": "flood", "part": true}', b'{"fileName": "flood", "namedBy": 7}',
    b'{"fileName": "flood", "namedBy": ""}',
])
def test_a_page_that_names_no_output_is_refused(client, alice, flow, sandbox, body):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")

    for route in (_canvas(flow), "/api/map-tiles", f"/api/projects/{flow}/dashboard/map-tiles"):
        assert _refusal(client.post(route, data=body, headers=tiles.auth(token)))[:2] == (400, "bad-request"), route
    assert sandbox.openings == []


# ── who gets a link: as /raster reads for them, and nobody else ─────────────

def test_a_canvas_gives_no_link_without_a_sign_in(client, alice, flow, sandbox):
    user, _token = alice
    name = tiles.save(sandbox, user, flow, tiles.Output("flood"))

    for route in (_canvas(flow), "/api/map-tiles"):
        for token in (None, "a-token-of-nobodys"):
            assert tiles.ask(client, route, name, token=token).status_code == 401, (route, token)
    assert sandbox.openings == []


def test_a_canvas_opens_an_output_as_its_other_reads_do(client, db, alice, flow, sandbox):
    """The owner, an invited editor and someone else who opens the dataflow:
    each output, live, kept by a run of the owner's or the editor's, made with
    a saved key of theirs, or saved, is opened in the session, from the file
    and for the account ``/raster`` reads it for."""
    user, token = alice
    bob, bobs = tiles.account(db, "bob")
    _carol, carols = tiles.account(db, "carol")
    tiles.invite(client, token, flow, "bob")
    saved = tiles.save(sandbox, user, flow, tiles.Output("saved"))
    for live in (token, bobs, carols):
        sandbox.made[(live, "live")] = tiles.Output("live")
    by_bob = kept.account_private(bob.id)
    tiles.keep(sandbox, flow, tiles.Output("by-alice"), made_by=kept.MADE_BY_OWNER)
    tiles.keep(sandbox, flow, tiles.Output("by-bob"), made_by=by_bob)
    tiles.keep(sandbox, flow, tiles.Output("alices-key"), made_by=kept.MADE_BY_OWNER, private_to=kept.OWNER_ONLY)
    tiles.keep(sandbox, flow, tiles.Output("bobs-key"), made_by=by_bob, private_to=by_bob)

    everyones = ("live", "by-alice", "by-bob", saved)
    for who, names in (
        (token, (*everyones, "alices-key")), (bobs, (*everyones, "bobs-key")), (carols, everyones),
    ):
        for name in names:
            assert tiles.ask(client, _canvas(flow), name, token=who).status_code == 200, (who, name)
            client.get(f"/api/projects/{flow}/outputs/raster?fileName={name}", headers=tiles.auth(who))
            opening, read = sandbox.openings[-1], sandbox.reads[-1]
            assert read.url.endswith("/raster") and read.params["fileName"] == name
            assert (opening.session, opening.account) == (read.session, read.account), (who, name)
            assert opening.savedPath == read.params.get("savedPath"), (who, name)
            assert (opening.savedPath is not None) == (name == saved)


def test_nobody_gets_a_link_to_an_output_that_is_another_persons_alone(client, db, alice, flow, sandbox):
    """One a run left on that person's canvas, and a result a saved key of
    theirs made."""
    _user, token = alice
    bob, bobs = tiles.account(db, "bob")
    _carol, carols = tiles.account(db, "carol")
    tiles.invite(client, token, flow, "bob")
    sandbox.made[(token, "live")] = tiles.Output("live")
    by_bob = kept.account_private(bob.id)
    alices_key = tiles.keep(
        sandbox, flow, tiles.Output("alices-key"), made_by=kept.MADE_BY_OWNER, private_to=kept.OWNER_ONLY)
    bobs_key = tiles.keep(sandbox, flow, tiles.Output("bobs-key"), made_by=by_bob, private_to=by_bob)

    for name, session, whose, others in (
        ("live", token, token, (bobs, carols)), ("alices-key", alices_key, token, (bobs, carols)),
        ("bobs-key", bobs_key, bobs, (token, carols)),
    ):
        assert tiles.ask(client, _canvas(flow), name, token=whose).status_code == 200, name
        assert sandbox.openings[-1].session == session
        for route in (_canvas(flow), "/api/map-tiles"):
            for another in others:
                refused = tiles.ask(client, route, name, token=another)
                assert _refusal(refused) == (404, "not-found", tiles.NOT_THERE), (route, another, name)
                assert sandbox.openings[-1].session == another


def test_a_name_the_dataflow_did_not_save_reaches_no_file(client, db, alice, flow, sandbox):
    """Neither an invented name nor one another dataflow saved, a copy of the
    one that saved it among them, names a file to the sandbox."""
    user, token = alice
    bob, bobs = tiles.account(db, "bob")
    saved = tiles.save(sandbox, user, flow, tiles.Output("flood"))
    another, bobs_copy = tiles.dataflow(client, token), tiles.dataflow(client, bobs)
    (path,) = sandbox.saved

    for project_id, who, names in (
        (flow, token, ("no-such-output", f"../{saved}", f"{flow}/{saved}", path)),
        (another, token, (saved,)),
        (bobs_copy, bobs, (saved,)),
    ):
        for name in names:
            assert _refusal(tiles.ask(client, _canvas(project_id), name, token=who))[:2] == (404, "not-found"), name
            assert sandbox.openings[-1].savedPath is None, name
    assert tiles.ask(client, _canvas(flow), saved, token=bobs).status_code == 200, "anyone who opens it reads it"


def test_a_dataflow_that_is_not_there_gives_no_link(client, alice, sandbox):
    _user, token = alice

    refused = tiles.ask(client, _canvas("no-such-dataflow"), "flood", token=token)

    assert _refusal(refused) == (404, "not-found", "its dataflow is not there any more")
    assert sandbox.openings == []


def test_a_canvas_with_no_dataflow_opens_an_output_as_raster_does(client, alice, flow, sandbox):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    tiles.keep(sandbox, flow, tiles.Output("kept"), made_by="owner", private_to=kept.OWNER_ONLY)

    for name in ("flood", "kept"):
        template = tiles.link(client, "/api/map-tiles", name, token=token)["urlTemplate"]
        client.get(f"/raster?fileName={name}", headers=tiles.auth(token))
        opening, read = sandbox.openings[-1], sandbox.reads[-1]
        assert read.url.endswith("/raster")
        assert (opening.session, opening.account, opening.savedPath) == (read.session, read.account, None)
        assert template == f"/api/map-tiles/{{z}}/{{x}}/{{y}}?t={tiles.token_of(template)}"
        assert client.get(tiles.tile_url(template)).data == tiles.picture(name)


# ── what a token says, and the one path it opens ────────────────────────────

def test_a_token_says_no_sign_in_no_session_and_no_name(client, alice, flow, sandbox):
    user, token = alice
    session = tiles.keep(sandbox, flow, tiles.Output("kept-output"), made_by="owner", private_to=kept.OWNER_ONLY)
    sandbox.made[(token, "live-output")] = tiles.Output("live-output")
    saved = tiles.save(sandbox, user, flow, tiles.Output("saved-output"))
    (path,) = sandbox.saved

    for name in ("live-output", "kept-output", saved):
        template = tiles.link(client, _canvas(flow), name, token=token)["urlTemplate"]
        said = tiles.said_by(template)
        assert set(said) == {"k", "b", "z", "d"} and said["d"] == flow, said
        for secret in (token, session, name, path):
            assert secret not in json.dumps(said) and secret not in template, (name, secret)
    assert set(tiles.said_by(tiles.link(client, "/api/map-tiles", "live-output", token=token)["urlTemplate"])) == {
        "k", "b", "z"}


def test_a_token_opens_the_path_of_its_dataflow_alone(client, alice, flow, sandbox):
    _user, token = alice
    another = tiles.dataflow(client, token)
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    of_a_dataflow = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]
    of_none = tiles.link(client, "/api/map-tiles", "flood", token=token)["urlTemplate"]
    place = "/".join(str(number) for number in tiles.INSIDE)

    for template, path, opens in (
        (of_a_dataflow, _canvas(flow), True), (of_a_dataflow, _canvas(another), False),
        (of_a_dataflow, "/api/map-tiles", False),
        (of_none, "/api/map-tiles", True), (of_none, _canvas(flow), False),
    ):
        asked = len(sandbox.tiles)
        answer = client.get(f"{path}/{place}?t={tiles.token_of(template)}")
        assert (answer.status_code == 200) == opens, (path, answer.status_code)
        assert opens or _refused_link(answer), path
        assert len(sandbox.tiles) == asked + opens


def test_a_media_links_token_opens_no_tile_and_a_tiles_token_no_file(client, alice, flow, sandbox):
    """Nor does what one says open the other, signed as the other kind of
    link is: the salt alone tells them apart."""
    from utk_curio.backend.app.common import signed_links
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound

    user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])
    of_a_tile, of_media = tiles.token_of(url), media.sign(user.id, tiles.store_key(user), "a-collection", "a-file")
    as_media = signed_links.serializer(media._LINK_SALT).dumps(tiles.said_by(url))
    as_a_tile = signed_links.serializer(map_tiles._LINK_SALT).dumps(tiles.said_by(f"?t={of_media}"))

    assert media.verify(of_media)
    for another in (of_media, as_media):
        assert _refused_link(client.get(url.replace(of_a_tile, another)))
    for another in (of_a_tile, as_a_tile):
        assert client.get(f"/api/media/{another}").status_code == 404
        with pytest.raises(ResourceNotFound):
            media.verify(another)
    assert sandbox.tiles == []
    assert client.get(url).status_code == 200


def test_a_token_that_was_changed_opens_nothing(client, alice, flow, sandbox):
    from utk_curio.backend.app.common import signed_links

    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])
    given = tiles.token_of(url)
    claims, signed_at, signature = given.rsplit(".", 2)

    def edited(piece: str) -> str:
        middle = len(piece) // 2
        return f"{piece[:middle]}{'A' if piece[middle] != 'A' else 'B'}{piece[middle + 1:]}"

    another_shape = signed_links.serializer(map_tiles._LINK_SALT).dumps(["k", "b", "z"])
    changed = [f"{edited(claims)}.{signed_at}.{signature}", f"{claims}.{edited(signed_at)}.{signature}",
               f"{claims}.{signed_at}.{edited(signature)}", f"{claims}.{signature}", claims, "", another_shape]
    for token in changed:
        assert token != given
        assert _refused_link(client.get(url.replace(given, token))), token
    assert _refused_link(client.get(url.split("?")[0])), "a URL with no token"
    assert sandbox.tiles == []
    assert client.get(url).status_code == 200


# ── access asked again, 30 seconds after the last time ──────────────────────

def test_a_deleted_dataflows_tiles_are_refused_within_30_seconds(client, alice, flow, sandbox, monkeypatch):
    _user, token = alice
    clock = tiles.Clock(monkeypatch)
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])
    assert client.get(url).status_code == 200

    deleted = client.delete(f"/api/projects/{flow}", headers=tiles.auth(token))
    assert deleted.status_code == 204
    clock.now += 29.9
    remembered = client.get(url).status_code
    clock.now += 0.1

    assert _refused_link(client.get(url))
    assert remembered == 200, "a check that is remembered was made again"


@pytest.mark.parametrize("gone", ["their-invitation", "their-account"])
def test_a_removed_editors_link_to_a_raster_of_the_owners_files_is_refused_within_30_seconds(
    client, db, alice, flow, sandbox, monkeypatch, gone,
):
    """A raster that an editor's run left on their canvas alone, and that reads
    other files than its own, may read the owner's, as that run did: its link
    names their account. A link to a result of the dataflow, which is drawn
    for whoever opens it, names no one and goes on, the editor's as the
    owner's, though its check is remembered as the other's is made; so does
    the editor's to a GeoTIFF of theirs, drawn from its own file alone."""
    from utk_curio.backend.app.users.models import UserSession

    user, token = alice
    bob, bobs = tiles.account(db, "bob")
    clock, bobs_id = tiles.Clock(monkeypatch), bob.id
    tiles.invite(client, token, flow, "bob")
    layer = tiles.save(sandbox, user, flow, tiles.Output("layer", one_file=False))
    for live in (tiles.Output("live", one_file=False), tiles.Output("photo")):
        sandbox.made[(bobs, live.name)] = live
    named = (("live", bobs), (layer, token), (layer, bobs), ("photo", bobs))
    templates = [tiles.link(client, _canvas(flow), name, token=who)["urlTemplate"] for name, who in named]
    pictures = [tiles.picture(name) for name in ("live", "layer", "layer", "photo")]
    assert [client.get(tiles.tile_url(template)).data for template in templates] == pictures
    # The owner's files are open to the read of what the editor's run left.
    assert sandbox.openings[0].account == f"{bobs_id},{tiles.store_key(user)}"

    if gone == "their-invitation":
        removed = client.delete(f"/api/projects/{flow}/editors/{bobs_id}", headers=tiles.auth(token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
    else:
        UserSession.query.filter_by(user_id=bobs_id).delete()
        db.session.delete(bob)
        db.session.commit()
    clock.now += 30

    assert _refused_link(client.get(tiles.tile_url(templates[0])))
    assert [client.get(tiles.tile_url(template)).data for template in templates[1:]] == pictures[1:]
    said = tiles.said_by(templates[0])
    assert set(said) == {"k", "b", "z", "d", "u"} and said["u"] == bobs_id, said
    for template in templates[1:]:
        assert set(tiles.said_by(template)) == {"k", "b", "z", "d"}
    if gone == "their-invitation":
        tiles.ask(client, _canvas(flow), "live", token=bobs)
        assert sandbox.openings[-1].account == str(bobs_id), "the owner's files are open to a removed editor's read"


def test_a_lookup_that_fails_refuses_no_editor(client, db, alice, flow, sandbox, monkeypatch):
    """A map asks no more for a tile it was refused. So while the database is
    busy an editor's tile fails, and the next one draws."""
    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.projects import repositories

    def busy(*_args):
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))

    _user, token = alice
    _bob, bobs = tiles.account(db, "bob")
    tiles.invite(client, token, flow, "bob")
    sandbox.made[(bobs, "layer")] = tiles.Output("layer", one_file=False)
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "layer", token=bobs)["urlTemplate"])

    with monkeypatch.context() as while_busy:
        while_busy.setattr(repositories, "editor_row", busy)
        failed = client.get(url)

    assert (failed.status_code, failed.headers.getlist("Cache-Control")) == (500, ["no-store"])
    assert client.get(url).status_code == 200


def test_one_check_answers_a_maps_tiles_for_30_seconds(client, alice, flow, sandbox, monkeypatch):
    _user, token = alice
    clock = tiles.Clock(monkeypatch)
    checked = []
    check = map_tiles._still_reads
    monkeypatch.setattr(map_tiles, "_still_reads", lambda grant: checked.append(grant.dataflow) or check(grant))
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    template = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]
    of_none = tiles.link(client, "/api/map-tiles", "flood", token=token)["urlTemplate"]

    for place in (tiles.INSIDE, *tiles.OUTSIDE.values()):
        assert client.get(tiles.tile_url(template, place)).status_code == 200
    assert checked == [flow]
    assert client.get(tiles.tile_url(of_none)).status_code == 200
    assert checked == [flow, None], "another link's check answered this one"
    clock.now += 30
    assert client.get(tiles.tile_url(template)).status_code == 200
    assert checked == [flow, None, flow]


def test_a_maps_tiles_wait_for_one_check():
    """The first tiles of a map ask together: one of them checks, and the
    others take its answer."""
    checks, asked, second = map_tiles.Checks(), [], threading.Event()

    def check() -> bool:
        asked.append(1)
        if len(asked) > 1:
            second.set()
        # A second check, which would come at once, ends this wait.
        second.wait(0.5)
        return True

    answers = []
    together = [threading.Thread(target=lambda: answers.append(checks.answer(("a link",), check))) for _ in range(4)]
    for thread in together:
        thread.start()
    for thread in together:
        thread.join(timeout=10)

    assert answers == [True] * 4
    assert len(asked) == 1


def test_a_check_that_fails_is_not_remembered(monkeypatch):
    """Nor made again by each tile that waited for it, one after another: they
    are told to try again, and the next tile checks anew."""
    checks, asked, read, told = map_tiles.Checks(), [], [], []
    monkeypatch.setattr(map_tiles, "_clock", lambda: read.append(1) or 1000.0)

    def check() -> bool:
        asked.append(1)
        # Each tile that asks reads the clock once: this fails with all four here.
        end = time.monotonic() + 10
        while len(read) < 4 and time.monotonic() < end:
            time.sleep(0.005)
        raise RuntimeError("the database is busy")

    def tile() -> None:
        try:
            told.append(checks.answer(("a link",), check))
        except map_tiles.Refused as refused:
            told.append((refused.status, refused.code))
        except RuntimeError as error:
            told.append(str(error))

    together = [threading.Thread(target=tile) for _ in range(4)]
    for thread in together:
        thread.start()
    for thread in together:
        thread.join(timeout=20)

    assert Counter(told) == Counter({(503, "unavailable"): 3, "the database is busy": 1})
    assert len(asked) == 1
    assert checks.answer(("a link",), lambda: True) is True


def test_the_checks_remembered_stay_few(monkeypatch):
    monkeypatch.setattr(map_tiles, "MAX_REMEMBERED_CHECKS", 3)
    checks, asked = map_tiles.Checks(), []

    for link in ("a", "b", "c", "d", "d", "b", "a"):
        checks.answer((link,), lambda: asked.append(link) or True)

    assert asked == ["a", "b", "c", "d", "a"], "the oldest goes first, and no other"


# ── the requests of one address ─────────────────────────────────────────────

def test_an_address_past_its_minutes_requests_waits_and_another_is_answered(client, alice, flow, sandbox, monkeypatch):
    _user, token = alice
    clock = tiles.Clock(monkeypatch)
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])
    another = {"REMOTE_ADDR": "198.51.100.7"}

    for _request in range(3000 - 1):
        assert map_tiles._BUDGET.allow("127.0.0.1", clock.now)
    assert client.get(url).status_code == 200
    refused = client.get(url)

    assert _refusal(refused)[:2] == (429, "too-many-requests")
    # A token that opens nothing counts too, and is not even read.
    assert client.get(f"{_canvas(flow)}/1/0/0?t=nothing").status_code == 429
    assert client.get(url, environ_base=another).status_code == 200
    assert len(sandbox.tiles) == 2
    clock.now += 60
    assert client.get(url).status_code == 200


def test_all_addresses_together_have_a_budget_of_their_own(client, alice, flow, sandbox, monkeypatch):
    _user, token = alice
    clock = tiles.Clock(monkeypatch)
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    url = tiles.tile_url(tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"])

    for number in range(10):
        for _request in range(3000):
            assert map_tiles._BUDGET.allow(f"198.51.100.{number}", clock.now)

    assert client.get(url).status_code == 429
    clock.now += 1
    assert client.get(url).status_code == 200


# ── what a map reads of every answer ────────────────────────────────────────

def test_every_answer_has_one_cors_header_and_no_error_is_kept(client, alice, flow, sandbox, monkeypatch):
    """A map sends no sign-in and reads a status only behind the header: a
    403 it cannot read it asks again for as long as the tile is in view, and
    with two of them the browser hides every tile."""
    _user, token = alice
    clock = tiles.Clock(monkeypatch)
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    template = tiles.link(client, _canvas(flow), "flood", token=token)["urlTemplate"]
    url = tiles.tile_url(template)

    def heard(address, expected):
        answer = client.get(address)
        assert answer.status_code == expected, (address.split("?")[0], answer.status_code)
        assert answer.headers.getlist(CORS) == ["*"], expected
        assert (answer.headers.getlist("Cache-Control") == ["no-store"]) == (expected != 200), expected

    heard(url, 200)
    heard(tiles.tile_url(template, tiles.OUTSIDE["beside it"]), 200)
    heard(template.replace("{z}/{x}/{y}", "a/b/c"), 400)
    heard(url + "x", 403)
    for status, code in ((404, "gone"), (422, "failed"), (503, "too-busy")):
        sandbox.answers = [tiles.refused(status, code, "why")]
        heard(url, status)
    sandbox.answers = [requests.ConnectionError("refused")]
    heard(url, 503)
    sandbox.answers = [RuntimeError("a failure nothing expected")]
    heard(url, 500)
    for _request in range(3000):
        map_tiles._BUDGET.allow("127.0.0.1", clock.now)
    heard(url, 429)


def test_every_answer_to_a_page_that_asks_for_a_link_has_one_cors_header(client, alice, flow, sandbox):
    _user, token = alice
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    sandbox.made[(token, "ortho")] = tiles.Output("ortho", state="preparing")
    sandbox.made[(token, "turned")] = tiles.Output("turned", refusal=(422, "rotated", "it is turned"))

    for name, sign_in, expected in (
        ("flood", token, 200), ("ortho", token, 202), ("", token, 400), ("flood", None, 401),
        ("no-such-output", token, 404), ("turned", token, 422),
    ):
        answer = tiles.ask(client, _canvas(flow), name, token=sign_in)
        assert answer.status_code == expected, (name, answer.status_code)
        assert answer.headers.getlist(CORS) == ["*"], expected

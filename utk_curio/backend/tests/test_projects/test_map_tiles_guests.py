"""A hosted guest's map tiles are their own (``projects/map_tiles.py``).

Every guest of a Curio started with ``--deploy`` signs in to one account,
which owns the examples, and works on a copy of an example of their own
(``projects/visitor_copies.py``). An account cannot tell two guests apart, so
a guest's link is on the path of their own copy, opens what their own sign-in
reads, and names the guest by a digest of it, never the sign-in: a collection
another guest added is not found.
"""
import json

import pytest

from utk_curio.backend import config
from utk_curio.backend.app.projects import map_tiles, visitor_copies
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import VISITOR_A, VISITOR_B

PLACE = "/".join(str(number) for number in tiles.INSIDE)


@pytest.fixture()
def sandbox(app, monkeypatch):
    return tiles.stand_in(monkeypatch)


@pytest.fixture()
def guest(db):
    """The one account of every guest, with the sign-ins of two of them."""
    from utk_curio.backend.app.users.models import User, UserSession

    shared = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(shared)
    db.session.flush()
    for token in (VISITOR_A, VISITOR_B):
        db.session.add(UserSession(user_id=shared.id, token=token))
    db.session.commit()
    return shared


@pytest.fixture()
def example(client, guest, monkeypatch):
    """The id of an example the account owns, saved with sign-in off; the
    guests come with it on."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    project_id = tiles.dataflow(client, VISITOR_A, name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    return project_id


@pytest.fixture()
def of_the_example(client, guest, example, tmp_path, monkeypatch):
    """A raster collection of the account's that the example lists, which no
    guest added."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    item = tiles.raster_collection(guest, tmp_path, monkeypatch)
    tiles.add_to_dataflow(client, VISITOR_A, example, item)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    assert not visitor_copies.added_by(item["id"])
    return item


@pytest.fixture()
def of_guest_a(guest, example, tmp_path, monkeypatch):
    """A raster collection guest A added."""
    with visitor_copies.serving(VISITOR_A):
        item = tiles.raster_collection(guest, tmp_path, monkeypatch)
    assert visitor_copies.added_by(item["id"]) == visitor_copies.visitor_of(VISITOR_A)
    return item


def _canvas(project_id: str) -> str:
    return f"/api/projects/{project_id}/map-tiles"


def _dashboard(project_id: str) -> str:
    return f"/api/projects/{project_id}/dashboard/map-tiles"


def _own(token: str, example: str) -> str:
    """The id of the copy the guest signed in as *token* has of *example*."""
    return visitor_copies.copy_id(token, example)


def _copy_made(guest, token: str, example: str) -> str:
    own = visitor_copies.for_request(guest, example, sign_in=token)
    assert own == _own(token, example)
    return own


def _path_of(template: str) -> str:
    return template.split("/{z}", 1)[0]


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _refused_link(answer) -> bool:
    return _refusal(answer)[:2] == (403, "link-refused")


# ── a guest's canvas ────────────────────────────────────────────────────────

def test_a_guests_output_draws_for_them_and_is_not_there_for_another(client, guest, example, sandbox):
    """What a play of theirs left live, and what one kept on their copy."""
    own = _copy_made(guest, VISITOR_A, example)
    sandbox.made[(VISITOR_A, "live")] = tiles.Output("live")
    session = tiles.keep(sandbox, own, tiles.Output("kept"), made_by="owner", private_to=kept.OWNER_ONLY)

    for name, opened_in in (("live", VISITOR_A), ("kept", session)):
        template = tiles.link(client, _canvas(example), name, token=VISITOR_A)["urlTemplate"]
        client.get(f"/api/projects/{example}/outputs/raster?fileName={name}", headers=tiles.auth(VISITOR_A))
        opening, read = sandbox.openings[-1], sandbox.reads[-1]
        assert (opening.session, opening.visitor) == (opened_in, True)
        assert (opening.session, opening.account) == (read.session, read.account)
        assert _path_of(template) == _canvas(own)
        assert client.get(tiles.tile_url(template)).data == tiles.picture(name)
        assert sandbox.tiles[-1].visitor == "1"
        assert VISITOR_A not in template and VISITOR_A not in json.dumps(tiles.said_by(template))

        for route in (_canvas(example), _canvas(own), "/api/map-tiles"):
            refused = tiles.ask(client, route, name, token=VISITOR_B)
            assert _refusal(refused)[:2] == (404, "not-found"), (route, name)
            assert sandbox.openings[-1].session not in (VISITOR_A, session), (route, name)


def test_a_guests_token_opens_nothing_under_another_guests_copy(client, guest, example, sandbox):
    sandbox.made[(VISITOR_A, "live")] = tiles.Output("live")
    template = tiles.link(client, _canvas(example), "live", token=VISITOR_A)["urlTemplate"]
    another = _copy_made(guest, VISITOR_B, example)

    for path in (_canvas(another), _canvas(example), "/api/map-tiles"):
        assert _refused_link(client.get(f"{path}/{PLACE}?t={tiles.token_of(template)}")), path
    assert sandbox.tiles == []
    assert client.get(f"{_canvas(_own(VISITOR_A, example))}/{PLACE}?t={tiles.token_of(template)}").status_code == 200


def test_a_guests_link_lasts_while_what_it_was_given_on_is_there(client, guest, example, sandbox, monkeypatch):
    """Given before the guest has a copy, on the example; and after, on the
    copy, which goes when the server starts again."""
    clock = tiles.Clock(monkeypatch)
    sandbox.made[(VISITOR_A, "live")] = tiles.Output("live")

    before = tiles.link(client, _canvas(example), "live", token=VISITOR_A)["urlTemplate"]
    _copy_made(guest, VISITOR_A, example)
    after = tiles.link(client, _canvas(example), "live", token=VISITOR_A)["urlTemplate"]
    assert _path_of(before) == _path_of(after)
    before, after = tiles.tile_url(before), tiles.tile_url(after)
    assert [client.get(url).status_code for url in (before, after)] == [200, 200]

    visitor_copies.drop_all()
    clock.now += 30
    assert client.get(before).status_code == 200
    assert _refused_link(client.get(after))

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    deleted = client.delete(f"/api/projects/{example}", headers=tiles.auth(VISITOR_A))
    assert deleted.status_code == 204
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    clock.now += 30
    assert _refused_link(client.get(before))


def test_a_guest_draws_what_the_example_ships(client, guest, example, sandbox):
    saved = tiles.save(sandbox, guest, example, tiles.Output("shipped"))
    (path,) = sandbox.saved

    for token in (VISITOR_A, VISITOR_B):
        template = tiles.link(client, _canvas(example), saved, token=token)["urlTemplate"]
        assert sandbox.openings[-1].savedPath == path
        assert _path_of(template) == _canvas(_own(token, example))
        assert client.get(tiles.tile_url(template)).data == tiles.picture("shipped")


def test_a_collection_the_example_ships_draws_for_every_guest(
    client, guest, example, of_the_example, sandbox, monkeypatch,
):
    """On their canvas and on its dashboard, where a page with no sign-in
    draws it too, before a guest has a copy of the example and after."""
    clock = tiles.Clock(monkeypatch)
    saved = tiles.save(sandbox, guest, example, tiles.Output("shipped", collections=(of_the_example["id"],)))
    pages = ((_canvas(example), VISITOR_A), (_canvas(example), VISITOR_B), (_dashboard(example), VISITOR_A),
             (_dashboard(example), None))

    links = [tiles.link(client, route, saved, token=token)["urlTemplate"] for route, token in pages]
    _copy_made(guest, VISITOR_A, example)
    links += [tiles.link(client, route, saved, token=token)["urlTemplate"] for route, token in pages]

    named = [list(opening.collections) for opening in sandbox.openings if opening.collections is not None]
    assert named == [[of_the_example["id"]]] * len(links)
    for _time in range(2):
        for template in links:
            assert client.get(tiles.tile_url(template)).data == tiles.picture("shipped"), _path_of(template)
        clock.now += 30


def test_a_guests_own_new_dataflow_draws_for_them_alone(client, guest, example, sandbox):
    created = client.post("/api/projects", headers=tiles.auth(VISITOR_A), data=json.dumps({
        "name": "Mine", "outputs": [], "spec": {"dataflow": {"name": "Mine", "nodes": [
            {"id": "scenes", "type": "curio.builtin/python-computation", "x": 0, "y": 0},
            {"id": "map", "type": "curio.builtin/vis-simple", "x": 300, "y": 0, "dashboardPinned": True},
        ], "edges": [{"id": "scenes-map", "source": "scenes", "target": "map"}]}},
    }))
    assert created.status_code == 201, created.get_data(as_text=True)
    mine = created.get_json()["id"]
    assert visitor_copies.is_new(mine)
    tiles.keep(sandbox, mine, tiles.Output("played"), made_by="owner", private_to=kept.OWNER_ONLY)
    tiles.keep(sandbox, mine, tiles.Output("shown"))

    for route, name in ((_canvas(mine), "played"), (_dashboard(mine), "shown")):
        template = tiles.link(client, route, name, token=VISITOR_A)["urlTemplate"]
        assert _path_of(template) == _canvas(mine)
        assert client.get(tiles.tile_url(template)).data == tiles.picture(name)
        opened = len(sandbox.openings)
        assert _refusal(tiles.ask(client, route, name, token=VISITOR_B))[:2] == (404, "not-found")
        assert len(sandbox.openings) == opened
    assert tiles.ask(client, _dashboard(mine), "shown").status_code == 404, "a page with no sign-in"


# ── a collection a guest added ──────────────────────────────────────────────

def test_a_collection_a_guest_added_draws_for_them_alone(client, guest, example, of_guest_a, sandbox, monkeypatch):
    clock = tiles.Clock(monkeypatch)
    for token in (VISITOR_A, VISITOR_B):
        sandbox.made[(token, f"table-of-{token}")] = tiles.Output(f"table-of-{token}", collections=(of_guest_a["id"],))

    template = tiles.link(client, _canvas(example), f"table-of-{VISITOR_A}", token=VISITOR_A)["urlTemplate"]

    assert list(sandbox.openings[-1].collections) == list(sandbox.openings[-1].indexes) == [of_guest_a["id"]]
    said = tiles.said_by(template)
    assert (said["g"], list(said["c"])) == (visitor_copies.visitor_of(VISITOR_A), [of_guest_a["id"]])
    assert VISITOR_A not in json.dumps(said)
    # Its tiles are read as the guest the token names, whoever asks for them.
    for headers in ({}, tiles.auth(VISITOR_B), tiles.auth(VISITOR_A)):
        assert client.get(tiles.tile_url(template), headers=headers).status_code == 200, headers
        clock.now += 30

    for route in (_canvas(example), "/api/map-tiles"):
        assert _refusal(tiles.ask(client, route, f"table-of-{VISITOR_A}", token=VISITOR_B))[:2] == (404, "not-found")
        # A table of their own that names it, as a guess at its id would.
        refused = tiles.ask(client, route, f"table-of-{VISITOR_B}", token=VISITOR_B)
        assert _refusal(refused)[:2] == (422, "not-available"), route
        assert sandbox.openings[-1].collections == {}, route
    said["g"] = visitor_copies.visitor_of(VISITOR_B)
    as_another = template.replace(tiles.token_of(template), map_tiles._signer().dumps(said))
    assert _refused_link(client.get(tiles.tile_url(as_another), headers=tiles.auth(VISITOR_A)))


def test_a_collection_a_guest_added_draws_on_their_dashboard_alone(client, guest, example, of_guest_a, sandbox):
    """A run of the dashboard of their copy made the table, as a widget's
    change does."""
    own = _copy_made(guest, VISITOR_A, example)
    tiles.keep(sandbox, own, tiles.Output("filtered", collections=(of_guest_a["id"],)))
    tiles.keep(sandbox, example, tiles.Output("planted", collections=(of_guest_a["id"],)))

    template = tiles.link(client, _dashboard(example), "filtered", token=VISITOR_A)["urlTemplate"]

    assert _path_of(template) == _canvas(own)
    assert client.get(tiles.tile_url(template)).data == tiles.picture("filtered")
    for token in (VISITOR_B, None):
        assert _refusal(tiles.ask(client, _dashboard(example), "filtered", token=token))[:2] == (404, "not-found")
        # A table everyone's dashboard shows opens it for no other guest.
        assert _refusal(tiles.ask(client, _dashboard(example), "planted", token=token))[:2] == (422, "not-available")
        assert sandbox.openings[-1].collections == {}


# ── an example's dashboard ──────────────────────────────────────────────────

def test_an_examples_dashboard_draws_for_each_guest_as_their_copy_pins_it(client, guest, example, sandbox, monkeypatch):
    clock = tiles.Clock(monkeypatch)
    saved = tiles.save(sandbox, guest, example, tiles.Output("shipped"))
    links = {}
    for token, own in ((VISITOR_A, _own(VISITOR_A, example)), (VISITOR_B, _own(VISITOR_B, example)), (None, example)):
        template = tiles.link(client, _dashboard(example), saved, token=token)["urlTemplate"]
        assert _path_of(template) == _canvas(own)
        links[token] = tiles.tile_url(template)
        assert client.get(links[token]).data == tiles.picture("shipped")

    # A's copy, made now, takes the card off its dashboard.
    _unpin(guest, VISITOR_A, example)
    clock.now += 30

    assert _refused_link(client.get(links[VISITOR_A]))
    assert _refusal(tiles.ask(client, _dashboard(example), saved, token=VISITOR_A))[:2] == (404, "not-found")
    for token in (VISITOR_B, None):
        assert client.get(links[token]).status_code == 200, token
        assert tiles.ask(client, _dashboard(example), saved, token=token).status_code == 200, token


def _unpin(guest, token: str, example: str) -> None:
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.common.user_storage import GUEST_KEY

    own = _copy_made(guest, token, example)
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.by_curio(GUEST_KEY, "test")) as spec:
        for node in spec["dataflow"]["nodes"]:
            node["dashboardPinned"] = False

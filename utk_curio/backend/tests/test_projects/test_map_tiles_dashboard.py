"""A dashboard's cards as map tiles (``projects/map_tiles.py``), for whoever
opens it, with no sign-in.

A page gets a link to an output of a node one of its cards reads, saved by the
dataflow or kept by a run of it or of the dashboard, and to no other. The files of a
raster collection draw there as the dataflow's owner reads them, but not from
a table one page alone was made: it holds what that page sent. Taking the
card off the dashboard ends its links within 30 seconds.
"""
import json

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.common.kept_sessions import is_kept_session

RUN_TOKEN = "X-Curio-Run-Token"

NO_CARD = (404, "not-found", "no card of this dashboard reads it")


@pytest.fixture()
def sandbox(app, monkeypatch):
    return tiles.stand_in(monkeypatch)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token


@pytest.fixture()
def flow(client, alice):
    """The id of alice's dataflow, whose card ``map`` reads ``scenes``."""
    return tiles.dataflow(client, alice[1])


@pytest.fixture()
def imagery(client, alice, flow, tmp_path, monkeypatch):
    """A raster collection of alice's own, which the dataflow lists."""
    user, token = alice
    item = tiles.raster_collection(user, tmp_path, monkeypatch)
    tiles.add_to_dataflow(client, token, flow, item)
    return item


def _dashboard(project_id: str) -> str:
    return f"/api/projects/{project_id}/dashboard/map-tiles"


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _refused_link(answer) -> bool:
    return _refusal(answer)[:2] == (403, "link-refused")


def _reads_alone(opening, sign_in: str) -> bool:
    """Whether *opening* names a session, one of its own: not *sign_in*, and
    no kept run's."""
    return bool(opening.session) and opening.session != sign_in and not is_kept_session(opening.session)


# ── what a page draws ───────────────────────────────────────────────────────

def test_a_page_with_no_sign_in_draws_what_its_cards_read(client, alice, flow, sandbox):
    """Saved by the dataflow, or kept by a run for every page, or for this
    page alone: each opened as the dashboard's own reads open it, for whom
    its steps run as, and counted as a visitor's. A saved one is opened from
    its file, under a session of its own."""
    user, token = alice
    saved = tiles.save(sandbox, user, flow, tiles.Output("saved"))
    shared = tiles.keep(sandbox, flow, tiles.Output("shared"))
    private = tiles.keep(sandbox, flow, tiles.Output("private"), private_to=kept.digest("this-page"))
    follows = {RUN_TOKEN: "this-page"}

    for name, session, headers in ((saved, None, {}), ("shared", shared, {}), ("private", private, follows)):
        template = tiles.link(client, _dashboard(flow), name, headers=headers)["urlTemplate"]
        opening = sandbox.openings[-1]
        assert opening.account == tiles.store_key(user), name
        assert opening.session == session if session else _reads_alone(opening, token), (name, opening.session)
        assert (opening.savedPath in sandbox.saved) == (name == saved), name
        assert opening.visitor is True

        assert template.startswith(f"/api/projects/{flow}/map-tiles/{{z}}/{{x}}/{{y}}?t="), template
        drawn = client.get(tiles.tile_url(template))
        assert (drawn.status_code, drawn.data) == (200, tiles.picture(name.split("_")[-1].removesuffix(".parquet")))
        assert sandbox.tiles[-1].visitor == "1"


def test_a_page_with_no_sign_in_draws_an_editors_last_result(client, db, alice, flow, sandbox):
    """However old it is: opened for the editor's account, whose run made it,
    and with the owner's files, which that run read too. What a saved key of
    his made draws on no page."""
    user, token = alice
    bob, _bobs_token = tiles.account(db, "bob")
    tiles.invite(client, token, flow, "bob")
    by_bob = kept.account_private(bob.id)
    tiles.keep(sandbox, flow, tiles.Output("his"), made_by=by_bob, days=30)
    tiles.keep(sandbox, flow, tiles.Output("his-key"), made_by=by_bob, private_to=by_bob)

    template = tiles.link(client, _dashboard(flow), "his")["urlTemplate"]

    assert sandbox.openings[-1].account == f"{tiles.store_key(bob)},{tiles.store_key(user)}"
    assert client.get(tiles.tile_url(template)).data == tiles.picture("his")
    assert _refusal(tiles.ask(client, _dashboard(flow), "his-key")) == NO_CARD


def test_a_dashboards_read_opens_an_output_as_raster_does(client, alice, flow, sandbox):
    tiles.keep(sandbox, flow, tiles.Output("shared"))

    tiles.link(client, _dashboard(flow), "shared")
    client.get(f"/api/projects/{flow}/dashboard/outputs/raster?fileName=shared")

    opening, read = sandbox.openings[-1], sandbox.reads[-1]
    assert read.url.endswith("/raster")
    assert (opening.session, opening.account) == (read.session, read.account)


def test_an_output_made_for_one_page_draws_on_that_page_alone(client, alice, flow, sandbox):
    _user, token = alice
    tiles.keep(sandbox, flow, tiles.Output("private"), private_to=kept.digest("this-page"))

    assert tiles.ask(client, _dashboard(flow), "private", headers={RUN_TOKEN: "this-page"}).status_code == 200
    opened = len(sandbox.openings)
    for asked in ({}, {"headers": {RUN_TOKEN: "another-page"}}, {"token": token}):
        assert _refusal(tiles.ask(client, _dashboard(flow), "private", **asked)) == NO_CARD, asked
    assert len(sandbox.openings) == opened


def test_a_dashboards_token_says_no_session_no_run_and_no_name(client, alice, flow, sandbox):
    user, _token = alice
    saved = tiles.save(sandbox, user, flow, tiles.Output("saved-output"))
    (path,) = sandbox.saved
    session = tiles.keep(sandbox, flow, tiles.Output("private-output"), private_to=kept.digest("this-page"))

    for name in (saved, "private-output"):
        template = tiles.link(client, _dashboard(flow), name, headers={RUN_TOKEN: "this-page"})["urlTemplate"]
        said = tiles.said_by(template)
        assert set(said) == {"k", "b", "z", "v", "d", "n"}, said
        assert (said["v"], said["d"], said["n"]) == (1, flow, "scenes")
        for secret in (name, path, session, "this-page", kept.digest("this-page")):
            assert secret not in json.dumps(said) and secret not in template, (name, secret)


# ── only what a card reads ──────────────────────────────────────────────────

def test_a_page_gets_no_link_to_an_output_no_card_reads(client, alice, flow, sandbox):
    user, token = alice
    aside = tiles.save(sandbox, user, flow, tiles.Output("aside"), node_id="aside")
    tiles.keep(sandbox, flow, tiles.Output("kept-aside"), node_id="aside")
    sandbox.made[(token, "live")] = tiles.Output("live")

    for name in (aside, "kept-aside", "live", "no-such-output", f"../{aside}"):
        for signed_in in (None, token):
            assert _refusal(tiles.ask(client, _dashboard(flow), name, token=signed_in)) == NO_CARD, name
    assert sandbox.openings == [], "an output no card reads was opened"
    assert _refusal(tiles.ask(client, _dashboard("no-such-dataflow"), aside)) == NO_CARD


def test_a_card_draws_from_the_saved_output_once_the_kept_one_is_gone(client, alice, flow, sandbox):
    """An output the owner's run kept for its 7 days, and saved: the saved
    file is opened first, and draws after them, once a later run took its
    place."""
    user, token = alice
    saved = tiles.save(sandbox, user, flow, tiles.Output("flood"))
    (path,) = sandbox.saved
    session = tiles.keep(sandbox, flow, tiles.Output(saved), made_by="owner", private_to=kept.OWNER_ONLY, days=9)
    tiles.keep(sandbox, flow, tiles.Output("later"), made_by="owner", private_to=kept.OWNER_ONLY, days=8)

    before = tiles.link(client, _dashboard(flow), saved)
    kept.prune()
    del sandbox.made[(session, saved)]
    after = tiles.link(client, _dashboard(flow), saved)

    assert [entry.output_path for entry in KeptStepOutput.query] == ["later"]
    assert [opening.savedPath for opening in sandbox.openings] == [path] * 2
    assert all(_reads_alone(opening, token) for opening in sandbox.openings)
    assert len({opening.session for opening in sandbox.openings}) == 2, "two links share a session"
    for link in (before, after):
        assert client.get(tiles.tile_url(link["urlTemplate"])).data == tiles.picture("flood")


def test_a_card_taken_off_the_dashboard_stops_drawing_within_30_seconds(client, alice, flow, sandbox, monkeypatch):
    user, token = alice
    clock = tiles.Clock(monkeypatch)
    saved = tiles.save(sandbox, user, flow, tiles.Output("flood"))
    url = tiles.tile_url(tiles.link(client, _dashboard(flow), saved)["urlTemplate"])
    assert client.get(url).status_code == 200

    tiles.pin(client, token, flow, False)
    clock.now += 29.9
    remembered = client.get(url).status_code
    clock.now += 0.1

    assert _refused_link(client.get(url))
    assert remembered == 200, "a check that is remembered was made again"
    assert _refusal(tiles.ask(client, _dashboard(flow), saved)) == NO_CARD

    # Refused no longer than it was let by.
    tiles.pin(client, token, flow, True)
    clock.now += 30
    assert client.get(url).status_code == 200


def test_a_deleted_dataflows_dashboard_stops_drawing_within_30_seconds(client, alice, flow, sandbox, monkeypatch):
    user, token = alice
    clock = tiles.Clock(monkeypatch)
    saved = tiles.save(sandbox, user, flow, tiles.Output("flood"))
    url = tiles.tile_url(tiles.link(client, _dashboard(flow), saved)["urlTemplate"])
    assert client.get(url).status_code == 200

    deleted = client.delete(f"/api/projects/{flow}", headers=tiles.auth(token))
    assert deleted.status_code == 204
    clock.now += 30

    assert _refused_link(client.get(url))


# ── the files of a raster collection ────────────────────────────────────────

def test_a_card_draws_a_collections_files_as_the_owner_reads_them(client, alice, flow, imagery, sandbox):
    """From the table the dataflow saved, and from one a widget's change
    filtered on the server, which every page shares."""
    user, _token = alice
    saved = tiles.save(sandbox, user, flow, tiles.Output("scenes", collections=(imagery["id"],)))
    tiles.keep(sandbox, flow, tiles.Output("filtered", collections=(imagery["id"],)))

    for name, drawn in ((saved, "scenes"), ("filtered", "filtered")):
        link = tiles.link(client, _dashboard(flow), name)
        opening = sandbox.openings[-1]
        assert opening.opensAs == {"account": tiles.store_key(user), "owners": []}
        assert list(opening.collections) == list(opening.indexes) == [imagery["id"]]
        assert link["attribution"] == "Example storage, Curio"
        said = tiles.said_by(link["urlTemplate"])
        assert set(said) == {"k", "b", "z", "v", "d", "n", "u", "c"}
        assert (said["n"], said["u"], said["c"]) == ("scenes", user.id, {imagery["id"]: tiles.store_key(user)})
        assert client.get(tiles.tile_url(link["urlTemplate"])).data == tiles.picture(drawn)


def test_a_table_made_on_one_page_opens_no_file(client, alice, flow, imagery, sandbox, tmp_path, monkeypatch):
    """What a page sends may name any collection of the owner's: neither one
    the dataflow lists nor another is opened for it, for that page or any."""
    user, _token = alice
    another = tiles.raster_collection(user, tmp_path, monkeypatch)
    for name, item in (("listed", imagery), ("another", another)):
        tiles.keep(sandbox, flow, tiles.Output(name, collections=(item["id"],)), private_to=kept.digest("this-page"))

        refused = tiles.ask(client, _dashboard(flow), name, headers={RUN_TOKEN: "this-page"})

        assert _refusal(refused) == (
            404, "not-found", "a table made on this page draws no files; one made by a node does")
        assert sandbox.openings[-1].collections is None
    assert len(sandbox.openings) == 2, "a file of a collection was opened"


def test_a_collection_the_owner_deleted_draws_on_no_card(client, alice, flow, imagery, sandbox, monkeypatch):
    user, token = alice
    clock = tiles.Clock(monkeypatch)
    saved = tiles.save(sandbox, user, flow, tiles.Output("scenes", collections=(imagery["id"],)))
    url = tiles.tile_url(tiles.link(client, _dashboard(flow), saved)["urlTemplate"])
    assert client.get(url).status_code == 200

    deleted = client.delete(f"/api/datasets/{imagery['id']}", headers=tiles.auth(token))
    assert deleted.status_code in (200, 204), deleted.get_data(as_text=True)
    clock.now += 30

    assert _refused_link(client.get(url))
    assert _refusal(tiles.ask(client, _dashboard(flow), saved))[:2] == (422, "not-available")

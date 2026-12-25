"""The shipped dataflows reach registered accounts, not just the shared guest (#200).

Examples were seeded to exactly one user - the shared guest - and project
listing is a plain owner filter, so under ``--deploy`` (which
carries the identical defect) every account signed in to an empty gallery. For
a while each account was then given a copy of every one, at sign-up and again
as it listed its projects. Now Curio's own account has the one set of them, and
every account's gallery lists it beside the account's own dataflows
(``projects/seed.py``, ``services.list_projects``).

Each case below that was about an account's copies says what holds of the one
set in their place, and of what an account does have: the copies it asks for,
and the ones it was given before. Two landmines of the seeding keep a test each:

1. ``Project.id`` is a **global** primary key, so one set has one id a
   dataflow, the shared guest's of before, and a copy a fresh one.
2. The seeding used to delete every project of the seeded user that is not an
   example, storage tree included, for the shared guest, which without
   ``--deploy`` is the one local user.
"""
from __future__ import annotations

import uuid

import pytest

from utk_curio.backend.app.projects import services, storage
from utk_curio.backend.app.projects.schemas import ProjectCreate
from utk_curio.backend.app.projects.repositories import list_for_user
from utk_curio.backend.app.projects.seed import (
    _EXAMPLES_NAMESPACE,
    _example_id,
    seed_example_projects,
    shipped_dataflows,
)
from utk_curio.backend.app.users.models import User, UserSession
from utk_curio.backend.app.users.repositories import curio_account as curio_if_any
from utk_curio.backend.tests._support.curio_account import curio_account, curios_key, seeded


def _shipped_keys() -> list[str]:
    return [s.key for s in shipped_dataflows()]


def _shipped_ids() -> set[str]:
    return {_example_id(key) for key in _shipped_keys()}


def _make_user(db, username: str, token: str) -> tuple[User, str]:
    u = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(u)
    db.session.flush()
    db.session.add(UserSession(user_id=u.id, token=token))
    db.session.commit()
    return u, token


def _a_given_copy(db, user, key: str):
    """The copy of the shipped dataflow *key* that sign-up gave an account
    before Curio had an account of its own: its row, under an id made from the
    account's and the key, and its files."""
    from utk_curio.backend.app.projects.models import Project

    given = str(uuid.uuid5(_EXAMPLES_NAMESPACE, f"{user.id}:{key}:a deployment's key"))
    spec = storage.read_spec(curios_key(), _example_id(key))
    row = Project(id=given, user_id=user.id, name=spec["dataflow"]["name"], slug=given, folder_path="")
    db.session.add(row)
    db.session.commit()
    storage.write_spec(str(user.id), given, spec)
    return row


@pytest.fixture(autouse=True)
def examples_enabled(monkeypatch):
    """A stack started with ``--with-examples``."""
    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")


@pytest.fixture()
def shared_guest(db):
    """The real shared guest, which ``_is_shared_guest`` recognises by username."""
    from utk_curio.backend.config import CURIO_SHARED_GUEST_USERNAME

    u = User(username=CURIO_SHARED_GUEST_USERNAME, name="Guest", is_guest=True)
    db.session.add(u)
    db.session.commit()
    return u


def test_registered_user_gets_examples(app, db, user_and_token):
    """Every one of them is in the account's gallery, and opens."""
    user, _ = user_and_token

    curios = curio_account()
    written = seed_example_projects(curios)

    stems = _shipped_keys()
    assert stems, "no example dataflows on disk to seed"
    assert written == len(stems)

    rows = services.list_projects(user)
    assert len(rows) == len(stems)
    for row in rows:
        assert storage.read_spec(str(curios.id), row.id) is not None, (
            f"{row.name} has a DB row but no spec on disk"
        )
        assert services.load_shared_project(row.id, user=user)["spec"]["dataflow"]["nodes"] is not None
    assert list_for_user(user.id) == [], "the listing gave the account copies"


def test_two_accounts_open_the_same_dataflow_and_each_ones_copy_is_its_own(app, db, user_and_token):
    """Landmine 1: a global PK made the second user's seed collide silently."""
    alice, _ = user_and_token
    bob, _ = _make_user(db, "bob", "bob-token")
    seeded()

    opened = _shipped_ids()
    for user in (alice, bob):
        assert {row.id for row in services.list_projects(user)} == opened

    key = _shipped_keys()[0]
    example = _example_id(key)
    copies = {user.id: services.duplicate_project(user, example).id for user in (alice, bob)}

    assert len({example, *copies.values()}) == 3, "both users share example project ids"
    assert {p.id for p in list_for_user(alice.id)} == {copies[alice.id]}
    assert {p.id for p in list_for_user(bob.id)} == {copies[bob.id]}
    # Each user's own copy is on disk under their own key, and only there.
    for user, other in ((alice, bob), (bob, alice)):
        assert storage.read_spec(str(user.id), copies[user.id]) is not None
        assert storage.read_spec(str(other.id), copies[user.id]) is None
    # One changed by its account changes neither the other's nor Curio's.
    shipped = storage.read_spec(curios_key(), example)
    changed = storage.read_spec(str(alice.id), copies[alice.id])
    changed["dataflow"]["nodes"] = []
    storage.write_spec(str(alice.id), copies[alice.id], changed)
    assert storage.read_spec(curios_key(), example) == shipped
    assert len(storage.read_spec(str(bob.id), copies[bob.id])["dataflow"]["nodes"]) == len(shipped["dataflow"]["nodes"])


def test_seeding_does_not_delete_a_users_own_project(app, db, user_and_token):
    """Landmine 2: the prune would have deleted the user's work, files included."""
    user, _ = user_and_token

    mine = services.save_project(
        user,
        ProjectCreate(name="My own work", spec={"dataflow": {"name": "Mine"}}),
    )

    seeded()

    surviving = {p.id for p in list_for_user(user.id)}
    assert mine.id in surviving, "seeding deleted the user's own project"
    assert storage.read_spec(str(user.id), mine.id) is not None, (
        "the project row survived but its spec file was deleted"
    )


def test_the_guests_own_project_survives_a_seeding(app, db, shared_guest, monkeypatch):
    """Landmine 2, for the one local user: the seeding deleted every project of
    the shared guest that is no example. Its own dataflows stay."""
    from utk_curio.backend import config

    # The shared guest saves where it is the one local user, without --deploy.
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    mine = services.save_project(
        shared_guest,
        ProjectCreate(name="Mine", spec={"dataflow": {"name": "Mine"}}),
    )

    seeded()

    assert {p.id for p in list_for_user(shared_guest.id)} == {mine.id}
    assert storage.read_spec("guest", mine.id) is not None
    assert {row.id for row in services.list_projects(shared_guest)} == {mine.id, *_shipped_ids()}


def test_the_ids_are_the_ones_the_shared_guests_had(app, db, user_and_token):
    """Links to the examples seeded before this change must open them still."""
    user, _ = user_and_token
    for stem in _shipped_keys():
        assert _example_id(stem) == str(uuid.uuid5(_EXAMPLES_NAMESPACE, stem))
    # And a registered user's copy is genuinely different.
    seeded(_shipped_keys()[0])
    copy = services.duplicate_project(user, _example_id(_shipped_keys()[0]))
    assert copy.id not in _shipped_ids() and uuid.UUID(copy.id).version == 4


def test_the_ids_are_every_deployments(app, db, monkeypatch):
    """An account's copy took its id from its deployment's key too
    (``signed_links.link_secret``). Curio's are the same everywhere."""
    from utk_curio.backend.app.common import signed_links

    key, ids = _shipped_keys()[0], []
    for secret in (b"one deployment", b"another deployment"):
        monkeypatch.setattr(signed_links, "link_secret", lambda secret=secret: secret)
        ids.append(_example_id(key))

    assert len(set(ids)) == 1


def test_seed_is_idempotent(app, db):
    curios = seeded()
    first = {p.id for p in list_for_user(curios.id)}
    seeded()
    second = {p.id for p in list_for_user(curios.id)}

    assert first == second, "re-seeding duplicated the examples"


def _lose_row(user, project_id: str) -> None:
    """Remove a dataflow's row and its files, as no page does it, for a row
    lost any other way (a spec file gone from disk makes ``list_projects``
    drop an account's row)."""
    from utk_curio.backend.app.projects import repositories as _repo
    from utk_curio.backend.extensions import db as _db

    storage.delete_tree(str(user.id), project_id)
    _repo.delete_project_row(project_id, user.id)
    _db.session.commit()


def test_a_copy_an_account_deleted_stays_deleted(app, db, user_and_token):
    """Neither a listing nor a start gives it back."""
    user, _ = user_and_token
    seeded()
    victim = _a_given_copy(db, user, _shipped_keys()[0]).id
    services.delete_project(user, victim)
    assert victim not in {p.id for p in list_for_user(user.id)}

    assert victim not in {row.id for row in services.list_projects(user)}
    seeded()
    assert list_for_user(user.id) == []
    assert victim not in {row.id for row in services.list_projects(user)}


def test_listing_shows_them_to_an_account_from_before_them(app, db, user_and_token):
    """An account that registered before the examples were there."""
    user, _ = user_and_token
    assert list_for_user(user.id) == []
    assert services.list_projects(user) == []

    seeded()

    assert len(services.list_projects(user)) == len(_shipped_keys())


@pytest.mark.parametrize("left", [None, "11", "user=alice\nkeys=\ncount=0\n", "user=successor\nkeys=01\n"],
                         ids=["none", "a-count-alone", "the-previous-occupants", "its-own"])
def test_an_account_sees_them_whatever_marker_its_folder_holds(app, db, user_and_token, left):
    """Each account's folder held a marker of the examples it had been given.

    It lives on disk under ``.curio/users/<id>/`` while the id lives in the
    database, and the two come apart whenever the database is truncated or
    restored against an existing ``.curio`` directory - sqlite then hands the
    next signup a rowid that has been used before. Whatever such a file says,
    the new occupant of the id sees every example, and owns none.
    """
    first, _ = user_and_token
    seeded()
    marker = storage.user_dir(str(first.id)) / "examples.seeded"
    if left is not None:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(left, encoding="utf-8")

    # The database goes away; the files do not. A different account then takes
    # the same id, exactly as it does after a truncation. Rows go in the order
    # the e2e harness truncates them (projects before users), or the FK from
    # project.user_id refuses.
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.models import UserSession

    reused_id = first.id
    Project.query.filter_by(user_id=reused_id).delete(synchronize_session=False)
    UserSession.query.filter_by(user_id=reused_id).delete(synchronize_session=False)
    db.session.delete(first)
    db.session.commit()

    successor = User(username="successor", name="Successor", email="s@test.com")
    successor.id = reused_id
    db.session.add(successor)
    db.session.commit()
    assert successor.id == reused_id
    assert list_for_user(successor.id) == []

    # THE POINT: the successor sees the examples, not an empty gallery.
    assert {row.id for row in services.list_projects(successor)} == _shipped_ids()
    assert list_for_user(successor.id) == []


@pytest.mark.parametrize("flag", ["0", None])
def test_seeding_is_off_without_the_flag(app, db, user_and_token, monkeypatch, flag):
    """`--with-examples` is what turns this on; unset means off, as before:
    no listing makes Curio's account or gives anyone a dataflow."""
    user, _ = user_and_token
    if flag is None:
        monkeypatch.delenv("CURIO_SEED_EXAMPLES", raising=False)
    else:
        monkeypatch.setenv("CURIO_SEED_EXAMPLES", flag)

    assert services.list_projects(user) == []
    assert list_for_user(user.id) == []
    assert curio_if_any() is None


# ---------------------------------------------------------------------------
# A start must not rewrite what the user has changed (#270)
# ---------------------------------------------------------------------------

def test_a_start_keeps_a_renamed_copy(app, db, user_and_token):
    """A renamed example reverted to its shipped name on the next listing.

    ``seed_example_projects`` rewrote name/description/spec of every example of
    an account whenever it ran for it. An account's copy is the account's: one
    it was given before, or asked for, keeps the name the user gave it.
    """
    user, _ = user_and_token
    seeded()
    victims = [
        _a_given_copy(db, user, _shipped_keys()[0]).id,
        services.duplicate_project(user, _example_id(_shipped_keys()[0])).id,
    ]
    for number, victim in enumerate(victims):
        services.rename_project(user, victim, f"My renamed copy {number}")

    seeded()

    assert {p.id: p.name for p in list_for_user(user.id)} == {
        victims[0]: "My renamed copy 0", victims[1]: "My renamed copy 1",
    }
    # And the spec files were left alone too (they were not rewritten from disk).
    assert all(storage.read_spec(str(user.id), victim) is not None for victim in victims)


def test_a_start_keeps_an_edited_copys_spec(app, db, user_and_token):
    user, _ = user_and_token
    seeded()
    victim = _a_given_copy(db, user, _shipped_keys()[0]).id
    ukey = str(user.id)

    spec = storage.read_spec(ukey, victim)
    spec["dataflow"]["nodes"].append({
        "id": "user-added", "type": "curio.builtin/data-loading",
        "x": 0, "y": 0, "content": "return 1",
    })
    storage.write_spec(ukey, victim, spec)

    seeded()

    after = storage.read_spec(ukey, victim)
    assert any(n["id"] == "user-added" for n in after["dataflow"]["nodes"])


def test_a_start_still_creates_an_example_that_is_missing(app, db, user_and_token):
    user, _ = user_and_token
    curios = seeded()
    victim = list_for_user(curios.id)[0].id
    _lose_row(curios, victim)
    assert victim not in {row.id for row in services.list_projects(user)}

    assert seed_example_projects(curios) == 1
    assert victim in {row.id for row in services.list_projects(user)}


def test_a_start_repairs_an_example_whose_spec_file_is_gone(app, db):
    curios = seeded()
    ukey = str(curios.id)
    victim = list_for_user(curios.id)[0]
    made_at = victim.created_at
    # write_spec returns the file it wrote; that is the one to remove.
    storage.write_spec(ukey, victim.id, storage.read_spec(ukey, victim.id)).unlink()

    assert seed_example_projects(curios) == 1

    assert storage.read_spec(ukey, victim.id) is not None
    assert next(p for p in list_for_user(curios.id) if p.id == victim.id).created_at == made_at


def test_a_start_still_resets_the_examples(app, db):
    """The posture the shared guest's examples had is Curio's now: they are
    as they ship after every start."""
    curios = seeded()
    victim = list_for_user(curios.id)[0]
    shipped = victim.name
    services.rename_project(curios, victim.id, "Scribbled on")

    seeded()
    assert next(p for p in list_for_user(curios.id) if p.id == victim.id).name == shipped != "Scribbled on"


# ---------------------------------------------------------------------------
# What ships later still reaches an account from before it
# ---------------------------------------------------------------------------

def test_the_tests_are_seeded_beside_the_examples(app, db, user_and_token):
    """The e2e fixtures ship as tests, so the deploy lists them too."""
    user, _ = user_and_token
    seeded()

    summaries = services.list_projects(user)
    by_name = {s.name: s for s in summaries}
    fixture = by_name["interaction-vega-autark"]
    assert fixture.owner == "curio"
    assert fixture.categories["source"] == "test"
    assert by_name["Heterogeneous data + linked views"].categories["source"] == "use_case"
    assert by_name["Autark GeoDataFrame maps"].categories["source"] == "example"


def test_a_fresh_gallery_leads_with_the_examples(app, db, user_and_token):
    """Newest first: the tests are seeded before the examples, not after."""
    user, _ = user_and_token
    seeded()

    first = services.list_projects(user)[0]
    assert first.categories["source"] in ("example", "use_case")


def test_a_dataflow_that_ships_later_still_arrives(app, db, user_and_token):
    """A start that ships more puts them in every account's gallery."""
    user, _ = user_and_token
    keys = _shipped_keys()
    first, later = keys[:-3], keys[-3:]
    seeded(*first)
    assert len(services.list_projects(user)) == len(first)

    assert seed_example_projects(curio_account()) == len(later)
    assert len(services.list_projects(user)) == len(keys)
    assert seed_example_projects(curio_account()) == 0


def test_an_account_given_some_before_keeps_them_beside_every_one_of_curios(app, db, user_and_token):
    """The dev accounts' case: given 01-16 before, one of them renamed since.

    What the account holds is its own and is not touched, and it sees every
    shipped dataflow.
    """
    user, _ = user_and_token
    seeded()
    keys = _shipped_keys()
    early = [k for k in keys if k[:2].isdigit() and int(k[:2]) <= 16]
    given = {key: _a_given_copy(db, user, key).id for key in early}
    services.rename_project(user, given[early[0]], "Renamed by me")

    seeded()

    rows = {row.id: row for row in services.list_projects(user)}
    assert {row.id for row in rows.values() if row.owner == "you"} == set(given.values())
    assert {row.id for row in rows.values() if row.owner == "curio"} == _shipped_ids()
    assert rows[given[early[0]]].name == "Renamed by me"
    assert all(rows[copy].categories["source"] is None for copy in given.values())

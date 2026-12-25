"""Curio's own account, which owns the dataflows Curio ships
(``users/services.py``'s ``ensure_curio_account``).

Nobody signs in to it: it has no password. Curio finds it by a marker, its
``type``, never by its name, so an account a person named ``curio`` before
stays theirs and keeps working. Sign-up refuses the name, and no request gives
an account the marker."""

from __future__ import annotations

import pytest

from utk_curio.backend.tests._support.curio_account import curio_account
from utk_curio.backend.tests.test_users.test_routes import _get, _post, _signup

PASSWORD = "password123"


@pytest.mark.parametrize("made", [True, False], ids=["with-curios-account", "without-it"])
@pytest.mark.parametrize("name", ["curio", "Curio", "CURIO"])
def test_sign_up_refuses_curios_name_as_a_taken_one(client, name, made):
    """Whatever its case, and on a Curio that has no such account yet."""
    assert _signup(client, username="curio_fan").status_code == 201
    if made:
        curio_account()

    refused = _signup(client, username=name)

    taken = _signup(client, username="curio_fan")
    assert refused.status_code == taken.status_code == 409, refused.get_data(as_text=True)
    assert refused.get_json() == taken.get_json()


def test_nobody_signs_in_to_curios_account(client):
    account = curio_account()

    assert account.password_hash is None and account.is_guest is False
    for password in ("curio", PASSWORD, "None"):
        tried = _post(client, "/api/auth/signin", {"identifier": account.username, "password": password})
        assert tried.status_code == 401, tried.get_data(as_text=True)
        assert "token" not in tried.get_json()


def test_curios_account_is_one_and_is_found_again(client, db):
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.app.users.repositories import curio_account as found

    assert found() is None
    made = curio_account()

    assert curio_account().id == found().id == made.id
    assert (made.username, made.name) == ("curio", "Curio")
    assert User.query.count() == 1


def test_an_account_a_person_named_curio_keeps_working(client, db):
    """They signed up before the name was Curio's. Curio's account is another
    one, under a name no sign-up takes."""
    from utk_curio.backend.app.users import security
    from utk_curio.backend.app.users.capabilities import is_curio
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.app.users.schemas import USERNAME_RE

    person = User(username="curio", name="A person", password_hash=security.hash_password(PASSWORD), type="programmer")
    db.session.add(person)
    db.session.commit()

    account = curio_account()

    assert account.id != person.id and curio_account().id == account.id
    assert (is_curio(account), is_curio(person)) == (True, False)
    assert not USERNAME_RE.match(account.username), account.username
    signed_in = _post(client, "/api/auth/signin", {"identifier": "curio", "password": PASSWORD})
    assert signed_in.status_code == 200, signed_in.get_data(as_text=True)
    assert signed_in.get_json()["user"]["id"] == person.id
    me = _get(client, "/api/auth/me", token=signed_in.get_json()["token"]).get_json()
    assert (me["username"], me["type"]) == ("curio", "programmer")


def test_no_account_gives_itself_curios_marker(client, db):
    """``PATCH /api/auth/me`` writes an account's ``type``, by which Curio
    finds its own account."""
    token = _signup(client).get_json()["token"]

    asked = client.patch("/api/auth/me", json={"type": "curio", "name": "Alice B."},
                         headers={"Authorization": f"Bearer {token}"})

    assert asked.status_code == 400, asked.get_data(as_text=True)
    me = _get(client, "/api/auth/me", token=token).get_json()
    assert (me["type"], me["name"]) == ("programmer", "Alice")
    # Any other type is the account's to write, as before.
    other = client.patch("/api/auth/me", json={"type": "expert"}, headers={"Authorization": f"Bearer {token}"})
    assert other.status_code == 200 and other.get_json()["type"] == "expert"


def test_an_account_that_gave_itself_the_type_before_is_a_persons(client, db):
    """``PATCH /api/auth/me`` took any type before, and a Curio that starts on
    this version may hold such an account. It has a password, which Curio's
    never has."""
    from utk_curio.backend.app.users import security
    from utk_curio.backend.app.users.capabilities import is_curio
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.app.users.repositories import curio_account as found

    person = User(username="mallory", name="Curio", password_hash=security.hash_password(PASSWORD), type="curio")
    db.session.add(person)
    db.session.commit()

    assert found() is None and is_curio(person) is False
    assert curio_account().id != person.id


def test_the_monitor_counts_the_accounts_people_hold(client, db):
    from utk_curio.backend.app.monitor import stats
    from utk_curio.backend.app.users.models import User

    db.session.add(User(username="untyped", name="An account of no type"))
    db.session.commit()
    before = stats.accounts()
    assert (before["total"], before["registered"]) == (1, 1)

    curio_account()

    assert stats.accounts() == before

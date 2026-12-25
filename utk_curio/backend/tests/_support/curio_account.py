"""Curio's own account as the tests meet it: the one nobody signs in to, which
owns the dataflows Curio ships (``users/services.py``'s
``ensure_curio_account``, ``projects/seed.py``).

Each helper imports what a checkout without the account lacks, so a test that
asks for it fails there by itself, and the module that holds it imports."""

from __future__ import annotations

#: A sign-in of Curio's account, made in the database, as only the server can:
#: no password opens the account.
CURIO_TOKEN = "curios-own-sign-in"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def curio_account():
    """Curio's account, made now when there is none, as a start makes it."""
    from utk_curio.backend.app.users.services import ensure_curio_account

    return ensure_curio_account()


def signed_in_as_curio() -> tuple:
    """``(Curio's account, the token of a sign-in of its)``."""
    from utk_curio.backend.app.users.models import UserSession
    from utk_curio.backend.extensions import db

    account = curio_account()
    if UserSession.query.filter_by(token=CURIO_TOKEN).first() is None:
        db.session.add(UserSession(user_id=account.id, token=CURIO_TOKEN))
        db.session.commit()
    return account, CURIO_TOKEN


def curios_dataflow(client, payload: dict) -> str:
    """The id of a dataflow Curio's account owns, made from *payload* as an
    account's create makes one: a stand-in for one of those Curio ships."""
    _account, token = signed_in_as_curio()
    created = client.post("/api/projects", json=payload, headers=_auth(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    return created.get_json()["id"]


def curios_key() -> str:
    """The key of Curio's account's store: its id, as any account's."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(curio_account())


def seeded(*keys: str):
    """Curio's account with the shipped dataflows *keys* names, each by its
    key, put in place as a start puts them; every one with none named."""
    from utk_curio.backend.app.projects.seed import seed_example_projects

    account = curio_account()
    seed_example_projects(account, only_keys=keys or None)
    return account


def guest_writes(token: str, project_id: str, **codes: str) -> str:
    """The hosted guest signed in as *token* writes *codes*, ``{node: its
    code}``, on their canvas of *project_id*, which makes their own copy of it
    when they have none: the copy's id."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.projects import visitor_copies

    own = visitor_copies.for_request(visitor_copies.guest_account(), project_id, make=True, sign_in=token)
    assert own == visitor_copies.copy_id(token, project_id), "the guest's copy was not made"
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.person(GUEST_KEY, "save")) as spec:
        for node in spec["dataflow"]["nodes"]:
            node["content"] = codes.get(node["id"], node["content"])
    return own


def hosted_guests(*tokens: str):
    """The shared guest's account, which every hosted guest signs in to, with
    a sign-in for each of *tokens*, each a visitor of its own."""
    from utk_curio.backend import config
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.extensions import db

    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    for token in tokens:
        db.session.add(UserSession(user_id=guest.id, token=token))
    db.session.commit()
    return guest

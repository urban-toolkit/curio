"""An example dataflow Curio ships cannot be deleted.

The Data Catalog has hidden Delete for anything that came from the shared
catalog for a while: what the deployment shipped is yours to use, not to
remove. Dataflows never had the equivalent - ``projectActions`` took no state,
so every card in the projects list offered Delete, the eleven seeded examples
included.

That was survivable while a back-fill put them back. It stopped being
survivable in #270, which keyed the seeding marker to the account precisely so
that "an example the user deliberately deleted must stay deleted" - after which
one mis-click removed a shipped example from that account permanently, with no
restore route anywhere in the product.

So the list says whose each dataflow is (``owner``) and the page withholds
Delete from Curio's. Its own account owns them (``projects/seed.py``), and a
dataflow is its owner's alone to delete: these cases cover that half, which
holds when the request does not come from the page.
"""
from __future__ import annotations

import pytest

from utk_curio.backend.app.projects import services, storage
from utk_curio.backend.app.projects.repositories import NotFoundError, list_for_user
from utk_curio.backend.app.projects.schemas import ProjectCreate
from utk_curio.backend.app.projects.seed import (
    _example_id,
    shipped_dataflows,
    shipped_sources,
)
from utk_curio.backend.app.users.models import User
from utk_curio.backend.tests._support.curio_account import curios_key, seeded


def _shipped_keys() -> list[str]:
    return [s.key for s in shipped_dataflows()]


def _my_own_project(user):
    """A project the user made, to stand next to the seeded ones."""
    spec = {"dataflow": {"name": "My own dataflow", "nodes": [], "edges": []}}
    return services.save_project(
        user, ProjectCreate(name="My own dataflow", spec=spec, outputs=[])
    )


@pytest.fixture(autouse=True)
def examples_enabled(monkeypatch):
    """A stack started with ``--with-examples``."""
    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")


def test_deleting_a_seeded_example_is_refused(app, db, user_and_token):
    user, _ = user_and_token
    curios = seeded()

    example = services.list_projects(user)[0]
    with pytest.raises(NotFoundError):
        services.delete_project(user, example.id)

    # Nothing was half-done on the way to the refusal: the row and its spec are
    # both still there. The guard sits before ``delete_tree``.
    assert any(p.id == example.id for p in list_for_user(curios.id))
    assert storage.read_spec(curios_key(), example.id) is not None
    assert example.id in {row.id for row in services.list_projects(user)}


def test_a_project_the_user_made_still_deletes(app, db, user_and_token):
    """The guard is narrow: a copy of an example the user made deletes too."""
    user, _ = user_and_token
    seeded()

    mine = _my_own_project(user)
    copy = services.duplicate_project(user, _example_id(_shipped_keys()[0]))
    services.delete_project(user, mine.id)
    services.delete_project(user, copy.id)

    assert list_for_user(user.id) == []


def test_the_listing_marks_which_rows_are_examples(app, db, user_and_token):
    """What the page reads to decide whether to offer Delete at all."""
    user, _ = user_and_token
    seeded()
    mine = _my_own_project(user)

    summaries = services.list_projects(user)
    by_id = {s.id: s for s in summaries}

    assert by_id[mine.id].owner == "you"
    examples = [s for s in summaries if s.id != mine.id]
    assert examples, "no seeded examples in the listing"
    assert all(s.owner == "curio" for s in examples)


def test_the_example_set_is_one_for_every_account(app, db, user_and_token):
    """Two accounts' galleries list the same examples, under the same ids, and
    neither account deletes one from the other's.

    Each account used to have a set of its own under ids of its own (#200).
    """
    user, _ = user_and_token
    other = User(username="other", name="Other", email="other@test.com")
    db.session.add(other)
    db.session.commit()
    keys = _shipped_keys()
    seeded()

    ids = set(shipped_sources())
    assert ids == {_example_id(key) for key in keys} and len(ids) == len(keys)
    for account in (user, other):
        assert {row.id for row in services.list_projects(account)} == ids
        with pytest.raises(NotFoundError):
            services.delete_project(account, _example_id(keys[0]))
    assert {row.id for row in services.list_projects(other)} == ids

    # A project that is not in the set is its owner's to delete.
    mine = _my_own_project(user)
    assert mine.id not in ids
    services.delete_project(user, mine.id)


def test_the_set_does_not_need_the_examples_to_be_seeded_yet(
    app, db, user_and_token
):
    """The ids are read off disk, so the answer does not depend on DB state."""
    user, _ = user_and_token
    # Nothing seeded in this test at all.
    assert list_for_user(user.id) == []
    assert len(shipped_sources()) == len(_shipped_keys())

"""Clearing the per-user stores a truncate would orphan (#308).

``user.id`` is a bare sqlite rowid alias, so emptying the ``user`` table frees
ids that the next account takes — and the store path contains that id. Leaving
``.curio/test/users/<id>/`` behind therefore hands one test's imported agents,
packages and datasets to the next test's "fresh" account.

``/api/testing/reset-db`` has always cleared them; the e2e harness's own
truncate path (a plain ``pytest`` run, where the fixture boots the stack) did
not, which is what made two walkthrough baselines fail only in a full run.
Both now call this one helper, so they cannot drift apart again.
"""
from __future__ import annotations

import pytest

from utk_curio.backend.app.common.user_storage import clear_test_stores


@pytest.fixture()
def curio_tree(tmp_path, monkeypatch):
    """A ``.curio`` tree with a populated test subtree and a dev one beside it."""
    monkeypatch.setenv("CURIO_TESTING", "1")
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.delenv("CURIO_STATE_DIR", raising=False)

    test_root = tmp_path / ".curio" / "test"
    (test_root / "users" / "1").mkdir(parents=True)
    (test_root / "users" / "1" / "imported-agents.json").write_text('["agent.chat"]')
    (test_root / "agents-catalog" / "agent.mine@1").mkdir(parents=True)
    (test_root / "skills-catalog" / "street-trees").mkdir(parents=True)
    (test_root / "skills-catalog" / "street-trees" / "SKILL.md").write_text("---\nname: street-trees\n---\n")
    (test_root / "source-tiles" / ("ab" * 32) / "30").mkdir(parents=True)
    (test_root / "source-tiles" / ("ab" * 32) / "30" / "130020d80002f930.jpg").write_bytes(b"a picture")
    (test_root / "server-runs" / "files" / "ab").mkdir(parents=True)
    (test_root / "server-runs" / "files" / "ab" / ("ab" * 32)).write_bytes(b"an hour")
    (test_root / "data").mkdir()
    (test_root / "data" / "keep.duckdb").write_text("artifacts")

    dev_users = tmp_path / ".curio" / "users" / "7"
    dev_users.mkdir(parents=True)
    (dev_users / "imported-agents.json").write_text('["do not touch"]')
    return tmp_path


def test_removes_the_stores_a_freed_id_would_inherit(curio_tree):
    cleared = clear_test_stores()

    assert sorted(cleared) == ["agents-catalog", "server-runs", "skills-catalog", "source-tiles", "users"]
    assert not (curio_tree / ".curio" / "test" / "users").exists()
    assert not (curio_tree / ".curio" / "test" / "agents-catalog").exists()
    # A skill one test published is in no later test's Skill Catalog.
    assert not (curio_tree / ".curio" / "test" / "skills-catalog").exists()
    # And a map tile one test fetched is asked for again by the next.
    assert not (curio_tree / ".curio" / "test" / "source-tiles").exists()
    # And so is a file of a server's run.
    assert not (curio_tree / ".curio" / "test" / "server-runs").exists()


def test_keeps_the_store_of_the_account_a_reset_leaves_in_place(curio_tree):
    """Curio's own account stays, its row and its store, with the dataflows a
    start put there; one a test gave it goes, and so do its results, whose
    records a reset empties, every other account's store and what the accounts
    share."""
    users = curio_tree / ".curio" / "test" / "users"
    projects = users / "12" / "projects"
    for dataflow in ("an-example", "a-tests"):
        (projects / dataflow).mkdir(parents=True)
        (projects / dataflow / "spec.json").write_text("{}")
    (users / "12" / "packages").mkdir()
    (users / "12" / "results" / ("ab" * 16)).mkdir(parents=True)

    cleared = clear_test_stores("12", {"an-example"})

    assert sorted(cleared) == ["agents-catalog", "server-runs", "skills-catalog", "source-tiles", "users"]
    assert [tree.name for tree in users.iterdir()] == ["12"]
    assert [each.name for each in projects.iterdir()] == ["an-example"]
    assert (projects / "an-example" / "spec.json").is_file()
    assert sorted(each.name for each in (users / "12").iterdir()) == ["packages", "projects"]
    assert not (curio_tree / ".curio" / "test" / "agents-catalog").exists()


def test_leaves_the_rest_of_the_test_tree_alone(curio_tree):
    clear_test_stores()

    # The DuckDB artifacts a running stack holds open are not ours to delete.
    assert (curio_tree / ".curio" / "test" / "data" / "keep.duckdb").is_file()


def test_never_touches_a_developers_real_store(curio_tree, monkeypatch):
    # Without CURIO_TESTING the root is `.curio/`, where a dev `curio.py start`
    # keeps real work. The helper refuses rather than trusting its caller.
    monkeypatch.delenv("CURIO_TESTING", raising=False)
    monkeypatch.setenv("CURIO_ENV", "dev")

    assert clear_test_stores() == []
    assert (curio_tree / ".curio" / "users" / "7" / "imported-agents.json").is_file()


def test_is_idempotent(curio_tree):
    clear_test_stores()
    assert clear_test_stores() == []

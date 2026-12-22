"""Regression test: dataset delete/unpublish must be publisher-scoped.

Blocker (code review ``DEL-OWNERSHIP``): ``unpublish_dataset`` removed any
matching directory from the SHARED catalog tree with no ownership check, and
``delete_dataset`` cascaded into it. Any authenticated user could therefore
delete — and, via the store-copy step — silently exfiltrate another user's
published dataset. Both ``DELETE /api/datasets/<id>`` and
``DELETE /api/datasets/publish/<id>`` are behind only ``@require_auth``.

The fix gates removal on ``manifest.publisher == str(caller)``; a non-owner gets
403, the shared catalog dir is untouched, and no stealth copy lands in the
non-owner's store.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest
from utk_curio.backend.app.datasets.infrastructure import storage as ds_storage
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers


def _make_user(db, username: str, token: str):
    from utk_curio.backend.app.users.models import User, UserSession

    u = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(u)
    db.session.flush()
    db.session.add(UserSession(user_id=u.id, token=token))
    db.session.commit()
    return u


def _publish_dir(
    catalog_root: Path, dataset_id: str, publisher: str, *, folder: str | None = None, major: int = 1,
) -> Path:
    """An entry of *dataset_id* in the Data Catalog, in the folder
    ``<id>@1`` unless *folder* names another, its manifest's major *major*."""
    d = catalog_root / (folder or f"{dataset_id}@1")
    (d / "data").mkdir(parents=True)
    (d / "data" / "out.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    write_manifest(
        DatasetManifest(
            id=dataset_id, name="Owned dataset", version="1.0.0", format="csv",
            description="", publisher=publisher, license="MIT", tags=[],
            data_file="data/out.csv", major=major,
        ),
        d,
    )
    return d


@pytest.fixture()
def catalog_root(tmp_path, monkeypatch):
    root = tmp_path / "shared_catalog"
    root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: root)
    return root


def test_non_owner_cannot_delete_or_unpublish(app, db, client, catalog_root):
    alice = _make_user(db, "alice", "alice-tok")
    _make_user(db, "bob", "bob-tok")

    dataset_id = "computed.owned-by-alice"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))

    # Bob (not the publisher) is refused by BOTH delete endpoints.
    for url in (f"/api/datasets/{dataset_id}", f"/api/datasets/publish/{dataset_id}"):
        resp = client.delete(url, headers=auth_headers("bob-tok"))
        assert resp.status_code == 403, (url, resp.get_data(as_text=True))

    # The shared catalog copy is untouched...
    assert pub_dir.is_dir()
    assert (pub_dir / "data" / "out.csv").is_file()
    # ...and Bob did not silently acquire a copy in his own store.
    from utk_curio.backend.app.users.models import User
    bob = User.query.filter_by(username="bob").one()
    assert not ds_storage.list_user_datasets(str(bob.id))


def test_publisher_can_unpublish_own_dataset(app, db, client, catalog_root):
    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.owned-by-alice"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))

    resp = client.delete(
        f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok")
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    # Owner unpublish removes the shared catalog copy.
    assert not pub_dir.exists()


#: Where a dataset is when alice asks whether she may delete it: whether her
#: store holds a copy, who published its entry in the Data Catalog (None: it
#: has none), and whether her delete takes it out of her store.
WHERE = {
    "in-her-store": (True, None, True),
    "in-her-store-and-published-by-her": (True, "alice", True),
    "published-by-her-with-no-copy": (False, "alice", False),
    "her-copy-of-one-bob-published": (True, "bob", False),
    "her-copy-of-one-curio-ships": (True, "Data Catalog", False),
    "one-curio-ships": (False, "Data Catalog", False),
    "nowhere": (False, None, False),
}


@pytest.mark.parametrize(("copy", "publisher", "may"), WHERE.values(), ids=WHERE)
def test_who_may_delete_a_dataset_is_known_before_a_delete(app, db, client, catalog_root, copy, publisher, may):
    """``may_delete`` says of alice, an account that may publish, what her
    delete then does: it takes a dataset out of her store when her store
    holds it and nobody else published it. It changes nothing."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    people = {name: _make_user(db, name, f"{name}-tok") for name in ("alice", "bob")}
    alice = people["alice"]
    dataset_id = "imported.photo"
    if publisher is not None:
        _publish_dir(catalog_root, dataset_id, publisher=str(people.get(publisher, publisher)))
    if copy:
        _publish_dir(_hers(alice, dataset_id).parent, dataset_id, publisher=str(alice))
    held, entries = _left_of(alice, dataset_id), sorted(path.name for path in catalog_root.iterdir())

    said = DatasetCatalogService(alice).may_delete(dataset_id)

    assert said is may
    assert (_left_of(alice, dataset_id), sorted(path.name for path in catalog_root.iterdir())) == (held, entries)
    assert DatasetCatalogService(people["bob"]).may_delete(dataset_id) is False
    assert DatasetCatalogService(None).may_delete(dataset_id) is False
    client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers("alice-tok"))
    assert said is (bool(held) and not _left_of(alice, dataset_id))


def test_an_unpublish_copies_the_entry_into_the_publishers_store(app, db, client, catalog_root):
    """alice unpublishes a dataset she published and holds no copy of: her
    store receives the entry's files, from the Data Catalog's folder the test
    named, and the entry goes."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.owned-by-alice"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))

    resp = client.delete(f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()
    data = ds_storage.dataset_dir(_user_dir_key(alice), f"{dataset_id}@1") / "data" / "out.csv"
    assert data.is_file(), "her store holds no copy of the entry"
    assert data.read_text(encoding="utf-8") == "a,b\n1,2\n"


def test_an_entry_in_a_folder_not_named_for_a_dataset_is_unpublished_with_no_copy(app, db, client, catalog_root):
    """An entry whose folder is not named ``<id>@<major>`` gives no copy to
    keep: unpublishing it removes it, as it removes a folder with no
    manifest, and her store holds nothing of it."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.unnamed-folder"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice), folder=dataset_id)

    resp = client.delete(f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()
    assert not ds_storage.list_user_datasets(_user_dir_key(alice))


def test_an_entry_whose_manifest_names_another_folder_is_unpublished_with_no_copy(app, db, client, catalog_root):
    """An entry whose manifest's id and major name another folder than its
    own gives no copy to keep: unpublishing it removes it, and her store
    holds nothing of it."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.another-major"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice), major=2)

    resp = client.delete(f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()
    assert not ds_storage.list_user_datasets(_user_dir_key(alice))


def test_corrupt_manifest_fails_closed(app, db, client, catalog_root):
    """A present-but-unreadable manifest must be treated as "not yours".

    The publisher is unknowable, so the gate cannot confirm ownership. Failing
    open here would make a truncated or hand-edited manifest a way to delete
    anyone's published dataset.
    """
    _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.corrupt"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher="someone-else")
    (pub_dir / "manifest.json").write_text("{ not json", encoding="utf-8")

    resp = client.delete(
        f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok")
    )
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert pub_dir.is_dir()


def test_manifest_without_a_publisher_is_not_removable(app, db, client, catalog_root):
    # Factory seeds publish as "Data Catalog" rather than a user id, so no
    # regular user matches and they stay put.
    _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.factory-seeded"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher="Data Catalog")

    resp = client.delete(
        f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok")
    )
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert pub_dir.is_dir()


def _hers(user, dataset_id: str) -> Path:
    """The publisher's own folder of *dataset_id*, in her store."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return ds_storage.dataset_dir(_user_dir_key(user), f"{dataset_id}@1")


def _left_of(user, dataset_id: str) -> list[str]:
    """What the store of *user* holds of *dataset_id*: each name in it that
    names the dataset's folder, a folder set aside or cut short among them,
    but the file of the folder's install lock, which each install of the
    dataset's output leaves beside the folder."""
    import os

    store = _hers(user, dataset_id).parent
    lock = f".{dataset_id}@1.install.lock"
    if not store.is_dir():
        return []
    return sorted(name for name in os.listdir(store) if f"{dataset_id}@1" in name and name != lock)


def _unpublished(client, dataset_id: str):
    """alice's unpublish of *dataset_id*: its status and the words of its error."""
    resp = client.delete(f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok"))
    return resp.status_code, str((resp.get_json(silent=True) or {}).get("error", ""))


def _refused(*_args, **_kwargs):
    """A copy refused with an error that is no full disk's."""
    import errno
    import os

    raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))


def test_an_unpublish_whose_partial_copy_cannot_be_moved_says_why_and_keeps_the_entry(
    app, db, client, catalog_root, monkeypatch,
):
    """alice unpublishes a dataset she published while her store holds a
    copy of it cut short, its manifest with no data file, which can be
    neither removed nor moved: the unpublish answers 500 in words that say
    why and name no path, and the entry and her copy stay as they were."""
    import os
    import shutil

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.cut-short"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    hers = _hers(alice, dataset_id)
    (hers / "data").mkdir(parents=True)
    shutil.copy2(pub_dir / "manifest.json", hers / "manifest.json")
    real_rmtree = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        if not kwargs.get("ignore_errors", args[0] if args else False) and Path(path) == hers:
            _refused()
        return real_rmtree(path, *args, **kwargs)

    def unmoved(real):
        def move(source, target, *args, **kwargs):
            if Path(source) == hers:
                _refused()
            return real(source, target, *args, **kwargs)

        return move

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    monkeypatch.setattr(os, "replace", unmoved(os.replace))
    monkeypatch.setattr(os, "rename", unmoved(os.rename))

    status, said = _unpublished(client, dataset_id)

    assert (status, said.startswith("The files of ")) == (500, True), (status, said)
    assert [word for word in said.split() if os.sep in word] == [], said
    assert (pub_dir / "manifest.json").is_file(), "the entry went with no whole copy in her store"
    assert ((hers / "manifest.json").is_file(), sorted(os.listdir(hers / "data"))) == (True, [])


#: The errors a move that sets her folder aside meets, by name, and what an
#: unpublish that meets one answers: no room on the disk or within her quota,
#: and an input or output error, 503; any other error, 500.
SET_ASIDE_REFUSALS = [("ENOSPC", 503), ("EDQUOT", 503), ("EIO", 503), ("EACCES", 500)]


@pytest.mark.parametrize(("name", "status"), SET_ASIDE_REFUSALS, ids=[name for name, _status in SET_ASIDE_REFUSALS])
def test_an_unpublish_whose_set_aside_of_her_folder_fails_says_why_and_keeps_the_entry(
    app, db, client, catalog_root, monkeypatch, name, status,
):
    """alice unpublishes a dataset she published while her copy of it is cut
    short, its manifest with no data file, and the move that sets her folder
    aside for the entry's copy fails: the unpublish answers 503 where no room
    on the disk or within her quota, or an input or output error, stopped it,
    and 500 for any other error, in words that say why. The entry and her
    folder stay as they were, and nothing of hers is set aside."""
    import errno
    import os
    import shutil

    number = getattr(errno, name)
    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.not-set-aside"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    hers = _hers(alice, dataset_id)
    (hers / "data").mkdir(parents=True)
    shutil.copy2(pub_dir / "manifest.json", hers / "manifest.json")
    real_replace = os.replace
    refused = []

    def replace(source, target, *args, **kwargs):
        if not refused and Path(source) == hers and Path(target).name.endswith(".aside"):
            refused.append(Path(target).name)
            raise OSError(number, os.strerror(number), str(source))
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)

    said = _unpublished(client, dataset_id)

    assert (len(refused), said) == (
        1, (status, f"The files of Owned dataset could not be copied: {os.strerror(number)}."),
    ), refused
    assert (pub_dir / "manifest.json").is_file(), "the entry went with no whole copy in her store"
    assert ((hers / "manifest.json").is_file(), sorted(os.listdir(hers / "data"))) == (True, [])
    assert _left_of(alice, dataset_id) == [f"{dataset_id}@1"]


def test_an_unpublish_whose_copy_fails_for_any_reason_says_why_and_keeps_the_entry(
    app, db, client, catalog_root, monkeypatch,
):
    """alice unpublishes a dataset she published and holds no copy of, and
    the copy of what its rows need fails with an error that is no full
    disk's: the unpublish answers 500 in words that say why, the entry stays,
    and her store holds no folder of it."""
    from utk_curio.backend.app.datasets.install import carry

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.copy-refused"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    monkeypatch.setattr(carry, "from_catalog", _refused)

    status, said = _unpublished(client, dataset_id)

    assert (status, said.startswith("The files of ")) == (500, True), (status, said)
    assert (pub_dir / "manifest.json").is_file(), "the entry went with no copy in her store"
    assert _left_of(alice, dataset_id) == []


def test_an_unpublish_replaces_her_copy_whose_manifest_does_not_load(app, db, client, catalog_root):
    """alice unpublishes a dataset she published while her copy of it holds
    its data file and a manifest that is not JSON: the unpublish answers 200,
    and her copy is the entry's, its manifest naming its data file, with
    nothing of the copy it replaced beside it."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.unread-manifest"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    hers = _hers(alice, dataset_id)
    (hers / "data").mkdir(parents=True)
    (hers / "data" / "out.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (hers / "manifest.json").write_text("{ not json", encoding="utf-8")

    status, said = _unpublished(client, dataset_id)

    assert status == 200, said
    assert not pub_dir.exists()
    assert load_dataset_manifest(hers).data_file == "data/out.csv"
    assert _left_of(alice, dataset_id) == [f"{dataset_id}@1"]


def test_a_delete_whose_unpublish_cannot_copy_removes_the_entry_and_her_folder(
    app, db, client, catalog_root, monkeypatch,
):
    """alice deletes a dataset she published and holds no copy of, whose
    copy into her store fails as in the test above: the delete answers 200,
    and the entry and her folder of it are gone."""
    from utk_curio.backend.app.datasets.install import carry

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.deleted-uncopied"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    monkeypatch.setattr(carry, "from_catalog", _refused)

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()
    assert _left_of(alice, dataset_id) == []


def test_an_entry_whose_data_file_is_missing_is_unpublished_with_no_copy(app, db, client, catalog_root):
    """An entry whose manifest names a data file the entry does not hold
    gives no copy to keep: unpublishing it removes it, and her store holds
    nothing of it."""
    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.no-data-file"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    (pub_dir / "data" / "out.csv").unlink()

    status, said = _unpublished(client, dataset_id)

    assert status == 200, said
    assert not pub_dir.exists()
    assert _left_of(alice, dataset_id) == []


def test_an_unpublish_replaces_her_copy_whose_manifest_names_a_file_outside_it(
    app, db, client, catalog_root, tmp_path,
):
    """alice's copy of a dataset she published has a manifest that names a
    file outside her folder, which is there, and no data file of its own:
    her copy is not whole, so the unpublish answers 200 with the entry's copy
    in its place, its manifest naming its own data file, and the file
    outside as it was."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.names-outside"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    outside = tmp_path / "elsewhere.csv"
    outside.write_text("a,b\n9,9\n", encoding="utf-8")
    hers = _hers(alice, dataset_id)
    hers.mkdir(parents=True)
    write_manifest(
        DatasetManifest(
            id=dataset_id, name="Owned dataset", version="1.0.0", format="csv", description="",
            publisher=str(alice), license="MIT", tags=[], data_file=str(outside), major=1,
        ),
        hers,
    )

    status, said = _unpublished(client, dataset_id)

    assert status == 200, said
    assert not pub_dir.exists()
    assert load_dataset_manifest(hers).data_file == "data/out.csv"
    assert (hers / "data" / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert outside.read_text(encoding="utf-8") == "a,b\n9,9\n"


def _her_folder_left_aside(db, client, catalog_root, monkeypatch, dataset_id: str):
    """alice unpublishes a dataset she published while her copy of it is cut
    short, its manifest with no data file: the copy of the entry fails, and
    her folder, set aside for it, cannot be put back once. The unpublish
    answers 500. Returns alice, the entry, and the copy of the entry's rows'
    needs that the test refused, to put back."""
    import os
    import shutil

    from utk_curio.backend.app.datasets.install import carry

    alice = _make_user(db, "alice", "alice-tok")
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    hers = _hers(alice, dataset_id)
    (hers / "data").mkdir(parents=True)
    shutil.copy2(pub_dir / "manifest.json", hers / "manifest.json")
    from_catalog = carry.from_catalog
    monkeypatch.setattr(carry, "from_catalog", _refused)
    real_replace = os.replace
    refused = []

    def replace(source, target, *args, **kwargs):
        if not refused and Path(source).name.endswith(".aside") and Path(target) == hers:
            refused.append(Path(source).name)
            _refused()
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)

    status, said = _unpublished(client, dataset_id)

    assert (status, len(refused)) == (500, 1), (status, said, refused)
    return alice, pub_dir, from_catalog


def test_a_delete_after_an_unpublish_that_could_not_put_her_folder_back_leaves_nothing_of_it(
    app, db, client, catalog_root, monkeypatch,
):
    """After an unpublish that could not put alice's folder back, as above,
    her delete of the dataset answers 200, and her store holds nothing of
    it, the folder set aside among what it held."""
    dataset_id = "computed.deleted-after-aside"
    alice, pub_dir = _her_folder_left_aside(db, client, catalog_root, monkeypatch, dataset_id)[:2]

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()
    assert _left_of(alice, dataset_id) == []


def test_an_unpublish_whose_copy_is_whole_drops_a_folder_an_earlier_one_set_aside(
    app, db, client, catalog_root, monkeypatch,
):
    """After an unpublish that could not put alice's folder back, as above,
    her next unpublish copies the entry whole: it answers 200, and her store
    holds the entry's copy, and nothing else of it."""
    from utk_curio.backend.app.datasets.install import carry

    dataset_id = "computed.unpublished-after-aside"
    alice, pub_dir, from_catalog = _her_folder_left_aside(db, client, catalog_root, monkeypatch, dataset_id)
    monkeypatch.setattr(carry, "from_catalog", from_catalog)

    status, said = _unpublished(client, dataset_id)

    assert status == 200, said
    assert not pub_dir.exists()
    assert (_hers(alice, dataset_id) / "data" / "out.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert _left_of(alice, dataset_id) == [f"{dataset_id}@1"]


@pytest.mark.parametrize("asked", ["unpublish", "delete"])
def test_what_was_set_aside_and_cannot_be_removed_is_logged_and_stays(
    app, db, client, catalog_root, monkeypatch, caplog, asked,
):
    """alice's store holds, beside the place of her folder of a dataset,
    something an unpublish set aside of it, a file here, which cannot be
    removed. Her unpublish of the dataset she published, whose copy into her
    store is whole, answers 200 and the entry goes; her delete of a dataset
    she did not publish answers 200 and her folder of it goes. Each logs
    what it could not remove, which stays."""
    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = f"computed.aside-stays-at-{asked}"
    hers = _hers(alice, dataset_id)
    if asked == "unpublish":
        pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
    else:
        pub_dir = None
        _publish_dir(hers.parent, dataset_id, publisher=str(alice))  # her folder, whole, in her store
    aside = hers.with_name(f".{dataset_id}@1.0123abcd.aside")
    aside.parent.mkdir(parents=True, exist_ok=True)
    aside.write_text("", encoding="utf-8")
    real_unlink = Path.unlink
    refused = []

    def unlink(path, *args, **kwargs):
        if path == aside:
            refused.append(path.name)
            _refused()
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)

    url = f"/api/datasets/publish/{dataset_id}" if asked == "unpublish" else f"/api/datasets/{dataset_id}"
    resp = client.delete(url, headers=auth_headers("alice-tok"))

    assert refused == [aside.name], "nothing tried to remove what was set aside"
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert pub_dir is None or not pub_dir.exists()
    kept = [] if asked == "delete" else [f"{dataset_id}@1"]
    assert _left_of(alice, dataset_id) == sorted([aside.name, *kept])
    assert f"What was set aside of {dataset_id}" in caplog.text


@pytest.mark.parametrize("entry", ["unnamed-folder", "no-manifest"])
def test_a_delete_that_unpublishes_an_entry_with_no_copy_answers_200(app, db, client, catalog_root, entry):
    """alice deletes a dataset she published whose entry gives no copy, in a
    folder not named for a dataset or with no manifest, and her store and
    her dataflows hold nothing of it: the delete unpublishes it and answers
    200, since the unpublish removed the entry."""
    alice = _make_user(db, "alice", "alice-tok")
    dataset_id = f"computed.{entry}"
    if entry == "unnamed-folder":
        pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice), folder=dataset_id)
    else:
        pub_dir = _publish_dir(catalog_root, dataset_id, publisher=str(alice))
        (pub_dir / "manifest.json").unlink()

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers("alice-tok"))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()


def test_a_directory_with_no_manifest_stays_removable(app, db, client, catalog_root):
    """Legacy/corrupt leftovers with no manifest at all skip the gate.

    Publish always writes a manifest, so a directory without one was never a
    properly published dataset: there is no recorded owner to protect, and
    leaving it unremovable would strand it in the shared catalog forever.
    """
    _make_user(db, "alice", "alice-tok")
    dataset_id = "computed.leftover"
    pub_dir = _publish_dir(catalog_root, dataset_id, publisher="someone-else")
    (pub_dir / "manifest.json").unlink()

    resp = client.delete(
        f"/api/datasets/publish/{dataset_id}", headers=auth_headers("alice-tok")
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not pub_dir.exists()

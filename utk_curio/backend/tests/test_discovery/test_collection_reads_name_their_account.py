"""The reads the Discovery Catalog makes of a collection's files name the
account each is made for (``exec_collections.read_account``), as the guard of
every read (``test_backend_reads_name_their_account.py``) requires:

- a thumbnail's read, the account whose media folder holds the file, as the
  runs that wrote it ran: in the shared guest account's, its own runs'
  folders, which the steps of an example's own dashboard derive in, as that
  account, and a hosted guest's own folder or a cached file as the hosted
  guests' account; a source's file, as the reader's;
- the read of the picture an agent sees of a file, the account its
  thumbnail's read names;
- a source's sample thumbnail, the account that asks, or none for a public
  source;
- an add's reads of what its files say of themselves, the account it adds
  for;
- a cache's reads of its files' details, the account whose media folder
  caches them.

The backend's ``reads.read`` is a stand-in here that keeps the account each
read names; the sandbox is not asked.
"""
from __future__ import annotations

import io
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest

#: The account whose media folder holds a file, and an editor it invited.
OWNER, EDITOR = "7", "8"

#: A run's folder, and a hosted guest's own folder, by their names' shapes.
KEPT = "k" + "0" * 32
VISITOR = "v" + "1" * 32

SOURCE = "source.example.folder@1"


@pytest.fixture(autouse=True)
def _fresh():
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    yield
    scan.listings.reset()


def _reads_named(monkeypatch, *, details=None) -> list:
    """The account each read ``media.thumbnail``, ``media.picture`` or
    ``collection.probe`` names from now on, in order; a thumbnail's read
    draws a JPEG's first bytes, a picture's a JPEG of 8 pixels by 8, and a
    probe's describes each file with *details*. Any other read is made as
    before."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.discovery.application import media

    named = []
    real = reads.read
    # What a call that passes no account names: a value of its own, which
    # no account a test expects equals, whatever the read's default is.
    unnamed = object()

    def read(kind, files, options=None, *, into=None, **made_for):
        account = made_for.get("account", unnamed)
        if kind == "media.thumbnail":
            named.append(account)
            Path(into).write_bytes(media.JPEG_START + b"\x00" * 16)
            return {}
        if kind == "media.picture":
            named.append(account)
            Path(into).write_bytes(_a_picture("JPEG"))
            return {}
        if kind == "collection.probe":
            named.append(account)
            return {"details": [dict(details or {}) for _ in files]}
        return real(kind, files, options, into=into, **made_for)

    monkeypatch.setattr(reads, "read", read)
    return named


def _a_picture(form="PNG") -> bytes:
    from PIL import Image

    made = io.BytesIO()
    Image.new("RGB", (8, 8), (30, 200, 30)).save(made, form)
    return made.getvalue()


def _row(name: str):
    from utk_curio.backend.app.discovery.application.media import IndexRow

    return IndexRow(file_id="f" + "2" * 15, relpath=name, ext="png", kind="image", bytes=1, mtime="1")


def _in_media(store: str, names: tuple) -> None:
    """A picture at *names* below *store*'s media folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    path = media_dirs.media_work_root(store).joinpath(*names)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_a_picture())


#: Where a thumbnail's file is, who asks, and whom its read is made for.
THUMBNAILS = {
    "a-file-of-the-guest-accounts-own-runs-folder": (
        "guest", ("guest", ("kept", KEPT, "frames", "a.png")), "guest",
    ),
    "a-file-of-a-hosted-guests-own-folder": (
        "guest", ("guest", ("visitors", VISITOR, "kept", KEPT, "frames", "a.png")), "visitors",
    ),
    "a-cached-file-of-the-guest-account": (
        "guest", ("guest", ("objects", "imported.xabc", "a.png")), "visitors",
    ),
    "a-file-of-the-owners-folder-her-editor-reads": (
        EDITOR, (OWNER, ("kept", KEPT, "frames", "a.png")), OWNER,
    ),
    "a-sources-file-a-hosted-guest-reads": ("guest", None, "visitors"),
    "a-sources-file-an-account-reads": (OWNER, None, OWNER),
}


def _found_where(tmp_path, reader, held):
    """The file of one of :data:`THUMBNAILS`, as *reader* finds it: a
    source's file read in place when *held* is None, else a picture at
    *held* in a media folder."""
    from utk_curio.backend.app.discovery.application import media

    if held is None:
        source = tmp_path / "source" / "a.png"
        source.parent.mkdir(parents=True)
        source.write_bytes(_a_picture())
        return media.Located(dataset_id="imported.xabc", row=_row("a.png"), local=source, provider=None)
    store, names = held
    _in_media(store, names)
    return media.Located(
        dataset_id="imported.xabc", row=_row("a.png"), local=None, provider=None,
        store=store if store != reader else None, held=(store, names),
    )


@pytest.mark.parametrize("where", sorted(THUMBNAILS))
def test_a_thumbnail_is_drawn_for_the_account_whose_folder_holds_its_file(app, tmp_path, monkeypatch, where):
    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.application import media

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    reader, held, expected = THUMBNAILS[where]
    found = _found_where(tmp_path, reader, held)
    named = _reads_named(monkeypatch)

    drawn = media.thumbnail(SimpleNamespace(user_key=reader), found)

    assert drawn.read_bytes().startswith(media.JPEG_START)
    assert named == [expected]


@pytest.mark.parametrize("where", sorted(THUMBNAILS))
def test_an_agents_picture_is_drawn_for_the_account_its_thumbnail_is_drawn_for(app, tmp_path, monkeypatch, where):
    """The picture an agent sees of a collection's file is drawn by a read
    made for the account its thumbnail's read is made for."""
    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.application import media

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    reader, held, expected = THUMBNAILS[where]
    found = _found_where(tmp_path, reader, held)
    named = _reads_named(monkeypatch)

    drawn = media.picture(SimpleNamespace(user_key=reader), found, max_side=1600, max_bytes=1 << 20)

    assert media.jpeg_size(drawn) == (8, 8)
    assert named == [expected]


@pytest.mark.parametrize("asks, expected", [(None, None), (OWNER, OWNER), ("guest", "visitors")])
def test_a_sample_thumbnail_is_drawn_for_the_account_that_asks_and_for_none_of_a_public_source(
    app, tmp_path, monkeypatch, asks, expected,
):
    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.application import media

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    sample = tmp_path / "source" / "a.png"
    sample.parent.mkdir(parents=True)
    sample.write_bytes(_a_picture())

    class InPlace:
        def local_path(self, relpath):
            return str(sample.parent / relpath)

    named = _reads_named(monkeypatch)

    media.sample_thumbnail(
        SimpleNamespace(dir_name=SOURCE), InPlace(),
        SimpleNamespace(kind="image", relpath="a.png", bytes=sample.stat().st_size, mtime=1.0, etag=None),
        user_key=asks,
    )

    assert named == [expected]


def test_an_adds_reads_of_its_files_are_made_for_the_account_it_adds_for(
    client, user_and_token, app, discovery_dir, tmp_path, monkeypatch,
):
    """An add of a folder source's collection reads what its files say of
    themselves on a job's thread, which serves no request: each read names
    the account it adds for."""
    from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_files, write_source

    user, token = user_and_token
    root = write_files(tmp_path / "f", {"files/a.png": _a_picture(), "files/b.png": _a_picture()})
    write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
        {"id": "files", "name": "Files", "kind": "images", "path": "files/*"},
    ]))
    named = _reads_named(monkeypatch, details={"width": 8, "height": 8})
    auth = {"Authorization": f"Bearer {token}"}

    res = client.post(
        f"/api/discovery/sources/{SOURCE}/resources/{quote('files', safe='')}/acquire", headers=auth, json={},
    )
    assert res.status_code == 202, res.get_data(as_text=True)
    job_id = res.get_json()["jobId"]
    deadline = time.time() + 30
    job = {}
    while time.time() < deadline:
        job = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if job["status"] in ("completed", "failed", "refused", "cancelled"):
            break
        time.sleep(0.02)

    assert job.get("status") == "completed", job
    assert named == [str(user.id)]


@pytest.mark.parametrize("store, expected", [(OWNER, OWNER), ("guest", "visitors")])
def test_a_caches_reads_of_its_files_are_made_for_the_account_whose_folder_caches_them(
    app, tmp_path, monkeypatch, store, expected,
):
    """The details of a collection's cached clip are read for the account
    whose media folder caches it, and for the shared guest account's, the
    hosted guests' account."""
    import pandas as pd

    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.application import cache_collection

    from .test_cache_collection import CLIP, _index

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    dataset = _index(tmp_path, ["walks/a.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    folder = cache_collection.objects_dir(store, dataset["id"])
    (folder / cache_collection.cached_name(index["file_id"][0], index["ext"][0])).write_bytes(CLIP.read_bytes())
    named = _reads_named(monkeypatch, details={"duration_s": 1.0})

    cache_collection._read_cached_details(store, dataset)

    assert named == [expected]

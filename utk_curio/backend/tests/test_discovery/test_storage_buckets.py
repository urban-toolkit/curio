"""Buckets and Hugging Face repos, on the recorded corpus: no socket opens.

The shipped sources run on what ``scripts/record_discovery_fixtures.py``
recorded from the real endpoints. Pagination, caching and refusals run on a
small corpus built here, so each shape is exact and deliberate.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

import pytest

from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, workers_finish_first, write_source

REPO = Path(__file__).resolve().parents[4]
SENTINEL = "source.aws.sentinel-2-chicago@1"
HF = "source.huggingface.documentation-images@1"


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _fresh_listings():
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    yield
    scan.listings.reset()


def listing(client, auth, source):
    for _ in range(100):
        body = client.get(f"/api/discovery/sources/{source}/search", headers=auth).get_json()
        if body["sources"][0]["status"] != "scanning":
            return body
        time.sleep(0.05)
    raise AssertionError("the scan never finished")


def wait_for(client, auth, job_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if body["status"] in ("completed", "failed", "refused", "cancelled"):
            return body
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never finished")


def add(client, auth, source, resource_id):
    res = client.post(
        f"/api/discovery/sources/{source}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json={},
    )
    assert res.status_code == 202, res.get_data(as_text=True)
    return wait_for(client, auth, res.get_json()["jobId"])


class TestTheShippedBuckets:
    def test_sentinel_lists_its_scenes(self, client, auth, app, shipped_root, fixture_corpus):
        body = listing(client, auth, SENTINEL)
        assert body["sources"][0]["status"] == "ok", body["sources"]
        rows = {r["resourceId"]: r for r in body["resources"]}
        assert set(rows) == {"previews", "thumbnails"}
        # As recorded: two of the month's scenes carry no thumbnail.
        assert rows["previews"]["fileCount"] == 14
        assert rows["thumbnails"]["fileCount"] == 12
        assert rows["previews"]["kind"] == "rasters"

    def test_sentinel_previews_index_with_footprints_from_one_range_read(
        self, client, auth, app, shipped_root, fixture_corpus
    ):
        import geopandas as gpd

        job = add(client, auth, SENTINEL, "previews")
        assert job["status"] == "completed", job.get("error")
        index = gpd.read_parquet(job["dataset"]["path"])
        assert len(index) == 14
        assert index.geometry.notna().all()
        assert set(index["crs"]) == {"EPSG:32616"}
        assert job["dataset"]["collection"]["provider"] == "s3"

    def test_hugging_face_lists_and_indexes_its_images(self, client, auth, app, shipped_root, fixture_corpus):
        import pandas as pd

        rows = listing(client, auth, HF)["resources"]
        assert [r["resourceId"] for r in rows] == ["task-images"]
        assert rows[0]["fileCount"] == 47
        job = add(client, auth, HF, "task-images")
        assert job["status"] == "completed", job.get("error")
        index = pd.read_parquet(job["dataset"]["path"])
        assert len(index) == 47
        assert (index["width"] > 0).all()

    def test_an_agents_look_at_a_hugging_face_file_not_cached_fetches_nothing_and_says_to_cache_it(
        self, client, auth, app, shipped_root, fixture_corpus, user_and_token, monkeypatch,
    ):
        """A row of a Hugging Face collection whose files are not cached names
        a file that is not on this machine: an agent's look at the file the
        row names is refused, saying to cache the collection's files first,
        and nothing is fetched."""
        import pandas as pd

        from utk_curio.backend.app.agents.application import cell_files
        from utk_curio.backend.app.discovery.application import media
        from utk_curio.backend.app.discovery.providers.huggingface import HuggingFaceStorage
        from utk_curio.sandbox.util.collections import media_url

        job = add(client, auth, HF, "task-images")
        assert job["status"] == "completed", job.get("error")
        dataset = job["dataset"]
        file_id = pd.read_parquet(dataset["path"])["file_id"].iloc[0]
        fetched = []

        def fetch(*args, **_kwargs):
            fetched.append(args)
            raise AssertionError("an agent's look fetched a file that is not on this machine")

        monkeypatch.setattr(HuggingFaceStorage, "open", fetch)
        monkeypatch.setattr(HuggingFaceStorage, "stream", fetch)
        monkeypatch.setattr(media, "_fetched", fetch)
        asker, _token = user_and_token

        refused = cell_files.file_of_cell(asker, None, media_url(dataset["id"], file_id))

        assert isinstance(refused, cell_files.CellRefused), refused
        assert "cache the collection's files first" in refused.text and refused.status == 415, refused
        assert fetched == []


# ── a corpus built here ────────────────────────────────────────────────────

BUCKET = "https://bucket.example"


def _xml(keys, *, token=None):
    contents = "".join(
        f"<Contents><Key>{k}</Key><Size>{size}</Size><LastModified>2024-05-01T00:00:00.000Z</LastModified>"
        f"<ETag>\"e{i}\"</ETag></Contents>"
        for i, (k, size) in enumerate(keys)
    )
    truncated = "true" if token else "false"
    tail = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<IsTruncated>{truncated}</IsTruncated>{tail}{contents}</ListBucketResult>"
    )


@pytest.fixture()
def bucket_corpus(tmp_path, monkeypatch, discovery_dir):
    """A two-page bucket of two small CSVs and two images."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    root = tmp_path / "corpus"
    (root / "bucket").mkdir(parents=True)
    index = {}

    def entry(url, name, body, *, status=200, headers=None):
        path = root / "bucket" / name
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        index[url] = {"file": f"bucket/{name}", "status": status, "headers": headers or {}}

    head = (FIXTURES / "download" / "storage" / "head.jpg").read_bytes()
    tile = (REPO / "docs" / "examples" / "data" / "storage" / "orthos" / "2024" / "tile_0001.tif").read_bytes()
    first = f"{BUCKET}/?list-type=2&max-keys=1000&prefix=data%2F"
    entry(first, "page1.xml", _xml([("data/a/1.csv", 8), ("data/pics/x.jpg", len(head))], token="T/2"))
    entry(first + "&continuation-token=T%2F2", "page2.xml",
          _xml([("data/b/1.csv", 8), ("data/pics/y.jpg", len(head)), ("data/tiles/t.tif", len(tile))]))
    entry(f"{BUCKET}/data/tiles/t.tif", "t.tif", tile)
    # Adding one resource lists only under its own folder.
    entry(f"{BUCKET}/?list-type=2&max-keys=1000&prefix=data%2Fpics%2F", "pics.xml",
          _xml([("data/pics/x.jpg", len(head)), ("data/pics/y.jpg", len(head))]))
    entry(f"{BUCKET}/data/a/1.csv", "a.csv", "n\n1\n")
    entry(f"{BUCKET}/data/b/1.csv", "b.csv", "n\n2\n")
    for name in ("x.jpg", "y.jpg"):
        entry(f"{BUCKET}/data/pics/{name}", name, head)
        entry(f"{BUCKET}/data/pics/{name} bytes=0-65535", f"{name}.head", head, status=206)
    (root / "index.json").write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setenv(transport.ENV_FIXTURES, str(root))
    monkeypatch.setenv("CURIO_TESTING", "1")
    write_source(discovery_dir, "source.example.bucket@1", {
        "id": "source.example.bucket", "name": "Bucket", "version": "1.0.0",
        "compatibility": {"major": 1},
        "provider": {"type": "s3", "baseUrl": BUCKET, "options": {"prefix": "data/"}},
        "auth": {"mode": "public"},
        "resources": [
            {"id": "numbers", "name": "Numbers", "kind": "table", "format": "csv", "path": "{part}/1.csv"},
            {"id": "pics", "name": "Pictures", "kind": "images", "path": "pics/*"},
            {"id": "tiles", "name": "Tiles", "kind": "rasters", "path": "tiles/{tile}.tif"},
        ],
    })
    return root


def _a_thumbnails_url(client, auth, thumbnail_of):
    """The URL of the thumbnail of a file of :func:`bucket_corpus`'s bucket
    that is not on this machine, as *thumbnail_of* names it:
    ``a-collections-file``, an image of the collection its pictures are
    added as, not cached (``media.thumbnail``); ``a-sample``, the raster of
    its listing's tiles (``media.sample_thumbnail``)."""
    import pandas as pd

    if thumbnail_of == "a-sample":
        listing(client, auth, "source.example.bucket@1")
        return "/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles"
    job = add(client, auth, "source.example.bucket@1", "pics")
    assert job["status"] == "completed", job.get("error")
    dataset = job["dataset"]
    file_id = pd.read_parquet(dataset["path"])["file_id"].iloc[0]
    return f"/api/datasets/{dataset['id']}/media/{file_id}"


def _a_fetch_that_meets(met, number, monkeypatch):
    """The fetch of a thumbnail's file from the bucket meets the error
    *number* where *met* says: ``in-its-lookup``, the address check's
    lookup of the bucket's host, raised as Python raises a lookup's error
    of the system, the fetch going through the network transport
    (``S3Storage`` over ``HttpDiscoveryTransport``); ``in-its-connection``,
    a connection that cannot be made, raised as requests raises it, through
    that transport too; ``in-its-read``, the bucket's read of the file
    (``S3Storage.open``), as of one in its mount; ``in-its-folder``, the
    read inbox folder its bytes are written into (``reads.inbox_folder``);
    ``in-its-copy-here``, the file its bytes are written to for the read
    that draws it, in that folder (``media._fetched``)."""
    import os
    import tempfile

    import requests

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.agents.infrastructure import egress
    from utk_curio.backend.app.common import egress_policy
    from utk_curio.backend.app.discovery.infrastructure import transport
    from utk_curio.backend.app.discovery.providers.s3 import S3Storage

    unopened = OSError(number, os.strerror(number))
    if met == "in-its-folder":
        def no_folder():
            raise unopened

        monkeypatch.setattr(reads, "inbox_folder", no_folder)
    elif met == "in-its-lookup":
        def unlooked(_host):
            # As Python raises a lookup's error of the system: the error's own number.
            raise OSError(number, os.strerror(number))

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", unlooked)
    elif met == "in-its-connection":
        def unreached(url, **_kwargs):
            try:
                raise unopened
            except OSError as dialled:
                # As requests raises it: while handling the error, which it carries.
                raise requests.exceptions.ConnectionError(dialled)

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress, "download", unreached)
    elif met == "in-its-read":
        def unread(self, relpath, **_kwargs):
            raise unopened

        monkeypatch.setattr(S3Storage, "open", unread)
    else:
        real_named_temporary_file = tempfile.NamedTemporaryFile

        def unwritten(*args, **kwargs):
            if Path(kwargs.get("dir") or ".").parent.name == "read-inbox":
                raise unopened
            return real_named_temporary_file(*args, **kwargs)

        monkeypatch.setattr(tempfile, "NamedTemporaryFile", unwritten)


def _read_inbox_folders_not_removed(monkeypatch) -> list:
    """The removal of each read inbox folder (``reads.inbox_folder``) once
    its read is done meets the folder as busy, so the folder stays; every
    other removal, the files a folder holds among them, goes on. The list
    returned names each folder whose removal was refused, in its order."""
    import errno
    import os

    refused, real_rmdir = [], os.rmdir

    def rmdir(path, *args, **kwargs):
        # shutil.rmtree removes a folder's top by its whole path, what it holds by names.
        named = os.fspath(path)
        if os.path.isabs(named) and os.path.basename(os.path.dirname(named)) == "read-inbox":
            refused.append(named)
            raise OSError(errno.EBUSY, os.strerror(errno.EBUSY), named)
        return real_rmdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", rmdir)
    return refused


class TestABucket:
    def test_listing_follows_the_continuation_token(self, client, auth, app, bucket_corpus):
        rows = {r["resourceId"]: r for r in listing(client, auth, "source.example.bucket@1")["resources"]}
        assert rows["numbers"]["fileCount"] == 2 and rows["pics"]["fileCount"] == 2

    def test_a_listing_past_its_pages_says_it_was_cut_short(self, client, auth, app, bucket_corpus, monkeypatch):
        from utk_curio.backend.app.discovery.providers import s3

        # The bucket's files are two pages, one past a bound of one.
        monkeypatch.setattr(s3, "MAX_PAGES", 1)
        body = listing(client, auth, "source.example.bucket@1")

        assert body["truncated"] is True, "the listing stopped at its first page of two, and did not say so"
        assert body.get("cutShort") == (
            "This source holds more files than are listed here: a folder's listing stops at 1 page."
        )

    def test_a_listing_as_long_as_its_pages_is_whole(self, client, auth, app, bucket_corpus, monkeypatch):
        from utk_curio.backend.app.discovery.providers import s3

        monkeypatch.setattr(s3, "MAX_PAGES", 2)
        body = listing(client, auth, "source.example.bucket@1")

        assert body["truncated"] is False and body.get("cutShort") is None
        rows = {r["resourceId"]: r for r in body["resources"]}
        assert rows["numbers"]["fileCount"] == 2 and rows["tiles"]["fileCount"] == 1

    def test_a_rasters_thumbnail_is_drawn_before_it_is_cached(self, client, auth, app, bucket_corpus):
        listing(client, auth, "source.example.bucket@1")
        res = client.get("/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles", headers=auth)
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.mimetype == "image/jpeg"

    def test_a_thumbnail_the_address_check_refuses_answers_502_with_the_host_and_the_reason(
        self, client, auth, app, bucket_corpus, monkeypatch, caplog,
    ):
        """A sample's thumbnail fetched from a bucket whose host the check
        refuses answers 502 with the refusal's whole words, the host and the
        policy's reason, as each route of the Discovery Catalog answers a
        refusal, and never the address, which the server's log has. The
        listing comes from the recorded corpus; the thumbnail's fetch goes
        through the network transport, whose stand-in lookup resolves the
        bucket's host to a private address."""
        import logging

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        listing(client, auth, "source.example.bucket@1")
        host, address = urlsplit(BUCKET).hostname, "10.213.17.43"

        def _resolve(name):
            if name == host:
                return [address]
            raise OSError(f"no stand-in answer for {name}")

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        caplog.set_level(logging.WARNING, logger=egress_policy.log.name)
        res = client.get("/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles", headers=auth)

        assert res.status_code == 502, res.get_data(as_text=True)
        words = res.get_json()["error"]
        assert words.startswith("refused by the egress policy: "), words
        assert f"'{host}'" in words and "non-public address" in words, words
        assert address not in words, words
        messages = [record.getMessage() for record in caplog.records]
        assert any(host in message and address in message for message in messages), messages

    @pytest.mark.parametrize("answer", ["a-name-error", "a-non-public-address"])
    @pytest.mark.parametrize("thumbnail_of", ["a-collections-file", "a-sample"])
    def test_a_thumbnail_whose_buckets_host_does_not_resolve_or_is_not_public_answers_502(
        self, client, auth, app, bucket_corpus, monkeypatch, thumbnail_of, answer,
    ):
        """The thumbnail of a bucket's file that is not on this machine whose
        fetch's lookup of the bucket's host answers, a name that does not
        resolve or an address that is not public, answers 502 with the
        address check's refusal, as each route of the Discovery Catalog
        answers one: only a lookup that cannot be made now answers 503."""
        import socket

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        host = urlsplit(BUCKET).hostname
        url = _a_thumbnails_url(client, auth, thumbnail_of)

        def _resolve(_name):
            if answer == "a-name-error":
                raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
            return ["10.213.17.43"]

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        res = client.get(url, headers=auth)

        assert res.status_code == 502, res.get_data(as_text=True)
        words = res.get_json()["error"]
        if answer == "a-name-error":
            assert words.startswith("refused by the egress policy: the host does not resolve: "), words
        else:
            refused = f"host '{host}' resolves to a non-public address - refused"
            assert words == f"refused by the egress policy: {refused}", words

    @pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
    @pytest.mark.parametrize("met", ["in-its-lookup", "in-its-connection", "in-its-read", "in-its-copy-here"])
    @pytest.mark.parametrize("thumbnail_of", ["a-collections-file", "a-sample"])
    def test_a_thumbnail_whose_fetch_cannot_be_made_now_answers_503(
        self, client, auth, app, bucket_corpus, monkeypatch, thumbnail_of, met, error,
    ):
        """The thumbnail of a bucket's file that is not on this machine, of a
        collection added from the bucket or of a sample of its listing, whose
        fetch this process cannot make now, out of open files or memory, or
        a bucket's mount gone, met in the lookup of the bucket's host, in the
        fetch's connection, in the bucket's read of the file or in the copy
        of its bytes written for the read that draws it, answers 503, as a
        thumbnail that cannot be drawn now: that says nothing of the file,
        which can be drawn later."""
        import errno
        import os

        number = getattr(errno, error)
        url = _a_thumbnails_url(client, auth, thumbnail_of)
        _a_fetch_that_meets(met, number, monkeypatch)

        res = client.get(url, headers=auth)

        assert res.status_code == 503, res.get_data(as_text=True)
        words = res.get_json()["error"]
        assert "cannot be drawn now" in words and os.strerror(number) in words, words

    @pytest.mark.parametrize("met, error", [
        ("in-its-folder", "ENOSPC"), ("in-its-folder", "EACCES"), ("in-its-copy-here", "ENOSPC"),
        ("in-its-copy-here", "EIO"),
    ])
    @pytest.mark.parametrize("thumbnail_of", ["a-collections-file", "a-sample"])
    def test_a_thumbnail_whose_fetched_copy_cannot_be_made_answers_503(
        self, client, auth, app, bucket_corpus, monkeypatch, thumbnail_of, met, error,
    ):
        """The thumbnail of a bucket's file that is not on this machine, of a
        collection added from the bucket or of a sample of its listing, whose
        read inbox folder, or the copy of the file's bytes written there for
        the read that draws it, this server cannot make or write, an
        ``OSError`` whatever its number, out of room, a folder it may not
        write or an input or output error, answers 503, as a thumbnail that
        cannot be drawn now: that
        folder and that copy are the server's own, and their failure says
        nothing of the file, which can be drawn later."""
        import errno
        import os

        number = getattr(errno, error)
        url = _a_thumbnails_url(client, auth, thumbnail_of)
        _a_fetch_that_meets(met, number, monkeypatch)

        res = client.get(url, headers=auth)

        assert res.status_code == 503, res.get_data(as_text=True)
        words = res.get_json()["error"]
        assert "cannot be drawn now" in words and os.strerror(number) in words, words

    @pytest.mark.parametrize("met, error, status", [
        ("in-its-connection", "ECONNREFUSED", 404), ("in-its-read", "EACCES", 415),
    ])
    @pytest.mark.parametrize("thumbnail_of", ["a-collections-file", "a-sample"])
    def test_any_other_failure_of_a_thumbnails_fetch_answers_404_or_415(
        self, client, auth, app, bucket_corpus, monkeypatch, thumbnail_of, met, error, status,
    ):
        """Any other failure of the fetch of a thumbnail's file answers as
        that failure does: a refused connection, 404, as a file its bucket
        did not serve; a permission error in the bucket's read of the file,
        415, as a file that could not be drawn. Only an open that cannot be
        made now answers 503, and so does a failure of the folder or the
        copy this server writes the file's bytes into."""
        import errno
        import os

        number = getattr(errno, error)
        url = _a_thumbnails_url(client, auth, thumbnail_of)
        _a_fetch_that_meets(met, number, monkeypatch)

        res = client.get(url, headers=auth)

        assert res.status_code == status, res.get_data(as_text=True)
        words = res.get_json()["error"]
        assert os.strerror(number) in words, words

    @pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO"])
    @pytest.mark.parametrize("made", ["its-folder", "its-copy"])
    def test_an_add_whose_copy_of_a_files_first_bytes_cannot_be_made_fails_and_adds_nothing(
        self, client, auth, app, bucket_corpus, monkeypatch, made, error,
    ):
        """An add of a bucket's images whose read inbox folder, or the copy
        of a file's first bytes written there for the read of its details,
        this server cannot make or write, an ``OSError`` whatever its number,
        out of room or of its quota or an input or output error, fails as an
        add whose read
        cannot be made now does, in words that say so, and adds no dataset:
        that folder and that copy are the server's own, their failure says
        nothing of the files, and adding again reads them."""
        import errno
        import os

        from utk_curio.backend.app import reads
        from utk_curio.backend.app.discovery.application import index_collection

        number = getattr(errno, error)

        def unmade(*_args):
            raise OSError(number, os.strerror(number))

        if made == "its-folder":
            monkeypatch.setattr(reads, "inbox_folder", unmade)
        else:
            monkeypatch.setattr(index_collection, "_written", unmade)

        job = add(client, auth, "source.example.bucket@1", "pics")

        assert job["status"] == "failed", job
        assert "Could not make a copy of" in job["error"] and os.strerror(number) in job["error"], job["error"]
        listed = client.get("/api/datasets/catalog", headers=auth).get_json()["items"]
        added = [
            item for item in listed
            if (item.get("discoverySource") or {}).get("sourceId") == "source.example.bucket@1"
        ]
        assert added == [], f"a failed add added {added}"

    def test_a_thumbnails_read_folders_that_cannot_be_removed_stay_and_the_log_names_them(
        self, client, auth, app, bucket_corpus, monkeypatch, caplog,
    ):
        """A sample's thumbnail of a bucket's raster that is not on this
        machine, fetched into a read inbox folder and drawn into another
        (``media._held_source``, ``media._draw``), whose two folders cannot
        be removed once its read is done, is drawn all the same, and the log
        names each folder left in the inbox, which the next start empties
        (``reads.empty_the_inbox``)."""
        import logging

        from utk_curio.backend.app import reads

        listing(client, auth, "source.example.bucket@1")
        refused = _read_inbox_folders_not_removed(monkeypatch)
        caplog.set_level(logging.WARNING, logger=reads.__name__)

        res = client.get("/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles", headers=auth)

        assert res.status_code == 200, res.get_data(as_text=True)
        assert len(refused) == 2, refused
        logged = [record.getMessage() for record in caplog.records if record.name == reads.__name__]
        for folder in refused:
            assert any(folder in line for line in logged), (folder, logged)

    def test_an_adds_read_folder_that_cannot_be_removed_stays_and_the_log_names_it(
        self, client, auth, app, bucket_corpus, monkeypatch, caplog,
    ):
        """An add of a bucket's images that are not on this machine, whose
        files' first bytes are copied into a read inbox folder for the read
        of their details (``index_collection._probed``), whose folder cannot
        be removed once that read is done, adds them all the same, and the
        log names the folder left in the inbox, which the next start empties
        (``reads.empty_the_inbox``)."""
        import logging

        from utk_curio.backend.app import reads

        refused = _read_inbox_folders_not_removed(monkeypatch)
        caplog.set_level(logging.WARNING, logger=reads.__name__)

        job = add(client, auth, "source.example.bucket@1", "pics")

        assert job["status"] == "completed", job.get("error")
        assert len(refused) == 1, refused
        logged = [record.getMessage() for record in caplog.records if record.name == reads.__name__]
        assert any(refused[0] in line for line in logged), (refused, logged)

    @pytest.mark.parametrize("error", ["ENOSPC", "EACCES"])
    def test_a_samples_thumbnail_whose_cache_folder_cannot_be_made_answers_503(
        self, client, auth, app, bucket_corpus, monkeypatch, error,
    ):
        """A sample's thumbnail of a bucket's raster, whose folder in the
        source's cache of its samples' thumbnails (``media.sample_thumbnail``)
        cannot be made, an ``OSError`` whatever its number, out of room or a
        folder it may not write, answers 503 in words that say so and name no
        folder: that
        folder is the server's own, and its failure says nothing of the file,
        which can be drawn later."""
        import errno
        import os

        number = getattr(errno, error)
        listing(client, auth, "source.example.bucket@1")
        real_mkdir = Path.mkdir

        def mkdir(self, *args, **kwargs):
            if self.name == "samples" and "discovery-cache" in self.parts:
                raise OSError(number, os.strerror(number), str(self))
            return real_mkdir(self, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", mkdir)

        res = client.get("/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles", headers=auth)

        assert res.status_code == 503, res.get_data(as_text=True)
        words = res.get_json()["error"]
        assert "cannot be drawn now: its picture could not be kept" in words, words
        assert os.strerror(number) in words and "discovery-cache" not in words, words

    def test_its_tables_combine_like_a_folders(self, client, auth, app, bucket_corpus):
        import pandas as pd

        job = add(client, auth, "source.example.bucket@1", "numbers")
        assert job["status"] == "completed", job.get("error")
        frame = pd.read_parquet(job["dataset"]["path"])
        assert sorted(frame["n"]) == [1, 2] and sorted(frame["part"]) == ["a", "b"]

    def test_images_are_indexed_then_cached_on_request(self, client, auth, app, bucket_corpus):
        from utk_curio.backend.app.discovery.application import cache_collection
        from utk_curio.backend.app.discovery.infrastructure import storage
        import pandas as pd

        job = add(client, auth, "source.example.bucket@1", "pics")
        assert job["status"] == "completed", job.get("error")
        dataset = job["dataset"]
        index = pd.read_parquet(dataset["path"])
        assert index["gps_lat"].notna().all()  # from the head's EXIF
        res = client.post(f"/api/discovery/collections/{dataset['id']}/cache", headers=auth)
        assert res.status_code == 202, res.get_data(as_text=True)
        cached = wait_for(client, auth, res.get_json()["jobId"])
        assert cached["status"] == "completed", cached.get("error")
        assert cached["itemsDone"] == 2
        status = client.get(f"/api/discovery/collections/{dataset['id']}", headers=auth).get_json()
        assert status["local"] is False and status["cachedFiles"] == status["fileCount"] == 2
        assert [s["kind"] for s in status["samples"]] == ["image", "image"]
        user_key = "1"
        for row in index.itertuples():
            path = cache_collection.cached_file(user_key, dataset["id"], row.file_id, row.ext)
            assert path is not None and path.stat().st_size == row.bytes

    def test_a_cache_answers_with_its_job_as_it_began_however_fast_it_ends(
        self, client, auth, app, bucket_corpus, monkeypatch
    ):
        job = add(client, auth, "source.example.bucket@1", "pics")
        workers_finish_first(monkeypatch)
        res = client.post(f"/api/discovery/collections/{job['dataset']['id']}/cache", headers=auth)
        started = res.get_json()
        assert res.status_code == 202, started
        assert (started["status"], started["itemsDone"]) == ("queued", 0), started
        cached = wait_for(client, auth, started["jobId"])
        assert (cached["status"], cached["itemsDone"]) == ("completed", 2), cached

    def test_the_cache_cap_refuses_before_downloading(self, client, auth, app, bucket_corpus, monkeypatch):
        job = add(client, auth, "source.example.bucket@1", "pics")
        status = client.get(f"/api/discovery/collections/{job['dataset']['id']}", headers=auth).get_json()
        assert status["cachedFiles"] == 0 and status["fileCount"] == 2
        monkeypatch.setenv("CURIO_MEDIA_CACHE_MAX_GB", "0")
        res = client.post(f"/api/discovery/collections/{job['dataset']['id']}/cache", headers=auth)
        cached = wait_for(client, auth, res.get_json()["jobId"])
        assert cached["status"] == "failed" and "CURIO_MEDIA_CACHE_MAX_GB" in cached["error"]

    def test_a_folder_collection_needs_no_cache(self, client, auth, app, shipped_root):
        job = add(client, auth, "source.curio.example-storage@1", "noise")
        res = client.post(f"/api/discovery/collections/{job['dataset']['id']}/cache", headers=auth)
        assert res.status_code == 400
        assert "already on this machine" in res.get_json()["error"]
        status = client.get(f"/api/discovery/collections/{job['dataset']['id']}", headers=auth).get_json()
        assert status["local"] is True and status["cachedFiles"] == status["fileCount"] == 3

    def test_a_status_is_only_for_ones_own_collection(self, client, auth, app, shipped_root):
        assert client.get("/api/discovery/collections/imported.xnope@1", headers=auth).status_code == 404
        assert client.get("/api/discovery/collections/imported.xnope@1").status_code == 401


# ── a bucket of walks, one larger than a cached file may be by default ─────

#: Over the 4 GiB a cached file may hold when the operator sets no limit.
OVER_THE_FILE_LIMIT = 5 * 1024**3


@pytest.fixture()
def walks_bucket(tmp_path, monkeypatch, discovery_dir):
    """Two videos: a.mp4, a real clip, then b.mp4, listed at 5 GiB.

    b.mp4's recorded body is the same small clip, so a cache that lets it
    through ends rather than fetching 5 GiB.
    """
    from utk_curio.backend.app.discovery.infrastructure import transport

    root = tmp_path / "corpus"
    (root / "bucket").mkdir(parents=True)
    clip = (REPO / "docs" / "examples" / "data" / "storage" / "survey" / "2025" / "clip_01.mp4").read_bytes()
    (root / "bucket" / "walks.xml").write_text(
        _xml([("data/walks/a.mp4", len(clip)), ("data/walks/b.mp4", OVER_THE_FILE_LIMIT)]),
        encoding="utf-8",
    )
    (root / "bucket" / "clip.mp4").write_bytes(clip)
    index = {
        f"{BUCKET}/?list-type=2&max-keys=1000&prefix=data%2Fwalks%2F": {"file": "bucket/walks.xml"},
        f"{BUCKET}/data/walks/a.mp4": {"file": "bucket/clip.mp4"},
        f"{BUCKET}/data/walks/b.mp4": {"file": "bucket/clip.mp4"},
    }
    (root / "index.json").write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setenv(transport.ENV_FIXTURES, str(root))
    monkeypatch.setenv("CURIO_TESTING", "1")
    # The limits a deployment has when its operator sets none.
    monkeypatch.delenv("CURIO_MEDIA_CACHE_MAX_GB", raising=False)
    monkeypatch.delenv("CURIO_MEDIA_CACHE_MAX_FILE_GB", raising=False)
    write_source(discovery_dir, "source.example.walks@1", {
        "id": "source.example.walks", "name": "Walks", "version": "1.0.0",
        "compatibility": {"major": 1},
        "provider": {"type": "s3", "baseUrl": BUCKET, "options": {"prefix": "data/"}},
        "auth": {"mode": "public"},
        "resources": [{"id": "walks", "name": "Walks", "kind": "videos", "path": "walks/{walk}.mp4"}],
    })
    return root


def _cache(client, auth, dataset_id):
    res = client.post(f"/api/discovery/collections/{dataset_id}/cache", headers=auth)
    assert res.status_code == 202, res.get_data(as_text=True)
    return wait_for(client, auth, res.get_json()["jobId"])


class TestTheLimitOnOneCachedFile:
    def test_a_file_over_it_refuses_the_cache_before_any_file_is_fetched(
        self, client, auth, app, walks_bucket, user_and_token
    ):
        from utk_curio.backend.app.discovery.application import cache_collection

        user, _token = user_and_token
        job = add(client, auth, "source.example.walks@1", "walks")
        assert job["status"] == "completed", job.get("error")
        dataset_id = job["dataset"]["id"]

        cached = _cache(client, auth, dataset_id)

        assert cached["status"] == "failed", cached
        # Refused up front: a.mp4, which comes first and fits, was not copied
        # either, so no cache is left half done.
        assert cache_collection.cached_count(str(user.id), dataset_id) == (0, 0)
        # The message names the file, its size and the limit it is over.
        error = cached["error"]
        assert "walks/b.mp4" in error and f"{OVER_THE_FILE_LIMIT:,} bytes" in error, error
        assert f"{4 * 1024**3:,}" in error and "CURIO_MEDIA_CACHE_MAX_FILE_GB" in error, error

    def test_the_operator_raises_it_with_media_cache_max_file_gb(
        self, client, auth, app, walks_bucket, user_and_token, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import cache_collection

        user, _token = user_and_token
        monkeypatch.setenv("CURIO_MEDIA_CACHE_MAX_FILE_GB", "6")
        job = add(client, auth, "source.example.walks@1", "walks")
        dataset_id = job["dataset"]["id"]

        cached = _cache(client, auth, dataset_id)

        assert cached["status"] == "completed", cached.get("error")
        assert cache_collection.cached_count(str(user.id), dataset_id)[0] == 2


class TreePages:
    """Hugging Face's tree API over *pages* pages of one image each: each page
    but the last names the next in a ``Link`` header on the site itself, or,
    for page *elsewhere*, at the same path on another site."""

    def __init__(self, base: str, pages: int, *, elsewhere: int | None = None):
        self.base = base
        self.pages = pages
        self.elsewhere = elsewhere
        self.asked: list[str] = []

    def get_page(self, url, *, credential=None, headers=None):
        self.asked.append(url)
        page = int(dict(parse_qsl(urlsplit(url).query)).get("cursor", "0"))
        body = json.dumps([
            {"type": "file", "path": f"transformers/tasks/{page:03d}.png", "size": 10, "oid": f"o{page}"},
        ])
        if page + 1 == self.pages:
            return body, {}
        following = url.split("&cursor=")[0] + f"&cursor={page + 1}"
        if page == self.elsewhere:
            following = "https://elsewhere.example" + following[len(self.base):]
        return body, {"Link": f'<{following}>; rel="next"'}


def hugging_face_scan(pages: int, *, elsewhere: int | None = None):
    """The shipped Hugging Face source scanned over :class:`TreePages`."""
    from utk_curio.backend.app.discovery.application import scan
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.backend.app.discovery.providers.huggingface import HuggingFaceStorage

    manifest = load_source_manifest(REPO / "discovery" / HF)
    tree = TreePages(manifest.provider.base_url, pages, elsewhere=elsewhere)
    return scan.scan(manifest, HuggingFaceStorage(manifest, tree)), tree


class TestHuggingFacePagination:
    def test_the_link_header_is_followed_only_on_the_hub(self):
        from utk_curio.backend.app.discovery.providers.huggingface import _next_link

        base = "https://huggingface.co"
        assert _next_link({"Link": f'<{base}/api/x?cursor=2>; rel="next"'}, base) == f"{base}/api/x?cursor=2"
        assert _next_link({"link": '<https://evil.example/x>; rel="next"'}, base) is None
        assert _next_link({}, base) is None

    def test_a_listing_past_its_pages_says_it_was_cut_short(self, monkeypatch):
        from utk_curio.backend.app.discovery.providers import huggingface

        # Three pages, one past a bound of two.
        monkeypatch.setattr(huggingface, "MAX_PAGES", 2)
        result, tree = hugging_face_scan(3)

        assert len(tree.asked) == 2
        assert [len(group.files) for group in result.groups] == [2]
        assert result.truncated, (
            "the repository was listed to its second page of three, and the listing did not say it was cut short"
        )

    def test_a_listing_as_long_as_its_pages_is_whole(self, monkeypatch):
        from utk_curio.backend.app.discovery.providers import huggingface

        monkeypatch.setattr(huggingface, "MAX_PAGES", 3)
        result, tree = hugging_face_scan(3)

        assert len(tree.asked) == 3
        assert [len(group.files) for group in result.groups] == [3]
        assert not result.truncated

    def test_a_listing_whose_next_page_is_on_another_site_says_it_stopped_and_why(self):
        from utk_curio.backend.app.discovery.application import scan

        # Three pages, and the second names the third on another site.
        result, tree = hugging_face_scan(3, elsewhere=1)

        # The page on the other site is never asked for.
        assert len(tree.asked) == 2 and all(url.startswith(tree.base + "/") for url in tree.asked)
        assert [len(group.files) for group in result.groups] == [2]
        assert result.truncated, (
            "the repository was listed to its second page of three, whose next page is on another site, "
            "and the listing did not say it stopped"
        )
        assert scan.cut_short_text(result.stopped_at) == (
            "This source holds more files than are listed here: a listing stops after 2 pages, "
            "because its next page is not at the source's address."
        )

    def test_an_add_from_a_listing_that_stopped_there_is_refused_and_says_why(self, app):
        from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.app.discovery.providers.huggingface import HuggingFaceStorage
        from utk_curio.backend.tests.test_discovery.test_listing_by_folder import an_add

        manifest = load_source_manifest(REPO / "discovery" / HF)
        tree = TreePages(manifest.provider.base_url, 3, elsewhere=1)
        with pytest.raises(DownloadTooLarge) as refused:
            an_add(HuggingFaceStorage(manifest, tree)).acquire(manifest, "task-images")

        assert str(refused.value) == (
            "Transformers task images has a listing that stops after 2 pages, "
            "because its next page is not at the source's address"
        )


class TestMediaDirectories:
    def test_without_isolation_they_are_in_the_users_store(self, app, monkeypatch):
        from utk_curio.backend.app.common.user_storage import users_base
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        monkeypatch.setenv("CURIO_ISOLATION", "off")
        assert media_dirs.media_work_root("1") == users_base() / "1" / "media"

    def test_under_isolation_they_are_in_the_users_exec_scratch(self, app, monkeypatch, tmp_path):
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / ".curio" / "data"))
        root = media_dirs.media_work_root("1")
        assert root == tmp_path / ".curio" / "exec-scratch" / "users" / "1" / "media"


class TestARefusedListingGivesTheHostAndThePolicysReason:
    """A bucket whose host resolves to an address the address check refuses
    fails its scan, and the source's leg gives the host and the policy's
    reason. The server's log has the address."""

    def test_a_bucket_whose_host_the_check_refuses_fails_its_scan_with_the_host_and_the_reason(
        self, client, auth, app, discovery_dir, monkeypatch, caplog,
    ):
        """The scan lists the bucket through the network transport, whose
        request the real check refuses: the stand-in lookup resolves the
        bucket's host to a private address."""
        import logging

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        host, address = "scan-bucket.example", "10.213.17.43"

        def _resolve(name):
            if name == host:
                return [address]
            raise OSError(f"no stand-in answer for {name}")

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        write_source(discovery_dir, "source.test.scan-bucket@1", {
            "id": "source.test.scan-bucket", "name": "Scanned Bucket", "version": "1.0.0",
            "compatibility": {"major": 1},
            "provider": {"type": "s3", "baseUrl": f"https://{host}", "options": {"prefix": "data/"}},
            "auth": {"mode": "public"},
            "resources": [
                {"id": "numbers", "name": "Numbers", "kind": "table", "format": "csv", "path": "{part}/1.csv"},
            ],
        })
        caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
        leg = listing(client, auth, "source.test.scan-bucket@1")["sources"][0]
        assert leg["status"] == "failed", leg
        assert address not in leg["detail"], leg
        assert host in leg["detail"] and "non-public address" in leg["detail"], leg
        messages = [record.getMessage() for record in caplog.records]
        assert any(host in message and address in message for message in messages), messages


#: A bucket of the search's tests, whose host the address check refuses.
_SEARCHED_ID = "source.test.search-bucket"
_SEARCHED = f"{_SEARCHED_ID}@1"
_SEARCHED_HOST, _SEARCHED_ADDRESS = "search-bucket.example", "10.213.17.43"


class _HeldLookup:
    """The address check's lookup, stood in for: the bucket's host resolves
    to a private address, and any other name to none. While :attr:`held` is
    on, each lookup waits until :attr:`released` is set, ten seconds at
    most, so the scan that asked stays running."""

    def __init__(self) -> None:
        self.held = False
        self.released = threading.Event()

    def __call__(self, name):
        if name != _SEARCHED_HOST:
            raise OSError(f"no stand-in answer for {name}")
        if self.held:
            self.released.wait(10)
        return [_SEARCHED_ADDRESS]


class TestASearchAcrossSourcesGivesAFailedScansWords:
    """The search across sources never waits for a bucket's scan. A bucket
    whose last scan failed, scanned again, reads as failed while that scan
    runs, with the last one's words, the host and the policy's reason, never
    the address, and as rescanning, so the page asks again; once the new
    scan ends well, a search reads its rows. A bucket scanned for the first
    time reads as scanning, with no words."""

    @staticmethod
    def _refused_bucket(discovery_dir, monkeypatch) -> _HeldLookup:
        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        lookup = _HeldLookup()
        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", lookup)
        write_source(discovery_dir, _SEARCHED, {
            "id": _SEARCHED_ID, "name": "Searched Bucket", "version": "1.0.0",
            "compatibility": {"major": 1},
            "provider": {"type": "s3", "baseUrl": f"https://{_SEARCHED_HOST}", "options": {"prefix": "data/"}},
            "auth": {"mode": "public"},
            "resources": [
                {"id": "numbers", "name": "Numbers", "kind": "table", "format": "csv", "path": "{part}/1.csv"},
            ],
        })
        return lookup

    @staticmethod
    def _searched_leg(client, auth) -> dict:
        """The bucket's leg of a search across sources."""
        body = client.get("/api/discovery/search?q=numbers", headers=auth).get_json()
        legs = [leg for leg in body["sources"] if leg["sourceId"] in (_SEARCHED_ID, _SEARCHED)]
        assert len(legs) == 1, body["sources"]
        return legs[0]

    @staticmethod
    def _scans_end() -> None:
        from utk_curio.backend.app.discovery.application import scan

        for state in list(scan.listings._states.values()):
            assert state.done.wait(10), "a scan of the bucket did not end"

    def test_a_first_scan_reads_as_scanning_with_no_words(self, client, auth, app, discovery_dir, monkeypatch):
        lookup = self._refused_bucket(discovery_dir, monkeypatch)
        lookup.held = True
        try:
            leg = self._searched_leg(client, auth)
        finally:
            lookup.released.set()
            self._scans_end()

        assert {key: value for key, value in leg.items() if key != "sourceId"} == {"status": "scanning"}, leg

    def test_a_failed_scan_scanned_again_reads_as_failed_with_its_words(
        self, client, auth, app, discovery_dir, monkeypatch,
    ):
        lookup = self._refused_bucket(discovery_dir, monkeypatch)
        failed = listing(client, auth, _SEARCHED)["sources"][0]
        assert failed["status"] == "failed", failed
        lookup.held = True
        try:
            leg = self._searched_leg(client, auth)
        finally:
            lookup.released.set()
            self._scans_end()

        assert {key: value for key, value in leg.items() if key != "sourceId"} == {
            "status": "failed", "detail": failed["detail"], "rescanning": True}, leg
        assert _SEARCHED_HOST in leg["detail"] and "non-public address" in leg["detail"], leg
        assert _SEARCHED_ADDRESS not in leg["detail"], leg

    def test_a_failed_scan_whose_new_scan_ends_well_reads_ok_with_its_rows(
        self, client, auth, app, discovery_dir, monkeypatch, tmp_path,
    ):
        """The recorded corpus comes back on after the first scan failed: the
        search that follows starts the new scan on it, and once that scan
        ends, a search reads the bucket's rows."""
        from utk_curio.backend.app.discovery.infrastructure import transport

        self._refused_bucket(discovery_dir, monkeypatch)
        failed = listing(client, auth, _SEARCHED)["sources"][0]
        assert failed["status"] == "failed", failed
        root = tmp_path / "corpus"
        (root / "bucket").mkdir(parents=True)
        (root / "bucket" / "page.xml").write_text(_xml([("data/a/1.csv", 8), ("data/b/1.csv", 8)]), encoding="utf-8")
        page = f"https://{_SEARCHED_HOST}/?list-type=2&max-keys=1000&prefix=data%2F"
        (root / "index.json").write_text(
            json.dumps({page: {"file": "bucket/page.xml", "status": 200, "headers": {}}}), encoding="utf-8")
        monkeypatch.setenv(transport.ENV_FIXTURES, str(root))
        monkeypatch.setenv("CURIO_TESTING", "1")

        # This search starts the new scan, on the corpus, and does not wait.
        self._searched_leg(client, auth)
        self._scans_end()
        body = client.get("/api/discovery/search?q=numbers", headers=auth).get_json()

        legs = [leg for leg in body["sources"] if leg["sourceId"] in (_SEARCHED_ID, _SEARCHED)]
        assert [{key: value for key, value in leg.items() if key != "sourceId"} for leg in legs] == [
            {"status": "ok", "count": 1}], body["sources"]
        rows = [row for row in body["resources"] if row["sourceId"] in (_SEARCHED_ID, _SEARCHED)]
        assert [(row["resourceId"], row["fileCount"]) for row in rows] == [("numbers", 2)], rows

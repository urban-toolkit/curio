"""A link in an account's media folder, or where it belongs, is not
followed: the server makes and fills the folders in it, and hands what it
puts there to the execution account, without following one. A file there is
served and drawn only as the file that was found and checked, opened once.
Its cached files are counted and sized within a budget of entries, and
their size is not known while a folder or a file of them cannot be read.
Counted while a file of them or their folder cannot be read, they read
fewer, and a cache then started fetches no file. A cache leaves a cached
file it cannot look up as found, fetches the others and says how many it
left; it fetches none while what an earlier cache left half fetched cannot
be removed; and the details of the other cached files are read while one
cannot be looked up."""

from __future__ import annotations

import errno
import io
import os
from pathlib import Path

import pytest

from utk_curio.backend.tests._support import folder_links, sandbox_reads
from utk_curio.backend.tests._support.folder_links import Reached, elsewhere, refused_or_done, snapshot

from .test_acquire import acquire, wait_for
from .test_cache_collection import CLIP, _Bucket, _index
from .test_mapillary import RECORDED, SECRET, SOURCE
from .test_storage_media import a_runs_folder, collection, file_id_of, kept_of

#: The account whose media folder the tests use.
KEY = "7"

#: The colours of a file a run derived and of one elsewhere, told apart in
#: a thumbnail.
GREEN, RED = (30, 200, 30), (200, 30, 30)


@pytest.fixture(autouse=True)
def _fresh_listings():
    from utk_curio.backend.app.discovery.application import media, scan

    scan.listings.reset()
    media.index_cache._rows.clear()
    yield
    scan.listings.reset()


@pytest.fixture()
def confined(app, monkeypatch):
    """Node code confined as a hosted deployment runs it, each account's as
    a system account of its own, and each read the backend sends the sandbox
    made by the sandbox's route in this process
    (``sandbox_reads.answered_here``); yields the execution account's uid."""
    with folder_links.confined(monkeypatch) as uid:
        sandbox_reads.answered_here(monkeypatch)
        yield uid


def _media():
    """The account's media folder, by path."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(KEY)


#: A collection's id.
COLLECTION = "imported.x0123456789ab"


def _a_link_at(names, to):
    """The folder *names* of the account's work folder, one below the
    other, made a link to the folder *to*; the folders above it made as a
    run leaves them."""
    place = _media().parent.joinpath(*names)
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to(to, target_is_directory=True)


def test_a_link_where_the_media_folder_belongs_is_not_followed(confined, tmp_path, monkeypatch):
    """The folder of a collection's cached files is made in the account's
    media folder only: where a link stands in place of the media folder,
    the folder it leads to is left as it was."""
    from utk_curio.backend.app.discovery.application import cache_collection

    folder = elsewhere(tmp_path)
    _a_link_at(("media",), folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.objects_dir(KEY, COLLECTION))

    assert snapshot(folder) == before
    assert not reached.into(folder)


@pytest.mark.parametrize("names", [("media", "objects"), ("media", "objects", COLLECTION)],
                         ids=["objects", "collection"])
def test_a_link_inside_the_media_folder_is_not_followed(confined, tmp_path, monkeypatch, names):
    """The same where a link stands in place of a folder in the media
    folder, the cached files' or a collection's own: the folder it leads to
    is left as it was."""
    from utk_curio.backend.app.discovery.application import cache_collection

    folder = elsewhere(tmp_path)
    _a_link_at(names, folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.objects_dir(KEY, COLLECTION))

    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_a_cached_file_lands_only_in_its_collections_folder(confined, tmp_path, monkeypatch):
    """A cache of a bucket collection writes its files in the collection's
    own folder only: where a link stands in place of that folder, nothing
    lands in the folder it leads to."""
    from utk_curio.backend.app.discovery.application import cache_collection

    dataset = _index(tmp_path, ["walks/a.mp4"])
    folder = elsewhere(tmp_path)
    _a_link_at(("media", "objects", dataset["id"]), folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.cache(KEY, dataset, _Bucket()))

    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_a_cached_file_is_handed_over_before_it_lands(confined, tmp_path, monkeypatch):
    """A cached file is the execution account's before it is in place, and
    nothing changes its owner once it lands: a link that takes its name
    right after leads to a file that is left as it was."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.application.index_collection import file_id

    dataset = _index(tmp_path, ["walks/a.mp4"])
    name = cache_collection.cached_name(file_id("walks/a.mp4"), "mp4")
    folder = elsewhere(tmp_path)
    swapped = []
    real_replace = os.replace

    def replace_then_swap(source, target, *args, **kwargs):
        real_replace(source, target, *args, **kwargs)
        if os.path.basename(os.fspath(target)) == name and not swapped:
            os.unlink(target, dir_fd=kwargs.get("dst_dir_fd"))
            os.symlink(folder / "file", target, dir_fd=kwargs.get("dst_dir_fd"))
            swapped.append(name)

    monkeypatch.setattr(os, "replace", replace_then_swap)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    cache_collection.cache(KEY, dataset, _Bucket())

    assert swapped, "the cached file never landed"
    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_a_services_files_are_fetched_outside_the_media_folder(
    confined, client, user_and_token, shipped_root, fixture_corpus, tmp_path, monkeypatch,
):
    """A service's images are fetched into a folder of the server's own,
    then moved into the collection's folder: where a link stands in place of
    a folder in the media folder, nothing is written in the folder it leads
    to, and the collection is added."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    user, token = user_and_token
    auth = {"Authorization": f"Bearer {token}"}
    saved = client.patch("/api/auth/me", headers=auth, json={"source_keys": {"mapillary.token": SECRET}})
    assert saved.status_code == 200, saved.get_data(as_text=True)
    folder = elsewhere(tmp_path)
    media = media_dirs.media_work_root(str(user.id))
    media.mkdir(parents=True)
    (media / "incoming").symlink_to(folder, target_is_directory=True)
    before = snapshot(folder)
    while_indexed = []
    build_rows = index_collection.build_rows

    def indexed(*args, **kwargs):
        while_indexed.append(snapshot(folder))
        return build_rows(*args, **kwargs)

    monkeypatch.setattr(index_collection, "build_rows", indexed)
    reached = Reached(monkeypatch)

    res = acquire(client, auth, SOURCE, "images", parameters=RECORDED)
    assert res.status_code == 202, res.get_data(as_text=True)
    job = wait_for(client, auth, res.get_json()["jobId"], timeout=60)

    assert job["status"] == "completed", job
    assert job["dataset"]["collection"]["fileCount"] == 6
    assert while_indexed == [before]
    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_the_details_of_a_cached_file_are_not_read_through_a_link(app, tmp_path):
    """The details of a collection's cached files are read from the files in
    the collection's folder only: where a link stands in place of a cached
    file, its row gets no details, and the file beside it gets its own."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    dataset = _index(tmp_path, ["walks/a.mp4", "walks/b.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    plain, linked = (cache_collection.cached_name(row.file_id, row.ext) for row in index.itertuples())
    folder = cache_collection.objects_dir(KEY, dataset["id"])
    (folder / plain).write_bytes(CLIP.read_bytes())
    other = tmp_path / "elsewhere.mp4"
    other.write_bytes(CLIP.read_bytes())
    (folder / linked).symlink_to(other)

    cache_collection._read_cached_details(KEY, dataset)

    rows = pd.read_parquet(dataset["path"]).set_index("relpath")
    assert rows.loc["walks/a.mp4", "duration_s"] == pytest.approx(1.0), rows.to_dict("index")
    assert pd.isna(rows.loc["walks/b.mp4", "duration_s"]), "the details of the file the link leads to were read"


def test_the_details_of_the_other_cached_files_are_read_while_one_cannot_be_looked_up(app, tmp_path, monkeypatch):
    """The details of a collection's cached files are read from the files
    the read can look up: while one cached file cannot be looked up by its
    name, refused, its row gets no details, and the file beside it gets its
    own."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    dataset = _index(tmp_path, ["walks/a.mp4", "walks/b.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    refused, read = (cache_collection.cached_name(row.file_id, row.ext) for row in index.itertuples())
    folder = cache_collection.objects_dir(KEY, dataset["id"])
    for name in (refused, read):
        (folder / name).write_bytes(CLIP.read_bytes())
    met = folder_links.cannot_look_up(monkeypatch, refused)

    cache_collection._read_cached_details(KEY, dataset)

    rows = pd.read_parquet(dataset["path"]).set_index("relpath")
    assert met, "the read met no cached file it could not look up"
    assert rows.loc["walks/b.mp4", "duration_s"] == pytest.approx(1.0), rows.to_dict("index")
    assert pd.isna(rows.loc["walks/a.mp4", "duration_s"]), "the details of a file that could not be looked up were read"


# -- serving and drawing ------------------------------------------------------


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _a_derived_row(client, user, token):
    """The shipped example's survey added for *user*, and the row of an
    overlay a run of theirs derives from one of its photos
    (``curio_derived_file``): its folders made, no file written yet."""
    from utk_curio.sandbox.util.collections import make_collection_helpers

    dataset, index = collection(client, _auth(token), "survey")
    derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
    return dataset, derive(dataset["id"], file_id_of(index, "IMG_0001.jpg"), 0, "png", kind="image")


def _png(path, colour) -> bytes:
    """A small PNG of one *colour* written at *path*; returns its bytes."""
    from PIL import Image

    Image.new("RGB", (64, 48), colour).save(path, "PNG")
    return Path(path).read_bytes()


def _tone(jpeg: bytes) -> str:
    """Whether a thumbnail is drawn from the green file or the red one."""
    from PIL import Image

    with Image.open(io.BytesIO(jpeg)) as image:
        red, green, _blue = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
    return "green" if green > red else "red"


def _a_link_in_place_of(path, to) -> None:
    """The file *path* replaced by a link to *to*."""
    os.unlink(path)
    os.symlink(to, path)


def test_a_derived_file_that_is_a_link_is_not_served(confined, client, user_and_token, shipped_root, tmp_path):
    """A file a run derived is served and drawn only when it is a file
    itself in the run's folder: where a link stands in its place, the media
    route answers 404 for the file and for its thumbnail."""
    user, token = user_and_token
    _dataset, row = _a_derived_row(client, user, token)
    other = tmp_path / "elsewhere.png"
    _png(other, RED)
    os.symlink(other, row["path"])

    original = client.get(row["image_url"], headers=_auth(token))
    thumb = client.get(row["thumbnail"], headers=_auth(token))

    assert original.status_code == 404, (original.status_code, original.mimetype)
    assert thumb.status_code == 404, (thumb.status_code, thumb.mimetype)


def test_a_file_is_served_from_the_handle_its_type_was_read_from(
    confined, client, user_and_token, shipped_root, tmp_path, monkeypatch,
):
    """A file is opened once: what is served is the file whose first bytes
    said what it is, also when a link takes its name right after they were
    read."""
    from utk_curio.backend.app.discovery.application import media

    user, token = user_and_token
    _dataset, row = _a_derived_row(client, user, token)
    body = _png(row["path"], GREEN)
    folder = elsewhere(tmp_path)
    swapped = []
    sniff = media.sniff

    def sniff_then_swap(head):
        kind = sniff(head)
        if not swapped:
            _a_link_in_place_of(row["path"], folder / "file")
            swapped.append(row["path"])
        return kind

    monkeypatch.setattr(media, "sniff", sniff_then_swap)

    res = client.get(row["image_url"], headers=_auth(token))

    assert swapped, "the file's first bytes were never read"
    assert (res.status_code, res.mimetype) == (200, "image/png"), res.get_data(as_text=True)[:300]
    assert res.data == body, f"served {len(res.data)} bytes that are not the file whose type was read"


def test_a_thumbnail_is_drawn_from_the_checked_file(
    confined, client, user_and_token, shipped_root, tmp_path, monkeypatch,
):
    """A thumbnail is drawn from the file that was found and checked: where
    a link takes the file's name after the read that draws it took the file
    open, the thumbnail is still the file's own, never a drawing of what the
    link leads to."""
    from utk_curio.sandbox import reads

    user, token = user_and_token
    _dataset, row = _a_derived_row(client, user, token)
    _png(row["path"], GREEN)
    other = tmp_path / "elsewhere.png"
    _png(other, RED)
    swapped = []
    open_held = reads.open_held

    def open_then_swap(path, beneath, *, account=None):
        fd = open_held(path, beneath, account=account)
        if not swapped:
            _a_link_in_place_of(row["path"], other)
            swapped.append(row["path"])
        return fd

    monkeypatch.setattr(reads, "open_held", open_then_swap)

    res = client.get(row["thumbnail"], headers=_auth(token))

    assert swapped, "the file was never opened"
    assert (res.status_code, res.mimetype) == (200, "image/jpeg"), res.get_data(as_text=True)[:300]
    assert _tone(res.data) == "green", "the thumbnail is a drawing of what the link leads to"


def test_a_second_name_of_a_file_the_account_does_not_own_is_not_served(
    confined, client, user_and_token, shipped_root, tmp_path,
):
    """A file of a run's folder that has a second name is served only when
    it is the execution account's, or a fixed copy every account may read: a
    second name there of a file the account does not own, which not every
    account may read, answers 404. The ``confined`` fixture makes the
    server think it can hand files over: node code then runs confined as
    the execution account, which does not own the test's file."""
    user, token = user_and_token
    _dataset, row = _a_derived_row(client, user, token)
    other = tmp_path / "elsewhere.png"
    _png(other, RED)
    os.chmod(other, 0o600)
    os.link(other, row["path"])

    res = client.get(row["image_url"], headers=_auth(token))

    assert res.status_code == 404, (res.status_code, res.mimetype)


#: Whether this process owns files as the server of a deployment does, read
#: before the ``confined`` fixture makes it think so.
HANDS_OVER = hasattr(os, "geteuid") and os.geteuid() == 0


def test_a_second_name_of_a_fixed_copy_is_served(confined, client, user_and_token, shipped_root, tmp_path):
    """The control of the test above: a file of a run's folder that is a
    second name of a fixed copy, the server's own file that every account
    may read and no other may write, is served as it is. Where this process
    cannot hand files over, no file it writes is the server's own as the
    ``confined`` fixture names that account, so the file is refused as one
    the account does not own."""
    user, token = user_and_token
    row = _a_derived_row(client, user, token)[1]
    fixed = tmp_path / "fixed.png"
    _png(fixed, RED)
    os.chmod(fixed, 0o644)
    os.link(fixed, row["path"])

    res = client.get(row["image_url"], headers=_auth(token))

    if HANDS_OVER:
        assert (res.status_code, res.mimetype) == (200, "image/png"), (res.status_code, res.mimetype)
        assert res.data == fixed.read_bytes(), "the served bytes are not the fixed copy's"
    else:
        assert res.status_code == 404, (res.status_code, res.mimetype)


def test_a_file_the_server_made_and_handed_over_is_still_served(
    confined, client, user_and_token, shipped_root, fixture_corpus,
):
    """A file the server fetched for a collection and handed to the
    execution account, with one name, is served as it is, and drawn."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    user, token = user_and_token
    auth = _auth(token)
    saved = client.patch("/api/auth/me", headers=auth, json={"source_keys": {"mapillary.token": SECRET}})
    assert saved.status_code == 200, saved.get_data(as_text=True)
    res = acquire(client, auth, SOURCE, "images", parameters=RECORDED)
    assert res.status_code == 202, res.get_data(as_text=True)
    job = wait_for(client, auth, res.get_json()["jobId"], timeout=60)
    assert job["status"] == "completed", job
    dataset = job["dataset"]
    row = pd.read_parquet(dataset["path"]).iloc[0]
    cached = cache_collection.cached_file(str(user.id), dataset["id"], row["file_id"], row["ext"])
    assert cached is not None and os.lstat(cached).st_nlink == 1

    url = f"/api/datasets/{dataset['id']}/media/{row['file_id']}"
    original = client.get(f"{url}?variant=original", headers=auth)
    thumb = client.get(f"{url}?variant=thumb", headers=auth)

    assert (original.status_code, original.mimetype) == (200, "image/jpeg"), original.get_data(as_text=True)[:300]
    assert original.data == Path(cached).read_bytes()
    assert (thumb.status_code, thumb.mimetype) == (200, "image/jpeg"), thumb.get_data(as_text=True)[:300]


def test_a_served_file_answers_a_range_and_a_matching_etag(confined, client, user_and_token, shipped_root):
    """A file served answers a range with 206 and exactly the bytes asked
    for, as a player's seek asks for them, through the media route and a
    signed link alike, and a request that names its ETag with 304."""
    user, token = user_and_token
    auth = _auth(token)
    dataset, row = _a_derived_row(client, user, token)
    body = _png(row["path"], GREEN)
    tail = len(body) - 20

    whole = client.get(row["image_url"], headers=auth)
    part = client.get(row["image_url"], headers={**auth, "Range": "bytes=10-19"})
    again = client.get(row["image_url"], headers={**auth, "If-None-Match": whole.headers.get("ETag", "")})
    link = client.post(f"/api/datasets/{dataset['id']}/media/{row['file_id']}/link",
                       query_string={"kept": kept_of(row)}, headers=auth)
    assert link.status_code == 200, link.get_data(as_text=True)[:300]
    seek = client.get(link.get_json()["url"], headers={"Range": f"bytes={tail}-"})

    assert (whole.status_code, whole.data) == (200, body)
    assert whole.headers.get("ETag")
    assert (part.status_code, part.data) == (206, body[10:20])
    assert (part.headers.get("Accept-Ranges"), part.headers.get("Content-Range")) == (
        "bytes", f"bytes 10-19/{len(body)}"
    )
    assert (again.status_code, again.data) == (304, b"")
    assert (seek.status_code, seek.data) == (206, body[tail:])
    assert seek.headers.get("Content-Range") == f"bytes {tail}-{len(body) - 1}/{len(body)}"


def test_a_caches_size_counts_no_file_a_link_leads_to(confined, tmp_path):
    """A collection's cached files, and all of an account's, are counted and
    sized from the regular files of its own media folder: a link in a
    collection's folder, or in place of one, counts nothing of what it leads
    to."""
    from utk_curio.backend.app.discovery.application import cache_collection

    folder = elsewhere(tmp_path)
    cached = _media() / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / "a.png").write_bytes(b"cached")
    (cached / "b.png").symlink_to(folder / "file")
    _a_link_at(("media", "objects", "imported.x0123456789ac"), folder)

    assert cache_collection.cached_count(KEY, COLLECTION) == (1, len(b"cached"))
    assert cache_collection.cached_count(KEY, "imported.x0123456789ac") == (0, 0)
    assert cache_collection.used_bytes(KEY) == len(b"cached")


#: The files a collection's folder holds in the tests of a read's budget, and
#: the budget those tests give it, in entries.
FILES = [f"{index:04d}.png" for index in range(30)]
BUDGET = 10


def _many_cached():
    """The collection's folder, holding each of :data:`FILES`."""
    cached = _media() / "objects" / COLLECTION
    cached.mkdir(parents=True)
    for name in FILES:
        (cached / name).write_bytes(b"cached")
    return cached


def test_a_cache_its_size_does_not_read_whole_takes_no_more_files(confined, monkeypatch):
    """An account's cached files are sized within a budget of entries: a
    cache holding more reads as full, so a cache or an add that asks for
    room is refused, once the budget's entries and one more were read."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge

    _many_cached()
    monkeypatch.setattr(cache_collection, "CACHED_ENTRIES", BUDGET)
    pulled = folder_links.Pulled(monkeypatch)

    with pytest.raises(DownloadTooLarge):
        cache_collection.check_room(KEY, 1)

    read = pulled.of(FILES)
    assert read <= BUDGET + 1, f"the cache's size read {read} of its {len(FILES)} files"


def test_a_collections_cached_files_are_counted_within_a_budget(confined, monkeypatch):
    """A collection's cached files are counted within a budget of entries:
    of a folder holding more, the count and the bytes are those of the files
    its budget's entries hold, once those and one more were read."""
    from utk_curio.backend.app.discovery.application import cache_collection

    _many_cached()
    monkeypatch.setattr(cache_collection, "CACHED_ENTRIES", BUDGET)
    pulled = folder_links.Pulled(monkeypatch)

    counted = cache_collection.cached_count(KEY, COLLECTION)

    read = pulled.of(FILES)
    assert read <= BUDGET + 1, f"the count read {read} of the collection's {len(FILES)} files"
    assert counted == (BUDGET, BUDGET * len(b"cached"))


def test_cached_files_deeper_than_a_walk_goes_are_not_left_out_of_the_caches_size(confined, monkeypatch):
    """Cached files that lie 66 folders down, deeper than a walk goes
    (``exec_folders.DEPTH``), are not left out of the account's cache's size:
    a cache or an add that asks for room past them is refused."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge

    deepest = (_media() / "objects" / COLLECTION).joinpath(*["d"] * 66)
    deepest.mkdir(parents=True)
    (deepest / "0.png").write_bytes(b"x" * 64)
    monkeypatch.setenv(cache_collection.ENV_CAP, repr(32 / 1024**3))

    with pytest.raises(DownloadTooLarge):
        cache_collection.check_room(KEY, 1)


def test_a_cache_whose_size_cannot_be_read_now_takes_no_more_files(confined, monkeypatch):
    """An account's cached files that fill its cap, whose size's open of its
    media folder cannot be made now, out of open files, are not read as
    none: a cache or an add that asks for room is refused with 503, in words
    that say their size cannot be read now."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.domain.errors import FolderNotOpenedNow
    from utk_curio.sandbox.isolation import exec_folders

    cached = _media() / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / "0.png").write_bytes(b"x" * 1024)
    monkeypatch.setenv(cache_collection.ENV_CAP, repr(1024 / 1024**3))
    scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
    failing, real_open_base = [errno.EMFILE], exec_folders.open_base

    def open_base(path, *args, **kwargs):
        if failing and os.path.realpath(path) == scratch:
            number = failing.pop()
            raise OSError(number, os.strerror(number), os.fspath(path))
        return real_open_base(path, *args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)

    with pytest.raises(FolderNotOpenedNow) as refused:
        cache_collection.check_room(KEY, 1)

    assert failing == [], "the open of the media folder met no error of an open that cannot be made now"
    assert (refused.value.status, str(refused.value)) == (
        503, f"The size of this account's cached files cannot be read now: {os.strerror(errno.EMFILE)}",
    )


#: Why the size of an account's cached files is not known when a folder or a
#: file of them cannot be read.
NOT_READ_WHOLE = "a folder or a file among them cannot be read"


def _a_full_cache(monkeypatch):
    """A collection's cached file in the account's media folder that fills
    the account's cap, 1024 bytes."""
    from utk_curio.backend.app.discovery.application import cache_collection

    cached = _media() / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / "0.png").write_bytes(b"x" * 1024)
    monkeypatch.setenv(cache_collection.ENV_CAP, repr(1024 / 1024**3))


@pytest.mark.parametrize("where, number", [
    pytest.param("objects-open", errno.EACCES, id="objects-refused"),
    pytest.param("a-folders-open", errno.EMFILE, id="a-collections-folder-out-of-open-files"),
    pytest.param("a-folders-listing", errno.EACCES, id="a-collections-folder-refused-its-listing"),
    pytest.param("a-files-details", errno.EACCES, id="a-files-details-refused"),
])
def test_a_cache_whose_folder_or_file_cannot_be_read_takes_no_more_files(confined, monkeypatch, where, number):
    """An account's cached files that fill its cap, read whole, refuse a
    cache or an add that asks for room by the cap. Read while ``objects``
    cannot be opened, refused, while the folder of a collection's cached
    files cannot be opened, out of open files, or listed, refused, or while
    a cached file's details are refused, their size is not known: a cache or
    an add that asks for room is refused with 503, in words that say their
    size cannot be read now and name no folder."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge, FolderNotOpenedNow

    _a_full_cache(monkeypatch)
    with pytest.raises(DownloadTooLarge):
        cache_collection.check_room(KEY, 1)
    if where == "objects-open":
        met = folder_links.cannot_open(monkeypatch, "objects", number)
    elif where == "a-folders-open":
        met = folder_links.cannot_open(monkeypatch, COLLECTION, number)
    elif where == "a-folders-listing":
        met = folder_links.cannot_list(monkeypatch, COLLECTION, number)
    else:
        met = folder_links.unreadable(monkeypatch, "0.png", number=number)

    with pytest.raises(FolderNotOpenedNow) as refused:
        cache_collection.check_room(KEY, 1)

    assert met, "the size's read met no folder or file it could not read"
    why = os.strerror(number) if where == "objects-open" else NOT_READ_WHOLE
    assert (refused.value.status, str(refused.value)) == (
        503, f"The size of this account's cached files cannot be read now: {why}",
    )


def test_a_cache_whose_cached_files_cannot_be_read_whole_fetches_none_of_its_files(confined, tmp_path, monkeypatch):
    """A cache of a bucket collection's files for an account whose cached
    files fill its cap, while a cached file's details are refused, fetches
    none of its files and is refused with 503, in words that say the size
    of the account's cached files cannot be read now."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.domain.errors import FolderNotOpenedNow

    _a_full_cache(monkeypatch)
    dataset = _index(tmp_path, ["walks/a.mp4"])
    fetched = []
    met = folder_links.unreadable(monkeypatch, "0.png")

    with pytest.raises(FolderNotOpenedNow) as refused:
        cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append))

    assert met, "the size's read met no file whose details it could not read"
    assert fetched == [], f"a refused cache fetched {fetched}"
    assert (refused.value.status, str(refused.value)) == (
        503, f"The size of this account's cached files cannot be read now: {NOT_READ_WHOLE}",
    )


@pytest.mark.parametrize("where", ["a-files-details-refused", "its-folder-refused"])
def test_a_count_that_cannot_read_a_cached_file_or_open_its_folder_reads_fewer_and_a_cache_then_fetches_no_file(
    confined, tmp_path, monkeypatch, where,
):
    """A bucket collection of two files, one of them cached, counts that one
    file. Counted while the cached file's details are refused, or while the
    open of the collection's folder is refused, it counts none: a count that
    errs toward files not cached, which the collection's panel shows. A
    cache of the collection then started fetches none of its files and
    leaves the cached file as it was: it looks at each file itself, and is
    refused, with 503 while the size of the account's cached files cannot
    be read whole, and with the open's own error while the folder's open is
    refused."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.application.index_collection import file_id
    from utk_curio.backend.app.discovery.domain.errors import FolderNotOpenedNow

    dataset = _index(tmp_path, ["walks/a.mp4", "walks/b.mp4"])
    cached = _media() / "objects" / dataset["id"]
    cached.mkdir(parents=True)
    name = cache_collection.cached_name(file_id("walks/a.mp4"), "mp4")
    (cached / name).write_bytes(b"walk")
    assert cache_collection.cached_count(KEY, dataset["id"]) == (1, len(b"walk"))
    before = snapshot(cached)
    if where == "a-files-details-refused":
        met = folder_links.unreadable(monkeypatch, name)
    else:
        met = folder_links.cannot_open(monkeypatch, dataset["id"], errno.EACCES)
    fetched = []

    counted = cache_collection.cached_count(KEY, dataset["id"])
    with pytest.raises((FolderNotOpenedNow, OSError)) as refused:
        cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append))

    assert met, "the count met no file or folder it could not read"
    assert counted == (0, 0), counted
    assert fetched == [], f"a cache started after the count fetched {fetched}"
    assert snapshot(cached) == before, "a cache started after the count changed the cached file"
    if where == "a-files-details-refused":
        assert (type(refused.value), refused.value.status, str(refused.value)) == (
            FolderNotOpenedNow, 503, f"The size of this account's cached files cannot be read now: {NOT_READ_WHOLE}",
        )
    else:
        assert isinstance(refused.value, OSError) and refused.value.errno == errno.EACCES, refused.value


#: What a cache says when it left one cached file it could not read, and
#: when it cannot read or remove what an earlier cache left half fetched.
LEFT_ONE = (
    "These files cannot all be cached now: 1 file could not be read and stayed as found; "
    "the others are on this machine"
)
LEFT_HALF = "These files cannot be cached now: what an earlier cache left half fetched cannot be read or removed"


def test_a_cache_that_cannot_remove_what_an_earlier_cache_left_fetches_none_of_its_files(
    confined, tmp_path, monkeypatch,
):
    """A bucket collection of one file, whose folder holds what a cache that
    never ended left half fetched. Cached while that file cannot be looked
    up by its name, refused, which its removal asks first, the cache fetches
    none of the collection's files, leaves its folder as it was, and is
    refused with 503, in words that say what an earlier cache left cannot be
    read or removed."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.application.index_collection import file_id
    from utk_curio.backend.app.discovery.domain.errors import FolderNotOpenedNow

    dataset = _index(tmp_path, ["walks/a.mp4"])
    cached = _media() / "objects" / dataset["id"]
    cached.mkdir(parents=True)
    part = cache_collection.cached_name(file_id("walks/a.mp4"), "mp4") + ".part"
    (cached / part).write_bytes(b"wa")
    before = snapshot(cached)
    met = folder_links.cannot_look_up(monkeypatch, part, within=cached)
    fetched = []

    with pytest.raises(FolderNotOpenedNow) as refused:
        cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append))

    assert met, "the cache met no half-fetched file it could not look up"
    assert fetched == [], f"the cache fetched {fetched}"
    assert snapshot(cached) == before, "the cache changed what it could not read"
    assert (refused.value.status, str(refused.value)) == (503, LEFT_HALF)


@pytest.mark.parametrize("where", ["its-look-up", "its-look-up-and-its-details"])
def test_a_cache_leaves_a_cached_file_it_cannot_read_as_found(confined, tmp_path, monkeypatch, where):
    """A bucket collection of two files, one of them cached. Cached while
    that file cannot be looked up by its name, refused, the cache leaves it
    as found, neither fetched nor replaced, fetches the other, and is then
    refused with 503, in words that say how many files it left. While that
    file's details cannot be read either, as a refused file's cannot, the
    size of the account's cached files is not known: the cache fetches none
    of its files and is refused with 503, in words that say so."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.application.index_collection import file_id
    from utk_curio.backend.app.discovery.domain.errors import FolderNotOpenedNow

    dataset = _index(tmp_path, ["walks/a.mp4", "walks/b.mp4"])
    cached = _media() / "objects" / dataset["id"]
    cached.mkdir(parents=True)
    name, other = (cache_collection.cached_name(file_id(relpath), "mp4") for relpath in ("walks/a.mp4", "walks/b.mp4"))
    (cached / name).write_bytes(b"walk")

    def as_found():
        status = os.lstat(cached / name)
        return status.st_ino, status.st_mtime_ns, (cached / name).read_bytes()

    before = as_found()
    met = folder_links.cannot_look_up(monkeypatch, name, within=cached)
    if where == "its-look-up-and-its-details":
        folder_links.unreadable(monkeypatch, name)
    fetched = []

    with pytest.raises(FolderNotOpenedNow) as refused:
        cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append))

    assert met, "the cache met no cached file it could not look up"
    assert as_found() == before, "the cache changed a cached file it could not read"
    if where == "its-look-up":
        assert fetched == ["walks/b.mp4"], f"the cache fetched {fetched}"
        assert (cached / other).read_bytes() == b"walk", "the file the cache could read did not land"
        why = LEFT_ONE
    else:
        assert fetched == [], f"a cache whose size is not known fetched {fetched}"
        why = f"The size of this account's cached files cannot be read now: {NOT_READ_WHOLE}"
    assert (refused.value.status, str(refused.value)) == (503, why)

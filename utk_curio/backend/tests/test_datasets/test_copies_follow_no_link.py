"""Copies of an account's cached files and of its runs' folders take only
regular files: a link among the files copied is left out, and a link where a
copy lands is not followed. A copy's rows are pointed at its files through
plain names only.

With isolation on, the reads of a dataset's rows that a copy or a publish
asks the sandbox for are answered by the sandbox's own route in this process
(``sandbox_reads.answered_here``), so the rows a test writes lie in a folder
those reads come from, the launch folder's ``datasets/``."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support import folder_links, sandbox_reads
from utk_curio.backend.tests._support.folder_links import (
    ELSEWHERE_BYTES,
    Reached,
    elsewhere,
    holds,
    refused_or_done,
    snapshot,
)

#: The account whose files are copied, and the account they are copied into.
FROM, TO = "8", "9"

#: The folder of a run of FROM's (``media_dirs.kept_media_name``).
RUN = "k" + "0" * 31 + "1"

#: A collection, and the id of one of its files.
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: What a copy of RUN holds once its links are left out.
CARRIED = [".", "frames", f"frames/{COLLECTION}", f"frames/{COLLECTION}/0.jpg"]


@pytest.fixture()
def confined(app, monkeypatch):
    """Node code confined as a hosted deployment runs it
    (``folder_links.confined``), the reads of a dataset's rows answered by
    the sandbox's own route in this process (``sandbox_reads.answered_here``).
    Yields the execution account's uid."""
    sandbox_reads.answered_here(monkeypatch)
    with folder_links.confined(monkeypatch) as uid:
        yield uid


def _media(key):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(key)


def _run_folder(folder):
    """FROM's run folder RUN, as a run leaves it: a frame it derived, beside
    it a link to a file of *folder*, and a link to *folder* itself."""
    run = _media(FROM) / "kept" / RUN
    (run / "frames" / COLLECTION).mkdir(parents=True)
    (run / "frames" / COLLECTION / "0.jpg").write_bytes(b"frame")
    (run / "frames" / COLLECTION / "1.jpg").symlink_to(folder / "file")
    (run / "more").symlink_to(folder, target_is_directory=True)
    return run


def _rows(root, name="computed.x0123456789ab@1"):
    """A dataset folder whose one row names a file of the run folder RUN."""
    folder = root / name
    (folder / "data").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": name.split("@", 1)[0], "name": "Rows", "version": "1.0.0", "format": "json",
        "dataFile": "data/rows.json", "compatibility": {"major": 1},
    }), encoding="utf-8")
    url = f"/api/datasets/{COLLECTION}/media/{FILE_ID}?variant=original&kept={RUN}"
    (folder / "data" / "rows.json").write_text(json.dumps([{"image_url": url}]), encoding="utf-8")
    return folder


def _into(source, key, folders):
    """``carry.into_account`` as its callers call it: holding the install
    lock of each collection it brings into the store of *key*
    (``carry.to_hold``, ``installer.install_locks``)."""
    from utk_curio.backend.app.datasets.install import carry, installer

    with installer.install_locks(dict.fromkeys(carry.to_hold(source, key, folders), "Rows")) as held:
        carry.into_account(source, key, folders, held=held)


def test_cached_files_copied_for_the_owner_take_no_link(confined, tmp_path, monkeypatch):
    """An owner's Apply copies an editor's cached files of a collection into
    her media folder as regular files only: a link among his files is left
    out, and a link where a file being copied is written is replaced, never
    written through."""
    from utk_curio.backend.app.datasets.application import editor_requests

    folder = elsewhere(tmp_path)
    his = _media(FROM) / "objects" / COLLECTION
    his.mkdir(parents=True)
    (his / "a.mp4").write_bytes(b"walk")
    (his / "b.mp4").symlink_to(folder / "file")
    hers = _media(TO) / "objects" / COLLECTION
    hers.mkdir(parents=True)
    (hers / "a.mp4.part").symlink_to(folder / "inner" / "file")
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    copied = editor_requests._copy_cached_files(FROM, TO, COLLECTION)

    assert snapshot(folder) == before
    assert not reached.into(folder)
    assert not holds(hers, ELSEWHERE_BYTES)
    assert sorted(path.name for path in copied) == ["a.mp4"]
    assert not (hers / "a.mp4").is_symlink() and (hers / "a.mp4").read_bytes() == b"walk"


def test_a_run_folder_carried_into_an_account_takes_no_link(confined, tmp_path, monkeypatch):
    """A copy of a dataset into another account brings the runs' folders its
    rows name as copies of their regular files only: a link to a file and a
    link to a folder in a run's folder are left out."""
    from utk_curio.backend.app.datasets.install import carry

    folder = elsewhere(tmp_path)
    _run_folder(folder)
    rows = _rows(tmp_path / "datasets" / "copy")
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    _into(carry.Account(FROM), TO, [rows])

    assert snapshot(folder) == before
    assert not reached.into(folder)
    assert sorted(snapshot(_media(TO) / "kept" / RUN)) == CARRIED


def test_a_run_folder_is_carried_in_without_following_a_link_at_kept(confined, tmp_path, monkeypatch):
    """The account a copy brings a run's folder into gets it in its own media
    folder only: where a link stands in place of the folder of its runs'
    folders, the folder it leads to is left as it was."""
    from utk_curio.backend.app.datasets.install import carry

    folder = elsewhere(tmp_path)
    _run_folder(elsewhere(tmp_path, "another"))
    rows = _rows(tmp_path / "datasets" / "copy")
    _media(TO).mkdir(parents=True)
    (_media(TO) / "kept").symlink_to(folder, target_is_directory=True)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_publishing_takes_no_link_into_the_published_copy(confined, tmp_path, monkeypatch):
    """Publishing a dataset keeps the runs' folders its rows name as fixed
    copies of their regular files only: what a link in a run's folder leads
    to is not among what publishing keeps."""
    from utk_curio.backend.app.datasets.install import carry

    folder = elsewhere(tmp_path)
    _run_folder(folder)
    entry = _rows(tmp_path / "datasets" / "catalog")
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    carry.publish(FROM, entry)

    kept = carry.companion(entry.name)
    assert snapshot(folder) == before
    assert not reached.into(folder)
    assert not holds(kept, ELSEWHERE_BYTES)
    assert sorted(snapshot(kept / "kept" / RUN)) == CARRIED


def test_a_rows_path_is_pointed_at_the_copy_through_plain_names_only(app, tmp_path):
    """A copy points a row's path in a run's folder at the same file of the
    folder it brought in, named with plain names only: a ``..`` that stays
    in the run's folder takes off the name before it. A path whose place
    leaves the run's folder, or holds a name that is not plain, such as one
    with a ``\\`` where that is no separator, is left as it was."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    run = _media(FROM) / "kept" / RUN
    inside = str(run / "frames" / COLLECTION / "0.jpg")
    back_inside = str(run / "frames" / "other" / ".." / COLLECTION / "0.jpg")
    outside = str(run / ".." / ".." / "objects" / COLLECTION / "0.jpg")
    not_plain = str(run / "frames" / "a\\0.jpg")
    data = tmp_path / "rows.parquet"
    pq.write_table(pa.table({"path": [inside, back_inside, outside, not_plain]}), data)

    changed = carry.point_paths_at(data, TO, account=None)

    assert changed
    copy = str(media_dirs.derived_root(TO, kept=RUN) / "frames" / COLLECTION / "0.jpg")
    assert pq.read_table(data).column("path").to_pylist() == [copy, copy, outside, not_plain]

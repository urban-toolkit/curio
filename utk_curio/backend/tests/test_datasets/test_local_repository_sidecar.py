"""Regression test for the #145 phantom-sidecar finding.

``LocalDatasetRepository.list_items`` scans the data dir and, for any file it
recognizes, lazily writes a ``<file>.meta.json`` counts sidecar. The sidecars
themselves end in ``.json`` (a supported suffix), so an unguarded scan would:

  1. catalog ``foo.csv.meta.json`` as a junk JSON dataset, and
  2. write ``foo.csv.meta.json.meta.json`` for it (meta_path appends again),
     which is itself a new dataset/sidecar target next refresh — unbounded
     ``.meta.json.meta.json...`` growth on disk.

list_items must skip ``.meta.json``/``.decode.json`` files entirely.

A listing whose count of a file could not be made now writes no counts
sidecar for it, so the next listing counts the file.
"""
from __future__ import annotations

from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository


def _workspace_repo(tmp_path, monkeypatch):
    """A repo whose only root is an isolated tmp workspace dir."""
    repo = LocalDatasetRepository()
    monkeypatch.setattr(repo, "_roots", lambda: [("Workspace data", tmp_path)])
    return repo


def test_sidecars_are_not_cataloged_or_regrown(tmp_path, monkeypatch):
    (tmp_path / "foo.csv").write_text("a,b\n1,2\n3,4\n")
    repo = _workspace_repo(tmp_path, monkeypatch)

    # Refresh several times — the classic trigger for the regression.
    for _ in range(3):
        items = repo.list_items()

    # Exactly one real dataset, the csv. No junk ".meta" dataset.
    assert [i["path"] for i in items] == [(tmp_path / "foo.csv").as_posix()]
    assert all(not i["title"].endswith(".meta") for i in items)

    # The counts sidecar exists, but never a doubled one.
    assert (tmp_path / "foo.csv.meta.json").is_file()
    assert not (tmp_path / "foo.csv.meta.json.meta.json").exists()
    assert not list(tmp_path.glob("*.meta.json.meta.json"))


def test_a_listing_whose_count_cannot_be_made_now_counts_the_file_at_the_next(tmp_path, monkeypatch):
    """A listing whose read of a file's rows could not be made now, 503
    (``file_meta.NotCountedNow``), lists the file with no count and writes
    no counts sidecar for it, so the next listing counts it."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.reads import ReadRefused

    (tmp_path / "foo.csv").write_text("a,b\n1,2\n3,4\n")
    repo = _workspace_repo(tmp_path, monkeypatch)
    read = reads.read

    def not_now(*_args, **_kwargs):
        raise ReadRefused(503, "runner-unavailable", "No read slot is free now.")

    monkeypatch.setattr(reads, "read", not_now)
    first = repo.list_items()
    counted_at_first = (tmp_path / "foo.csv.meta.json").exists()
    monkeypatch.setattr(reads, "read", read)
    second = repo.list_items()

    assert [item.get("rowCount") for item in first] == [None]
    assert not counted_at_first, "a count that could not be made now wrote its sidecar"
    assert [item.get("rowCount") for item in second] == [2]
    assert (tmp_path / "foo.csv.meta.json").is_file()


def test_decode_sidecar_is_skipped(tmp_path, monkeypatch):
    (tmp_path / "bar.parquet.decode.json").write_text('{"cols": []}')
    repo = _workspace_repo(tmp_path, monkeypatch)

    items = repo.list_items()

    assert items == []
    assert not (tmp_path / "bar.parquet.decode.json.meta.json").exists()


# ---------------------------------------------------------------------------
# SIDECAR_SUFFIXES must stay in lockstep with the writers that produce the
# sidecars (review finding: the suffixes were hardcoded literals with no link
# to meta_path()/the parquet decode writer, so a writer change could silently
# reopen the #145 regrowth).
# ---------------------------------------------------------------------------

def test_sidecar_suffixes_track_meta_path_writer():
    """The meta-sidecar entry must equal what ``meta_path()`` actually writes."""
    from pathlib import Path

    from utk_curio.backend.app.datasets.domain.constants import SIDECAR_SUFFIXES
    from utk_curio.backend.app.datasets.infrastructure.file_meta import META_SIDECAR_SUFFIX, meta_path

    # The suffix the scan skips is exactly what meta_path() appends on disk.
    written = meta_path(Path("foo.csv")).name
    assert written == "foo.csv" + META_SIDECAR_SUFFIX
    assert META_SIDECAR_SUFFIX in SIDECAR_SUFFIXES
    assert any(written.endswith(suffix) for suffix in SIDECAR_SUFFIXES)


def test_sidecar_suffixes_track_parquet_decode_writer():
    """The decode-sidecar entry must equal the parquet decode writer's suffix."""
    from utk_curio.backend.app.datasets.domain.constants import SIDECAR_SUFFIXES
    from utk_curio.sandbox.util.parsers import PARQUET_DECODE_SIDECAR_SUFFIX

    assert PARQUET_DECODE_SIDECAR_SUFFIX in SIDECAR_SUFFIXES


def test_sidecar_suffixes_track_the_media_record_writer():
    """The media-record entry must equal what the record's writer names
    beside a saved output's data file (``media_records.record_path``)."""
    from pathlib import Path

    from utk_curio.backend.app.datasets.domain.constants import SIDECAR_SUFFIXES
    from utk_curio.backend.app.datasets.install.media_records import MEDIA_SIDECAR_SUFFIX, record_path

    written = record_path(Path("data") / "rows.parquet").name
    assert written == "rows.parquet" + MEDIA_SIDECAR_SUFFIX
    assert MEDIA_SIDECAR_SUFFIX in SIDECAR_SUFFIXES


def test_media_record_is_skipped(tmp_path, monkeypatch):
    (tmp_path / "rows.parquet.media.json").write_text('{"folders": []}')
    repo = _workspace_repo(tmp_path, monkeypatch)

    items = repo.list_items()

    assert items == []
    assert not (tmp_path / "rows.parquet.media.json.meta.json").exists()

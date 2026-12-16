"""A dataset's JSON file nested deeper than Python's parser takes is read as
one that does not parse.

``json.loads`` raises ``RecursionError``, not ``JSONDecodeError``, for JSON
nested past about 10,000 levels (Python 3.12). Each lenient read of the
Data Catalog's own files takes it as it takes JSON that does not parse: a
counts sidecar owes no count, a bundle's ``bundle.json`` names no parent,
and a media record names no runs' folders. A bundle zip's ``bundle.json``
nested so is refused in words (``test_bundle_zip.py``).
"""
from __future__ import annotations

import json

#: JSON nested 200,000 deep, past what Python's parser takes.
PAST_THE_PARSER = "[" * 200_000 + "]" * 200_000

#: A run's own folder (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2


def test_a_counts_sidecar_nested_deeper_than_json_parses_owes_no_count(tmp_path):
    from utk_curio.backend.app.datasets.infrastructure.file_meta import count_owed, meta_path

    data = tmp_path / "rows.csv"
    data.write_text("tree\noak\n", encoding="utf-8")
    meta_path(data).write_text(PAST_THE_PARSER, encoding="utf-8")

    assert count_owed(data) is False


def test_a_bundle_json_nested_deeper_than_json_parses_names_no_parent(tmp_path):
    from utk_curio.backend.app.datasets.install.bundle import _bundle_parent

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bundle.json").write_text(PAST_THE_PARSER, encoding="utf-8")

    assert _bundle_parent(tmp_path) is None


def test_a_media_record_nested_deeper_than_json_parses_names_no_folder(tmp_path):
    """The dataset folder's other records are read all the same."""
    from utk_curio.backend.app.datasets.install.media_records import MEDIA_SIDECAR_SUFFIX, recorded_folders

    (tmp_path / f"rows.json{MEDIA_SIDECAR_SUFFIX}").write_text(json.dumps({"folders": [RUN]}), encoding="utf-8")
    (tmp_path / f"deep.json{MEDIA_SIDECAR_SUFFIX}").write_text(PAST_THE_PARSER, encoding="utf-8")

    assert recorded_folders(tmp_path) == {RUN}

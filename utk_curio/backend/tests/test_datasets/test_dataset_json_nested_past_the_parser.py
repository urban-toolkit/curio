"""A dataset's JSON file nested deeper than Python's parser takes is read as
one that does not parse.

``json.loads`` raises ``RecursionError``, not ``JSONDecodeError``, for JSON
nested past about 10,000 levels (Python 3.12). Each lenient read of the
Data Catalog's own files takes it as it takes JSON that does not parse: a
counts sidecar owes no count, a bundle's ``bundle.json`` names no parent,
and a media record names no runs' folders. A bundle zip's ``bundle.json``
nested so is refused in words (``test_bundle_zip.py``).

Curio writes a manifest.json indented, by Python's encoder, which stops at
about 1,000 levels: an import whose collection block, which comes off a
portal, nests deeper is refused in words, nothing kept.
"""
from __future__ import annotations

import json

import pytest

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


def test_an_import_whose_collection_nests_deeper_than_curio_writes_is_refused_and_keeps_nothing(
    app, user_and_token, tmp_path,
):
    """A collection's block whose lists nest 5,000 deep, as a portal can
    nest them, is refused in words, 400, and the account's store holds the
    folders it held before."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_imported_path
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    source = tmp_path / "stops.csv"
    source.write_text("name\nalpha\n", encoding="utf-8")
    block = {"extent": json.loads("[" * 5_000 + "]" * 5_000)}
    with app.app_context():
        user_key = _user_dir_key(user)
        store = user_datasets_dir(user_key)
        before = sorted(path.name for path in store.iterdir()) if store.is_dir() else []

        with pytest.raises(InstallerError) as refused:
            install_imported_path(user_key, source, "stops.csv", "csv", collection=block)

        after = sorted(path.name for path in store.iterdir()) if store.is_dir() else []
    assert (str(refused.value), refused.value.status) == (
        "Failed to create imported dataset manifest: manifest.json would be nested too deep to write", 400,
    )
    assert after == before

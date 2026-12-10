"""A dataset's manifest.json is read and written up to 32 MiB.

``manifest.MAX_DATASET_MANIFEST_BYTES`` is the most of a manifest.json the
parser reads: one past it is refused in words, none of it parsed, where it
was read whole. The text Curio writes of a manifest (``manifest_json``)
refuses one past it too: a manifest written, a manifest its counts are
patched into and a manifest a copy carries are left as they were, and an
import whose manifest would pass it is refused in words, leaving nothing.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.datasets.domain import manifest as manifest_module
from utk_curio.backend.app.datasets.domain.manifest import (
    ManifestError,
    load_dataset_manifest,
    load_dataset_manifest_from_dir,
    manifest_text,
    replace_manifest,
    write_manifest,
)

REPO = Path(__file__).resolve().parents[4]
#: A small shipped dataset: a manifest and a CSV of 16 rows.
SHIPPED = REPO / "datasets" / "data.curio.example-trips-by-mode@1"

CAP = 32 * 1024 * 1024
READ_PAST = "manifest.json takes more than 32 MiB, more than Curio reads"
WRITE_PAST = "manifest.json would take more than 32 MiB, more than Curio reads"


def _of_size(size: int, **changes) -> manifest_module.DatasetManifest:
    """The shipped dataset's manifest with *changes*, its description long
    enough that its text takes *size* bytes."""
    shipped = dataclasses.replace(load_dataset_manifest(SHIPPED), **changes)
    bare = len(manifest_text(dataclasses.replace(shipped, description="")).encode("utf-8"))
    return dataclasses.replace(shipped, description="x" * (size - bare))


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / SHIPPED.name
    folder.mkdir()
    return folder


def test_the_cap_is_32_mib():
    assert manifest_module.MAX_DATASET_MANIFEST_BYTES == CAP


def test_a_manifest_of_32_mib_is_written_and_read(tmp_path):
    folder = _folder(tmp_path)
    at_the_cap = _of_size(CAP)

    write_manifest(at_the_cap, folder)

    assert (folder / "manifest.json").stat().st_size == CAP
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        assert load(folder).description == at_the_cap.description


def test_a_manifest_past_32_mib_is_refused_in_words_before_it_is_parsed(tmp_path, monkeypatch):
    folder = _folder(tmp_path)
    write_manifest(_of_size(CAP), folder)
    with open(folder / "manifest.json", "ab") as handle:
        handle.write(b"\n")
    assert json.loads((folder / "manifest.json").read_bytes()), "JSON still, a byte of white space past the cap"

    def _parsed(*_args, **_kwargs):
        pytest.fail("the parser read a manifest.json past the cap")

    monkeypatch.setattr(manifest_module, "json", SimpleNamespace(loads=_parsed, dumps=json.dumps))
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError) as refused:
            load(folder)
        assert str(refused.value) == READ_PAST


@pytest.mark.parametrize("write", [write_manifest, replace_manifest], ids=["write", "replace"])
def test_a_manifest_past_32_mib_is_not_written(tmp_path, write):
    folder = _folder(tmp_path)
    write_manifest(load_dataset_manifest(SHIPPED), folder)
    before = (folder / "manifest.json").read_bytes()

    with pytest.raises(ManifestError) as refused:
        write(_of_size(CAP + 1), folder)

    assert str(refused.value) == WRITE_PAST
    assert (folder / "manifest.json").read_bytes() == before
    assert [path.name for path in folder.iterdir()] == ["manifest.json"]


def _patched(tmp_path: Path, size: int) -> tuple[Path, bytes]:
    """A manifest of *size* bytes with no counts, and its bytes once a row
    count of 10**12 is patched into it: the count's digits take nine bytes
    more than the null they replace."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import patch_manifest_file

    folder = _folder(tmp_path)
    write_manifest(_of_size(size, row_count=None, feature_count=None), folder)
    patch_manifest_file(folder / "manifest.json", 10**12, None)
    return folder, (folder / "manifest.json").read_bytes()


def test_a_row_count_is_patched_into_a_manifest_it_takes_to_32_mib(tmp_path):
    folder, patched = _patched(tmp_path, CAP - 9)

    assert len(patched) == CAP
    assert load_dataset_manifest(folder).row_count == 10**12


def test_a_manifest_a_row_count_would_take_past_32_mib_is_left_as_it_was(tmp_path):
    folder, patched = _patched(tmp_path, CAP - 8)

    assert len(patched) == CAP - 8
    assert load_dataset_manifest(folder).row_count is None


def test_an_import_whose_manifest_would_pass_32_mib_is_refused_and_leaves_nothing(app, user_and_token, tmp_path):
    """An import whose description would take its manifest past the cap is
    refused in words, 400, and leaves no folder in the account's store."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_imported_path
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    source = tmp_path / "stops.csv"
    source.write_text("name\nalpha\n", encoding="utf-8")
    with app.app_context():
        user_key = _user_dir_key(user)
        store = user_datasets_dir(user_key)
        before = sorted(path.name for path in store.iterdir()) if store.is_dir() else []

        with pytest.raises(InstallerError) as refused:
            install_imported_path(user_key, source, "stops.csv", "csv", description="x" * CAP)

        after = sorted(path.name for path in store.iterdir()) if store.is_dir() else []
    assert (str(refused.value), refused.value.status) == (
        f"Failed to create imported dataset manifest: {WRITE_PAST}", 400,
    )
    assert after == before


def test_a_copys_manifest_that_would_pass_32_mib_is_not_written(tmp_path):
    """A copy of a collection marks its manifest's ``discoverySource`` as
    narrowed, which takes a manifest of 32 MiB past the cap."""
    from utk_curio.backend.app.datasets.install.carry import _write_carried_manifest

    folder = _folder(tmp_path)
    write_manifest(_of_size(CAP, discovery_source={"sourceId": "a-source", "resourceId": "a-resource"}), folder)
    target = tmp_path / "copy" / "manifest.json"
    target.parent.mkdir()

    with pytest.raises(ManifestError) as refused:
        _write_carried_manifest(folder / "manifest.json", target)

    assert str(refused.value) == WRITE_PAST
    assert not target.exists()

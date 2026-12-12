"""A dataset's manifest.json is read and written up to 32 MiB.

``manifest.MAX_DATASET_MANIFEST_BYTES`` is the most of a manifest.json the
parser reads: one past it is refused in words, none of it parsed, where it
was read whole, one that grew past it after its size was read among them,
and so is one a copy of a collection carries; one gets no
counts patched in and gives its folder no dataset id, none of it parsed
either, and a collection's details for one are refused in words. The text
Curio writes of a manifest (``manifest_json``)
refuses one past it too: a manifest written, a manifest its counts are
patched into and a manifest a copy carries are left as they were. An
import, a node's new output or bundle, an older computed install, a kept
output's new title, a collection's details and a publish whose manifest
would pass it are refused in words: the import leaves the account's store
as it was, the installs the output their folder held, the collection its
manifest, and the publish the catalog. An older computed install of bytes
the store does not hold, refused so or for its name, leaves the store as it
was, with no install lock's file made in it. A copy of a
dataset's folder whose manifest would pass it is refused in the cap's words
with 400, here and as another backend process answers it, taking back
what it made of the copy and leaving the copy its store held.
"""

from __future__ import annotations

import dataclasses
import json
import os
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


def _files_of(folder: Path) -> dict[str, bytes]:
    """Each file under *folder*, by its path in it, with its bytes."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _a_byte_past_the_cap(folder: Path, **changes) -> bytes:
    """A manifest of 32 MiB, the shipped one with *changes*, written in
    *folder*, then a line break, which keeps it JSON: its bytes."""
    write_manifest(_of_size(CAP, **changes), folder)
    with open(folder / "manifest.json", "ab") as handle:
        handle.write(b"\n")
    return (folder / "manifest.json").read_bytes()


def _no_parse_from_here(monkeypatch) -> None:
    """Fail the test where ``json.loads`` is called from here on, as
    ``json.load`` calls it too."""

    def _parsed(*_args, **_kwargs):
        pytest.fail("a manifest.json past the cap was parsed")

    monkeypatch.setattr(json, "loads", _parsed)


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


def test_a_manifest_that_grew_past_32_mib_after_its_size_was_read_is_refused_in_words(tmp_path, monkeypatch):
    """A manifest.json that grew past the cap after its size was read is
    refused in the cap's words too, none of it parsed: its read stops a
    byte past the cap, and that byte says so."""
    folder = _folder(tmp_path)
    _a_byte_past_the_cap(folder)

    class SizeReadBeforeItGrew:
        """``os`` as the manifest's reader sees it, whose ``fstat`` gives
        the file's size as 32 MiB, as it was before it grew."""

        def __getattr__(self, name):
            return getattr(os, name)

        def fstat(self, fd):
            return SimpleNamespace(st_size=CAP)

    monkeypatch.setattr(manifest_module, "os", SizeReadBeforeItGrew())
    _no_parse_from_here(monkeypatch)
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


def test_a_manifest_past_32_mib_gets_no_counts_and_is_not_parsed(tmp_path, monkeypatch):
    """A manifest.json past the cap that counts would be patched into is
    read as a dataset's manifest is (``manifest._read_manifest_json``): it
    is left as it was, none of it parsed."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import patch_manifest_file

    folder = _folder(tmp_path)
    before = _a_byte_past_the_cap(folder, row_count=None, feature_count=None)
    _no_parse_from_here(monkeypatch)

    patch_manifest_file(folder / "manifest.json", 10**12, None)

    assert (folder / "manifest.json").read_bytes() == before


def test_an_import_whose_manifest_would_pass_32_mib_is_refused_and_leaves_the_store_as_it_was(
    app, user_and_token, tmp_path,
):
    """An import whose description would take its manifest past the cap is
    refused in words, 400, and the account's store holds the folders it held
    before."""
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


def test_a_kept_outputs_title_that_would_take_its_manifest_past_32_mib_is_refused_and_left_as_it_was(
    app, user_and_token,
):
    """A node's output installed again, the same bytes, is kept where it is
    under its new title (``installer.keep_installed_output``). A title that
    would take its manifest past the cap is refused in words, 400, and the
    manifest keeps the title it had."""
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_computed_file_for_node
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        first = install_computed_file_for_node(
            user_key, b'{"v": 1}', "out.json", "json", node_id="n1", dataflow_id="flow-1", title="Stops",
        )

        with pytest.raises(InstallerError) as refused:
            install_computed_file_for_node(
                user_key, b'{"v": 1}', "out.json", "json", node_id="n1", dataflow_id="flow-1", title="x" * CAP,
            )

        kept = load_dataset_manifest(first.dest)
    assert (str(refused.value), refused.value.status) == (
        f"Failed to update computed dataset manifest: {WRITE_PAST}", 400,
    )
    assert kept.name == "Stops"


def test_a_node_outputs_new_manifest_past_32_mib_is_refused_and_its_held_output_stays(app, user_and_token):
    """A node's new output whose manifest would pass the cap is refused in
    words, 400, before it is written: the folder keeps the output it held,
    its manifest and its data file."""
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_computed_file_for_node
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        held = install_computed_file_for_node(
            user_key, b'{"v": 1}', "a.json", "json", node_id="n1", dataflow_id="flow-1", title="Stops",
        )

        with pytest.raises(InstallerError) as refused:
            install_computed_file_for_node(
                user_key, b'{"v": 2}', "b.json", "json", node_id="n1", dataflow_id="flow-1", title="x" * CAP,
            )

        kept = load_dataset_manifest(held.dest)
    assert (str(refused.value), refused.value.status) == (
        f"Failed to create computed dataset manifest: {WRITE_PAST}", 400,
    )
    assert (kept.name, kept.data_file) == ("Stops", "data/a.json")
    assert (held.dest / "data" / "a.json").read_bytes() == b'{"v": 1}'
    assert not (held.dest / "data" / "b.json").exists()


def test_a_bundles_new_manifest_past_32_mib_is_refused_and_its_held_bundle_stays(app, user_and_token, tmp_path):
    """A node's new bundle whose manifest would pass the cap is refused in
    words, 400, before its parts or its ``bundle.json`` are written: the
    folder keeps the bundle it held."""
    from utk_curio.backend.app.datasets.install.bundle import BundlePart, install_computed_bundle_for_node
    from utk_curio.backend.app.datasets.install.installer import InstallerError
    from utk_curio.backend.app.projects.services import _user_dir_key

    part = tmp_path / "part.json"
    part.write_text('{"k": "v"}', encoding="utf-8")

    def install(user_key, parent, title):
        return install_computed_bundle_for_node(
            user_key,
            [BundlePart(index=0, artifact_id="a1", kind="dict", format="json", label="Part", source_path=part)],
            node_id="n-bundle", parent_artifact_id=parent, dataflow_id="flow-1", title=title,
        )

    user, _token = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        held = install(user_key, "parent-1", "Parts")

        with pytest.raises(InstallerError) as refused:
            install(user_key, "parent-2", "x" * CAP)

        kept = load_dataset_manifest(held.dest)
        bundle = json.loads((held.dest / "data" / "bundle.json").read_text(encoding="utf-8"))
    assert (str(refused.value), refused.value.status) == (f"Failed to create bundle manifest: {WRITE_PAST}", 400)
    assert (kept.name, bundle["parentArtifactId"]) == ("Parts", "parent-1")


def test_an_older_computed_installs_manifest_past_32_mib_is_refused_and_its_held_install_stays(app, user_and_token):
    """``installer.install_computed_file`` asked to replace the install it
    holds with one whose manifest would pass the cap is refused in words,
    400, before it writes: the install it held stays."""
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_computed_file
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        held = install_computed_file(user_key, b"{}", "b.json", "json", title="Held")

        with pytest.raises(InstallerError) as refused:
            install_computed_file(user_key, b"{}", "b.json", "json", title="x" * CAP, replace=True)

        kept = load_dataset_manifest(held.dest)
    assert (str(refused.value), refused.value.status) == (
        f"Failed to create computed dataset manifest: {WRITE_PAST}", 400,
    )
    assert kept.name == "Held"


@pytest.mark.parametrize(
    ("name", "title", "words"),
    [
        ("b.json", "x" * CAP, f"Failed to create computed dataset manifest: {WRITE_PAST}"),
        (
            "../b.json", None,
            "Path traversal blocked: output filename contains a path separator: '../b.json'",
        ),
    ],
    ids=["a-manifest-past-the-cap", "a-name-of-two-segments"],
)
def test_an_older_computed_install_refused_leaves_the_store_as_it_was(app, user_and_token, name, title, words):
    """``installer.install_computed_file`` of bytes the store does not hold,
    refused in words, 400, for a manifest that would pass the cap or a name
    that is not one segment, leaves the account's store holding what it held
    before, every file in it, the install lock's file it would take among
    them."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_computed_file
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        store = user_datasets_dir(user_key)
        before = sorted(path.name for path in store.iterdir()) if store.is_dir() else []

        with pytest.raises(InstallerError) as refused:
            install_computed_file(user_key, b'{"v": "new"}', name, "json", title=title)

        after = sorted(path.name for path in store.iterdir()) if store.is_dir() else []
    assert (str(refused.value), refused.value.status) == (words, 400)
    assert after == before


def test_a_collections_details_that_would_take_its_manifest_past_32_mib_are_refused_in_words(tmp_path):
    """What a cache read of a collection's files, merged into its manifest's
    ``collection`` block (``installer.update_collection``), is refused in
    words, ``InstallerError`` with 400 as an install past the cap is, where
    it would take the manifest past the cap: the manifest stays as it was."""
    from utk_curio.backend.app.datasets.install.installer import InstallerError, update_collection

    folder = _folder(tmp_path)
    write_manifest(_of_size(CAP - 100, collection={"kind": "images"}), folder)
    before = (folder / "manifest.json").read_bytes()

    with pytest.raises(InstallerError) as refused:
        update_collection("a-store", folder, {"details": "x" * 100})

    assert (str(refused.value), refused.value.status) == (
        f"Failed to update collection manifest: {WRITE_PAST}", 400,
    )
    assert (folder / "manifest.json").read_bytes() == before
    assert [path.name for path in folder.iterdir()] == ["manifest.json"]


def test_a_collections_details_for_a_manifest_past_32_mib_are_refused_in_words(tmp_path):
    """What a cache read of a collection's files, for one whose manifest.json
    passes the cap already (``installer.update_collection``), is refused in
    the words of the manifest's read, ``InstallerError`` with 400, as an
    install past the cap is: the manifest stays as it was."""
    from utk_curio.backend.app.datasets.install.installer import InstallerError, update_collection

    folder = _folder(tmp_path)
    before = _a_byte_past_the_cap(folder, collection={"kind": "images"})

    with pytest.raises(InstallerError) as refused:
        update_collection("a-store", folder, {"details": "x"})

    assert (str(refused.value), refused.value.status) == (
        f"Failed to update collection manifest: {READ_PAST}", 400,
    )
    assert (folder / "manifest.json").read_bytes() == before
    assert [path.name for path in folder.iterdir()] == ["manifest.json"]


def test_a_publish_whose_manifest_would_pass_32_mib_is_refused_in_words_before_it_writes(tmp_path, monkeypatch):
    """A publish whose description would take the published manifest past
    the cap is refused in words, 400, and the catalog holds no entry of it."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.infrastructure import storage as ds_storage
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    catalog = tmp_path / "catalog"
    (catalog / "src").mkdir(parents=True)
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: catalog)
    # In a folder the catalog reads datasets from, as test_publish_dataset.py's.
    data_file = catalog / "src" / "out.csv"
    data_file.write_text("a,b\n1,2\n", encoding="utf-8")
    service = DatasetCatalogService(user=None)
    monkeypatch.setattr(service, "get_dataset", lambda *a, **k: {
        "id": "computed.flow-1.n1", "title": "Stops", "format": "csv",
        "path": data_file.as_posix(), "origin": "computed", "producerNodeId": "n1",
    })

    with pytest.raises(DatasetCatalogError) as refused:
        service.publish_dataset("computed.flow-1.n1", {"description": "x" * CAP})

    assert (str(refused.value), refused.value.status) == (WRITE_PAST, 400)
    assert [path.name for path in catalog.iterdir()] == ["src"]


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


def test_a_copys_manifest_past_32_mib_is_refused_before_it_is_parsed(tmp_path, monkeypatch):
    """A copy of a collection reads the manifest.json it carries as a
    dataset's manifest is read: one past the cap is refused in its words,
    none of it parsed, and the copy's is not written."""
    from utk_curio.backend.app.datasets.install.carry import _write_carried_manifest

    folder = _folder(tmp_path)
    _a_byte_past_the_cap(folder)
    target = tmp_path / "copy" / "manifest.json"
    target.parent.mkdir()
    _no_parse_from_here(monkeypatch)

    with pytest.raises(ManifestError) as refused:
        _write_carried_manifest(folder / "manifest.json", target)

    assert str(refused.value) == READ_PAST
    assert not target.exists()


def test_a_folders_dataset_id_is_not_read_from_a_manifest_past_32_mib(tmp_path, monkeypatch):
    """The id a store gives the dataset of a folder its index leaves out is
    read from the folder's manifest.json as a dataset's manifest is read
    (``installed.folder_id``): the manifest's id at the cap, and none past
    it, none of it parsed."""
    from utk_curio.backend.app.datasets.infrastructure import storage
    from utk_curio.backend.app.datasets.repositories.installed import folder_id

    shipped_id = load_dataset_manifest(SHIPPED).id
    monkeypatch.setattr(storage, "dataset_dir", lambda _store, folder: tmp_path / folder)
    at = _folder(tmp_path)
    write_manifest(_of_size(CAP), at)
    past = tmp_path / "past"
    past.mkdir()
    _a_byte_past_the_cap(past)

    found_at = folder_id("a-store", at.name, {})
    _no_parse_from_here(monkeypatch)
    found_past = folder_id("a-store", past.name, {})

    assert (found_at, found_past) == (shipped_id, None)


def test_a_folder_copy_whose_manifest_would_pass_32_mib_is_refused_in_the_caps_words(tmp_path):
    """The one copy of a dataset's folder (``carry.copy_folder``), given a
    manifest to write in the copy that would pass the cap, is refused in the
    cap's words with 400, as an import past it is: it takes back what it
    made of the copy, and the folder it copies stays as it was."""
    from utk_curio.backend.app.datasets.install import carry

    source = _folder(tmp_path)
    write_manifest(load_dataset_manifest(SHIPPED), source)
    (source / "data").mkdir()
    (source / "data" / "rows.csv").write_text("mode,trips\nbus,1\n", encoding="utf-8")
    held = _files_of(source)
    target = tmp_path / "store" / SHIPPED.name
    target.parent.mkdir()

    with pytest.raises(carry.FilesNotCopied) as refused:
        carry.copy_folder(source, target, "Rows", manifest=_of_size(CAP + 1))

    assert (str(refused.value), refused.value.status, refused.value.reason) == (
        f"The files of Rows could not be copied: {WRITE_PAST}.", 400, WRITE_PAST,
    )
    assert not target.exists()
    assert _files_of(source) == held


def test_a_copy_another_backend_process_refused_past_32_mib_keeps_its_words():
    """A copy another backend process of the start refused with 400 for a
    manifest.json past the cap comes back as that process answered it, its
    words and its status alone (``owner_calls``): those words are said as
    the copy's (``carry.not_copied_words``), as this process's own refusal's
    are. A 400 in other words is no copy's."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.install import carry

    said = [f"The files of Rows could not be copied: {words}." for words in (READ_PAST, WRITE_PAST)]

    assert [carry.not_copied_words(DatasetCatalogError(words, 400)) for words in said] == said
    assert carry.not_copied_words(DatasetCatalogError("The files of Rows could not be copied.", 400)) is None


def test_a_saved_outputs_copy_whose_manifest_would_pass_32_mib_is_refused_and_the_copy_held_stays(
    app, user_and_token,
):
    """A node's saved output copied into another dataflow
    (``copy.stage_computed_copy``), whose copy's manifest, naming the
    dataflow it goes to, would pass the cap, is refused in the cap's words
    with 400: it leaves no staging folder, and the copy the store held of
    that output stays as it was."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.install.copy import place_staged_copy, stage_computed_copy
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, _token = user_and_token
    with app.app_context():
        key = _user_dir_key(user)
        source = install_computed_file_for_node(
            key, b'{"v": 1}', "out.json", "json", node_id="n1", dataflow_id="flow-1", title="Stops",
        ).dest

        def copy(dataflow_name: str):
            return stage_computed_copy(
                key, source.name, target_key=key, node_id="n2", dataflow_id="flow-2", dataflow_name=dataflow_name,
            )

        held = place_staged_copy(key, copy("Trips")).dest
        before = _files_of(held)
        # The output's manifest grown to the cap: its copy's, which names a
        # dataflow of a thousand characters, would pass it.
        grown = load_dataset_manifest(source)
        bare = len(manifest_text(dataclasses.replace(grown, description="")).encode("utf-8"))
        replace_manifest(dataclasses.replace(grown, description="x" * (CAP - bare)), source)
        assert (source / "manifest.json").stat().st_size == CAP

        with pytest.raises(carry.FilesNotCopied) as refused:
            copy("T" * 1000)

        staging = [path.name for path in user_datasets_dir(key).iterdir() if path.name.startswith(".copy-")]
    assert (str(refused.value), refused.value.status) == (
        f"The files of Stops could not be copied: {WRITE_PAST}.", 400,
    )
    assert _files_of(held) == before
    assert staging == []

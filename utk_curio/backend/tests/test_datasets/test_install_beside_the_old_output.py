"""A node's new output goes into its computed dataset beside the old one.

A play with Save on installs each new output of a node into the same dataset
folder, ``computed.<dataflow>.<node>@1``, and it does so without the project's
spec lock. The install used to remove the folder first and then write the new
output, so a reader in between (a dashboard being built, a visitor's canvas, a
run reading the saved output as an input) found no output at all. Until now a
copy of each saved output in the shared data directory covered for it.

Now the new output's files go in beside the old one's, the manifest is then
replaced to name them, and only then do the old output's files go. A reader
finds the whole old output or the whole new one, and an install that fails
leaves the old one as it was, and takes back what it wrote beside it
(``take_back.taken_back_if_it_fails``). A file of the old output's name, a
data file, a bundle's part or its bundle.json, is written under a name of its
own and moved over the old one only once the install has succeeded.

Artifacts are written through the real ``save_to_duckdb``, as node runs write
them.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from utk_curio.backend.app.datasets.domain import manifest as manifest_domain
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.app.datasets.install import bundle as bundle_module
from utk_curio.backend.app.datasets.install import installer as installer_module
from utk_curio.backend.app.datasets.install.bundle import install_node_output
from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.tests.test_datasets.computed_test_helpers import store_sandbox_artifact
from utk_curio.sandbox.util.catalog_helpers import files_read_beside, listed_bundle_parts

USER = "1"
DATAFLOW = "df-beside"
NODE = "py-1"

#: The data file's name an output of the old one's name has each time.
SAME_NAME = "output.parquet"

#: The names of two runs' folders (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2
OTHER_RUN = "k" + "fedcba9876543210" * 2

#: The decode sidecars of the old output of that name and of a new one.
OLD_SIDECAR = json.dumps({"frame_metadata": {"name": "old frames"}})
NEW_SIDECAR = json.dumps({"frame_metadata": {"name": "new frames"}})


def _install(art_id: str, data_type: str):
    return install_node_output(
        USER,
        node_id=NODE,
        path_ref=art_id,
        data_type=data_type,
        node_name="Python Computation",
        dataflow_id=DATAFLOW,
        node_type="curio.builtin/python-computation",
    )


def _dest() -> Path:
    return dataset_dir(USER, f"{computed_dataset_id(NODE, DATAFLOW)}@1")


def _whole_output(dest: Path):
    """What a reader finds in *dest*: the bytes of the data file its manifest
    names, and of every part a bundle lists, by name. None when the folder
    names no whole output."""
    try:
        manifest = manifest_domain.load_dataset_manifest(dest)
    except Exception:  # noqa: BLE001 - no manifest, or half of one, is no output
        return None
    data = dest / manifest.data_file
    if not data.is_file():
        return None
    if data.name != "bundle.json":
        return {manifest.data_file: data.read_bytes()}
    listed = listed_bundle_parts(data)
    if len(listed) != len(json.loads(data.read_text(encoding="utf-8"))["parts"]):
        return None
    return {entry["file"]: file.read_bytes() for entry, file in listed}


def _files_in(dest: Path) -> set[Path]:
    return {path for path in dest.rglob("*") if path.is_file()}


def _files_of_the_output(dest: Path) -> set[Path]:
    """The files of the output the manifest names: the manifest, the data
    file and the files read beside it, and for a bundle every part it lists
    with theirs."""
    data = dest / manifest_domain.load_dataset_manifest(dest).data_file
    files = {dest / "manifest.json", data, *files_read_beside(data)}
    if data.name == "bundle.json":
        for _entry, part in listed_bundle_parts(data):
            files |= {part, *files_read_beside(part)}
    return {file.resolve() for file in files}


def _table(n: int) -> str:
    return store_sandbox_artifact(pd.DataFrame({"n": list(range(n))}))


def _pair(n: int) -> str:
    return store_sandbox_artifact((pd.DataFrame({"a": [n]}), pd.DataFrame({"b": [n, n]})))


def _parquet(frame: pd.DataFrame) -> bytes:
    import io

    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def _rows_naming(run: str) -> bytes:
    """A table whose one row names a file of the run's folder *run*, as a
    frame a node derived does."""
    url = f"/api/datasets/ds-1/media/0123456789abcdef@1000?variant=original&kept={run}"
    return _parquet(pd.DataFrame({"frame": [url]}))


def _install_named(file_bytes: bytes, decode_sidecar: str | None):
    """Install *file_bytes* as the node's output, its data file named
    :data:`SAME_NAME`, as a save names it each time."""
    return installer_module.install_computed_file_for_node(
        USER, file_bytes, SAME_NAME, "parquet", node_id=NODE, dataflow_id=DATAFLOW, decode_sidecar=decode_sidecar,
    )


def _full_disk(*_args, **_kwargs):
    raise OSError(28, "No space left on device")


def _record_readers(monkeypatch, module, name: str, seen: list) -> None:
    """Have *module*.*name* note what a reader of the dataset finds each time
    the install calls it, then do what it does."""
    real = getattr(module, name)

    def noting(*args, **kwargs):
        seen.append(_whole_output(_dest()))
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, noting)


# -- A reader during an install --------------------------------------------

def test_a_reader_finds_the_old_table_while_the_new_one_goes_in(app, monkeypatch):
    _install(_table(2), "dataframe")
    old = _whole_output(_dest())
    assert old is not None
    seen: list = []
    _record_readers(monkeypatch, installer_module, "_link_or_copy", seen)

    _install(_table(3), "dataframe")

    assert seen, "the new table was never placed"
    assert all(found == old for found in seen), (
        "while the new table went in, a reader found "
        f"{[None if found is None else sorted(found) for found in seen]}, not the old output"
    )
    new = _whole_output(_dest())
    assert new is not None and new != old


def test_a_reader_finds_the_old_bundle_while_the_new_one_goes_in(app, monkeypatch):
    _install(_pair(1), "outputs")
    old = _whole_output(_dest())
    assert old is not None and len(old) == 2
    seen: list = []
    _record_readers(monkeypatch, bundle_module, "_write_frame_sidecar", seen)

    _install(_pair(2), "outputs")

    assert len(seen) == 2, "each new frame part is written with its sidecar"
    assert all(found == old for found in seen), (
        "while the new bundle went in, a reader found "
        f"{[None if found is None else sorted(found) for found in seen]}, not the old output"
    )
    new = _whole_output(_dest())
    assert new is not None and len(new) == 2 and new != old


# -- An install that fails --------------------------------------------------

def test_an_install_that_fails_leaves_the_old_table(app, monkeypatch):
    _install(_table(2), "dataframe")
    old = _whole_output(_dest())

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(installer_module, "_link_or_copy", disk_full)
    with pytest.raises(OSError):
        _install(_table(3), "dataframe")

    assert _whole_output(_dest()) == old


def test_an_install_that_fails_leaves_the_old_bundle(app, monkeypatch):
    _install(_pair(1), "outputs")
    old = _whole_output(_dest())

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(bundle_module, "_write_frame_sidecar", disk_full)
    with pytest.raises(OSError):
        _install(_pair(2), "outputs")

    assert _whole_output(_dest()) == old


def _entries_in(dest: Path) -> dict:
    """Each entry below *dest*, by its path: a file's bytes, None for a
    folder."""
    return {path: path.read_bytes() if path.is_file() else None for path in dest.rglob("*")}


def _out_of_open_files(_path):
    import errno
    import os

    raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))


def test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote(app, monkeypatch):
    """A new table goes in beside the old one, and reading which runs'
    folders its rows name meets an error that says nothing of them, out of
    open files: the install is refused, 503, and takes back the data file
    it wrote, so the folder holds the old output's entries alone, as they
    were."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.reads import ReadRefused

    _install(_table(2), "dataframe")
    dest = _dest()
    before = _entries_in(dest)

    monkeypatch.setattr(media_records, "_refs_in_parquet", _out_of_open_files)
    with pytest.raises(ReadRefused):
        _install(_table(3), "dataframe")

    assert _entries_in(dest) == before, "a refused install left what it wrote beside the old output"


def test_an_install_that_fails_takes_back_the_parts_it_wrote(app, monkeypatch):
    """A new bundle goes in beside the old one, and the disk fills as its
    second part's sidecar is written, its first part whole with its
    sidecar: the install fails and takes back the folder it put its parts
    in, so the folder holds the old bundle's entries alone, as they were."""
    _install(_pair(1), "outputs")
    dest = _dest()
    before = _entries_in(dest)
    writing, written = bundle_module._write_frame_sidecar, []

    def full_at_the_second(data_file, meta_json):
        written.append(data_file)
        if len(written) == 2:
            raise OSError(28, "No space left on device")
        return writing(data_file, meta_json)

    monkeypatch.setattr(bundle_module, "_write_frame_sidecar", full_at_the_second)
    with pytest.raises(OSError):
        _install(_pair(2), "outputs")

    assert len(written) == 2, "the install never reached its second part"
    assert _entries_in(dest) == before, "a failed install left what it wrote beside the old bundle"


def test_an_install_that_cannot_take_back_what_it_wrote_counts_it_and_the_next_install_removes_it(
    app, monkeypatch, caplog,
):
    """A new table's install is refused as its rows cannot be read now, and
    its take-back cannot remove the data file it wrote, refused: the file
    stays beside the old output, which the folder still names, and the log
    says how many entries stayed. The next install of a new output removes
    it."""
    import errno
    import logging
    import os

    from utk_curio.backend.app.datasets.install import media_records, take_back
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.reads import ReadRefused

    _install(_table(2), "dataframe")
    dest = _dest()
    old = _whole_output(dest)
    held = _files_in(dest)
    refused_one = _table(3)
    removing = exec_folders.Folder.remove

    def refused(folder, name, **options):
        if name.endswith(".parquet"):
            raise OSError(errno.EACCES, os.strerror(errno.EACCES), folder.at(name))
        return removing(folder, name, **options)

    with monkeypatch.context() as failing, caplog.at_level(logging.WARNING, logger=take_back.__name__):
        failing.setattr(media_records, "_refs_in_parquet", _out_of_open_files)
        failing.setattr(exec_folders.Folder, "remove", refused)
        with pytest.raises(ReadRefused):
            _install(refused_one, "dataframe")

    left = _files_in(dest) - held
    assert [file.suffix for file in left] == [".parquet"], left
    assert _whole_output(dest) == old
    assert "could not take back 1 of the entries it wrote" in caplog.text, caplog.text

    _install(_table(4), "dataframe")

    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)
    assert not any(file.exists() for file in left), left


@pytest.mark.parametrize("step", ["its-sidecar", "its-record", "its-manifest"])
def test_an_install_that_fails_at_each_step_keeps_the_old_output_of_its_name_as_it_was(app, monkeypatch, step):
    """A new table of the old one's data file name goes in, its sidecar and
    the runs' folder its rows name other than the old one's, and fails at
    each step after its data file is written: as its sidecar is written (a
    full disk), as its rows are read (out of open files, 503) and as its
    manifest is written (a full disk). The folder holds the old output's
    entries alone, its data file, sidecar and record among them, as they
    were, byte for byte."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.reads import ReadRefused

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    before = _entries_in(dest)
    data = dest / "data" / SAME_NAME
    assert {data, installer_module._decode_sidecar_path(data), media_records.record_path(data)} <= set(before)
    module, name, failing, raised = {
        "its-sidecar": (installer_module, "write_decode_sidecar", _full_disk, OSError),
        "its-record": (media_records, "_refs_in_parquet", _out_of_open_files, ReadRefused),
        "its-manifest": (installer_module, "replace_manifest", _full_disk, OSError),
    }[step]
    monkeypatch.setattr(module, name, failing)

    with pytest.raises(raised):
        _install_named(_rows_naming(OTHER_RUN), NEW_SIDECAR)

    assert _entries_in(dest) == before, "a failed install changed the old output's files of its name"


def test_a_new_output_of_the_old_ones_name_takes_its_place_with_its_sidecar_and_record(app):
    """A new table of the old one's data file name goes in: the folder holds
    its data file, its sidecar and its record under the old one's names, and
    nothing else. A newer one with no sidecar, whose rows name no run's
    folder, leaves neither the old sidecar nor the old record."""
    from utk_curio.backend.app.datasets.install import media_records

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    data = dest / "data" / SAME_NAME
    new = _rows_naming(OTHER_RUN)

    _install_named(new, NEW_SIDECAR)

    assert data.read_bytes() == new
    assert installer_module.decode_sidecar_beside(data) == NEW_SIDECAR
    assert json.loads(media_records.record_path(data).read_text(encoding="utf-8")) == {"folders": [OTHER_RUN]}
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)

    newest = _parquet(pd.DataFrame({"n": [1, 2]}))
    _install_named(newest, None)

    assert data.read_bytes() == newest
    assert {file.relative_to(dest).as_posix() for file in _files_in(dest)} == {"manifest.json", f"data/{SAME_NAME}"}


@pytest.mark.parametrize("artifact", ["another-artifact", "the-same-artifact"])
def test_a_bundle_whose_manifest_fails_keeps_the_old_bundle_as_it_was(app, monkeypatch, artifact):
    """A new bundle goes in beside an old one, and the disk fills as its
    manifest is written, the last step of its install. The install fails,
    and the folder holds the old bundle's entries alone, its bundle.json
    among them, as they were, byte for byte. So too for the same artifact's
    bundle again, whose parts have the names of the old one's, in the
    folder the old bundle.json names, where that bundle.json is not as the
    install writes it (as an older Curio wrote it)."""
    first = _pair(1)
    _install(first, "outputs")
    dest = _dest()
    if artifact == "the-same-artifact":
        held = dest / "data" / "bundle.json"
        held.write_text(json.dumps(json.loads(held.read_text(encoding="utf-8"))), encoding="utf-8")
    before = _entries_in(dest)

    monkeypatch.setattr(bundle_module, "replace_manifest", _full_disk)
    with pytest.raises(OSError):
        _install(first if artifact == "the-same-artifact" else _pair(2), "outputs")

    assert _entries_in(dest) == before, "a failed install changed the old bundle"


# -- What the folder holds afterwards ---------------------------------------

@pytest.mark.parametrize(
    "first,second",
    [
        ((_table, 2, "dataframe"), (_table, 3, "dataframe")),
        ((_pair, 1, "outputs"), (_pair, 2, "outputs")),
        ((_table, 2, "dataframe"), (_pair, 1, "outputs")),
        ((_pair, 1, "outputs"), (_table, 2, "dataframe")),
    ],
    ids=["table-then-table", "bundle-then-bundle", "table-then-bundle", "bundle-then-table"],
)
def test_the_old_output_files_go_once_the_new_one_is_named(app, first, second):
    make, n, data_type = first
    _install(make(n), data_type)
    make, n, data_type = second

    _install(make(n), data_type)

    dest = _dest()
    assert _whole_output(dest) is not None
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)
    # No folder the old output's parts sat in is left behind.
    assert all(any(folder.iterdir()) for folder in dest.rglob("*") if folder.is_dir())


def test_a_keep_decided_before_a_newer_output_went_in_writes_nothing_over_it(app):
    """A save that found the folder holding its output only rewrites the
    manifest, and a play can install a newer output in between. The keep
    reads the folder again under the install lock and leaves the newer output
    as it is, rather than naming the files that install removed."""
    import dataclasses

    from utk_curio.backend.app.datasets.install.installer import keep_installed_output

    _install(_table(2), "dataframe")
    dest = _dest()
    as_the_save_saw_it = manifest_domain.load_dataset_manifest(dest)
    _install(_table(3), "dataframe")
    newer = _whole_output(dest)
    assert newer is not None

    keep_installed_output(USER, dest, dataclasses.replace(as_the_save_saw_it, name="Renamed by a save"))

    assert _whole_output(dest) == newer
    assert manifest_domain.load_dataset_manifest(dest).name != "Renamed by a save"


def test_the_same_output_again_keeps_its_files(app):
    art = _pair(1)
    _install(art, "outputs")
    data_files = {file for file in _files_in(_dest()) if file.name != "manifest.json"}
    before = {file: file.stat().st_ino for file in data_files}

    _install(art, "outputs")

    assert {file: file.stat().st_ino for file in data_files if file.exists()} == before

"""A node's new output goes into its computed dataset beside the old one.

A play with Save on installs each new output of a node into the same dataset
folder, ``computed.<dataflow>.<node>@1``, and it does so without the project's
spec lock. The install used to remove the folder first and then write the new
output, so a reader in between (a dashboard being built, a visitor's canvas, a
run reading the saved output as an input) found no output at all. Until now a
copy of each saved output in the shared data directory covered for it.

Now the new output's files go in beside the old one's, the manifest is then
replaced to name them, and only then do the old output's files go. An install
that fails takes back what it wrote (``take_back.taken_back_if_it_fails``).
A file of the old output's name, a data file, a bundle's part or its
bundle.json, is written under a name of its own and moved over the old one
once the manifest names the new output, one at a time, so a reader can find
old files of those names beside new ones until the last is moved, or put
back when a move fails: a move that fails puts back each one made, the
manifest among them, but for a file it cannot put back, which the log names,
and the next install of a new output puts the folder right. The Install of
a node's output whose install a full disk or an input or output error stops
answers 503 in words, and the install keeps nothing of the new output. One
whose dataflow's row SQLite cannot write now, after the dataflow lists the
output, answers 503 in words that say it is listed; one whose read of that
row SQLite cannot make now, before the list is written, answers 503 in words
that say it is in the store but not yet listed. The Install of a list output
that names no node counts its rows. An install whose rows the read
``media.refs`` reads, and whose read meets an input or output error, refuses
503 and keeps nothing, as one whose rows the backend reads itself does.

Artifacts are written through the real ``save_to_duckdb``, as node runs write
them.
"""
from __future__ import annotations

import errno
import json
import os
import re
from pathlib import Path

import pandas as pd
import pytest

from utk_curio.backend.app.datasets.domain import manifest as manifest_domain
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.app.datasets.install import bundle as bundle_module
from utk_curio.backend.app.datasets.install import installer as installer_module
from utk_curio.backend.app.datasets.install.bundle import install_node_output
from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    SQLITE_REFUSALS,
    store_sandbox_artifact,
    the_dataflows_log_stopped,
)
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
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util import saved_rows

    _install(_table(2), "dataframe")
    dest = _dest()
    before = _entries_in(dest)

    monkeypatch.setattr(saved_rows, "refs_in_parquet", _out_of_open_files)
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

    from utk_curio.backend.app.datasets.install import take_back
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util import saved_rows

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
        failing.setattr(saved_rows, "refs_in_parquet", _out_of_open_files)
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
    from utk_curio.sandbox.util import saved_rows

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    before = _entries_in(dest)
    data = dest / "data" / SAME_NAME
    assert {data, installer_module._decode_sidecar_path(data), media_records.record_path(data)} <= set(before)
    module, name, failing, raised = {
        "its-sidecar": (installer_module, "write_decode_sidecar", _full_disk, OSError),
        "its-record": (saved_rows, "refs_in_parquet", _out_of_open_files, ReadRefused),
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


# -- A move into place that fails --------------------------------------------

def _moves_into_place_fail_at(monkeypatch, module, at: int, then: str | None = None) -> list:
    """Once the install has named its new output in its manifest
    (*module*'s ``replace_manifest``), have its *at*-th move into place
    fail, an input or output error: a file it wrote under a name of its
    own, which starts with a dot, moved over a file of the output's name,
    or a file of the output's name removed. No move is counted after it;
    with *then*, each move over the file of that name after it fails too.
    The moves counted, by the names of the files they go to."""
    import errno
    import os

    replacing, removing, writing = os.replace, os.unlink, module.replace_manifest
    named, tried, failed = [], [], []

    def fail(name):
        failed.append(name)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    def counted(name):
        tried.append(name)
        if len(tried) == at:
            fail(name)

    def replace(source, target, *args, **kwargs):
        name = Path(target).name
        if failed and name == then:
            fail(name)
        if named and not failed and Path(source).name.startswith(".") and not Path(source).name.endswith(".part"):
            counted(name)
        return replacing(source, target, *args, **kwargs)

    def unlink(path, *args, **kwargs):
        if named and not failed and not args and not kwargs and not Path(path).name.startswith("."):
            counted(Path(path).name)
        return removing(path, *args, **kwargs)

    def replace_manifest(*args, **kwargs):
        writing(*args, **kwargs)
        named.append(True)

    monkeypatch.setattr(module, "replace_manifest", replace_manifest)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "unlink", unlink)
    return tried


def _fails(install) -> bool:
    """Whether *install* raises an ``OSError``."""
    try:
        install()
    except OSError:
        return True
    return False


@pytest.mark.parametrize("new", ["with-its-sidecar-and-record", "with-neither"])
@pytest.mark.parametrize("at", [1, 2, 3], ids=["its-data-file", "its-sidecar", "its-record"])
def test_an_install_whose_move_into_place_fails_keeps_the_old_output_as_it_was(app, monkeypatch, caplog, new, at):
    """A new table of the old one's data file name goes in, with its sidecar
    and the runs' folder its rows name other than the old one's, or with no
    sidecar and rows that name no run's folder, so the old sidecar and
    record go. Its manifest names it, and then its move into place fails at
    each move in turn, an input or output error: the install fails, puts
    back each file it moved or removed, the manifest too, and the folder
    holds the old output's entries alone, as they were, byte for byte. The
    log names the move that failed."""
    import logging

    from utk_curio.backend.app.datasets.install import media_records, take_back

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    before = _entries_in(dest)
    data = dest / "data" / SAME_NAME
    moves = [data.name, installer_module._decode_sidecar_path(data).name, media_records.record_path(data).name]
    file_bytes, sidecar = {
        "with-its-sidecar-and-record": (_rows_naming(OTHER_RUN), NEW_SIDECAR),
        "with-neither": (_parquet(pd.DataFrame({"n": [1, 2]})), None),
    }[new]
    tried = _moves_into_place_fail_at(monkeypatch, installer_module, at)

    with pytest.raises(OSError), caplog.at_level(logging.WARNING, logger=take_back.__name__):
        _install_named(file_bytes, sidecar)

    assert tried == moves[:at], tried
    assert _entries_in(dest) == before, f"a move into place that failed at {moves[at - 1]} changed the old output"
    assert f"could not put its {moves[at - 1]} in place" in caplog.text, caplog.text


def test_a_bundles_moves_into_place_that_fail_at_each_one_keep_the_old_bundle_as_it_was(app, monkeypatch):
    """The same artifact's bundle goes in again beside the old one, whose
    bundle.json is not as the install writes it (as an older Curio wrote
    it): its parts of the old one's names, in the folder the old
    bundle.json names, and its bundle.json go into place once its manifest
    names it. Those moves fail at each one in turn, an input or output
    error: each time, the folder holds the old bundle's entries alone, as
    they were, byte for byte. Once none fails, the new bundle is in place,
    and nothing else."""
    first = _pair(1)
    _install(first, "outputs")
    dest = _dest()
    held = dest / "data" / "bundle.json"
    held.write_text(json.dumps(json.loads(held.read_text(encoding="utf-8"))), encoding="utf-8")
    before = _entries_in(dest)

    for at in range(1, 20):
        with monkeypatch.context() as failing:
            tried = _moves_into_place_fail_at(failing, bundle_module, at)
            failed = _fails(lambda: _install(first, "outputs"))
        if not failed:
            break
        assert len(tried) == at, tried
        assert _entries_in(dest) == before, f"a move into place that failed at {tried[-1]} changed the old bundle"
    else:
        pytest.fail("the install failed at each of 19 moves into place")

    assert len(tried) == at - 1 and "bundle.json" in tried, tried
    assert at > 3, f"the install made {at - 1} moves into place, fewer than its two parts and its bundle.json"
    assert held.read_text(encoding="utf-8") != before[held].decode("utf-8")
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)


def test_an_install_that_cannot_put_back_a_file_names_it_and_the_next_install_puts_the_folder_right(
    app, monkeypatch, caplog,
):
    """A new table of the old one's data file name goes in, its sidecar and
    the runs' folder its rows name other than the old one's, and the move of
    its record into place fails, an input or output error, its data file
    and sidecar in place by then. Putting its data file back fails too: the
    log names it, with the name the old data file stays under beside the
    output, and the folder holds the old manifest, sidecar and record, the
    new data file and the old one under that name, and nothing else. The
    next install of a new output puts the folder right: it holds that
    output's files alone."""
    import logging

    from utk_curio.backend.app.datasets.install import media_records, take_back

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    before = _entries_in(dest)
    data = dest / "data" / SAME_NAME
    new = _rows_naming(OTHER_RUN)

    with monkeypatch.context() as failing, caplog.at_level(logging.WARNING, logger=take_back.__name__):
        tried = _moves_into_place_fail_at(failing, installer_module, 3, then=SAME_NAME)
        with pytest.raises(OSError):
            _install_named(new, NEW_SIDECAR)

    assert tried == [data.name, installer_module._decode_sidecar_path(data).name,
                     media_records.record_path(data).name], tried
    aside = [path for path in data.parent.iterdir() if path.name.endswith(f"-{SAME_NAME}.held")]
    assert [path.read_bytes() for path in aside] == [before[data]], aside
    assert f"could not put back its old {SAME_NAME}, which stays as {aside[0].name}" in caplog.text, caplog.text
    after = _entries_in(dest)
    assert set(after) == {*before, *aside}, sorted(after)
    assert after[data] == new
    assert {path: after[path] for path in before if path != data} == {
        path: held for path, held in before.items() if path != data
    }, "the old manifest, sidecar and record were not put back"

    newest = _parquet(pd.DataFrame({"n": [1, 2]}))
    _install_named(newest, None)

    assert data.read_bytes() == newest
    assert {file.relative_to(dest).as_posix() for file in _files_in(dest)} == {"manifest.json", f"data/{SAME_NAME}"}


def test_a_failed_install_takes_back_what_it_moved_where_the_folder_held_none(app, monkeypatch, caplog):
    """A new table of the old one's data file name goes in with a sidecar,
    where the old one has none, and the move of its record into place
    fails, an input or output error, its data file and sidecar in place by
    then. The install puts back the old data file and manifest, and takes
    back the sidecar with what it wrote, through the take-back's sweep:
    refused there, the sidecar stays beside the old output, which the
    folder still names, as they were, and the log says how many entries
    stayed. The next install of a new output removes it."""
    import errno
    import logging
    import os

    from utk_curio.backend.app.datasets.install import media_records, take_back
    from utk_curio.sandbox.isolation import exec_folders

    _install_named(_parquet(pd.DataFrame({"n": [1, 2]})), None)
    dest = _dest()
    before = _entries_in(dest)
    data = dest / "data" / SAME_NAME
    sidecar = installer_module._decode_sidecar_path(data)
    assert sidecar not in before and media_records.record_path(data) not in before, sorted(before)
    removing = exec_folders.Folder.remove

    def refused(folder, name, **options):
        if name == sidecar.name:
            raise OSError(errno.EACCES, os.strerror(errno.EACCES), folder.at(name))
        return removing(folder, name, **options)

    with monkeypatch.context() as failing, caplog.at_level(logging.WARNING, logger=take_back.__name__):
        tried = _moves_into_place_fail_at(failing, installer_module, 3)
        failing.setattr(exec_folders.Folder, "remove", refused)
        with pytest.raises(OSError):
            _install_named(_rows_naming(OTHER_RUN), NEW_SIDECAR)

    assert tried == [data.name, sidecar.name, media_records.record_path(data).name], tried
    after = _entries_in(dest)
    assert set(after) == {*before, sidecar}, sorted(after)
    assert {path: after[path] for path in before} == before, "the old output was not put back as it was"
    assert "could not take back 1 of the entries it wrote" in caplog.text, caplog.text

    newest = _parquet(pd.DataFrame({"n": [3]}))
    _install_named(newest, None)

    assert data.read_bytes() == newest
    assert {file.relative_to(dest).as_posix() for file in _files_in(dest)} == {"manifest.json", f"data/{SAME_NAME}"}


@pytest.mark.parametrize("held", ["as-its-manifest-is-written", "as-its-record-moves-into-place"])
def test_a_copy_made_while_an_install_is_under_way_leaves_out_the_files_it_works_on(app, monkeypatch, held):
    """A new table of the old one's data file name goes in, its sidecar and
    the runs' folder its rows name other than the old one's, and a copy of
    the dataset is made while the install is under way, as Save a copy
    makes it: as its manifest is written, its new files written under names
    of their own and its record held back, and as its record moves into
    place, the old files under their second names. The copy holds the
    output's files alone, none of the files the install works on, and the
    install goes on and puts the new output in place."""
    import os

    from utk_curio.backend.app.datasets.install import copy as copy_module
    from utk_curio.backend.app.datasets.install import media_records

    _install_named(_rows_naming(RUN), OLD_SIDECAR)
    dest = _dest()
    data = dest / "data" / SAME_NAME
    record = media_records.record_path(data)
    new = _rows_naming(OTHER_RUN)
    copies = []

    def copy_now():
        working = sorted(path.name for path in dest.rglob(".*"))
        staged = copy_module.stage_computed_copy(USER, dest.name, target_key=USER, node_id="py-copy",
                                                 dataflow_id="df-copy")
        copies.append((copy_module.place_staged_copy(USER, staged).dest, working))

    if held == "as-its-manifest-is-written":
        writing = installer_module.replace_manifest

        def replace_manifest(*args, **kwargs):
            copy_now()
            return writing(*args, **kwargs)

        monkeypatch.setattr(installer_module, "replace_manifest", replace_manifest)
    else:
        replacing = os.replace

        def replace(source, target, *args, **kwargs):
            if Path(target) == record and Path(source).name.startswith("."):
                copy_now()
            return replacing(source, target, *args, **kwargs)

        monkeypatch.setattr(os, "replace", replace)

    _install_named(new, NEW_SIDECAR)

    [(copied, working)] = copies
    assert working, "the install worked on no file under a name of its own when the copy was made"
    assert sorted(path.relative_to(copied).as_posix() for path in copied.rglob("*")) == sorted([
        "manifest.json", "data", f"data/{SAME_NAME}", f"data/{installer_module._decode_sidecar_path(data).name}",
        f"data/{record.name}",
    ]), f"the copy holds files the install worked on: {working}"
    assert data.read_bytes() == new
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)


#: A node's list output of two rows.
ROWS = [{"stop": "alpha", "riders": 1}, {"stop": "beta", "riders": 2}]

#: The writes of the install an Install of a node's list output makes, in
#: their order: its data file, the counts sidecar that keeps its count owed,
#: and the folder's manifest, each made under a temporary name and then moved
#: into place (``installer.write_whole``, ``manifest.replace_manifest``).
INSTALL_WRITES = ["its-file", "its-owed-mark", "its-manifest"]

#: What the dataset folder holds as the Install comes, with each write of its
#: install there: nothing, an earlier output of the node that a play
#: installed, or this output as a play installed it, under the node's earlier
#: name, which the install keeps in place, writing no data file
#: (``installer.keep_installed_output``).
STOPPED_WRITES = [
    *((held, write) for held in ("nothing", "an-earlier-output") for write in INSTALL_WRITES),
    *(("the-same-output", write) for write in INSTALL_WRITES[1:]),
]

#: A file's temporary name as it is written, and the name it goes to.
_PARTIAL = re.compile(r"\.(?P<target>.+)\.[0-9a-f]{32}\.part")


def _stopped_at(monkeypatch, folder: Path, write: str, number: int) -> list:
    """Have the first write *write* (:data:`INSTALL_WRITES`) into the dataset
    folder *folder* fail with the error *number*, as a full disk or a disk
    that fails a write fails it, and every other write go on: a write under
    a temporary name (``installer.write_whole``, ``manifest.replace_manifest``),
    as an install writes its files and its manifest, or in place. The names
    of the writes it stopped."""
    stopped: list = []
    folder = folder.resolve()

    def is_it(path: Path) -> bool:
        if stopped:
            return False
        found = _PARTIAL.fullmatch(path.name)
        target, place = (found.group("target") if found else path.name), path.resolve().parent
        if write == "its-manifest":
            return place == folder and target == "manifest.json"
        if place != folder / "data":
            return False
        if write == "its-owed-mark":
            return target.endswith(".meta.json")
        return not target.endswith((".meta.json", ".media.json", ".decode.json"))

    def stopping(real):
        def written(self, *args, **kwargs):
            if is_it(Path(self)):
                stopped.append(Path(self).name)
                raise OSError(number, os.strerror(number), str(self))
            return real(self, *args, **kwargs)
        return written

    monkeypatch.setattr(Path, "write_bytes", stopping(Path.write_bytes))
    monkeypatch.setattr(Path, "write_text", stopping(Path.write_text))
    return stopped


def _held(folder: Path) -> dict | None:
    """What the folder *folder* holds, by each path in it: a file's bytes,
    None for a folder. None where there is no folder."""
    if not folder.exists():
        return None
    return {path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None
            for path in folder.rglob("*")}


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
@pytest.mark.parametrize(("held", "write"), STOPPED_WRITES, ids=[f"{held}-{write}" for held, write in STOPPED_WRITES])
def test_an_install_a_full_disk_or_an_input_or_output_error_stops_answers_503_and_keeps_nothing(
    client, user_and_token, monkeypatch, held, write, number,
):
    """The Install of a node's output, a list of two rows, whose write of its
    data file, of the mark that its count is owed or of its manifest finds
    no room, or meets an input or output error, answers 503, in words that
    say the output could not be added now, and why. Its install keeps
    nothing: the folder holds what it held, no folder where there was none,
    an earlier output a play installed there, or this output as a play
    installed it, under the node's earlier name. The same Install made again
    then adds the output, its rows counted."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    user_key = _user_dir_key(user)
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(user_key, f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    if held == "an-earlier-output":
        install_node_output(user_key, node_id=NODE, path_ref=store_sandbox_artifact(ROWS[:1], node_id=NODE),
                            data_type="list", node_name="Stops", dataflow_id=project_id)
    elif held == "the-same-output":
        install_node_output(user_key, node_id=NODE, path_ref=art_id, data_type="list",
                            node_name="Python Computation", dataflow_id=project_id)
    before = _held(folder)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})
    stopped = _stopped_at(monkeypatch, folder, write, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert len(stopped) == 1, stopped
    assert _held(folder) == before

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert added.get_json().get("rowCount") == 2, added.get_json()


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
def test_an_install_whose_folders_lock_file_cannot_be_made_now_answers_503_and_makes_nothing(
    client, user_and_token, monkeypatch, number,
):
    """The Install of a node's output, a list of two rows, whose install
    cannot make the file of its folder's install lock, no room or an input
    or output error stopping it, answers 503 in the words of an install that
    could not be made now, and makes no folder of the output. The same
    Install made again adds the output, its rows counted."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    lock = (folder.parent / f".{folder.name}.install.lock").resolve()
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})
    real = file_locks.interprocess_lock
    stopped: list = []

    def not_made_now(lock_path, *args, **kwargs):
        if not stopped and Path(lock_path).resolve() == lock:
            stopped.append(lock_path)
            raise OSError(number, os.strerror(number), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", not_made_now)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert (len(stopped), _held(folder)) == (1, None), stopped

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert added.get_json().get("rowCount") == 2, added.get_json()


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
@pytest.mark.parametrize("write", ["its-file", "its-manifest"])
def test_an_output_that_names_no_node_whose_install_cannot_write_now_answers_503_and_keeps_nothing(
    client, user_and_token, monkeypatch, write, number,
):
    """The Install of a node's table output that names no node, which an
    install of its own copies into a folder named by its bytes
    (``installer.install_computed_file``), whose write of its file or of
    its manifest finds no room, or meets an input or output
    error, answers 503 in the words of an install that could not be made
    now, and its install keeps nothing: no folder of the output. The same
    Install made again adds the output's file."""
    import hashlib

    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        stored_artifact_file,
    )

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    art_id = _table(2)
    stored = stored_artifact_file(art_id)
    folder = dataset_dir(_user_dir_key(user), f"computed.x{hashlib.sha256(stored.read_bytes()).hexdigest()[:8]}@1")
    body = json.dumps({"datasetId": f"computed.{art_id}", "nodeTitle": "Stops", "sourceItem": {
        "id": f"computed.{art_id}", "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "format": "parquet", "title": "Stops",
    }})
    stopped = _stopped_at(monkeypatch, folder, write, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert (len(stopped), _held(folder)) == (1, None), stopped

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (folder / "data" / stored.name).read_bytes() == stored.read_bytes()


def test_a_list_output_that_names_no_node_is_added_with_its_rows_counted(client, user_and_token):
    """The Install of a node's list output of two rows that names no node,
    which an install of its own copies as the store keeps it, compressed,
    into a folder named by its bytes (``installer.install_computed_file``),
    adds it with its two rows counted, in its answer and in the manifest the
    listing reads: the read that counts a JSON dataset reads a list output's
    compressed JSON (``sandbox/reads/counts._json_rows``)."""
    import hashlib

    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        stored_artifact_file,
    )

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    art_id = store_sandbox_artifact(ROWS)
    stored = stored_artifact_file(art_id)
    assert stored.name.endswith(".json.zlib"), stored.name
    folder = dataset_dir(_user_dir_key(user), f"computed.x{hashlib.sha256(stored.read_bytes()).hexdigest()[:8]}@1")
    body = json.dumps({"datasetId": f"computed.{art_id}", "nodeTitle": "Stops", "sourceItem": {
        "id": f"computed.{art_id}", "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "format": "json", "title": "Stops",
    }})

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert (added.get_json().get("rowCount"), manifest.get("format"), manifest.get("rowCount")) == (2, "json", 2), (
        added.get_json(), manifest,
    )


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
def test_an_install_whose_dataflows_list_cannot_be_written_now_answers_503_and_keeps_the_output(
    client, user_and_token, monkeypatch, number,
):
    """The Install of a node's output, a list of two rows, whose install is
    made, and whose write of the dataflow's list of its datasets then finds
    no room, or meets an input or output error, in the dataflow's log,
    answers 503 in the words of an install that could not be made now, and
    says the output is in the store but not yet listed in the dataflow: the
    store keeps it whole, its rows counted, and the dataflow does not list
    it. The same Install made again lists it."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    stopped = the_dataflows_log_stopped(monkeypatch, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (503, {"error": (
        f"Stops could not be added now: {os.strerror(number)}. It is in your store but not yet listed in this dataflow."
    )}), refused.get_data(as_text=True)
    assert len(stopped) == 1, stopped
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, False), manifest

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


@pytest.mark.parametrize(("words", "status"), SQLITE_REFUSALS, ids=["full", "disk-io", "read-only"])
def test_an_install_whose_dataflows_row_sqlite_refuses_answers_503_where_it_cannot_be_written_now_else_500(
    client, user_and_token, monkeypatch, words, status,
):
    """The Install of a node's output, a list of two rows, whose install is
    made and whose dataflow lists it, and whose write of the dataflow's row,
    its updated date, which follows, SQLite then refuses for no room or an
    input or output error, answers 503 in words that say the output is
    listed in this dataflow, that the dataflow's updated date could not be
    written now, and SQLite's reason. A refusal of any other kind, as of a
    database opened read-only, answers 500 with SQLite's error, as before.
    Either way the dataflow lists the output, and the store holds it whole,
    its rows counted; the same Install made again answers 200."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects import repositories as projects_repositories
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    writes = projects_repositories.upsert_project
    refused_rows: list = []

    def row_refused(*_args, **kwargs):
        """The write of the dataflow's row, which SQLite refuses with
        *words*, raised as SQLAlchemy raises SQLite's error at a write."""
        error = OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?",
                                 (2, kwargs.get("project_id")), sqlite3.OperationalError(words))
        refused_rows.append((kwargs.get("project_id"), str(error)))
        raise error

    monkeypatch.setattr(projects_repositories, "upsert_project", row_refused)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert [at for at, _said in refused_rows] == [project_id], "the Install never came to write the dataflow's row"
    listed_words = f"Stops is listed in this dataflow, but the dataflow's updated date could not be written now: {words}."
    assert (refused.status_code, refused.get_json()) == (
        status, {"error": listed_words if status == 503 else refused_rows[0][1]},
    ), refused.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, True), manifest
    monkeypatch.setattr(projects_repositories, "upsert_project", writes)

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


#: How SQLite refuses a read, word for word as SQLite says it, and what an
#: Install that meets it at the dataflow's row answers: a database with no
#: room left and a disk that fails a read, for which the Install could not
#: be made now, and a database file that cannot be opened.
SQLITE_READ_REFUSALS = [
    ("database or disk is full", 503),
    ("disk I/O error", 503),
    ("unable to open database file", 500),
]


@pytest.mark.parametrize(("words", "status"), SQLITE_READ_REFUSALS, ids=["full", "disk-io", "cannot-open"])
def test_an_install_whose_read_of_its_dataflows_row_sqlite_refuses_answers_503_where_it_cannot_be_done_now_else_500(
    client, user_and_token, monkeypatch, words, status,
):
    """The Install of a node's output, a list of two rows, whose install is
    made, and whose read of the dataflow's row, as the write of the
    dataflow's list begins, SQLite refuses for no room or an input or output
    error, answers 503 in the words of an install that could not be made
    now, with SQLite's reason, naming no statement, and says the output is
    in the store but not yet listed in the dataflow, as a write of the list
    that the disk stops does. A refusal of any other kind, as of a database
    file that cannot be opened, answers 500 with SQLite's error, as before.
    Either way the store holds the output whole, its rows counted, and the
    dataflow does not list it; the same Install made again lists it."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects import repositories as projects_repositories
    from utk_curio.backend.app.projects import services as projects_services
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    reads, writes_the_list = projects_repositories.get_for_user, projects_services.mutate_dataflow_datasets
    listing: list = []
    refused_reads: list = []

    def list_written(*args, **kwargs):
        """The write of the dataflow's list, as it is made."""
        listing.append(True)
        try:
            return writes_the_list(*args, **kwargs)
        finally:
            listing.pop()

    def row_read(at: str, user_id: int):
        """The read of the dataflow's row, which SQLite refuses with *words*
        while the dataflow's list is written, raised as SQLAlchemy raises
        SQLite's error at a read; any other read is made."""
        if not listing:
            return reads(at, user_id)
        error = OperationalError("SELECT project.id, project.user_id FROM project WHERE project.id = ?",
                                 (at,), sqlite3.OperationalError(words))
        refused_reads.append((at, str(error)))
        raise error

    monkeypatch.setattr(projects_services, "mutate_dataflow_datasets", list_written)
    monkeypatch.setattr(projects_repositories, "get_for_user", row_read)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert [at for at, _said in refused_reads] == [project_id], "the Install never came to read the dataflow's row"
    unlisted_words = f"Stops could not be added now: {words}. It is in your store but not yet listed in this dataflow."
    assert (refused.status_code, refused.get_json()) == (
        status, {"error": unlisted_words if status == 503 else refused_reads[0][1]},
    ), refused.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, False), manifest
    monkeypatch.setattr(projects_repositories, "get_for_user", reads)

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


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


# -- An output that names no node, and a compressed JSON output's record --------

#: A media URL whose rows name the run's folder :data:`RUN`.
RUNS_URL = f"/api/datasets/ds-1/media/0123456789abcdef@1000?variant=original&kept={RUN}"


@pytest.mark.parametrize("rows", ["a-column-of-urls", "json-its-sidecar-names"])
def test_an_output_that_names_no_node_is_installed_with_its_record(app, rows):
    """An output that names no node goes in by the older path, under its
    content's hash, as an add of such an output from the Data Catalog
    installs it: the runs' folder its rows name is recorded beside its data
    file, as a node's install records it, for rows of a column of media URLs
    and for rows of JSON text its decode sidecar names, which goes in with
    it. The folder holds the output's files alone."""
    from utk_curio.backend.app.datasets.install import media_records

    if rows == "a-column-of-urls":
        file_bytes, sidecar = _rows_naming(RUN), None
    else:
        file_bytes = _parquet(pd.DataFrame({"frames": [json.dumps([{"url": RUNS_URL}])]}))
        sidecar = json.dumps({"encoded_object_columns": ["frames"]})

    result = installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", **({"decode_sidecar": sidecar} if sidecar else {}),
    )

    data = result.dest / result.manifest.data_file
    assert json.loads(media_records.record_path(data).read_text(encoding="utf-8")) == {"folders": [RUN]}
    assert installer_module.decode_sidecar_beside(data) == sidecar
    assert {file.resolve() for file in _files_in(result.dest)} == _files_of_the_output(result.dest)


def test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_goes_in_with_it(app):
    """The same rows of an output that names no node, added again with
    another decode sidecar, one that names their column of JSON: the output
    goes in again with that sidecar, and its record names the runs' folder
    that JSON names, as the first add, whose sidecar named no column of
    JSON, recorded none."""
    from utk_curio.backend.app.datasets.install import media_records

    file_bytes = _parquet(pd.DataFrame({"frames": [json.dumps([{"url": RUNS_URL}])]}))
    first = installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=OLD_SIDECAR,
    )
    data = first.dest / first.manifest.data_file
    assert not media_records.record_path(data).exists(), "text that is not a URL names no runs' folder"
    sidecar = json.dumps({"encoded_object_columns": ["frames"]})

    again = installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=sidecar,
    )

    assert again.dest / again.manifest.data_file == data
    assert installer_module.decode_sidecar_beside(data) == sidecar
    assert json.loads(media_records.record_path(data).read_text(encoding="utf-8")) == {"folders": [RUN]}
    assert {file.resolve() for file in _files_in(again.dest)} == _files_of_the_output(again.dest)


def test_an_output_that_names_no_node_whose_rows_cannot_be_read_now_is_refused_and_keeps_nothing(app, monkeypatch):
    """An output that names no node goes in by the older path, and reading
    which runs' folders its rows name meets an error that says nothing of
    them, out of open files: the install is refused, 503, as a node's is,
    and keeps nothing of it."""
    import hashlib

    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util import saved_rows

    file_bytes = _rows_naming(RUN)
    dest = dataset_dir(USER, f"computed.x{hashlib.sha256(file_bytes).hexdigest()[:8]}@1")
    monkeypatch.setattr(saved_rows, "refs_in_parquet", _out_of_open_files)

    with pytest.raises(ReadRefused) as refused:
        installer_module.install_computed_file(USER, file_bytes, "rows.parquet", "parquet")

    assert refused.value.status == 503, refused.value
    assert not dest.exists(), sorted(_entries_in(dest))


def test_the_record_of_a_compressed_json_output_names_the_runs_folders_its_rows_name(app, tmp_path):
    """A dict or list output kept compressed, as the store keeps it
    (``<id>.json.zlib``), whose rows name a run's folder: its record names
    that folder, read through the one read of such a file, made by the read
    ``media.refs``."""
    import zlib

    from utk_curio.backend.app.datasets.install import media_records

    data = tmp_path / "1765400000000_0123abcd.json.zlib"
    data.write_bytes(zlib.compress(json.dumps([{"frame": RUNS_URL}]).encode()))

    assert media_records.write_record(data, account=None) == {RUN}
    assert json.loads(media_records.record_path(data).read_text(encoding="utf-8")) == {"folders": [RUN]}


#: A media URL whose rows name the run's folder :data:`OTHER_RUN`.
OTHER_RUNS_URL = RUNS_URL.replace(RUN, OTHER_RUN)


def _reads_answered_here(monkeypatch) -> None:
    """The backend's isolation on, each read it asks the sandbox for answered
    by the sandbox's own route in this process, on the thread that asked
    (``sandbox_reads.answered_here``), as a read's own process answers it."""
    from utk_curio.backend.tests._support import sandbox_reads

    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    sandbox_reads.answered_here(monkeypatch)


def _the_read_meets(monkeypatch, name: str, number: int) -> list:
    """Have each call of ``saved_rows.<name>`` that a read makes, on a thread
    answering a read (``sandbox_reads.answering_a_read``), meet the error
    *number*, raised with its number, as a disk that fails a read of the rows
    meets it; the backend's own calls go on as they were. The name of each
    file the read met it on, in a list that grows as it meets one."""
    from utk_curio.backend.tests._support import sandbox_reads
    from utk_curio.sandbox.util import saved_rows

    real, met = getattr(saved_rows, name), []

    def read(path, *args, **kwargs):
        if sandbox_reads.answering_a_read():
            met.append(Path(path).name)
            raise OSError(number, os.strerror(number), str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(saved_rows, name, read)
    return met


def _a_list_output_that_names_no_node(_monkeypatch):
    """A node's list output whose rows name :data:`RUN`, kept compressed as
    the store keeps it (``<id>.json.zlib``), added as an output that names
    no node (``installer.install_computed_file``): the folder its add makes,
    named after its bytes, and the add."""
    import hashlib

    from utk_curio.backend.tests.test_datasets.computed_test_helpers import stored_artifact_file

    stored = stored_artifact_file(store_sandbox_artifact([{"frame": RUNS_URL}]))
    assert stored.name.endswith(".json.zlib"), stored.name
    file_bytes = stored.read_bytes()
    dest = dataset_dir(USER, f"computed.x{hashlib.sha256(file_bytes).hexdigest()[:8]}@1")
    return dest, lambda: installer_module.install_computed_file(USER, file_bytes, stored.name, "json")


def _a_dict_output_saved_as_json(_monkeypatch):
    """A node's dict output whose value names :data:`RUN`, which a save
    installs as ``.json`` (``bundle.install_node_output``), over the node's
    older dict output, whose value names :data:`OTHER_RUN`, saved first:
    the node's dataset's folder, and the save."""
    _install(store_sandbox_artifact({"frame": OTHER_RUNS_URL}), "dict")
    art_id = store_sandbox_artifact({"frame": RUNS_URL})
    return _dest(), lambda: _install(art_id, "dict")


def _a_table_past_the_caps(monkeypatch):
    """A node's table output whose rows name :data:`RUN`, of the data file's
    name (:data:`SAME_NAME`) of the node's older output, whose rows name
    :data:`OTHER_RUN`, saved first and read in place; then the caps the
    backend reads a Parquet file in place within are passed
    (``saved_rows.MAX_TEXT_GROUP_BYTES`` lowered to 0, as
    ``test_saved_rows_reads.py`` lowers it), so the read ``media.refs``
    reads the new rows: the node's dataset's folder, and the save."""
    from utk_curio.sandbox.util import saved_rows

    _install_named(_rows_naming(OTHER_RUN), None)
    monkeypatch.setattr(saved_rows, "MAX_TEXT_GROUP_BYTES", 0)
    file_bytes = _rows_naming(RUN)
    return _dest(), lambda: _install_named(file_bytes, None)


#: Each output whose rows the read ``media.refs`` reads, by its case: what
#: makes it and installs it, and the function of ``saved_rows`` the read
#: reads its rows with.
READ_BY_THE_READ = {
    "a-list-output-that-names-no-node": (_a_list_output_that_names_no_node, "refs_in_json"),
    "a-dict-output-saved-as-json": (_a_dict_output_saved_as_json, "refs_in_json"),
    "a-table-past-the-caps": (_a_table_past_the_caps, "refs_in_parquet"),
}


@pytest.mark.parametrize("output", list(READ_BY_THE_READ))
def test_an_install_whose_read_of_its_rows_meets_an_input_or_output_error_refuses_503_and_keeps_nothing(
    app, monkeypatch, output,
):
    """With isolation on, the install of an output whose rows the read
    ``media.refs`` reads: a list output that names no node, kept
    compressed; a node's dict output, saved as ``.json``, whose bytes the
    backend's own scan finds can name a media URL; and a node's table past
    the caps the backend reads a Parquet file in place within. The read
    meets an input or output error, raised with its number, as it reads
    the rows, which says nothing of them: the install is refused, 503, in
    words that say the rows could not be read now, and why, as one whose
    rows the backend reads itself is, and it keeps nothing. No folder of the
    list output is left, and the node's dataset holds its older output's
    entries as they were, its record of the runs' folder its rows name
    among them."""
    from utk_curio.sandbox.reads import ReadRefused

    make, read_with = READ_BY_THE_READ[output]
    dest, install = make(monkeypatch)
    before = _held(dest)
    records = [json.loads(data) for name, data in (before or {}).items() if name.endswith(".media.json")]
    assert records == ([] if output == "a-list-output-that-names-no-node" else [{"folders": [OTHER_RUN]}]), before
    _reads_answered_here(monkeypatch)
    met = _the_read_meets(monkeypatch, read_with, errno.EIO)

    with pytest.raises(ReadRefused) as refused:
        install()

    assert len(met) == 1, met
    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        503, "runner-unavailable", f"The rows of {met[0]} could not be read now: {os.strerror(errno.EIO)}.",
    )
    assert _held(dest) == before, "a refused install left what it wrote, or took what the folder held"


@pytest.mark.parametrize("fails", ["as-its-rows-are-read", "as-its-record-moves-into-place"])
def test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_that_fails_keeps_the_old_one_whole(
    app, monkeypatch, fails,
):
    """The same rows of an output that names no node, added again with
    another decode sidecar, and the add fails: as its rows are read, an
    error that says nothing of them, out of open files, which refuses it,
    503; or as its record moves into place, an input or output error, once
    its data file, its sidecar and its manifest are in place. The dataset is
    as it was, its data file, sidecar, record and manifest byte for byte,
    with nothing else."""
    import errno
    import os

    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util import saved_rows

    file_bytes = _rows_naming(RUN)
    first = installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=OLD_SIDECAR,
    )
    dest = first.dest
    data = dest / first.manifest.data_file
    record = media_records.record_path(data)
    before = _entries_in(dest)
    assert {dest / "manifest.json", data, installer_module._decode_sidecar_path(data), record} <= set(before), sorted(
        before
    )
    moved = []
    if fails == "as-its-rows-are-read":
        monkeypatch.setattr(saved_rows, "refs_in_parquet", _out_of_open_files)
        raised = ReadRefused
    else:
        replacing = os.replace

        def replace(source, target, *args, **kwargs):
            if not moved and Path(target) == record and Path(source).name.startswith("."):
                moved.append(Path(source).name)
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            return replacing(source, target, *args, **kwargs)

        monkeypatch.setattr(os, "replace", replace)
        raised = OSError

    with pytest.raises(raised) as failed:
        installer_module.install_computed_file(
            USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=NEW_SIDECAR,
        )

    if raised is ReadRefused:
        assert failed.value.status == 503, failed.value
    else:
        assert moved, "the add's record never moved into place"
    after = _entries_in(dest)
    assert after == before, (
        f"the add that failed left the old dataset gone or changed: it holds {sorted(after)}, changed "
        f"{sorted(path for path in before if after.get(path) != before[path])}"
    )


def test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_is_there_at_every_step(
    app, monkeypatch,
):
    """The same rows of an output that names no node, added again with
    another decode sidecar, go in over the dataset in place, under its
    folder's install lock. At every step the add takes, as it reads the
    folder, writes its files and its record, replaces its manifest and moves
    each file into place, a reader finds the dataset's manifest and the data
    file it names, and the add holds the lock. Then the dataset holds the
    new sidecar, the record read with it and the output's files alone."""
    import os

    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.install import media_records

    file_bytes = _rows_naming(RUN)
    first = installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=OLD_SIDECAR,
    )
    dest = first.dest
    data = dest / first.manifest.data_file
    dataset = _whole_output(dest)
    assert dataset == {first.manifest.data_file: file_bytes}, dataset
    lock = dest.parent / f".{dest.name}.install.lock"
    steps = []

    def noting(module, name: str, taken=lambda *_args: True) -> None:
        """Have *module*.*name* note, each time the add calls it for a step
        *taken* says is the add's, what a reader finds and whether the add
        holds the lock, then do what it does."""
        real = getattr(module, name)

        def noted(*args, **kwargs):
            if taken(*args):
                steps.append((name, _whole_output(dest), file_locks.is_held(lock)))
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, noted)

    noting(installer_module, "load_dataset_manifest")
    noting(media_records, "write_record")
    noting(os, "replace", lambda _source, target, *_rest: Path(target).parent in (dest, data.parent))

    installer_module.install_computed_file(
        USER, file_bytes, "rows.parquet", "parquet", decode_sidecar=NEW_SIDECAR,
    )

    names = [name for name, _found, _held in steps]
    assert "write_record" in names and names.count("replace") >= 3, names
    assert [name for name, found, _held in steps if found != dataset] == [], (
        f"a reader found no dataset at these steps of the add, of {names}"
    )
    assert [name for name, _found, held in steps if not held] == [], (
        f"the add did not hold the folder's install lock at these steps, of {names}"
    )
    assert installer_module.decode_sidecar_beside(data) == NEW_SIDECAR
    assert json.loads(media_records.record_path(data).read_text(encoding="utf-8")) == {"folders": [RUN]}
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)

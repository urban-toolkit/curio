"""What pip installs as an account that is not the server's is placed without following a link.

Where pip runs as an account that is not the server's
(``pip_runner._pip_account``), as a hosted deployment runs it, each
account's as a system account of its own, and here, for no account, as the
one a pip build no account asked for runs as (``accounts.NO_ACCOUNT``), it
installs into a folder that account owns, and what it put there is then
placed in the libraries folder as the server's own
(``pip_runner._install_into``). Each test writes a tree in place of pip's run
(``pip_runner._install_to_target``), some with links in it to a folder of the
test's own (``folder_links.elsewhere``): the libraries folder ends up holding
what pip installed and no link, and the folder the links lead to stays as it
was. pip's folder is made in ``exec-scratch``, beside the shared data folder,
on the libraries folder's filesystem, and removed once what it held is placed.
"""

from __future__ import annotations

import dataclasses
import functools
import os
import stat
import tempfile
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.infrastructure import pip_runner
from utk_curio.backend.tests._support import folder_links
from utk_curio.backend.tests._support.folder_links import ELSEWHERE_BYTES, elsewhere, holds, snapshot

#: The package the stand-in for pip installs, and its module's source.
LIBRARY = "placed_library"
SOURCE = "VALUE = 'placed'\n"


@dataclasses.dataclass
class Scene:
    """Where a test places what pip installed."""

    libraries: Path
    canaries: Path
    aside: Path
    temporary: Path
    monkeypatch: pytest.MonkeyPatch
    #: The replacements a case waits for, until each is made.
    pending: list = dataclasses.field(default_factory=list)


@pytest.fixture
def placing(monkeypatch, tmp_path):
    """pip confined as a hosted deployment runs it (``folder_links.confined``),
    each account's as a system account of its own, here for no account as
    the one a pip build no account asked for runs as
    (``accounts.NO_ACCOUNT``), an account's libraries folder beside the
    shared data folder, the folder the tests' links lead to, its files
    writable by group and others, and the system's temporary folder, the
    test's own."""
    shared = Path(os.environ["CURIO_SHARED_DATA"])
    shared.mkdir(parents=True, exist_ok=True)
    temporary = tmp_path / "temporary"
    aside = tmp_path / "aside"
    temporary.mkdir()
    aside.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    with folder_links.confined(monkeypatch):
        libraries = shared.parent / "exec-overlays" / "users" / "7"
        libraries.mkdir(parents=True)
        canaries = elsewhere(tmp_path)
        for name in ("file", "inner/file"):
            os.chmod(canaries / name, 0o666)
        yield Scene(libraries, canaries, aside, temporary, monkeypatch)


class _Pip:
    """In place of pip's run into a folder (``pip_runner._install_to_target``):
    *writes* is called with the folder, and each folder is recorded."""

    def __init__(self, monkeypatch, writes):
        self.writes = writes
        self.folders = []
        monkeypatch.setattr(pip_runner, "_install_to_target", self.install)

    def install(self, deps, target_dir, on_line=None, *, no_deps=False):
        self.folders.append(target_dir)
        self.writes(Path(target_dir))
        return pip_runner.InstallReport(installed=sorted(deps), skipped=[])


def _a_library(folder: Path) -> Path:
    """What pip installs into *folder*: a package with a folder in it."""
    package = folder / LIBRARY
    (package / "inner").mkdir(parents=True)
    (package / "__init__.py").write_text(SOURCE, encoding="utf-8")
    (package / "inner" / "file").write_bytes(b"pip's own\n")
    return package


def _links_in_pips_folder(scene: Scene, folder: Path) -> None:
    package = _a_library(folder)
    (package / "data.txt").symlink_to(scene.canaries / "file")
    (package / "linked").symlink_to(scene.canaries / "inner", target_is_directory=True)
    (folder / "linked").symlink_to(scene.canaries, target_is_directory=True)


def _pips_folder_replaced_by_a_link(scene: Scene, folder: Path) -> None:
    _a_library(folder)
    folder.rename(scene.aside / "pips-folder")
    folder.symlink_to(scene.canaries, target_is_directory=True)


def _inode(target, kwargs):
    """``(device, inode)`` of what an owner change of *target* reaches, a
    link's own, or None when nothing is there."""
    try:
        if isinstance(target, int):
            status = os.fstat(target)
        else:
            status = os.stat(target, dir_fd=kwargs.get("dir_fd"), follow_symlinks=False)
    except OSError:
        return None  # nothing there: not the library's folder
    return status.st_dev, status.st_ino


def _replace_inner(scene: Scene, package: Path, library, real, target, *args, **kwargs):
    """An owner change (*real*), made just after ``inner`` of the library is
    replaced by a link to the canaries' ``inner``, when it is the first that
    reaches the library's folder (*library*), wherever that folder is then."""
    if scene.pending and _inode(target, kwargs) == library:
        scene.pending.clear()
        placed = scene.libraries / LIBRARY
        inner = (placed if os.path.lexists(placed) else package) / "inner"
        inner.rename(scene.aside / "inner")
        inner.symlink_to(scene.canaries / "inner", target_is_directory=True)
    return real(target, *args, **kwargs)


def _a_folder_replaced_as_it_is_placed(scene: Scene, folder: Path) -> None:
    package = _a_library(folder)
    status = os.lstat(package)
    scene.pending.append("inner")
    for name in ("chown", "lchown", "fchown"):
        scene.monkeypatch.setattr(
            os, name,
            functools.partial(_replace_inner, scene, package, (status.st_dev, status.st_ino), getattr(os, name)),
        )


def _links_in(folder: Path) -> list:
    """The links in *folder*, every level down, by their paths below it."""
    return sorted(name for name, entry in snapshot(folder).items() if entry[0] == stat.S_IFLNK)


@pytest.mark.parametrize("pips_run", [
    pytest.param(_links_in_pips_folder, id="links"),
    pytest.param(_pips_folder_replaced_by_a_link, id="folder-replaced"),
    pytest.param(_a_folder_replaced_as_it_is_placed, id="inner-folder-replaced"),
])
def test_libraries_are_placed_without_following_links(placing, monkeypatch, pips_run):
    """What pip installed lands in the libraries folder as the server's own,
    with no link in it, and the folder the links lead to stays as it was:
    with links in pip's folder, with pip's folder replaced by a link once pip
    is done, and with a folder in it replaced by one just as what pip
    installed is made the server's own."""
    before = snapshot(placing.canaries)
    _Pip(monkeypatch, functools.partial(pips_run, placing))

    pip_runner._install_into({LIBRARY: ""}, str(placing.libraries), None)

    assert placing.pending == [], "the replacement the case makes was never made"
    assert snapshot(placing.canaries) == before, "the folder the links lead to was changed"
    assert _links_in(placing.libraries) == [], "the libraries folder holds links"
    assert not holds(placing.libraries, ELSEWHERE_BYTES), "the libraries folder holds a file the links lead to"
    placed = placing.libraries / LIBRARY / "__init__.py"
    assert placed.read_text(encoding="utf-8") == SOURCE
    status = placed.lstat()
    assert status.st_uid == os.geteuid() and not stat.S_IMODE(status.st_mode) & 0o022, oct(status.st_mode)


def test_pips_folder_is_made_beside_the_libraries_folder(placing, monkeypatch):
    """pip installs into a folder made in ``exec-scratch``, beside the shared
    data folder, where the accounts' work folders are: on the libraries
    folder's filesystem, not in the system's temporary folder, and removed
    once what it held is placed."""
    pip = _Pip(monkeypatch, _a_library)

    pip_runner._install_into({LIBRARY: ""}, str(placing.libraries), None)

    (made,) = pip.folders
    scratch = Path(os.environ["CURIO_SHARED_DATA"]).parent / "exec-scratch"
    assert Path(made).parent == scratch.resolve(), f"pip's folder was made in {Path(made).parent}"
    assert os.stat(scratch).st_dev == os.stat(placing.libraries).st_dev
    assert not os.path.lexists(made), "pip's folder was left"
    assert os.listdir(placing.temporary) == []
    assert (placing.libraries / LIBRARY / "__init__.py").read_text(encoding="utf-8") == SOURCE

"""A dataset in the Data Catalog whose manifest the server cannot read drops
out of the listing alone.

The registry skips a dataset whose manifest the parser refuses with a
``ManifestError`` (``repositories/registry.py``). A ``manifest.json`` the
server has no permission to read made the parser's read raise
``PermissionError``, an ``OSError``, which the registry let through. So did
a dataset folder the server cannot look into: Python 3.12's ``is_file()``
raises there, in the scan of the catalog's folders
(``infrastructure/storage.py``'s ``list_catalog_datasets``). Either way
``GET /api/datasets/catalog`` answered 500, for every account.

The parser leaves an ``OSError`` as it is, for its other callers. Here a
catalog of such a dataset beside a copy of a shipped one lists the good
dataset, through the registry and through the route.

CI may run as root, which a chmod does not stop. So the one refusal is a
patch: the open of that one manifest (a file the server cannot read), as
``builtins.open`` and ``io.open`` make it, the parser's open among them, or
its ``Path.stat`` (a folder it cannot look into) raises ``PermissionError``,
and every other path reads as before.
"""

from __future__ import annotations

import builtins
import errno
import io
import json
import os
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest_from_dir
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

REPO = Path(__file__).resolve().parents[4]
#: A small shipped dataset: a manifest and a CSV of 16 rows.
SHIPPED = REPO / "datasets" / "data.curio.example-trips-by-mode@1"
GOOD_ID = "data.curio.example-trips-by-mode"
UNREADABLE_ID = "data.test.unreadable"

#: How the server is refused the unreadable dataset's manifest: its open (a
#: file it has no permission to read), or its ``stat`` (a folder it has no
#: permission to look into).
REFUSALS = ["open", "stat"]


def _catalog(root: Path) -> Path:
    """A catalog of a copy of the shipped dataset and the unreadable one,
    whose manifest is a copy of the shipped one under another id: a good
    manifest, could the server read it."""
    root.mkdir()
    shutil.copytree(SHIPPED, root / SHIPPED.name)
    folder = root / f"{UNREADABLE_ID}@1"
    folder.mkdir()
    shipped = json.loads((SHIPPED / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(
        json.dumps({**shipped, "id": UNREADABLE_ID}, indent=2), encoding="utf-8",
    )
    return root


def _manifest(root: Path) -> Path:
    return root / f"{UNREADABLE_ID}@1" / "manifest.json"


def _refuse(monkeypatch, refusal: str, path: Path) -> None:
    """*path* alone raises ``PermissionError``, as the system does for a file
    or folder the server has no permission for: at its open, with *refusal*
    ``open`` (``builtins.open``, which the parser's read of a manifest calls,
    and ``io.open``, which ``Path.open``, ``read_text`` and ``read_bytes``
    call), or at ``Path.stat``, with ``stat``.

    The path is matched by ``os.path.realpath``, never ``Path.resolve``,
    which calls ``stat`` itself."""
    refused = os.path.realpath(path)

    def is_refused(name) -> bool:
        return isinstance(name, (str, os.PathLike)) and os.path.realpath(name) == refused

    def denied(name) -> PermissionError:
        return PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(name))

    if refusal == "open":
        opened = builtins.open

        def refuse_open(file, *args, **kwargs):
            if is_refused(file):
                raise denied(file)
            return opened(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", refuse_open)
        monkeypatch.setattr(io, "open", refuse_open)
        return
    original = getattr(Path, refusal)

    def refuse(self, *args, **kwargs):
        if is_refused(self):
            raise denied(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, refusal, refuse)


def test_the_parser_leaves_an_unreadable_manifest_an_oserror(tmp_path, monkeypatch):
    """The parser's other callers still get the ``OSError``: the registry
    alone skips the dataset. It also shows the patch reaches the read."""
    root = _catalog(tmp_path / "catalog")
    _refuse(monkeypatch, "open", _manifest(root))

    with pytest.raises(PermissionError):
        load_dataset_manifest_from_dir(_manifest(root).parent)


@pytest.mark.parametrize("refused", REFUSALS)
def test_the_registry_lists_the_good_dataset_beside_an_unreadable_one(tmp_path, monkeypatch, refused):
    from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository

    root = _catalog(tmp_path / "catalog")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    _refuse(monkeypatch, refused, _manifest(root))

    assert [item["id"] for item in DatasetRegistryRepository().list_items()] == [GOOD_ID]
    # A registry's own scan for a lookup, with no listing before it.
    registry = DatasetRegistryRepository()
    assert registry.get_catalog_dir(GOOD_ID) == Path(os.path.realpath(root / SHIPPED.name))
    assert registry.get_catalog_dir(UNREADABLE_ID) is None


@pytest.mark.parametrize("refused", REFUSALS)
def test_the_catalog_route_lists_the_good_dataset_beside_an_unreadable_one(
    client, user_and_token, tmp_path, monkeypatch, refused,
):
    root = _catalog(tmp_path / "catalog")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    _, token = user_and_token
    _refuse(monkeypatch, refused, _manifest(root))

    response = client.get("/api/datasets/catalog?includeHub=true", headers=auth_headers(token))

    assert response.status_code == 200, response.get_data(as_text=True)
    hub = [item["id"] for item in response.get_json()["items"] if item.get("origin") == "hub"]
    assert hub == [GOOD_ID]

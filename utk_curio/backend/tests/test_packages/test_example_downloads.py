"""A start with ``--with-examples`` downloads what the examples read and this machine lacks
(``packages/application/example_downloads.py``).

- The weights of the models whose packages the shipped dataflows declare, and
  of no other: the smallest first, each into the folder a node's first use
  reads it from, and what is here is asked for by nobody.
- One that fails is told with its reason, and the next still comes; the next
  start goes on from what came.
- A model the disk has no room for is left to its first use, saying so.
- On a pip install, the catalog files its package leaves out, a model's
  weight among them, which must be the one its ``integrity.json`` names.

When a start asks for them is
``test_scripts/test_launcher_example_downloads.py``'s. No test opens a socket:
``FakeFileHost`` and ``FakeGitHub`` stand in for the hosts. The code under
test is imported inside each test.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.fetched_weights import DOWNLOADS, FakeFileHost, url_fetch
from utk_curio.backend.tests._support.left_out_files import COMMIT, REPO, FakeGitHub, catalog_copy, url_of, write_record

ENTRY = "models/checkpoint"
SOURCE = "sources/find.py"
SMALL, BIG, OTHER, NODES = "model.test.small", "model.test.big", "model.test.other", "test.nodes"
#: What each model's ``fetch`` names: its one file.
WEIGHTS = {
    SMALL: {"small.pth": bytes(range(256)) * 4},
    BIG: {"big.pth": bytes(range(255, -1, -1)) * 64},
    OTHER: {"other.pth": b"no example runs it"},
}
FILES = {name: data for files in WEIGHTS.values() for name, data in files.items()}

DATASET = "datasets/data.scout.flood-nbs-classes@1"
RASTER = f"{DATASET}/data/flood-nbs-classes.tif"
UMBRA = "model.scout.deep-umbra"
WEIGHT = f"packages/{UMBRA}@1/models/deep_umbra.onnx"


def _write_package(catalog: Path, package_id: str) -> None:
    """The package *package_id* in *catalog*: a model's, without its weights,
    when WEIGHTS has some for it, else a node package."""
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    manifest = {
        "id": package_id, "version": "1.0.0", "name": f"Test's {package_id.rsplit('.', 1)[1]}", "publisher": "Test",
        "license": "MIT", "compatibility": {"major": 1},
        "templates": [{
            "id": "find", "label": "Find", "category": "computation", "engine": "python", "editor": "code",
            "source": SOURCE, "inputPorts": [], "outputPorts": [{"types": ["DATAFRAME"]}],
        }],
    }
    files = WEIGHTS.get(package_id)
    if files is not None:
        manifest |= {"kind": "model", "model": {
            "type": "sidewalk-segmentation", "runtime": "torch", "entry": ENTRY, "labels": [],
            "license": "The authors' terms", "publisher": "The authors",
            "sizeBytes": sum(len(data) for data in files.values()), "fetch": url_fetch(files),
        }}
    folder = catalog / f"{package_id}@1"
    (folder / "sources").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / SOURCE).write_text("return input_0\n", encoding="utf-8")
    refresh_package_integrity(folder)


@pytest.fixture()
def models(tmp_curio, monkeypatch):
    """A catalog of three models without their weights and one node package,
    of which the examples declare all but OTHER, with a
    ``--model-weights-dir``. Answers the folder a node reads a model's
    weights in."""
    from utk_curio.backend.app.packages.application import example_downloads, model_packages

    catalog = tmp_curio / "catalog"
    for package_id in (*WEIGHTS, NODES):
        _write_package(catalog, package_id)
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(catalog))
    monkeypatch.setenv("CURIO_MODEL_WEIGHTS_DIR", str(tmp_curio / "model-weights"))
    # One of them is in no catalog.
    monkeypatch.setattr(
        example_downloads, "example_dep_package_ids", lambda: (BIG, NODES, "model.test.gone", SMALL),
    )

    def entry(package_id: str) -> Path:
        folder = catalog / f"{package_id}@1"
        return model_packages.fetched_weights_root(model_packages._model_manifest(folder), folder) / ENTRY

    return entry


def _start() -> tuple[list[str], list[str]]:
    """What a start says of the downloads, and what it warns of."""
    from utk_curio.backend.app.packages.service import download_for_examples

    said, warned = [], []
    download_for_examples(say=said.append, warn=warned.append)
    return said, warned


def _asked(host: FakeFileHost) -> list[str]:
    """The files *host* was asked for, in their order."""
    return [url.rsplit("/", 1)[1] for url in host.urls if url.startswith(DOWNLOADS)]


def test_a_start_downloads_the_examples_models_the_smallest_first_and_once(models, monkeypatch):
    host = FakeFileHost(FILES).serve(monkeypatch)

    said, warned = _start()

    assert warned == []
    assert _asked(host) == ["small.pth", "big.pth"]
    folders = {package_id: models(package_id) for package_id in (SMALL, BIG)}
    assert said == [
        f"Downloading the weights of Test's small into {folders[SMALL].parents[1]}: 1.02 kB to come",
        "Downloaded the weights of Test's small",
        f"Downloading the weights of Test's big into {folders[BIG].parents[1]}: 16.38 kB to come",
        "Downloaded the weights of Test's big",
    ]
    for package_id, folder in folders.items():
        assert {name: (folder / name).read_bytes() for name in WEIGHTS[package_id]} == WEIGHTS[package_id]
    assert not models(OTHER).exists()

    # The next start finds them here.
    host.fail = AssertionError("weights that are here were asked for again")
    assert _start() == ([], [])


def test_a_download_that_fails_says_why_and_the_next_model_still_comes(models, monkeypatch):
    host = FakeFileHost(FILES, cut=OSError("Connection reset by peer"), cut_only=["small.pth"]).serve(monkeypatch)

    said, warned = _start()

    assert len(warned) == 1 and "small.pth" in warned[0] and "Connection reset by peer" in warned[0], warned
    assert said[-1] == "Downloaded the weights of Test's big" and "Downloaded the weights of Test's small" not in said
    assert (models(BIG) / "big.pth").read_bytes() == WEIGHTS[BIG]["big.pth"]
    assert not (models(SMALL) / "small.pth").exists()

    # What came stays, and the next start asks for the rest alone.
    host.cut, asked = None, len(host.requests)
    said, warned = _start()

    assert warned == [] and said[0].endswith(": 512 B to come") and len(said) == 2, said
    assert {request.headers.get("Range") for request in host.requests[asked:]} == {"bytes=512-"}
    assert (models(SMALL) / "small.pth").read_bytes() == WEIGHTS[SMALL]["small.pth"]


def test_a_model_the_disk_has_no_room_for_is_left_to_its_first_use(models, tmp_curio, monkeypatch):
    """A start leaves some of the disk free. What an earlier download left
    counts as here, not as still to come."""
    from utk_curio.backend.app.packages.application import example_downloads

    big = WEIGHTS[BIG]["big.pth"]
    kept, looked_at = example_downloads.KEPT_FREE, []

    def disk_usage(folder):
        looked_at.append(Path(folder))
        return SimpleNamespace(free=kept + len(big) - 1)

    monkeypatch.setattr(example_downloads, "shutil", SimpleNamespace(disk_usage=disk_usage))
    host = FakeFileHost(FILES).serve(monkeypatch)

    said, warned = _start()

    assert _asked(host) == ["small.pth"] and "Downloaded the weights of Test's small" in said
    assert len(warned) == 1 and warned[0].startswith("Not downloading the weights of Test's big: 16.38 kB"), warned
    assert "The first run that needs them downloads them." in warned[0]
    # A folder that is not there yet is on the disk of the one it will be in.
    assert looked_at and all(folder.is_dir() and folder.is_relative_to(tmp_curio) for folder in looked_at), looked_at

    models(BIG).mkdir(parents=True)
    (models(BIG) / ".big.pth.download.part").write_bytes(big[:100])
    said, warned = _start()

    assert warned == [] and said[-1] == "Downloaded the weights of Test's big", (said, warned)
    assert (models(BIG) / "big.pth").read_bytes() == big


# ---------------------------------------------------------------------------
# A pip install
# ---------------------------------------------------------------------------

@pytest.fixture()
def pip_install(tmp_curio, monkeypatch):
    """The shipped folders as pip installs them: a dataset and a model
    package the examples read, each without the file the pip package leaves
    out, with the release's record. Answers the folder that holds them."""
    from utk_curio import shipped
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.application import example_downloads

    site = tmp_curio / "site-packages"
    for folder in (DATASET, f"packages/{UMBRA}@1"):
        catalog_copy(folder, site)
    monkeypatch.setattr(shipped, "CODE_ROOT", site)
    monkeypatch.setattr(left_out_files, "RECORD_PATH", write_record(tmp_curio / "record.json", [RASTER, WEIGHT]))
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_curio / "state"))
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(site / "packages"))
    monkeypatch.delenv("CURIO_MODEL_WEIGHTS_DIR", raising=False)
    monkeypatch.setattr(example_downloads, "example_dep_package_ids", lambda: (UMBRA,))
    return site


def _fetched(repo_path: str) -> Path:
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    return left_out_files.fetched_root(COMMIT) / repo_path


def test_a_start_of_a_pip_install_downloads_the_files_its_package_leaves_out(pip_install, monkeypatch):
    github = FakeGitHub().serve(monkeypatch)

    said, warned = _start()

    assert warned == []
    assert github.urls == [url_of(RASTER), url_of(WEIGHT)]
    assert [line.partition(" into ")[0].partition(" (")[0] for line in said] == [
        "Downloading the weights of Deep Umbra", "Downloaded the weights of Deep Umbra",
    ]
    for repo_path in (RASTER, WEIGHT):
        assert _fetched(repo_path).read_bytes() == (REPO / repo_path).read_bytes()

    github.fail = AssertionError("a file that is here was asked for again")
    assert _start() == ([], [])


def test_a_models_left_out_weight_must_be_the_one_its_package_names(pip_install, monkeypatch):
    """As at a node's first use: the release's record alone does not do."""
    integrity = pip_install / "packages" / f"{UMBRA}@1" / "integrity.json"
    named = json.loads(integrity.read_text(encoding="utf-8"))
    named["sha256"]["models/deep_umbra.onnx"] = "0" * 64
    integrity.write_text(json.dumps(named), encoding="utf-8")
    FakeGitHub().serve(monkeypatch)

    said, warned = _start()

    assert len(warned) == 1 and "integrity.json" in warned[0], warned
    assert not any(line.startswith("Downloaded") for line in said), said
    assert _fetched(RASTER).is_file() and not _fetched(WEIGHT).exists()


def test_a_start_with_no_network_names_each_file_it_could_not_have(pip_install, monkeypatch):
    FakeGitHub(fail=OSError("Network is unreachable")).serve(monkeypatch)

    _said, warned = _start()

    assert len(warned) == 2, warned
    for repo_path, line in zip((RASTER, WEIGHT), warned):
        assert repo_path in line and "Network is unreachable" in line, line

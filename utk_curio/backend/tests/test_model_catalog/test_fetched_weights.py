"""Model packages whose weights their ``fetch`` names, downloaded the first time a node needs them.

A model package can ship without its weights and name them in its model
block's ``fetch``: files of a Hugging Face repository at one commit, each with
its digest (``packages/domain/model_fetch.py``). The first time a node runs a
shipped package's model, the backend downloads them
(``packages/infrastructure/fetched_weights.py``) through the code a pip
install's left-out files download with (``left_out_files``), into the
package's entry folder, or under the folder ``curio.py start
--model-weights-dir`` names, where Curio reads them in place.
``scripts/fetch_model_weights.py`` fetches them there ahead.

- The ``concept-segmentation`` type and the ``fetch`` block, as the schema and
  the parser read them, and what each refuses, a template of a transformers
  model with no source of its own among it.
- Where a run reads the weights: the package's own folder, or the flag's
  folder of the block's revision, which the sandbox gets apart from the
  model's and reads in place.
- The first use: one download, each file checked against its digest, with no
  token and an idle timeout, before the sandbox is asked to run the node; a
  second use reads them in place; two first uses download once, the one that
  waits saying how much is here; a file that does not match, a cut download,
  a gated or gone source, an address the egress policy refuses and a folder
  Curio cannot write each place nothing and fail the node's run, saying what
  failed and naming the script; an agent's run of the node fails alike. A
  cut download keeps what came, and the next use goes on from it, checking
  the whole file, or downloads the file again whole when that does not
  match; each download says how far it has come.
- Stamps: each placed file's digest beside it, the same from the first use
  and from the script; a later version that names other digests downloads
  those files again, in a folder of its revision, so two stacks that share
  the flag's folder keep their own; a file with no stamp is hashed once, and
  stamped when it matches or downloaded again when it does not, and no node
  reads it meanwhile; weights an earlier Curio placed for the package, or
  that the package's own folder holds, are found and linked in, never
  downloaded again, unless they are on another disk.
- The Model Catalog's listing says the weights download on first use until
  they are here.
- Integrity, ``scripts/regen_integrity.py`` among it, leaves them out.
- Export, Publish and Save as package node refuse the package, saying why.
- No shipped package keeps a folder under ``models/`` but a fetched entry,
  which ``.gitignore``, ``docker/Dockerfile.dockerignore`` and ``MANIFEST.in``
  leave out.

The package is made in each test's own folder, never in ``packages/``. No test
opens a socket: ``FakeHuggingFace`` stands in for Hugging Face
(``test_scripts/test_fetch_model_weights.py`` covers the script). The code
under test is imported inside each test.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[4]
SCHEMA = REPO / "docs" / "schemas" / "node-package.v4.json"
PACKAGE_ID = "model.test.prompted"
DIR = f"{PACKAGE_ID}@1"
NAME = "Prompted segmenter"
ENTRY = "models/checkpoint"
REVISION = "3c879f39826c281e95690f02c7821c4de09afae7"
CONFIG = b'{"model_type": "tiny"}'
WEIGHTS = bytes(range(256)) * 16


def _git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


REPOSITORY = "acme/tiny-prompted"
FETCH = {
    "huggingface": REPOSITORY,
    "revision": REVISION,
    "files": [
        {"path": "config.json", "gitSha1": _git_blob_sha1(CONFIG)},
        {"path": "model.safetensors", "sha256": hashlib.sha256(WEIGHTS).hexdigest()},
    ],
}
#: What Hugging Face holds of the repository at REVISION.
FILES = {"config.json": CONFIG, "model.safetensors": WEIGHTS}
SCRIPT = f"scripts/fetch_model_weights.py {PACKAGE_ID}"


def _block(**change) -> dict:
    """The test package's model block; a None in *change* removes a key."""
    block = {
        "type": "concept-segmentation", "runtime": "transformers", "entry": ENTRY,
        "labels": ["person", "bicycle"], "license": "Acme's terms", "publisher": "Acme",
        "sizeBytes": len(CONFIG) + len(WEIGHTS), "fetch": FETCH,
    }
    for key, value in change.items():
        if value is None:
            block.pop(key, None)
        else:
            block[key] = value
    return block


#: The test package's one node, whose code it ships.
SOURCE = "sources/find.py"


def _template(**change) -> dict:
    """The test package's template; a None in *change* removes a key."""
    template = {"id": "find", "label": "Find", "category": "computation", "engine": "python", "editor": "code",
                "source": SOURCE, "inputPorts": [], "outputPorts": [{"types": ["DATAFRAME"]}]}
    for key, value in change.items():
        if value is None:
            template.pop(key, None)
        else:
            template[key] = value
    return template


def _manifest(**top) -> dict:
    raw = {
        "id": PACKAGE_ID, "version": "1.0.0", "name": NAME, "publisher": "Test", "license": "MIT",
        "compatibility": {"major": 1}, "kind": "model",
        "templates": [_template()],
        "model": _block(),
    }
    raw.update(top)
    return raw


def _parse(raw: dict):
    from utk_curio.backend.app.packages.domain.manifest import package_manifest_from_dict

    return package_manifest_from_dict(raw, manifest_path=Path("manifest.json"), dir_name=DIR)


def _validator():
    from jsonschema import Draft202012Validator

    return Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))


def _write_package(folder: Path, manifest: dict | None = None) -> Path:
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest or _manifest()), encoding="utf-8")
    (folder / "sources").mkdir(exist_ok=True)
    (folder / SOURCE).write_text(
        f'model = curio_load_model("{PACKAGE_ID}")\nreturn input_0\n', encoding="utf-8",
    )
    refresh_package_integrity(folder)
    return folder


def _fetch_into(root: Path, *names: str) -> Path:
    """The weights under *root* as ``scripts/fetch_model_weights.py`` leaves
    them: every file, or those *names* gives, each stamped with its digest."""
    from utk_curio.backend.app.packages.domain.model_fetch import write_stamp

    wanted = {name: data for name, data in FILES.items() if not names or name in names}
    _place_by_hand(root, wanted)
    for item in _parse(_manifest()).model.fetch.files:
        if item.path in wanted:
            write_stamp(root / ENTRY / item.path, item)
    return root


def _place_by_hand(root: Path, files: dict | None = None) -> Path:
    """*files* (``{name: bytes}``, the right ones by default) under *root*'s
    entry with no stamp, as a hand or a Curio before stamps left them."""
    entry = root / ENTRY
    entry.mkdir(parents=True, exist_ok=True)
    for name, data in (FILES if files is None else files).items():
        (entry / name).write_bytes(data)
    return root


#: The stamp each file of the block gets beside it, and what it holds.
STAMPS = {
    ".config.json.digest": f"gitSha1 {_git_blob_sha1(CONFIG)}\n",
    ".model.safetensors.digest": f"sha256 {hashlib.sha256(WEIGHTS).hexdigest()}\n",
}


def _stamps(entry: Path) -> dict:
    """The stamps in *entry*, by name, with what each holds."""
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(entry.glob(".*.digest"))}


def _spy_on_hashing(monkeypatch) -> list:
    """The names of the files hashed from now on, by either digest."""
    from utk_curio.backend.app.packages.domain import model_fetch

    hashed = []
    for name in ("sha256_of", "git_blob_sha1"):
        real = getattr(model_fetch, name)
        monkeypatch.setattr(model_fetch, name, lambda path, real=real: hashed.append(Path(path).name) or real(path))
    return hashed


def _add(user_key: str, catalog: Path) -> Path:
    """The catalog's package added to *user_key*'s store, as Add adds it."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory(user_key, catalog / DIR)
    return package_dir(user_key, DIR)


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


@pytest.fixture()
def catalog(tmp_curio, monkeypatch):
    """A package catalog holding the test package without its weights, and
    no ``--model-weights-dir``."""
    root = tmp_curio / "catalog"
    _write_package(root / DIR)
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root))
    monkeypatch.delenv("CURIO_MODEL_WEIGHTS_DIR", raising=False)
    return root


@pytest.fixture()
def weights_dir(tmp_curio, monkeypatch):
    """The folder ``--model-weights-dir`` names (``CURIO_MODEL_WEIGHTS_DIR``)."""
    folder = tmp_curio / "model-weights"
    folder.mkdir()
    monkeypatch.setenv("CURIO_MODEL_WEIGHTS_DIR", str(folder))
    return folder


def _revision_root(weights_dir: Path, revision: str = REVISION) -> Path:
    """The folder of ``--model-weights-dir`` that holds the test package's
    weights at *revision*: ``<dir>/<package id>@<major>/<revision>``."""
    return weights_dir / DIR / revision


# ---------------------------------------------------------------------------
# The manifest
# ---------------------------------------------------------------------------

def test_a_concept_segmentation_model_with_a_fetch_block_reads_and_round_trips():
    """Its labels are its prompts, and its fetch block names each file with
    its digest; a listing's block reads back as the manifest's, and the
    schema takes the manifest."""
    from utk_curio.backend.app.packages.domain.model_block import model_block_dict, parse_model_block

    block = _parse(_manifest()).model
    assert (block.type, block.runtime, block.entry, block.labels) == (
        "concept-segmentation", "transformers", ENTRY, ("person", "bicycle"))
    assert (block.fetch.huggingface, block.fetch.revision) == ("acme/tiny-prompted", REVISION)
    assert [(item.path, item.sha256, item.git_sha1) for item in block.fetch.files] == [
        ("config.json", None, _git_blob_sha1(CONFIG)),
        ("model.safetensors", hashlib.sha256(WEIGHTS).hexdigest(), None),
    ]
    assert model_block_dict(block)["fetch"] == FETCH
    assert parse_model_block(model_block_dict(block)) == block
    assert list(_validator().iter_errors(_manifest())) == []


def test_a_torch_model_whose_fetch_names_a_url_for_each_file_reads_and_round_trips():
    """The URL form: each file's name, URL, size and sha256, and no
    repository or revision; a listing's block reads back as the manifest's,
    and the schema takes the manifest. Its folder key under
    ``--model-weights-dir`` is the SHA-1 of a line per file, in the order of
    their names, of its name, size and sha256: the same files at other URLs
    keep it, another digest changes it. A Hugging Face form's key is its
    revision."""
    from utk_curio.backend.app.packages.domain.model_block import model_block_dict, parse_model_block

    config = {"path": "config.json", "url": "https://ndownloader.example.org/files/1",
              "size": len(CONFIG), "sha256": hashlib.sha256(CONFIG).hexdigest()}
    change = _by_url(URL_FILE, config)
    block = _parse(_manifest(model=_block(**change))).model

    assert (block.runtime, block.fetch.huggingface, block.fetch.revision, block.fetch.by_url) == (
        "torch", None, None, True)
    assert [(item.path, item.url, item.size, item.sha256, item.git_sha1) for item in block.fetch.files] == [
        ("network.pth", URL_FILE["url"], len(WEIGHTS), URL_FILE["sha256"], None),
        ("config.json", config["url"], len(CONFIG), config["sha256"], None),
    ]
    assert block.size_bytes == len(WEIGHTS) + len(CONFIG)
    assert model_block_dict(block)["fetch"] == change["fetch"]
    assert parse_model_block(model_block_dict(block)) == block
    assert list(_validator().iter_errors(_manifest(model=_block(**change)))) == []

    lines = "".join(f"{item['path']}\t{item['size']}\t{item['sha256']}\n" for item in (config, URL_FILE))
    assert block.fetch.key == hashlib.sha1(lines.encode("utf-8"), usedforsecurity=False).hexdigest()
    moved = _by_url({**config, "url": "https://mirror.example.net/config.json"}, URL_FILE)
    assert _parse(_manifest(model=_block(**moved))).model.fetch.key == block.fetch.key
    other = _by_url(URL_FILE, {**config, "sha256": "c" * 64})
    assert _parse(_manifest(model=_block(**other))).model.fetch.key != block.fetch.key
    assert _parse(_manifest()).model.fetch.key == REVISION


def test_the_schema_and_the_parser_read_the_same_model_types():
    """Any lowercase name, concept-segmentation among them: the schema's
    pattern and length are the parser's, and its examples are names both read."""
    from utk_curio.backend.app.packages.domain.model_block import MAX_TYPE_LENGTH, TYPE_RE

    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]["model"]["properties"]["type"]
    assert (schema["pattern"], schema["maxLength"]) == (TYPE_RE.pattern, MAX_TYPE_LENGTH)
    assert "enum" not in schema and "concept-segmentation" in schema["examples"]
    assert all(TYPE_RE.match(example) for example in schema["examples"]), schema["examples"]


def _files(*files) -> dict:
    return {"fetch": {**FETCH, "files": list(files)}}


#: A file of the URL form of ``fetch``: its name, the URL it downloads from,
#: its size and its sha256.
URL_FILE = {
    "path": "network.pth", "url": "https://ndownloader.example.org/files/67765602",
    "size": len(WEIGHTS), "sha256": hashlib.sha256(WEIGHTS).hexdigest(),
}


def _by_url(*files, **change) -> dict:
    """A change to the model block that makes it a torch model whose fetch
    names a URL for each of *files*, URL_FILE by default, its sizeBytes
    their sum; *change* changes the block further."""
    listed = list(files) or [URL_FILE]
    sizes = [item.get("size") for item in listed]
    total = sum(size for size in sizes if isinstance(size, int) and not isinstance(size, bool))
    return {"runtime": "torch", "fetch": {"files": listed}, "sizeBytes": total or 1, **change}


def _url(url: str) -> dict:
    return _by_url({**URL_FILE, "url": url})


def _without(key: str) -> dict:
    return _by_url({name: value for name, value in URL_FILE.items() if name != key})


#: (change to the model block, what the parser says, whether the schema
#: refuses it too).
REFUSED = [
    pytest.param({"fetch": {**FETCH, "revision": "main"}}, "revision must be a full commit hash", True,
                 id="a branch, not a commit"),
    pytest.param({"fetch": {**FETCH, "revision": REVISION[:12]}}, "revision must be a full commit hash", True,
                 id="a short hash"),
    pytest.param({"fetch": {**FETCH, "revision": REVISION.upper()}}, "revision must be a full commit hash", True,
                 id="an upper case hash"),
    pytest.param(_files({"path": "../config.json", "gitSha1": "a" * 40}), "with no '..'", True, id="a path out"),
    pytest.param(_files({"path": "/etc/passwd", "gitSha1": "a" * 40}), "is relative", True, id="an absolute path"),
    pytest.param(_files({"path": "a\\b.json", "gitSha1": "a" * 40}), "is relative", True, id="a backslash"),
    pytest.param(_files({"path": ".git/config", "gitSha1": "a" * 40}), "starts with a dot", True, id="a dot part"),
    pytest.param(_files({"path": "x.bin", "sha256": "a" * 64, "gitSha1": "a" * 40}), "names one digest", True,
                 id="two digests"),
    pytest.param(_files({"path": "x.bin"}), "names one digest", True, id="no digest"),
    pytest.param(_files({"path": "x.bin", "sha256": "a" * 63}), "sha256 is 64", True, id="a short sha256"),
    pytest.param(_files({"path": "x.bin", "gitSha1": "g" * 40}), "gitSha1 is 40", True, id="a gitSha1 not hex"),
    pytest.param(_files(), "files must list", True, id="no file"),
    pytest.param(_files(FETCH["files"][0], FETCH["files"][0]), "lists a path twice", False, id="a path twice"),
    pytest.param(_files({"path": "a", "gitSha1": "a" * 40}, {"path": "a/b", "gitSha1": "b" * 40}),
                 "as a file and as the folder", False, id="a file and its folder"),
    pytest.param({"fetch": {**FETCH, "huggingface": "acme"}}, "<owner>/<name>", True, id="no owner"),
    pytest.param({"fetch": {**FETCH, "huggingface": "acme/../x"}}, "<owner>/<name>", True, id="a path for a repo"),
    pytest.param({"fetch": {**FETCH, "mirror": "https://example.test"}}, "must be an object of", True,
                 id="a key it does not know"),
    pytest.param({"entry": "models/a/checkpoint"}, "a folder directly under models/", True, id="a deeper entry"),
    pytest.param({"runtime": "onnx", "entry": "models/m.onnx"}, "runtime is transformers", True,
                 id="an onnx model"),
    # The URL form: a torch model whose fetch names a URL for each file.
    pytest.param(_by_url(fetch={**FETCH, "files": [URL_FILE]}), "never both", True, id="both forms"),
    pytest.param(_by_url(fetch={"revision": REVISION, "files": [URL_FILE]}), "<owner>/<name>", True,
                 id="a revision with urls"),
    pytest.param(_url("http://ndownloader.example.org/files/1"), "url is an https URL", True, id="an http url"),
    pytest.param(_url("https://user@ndownloader.example.org/files/1"), "url is an https URL", True, id="a user"),
    pytest.param(_url("https://user:pass@ndownloader.example.org/files/1"), "url is an https URL", True,
                 id="a password"),
    pytest.param(_url("https://ndownloader.example.org/files/1#part"), "url is an https URL", True,
                 id="a fragment"),
    pytest.param(_url("https://ndownloader.example.org/files/1 2"), "url is an https URL", True, id="a space"),
    pytest.param(_url("https://ndownloader.example.org/files/\x7f"), "url is an https URL", True,
                 id="a control character"),
    pytest.param(_url("https://ndownloader.example.org\\@evil.example/x"), "url is an https URL", True,
                 id="a backslash in a url"),
    pytest.param(_url("https://ndownloader.example.org/files/1\n"), "url is an https URL", False,
                 id="a newline at its end"),
    pytest.param(_url("https://10.0.0.7/files/1"), "url is an https URL", False, id="an address"),
    pytest.param(_url("https://[::1]/files/1"), "url is an https URL", True, id="an ipv6 address"),
    pytest.param(_url("https://localhost/files/1"), "url is an https URL", False, id="a host of one label"),
    pytest.param(_url("https://ndownloader.example.org:99999/x"), "url is an https URL", False, id="no such port"),
    pytest.param(_url("https://ndownloader.example.org/" + "a" * 2048), "url is an https URL", True,
                 id="a url too long"),
    pytest.param(_url("https://ndownloader.ex%61mple.org/x"), "url is an https URL", True,
                 id="an escape in its host"),
    pytest.param(_without("size"), "is an object of its path, url, size and sha256", True, id="no size"),
    pytest.param(_without("sha256"), "is an object of its path, url, size and sha256", True, id="no sha256"),
    pytest.param(_by_url({**URL_FILE, "gitSha1": "a" * 40}), "never a gitSha1", True, id="a gitSha1 beside it"),
    pytest.param(_by_url({**_without("sha256")["fetch"]["files"][0], "gitSha1": "a" * 40}), "never a gitSha1", True,
                 id="a gitSha1 for its sha256"),
    pytest.param(_by_url({**URL_FILE, "path": "weights/network.pth"}), "one file name", True,
                 id="a path with a folder"),
    pytest.param(_by_url({**URL_FILE, "path": ".network.pth"}), "starts with a dot", True, id="a dot file"),
    pytest.param(_by_url({**URL_FILE, "size": 0}), "size is its number of bytes", True, id="no byte"),
    pytest.param(_by_url({**URL_FILE, "size": True}), "size is its number of bytes", True, id="a size not a number"),
    pytest.param(_by_url({**URL_FILE, "size": 2 ** 31 + 1}), "size is its number of bytes", True,
                 id="a file over 2 GiB"),
    pytest.param(_by_url({**URL_FILE, "sha256": "a" * 63}), "sha256 is 64", True, id="a short sha256 by its url"),
    pytest.param(_by_url({**URL_FILE, "path": "a.pth", "size": 3 * 2 ** 29}, {**URL_FILE, "path": "b.pth",
                                                                               "size": 3 * 2 ** 29}),
                 "add up to 3221225472 bytes, over the 2147483648 (2 GiB)", False, id="files over 2 GiB in all"),
    pytest.param(_by_url(sizeBytes=len(WEIGHTS) + 1), f"sizeBytes is {len(WEIGHTS) + 1}, not {len(WEIGHTS)}, the sum",
                 False, id="a sizeBytes not their sum"),
    pytest.param(_by_url(URL_FILE, URL_FILE), "lists a path twice", False, id="a file named twice"),
    pytest.param(_by_url(fetch={"files": []}), "files must list", True, id="no file by url"),
    pytest.param({"runtime": "torch", "fetch": None}, "a torch model's weights are the files its fetch names", True,
                 id="a torch model with no fetch"),
]


@pytest.mark.parametrize("change, message, schema_refuses", REFUSED)
def test_a_fetch_block_that_cannot_be_read_is_refused(change, message, schema_refuses):
    """The parser refuses each, saying what is wrong; the schema refuses each
    it can express."""
    from utk_curio.backend.app.packages.domain.manifest import ManifestError

    with pytest.raises(ManifestError, match=r"\.model: fetch: .*" + re.escape(message)):
        _parse(_manifest(model=_block(**change)))
    if schema_refuses:
        assert list(_validator().iter_errors(_manifest(model=_block(**change)))), change


def test_a_package_whose_weights_are_fetched_names_none_to_download_on_first_use():
    from utk_curio.backend.app.packages.domain.manifest import ManifestError

    with pytest.raises(ManifestError, match="names none to download on first use"):
        _parse(_manifest(downloadOnFirstUse=[ENTRY]))


def test_a_transformers_template_with_no_source_of_its_own_is_refused():
    """Its node is the code its package ships: Curio's cell opens an .onnx
    file, so the parser and the schema refuse a template without a source of
    a transformers model, whatever its type, saying why. An onnx model's
    template still may have none, and opens with the cell Curio writes for it."""
    from utk_curio.backend.app.packages.domain.manifest import ManifestError

    said = re.escape(
        "manifest.json.templates['plain']: a transformers model's node runs the code its package ships: "
        "Curio's cell opens an .onnx file, so the template names its source (sources/<file>.py)"
    )
    for model in (_block(), _block(type="semantic-segmentation", fetch=None, labels=["road", "sky"])):
        refused = _manifest(templates=[_template(), _template(id="plain", source=None)], model=model)
        with pytest.raises(ManifestError, match=said):
            _parse(refused)
        assert list(_validator().iter_errors(refused)), model["type"]

    segmentation = _manifest(
        templates=[_template(source=None)],
        model=_block(type="semantic-segmentation", runtime="onnx", entry="models/m.onnx", fetch=None,
                     labels=["road", "sky"]),
    )
    assert _parse(segmentation).templates[0].source is None
    assert list(_validator().iter_errors(segmentation)) == []


# ---------------------------------------------------------------------------
# Where a run reads the weights
# ---------------------------------------------------------------------------

def _hugging_face(monkeypatch, files=None, **kwargs):
    """A Hugging Face serving the test package's files at REVISION, the
    weights through a redirect to its CDN, as the code under test's."""
    from utk_curio.backend.tests._support.fetched_weights import FakeHuggingFace

    return FakeHuggingFace(
        REPOSITORY, REVISION, FILES if files is None else files, redirect=("model.safetensors",), **kwargs,
    ).serve(monkeypatch)


def _no_download(monkeypatch):
    """A Hugging Face that fails the test it is asked anything in."""
    return _hugging_face(monkeypatch, fail=AssertionError("Hugging Face was asked for a file"))


def _urls() -> list[str]:
    """What a first use asks for: each file the block lists, and the weights
    again on the CDN the redirect names."""
    from utk_curio.backend.tests._support.fetched_weights import CDN, resolve_url

    return [
        resolve_url(REPOSITORY, REVISION, "config.json"),
        resolve_url(REPOSITORY, REVISION, "model.safetensors"),
        f"{CDN}/model.safetensors",
    ]


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _left_in(entry: Path) -> list[str]:
    """The names in *entry* that are not the files the block lists: the
    download's lock, and anything a download left."""
    return sorted(path.name for path in entry.iterdir() if path.name not in FILES)


def test_a_first_use_downloads_the_weights_into_the_catalogs_copy_and_a_second_reads_them_there(
    catalog, monkeypatch,
):
    """Added, its copy holds no weights, nor does the catalog: resolving it
    downloads each file the block lists into the catalog's copy, with no
    token, waiting at most the idle timeout for each answer, each file
    checked, stamped with its digest and readable by every account, its
    stamp too, the models/ folder its owner's as isolation leaves a shipped
    package's. The next resolve reads them there, and an account that never
    added the model gets none, and downloads nothing."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    hugging_face = _hugging_face(monkeypatch)
    copy = _add("guest", catalog)

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}

    assert hugging_face.urls == _urls()
    assert {request.timeout_s for request in hugging_face.requests} == {left_out_files.IDLE_TIMEOUT_S}
    assert [request.headers for request in hugging_face.requests] == [{}, {}, {}], "a token or a header was sent"
    entry = catalog / DIR / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert [_mode(entry / name) for name in FILES] == [0o644, 0o644]
    assert (_mode(entry), _mode(entry.parent)) == (0o755, 0o700)
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]
    assert _stamps(entry) == STAMPS
    assert [_mode(entry / name) for name in (".download.lock", *STAMPS)] == [0o644, 0o644, 0o644]
    assert not (copy / "models").exists()

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert resolve_model_dirs("7", [PACKAGE_ID]) == {}
    assert len(hugging_face.requests) == 3


def test_weights_fetched_into_the_package_are_read_there(catalog, monkeypatch):
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _no_download(monkeypatch)
    copy = _add("guest", catalog)
    _fetch_into(catalog / DIR)

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert not weights_on_first_use(load_package_manifest(copy), copy)
    assert not (copy / "models").exists()


def test_with_the_flag_the_weights_are_read_in_place_from_its_folder(catalog, weights_dir, monkeypatch):
    """``<dir>/<package id>@<major>/<revision>/<entry>``: the run gets the
    catalog's folder for the manifest and the flag's folder of the block's
    revision for the weights, and nothing is copied into the account's
    store."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _no_download(monkeypatch)
    copy = _add("guest", catalog)
    root = _fetch_into(_revision_root(weights_dir))

    assert resolve_model_dirs("guest", [PACKAGE_ID, f"{PACKAGE_ID}@1"]) == {
        PACKAGE_ID: str((catalog / DIR).resolve()), f"{PACKAGE_ID}@1": str((catalog / DIR).resolve()),
    }
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root.resolve())}
    assert not weights_on_first_use(load_package_manifest(copy), copy)
    assert not (copy / "models").exists()


def test_with_the_flag_a_stopped_fetch_counts_as_not_here(catalog, weights_dir):
    """A folder that lacks one listed file is not complete, so the weights
    download on first use. Asking where they are read downloads nothing."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_weights

    copy = _add("guest", catalog)
    _fetch_into(_revision_root(weights_dir), "config.json")
    manifest = load_package_manifest(copy)

    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert weights_on_first_use(manifest, copy)
    assert weights_on_first_use(manifest, catalog / DIR)
    assert not (_revision_root(weights_dir) / ENTRY / "model.safetensors").exists()

    _fetch_into(_revision_root(weights_dir))
    assert not weights_on_first_use(manifest, copy)


def test_with_the_flag_a_first_use_downloads_only_what_the_flags_folder_lacks(catalog, weights_dir, monkeypatch):
    """Into ``<dir>/<package id>@<major>/<revision>/<entry>``, which isolated
    node code reads in place: every folder made there every account may
    enter, the files readable by all, and a file already there is not asked
    for again. The catalog's copy and the account's stay as they were."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights
    from utk_curio.backend.tests._support.fetched_weights import resolve_url

    copy = _add("guest", catalog)
    root = _fetch_into(_revision_root(weights_dir), "config.json")
    hugging_face = _hugging_face(monkeypatch)
    umask = os.umask(0o077)
    try:
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    finally:
        os.umask(umask)

    assert hugging_face.urls == _urls()[1:]
    assert resolve_url(REPOSITORY, REVISION, "config.json") not in hugging_face.urls
    entry = root / ENTRY
    assert (entry / "model.safetensors").read_bytes() == WEIGHTS
    assert (_mode(entry / "model.safetensors"), _mode(entry / ".download.lock")) == (0o644, 0o644)
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root.resolve())}
    assert not (catalog / DIR / "models").exists() and not (copy / "models").exists()

    # A first use on an empty folder makes each folder every account enters.
    shutil.rmtree(root)
    os.umask(0o077)
    try:
        resolve_model_dirs("guest", [PACKAGE_ID])
    finally:
        os.umask(umask)
    assert [_mode(folder) for folder in (root, root / "models", entry)] == [0o755, 0o755, 0o755]
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES


def test_two_first_uses_download_once(catalog, monkeypatch):
    """While one first use downloads the weights, a second waits for it
    rather than downloading them again, then reads what the first placed."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    entered, release = threading.Event(), threading.Event()

    def hold(_url):
        entered.set()
        assert release.wait(30)

    hugging_face = _hugging_face(monkeypatch, before=hold)
    _add("guest", catalog)
    results, errors = [], []

    def resolve():
        try:
            results.append(resolve_model_dirs("guest", [PACKAGE_ID]))
        except Exception as exc:  # noqa: BLE001 - reported below, by the test's thread
            errors.append(exc)

    first = threading.Thread(target=resolve)
    first.start()
    assert entered.wait(30)
    second = threading.Thread(target=resolve)
    second.start()
    time.sleep(0.5)
    assert len(hugging_face.requests) == 1, hugging_face.urls
    release.set()
    first.join(30)
    second.join(30)

    assert errors == []
    assert hugging_face.urls == _urls()
    assert results == [{PACKAGE_ID: str((catalog / DIR).resolve())}] * 2
    assert {name: (catalog / DIR / ENTRY / name).read_bytes() for name in FILES} == FILES


def test_a_first_use_that_waits_for_anothers_says_how_much_of_the_weights_is_here(catalog, monkeypatch):
    """Such as a node run while a start downloads the weights of the examples'
    models: of all their files together, from the first word to the last."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    config_is_here, go_on = threading.Event(), threading.Event()

    def hold(url):
        if url.endswith("model.safetensors"):
            config_is_here.set()
            assert go_on.wait(30)

    hugging_face = _hugging_face(monkeypatch, before=hold)
    monkeypatch.setattr(left_out_files, "LOOK_S", 0.01)
    _add("guest", catalog)
    seen = []

    def report(progress):
        seen.append(progress)
        go_on.set()

    first = threading.Thread(target=resolve_model_dirs, args=("guest", [PACKAGE_ID]))
    first.start()
    try:
        assert config_is_here.wait(30)
        with left_out_files.reporting(report):
            resolve_model_dirs("guest", [PACKAGE_ID])
    finally:
        go_on.set()
        first.join(30)

    assert hugging_face.urls == _urls()
    assert seen, "the first use waited and said nothing"
    assert (seen[0].done, seen[0].total) == (len(CONFIG), len(CONFIG) + len(WEIGHTS))
    assert seen[0].message.startswith(f"Downloading the weights of {PACKAGE_ID}: "), seen[0].message
    assert [progress.done for progress in seen] == sorted(progress.done for progress in seen), seen


def _failed_first_use(catalog) -> str:
    """The message a first use that fails leaves for the node's run
    (``left_out_files.failures``); the model still resolves to the catalog's
    copy, with no weights."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    with left_out_files.failures() as failed:
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
        assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert list(failed) == [f"{PACKAGE_ID}@1"], failed
    return failed[f"{PACKAGE_ID}@1"]


def test_a_file_whose_digest_does_not_match_is_refused_and_never_placed(catalog, monkeypatch):
    tampered = WEIGHTS[:-1] + b"X"
    _hugging_face(monkeypatch, files={**FILES, "model.safetensors": tampered})
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    expected = hashlib.sha256(WEIGHTS).hexdigest()
    assert f"sha256 {hashlib.sha256(tampered).hexdigest()}" in message and f"sha256 {expected}" in message, message
    assert "so it was not placed" in message and SCRIPT in message, message
    entry = catalog / DIR / ENTRY
    assert not (entry / "model.safetensors").exists()
    # config.json, which matched, is placed and stamped; nothing else is.
    assert _left_in(entry) == [".config.json.digest", ".download.lock"], (
        "a file that does not match, its stamp, or a partial file, was left"
    )


def test_a_download_cut_midway_places_nothing_and_the_next_use_completes_it(catalog, monkeypatch):
    """A cut places no file, and nothing a node reads: only the partial file
    of the file it cut, which the next use goes on from, then places the
    weights whole."""
    _hugging_face(monkeypatch, cut=OSError("Connection reset by peer"))
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert "Connection reset by peer" in message and SCRIPT in message, message
    entry = catalog / DIR / ENTRY
    assert not any((entry / name).exists() for name in FILES)
    assert _left_in(entry) == [".config.json.download.part", ".download.lock"]
    half = len(CONFIG) // 2
    assert (entry / ".config.json.download.part").read_bytes() == CONFIG[:half]

    from utk_curio.backend.app.packages.service import resolve_model_dirs

    hugging_face = _hugging_face(monkeypatch)
    resolve_model_dirs("guest", [PACKAGE_ID])
    assert hugging_face.urls == _urls()
    assert _ranges(hugging_face) == [f"bytes={half}-", None, None]
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]


def test_a_partial_file_a_dead_download_left_is_removed_and_a_live_ones_kept(catalog, monkeypatch):
    """A process that died mid-download left its partial file: the next
    first use removes it. One another download still writes is newer, and
    stays."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    entry = catalog / DIR / ENTRY
    entry.mkdir(parents=True)
    dead, live = entry / ".model.safetensors.dead1.part", entry / ".model.safetensors.live1.part"
    dead.write_bytes(WEIGHTS[:100])
    live.write_bytes(WEIGHTS[:100])
    long_ago = time.time() - left_out_files.STALE_PARTIAL_S - 60
    os.utime(dead, (long_ago, long_ago))
    _hugging_face(monkeypatch)
    _add("guest", catalog)

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert not dead.exists() and live.exists()
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES


def test_a_partial_file_a_restart_left_a_moment_ago_is_written_over_by_the_next_download(catalog, monkeypatch):
    """A restart killed a download a moment ago, as a deploy does: its partial
    file is fresh, and the next first use, the one writer of it under the
    model's lock, writes over it, so none is left beside the weights."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    entry = catalog / DIR / ENTRY
    entry.mkdir(parents=True)
    (entry / ".model.safetensors.download.part").write_bytes(b"cut short" * 1000)
    _hugging_face(monkeypatch)
    _add("guest", catalog)

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]


def _ranges(hugging_face) -> list:
    """The ``Range`` each request to *hugging_face* asked for, None for none."""
    return [request.headers.get("Range") for request in hugging_face.requests]


def test_a_download_cut_halfway_resumes_from_its_partial_file_and_checks_the_whole_file(catalog, monkeypatch):
    """The connection drops halfway through the weights, as a restart does
    mid-download, such as a deploy's. What came is kept in the partial file,
    which no node reads, and the next first use asks Hugging Face for the
    rest alone, from where that file ends, through the redirect to its CDN.
    The file it places is the whole file, checked against its digest, and
    stamped; no partial file is left."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    _hugging_face(monkeypatch, cut=OSError("Connection reset by peer"), cut_only=("model.safetensors",))
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert "Connection reset by peer" in message and SCRIPT in message, message
    entry = catalog / DIR / ENTRY
    half = len(WEIGHTS) // 2
    partial = entry / ".model.safetensors.download.part"
    assert partial.is_file(), (
        f"the cut left no partial file to go on from, so the next use downloads the weights from zero: {_left_in(entry)}"
    )
    assert partial.read_bytes() == WEIGHTS[:half]
    assert not (entry / "model.safetensors").exists()

    hugging_face = _hugging_face(monkeypatch)
    resolve_model_dirs("guest", [PACKAGE_ID])

    # config.json, placed by the first use, is not asked for again.
    assert hugging_face.urls == _urls()[1:]
    assert _ranges(hugging_face) == [f"bytes={half}-", f"bytes={half}-"], "the next use did not go on from the partial file"
    assert (entry / "model.safetensors").read_bytes() == WEIGHTS
    assert _stamps(entry) == STAMPS
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]


def test_a_resumed_file_that_does_not_match_its_digest_is_downloaded_again_whole(catalog, monkeypatch):
    """A partial file whose bytes are not the start of the weights, as a
    disk that lost what it was writing leaves one: going on from it makes a
    file whose digest is not the one the block names. That file is never
    placed, and the same first use downloads the weights again from their
    first byte, so the node's run gets them."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    entry = catalog / DIR / ENTRY
    entry.mkdir(parents=True)
    half = len(WEIGHTS) // 2
    (entry / ".model.safetensors.download.part").write_bytes(WEIGHTS[::-1][:half])
    hugging_face = _hugging_face(monkeypatch)
    _add("guest", catalog)

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert _ranges(hugging_face) == [None, f"bytes={half}-", f"bytes={half}-", None, None], (
        "the partial file was not gone on from, or was not checked whole"
    )
    assert hugging_face.urls == [*_urls(), *_urls()[1:]]
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert _stamps(entry) == STAMPS
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]


def test_a_source_that_sends_no_ranges_sends_the_weights_whole_and_they_are_placed(catalog, monkeypatch):
    """A host that ignores ``Range`` answers with the whole file: the partial
    file is written over from the first byte, never added to."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    entry = catalog / DIR / ENTRY
    entry.mkdir(parents=True)
    half = len(WEIGHTS) // 2
    (entry / ".model.safetensors.download.part").write_bytes(WEIGHTS[:half])
    hugging_face = _hugging_face(monkeypatch, ranges=False)
    _add("guest", catalog)

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert f"bytes={half}-" in _ranges(hugging_face), "the partial file was not gone on from"
    assert (entry / "model.safetensors").read_bytes() == WEIGHTS
    assert _stamps(entry) == STAMPS
    assert _left_in(entry) == [".config.json.digest", ".download.lock", ".model.safetensors.digest"]


def test_a_first_use_says_how_far_each_file_of_the_weights_has_come(catalog, monkeypatch):
    """Whoever runs the node is told, as it downloads, which file of the
    weights comes and how many of its bytes have, from the first to the
    last, in steps of a whole percent at most, however many chunks the
    bytes come in."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    reporting = getattr(left_out_files, "reporting", None)
    assert reporting is not None, "a download on first use says nothing of how far it has come"
    _hugging_face(monkeypatch, chunk_size=16)
    _add("guest", catalog)
    seen = []

    with reporting(seen.append):
        resolve_model_dirs("guest", [PACKAGE_ID])

    weights = [progress for progress in seen if progress is not None and "model.safetensors" in progress.message]
    assert weights, [getattr(progress, "message", progress) for progress in seen]
    assert (weights[0].done, weights[-1].done, weights[-1].total) == (0, len(WEIGHTS), len(WEIGHTS))
    assert [progress.done for progress in weights] == sorted(progress.done for progress in weights)
    assert 3 <= len(weights) <= 101, len(weights)
    assert f"a file of the weights of {PACKAGE_ID}" in weights[-1].message and "100%" in weights[-1].message
    config = [progress for progress in seen if progress is not None and "config.json" in progress.message]
    assert (config[0].done, config[-1].done) == (0, len(CONFIG))


# ---------------------------------------------------------------------------
# Stamps: which digest each placed file has
# ---------------------------------------------------------------------------

#: The package's next version: the same config, other weights, at another revision.
NEXT_REVISION = "9d1f0e6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d0e"
NEXT_WEIGHTS = bytes((byte + 1) % 256 for byte in WEIGHTS)
NEXT_FILES = {"config.json": CONFIG, "model.safetensors": NEXT_WEIGHTS}
NEXT_FETCH = {
    "huggingface": REPOSITORY,
    "revision": NEXT_REVISION,
    "files": [
        {"path": "config.json", "gitSha1": _git_blob_sha1(CONFIG)},
        {"path": "model.safetensors", "sha256": hashlib.sha256(NEXT_WEIGHTS).hexdigest()},
    ],
}


def test_a_later_version_that_names_other_digests_downloads_those_files_again(catalog, weights_dir, monkeypatch):
    """Under the flag's folder, kept by ``<id>@<major>`` and revision, the
    first use placed this version's weights. The next version of the package
    names other weights at another revision: they are not in place until
    downloaded, so no run reads the old ones as the new, and its first use
    downloads the file whose digest changed, and only that one; the other is
    linked from the first revision's folder, which keeps its files."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights
    from utk_curio.backend.tests._support.fetched_weights import CDN, FakeHuggingFace, resolve_url

    copy = _add("guest", catalog)
    _hugging_face(monkeypatch)
    resolve_model_dirs("guest", [PACKAGE_ID])
    first = _revision_root(weights_dir).resolve()
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(first)}

    _write_package(catalog / DIR, _manifest(model=_block(fetch=NEXT_FETCH)))
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}, "the old weights were read as the new version's"
    assert weights_on_first_use(load_package_manifest(copy), copy)
    hugging_face = FakeHuggingFace(
        REPOSITORY, NEXT_REVISION, NEXT_FILES, redirect=("model.safetensors",),
    ).serve(monkeypatch)

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}

    assert hugging_face.urls == [resolve_url(REPOSITORY, NEXT_REVISION, "model.safetensors"), f"{CDN}/model.safetensors"]
    root = _revision_root(weights_dir, NEXT_REVISION).resolve()
    entry = root / ENTRY
    assert {name: (entry / name).read_bytes() for name in NEXT_FILES} == NEXT_FILES
    assert _stamps(entry) == {
        **STAMPS, ".model.safetensors.digest": f"sha256 {hashlib.sha256(NEXT_WEIGHTS).hexdigest()}\n",
    }
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}
    assert not weights_on_first_use(load_package_manifest(copy), copy)
    assert {name: (first / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert _stamps(first / ENTRY) == STAMPS


def test_a_file_an_earlier_version_named_counts_for_nothing_of_what_is_here(catalog):
    """Without the flag, two versions' weights lie at the same paths. What a
    start says is still to come, and what a first use that waits says is
    here, leave out a file the next version downloads again."""
    from utk_curio.backend.app.packages.infrastructure.fetched_weights import received

    root = _fetch_into(catalog / DIR)
    following = _parse(_manifest(model=_block(fetch=NEXT_FETCH)))

    assert received(_parse(_manifest()), root) == len(CONFIG) + len(WEIGHTS)
    assert received(following, root) == len(CONFIG)
    # What has come of its own download counts, and a file placed by hand,
    # which has no stamp until a first use reads it.
    (root / ENTRY / ".model.safetensors.download.part").write_bytes(NEXT_WEIGHTS[:100])
    assert received(following, root) == len(CONFIG) + 100
    assert received(following, _place_by_hand(catalog / "by-hand", NEXT_FILES)) == len(CONFIG) + len(NEXT_WEIGHTS)


def test_a_file_a_first_use_links_in_counts_as_here(catalog, weights_dir):
    """What a start says is still to come of a later version's weights leaves
    out the file it shares with the version before, in that one's folder."""
    from utk_curio.backend.app.packages.infrastructure.fetched_weights import received

    _fetch_into(_revision_root(weights_dir))
    following = _parse(_manifest(model=_block(fetch=NEXT_FETCH)))

    assert received(following, _revision_root(weights_dir, NEXT_REVISION)) == len(CONFIG)


def test_two_curios_that_share_the_flags_folder_each_keep_their_versions_weights(
    catalog, weights_dir, tmp_curio, monkeypatch,
):
    """Two stacks share one ``--model-weights-dir``, as dev and stable do:
    one runs this version of the package, the other the next, whose block
    names other weights at another revision. Each first use downloads its
    own revision's weights, once, and a file both revisions name with one
    digest is downloaded once for both. Neither download replaces the other
    stack's weights, so a later run of either reads its own, asking Hugging
    Face nothing."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights
    from utk_curio.backend.tests._support.fetched_weights import CDN, FakeHuggingFace, resolve_url

    next_catalog = tmp_curio / "catalog-next"
    _write_package(next_catalog / DIR, _manifest(model=_block(fetch=NEXT_FETCH)))

    def on(stack_catalog: Path) -> None:
        monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(stack_catalog))

    def first_use_or_failure(user_key: str) -> dict:
        with left_out_files.failures() as failed:
            resolve_model_dirs(user_key, [PACKAGE_ID])
        return failed

    # The account of each stack's run, by its store's key.
    stable, dev = "41", "42"
    on(catalog)
    _add(stable, catalog)
    stable_source = _hugging_face(monkeypatch)
    assert first_use_or_failure(stable) == {}
    assert stable_source.urls == _urls()

    on(next_catalog)
    _add(dev, next_catalog)
    dev_source = FakeHuggingFace(REPOSITORY, NEXT_REVISION, NEXT_FILES, redirect=("model.safetensors",)).serve(monkeypatch)
    assert first_use_or_failure(dev) == {}
    assert dev_source.urls == [resolve_url(REPOSITORY, NEXT_REVISION, "model.safetensors"), f"{CDN}/model.safetensors"], (
        "a file both revisions name with one digest was downloaded again"
    )

    for stack, user_key, stack_catalog in (("stable", stable, catalog), ("dev", dev, next_catalog)) * 2:
        on(stack_catalog)
        asked = _no_download(monkeypatch)
        failed = first_use_or_failure(user_key)
        assert asked.requests == [] and failed == {}, (
            f"{stack}'s weights were replaced by the other stack's download, so it downloaded its own again: {failed}"
        )

    on(catalog)
    stable_root = (weights_dir / DIR / REVISION).resolve()
    assert resolve_model_weights(stable, [PACKAGE_ID]) == {PACKAGE_ID: str(stable_root)}
    on(next_catalog)
    dev_root = (weights_dir / DIR / NEXT_REVISION).resolve()
    assert resolve_model_weights(dev, [PACKAGE_ID]) == {PACKAGE_ID: str(dev_root)}
    assert {name: (stable_root / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert {name: (dev_root / ENTRY / name).read_bytes() for name in NEXT_FILES} == NEXT_FILES
    assert _stamps(stable_root / ENTRY) == STAMPS
    assert _stamps(dev_root / ENTRY) == {
        **STAMPS, ".model.safetensors.digest": f"sha256 {hashlib.sha256(NEXT_WEIGHTS).hexdigest()}\n",
    }
    # The one config.json both revisions name is one file, in both folders.
    assert os.stat(dev_root / ENTRY / "config.json").st_ino == os.stat(stable_root / ENTRY / "config.json").st_ino
    assert [_mode(folder) for folder in (stable_root, dev_root, dev_root / ENTRY)] == [0o755, 0o755, 0o755]


def test_weights_a_curio_placed_before_folders_per_revision_are_found_and_never_downloaded_again(
    catalog, weights_dir, monkeypatch,
):
    """A Curio before folders per revision kept the weights in
    ``<dir>/<id>@<major>/<entry>``, stamped, as dev's 3.4 GB of SAM 3 are.
    The Model Catalog does not say they download on first use; their first
    use since finds them there and links each file into its revision's
    folder, downloading nothing and copying no byte; and the folder it found
    them in reads as it did, for a stack not updated yet."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    asked = _no_download(monkeypatch)
    copy = _add("guest", catalog)
    earlier = _fetch_into(weights_dir / DIR) / ENTRY
    assert not weights_on_first_use(load_package_manifest(copy), copy)

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}

    root = (weights_dir / DIR / REVISION).resolve()
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}
    assert asked.requests == []
    entry = root / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert [os.stat(entry / name).st_ino for name in FILES] == [os.stat(earlier / name).st_ino for name in FILES]
    assert _stamps(entry) == _stamps(earlier) == STAMPS
    assert [_mode(entry / name) for name in STAMPS] == [0o644, 0o644]
    assert {name: (earlier / name).read_bytes() for name in FILES} == FILES
    assert not weights_on_first_use(load_package_manifest(copy), copy)


@pytest.mark.parametrize("stamped", [True, False], ids=["stamped", "before stamps"])
def test_weights_the_packages_own_folder_holds_are_linked_in_and_never_downloaded_again(
    catalog, weights_dir, monkeypatch, stamped,
):
    """As a clone's are, which a Curio with no ``--model-weights-dir``
    downloaded there, once it is started with one. No node reads them there:
    the first use links each file into the flag's folder, downloading nothing
    and copying no byte, one with no stamp hashed once before. The package's
    folder reads as it did, for a Curio that has no other. What a start and
    the Model Catalog say of them is read from the stamps alone."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.infrastructure.fetched_weights import received
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    asked = _no_download(monkeypatch)
    copy = _add("guest", catalog)
    own = (_fetch_into if stamped else _place_by_hand)(catalog / DIR) / ENTRY
    manifest, root = load_package_manifest(copy), _revision_root(weights_dir).resolve()
    hashed = _spy_on_hashing(monkeypatch)
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}, "the weights were read in the package's own folder"
    assert weights_on_first_use(manifest, copy) == (not stamped)
    assert received(manifest, root) == (len(CONFIG) + len(WEIGHTS) if stamped else 0)
    assert hashed == []

    for _ in range(2):
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
        assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}

    assert asked.requests == []
    assert sorted(hashed) == ([] if stamped else sorted(FILES))
    entry = root / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert [os.stat(entry / name).st_ino for name in FILES] == [os.stat(own / name).st_ino for name in FILES]
    assert _stamps(entry) == _stamps(own) == STAMPS
    assert not weights_on_first_use(manifest, copy)


class _TwoDisks:
    """``os``, for which the folder *other* is on another disk than the rest,
    where no hard link leads."""

    def __init__(self, other: Path):
        self.other = other.resolve()

    def __getattr__(self, name):
        return getattr(os, name)

    def stat(self, path):
        found = os.stat(path)
        return SimpleNamespace(st_dev=found.st_dev + Path(path).is_relative_to(self.other))

    def link(self, source, target):
        raise AssertionError(f"a link was tried from one disk to another: {source} to {target}")


def test_weights_on_another_disk_than_the_flags_folder_download_into_it(catalog, weights_dir, monkeypatch):
    """The Model Catalog says so, and a start counts them as still to come,
    since no hard link leads from one disk to another. The package's folder
    keeps its own."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.domain import model_fetch
    from utk_curio.backend.app.packages.infrastructure.fetched_weights import received
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    hugging_face = _hugging_face(monkeypatch)
    copy = _add("guest", catalog)
    own = _fetch_into(catalog / DIR) / ENTRY
    monkeypatch.setattr(model_fetch, "os", _TwoDisks(catalog))
    manifest, root = load_package_manifest(copy), _revision_root(weights_dir).resolve()
    assert weights_on_first_use(manifest, copy)
    assert received(manifest, root) == 0

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert hugging_face.urls == _urls()
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}
    assert {name: (root / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert {name: (own / name).read_bytes() for name in FILES} == FILES


def test_weights_placed_with_no_stamp_are_hashed_once_and_stamped_when_they_match(catalog, weights_dir, monkeypatch):
    """Placed by hand, or by a Curio or a script before stamps: they are not
    read as in place until checked. The first use hashes each file once,
    under the model's lock, and stamps it, readable by every account;
    nothing downloads, and every later use reads the stamps alone."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _no_download(monkeypatch)
    _add("guest", catalog)
    root = _place_by_hand(_revision_root(weights_dir)).resolve()
    hashed = _spy_on_hashing(monkeypatch)
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}

    for _ in range(3):
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
        assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}

    assert sorted(hashed) == sorted(FILES), "each file is hashed once, then read by its stamp"
    entry = root / ENTRY
    assert _stamps(entry) == STAMPS
    assert [_mode(entry / name) for name in STAMPS] == [0o644, 0o644]
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES


def test_a_weight_placed_with_no_stamp_that_does_not_match_downloads_again(catalog, weights_dir, monkeypatch):
    """The file that does not match its digest downloads again; the one that
    matches is stamped where it is."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    hugging_face = _hugging_face(monkeypatch)
    _add("guest", catalog)
    root = _place_by_hand(_revision_root(weights_dir), {**FILES, "model.safetensors": WEIGHTS[::-1]}).resolve()
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}, "a file that does not match was read as in place"

    resolve_model_dirs("guest", [PACKAGE_ID])

    assert hugging_face.urls == _urls()[1:]
    entry = root / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert _stamps(entry) == STAMPS
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}


def test_a_weight_that_does_not_match_is_never_read_even_when_its_download_fails(
    client, user_and_token, catalog, monkeypatch,
):
    """Without the flag the weights are in the catalog's copy, which the
    sandbox reads. A file there that is not the one the block names goes
    before it downloads again, so a download that fails leaves nothing a
    node could read, and the run fails with that download's error: the
    sandbox is not asked."""
    user, token = user_and_token
    _add(_key(user), catalog)
    entry = _place_by_hand(catalog / DIR, {**FILES, "model.safetensors": WEIGHTS[::-1]}) / ENTRY
    _hugging_face(monkeypatch, status=401, error_code="GatedRepo")
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    body = reply.get_json()
    assert not body["output"].get("path"), body
    assert f"Curio could not download model.safetensors, a file of the weights of {PACKAGE_ID}" in body["stderr"], body
    assert f"Hugging Face refused it (HTTP 401): {REPOSITORY} is gated, or gone" in body["stderr"], body
    assert sent == []
    assert not (entry / "model.safetensors").exists()
    # config.json matched its digest: kept, and stamped.
    assert (entry / "config.json").read_bytes() == CONFIG
    assert _left_in(entry) == [".config.json.digest", ".download.lock"]


class _ScriptsHuggingFace:
    """The opener ``scripts/fetch_model_weights.py`` is handed: answers each
    request with the bytes *files* hold for its path, and fails the test on
    any other."""

    def __init__(self, files):
        self.files = dict(files)
        self.urls = []

    def open(self, request, timeout=None):
        import io
        from urllib.parse import unquote

        self.urls.append(request.full_url)
        path = unquote(request.full_url.split(f"/resolve/{REVISION}/", 1)[1])
        if path not in self.files:
            raise AssertionError(f"the script asked for {path}")
        return io.BytesIO(self.files[path])


def _run_the_script(shipped_root: Path, into: Path, files: dict) -> str:
    """What ``scripts/fetch_model_weights.py <id> --into <into>`` prints, run
    on the package under *shipped_root* with Hugging Face holding *files*."""
    import io

    spec = importlib.util.spec_from_file_location("_curio_fetch_model_weights", REPO / "scripts" / "fetch_model_weights.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    out, err = io.StringIO(), io.StringIO()
    code = script.main(
        [PACKAGE_ID, "--into", str(into)], opener=_ScriptsHuggingFace(files), environ={},
        shipped_root=shipped_root, out=out, err=err,
    )
    assert code == 0, (out.getvalue(), err.getvalue())
    return out.getvalue()


def test_the_first_use_and_the_script_stamp_each_file_alike(catalog, weights_dir, tmp_path, monkeypatch):
    """The same stamp, byte for byte and readable by every account: so the
    server reads the files the script fetched by their stamps, hashing none
    and downloading none, and the script finds in place, asking nothing,
    those the server downloaded."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _hugging_face(monkeypatch)
    _add("guest", catalog)
    resolve_model_dirs("guest", [PACKAGE_ID])
    served = _revision_root(weights_dir) / ENTRY
    shipped_root = tmp_path / "shipped"
    _write_package(shipped_root / "packages" / DIR)
    fetched = tmp_path / "fetched"

    _run_the_script(shipped_root, fetched, FILES)

    by_script = _revision_root(fetched) / ENTRY
    assert _stamps(by_script) == _stamps(served) == STAMPS
    assert [_mode(by_script / name) for name in STAMPS] == [_mode(served / name) for name in STAMPS] == [0o644, 0o644]

    monkeypatch.setenv("CURIO_MODEL_WEIGHTS_DIR", str(fetched))
    _no_download(monkeypatch)
    hashed = _spy_on_hashing(monkeypatch)
    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(_revision_root(fetched).resolve())}
    assert hashed == []

    out = _run_the_script(shipped_root, weights_dir, {})
    assert "Done: 0 fetched, 2 already here." in out, out


def test_a_folder_curio_cannot_write_holding_unstamped_weights_says_so_until_the_script_stamps_them(
    catalog, weights_dir, tmp_path, monkeypatch,
):
    """A folder mounted read-only, filled by a script before stamps: the
    weights cannot be checked and stamped there, so the run fails saying
    Curio cannot write them and naming the script, and nothing is asked of
    Hugging Face or removed. The script, run on that folder, hashes and
    stamps them, asking nothing; read-only again, the folder is read by its
    stamps."""
    import errno

    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    hugging_face = _hugging_face(monkeypatch)
    _add("guest", catalog)
    root = _place_by_hand(_revision_root(weights_dir)).resolve()
    read_only = {"on": True}
    real_open = os.open

    def open_on_a_read_only_mount(path, flags, *args, **kwargs):
        writes = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        if read_only["on"] and writes and str(path).startswith(str(weights_dir.resolve())):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS), str(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_on_a_read_only_mount)

    with left_out_files.failures() as failed:
        resolve_model_dirs("guest", [PACKAGE_ID])
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    message = failed.get(f"{PACKAGE_ID}@1", "")
    assert message.startswith(
        f"Curio could not write the weights of {PACKAGE_ID} into {root / ENTRY}: {os.strerror(errno.EROFS)}. "
    ), failed
    assert f"{SCRIPT} --into <that folder>" in message, message
    assert hugging_face.requests == []
    assert {name: (root / ENTRY / name).read_bytes() for name in FILES} == FILES

    read_only["on"] = False
    shipped_root = tmp_path / "shipped"
    _write_package(shipped_root / "packages" / DIR)
    out = _run_the_script(shipped_root, weights_dir, {})
    assert "Done: 0 fetched, 2 already here." in out, out
    assert _stamps(root / ENTRY) == STAMPS

    read_only["on"] = True
    with left_out_files.failures() as failed:
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert failed == {}
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}
    assert hugging_face.requests == []


@pytest.mark.parametrize("status, code, says, asks_for_a_token", [
    (401, "GatedRepo", f"Hugging Face refused it (HTTP 401): {REPOSITORY} is gated, or gone", True),
    (403, None, f"Hugging Face refused it (HTTP 403): {REPOSITORY} is gated, or gone", True),
    (401, "RepoNotFound", f"Hugging Face has no config.json in {REPOSITORY} at {REVISION} (HTTP 401)", False),
    (404, "EntryNotFound", f"Hugging Face has no config.json in {REPOSITORY} at {REVISION} (HTTP 404)", False),
], ids=["gated", "refused", "gone", "no such file"])
def test_a_source_that_refuses_fails_the_run_naming_it_and_the_script(
    client, user_and_token, catalog, monkeypatch, status, code, says, asks_for_a_token,
):
    """Gated or gone: the node's run fails with the download's message, which
    names the source and the script that fetches the weights ahead, with a
    token for a gated repository. The sandbox is not asked, and nothing is
    placed."""
    from utk_curio.backend.tests._support.fetched_weights import resolve_url

    user, token = user_and_token
    _add(_key(user), catalog)
    _hugging_face(monkeypatch, status=status, error_code=code)
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    body = reply.get_json()
    assert not body["output"].get("path"), body
    stderr = body["stderr"]
    assert says in stderr, stderr
    assert resolve_url(REPOSITORY, REVISION, "config.json") in stderr, stderr
    assert f"https://huggingface.co/{REPOSITORY}" in stderr and SCRIPT in stderr, stderr
    assert ("HF_TOKEN=" in stderr) is asks_for_a_token, stderr
    assert sent == []
    assert not any((catalog / DIR / ENTRY / name).exists() for name in FILES)


def test_a_source_that_refuses_fails_an_agents_run_of_the_node_with_the_downloads_reason(catalog, monkeypatch):
    """An agent's run of the node (``execution/runner.py``) fails it with the
    download's own error, as a run from the canvas does, and journals it:
    the sandbox is not asked, where it would only say the weights are not
    on this Curio."""
    from utk_curio.backend.app.execution import runner, runtime_journal
    from utk_curio.backend.tests._support.fetched_weights import resolve_url

    _add("4242", catalog)
    _hugging_face(monkeypatch, status=401, error_code="GatedRepo")
    asked = []
    spec = {"dataflow": {"edges": [], "nodes": [{
        "id": "track", "type": "curio.builtin/python-computation", "goal": "track the cars",
        "content": f'model = curio_load_model("{PACKAGE_ID}")\nreturn 1',
    }]}}

    report = runner.run_through_node(
        "4242", "p-weights", spec, "track",
        exec_fn=lambda endpoint, payload: asked.append(payload) or {
            "stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "int"},
        },
    )

    assert asked == [], "the sandbox was asked to run a node whose weights could not be downloaded"
    assert (report["ok"], report["blocker"], report["error"]) == (False, "track", "node 'track' failed"), report
    stderr = report["nodes"]["track"]["stderrTail"]
    assert f"Hugging Face refused it (HTTP 401): {REPOSITORY} is gated, or gone" in stderr, stderr
    assert resolve_url(REPOSITORY, REVISION, "config.json") in stderr and SCRIPT in stderr, stderr
    assert "HF_TOKEN=" in stderr, stderr
    record = runtime_journal.read_record("4242", "p-weights", "track")
    assert (record["status"], record["stderrTail"], record["validation"]) == ("error", stderr, True), record


def test_the_download_goes_through_the_egress_policy(catalog, monkeypatch):
    """A host that resolves to a private address is refused before any request."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    hugging_face = _hugging_face(monkeypatch)
    monkeypatch.setattr(left_out_files, "resolver", lambda host: ["169.254.169.254"])
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert hugging_face.requests == []
    assert "non-public address" in message, message


def test_a_run_the_check_refuses_gives_the_host_and_the_reason_and_the_log_has_the_address(
    client, user_and_token, catalog, monkeypatch, caplog,
):
    """A node's first use whose download's host resolves to an address the
    address check refuses fails the run with the download's message, which
    gives the host and the policy's reason, and so does the entry the run
    adds to the monitor's error log; the server's log has the address. The
    sandbox is not asked."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.monitor import errors as monitor_errors

    address = "10.213.17.43"

    def _lookup(host):
        if host == "huggingface.co":
            return [address]
        raise OSError(f"unknown host {host}")

    caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
    user, token = user_and_token
    _add(_key(user), catalog)
    hugging_face = _hugging_face(monkeypatch)
    monkeypatch.setattr(left_out_files, "resolver", _lookup)
    sent = _capture_sandbox(monkeypatch)
    monitor_errors.reset()

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    stderr = reply.get_json()["stderr"]
    logged = [entry for entry in monitor_errors.snapshot()["errors"] if entry["source"] == "node"]
    assert address not in stderr, stderr
    assert logged and not any(address in json.dumps(entry) for entry in logged), logged
    assert "host 'huggingface.co' resolves to a non-public address" in stderr, stderr
    assert any("host 'huggingface.co' resolves to a non-public address" in entry["detail"] for entry in logged), logged
    assert any(
        "huggingface.co" in record.getMessage() and address in record.getMessage() for record in caplog.records
    ), [record.getMessage() for record in caplog.records]
    assert (hugging_face.requests, sent) == ([], [])


def test_a_file_bigger_than_the_model_is_refused(catalog, monkeypatch):
    """Each file is bounded by the model's sizeBytes: the block lists no size
    of its own for each."""
    _hugging_face(monkeypatch, files={**FILES, "model.safetensors": WEIGHTS * 2})
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert f"over the {len(CONFIG) + len(WEIGHTS)}-byte bound" in message, message
    assert not (catalog / DIR / ENTRY / "model.safetensors").exists()


def test_a_failure_names_the_folder_to_fetch_into_as_a_shell_reads_it(catalog, weights_dir, monkeypatch):
    """In quotes when its path holds a space, as a home folder's may."""
    _hugging_face(monkeypatch, status=503)
    _add("guest", catalog)
    assert f"python {SCRIPT} --into {weights_dir.resolve()}" in _failed_first_use(catalog)

    spaced = weights_dir / "Ana Silva" / "model-weights"
    monkeypatch.setenv("CURIO_MODEL_WEIGHTS_DIR", str(spaced))
    assert f'python {SCRIPT} --into "{spaced.resolve()}"' in _failed_first_use(catalog)


def test_a_folder_curio_cannot_write_says_so_and_names_the_script_with_into(catalog, tmp_curio, monkeypatch):
    """With nowhere to put the weights, the node's run says where it could
    not write, to start Curio with --model-weights-dir naming a folder it can
    write, and the script that fetches them there ahead. Nothing is asked of
    Hugging Face."""
    hugging_face = _hugging_face(monkeypatch)
    blocked = tmp_curio / "a-file"
    blocked.write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("CURIO_MODEL_WEIGHTS_DIR", str(blocked / "model-weights"))
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert message.startswith(
        f"Curio could not write the weights of {PACKAGE_ID} into "
        f"{_revision_root(blocked.resolve() / 'model-weights') / ENTRY}: "
    ), message
    assert "Start Curio with --model-weights-dir naming a folder it can write" in message, message
    assert f"{SCRIPT} --into <that folder>" in message, message
    assert hugging_face.requests == []


def _capture_sandbox(monkeypatch) -> list:
    """The backend's calls to the sandbox, recorded instead of made."""
    from utk_curio.backend.app.execution import node_exec

    sent = []

    class Reply:
        status_code = 200

        def json(self):
            return {"stdout": [], "stderr": "", "output": {"path": "", "dataType": "str"}}

    monkeypatch.setattr(
        node_exec, "sandbox_request", lambda method, path, **kw: sent.append(json.loads(kw["data"])) or Reply()
    )
    return sent


def _play(client, token):
    return client.post("/processPythonCode", headers={"Authorization": f"Bearer {token}"}, json={
        "code": f'model = curio_load_model("{PACKAGE_ID}")\nreturn 1',
        "nodeType": "PYTHON_COMPUTATION",
        "input": "",
    })


def test_a_run_sends_the_weights_folder_beside_the_models_folder(client, user_and_token, catalog, weights_dir,
                                                                 monkeypatch):
    user, token = user_and_token
    _add(_key(user), catalog)
    root = _fetch_into(_revision_root(weights_dir))
    _no_download(monkeypatch)
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    assert sent[0]["models"] == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert sent[0]["model_weights"] == {PACKAGE_ID: str(root.resolve())}


def test_a_nodes_first_run_downloads_the_weights_once_before_the_sandbox_runs_it(
    client, user_and_token, catalog, weights_dir, monkeypatch,
):
    """The download is the backend's, before it asks the sandbox to run the
    node: the sandbox has been asked nothing while a byte of it is asked for,
    so the node's time limit, which the sandbox keeps, starts after it. The
    run then reads the weights in place, and so does the next, which asks
    Hugging Face for nothing."""
    user, token = user_and_token
    _add(_key(user), catalog)
    sent = _capture_sandbox(monkeypatch)
    asked_while_downloading = []
    hugging_face = _hugging_face(monkeypatch, before=lambda _url: asked_while_downloading.append(len(sent)))

    for _ in range(2):
        reply = _play(client, token)
        assert reply.status_code == 200, reply.get_data(as_text=True)

    assert hugging_face.urls == _urls()
    assert asked_while_downloading == [0, 0, 0]
    root = _revision_root(weights_dir).resolve()
    assert len(sent) == 2
    for body in sent:
        assert body["models"] == {PACKAGE_ID: str((catalog / DIR).resolve())}
        assert body["model_weights"] == {PACKAGE_ID: str(root)}
    assert {name: (root / ENTRY / name).read_bytes() for name in FILES} == FILES


def test_a_run_without_the_flag_downloads_into_the_catalogs_copy_and_sends_no_weights_folder(
    client, user_and_token, catalog, monkeypatch,
):
    user, token = user_and_token
    _add(_key(user), catalog)
    hugging_face = _hugging_face(monkeypatch)
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    assert hugging_face.urls == _urls()
    assert sent[0]["models"] == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert "model_weights" not in sent[0]
    assert {name: (catalog / DIR / ENTRY / name).read_bytes() for name in FILES} == FILES


# ---------------------------------------------------------------------------
# The Model Catalog's listing
# ---------------------------------------------------------------------------

def _catalog_row(client, token) -> dict:
    resp = client.get("/api/packages/catalog?kind=model", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {row["dirName"]: row for row in resp.get_json()["packages"]}[DIR]


def test_the_listing_says_the_weights_download_on_first_use_until_they_are_here(
    client, user_and_token, catalog, monkeypatch,
):
    """As it says of a pip install's left-out weights, with nothing
    downloaded to say so."""
    token = user_and_token[1]
    _no_download(monkeypatch)

    row = _catalog_row(client, token)
    assert (row["model"]["type"], row["model"]["fetch"]) == ("concept-segmentation", FETCH)
    assert row["model"]["downloadsOnFirstUse"] is True
    assert "weightsNotFetched" not in row["model"]

    _fetch_into(catalog / DIR)
    assert _catalog_row(client, token)["model"]["downloadsOnFirstUse"] is False


def test_an_accounts_own_package_whose_fetch_the_catalog_does_not_ship_never_downloads(catalog, monkeypatch):
    """A download trusts a shipped manifest's fetch alone: a package of the
    account's own that names one, which the catalog does not hold, resolves
    with no weights, its node says they are not here, and its listing does
    not say they download."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _no_download(monkeypatch)
    own = _write_package(catalog.parent / "own" / "model.test.own@1", _manifest(id="model.test.own"))
    install_package_from_directory("guest", own)
    copy = package_dir("guest", "model.test.own@1")

    resolved = resolve_model_dirs("guest", ["model.test.own"])
    assert {key: Path(value).resolve() for key, value in resolved.items()} == {"model.test.own": copy.resolve()}
    assert resolve_model_weights("guest", ["model.test.own"]) == {}
    assert not weights_on_first_use(load_package_manifest(copy), copy)
    assert not (copy / "models").exists()


# ---------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------

def _regen_integrity_script():
    spec = importlib.util.spec_from_file_location("_curio_regen_integrity", REPO / "scripts" / "regen_integrity.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_integrity_leaves_a_fetched_packages_weights_out(catalog, capsys):
    """``scripts/regen_integrity.py``, the installer's map and the check of a
    package against its map all leave the fetched entry folder out, while a
    package's other files under ``models/`` stay named."""
    from utk_curio.backend.app.packages.application import seeding
    from utk_curio.backend.app.packages.repositories.archive import _build_integrity, integrity_mismatch

    package = catalog / DIR
    (package / "models").mkdir()
    (package / "models" / "LICENSE.txt").write_text("Acme's terms.\n", encoding="utf-8")
    _fetch_into(package)

    assert _regen_integrity_script()._regen_one(package) == 0
    listed = json.loads((package / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    assert sorted(listed) == ["manifest.json", "models/LICENSE.txt", SOURCE], listed
    assert _build_integrity(package) == listed
    assert integrity_mismatch(package) is None
    assert seeding._package_is_healthy(package)
    capsys.readouterr()


# ---------------------------------------------------------------------------
# Export, Publish and Save as package node refuse it
# ---------------------------------------------------------------------------

def _refused(raised, refused: str) -> None:
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    assert isinstance(raised.value, PackageServiceError) and raised.value.status == 409, raised.value
    message = str(raised.value)
    assert message.startswith(f"{refused}: its weights come from Acme under their terms"), message
    assert "2 GiB" in message and "Each Curio downloads them the first time a node runs the model." in message, message


def test_export_refuses_it_from_the_account_and_from_the_catalog_saying_why(catalog):
    """Even with its weights at hand, in the catalog's folder: nothing is
    zipped."""
    from utk_curio.backend.app.packages.application.store_install import (
        archive_file_for_download,
        export_package_archive,
    )
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    _fetch_into(catalog / DIR)
    _add("guest", catalog)

    with pytest.raises(PackageServiceError) as raised:
        export_package_archive("guest", DIR)
    _refused(raised, f"{NAME} cannot be exported")
    # The catalog page's Export of a row the account never added.
    with pytest.raises(PackageServiceError) as raised:
        archive_file_for_download("7", DIR)
    _refused(raised, f"{NAME} cannot be exported")


def test_export_through_the_route_answers_409_saying_why(client, user_and_token, catalog):
    user, token = user_and_token
    _add(_key(user), catalog)

    resp = client.get(f"/api/packages/{DIR}/archive", headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert f"{NAME} cannot be exported" in resp.get_data(as_text=True)


def test_publish_refuses_it_saying_why(catalog):
    from utk_curio.backend.app.packages.application.publishing import publish_installed_to_catalog
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    _add("guest", catalog)

    with pytest.raises(PackageServiceError) as raised:
        publish_installed_to_catalog("guest", DIR, replace=True)
    _refused(raised, f"{NAME} cannot be published")


def test_save_as_package_node_refuses_a_node_that_loads_it(catalog):
    """A node that loads it would make a model package of its own, copying
    its weights: refused, saying why."""
    from utk_curio.backend.app.packages.application.factory_install import model_source_for_draft
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    _add("guest", catalog)
    _fetch_into(catalog / DIR)
    draft = {
        "manifest": {"id": "curio.canvas.draft.finder", "templates": [{"id": "finder"}]},
        "sources": {"finder": {"code": f'model = curio_load_model("{PACKAGE_ID}")\nreturn input_0'}},
    }

    with pytest.raises(PackageServiceError) as raised:
        model_source_for_draft("guest", draft, None)
    _refused(raised, f"A node that loads {NAME} cannot be saved as a package")


# ---------------------------------------------------------------------------
# What ships
# ---------------------------------------------------------------------------

def test_no_shipped_package_keeps_a_folder_under_models_but_a_fetched_entry():
    """``.gitignore``, ``docker/Dockerfile.dockerignore`` and ``MANIFEST.in``
    leave out every folder directly under a package's ``models/``, the entry a
    fetch fills.
    So weights that ship in git are files there, never a folder."""
    from utk_curio import shipped

    wrong = []
    for folder in sorted(shipped.path("packages").glob("*/models/*")):
        if not folder.is_dir():
            continue
        package = folder.parents[1]
        model = json.loads((package / "manifest.json").read_text(encoding="utf-8")).get("model") or {}
        if model.get("fetch") is None or model.get("entry") != f"models/{folder.name}":
            wrong.append(folder.relative_to(package.parent).as_posix())
    assert not wrong, wrong


def test_the_sdist_leaves_a_fetched_entry_out_and_keeps_shipped_weights(monkeypatch):
    """``MANIFEST.in``'s rules, applied as setuptools applies them: the files
    of a folder under ``models/`` stay out of the sdist, and so of the wheel,
    while a weight beside them and the package's manifest ship."""
    from setuptools._distutils.filelist import FileList

    monkeypatch.chdir(REPO)
    fetched = [
        f"packages/{DIR}/{ENTRY}/{name}" for name in ("config.json", "model.safetensors", *STAMPS, ".download.lock")
    ]
    kept = [f"packages/{DIR}/manifest.json", "packages/model.test.shipped@1/models/w.onnx"]
    files = FileList()
    files.set_allfiles(sorted(fetched + kept))
    for line in (REPO / "MANIFEST.in").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            files.process_template_line(line)
    assert sorted(files.files) == sorted(kept)

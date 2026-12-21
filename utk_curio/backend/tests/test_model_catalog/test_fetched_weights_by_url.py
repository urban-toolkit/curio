"""Model packages whose ``fetch`` names a URL for each file, downloaded the first time a node needs them.

The URL form of a model block's ``fetch`` (``packages/domain/model_fetch.py``)
names each file's name, the URL it downloads from, its size and its sha256,
and no repository: the weights of a torch model, as figshare serves
Tile2Net's. Curio downloads them as it downloads a Hugging Face form's
(``packages/infrastructure/fetched_weights.py``, ``test_fetched_weights.py``):
through the egress policy, which checks every hop, each file bounded by its
own size and checked by its size, then its digest, before it is placed where
a node reads it. Only a package Curio ships may name one.

- A first use: through the host's redirect, with no header, each file
  checked, stamped and placed; under ``--model-weights-dir`` in the folder of
  the block's key, a digest of its files, so a block with one digest changed
  gets a folder of its own and links the file it shares.
- What a first use refuses, placing nothing: other bytes of the right size, a
  longer file (before its body when it says so, else at the chunk that
  passes its size), a shorter one, a hop whose host resolves to an address
  that is not public, a sixth redirect, and a refusal of the host, whose
  words name the host and the status alone. A cut download goes on from its
  partial file.
- An account's own package that names one is refused as it is added: by the
  upload, by Save and install, and by a build's promotion. Add and Update of
  the shipped one work, and the catalog's writer refuses any ``fetch``.
- The Model Catalog's listing under ``--model-weights-dir``, /monitor's
  probe, the 2 GiB ceiling, the one reading of a URL, and SAM 3's block.

No test opens a socket: ``FakeFileHost`` stands in for the hosts
(``_support/fetched_weights.py``). The package is made in each test's own
folder, never in ``packages/``. The code under test is imported inside each
test.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import stat
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.fetched_weights import (
    DOWNLOADS,
    FakeFileHost,
    file_url,
    signed_url,
    url_fetch,
)

PACKAGE_ID = "model.test.sidewalks"
DIR = f"{PACKAGE_ID}@1"
NAME = "Sidewalk finder"
ENTRY = "models/sidewalks"
SOURCE = "sources/find.py"
NETWORK = bytes(range(256)) * 24
BACKBONE = bytes(range(255, -1, -1)) * 8
#: The files the block names, in its order.
FILES = {"network.pth": NETWORK, "backbone.pth": BACKBONE}
#: The host each URL the block names is on.
HOST = "downloads.example.org"
SCRIPT = f"scripts/fetch_model_weights.py {PACKAGE_ID}"
#: The stamp each placed file gets beside it, and what it holds.
STAMPS = {f".{name}.digest": f"sha256 {hashlib.sha256(data).hexdigest()}\n" for name, data in FILES.items()}
#: A Hugging Face form of the same model, for what reads both forms.
HF_FETCH = {
    "huggingface": "acme/sidewalks", "revision": "3c879f39826c281e95690f02c7821c4de09afae7",
    "files": [{"path": "network.pth", "sha256": hashlib.sha256(NETWORK).hexdigest()}],
}


def _model(files: dict | None = None, **change) -> dict:
    """The test package's model block, its ``fetch`` naming a URL for each of
    *files*, FILES by default, its ``sizeBytes`` their sum; a None in
    *change* removes a key."""
    files = FILES if files is None else files
    block = {
        "type": "sidewalk-segmentation", "runtime": "torch", "entry": ENTRY, "labels": [],
        "license": "The authors' terms", "publisher": "The authors",
        "sizeBytes": sum(len(data) for data in files.values()), "fetch": url_fetch(files),
    }
    for key, value in change.items():
        if value is None:
            block.pop(key, None)
        else:
            block[key] = value
    return block


def _manifest(files: dict | None = None, **top) -> dict:
    raw = {
        "id": PACKAGE_ID, "version": "1.0.0", "name": NAME, "publisher": "Test", "license": "MIT",
        "compatibility": {"major": 1}, "kind": "model",
        "templates": [{
            "id": "find", "label": "Find", "category": "computation", "engine": "python", "editor": "code",
            "source": SOURCE, "inputPorts": [], "outputPorts": [{"types": ["DATAFRAME"]}],
        }],
        "model": _model(files),
    }
    raw.update(top)
    return raw


CODE = f'model = curio_load_model("{PACKAGE_ID}")\nreturn input_0\n'


def _write_package(folder: Path, manifest: dict | None = None) -> Path:
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest or _manifest()), encoding="utf-8")
    (folder / "sources").mkdir(exist_ok=True)
    (folder / SOURCE).write_text(CODE, encoding="utf-8")
    refresh_package_integrity(folder)
    return folder


def _archive(manifest: dict | None = None) -> bytes:
    """The test package as a ``.curio.zip`` of an account's own: its manifest
    and its node's source, and no weights."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest or _manifest()))
        archive.writestr(SOURCE, CODE)
    return buffer.getvalue()


def _key_of(files: dict) -> str:
    """The folder key of a block naming *files* by their URLs: the SHA-1 of
    one line per file, in the order of their names,
    ``<name>\\t<size>\\t<sha256>\\n``."""
    lines = "".join(
        f"{name}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\n" for name, data in sorted(files.items())
    )
    return hashlib.sha1(lines.encode("utf-8"), usedforsecurity=False).hexdigest()


def _fetch_into(root: Path) -> Path:
    """The weights under *root* as ``scripts/fetch_model_weights.py`` leaves
    them, each stamped with its digest."""
    from utk_curio.backend.app.packages.domain.model_fetch import parse_fetch, write_stamp

    entry = root / ENTRY
    entry.mkdir(parents=True, exist_ok=True)
    for item in parse_fetch(url_fetch(FILES)).files:
        (entry / item.path).write_bytes(FILES[item.path])
        write_stamp(entry / item.path, item)
    return root


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _stamps(entry: Path) -> dict:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(entry.glob(".*.digest"))}


def _left_in(entry: Path) -> list[str]:
    """The names in *entry* that are not the files the block names: the
    download's lock, the stamps, and anything a download left."""
    return sorted(path.name for path in entry.iterdir() if path.name not in FILES)


def _add(user_key: str, catalog: Path) -> Path:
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


def _host(monkeypatch, files: dict | None = None, **kwargs) -> FakeFileHost:
    """The hosts the block's URLs are on, serving *files*, FILES by default."""
    return FakeFileHost(FILES if files is None else files, **kwargs).serve(monkeypatch)


def _no_download(monkeypatch) -> FakeFileHost:
    """Hosts that fail the test they are asked anything in."""
    return _host(monkeypatch, fail=AssertionError("a host was asked for a file"))


def _urls(*names: str) -> list[str]:
    """What a first use asks for each file, *names* or every one: the URL the
    block names, then the one it redirects to."""
    return [url for name in (names or FILES) for url in (file_url(name), signed_url(name))]


def _ranges(host: FakeFileHost) -> list:
    return [request.headers.get("Range") for request in host.requests]


def _failed_first_use(catalog: Path) -> str:
    """The message a first use that fails leaves for the node's run; the
    model still resolves to the catalog's copy, with no weights."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    with left_out_files.failures() as failed:
        assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
        assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert list(failed) == [DIR], failed
    return failed[DIR]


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


def _nothing_placed(catalog: Path) -> None:
    """No file the block names, no stamp and no partial file: only the
    download's lock."""
    entry = catalog / DIR / ENTRY
    assert _left_in(entry) == [".download.lock"], "a file that does not match, its stamp, or a partial file, was left"
    assert not any((entry / name).exists() for name in FILES)


# ---------------------------------------------------------------------------
# The first use
# ---------------------------------------------------------------------------

def test_a_first_use_downloads_each_file_from_its_url_through_the_hosts_redirect(catalog, monkeypatch):
    """Each file from the URL the block names, through the redirect its host
    answers with, each hop looked up by the egress policy, with no token or
    header, waiting at most the idle timeout for each answer; each file
    checked, readable by every account and stamped. The next resolve reads
    them in place."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    host = _host(monkeypatch)
    copy = _add("guest", catalog)

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}

    assert host.urls == _urls()
    assert [request.headers for request in host.requests] == [{}] * 4, "a token or a header was sent"
    assert {request.timeout_s for request in host.requests} == {left_out_files.IDLE_TIMEOUT_S}
    assert set(host.hosts) == {HOST, "storage.example.net"}, host.hosts
    entry = catalog / DIR / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert [_mode(entry / name) for name in FILES] == [0o644, 0o644]
    assert _stamps(entry) == STAMPS
    assert _left_in(entry) == sorted([".download.lock", *STAMPS])
    assert not (copy / "models").exists()

    assert resolve_model_dirs("guest", [PACKAGE_ID]) == {PACKAGE_ID: str((catalog / DIR).resolve())}
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}
    assert len(host.requests) == 4


def test_with_the_flag_the_files_land_in_the_folder_of_the_blocks_key(catalog, weights_dir, monkeypatch):
    """``<dir>/<package id>@<major>/<key>/<entry>``, the key being the digest
    of the files the block names, 40 hexadecimal digits as a revision is:
    the run reads them there in place, and nothing is copied into the
    catalog's copy or the account's."""
    from utk_curio.backend.app.packages.application.model_packages import weights_on_first_use
    from utk_curio.backend.app.packages.domain.model_fetch import is_commit
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    copy = _add("guest", catalog)
    manifest = load_package_manifest(copy)
    key = _key_of(FILES)
    assert manifest.model.fetch.key == key and is_commit(key)
    assert weights_on_first_use(manifest, copy)
    _host(monkeypatch)

    resolve_model_dirs("guest", [PACKAGE_ID])

    root = (weights_dir / DIR / key).resolve()
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(root)}
    assert {name: (root / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert _stamps(root / ENTRY) == STAMPS
    assert [path.name for path in (weights_dir / DIR).iterdir()] == [key]
    assert not weights_on_first_use(manifest, copy)
    assert not (catalog / DIR / "models").exists() and not (copy / "models").exists()


def test_a_block_with_one_digest_changed_gets_a_folder_of_its_own_and_links_the_file_it_shares(
    catalog, weights_dir, monkeypatch,
):
    """The package's next version names other bytes for one file: its key
    changes, so a stack that runs this version and one that runs the next,
    sharing the flag's folder, each keep their files. Its first use
    downloads the file that changed, and only that one; the other is linked
    from the first key's folder, which keeps its files."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs, resolve_model_weights

    _add("guest", catalog)
    _host(monkeypatch)
    resolve_model_dirs("guest", [PACKAGE_ID])
    first = (weights_dir / DIR / _key_of(FILES)).resolve()
    changed = {**FILES, "network.pth": bytes((byte + 1) % 256 for byte in NETWORK)}

    _write_package(catalog / DIR, _manifest(changed))
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {}, "the old weights were read as the new block's"
    host = _host(monkeypatch, files=changed)
    resolve_model_dirs("guest", [PACKAGE_ID])

    assert host.urls == _urls("network.pth")
    second = (weights_dir / DIR / _key_of(changed)).resolve()
    assert second != first
    assert resolve_model_weights("guest", [PACKAGE_ID]) == {PACKAGE_ID: str(second)}
    assert {name: (second / ENTRY / name).read_bytes() for name in changed} == changed
    assert os.stat(second / ENTRY / "backbone.pth").st_ino == os.stat(first / ENTRY / "backbone.pth").st_ino
    assert {name: (first / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert _stamps(first / ENTRY) == STAMPS


# ---------------------------------------------------------------------------
# What a first use refuses
# ---------------------------------------------------------------------------

def test_other_bytes_of_the_right_size_are_refused_and_nothing_is_placed(catalog, monkeypatch):
    """The message names the file, the host, both digests and the script,
    and neither Hugging Face nor a token."""
    tampered = NETWORK[:-1] + b"X"
    _host(monkeypatch, files={**FILES, "network.pth": tampered})
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert message.startswith(f"Curio could not download network.pth, a file of the weights of {PACKAGE_ID}, "
                              f"from {file_url('network.pth')}: the file {HOST} sent"), message
    expected = hashlib.sha256(NETWORK).hexdigest()
    assert f"sha256 {hashlib.sha256(tampered).hexdigest()}" in message and f"sha256 {expected}" in message, message
    assert "so it was not placed" in message and SCRIPT in message, message
    assert "Hugging Face" not in message and "HF_TOKEN" not in message, message
    _nothing_placed(catalog)


def test_a_longer_file_that_says_so_is_refused_before_a_byte_of_its_body(catalog, monkeypatch):
    """Its ``Content-Length`` passes the size the block names, which bounds
    its download: no byte of the body is read."""
    host = _host(monkeypatch, files={**FILES, "network.pth": NETWORK + b"more"})
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert f"the response declares {len(NETWORK) + 4} bytes, over the {len(NETWORK)}-byte bound" in message, message
    assert host.read == [], "a byte of the body was read"
    _nothing_placed(catalog)


def test_a_longer_file_that_does_not_say_so_is_refused_at_the_chunk_that_passes_its_size(catalog, monkeypatch):
    """With no ``Content-Length``, the bytes stream until the chunk that would
    pass the size the block names, which is refused; what came is not kept
    to go on from."""
    host = _host(monkeypatch, files={**FILES, "network.pth": NETWORK + b"more"}, no_length=True, chunk_size=1024)
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert f"exceeded the {len(NETWORK)}-byte bound while streaming" in message, message
    assert host.read == [signed_url("network.pth")]
    _nothing_placed(catalog)


def test_a_shorter_file_is_refused_naming_both_sizes(catalog, monkeypatch):
    """A body that ends cleanly before the size the block names."""
    short = NETWORK[:-100]
    _host(monkeypatch, files={**FILES, "network.pth": short})
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert (f"the file {HOST} sent is {len(short):,} bytes, not the {len(NETWORK):,} bytes the package's "
            "manifest names, so it was not placed") in message, message
    _nothing_placed(catalog)


def test_a_cut_download_goes_on_from_its_partial_file_asking_the_blocks_url_again(catalog, monkeypatch):
    """The connection drops halfway through a file: what came is kept in its
    partial file, which no node reads, and the next first use asks the URL
    the block names for the rest alone, and the host it redirects to, a URL
    signed anew. The file it places is the whole file, checked by its size
    and its digest, and stamped."""
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    _host(monkeypatch, cut=OSError("Connection reset by peer"), cut_only=("network.pth",))
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert "Connection reset by peer" in message and SCRIPT in message, message
    entry = catalog / DIR / ENTRY
    half = len(NETWORK) // 2
    assert (entry / ".network.pth.download.part").read_bytes() == NETWORK[:half]
    assert not (entry / "network.pth").exists()

    host = _host(monkeypatch)
    resolve_model_dirs("guest", [PACKAGE_ID])

    assert host.urls == _urls()
    assert _ranges(host) == [f"bytes={half}-", f"bytes={half}-", None, None], "the next use did not go on from it"
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert _stamps(entry) == STAMPS
    assert _left_in(entry) == sorted([".download.lock", *STAMPS])


@pytest.mark.parametrize("address", ["10.0.0.7", "127.0.0.1", "169.254.169.254", "::1", "fd00::1", "100.64.0.1"])
def test_a_redirect_to_a_host_that_resolves_to_an_address_that_is_not_public_is_never_asked(
    client, user_and_token, catalog, monkeypatch, caplog, address,
):
    """The URL the block names is on a public host, which redirects to one
    that resolves to *address*: the node's run fails before any request
    reaches it, with words that give the host and the policy's reason, never
    the address, which the server's log has. Nothing is placed, and the
    sandbox is not asked."""
    caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
    user, token = user_and_token
    _add(_key(user), catalog)
    host = _host(monkeypatch, addresses={"storage.example.net": [address]})
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    stderr = reply.get_json()["stderr"]
    assert host.urls == [file_url("network.pth")], "a request reached the host the policy refuses"
    assert "host 'storage.example.net' resolves to a non-public address" in stderr, stderr
    assert address not in stderr, stderr
    assert any(
        "storage.example.net" in record.getMessage() and address in record.getMessage() for record in caplog.records
    ), [record.getMessage() for record in caplog.records]
    assert sent == []
    entry = catalog / DIR / ENTRY
    assert not any((entry / name).exists() for name in FILES)
    assert not list(entry.glob(".*.download.part"))


def test_a_sixth_redirect_is_refused_and_five_are_followed(catalog, monkeypatch):
    from utk_curio.backend.app.common.egress_policy import MAX_REDIRECTS
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    host = _host(monkeypatch, redirects=MAX_REDIRECTS + 1)
    _add("guest", catalog)

    message = _failed_first_use(catalog)

    assert f"more than {MAX_REDIRECTS} redirects" in message, message
    assert len(host.requests) == MAX_REDIRECTS + 1 and signed_url("network.pth") not in host.urls, host.urls
    _nothing_placed(catalog)

    host = _host(monkeypatch, redirects=MAX_REDIRECTS)
    resolve_model_dirs("guest", [PACKAGE_ID])

    hops = [f"{DOWNLOADS}/hop/{number}/network.pth" for number in range(1, MAX_REDIRECTS)]
    assert host.urls[:MAX_REDIRECTS + 1] == [file_url("network.pth"), *hops, signed_url("network.pth")]
    entry = catalog / DIR / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_a_refusal_of_the_host_names_it_and_its_status_and_never_hugging_face_or_a_token(
    client, user_and_token, catalog, monkeypatch, status,
):
    """A URL the block names is a file of its host's, which asks for no
    token: the node's run fails with the host and the status, naming the
    script that fetches the weights ahead with no token. The sandbox is not
    asked, and nothing is placed."""
    user, token = user_and_token
    _add(_key(user), catalog)
    _host(monkeypatch, status=status)
    sent = _capture_sandbox(monkeypatch)

    reply = _play(client, token)

    assert reply.status_code == 200, reply.get_data(as_text=True)
    stderr = reply.get_json()["stderr"]
    assert f"from {file_url('network.pth')}: {HOST} answered HTTP {status}." in stderr, stderr
    assert "the URL its manifest names for each file" in stderr and f"with: python {SCRIPT}" in stderr, stderr
    assert "Hugging Face" not in stderr and "HF_TOKEN" not in stderr, stderr
    assert sent == []
    assert not any((catalog / DIR / ENTRY / name).exists() for name in FILES)


# ---------------------------------------------------------------------------
# Only a package Curio ships names a URL
# ---------------------------------------------------------------------------

def _refusal() -> str:
    from utk_curio.backend.app.packages.application.store_install import FETCH_BY_URL_REFUSED

    return FETCH_BY_URL_REFUSED.format(name=NAME)


def test_an_accounts_own_package_that_names_urls_is_refused_by_the_upload(client, user_and_token, catalog):
    from utk_curio.backend.app.packages.repositories.store import package_dir

    user, token = user_and_token

    resp = client.post(
        "/api/packages/upload?replace=true",
        data={"file": (io.BytesIO(_archive()), "sidewalks.curio.zip")},
        headers={"Authorization": f"Bearer {token}"},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert resp.get_json()["error"] == _refusal()
    assert not package_dir(_key(user), DIR).exists()


def test_an_accounts_own_package_that_names_urls_is_refused_by_save_and_install(client, user_and_token, catalog):
    """A draft whose manifest is a model package's, its block naming URLs:
    it builds, and its install refuses it."""
    from utk_curio.backend.app.packages.repositories.store import package_dir

    user, token = user_and_token
    draft = {"manifest": _manifest(), "sources": {"find": {"filename": "find.py", "code": CODE}}}

    resp = client.post("/api/packages/factory/install", json=draft, headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert resp.get_json()["error"] == _refusal()
    assert not package_dir(_key(user), DIR).exists()


def test_an_accounts_own_package_that_names_urls_is_refused_by_a_builds_promotion(tmp_curio):
    from utk_curio.backend.app.packages.builder.promotion import PromotionError, promote
    from utk_curio.backend.app.packages.repositories import staging
    from utk_curio.backend.app.packages.repositories.store import package_dir

    digest = staging.stage_artifact("guest", _archive())

    with pytest.raises(PromotionError) as raised:
        promote("guest", target=DIR, artifact_digest=digest)

    assert raised.value.status == 422 and _refusal() in str(raised.value), raised.value
    assert not package_dir("guest", DIR).exists()


def test_add_and_update_of_the_shipped_package_work(catalog, monkeypatch):
    """The Model Catalog's Add copies the catalog's package, and its Update
    copies the catalog's next version over it, each naming its URLs."""
    from utk_curio.backend.app.packages.application.store_install import install_from_catalog, install_to_store
    from utk_curio.backend.app.packages.repositories.store import package_dir

    _no_download(monkeypatch)

    install_to_store("guest", DIR)

    copy = package_dir("guest", DIR)
    assert json.loads((copy / "manifest.json").read_text(encoding="utf-8"))["model"]["fetch"] == url_fetch(FILES)

    _write_package(catalog / DIR, _manifest(version="1.1.0"))
    result, _brought = install_from_catalog("guest", DIR, replace=True)

    assert result.replaced_existing and result.manifest.version == "1.1.0"
    assert json.loads((copy / "manifest.json").read_text(encoding="utf-8"))["version"] == "1.1.0"


@pytest.mark.parametrize("fetch", [url_fetch(FILES), HF_FETCH], ids=["by its urls", "from hugging face"])
def test_the_catalogs_writer_refuses_a_package_whose_fetch_names_its_weights(tmp_curio, fetch):
    """A download on first use trusts the catalog's copy of a fetch: only the
    packages Curio ships name one, so the writer refuses either form, and
    nothing lands in the catalog."""
    from utk_curio.backend.app.packages.repositories.archive import InstallerError
    from utk_curio.backend.app.packages.repositories.catalog_dir import (
        FETCH_REFUSED,
        publish_package_archive_to_catalog_dir,
    )

    size = sum(item.get("size", 0) for item in fetch["files"]) or len(NETWORK)
    archive = _archive(_manifest(model=_model(fetch=fetch, sizeBytes=size)))
    published = tmp_curio / "published"

    with pytest.raises(InstallerError, match=re.escape(FETCH_REFUSED.format(name=NAME))):
        publish_package_archive_to_catalog_dir(archive, published, replace=True)

    assert not (published / DIR).exists()


# ---------------------------------------------------------------------------
# The listing, /monitor's probe, the ceiling and the URLs
# ---------------------------------------------------------------------------

def _catalog_row(client, token) -> dict:
    resp = client.get("/api/packages/catalog?kind=model", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {row["dirName"]: row for row in resp.get_json()["packages"]}[DIR]


def test_the_listing_under_the_flag_says_the_weights_download_on_first_use_until_they_are_here(
    client, user_and_token, catalog, weights_dir, monkeypatch,
):
    """With nothing downloaded to say so: the row reads the folder of the
    block's key."""
    token = user_and_token[1]
    _no_download(monkeypatch)

    row = _catalog_row(client, token)
    assert (row["model"]["runtime"], row["model"]["fetch"]) == ("torch", url_fetch(FILES))
    assert row["model"]["downloadsOnFirstUse"] is True

    _fetch_into(weights_dir / DIR / _key_of(FILES))
    assert _catalog_row(client, token)["model"]["downloadsOnFirstUse"] is False


def test_the_monitors_probe_asks_hugging_face_never_a_url_a_manifest_names(tmp_path, monkeypatch):
    """/monitor's status row asks Hugging Face for a file of the first
    shipped package whose fetch reads from it, past one whose files each name
    a URL of their own; with only the latter, it asks nothing."""
    from utk_curio.backend.app.packages.application import model_packages
    from utk_curio.backend.app.packages.domain.model_fetch import parse_fetch, source_url

    packages = tmp_path / "packages"
    by_url = _write_package(packages / "model.test.by-url@1", _manifest(id="model.test.by-url"))
    monkeypatch.setattr(model_packages, "shipped_folders", SimpleNamespace(path=lambda *_args: packages))
    # Not vacuous: the first package is a model package whose fetch names URLs.
    assert model_packages._model_manifest(by_url).model.fetch.by_url

    assert model_packages.fetched_weights_probe_url() is None

    hugging_face = _manifest(id="model.test.hugging-face", model=_model(fetch=HF_FETCH, sizeBytes=len(NETWORK)))
    _write_package(packages / "model.test.hugging-face@1", hugging_face)

    probe = model_packages.fetched_weights_probe_url()
    assert probe == source_url(parse_fetch(HF_FETCH), "network.pth")
    assert probe.startswith("https://huggingface.co/acme/sidewalks/resolve/")


def test_the_url_forms_ceiling_is_the_discovery_catalogs():
    """2 GiB: the most the files a block names by their URLs add up to, the
    bound of a model the Discovery Catalog downloads."""
    from utk_curio.backend.app.discovery.providers.huggingface_models import MAX_MODEL_BYTES
    from utk_curio.backend.app.packages.domain.model_fetch import MAX_URL_FETCH_BYTES

    assert MAX_URL_FETCH_BYTES == MAX_MODEL_BYTES == 2 * 1024 * 1024 * 1024


def test_sam3s_shipped_block_still_loads_past_that_ceiling():
    """The Hugging Face form has no ceiling but the block's sizeBytes: SAM 3's
    weights pass 2 GiB, and its key is its revision."""
    from utk_curio import shipped
    from utk_curio.backend.app.packages.domain.model_fetch import MAX_URL_FETCH_BYTES
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    block = load_package_manifest(shipped.path("packages") / "model.curio.sam3@1").model

    assert block.size_bytes > MAX_URL_FETCH_BYTES
    assert not block.fetch.by_url and block.fetch.key == block.fetch.revision


#: URLs the URL form takes, with the host and port every HTTP client Curio
#: sends through reads in each.
TAKEN = [
    ("https://ndownloader.figshare.com/files/67765602", "ndownloader.figshare.com", 443),
    ("https://NDownloader.Figshare.com/files/67765602?download=1&x=a%20b", "ndownloader.figshare.com", 443),
    ("https://downloads.example.org:8443/x/y.pth", "downloads.example.org", 8443),
    ("https://downloads.example.org:0443/x", "downloads.example.org", 443),
    ("https://downloads.example.org", "downloads.example.org", 443),
    ("https://downloads.example.org?x=@y", "downloads.example.org", 443),
    ("https://xn--bcher-kva.example/x", "xn--bcher-kva.example", 443),
    ("https://a-b.c-d.example/~user/(1)/file;v=2,3*!$'", "a-b.c-d.example", 443),
]
#: URLs with no single reading, which the egress policy reads as none.
UNREADABLE = [
    "https://ndownloader.figshare.com\\@evil.example/x",
    "https://fig%73hare.com/x",
    "https://figshare.com/x#a#b",
    "https://fig\tshare.com/x",
    " https://figshare.com/x",
    "https://figshare.com:99999/x",
]


def _parse_url(url: str):
    from utk_curio.backend.app.packages.domain.model_block import parse_model_block

    files = [{**url_fetch({"network.pth": NETWORK})["files"][0], "url": url}]
    return parse_model_block(_model({"network.pth": NETWORK}, fetch={"files": files}))


@pytest.mark.parametrize("url, host, port", TAKEN)
def test_a_url_the_url_form_takes_is_read_alike_by_the_egress_policy(url, host, port):
    """The host and port the egress policy checks are the ones the URL
    names: the parser takes no URL that two clients read two ways."""
    from utk_curio.backend.app.common.egress_policy import url_host, url_origin

    assert _parse_url(url).fetch.files[0].url == url
    assert (url_origin(url), url_host(url)) == (("https", host, port), host)


@pytest.mark.parametrize("url", UNREADABLE)
def test_a_url_with_no_single_reading_is_refused(url):
    from utk_curio.backend.app.common.egress_policy import url_origin
    from utk_curio.backend.app.packages.domain.model_block import ModelBlockError

    assert url_origin(url) is None
    with pytest.raises(ModelBlockError, match="url is an https URL of a host named by its name"):
        _parse_url(url)

"""``scripts/fetch_model_weights.py``: a model package's weights, from Hugging Face or from a URL for each file.

The script reads a shipped package's ``model.fetch`` and downloads each file
it lists from ``https://huggingface.co/<repo>/resolve/<revision>/<path>``,
or from the URL the block names for it, into the package's entry folder or,
with ``--into <dir>``, into ``<dir>/<id>@<major>/<key>/<entry>``, the folder
``--model-weights-dir`` reads, ``<key>`` being the revision or the digest of
the files a URL form names, linking a file that another key's folder or the
package's own holds with its digest. Each file streams to a temporary file, a
file a URL names up to the size the block names, is checked, by that size
first, against its digest, and only then is moved into place, readable by
every account, and stamped with that digest as Curio's own download stamps it:
a stamped file is skipped unread, one with no stamp is hashed once, and one
whose stamp names another digest is fetched again. The token goes only to Hugging Face's own
origin, and each hop is checked by the egress policy first.

No test opens a socket: each hands the script an opener that answers from
bytes in memory (``_HuggingFace``), or the script's own opener with a
stand-in for the network ordered before urllib's handlers (``_FileHost``),
and keeps every request. The token is a made-up one, and no output may hold
it.
"""

from __future__ import annotations

import email.message
import hashlib
import importlib.util
import io
import json
import os
import stat
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "fetch_model_weights.py"
PACKAGE_ID = "model.test.prompted"
DIR = f"{PACKAGE_ID}@1"
ENTRY = "models/checkpoint"
REPOSITORY = "acme/tiny-prompted"
REVISION = "3c879f39826c281e95690f02c7821c4de09afae7"
TOKEN = "hf_made_up_token_for_tests"
CONFIG = b'{"model_type": "tiny"}'
WEIGHTS = bytes(range(256)) * 4
FILES = {"config.json": CONFIG, "model.safetensors": WEIGHTS}


def _git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


#: The stamp the script writes beside each file it places, as Curio's own
#: download writes it, and what it holds: the digest the manifest names.
STAMPS = {
    ".config.json.digest": f"gitSha1 {_git_blob_sha1(CONFIG)}\n",
    ".model.safetensors.digest": f"sha256 {hashlib.sha256(WEIGHTS).hexdigest()}\n",
}


def _script():
    spec = importlib.util.spec_from_file_location("_curio_fetch_model_weights", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _HuggingFace:
    """The opener the script is handed: answers each request with the bytes
    *files* hold for the path its URL names at *revision*, or refuses every
    request with *status*; keeps each request."""

    def __init__(self, files=None, status=None, revision=REVISION):
        self.files = dict(files or {})
        self.status = status
        self.revision = revision
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if self.status is not None:
            raise urllib.error.HTTPError(request.full_url, self.status, "refused", {}, io.BytesIO())
        path = urllib.parse.unquote(request.full_url.split(f"/resolve/{self.revision}/", 1)[1])
        if path not in self.files:
            raise AssertionError(f"the script asked for {path}, which was already in place")
        return io.BytesIO(self.files[path])


@pytest.fixture()
def shipped(tmp_path):
    """A folder holding ``packages/`` as Curio ships it, with the test package."""
    folder = tmp_path / "shipped" / "packages" / DIR
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": PACKAGE_ID, "version": "1.0.0", "name": "Prompted segmenter", "kind": "model",
        "model": {
            "type": "concept-segmentation", "runtime": "transformers", "entry": ENTRY, "license": "Acme's terms",
            "fetch": {"huggingface": REPOSITORY, "revision": REVISION, "files": [
                {"path": "config.json", "gitSha1": _git_blob_sha1(CONFIG)},
                {"path": "model.safetensors", "sha256": hashlib.sha256(WEIGHTS).hexdigest()},
            ]},
        },
    }), encoding="utf-8")
    return tmp_path / "shipped"


def _run(shipped, *argv, opener, environ=None):
    """``(exit code, stdout, stderr)`` of the script run on *argv*."""
    out, err = io.StringIO(), io.StringIO()
    code = _script().main(
        list(argv), opener=opener, environ={"HF_TOKEN": TOKEN} if environ is None else environ,
        shipped_root=shipped, out=out, err=err,
    )
    return code, out.getvalue(), err.getvalue()


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_it_fetches_each_file_checks_it_and_places_it_for_every_account(shipped):
    """Into the package's entry folder, each file at its revision, every
    account able to read it (an isolated node runs as an account of its own),
    whatever the umask; it says each file's name and size."""
    hugging_face = _HuggingFace(FILES)
    umask = os.umask(0o077)
    try:
        code, out, err = _run(shipped, PACKAGE_ID, opener=hugging_face)
    finally:
        os.umask(umask)

    assert (code, err) == (0, "")
    entry = shipped / "packages" / DIR / ENTRY
    assert {name: (entry / name).read_bytes() for name in FILES} == FILES
    assert [_mode(entry / name) for name in FILES] == [0o644, 0o644]
    assert [_mode(entry), _mode(entry.parent)] == [0o755, 0o755]
    assert sorted(path.name for path in entry.iterdir()) == sorted([*FILES, *STAMPS]), "a temporary file was left"
    assert {name: (entry / name).read_text(encoding="utf-8") for name in STAMPS} == STAMPS
    assert [_mode(entry / name) for name in STAMPS] == [0o644, 0o644]
    assert [request.full_url for request in hugging_face.requests] == [
        f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}" for name in FILES
    ]
    assert "config.json: 22 B, fetched" in out and "model.safetensors: 1.02 kB, fetched" in out, out
    assert "Done: 2 fetched, 0 already here." in out, out


def test_the_token_goes_to_hugging_face_alone_and_is_never_printed(shipped):
    """Sent as an unredirected header, which urllib never carries to another
    host; a redirect back to Hugging Face's own host sends it again."""
    script = _script()
    hugging_face = _HuggingFace(FILES)

    code, out, err = _run(shipped, PACKAGE_ID, opener=hugging_face)

    assert code == 0 and TOKEN not in out + err
    for request in hugging_face.requests:
        assert request.unredirected_hdrs == {"Authorization": f"Bearer {TOKEN}"}
        assert "Authorization" not in request.headers
    handler = script.TokenOnHuggingFace(TOKEN)
    request = hugging_face.requests[1]
    to_files = handler.redirect_request(request, io.BytesIO(), 302, "Found", {}, "https://cdn-lfs.hf.co/x?sig=1")
    assert to_files.get_header("Authorization") is None
    back = handler.redirect_request(request, io.BytesIO(), 307, "Temporary Redirect", {},
                                    f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/model.safetensors")
    assert back.get_header("Authorization") == f"Bearer {TOKEN}"
    # urllib's own handler, which an opener holds when given none, never does.
    plain = urllib.request.HTTPRedirectHandler().redirect_request(
        request, io.BytesIO(), 302, "Found", {}, "https://cdn-lfs.hf.co/x?sig=1",
    )
    assert plain.get_header("Authorization") is None


@pytest.mark.parametrize("newurl", [
    f"https://elsewhere.example\\@huggingface.co/{REPOSITORY}/resolve/{REVISION}/model.safetensors",
    f"https://hu\tggingface.co/{REPOSITORY}/resolve/{REVISION}/model.safetensors",
    f"http://huggingface.co/{REPOSITORY}/resolve/{REVISION}/model.safetensors",
])
def test_a_redirect_takes_the_token_only_to_hugging_faces_own_origin(newurl):
    """Its own origin as every HTTP client reads the URL: https, on its host
    and port."""
    handler = _script().TokenOnHuggingFace(TOKEN)
    request = urllib.request.Request(f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/model.safetensors")
    redirected = handler.redirect_request(request, io.BytesIO(), 302, "Found", {}, newurl)
    assert redirected.get_header("Authorization") is None


def test_a_file_whose_digest_does_not_match_is_not_placed(shipped):
    code, out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace({**FILES, "config.json": b"{}"}))

    assert code == 1
    assert err.startswith(f"config.json: Hugging Face sent 2 B whose git blob sha1 is {_git_blob_sha1(b'{}')}, "
                          f"not the {_git_blob_sha1(CONFIG)} the manifest names, so it was not placed."), err
    entry = shipped / "packages" / DIR / ENTRY
    assert list(entry.iterdir()) == [], "a file that does not match, or its temporary file, was left"


def test_a_file_already_in_place_with_its_digest_is_skipped(shipped):
    _run(shipped, PACKAGE_ID, opener=_HuggingFace(FILES))

    code, out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace())

    assert (code, err) == (0, "")
    assert "config.json: 22 B, already here" in out and "Done: 0 fetched, 2 already here." in out, out


def test_a_file_in_place_whose_digest_differs_is_fetched_again(shipped):
    entry = shipped / "packages" / DIR / ENTRY
    entry.mkdir(parents=True)
    (entry / "config.json").write_bytes(b"stale")

    code, out, _err = _run(shipped, PACKAGE_ID, opener=_HuggingFace(FILES))

    assert code == 0 and (entry / "config.json").read_bytes() == CONFIG
    assert "Done: 2 fetched, 0 already here." in out, out
    assert {name: (entry / name).read_text(encoding="utf-8") for name in STAMPS} == STAMPS


def test_a_stamped_file_is_skipped_unread(shipped, monkeypatch):
    """A file whose stamp names the digest the manifest names is in place:
    the script does not hash 3.4 GB again to say so."""
    _run(shipped, PACKAGE_ID, opener=_HuggingFace(FILES))
    hashed = []
    for name in ("sha1", "sha256"):
        real = getattr(hashlib, name)
        monkeypatch.setattr(
            hashlib, name, lambda *args, real=real, name=name, **kwargs: hashed.append(name) or real(*args, **kwargs),
        )

    code, out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace())

    assert (code, err) == (0, "")
    assert "Done: 0 fetched, 2 already here." in out, out
    assert hashed == [], "a stamped file was hashed again"


def test_a_file_with_no_stamp_is_hashed_once_and_stamped_when_it_matches(shipped):
    """Placed by hand, or by an older script: checked against its digest and
    stamped, readable by every account, with nothing asked of Hugging Face."""
    entry = shipped / "packages" / DIR / ENTRY
    entry.mkdir(parents=True)
    for name, data in FILES.items():
        (entry / name).write_bytes(data)

    code, out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace())

    assert (code, err) == (0, "")
    assert "Done: 0 fetched, 2 already here." in out, out
    assert {name: (entry / name).read_text(encoding="utf-8") for name in STAMPS} == STAMPS
    assert [_mode(entry / name) for name in STAMPS] == [0o644, 0o644]


def test_a_file_whose_stamp_names_another_digest_is_fetched_again(shipped):
    """The package's next version names other bytes for config.json: the
    stamp of the file in place names the old digest, so that file is
    fetched again, and stamped anew; the other is in place."""
    _run(shipped, PACKAGE_ID, opener=_HuggingFace(FILES))
    manifest = shipped / "packages" / DIR / "manifest.json"
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    next_config = b'{"model_type": "tiny", "layers": 2}'
    raw["model"]["fetch"]["files"][0]["gitSha1"] = _git_blob_sha1(next_config)
    manifest.write_text(json.dumps(raw), encoding="utf-8")
    hugging_face = _HuggingFace({"config.json": next_config})

    code, out, err = _run(shipped, PACKAGE_ID, opener=hugging_face)

    assert (code, err) == (0, "")
    assert "Done: 1 fetched, 1 already here." in out, out
    entry = shipped / "packages" / DIR / ENTRY
    assert (entry / "config.json").read_bytes() == next_config
    assert (entry / ".config.json.digest").read_text(encoding="utf-8") == f"gitSha1 {_git_blob_sha1(next_config)}\n"
    assert [request.full_url.rsplit("/", 1)[1] for request in hugging_face.requests] == ["config.json"]


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("environ, unset", [({"HF_TOKEN": TOKEN}, False), ({}, True)], ids=["a token", "no token"])
def test_a_gated_repository_says_how_to_get_access_and_never_prints_the_token(shipped, status, environ, unset):
    code, out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace(status=status), environ=environ)

    assert code == 1
    assert err.startswith(
        f"Hugging Face refused config.json of {REPOSITORY} (HTTP {status}). Its files are gated: sign in at "
        f"https://huggingface.co/{REPOSITORY}, accept the terms there, then run this again with HF_TOKEN set "
        "to a token with read access (https://huggingface.co/settings/tokens)"
    ), err
    assert ("HF_TOKEN is not set" in err) is unset, err
    assert TOKEN not in out + err
    assert not (shipped / "packages" / DIR / ENTRY / "config.json").exists()


def test_into_writes_the_folder_model_weights_dir_reads(shipped, tmp_path):
    """``<dir>/<package id>@<major>/<revision>/<entry>``, where the backend
    looks with ``--model-weights-dir <dir>`` (``model_fetch.fetched_root``);
    the package's own folder is left as it was."""
    from utk_curio.backend.app.packages.domain.model_fetch import fetched_root

    into = tmp_path / "model-weights"

    code, out, err = _run(shipped, f"{PACKAGE_ID}@1", "--into", str(into), opener=_HuggingFace(FILES))

    assert (code, err) == (0, "")
    root = fetched_root(into.resolve(), PACKAGE_ID, 1, REVISION)
    assert root == into.resolve() / DIR / REVISION
    assert {name: (root / ENTRY / name).read_bytes() for name in FILES} == FILES
    assert [_mode(into), _mode(root.parent), _mode(root), _mode(root / ENTRY)] == [0o755, 0o755, 0o755, 0o755]
    assert not (shipped / "packages" / DIR / "models").exists()
    assert str(root / ENTRY) in out, out


#: The package's next version: config.json changes, the weights do not.
NEXT_REVISION = "9d1f0e6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d0e"
NEXT_CONFIG = b'{"model_type": "tiny", "layers": 2}'


def test_into_keeps_each_revision_in_a_folder_of_its_own_and_fetches_only_what_none_holds(shipped, tmp_path):
    """``<dir>/<package id>@<major>/<revision>/<entry>``: two stacks that
    share the folder and run two versions of the package each read their
    own. The next version's fetch asks only for the file whose digest
    changed, and links the other from the first revision's folder, which
    stays as it was."""
    into = tmp_path / "model-weights"

    code, _out, err = _run(shipped, PACKAGE_ID, "--into", str(into), opener=_HuggingFace(FILES))

    assert (code, err) == (0, "")
    first = into.resolve() / DIR / REVISION / ENTRY
    assert first.is_dir(), sorted(path.relative_to(into).as_posix() for path in into.rglob("*"))
    assert {name: (first / name).read_bytes() for name in FILES} == FILES

    manifest = shipped / "packages" / DIR / "manifest.json"
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    raw["model"]["fetch"]["revision"] = NEXT_REVISION
    raw["model"]["fetch"]["files"][0]["gitSha1"] = _git_blob_sha1(NEXT_CONFIG)
    manifest.write_text(json.dumps(raw), encoding="utf-8")
    hugging_face = _HuggingFace({"config.json": NEXT_CONFIG}, revision=NEXT_REVISION)

    code, out, err = _run(shipped, PACKAGE_ID, "--into", str(into), opener=hugging_face)

    assert (code, err) == (0, "")
    assert [request.full_url.rsplit("/", 1)[1] for request in hugging_face.requests] == ["config.json"]
    second = into.resolve() / DIR / NEXT_REVISION / ENTRY
    assert {name: (second / name).read_bytes() for name in FILES} == {**FILES, "config.json": NEXT_CONFIG}
    assert os.stat(second / "model.safetensors").st_ino == os.stat(first / "model.safetensors").st_ino
    assert (second / ".model.safetensors.digest").read_text(encoding="utf-8") == STAMPS[".model.safetensors.digest"]
    assert {name: (first / name).read_bytes() for name in FILES} == FILES
    assert {name: (first / name).read_text(encoding="utf-8") for name in STAMPS} == STAMPS
    assert "Done: 1 fetched, 1 already here." in out, out


def test_into_links_what_the_packages_own_folder_holds_and_fetches_nothing(shipped, tmp_path):
    """As after a run without ``--into``, or after a Curio with no
    ``--model-weights-dir`` downloaded them there."""
    into = tmp_path / "model-weights"
    code, _out, err = _run(shipped, PACKAGE_ID, opener=_HuggingFace(FILES))
    assert (code, err) == (0, "")
    own = shipped / "packages" / DIR / ENTRY
    hugging_face = _HuggingFace()

    code, out, err = _run(shipped, PACKAGE_ID, "--into", str(into), opener=hugging_face)

    assert (code, err) == (0, "")
    assert hugging_face.requests == []
    entry = into.resolve() / DIR / REVISION / ENTRY
    assert [os.stat(entry / name).st_ino for name in FILES] == [os.stat(own / name).st_ino for name in FILES]
    assert {name: (entry / name).read_text(encoding="utf-8") for name in STAMPS} == STAMPS
    assert "Done: 0 fetched, 2 already here." in out, out


def test_a_package_that_names_nothing_to_fetch_or_that_curio_does_not_ship_is_refused(shipped):
    manifest = shipped / "packages" / DIR / "manifest.json"
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    del raw["model"]["fetch"]
    manifest.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(SystemExit, match="names no weights to fetch"):
        _run(shipped, PACKAGE_ID, opener=_HuggingFace())
    with pytest.raises(SystemExit, match="Curio ships no package model.test.absent"):
        _run(shipped, "model.test.absent", opener=_HuggingFace())
    with pytest.raises(SystemExit, match="is not a package id"):
        _run(shipped, "../model.test.prompted", opener=_HuggingFace())


# ---------------------------------------------------------------------------
# A fetch that names a URL for each file
# ---------------------------------------------------------------------------

URL_PACKAGE = "model.test.sidewalks"
URL_DIR = f"{URL_PACKAGE}@1"
URL_ENTRY = "models/sidewalks"
NETWORK = bytes(range(256)) * 12
BACKBONE = bytes(range(255, -1, -1)) * 4
URL_FILES = {"network.pth": NETWORK, "backbone.pth": BACKBONE}
#: The URL the block names for each file, all on one host.
URLS = {name: f"https://downloads.example.org/files/{number}" for number, name in enumerate(URL_FILES, 1)}
#: Where that host sends each file: a URL signed on another host.
SIGNED = "https://storage.example.net/signed"
URL_STAMPS = {f".{name}.digest": f"sha256 {hashlib.sha256(data).hexdigest()}\n" for name, data in URL_FILES.items()}
#: An address public hosts resolve to, which the egress policy lets through.
PUBLIC = "18.244.28.8"


@pytest.fixture()
def shipped_by_url(tmp_path):
    """A folder holding ``packages/`` as Curio ships it, with a torch model
    whose fetch names a URL for each file."""
    folder = tmp_path / "shipped" / "packages" / URL_DIR
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": URL_PACKAGE, "version": "1.0.0", "name": "Sidewalk finder", "kind": "model",
        "model": {
            "type": "sidewalk-segmentation", "runtime": "torch", "entry": URL_ENTRY, "license": "The authors' terms",
            "sizeBytes": len(NETWORK) + len(BACKBONE),
            "fetch": {"files": [
                {"path": name, "url": URLS[name], "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                for name, data in URL_FILES.items()
            ]},
        },
    }), encoding="utf-8")
    return tmp_path / "shipped"


class _FileHost(urllib.request.BaseHandler):
    """The network the script's own opener (``opener_for``) reaches in a
    test, ordered before urllib's handlers, so no request reaches a socket.

    Each URL the block names answers with a redirect, *redirects* in all,
    through ``<url>/hop<n>``, to a URL signed on another host, which sends
    the file *bodies* holds, with its ``Content-Length`` unless *lengths*
    names None for it; or each such URL answers *status*. Keeps each
    request."""

    handler_order = 50

    def __init__(self, bodies, *, lengths=None, redirects=1, status=None):
        self.bodies = dict(bodies)
        self.lengths = dict(lengths or {})
        self.redirects = redirects
        self.status = status
        self.requests = []

    @staticmethod
    def _answer(url: str, code: int, reason: str, body: bytes, headers: dict):
        message = email.message.Message()
        for name, value in headers.items():
            message[name] = value
        response = urllib.response.addinfourl(io.BytesIO(body), message, url, code)
        response.msg = reason
        return response

    def https_open(self, request):
        self.requests.append(request)
        url = request.full_url
        named = {address: name for name, address in URLS.items()}
        base, _, hop = url.rpartition("/hop")
        if url in named and self.status is not None:
            return self._answer(url, self.status, "Refused", b"refused", {"Content-Length": "7"})
        if url in named or (base in named and hop.isdigit()):
            number = 1 if url in named else int(hop) + 1
            first = url if url in named else base
            location = f"{first}/hop{number}" if number < self.redirects else f"{SIGNED}/{named[first]}"
            return self._answer(url, 302, "Found", b"", {"Location": location})
        name = url.rpartition("/")[2]
        body = self.bodies[name]
        length = self.lengths.get(name, len(body))
        return self._answer(url, 200, "OK", body, {} if length is None else {"Content-Length": str(length)})


def _public(_host: str) -> list[str]:
    return [PUBLIC]


def _run_by_url(shipped, *argv, network, resolver=_public, environ=None):
    """``(exit code, stdout, stderr)`` of the script run on *argv*, the URL
    form's package first, with its own opener reaching *network*, each host
    looked up by *resolver*, and HF_TOKEN set unless *environ* says
    otherwise."""
    script = _script()
    out, err = io.StringIO(), io.StringIO()
    code = script.main(
        [URL_PACKAGE, *argv], opener=script.opener_for(TOKEN, network, resolver=resolver),
        environ={"HF_TOKEN": TOKEN} if environ is None else environ,
        shipped_root=shipped, out=out, err=err,
    )
    return code, out.getvalue(), err.getvalue()


def _url_entry(shipped) -> Path:
    return shipped / "packages" / URL_DIR / URL_ENTRY


def test_a_file_a_url_names_is_fetched_through_its_hosts_redirect_and_placed_with_no_token(shipped_by_url):
    """With HF_TOKEN set: no request carries it, as a header or as one urllib
    keeps from a redirect. Each file is checked, placed for every account
    and stamped as a Hugging Face file is."""
    network = _FileHost(URL_FILES)

    code, out, err = _run_by_url(shipped_by_url, network=network)

    assert (code, err) == (0, "")
    entry = _url_entry(shipped_by_url)
    assert {name: (entry / name).read_bytes() for name in URL_FILES} == URL_FILES
    assert [_mode(entry / name) for name in URL_FILES] == [0o644, 0o644]
    assert sorted(path.name for path in entry.iterdir()) == sorted([*URL_FILES, *URL_STAMPS])
    assert {name: (entry / name).read_text(encoding="utf-8") for name in URL_STAMPS} == URL_STAMPS
    assert [request.full_url for request in network.requests] == [
        URLS["network.pth"], f"{SIGNED}/network.pth", URLS["backbone.pth"], f"{SIGNED}/backbone.pth",
    ]
    for request in network.requests:
        assert request.get_header("Authorization") is None
        assert "Authorization" not in request.headers and "Authorization" not in request.unredirected_hdrs
    assert f"{URL_DIR}: 2 files from downloads.example.org, into " in out, out
    assert "Done: 2 fetched, 0 already here." in out and TOKEN not in out + err


def test_the_token_goes_with_a_request_to_hugging_faces_own_origin_alone():
    """Decided by each request's URL, whatever the block's form."""
    script = _script()
    hugging_face = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/config.json"

    assert script._request(hugging_face, TOKEN).unredirected_hdrs == {"Authorization": f"Bearer {TOKEN}"}
    for url in (
        URLS["network.pth"], f"http://huggingface.co/{REPOSITORY}/resolve/{REVISION}/config.json",
        "https://huggingface.co.example.org/x", "https://cdn-lfs.hf.co/x",
    ):
        request = script._request(url, TOKEN)
        assert request.get_header("Authorization") is None and request.unredirected_hdrs == {}, url


def test_into_writes_the_folder_of_the_blocks_key(shipped_by_url, tmp_path):
    """``<dir>/<package id>@<major>/<key>/<entry>``, the key being the SHA-1
    of a line per file, in the order of their names, of its name, size and
    sha256, where the backend looks with ``--model-weights-dir <dir>``."""
    from utk_curio.backend.app.packages.domain.model_fetch import fetched_root

    into = tmp_path / "model-weights"

    code, _out, err = _run_by_url(shipped_by_url, "--into", str(into), network=_FileHost(URL_FILES))

    assert (code, err) == (0, "")
    lines = "".join(
        f"{name}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\n" for name, data in sorted(URL_FILES.items())
    )
    key = hashlib.sha1(lines.encode("utf-8"), usedforsecurity=False).hexdigest()
    root = fetched_root(into.resolve(), URL_PACKAGE, 1, key)
    assert {name: (root / URL_ENTRY / name).read_bytes() for name in URL_FILES} == URL_FILES
    assert [path.name for path in (into.resolve() / URL_DIR).iterdir()] == [key]
    assert not (shipped_by_url / "packages" / URL_DIR / "models").exists()


@pytest.mark.parametrize("address", ["10.0.0.7", "169.254.169.254", "::1"])
def test_a_hop_whose_host_resolves_to_an_address_that_is_not_public_is_never_asked(shipped_by_url, address):
    """The URL the block names redirects to a host that resolves to
    *address*: the egress policy refuses it before it is asked, in words
    that name the host, never the address. Nothing is placed."""
    network = _FileHost(URL_FILES)

    code, _out, err = _run_by_url(
        shipped_by_url, network=network,
        resolver=lambda host: [address] if host == "storage.example.net" else [PUBLIC],
    )

    assert code == 1
    assert err.startswith(
        "Could not download network.pth from downloads.example.org: host 'storage.example.net' resolves to a "
        "non-public address"
    ), err
    assert address not in err, err
    assert [request.full_url for request in network.requests] == [URLS["network.pth"]]
    assert list(_url_entry(shipped_by_url).iterdir()) == []


def test_a_sixth_redirect_is_refused_and_five_are_followed(shipped_by_url):
    network = _FileHost(URL_FILES, redirects=6)

    code, _out, err = _run_by_url(shipped_by_url, network=network)

    assert code == 1 and err.startswith(
        "Could not download network.pth from downloads.example.org: more than 5 redirects."), err
    assert len(network.requests) == 6 and f"{SIGNED}/network.pth" not in [r.full_url for r in network.requests]
    code, _out, err = _run_by_url(shipped_by_url, network=_FileHost(URL_FILES, redirects=5))
    assert (code, err) == (0, "")


def test_a_longer_file_is_refused_before_its_body_when_it_says_so_and_at_its_size_when_not(shipped_by_url):
    """Each file of the block is bounded by the size the block names."""
    longer = {**URL_FILES, "network.pth": NETWORK + b"x"}
    entry = _url_entry(shipped_by_url)

    code, _out, err = _run_by_url(shipped_by_url, network=_FileHost(longer))

    assert code == 1 and err.startswith(
        f"network.pth: downloads.example.org declares {len(NETWORK) + 1:,} bytes, more than the {len(NETWORK):,} "
        "the manifest names, so it was not placed."
    ), err
    assert list(entry.iterdir()) == []

    code, _out, err = _run_by_url(shipped_by_url, network=_FileHost(longer, lengths={"network.pth": None}))

    assert code == 1 and err.startswith(
        f"network.pth: downloads.example.org sent more than the {len(NETWORK):,} bytes the manifest names, "
        "so it was not placed."
    ), err
    assert list(entry.iterdir()) == []


def test_a_shorter_file_and_other_bytes_are_refused_naming_the_host(shipped_by_url):
    """By its size first, then its digest: nothing is placed."""
    entry = _url_entry(shipped_by_url)

    code, _out, err = _run_by_url(shipped_by_url, network=_FileHost({**URL_FILES, "network.pth": NETWORK[:-1]}))

    assert code == 1 and err.startswith(
        f"network.pth: downloads.example.org sent {len(NETWORK) - 1:,} bytes, not the {len(NETWORK):,} the "
        "manifest names, so it was not placed."
    ), err
    assert list(entry.iterdir()) == []

    other = bytes(len(NETWORK))
    code, _out, err = _run_by_url(shipped_by_url, network=_FileHost({**URL_FILES, "network.pth": other}))

    assert code == 1 and err.startswith(
        f"network.pth: downloads.example.org sent {_script().size_text(len(other))} whose sha256 is "
        f"{hashlib.sha256(other).hexdigest()}, not the {hashlib.sha256(NETWORK).hexdigest()} the manifest names, "
        "so it was not placed."
    ), err
    assert list(entry.iterdir()) == []


@pytest.mark.parametrize("status", [401, 403, 404])
@pytest.mark.parametrize("environ", [{"HF_TOKEN": TOKEN}, {}], ids=["a token", "no token"])
def test_a_refusal_of_the_host_names_it_and_its_status_and_never_hugging_face_or_a_token(
    shipped_by_url, status, environ,
):
    code, out, err = _run_by_url(shipped_by_url, network=_FileHost(URL_FILES, status=status), environ=environ)

    assert code == 1
    assert err.startswith(f"downloads.example.org answered HTTP {status} for network.pth."), err
    assert "HF_TOKEN" not in err and "Hugging Face" not in err and TOKEN not in out + err, err
    assert not (_url_entry(shipped_by_url) / "network.pth").exists()

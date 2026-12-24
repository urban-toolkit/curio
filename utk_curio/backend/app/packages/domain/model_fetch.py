"""A model package's ``fetch`` block: weights downloaded on first use, which never ship.

A model package whose weights stay out of git and the pip package (too big for
them) names them in its ``model`` block's ``fetch``, and ships without them.
The block takes one of two forms, never both (:func:`parse_fetch`):

- files of a Hugging Face repository at one commit:

  - ``huggingface``: the repository on Hugging Face, ``<owner>/<name>``;
  - ``revision``: the commit the files are read at, its full 40-digit hash;
  - ``files``: each file, by its ``path`` in the repository, with the digest
    Hugging Face's model API lists for it: ``sha256`` for a file stored with
    Git LFS, ``gitSha1`` (the git blob hash) for any other.

- files each downloaded from a URL of its own (:attr:`ModelFetch.by_url`):
  ``files`` alone, each with its ``path``, one file name, its ``url``, an
  https URL of a named host (:func:`_url`), its ``size`` in bytes and its
  ``sha256``. The sizes add up to at most :data:`MAX_URL_FETCH_BYTES`, and to
  the model block's ``sizeBytes`` (:func:`check_fetched_size`). Only a
  package Curio ships may name one: an account's own package that does is
  refused as it is added (``store_install``).

The files land in the package's entry folder, ``models/<name>/``, a
Transformers checkpoint or a folder of PyTorch weights, or, for the folder
``--model-weights-dir`` names, in
``<folder>/<package id>@<major>/<key>/models/<name>/`` (:func:`fetched_root`),
where Curio reads them in place: a folder per key (:attr:`ModelFetch.key`),
the revision or a digest of the files a URL form names, so stacks that share
the folder and run other versions of the package keep their own files.
Curio downloads them there the first time a node runs the model
(``packages/infrastructure/fetched_weights.py``), and
``scripts/fetch_model_weights.py`` fetches them ahead. Both read each file at
:func:`source_url`, check it with :func:`digest_of` before it is placed where
a node reads it (a file of the URL form by its size first), and leave its
folders :data:`FOLDER_MODE` and the file :data:`FILE_MODE`. Both stamp each
file they place with its digest (:func:`write_stamp`), and read a file as in
place only when its stamp names the digest the block names
(:func:`is_stamped`): a block that names other digests, in a later version of
its package, downloads its files again. A file with no stamp is hashed once
(:func:`checked_in_place`). A file another folder of the package holds with
the digest the block names, another key's, the one a Curio before folders
per revision placed it in, or the catalog's copy of the package, is linked in
rather than downloaded again (:func:`placed_elsewhere`,
:func:`link_into_place`).

This module imports nothing but the standard library: the fetch script reads
it by its path, on a host that may hold no Curio dependencies.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import stat
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

#: The folder of a model package that holds its weights.
MODELS_DIR = "models"
#: The runtimes of a model whose weights a ``fetch`` names: a Transformers
#: checkpoint, or a folder of PyTorch weights its package's code loads. Its
#: entry is the folder the files land in.
FETCHED_RUNTIMES = ("transformers", "torch")
HUGGING_FACE = "https://huggingface.co"
#: The most the files of a URL form may add up to, each file's download
#: bounded by its own ``size``: 2 GiB, the bound of a model the Discovery
#: Catalog downloads (``huggingface_models.MAX_MODEL_BYTES``). The Hugging Face
#: form has none of its own: each of its files is bounded by ``sizeBytes``.
MAX_URL_FETCH_BYTES = 2 * 1024 * 1024 * 1024
#: The longest URL a file of the URL form may name.
MAX_URL_LENGTH = 2048
#: Every account may read the files and enter the folders: an isolated node
#: runs as an account of its own and reads them in place. Only their owner
#: writes them.
FILE_MODE = 0o644
FOLDER_MODE = 0o755
_CHUNK = 1024 * 1024
#: The end of a placed file's stamp, ``.<file name>.digest`` beside it
#: (:func:`stamp_path`). A dotfile: the package's integrity and archives leave
#: it out, and no block lists a name that starts with a dot (:func:`_path`).
STAMP_SUFFIX = ".digest"
#: The longest stamp read: ``gitSha1 <40 digits>`` or ``sha256 <64 digits>``.
_STAMP_MAX = 128

#: The most files a block may list, and the longest path.
MAX_FILES = 1024
MAX_PATH_LENGTH = 512

_KEYS = frozenset({"huggingface", "revision", "files"})
#: What each file of the URL form names, all of it.
_URL_FILE_KEYS = frozenset({"path", "url", "size", "sha256"})
_HEX = frozenset("0123456789abcdef")
#: One part of a Hugging Face repository id: letters, digits, ``-``, ``_``
#: and ``.``, neither starting nor ending with ``-`` or ``.``.
_REPO_PART = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,94}[A-Za-z0-9])?$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
#: A URL of the URL form (:func:`_url`): https, a host of ASCII letters,
#: digits, ``.`` and ``-``, a port if any, then a path or a query of the
#: characters RFC 3986 lets a URL hold unescaped, ``%`` escapes among them, and
#: nothing else: no fragment, user name or password, whitespace, control
#: character or backslash.
_URL = re.compile(
    r"https://(?P<host>[A-Za-z0-9.-]+)(?::(?P<port>[0-9]{1,5}))?(?:[/?][A-Za-z0-9._~:/?@!$&'()*+,;=%-]*)?"
)
#: One label of a host the URL form names: letters, digits and ``-``, which
#: neither starts nor ends it.
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_MAX_HOST_LENGTH = 253


class ModelFetchError(ValueError):
    """A ``fetch`` block that cannot be read; the model block's parser names where."""


@dataclass(frozen=True)
class FetchedFile:
    """One file of a ``fetch`` block: its path in the repository, or in the
    URL form its file name, and its digest, ``sha256`` or ``git_sha1``,
    lowercase hex; in the URL form, also the ``url`` it downloads from and its
    ``size`` in bytes, which bounds that download."""

    path: str
    sha256: str | None = None
    git_sha1: str | None = None
    url: str | None = None
    size: int | None = None


@dataclass(frozen=True)
class ModelFetch:
    """A checked ``fetch`` block (:func:`parse_fetch`): the Hugging Face form,
    with its ``huggingface`` repository and its ``revision``, or the URL form,
    with neither, each of its files naming its ``url`` and ``size``."""

    huggingface: str | None
    revision: str | None
    files: tuple[FetchedFile, ...]

    @property
    def by_url(self) -> bool:
        """Whether this is the URL form: each file downloads from its own URL."""
        return self.revision is None

    @property
    def key(self) -> str:
        """The name of the folder this block's files are kept in under
        ``--model-weights-dir`` (:func:`fetched_root`), 40 lowercase
        hexadecimal digits: the revision, or for the URL form the digest of
        its files (:func:`_files_key`), which no manifest names. A block that
        names the same files has the same key."""
        return self.revision if self.revision is not None else _files_key(self.files)


def _files_key(files) -> str:
    """The folder key of the URL form's *files*: the SHA-1, as 40 lowercase
    hexadecimal digits, of one line per file in the order of their paths,
    ``<path>\\t<size>\\t<sha256>\\n``, in UTF-8. Their URLs are not in it: the
    same files from another URL keep their folder."""
    lines = "".join(f"{item.path}\t{item.size}\t{item.sha256}\n" for item in sorted(files, key=lambda item: item.path))
    return hashlib.sha1(lines.encode("utf-8"), usedforsecurity=False).hexdigest()


def is_commit(value: object) -> bool:
    """A full commit hash: 40 lowercase hexadecimal digits."""
    return isinstance(value, str) and len(value) == 40 and set(value) <= _HEX


def _is_hex(value: object, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and set(value.lower()) <= _HEX


def _repository(value: object) -> str:
    parts = value.split("/") if isinstance(value, str) else []
    if len(parts) != 2 or not all(
        _REPO_PART.match(part) and "--" not in part and ".." not in part for part in parts
    ):
        raise ModelFetchError("huggingface must name a repository on Hugging Face, <owner>/<name>")
    return value


def _path(value: object) -> str:
    """A file's path in the repository: relative, ``/``-separated, with no
    ``..``, no part that starts with a dot, and no control character."""
    text = value if isinstance(value, str) else ""
    parts = text.split("/")
    if (
        not text or len(text) > MAX_PATH_LENGTH or "\\" in text or _CONTROL.search(text)
        or PurePosixPath(text).is_absolute()
        or any(not part or part.startswith(".") for part in parts)
    ):
        raise ModelFetchError(
            f"each file's path is relative, with no '..' and no part that starts with a dot, not {value!r}"
        )
    return text


def _file(raw: object) -> FetchedFile:
    """One file of the Hugging Face form: its path in the repository and its
    digest."""
    if isinstance(raw, dict) and ("url" in raw or "size" in raw):
        raise ModelFetchError(
            "a fetch names huggingface and revision, or a url for each of its files, never both"
        )
    if not isinstance(raw, dict) or "path" not in raw or set(raw) - {"path", "sha256", "gitSha1"}:
        raise ModelFetchError("each file is an object with a path and its sha256 or its gitSha1")
    path = _path(raw["path"])
    sha256, git_sha1 = raw.get("sha256"), raw.get("gitSha1")
    if (sha256 is None) == (git_sha1 is None):
        raise ModelFetchError(f"{path} names one digest: sha256 for a Git LFS file, gitSha1 for any other")
    if sha256 is not None and not _is_hex(sha256, 64):
        raise ModelFetchError(f"{path}: sha256 is 64 hexadecimal digits")
    if git_sha1 is not None and not _is_hex(git_sha1, 40):
        raise ModelFetchError(f"{path}: gitSha1 is 40 hexadecimal digits")
    return FetchedFile(
        path=path,
        sha256=sha256.lower() if sha256 is not None else None,
        git_sha1=git_sha1.lower() if git_sha1 is not None else None,
    )


def _url(value: object, path: str) -> str:
    """*value*, the URL the file *path* of the URL form downloads from: https,
    at most :data:`MAX_URL_LENGTH` characters of RFC 3986's (:data:`_URL`),
    its host a name of two labels or more, the last not a number, and so no
    address, with a port, if any, from 1 to 65535. Every HTTP client Curio
    sends through reads such a URL one way, the way ``egress_policy`` reads
    it (its ``split_unambiguous`` and ``url_origin``), which takes more: its
    host and port are the ones the egress policy checks."""
    text = value if isinstance(value, str) else ""
    found = _URL.fullmatch(text) if len(text) <= MAX_URL_LENGTH else None
    host = found.group("host").lower() if found is not None else ""
    labels = host.split(".")
    port = found.group("port") if found is not None else None
    if (
        found is None or len(host) > _MAX_HOST_LENGTH or len(labels) < 2
        or not all(_HOST_LABEL.fullmatch(label) for label in labels) or labels[-1].isdigit()
        or (port is not None and not 0 < int(port) <= 65535)
    ):
        raise ModelFetchError(
            f"{path}: url is an https URL of a host named by its name, up to {MAX_URL_LENGTH} characters, "
            "with no user name, password, fragment, whitespace or backslash"
        )
    return text


def _url_file(raw: object) -> FetchedFile:
    """One file of the URL form: its file name, the URL it downloads from, its
    size in bytes and its sha256."""
    if not isinstance(raw, dict) or "path" not in raw:
        raise ModelFetchError("each file fetched by its url is an object of its path, url, size and sha256")
    path = _path(raw["path"])
    if "/" in path:
        raise ModelFetchError(f"{path}: a file fetched by its url is named by one file name, with no '/'")
    if "gitSha1" in raw:
        raise ModelFetchError(f"{path}: a file fetched by its url names its sha256, never a gitSha1")
    if set(raw) != _URL_FILE_KEYS:
        raise ModelFetchError(f"{path} is an object of its path, url, size and sha256, not of {sorted(raw)}")
    sha256 = raw["sha256"]
    if not _is_hex(sha256, 64):
        raise ModelFetchError(f"{path}: sha256 is 64 hexadecimal digits")
    size = raw["size"]
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_URL_FETCH_BYTES:
        raise ModelFetchError(f"{path}: size is its number of bytes, from 1 to {MAX_URL_FETCH_BYTES}")
    return FetchedFile(path=path, sha256=sha256.lower(), url=_url(raw["url"], path), size=size)


def _files(listed: object, read) -> tuple[FetchedFile, ...]:
    """The files a block's ``files`` lists, each read with *read*: 1 to
    :data:`MAX_FILES` of them, no path twice, and no path the folder of
    another."""
    if not isinstance(listed, list) or not 0 < len(listed) <= MAX_FILES:
        raise ModelFetchError(f"files must list 1 to {MAX_FILES} files")
    files = tuple(read(item) for item in listed)
    paths = [item.path for item in files]
    if len(set(paths)) != len(paths):
        raise ModelFetchError("files lists a path twice")
    folders = {"/".join(path.split("/")[:end]) for path in paths for end in range(1, path.count("/") + 1)}
    clash = sorted(folders & set(paths))
    if clash:
        raise ModelFetchError(f"files lists {clash[0]} as a file and as the folder of another")
    return files


def parse_fetch(raw: object) -> ModelFetch:
    """A checked :class:`ModelFetch` from *raw*, a model block's ``fetch``:
    the Hugging Face form when it names ``huggingface`` or ``revision``, the
    URL form when it names neither."""
    if not isinstance(raw, dict) or set(raw) - _KEYS:
        raise ModelFetchError(f"must be an object of {sorted(_KEYS)}")
    if "huggingface" not in raw and "revision" not in raw:
        files = _files(raw.get("files"), _url_file)
        total = sum(item.size for item in files)
        if total > MAX_URL_FETCH_BYTES:
            raise ModelFetchError(
                f"the files fetched by their urls add up to {total} bytes, over the {MAX_URL_FETCH_BYTES} "
                "(2 GiB) they may add up to"
            )
        return ModelFetch(huggingface=None, revision=None, files=files)
    repository = _repository(raw.get("huggingface"))
    revision = raw.get("revision")
    if not is_commit(revision):
        raise ModelFetchError("revision must be a full commit hash, 40 lowercase hexadecimal digits")
    return ModelFetch(huggingface=repository, revision=revision, files=_files(raw.get("files"), _file))


def check_fetched_entry(entry: str, runtime: str) -> None:
    """Refuse an entry the fetched files cannot land in: a fetched model's
    runtime is one of :data:`FETCHED_RUNTIMES`, and its entry is a folder
    directly under ``models/``."""
    if runtime not in FETCHED_RUNTIMES:
        raise ModelFetchError(
            "fetch fills a folder of weights: the model's runtime is " + " or ".join(FETCHED_RUNTIMES)
        )
    parts = entry.split("/")
    if len(parts) != 2 or parts[0] != MODELS_DIR or not parts[1] or parts[1].startswith("."):
        raise ModelFetchError(
            f"the entry of a fetched model is a folder directly under {MODELS_DIR}/, such as {MODELS_DIR}/checkpoint"
        )


def check_fetched_size(fetch: ModelFetch, size_bytes: object) -> None:
    """Refuse a URL form whose files' sizes do not add up to *size_bytes*,
    the model block's ``sizeBytes``, the size the Model Catalog shows. Each
    file of the Hugging Face form is bounded by ``sizeBytes`` itself, which
    it may name as it will."""
    if not fetch.by_url:
        return
    total = sum(item.size for item in fetch.files)
    if isinstance(size_bytes, bool) or size_bytes != total:
        raise ModelFetchError(
            f"the model's sizeBytes is {size_bytes!r}, not {total}, the sum of the sizes its files name"
        )


def fetch_dict(fetch: ModelFetch) -> dict:
    """*fetch* as a manifest holds it, in its own form."""
    if fetch.by_url:
        return {"files": [
            {"path": item.path, "url": item.url, "size": item.size, "sha256": item.sha256} for item in fetch.files
        ]}
    files = []
    for item in fetch.files:
        entry = {"path": item.path}
        if item.sha256 is not None:
            entry["sha256"] = item.sha256
        else:
            entry["gitSha1"] = item.git_sha1
        files.append(entry)
    return {"huggingface": fetch.huggingface, "revision": fetch.revision, "files": files}


def package_root(weights_dir, package_id: str, major: int) -> Path:
    """The folder of ``--model-weights-dir`` (*weights_dir*) that holds the
    fetched weights of package *package_id* at *major*: a folder per key of
    them (:func:`fetched_root`)."""
    return Path(weights_dir) / f"{package_id}@{major}"


def fetched_root(weights_dir, package_id: str, major: int, key: str) -> Path:
    """The folder of ``--model-weights-dir`` (*weights_dir*) that holds the
    weights a block of package *package_id* at *major* names, *key* being the
    block's folder key (:attr:`ModelFetch.key`, its revision or the digest of
    the files a URL form names), laid out as the package's own folder: its
    entry, ``models/<name>/``, is under it. Stacks that share *weights_dir*
    and run other versions of the package so keep their own files, and share
    one download of the same files."""
    return package_root(weights_dir, package_id, major) / key


def placed_elsewhere(
    root: Path, entry: str, item: FetchedFile, *, own: Path, check_unstamped: bool = True,
) -> Path | None:
    """*item*'s file as another folder of its package holds it, *root* being
    the folder of its block's key under ``--model-weights-dir``
    (:func:`fetched_root`), or None: the file a first use, or the
    fetch script, links into *root* (:func:`link_into_place`) rather than
    download again. Looked for first where a Curio before folders per
    revision placed it, the package's folder's own *entry*, then in each
    other key's folder, then in *own*, the catalog's copy of the package,
    where a Curio with no ``--model-weights-dir`` keeps it, when that is on
    *root*'s disk, as a link needs. It must be a regular file there, a link
    never, stamped with the digest *item* names (:func:`is_stamped`). With
    *check_unstamped*, a file a Curio before stamps placed in the earlier
    folder or in *own* is hashed once, and stamped when it matches
    (:func:`checked_in_place`); without it, nothing is read but stamps, and
    nothing is written."""
    root = Path(root)
    package = root.parent
    try:
        others = sorted(
            folder for folder in package.iterdir()
            if folder.name != root.name and is_commit(folder.name)
            and stat.S_ISDIR(os.lstat(folder).st_mode)
        )
    except OSError:
        others = []
    # Each folder, and whether a Curio before stamps may have placed the file in it.
    folders = [(package, True), *((folder, False) for folder in others)]
    if _on_one_disk(own, root):
        folders.append((Path(own), True))
    for folder, before_stamps in folders:
        candidate = folder / entry / item.path
        try:
            if not stat.S_ISREG(os.lstat(candidate).st_mode):
                continue
            found = (
                checked_in_place(candidate, item) if before_stamps and check_unstamped
                else is_stamped(candidate, item)
            )
        except OSError:
            continue
        if found:
            return candidate
    return None


def _on_one_disk(held: Path, root: Path) -> bool:
    """Whether a file under *held* can be linked into *root*, which need not
    be there yet."""
    while not os.path.lexists(root):
        root = root.parent
    try:
        return os.stat(held).st_dev == os.stat(root).st_dev
    except OSError:
        return False


def link_into_place(source: Path, target: Path, item: FetchedFile) -> None:
    """Put *source*, *item*'s file another folder holds
    (:func:`placed_elsewhere`), at *target* too, as a hard link: no byte is
    copied, and the folder it was found in keeps it for whoever reads it
    there. What was at *target* goes first (:func:`discard`); the link is
    stamped once in place. Curio never writes a placed file again, only
    puts another in its place, so the two names keep the same bytes. Raises
    ``OSError``, for a file system that links no file among others, or a
    *source* another download replaced meanwhile, leaving nothing at
    *target*."""
    source, target = Path(source), Path(target)
    discard(target)
    os.link(source, target)
    try:
        linked, found = os.lstat(target), os.lstat(source)
        same = (linked.st_ino, linked.st_dev) == (found.st_ino, found.st_dev) and is_stamped(source, item)
    except OSError:
        same = False
    if not same:
        # Not the file whose stamp names the digest: another took its place.
        discard(target)
        raise OSError(f"{source} was replaced while it was linked")
    write_stamp(target, item)


def source_url(fetch: ModelFetch, path: str) -> str:
    """Where the file *path* of *fetch* downloads from: the URL the URL form
    names for it, or where Hugging Face serves it in *fetch*'s repository at
    its revision."""
    if fetch.by_url:
        for item in fetch.files:
            if item.path == path:
                return item.url
        raise ModelFetchError(f"the fetch lists no file {path}")
    return f"{HUGGING_FACE}/{fetch.huggingface}/resolve/{fetch.revision}/{urllib.parse.quote(path)}"


def git_blob_sha1(path: Path) -> str:
    """The git blob hash of the file at *path*: the ``gitSha1`` Hugging Face
    lists for a file that is not in Git LFS."""
    digest = hashlib.sha1(b"blob %d\0" % Path(path).stat().st_size, usedforsecurity=False)
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_of(path: Path, item: FetchedFile, *, sha256: str | None = None) -> tuple[str, str, str]:
    """``(kind, digest, expected)`` of the file at *path*, of the kind *item*
    names: its ``sha256``, or its git blob hash. *sha256*, when given, is the
    file's sha256 already computed as it streamed, so a big file is not read
    again."""
    if item.sha256 is not None:
        return "sha256", sha256 or sha256_of(path), item.sha256
    return "git blob sha1", git_blob_sha1(path), item.git_sha1


def stamp_path(target: Path) -> Path:
    """The stamp of the placed file *target*: ``.<name>.digest`` beside it."""
    target = Path(target)
    return target.with_name(f".{target.name}{STAMP_SUFFIX}")


def stamp_text(item: FetchedFile) -> str:
    """What the stamp of *item*'s file holds: the digest it was checked
    against, as the block names it, ``sha256 <hex>`` or ``gitSha1 <hex>``."""
    if item.sha256 is not None:
        return f"sha256 {item.sha256}\n"
    return f"gitSha1 {item.git_sha1}\n"


def is_stamped(target: Path, item: FetchedFile) -> bool:
    """Whether *target* is *item*'s file as placed: there, and stamped with
    the digest *item* names. Reads the stamp, never the file."""
    target = Path(target)
    try:
        with open(stamp_path(target), encoding="utf-8") as handle:
            stamp = handle.read(_STAMP_MAX)
    except (OSError, ValueError):
        return False
    return stamp == stamp_text(item) and target.is_file()


def write_stamp(target: Path, item: FetchedFile) -> None:
    """Stamp *target*, *item*'s file, once it is in place and checked: the
    stamp is written to a temporary file beside it, made readable by every
    account as the file is (:data:`FILE_MODE`), and renamed into place.
    Raises ``OSError``."""
    path = stamp_path(target)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".part")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as sink:
            sink.write(stamp_text(item))
        os.chmod(name, FILE_MODE)
        os.replace(name, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def discard(target: Path) -> None:
    """Remove *target* and its stamp, before *target* downloads again: a file
    that is not the one its block names is never left where a node reads.
    Raises ``OSError``."""
    stamp_path(target).unlink(missing_ok=True)
    Path(target).unlink(missing_ok=True)


def checked_in_place(target: Path, item: FetchedFile) -> bool:
    """Whether *target* may be read as *item*'s file, checked once if need
    be: stamped with the digest *item* names (:func:`is_stamped`), or there
    with no stamp, placed by hand or before stamps, and of that digest,
    which then stamps it. False for a file whose stamp names another digest,
    for one that does not match, and for no file: each downloads again.
    Raises ``OSError`` from reading the file or writing its stamp."""
    if is_stamped(target, item):
        return True
    target = Path(target)
    if not target.is_file() or os.path.lexists(stamp_path(target)):
        return False
    _kind, actual, expected = digest_of(target, item)
    if actual != expected:
        return False
    write_stamp(target, item)
    return True

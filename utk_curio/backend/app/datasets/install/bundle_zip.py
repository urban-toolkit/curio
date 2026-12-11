"""Import a zip Curio exported as a bundle dataset (#1335).

A zip with ``bundle.json`` at its top is one a bundle's Export wrote, or a
Data Export node fed several values (``sandbox/util/bundle_zip.py``), and Import
dataset adds it back as a bundle of the same parts, labels, keys and container.
Its parts are stored under ``data/parts/``, under names minted here as the
computed bundles' are (``<index>_<kind>.<ext>``), never under the zip's own:
a table's CSV, a GeoDataFrame's GeoJSON and a raster's GeoTIFF as they are,
and a value its ``bundle.json`` holds as a ``{"value": ...}`` file (a list or
a dict as itself, as a computed bundle keeps one), in compact JSON of at most
:data:`MAX_MANIFEST_BYTES`, each read back as ``curio_load_data`` reads a
bundle's part.

The zip is opened and read through the shared extractor
(``common/safe_archive.py``), its list of members in at most
``safe_archive.MAX_ZIP_DIRECTORY_BYTES``, under the caps a Discovery
download's archive has (``archives.caps``), and
``bundle.json`` must describe exactly what the zip holds, in at most
:data:`MAX_MANIFEST_BYTES` bytes and :data:`MAX_BUNDLE_PARTS` parts, and the
``bundle.json`` Curio keeps of it must take at most :data:`MAX_MANIFEST_BYTES`
too, nested no deeper than Curio writes it (:func:`install`). A member whose name
climbs out of the zip or is a link, a part file in a folder, a file it does
not list, one it lists and the zip does not hold, a file whose extension is
not its kind's, or a ``bundle.json`` that is not one is refused, saying what
is wrong; nothing is stored.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES
from utk_curio.common import json_text

#: The zip's index of its parts, at its top (``bundle_zip.BUNDLE_FILE``).
BUNDLE_FILE = "bundle.json"

#: The most parts a zip's ``bundle.json`` may list, each a file Curio
#: writes. Its size is held to ``protocol.MAX_MANIFEST_BYTES`` (16 MiB),
#: told from the zip's directory before it is read.
MAX_BUNDLE_PARTS = 1_000

#: The extensions a part file of each kind may end in, the format it is
#: stored as, and the extension it is stored under.
FILE_KINDS = {
    "dataframe": ((".csv",), "csv", ".csv"),
    "geodataframe": ((".geojson", ".json"), "geojson", ".geojson"),
    "raster": ((".tif", ".tiff"), "geotiff", ".tif"),
}
#: The kinds of a value ``bundle.json`` holds, and those kept as ``{"value": ...}``.
VALUE_KINDS = frozenset({"null", "bool", "int", "float", "str", "list", "dict"})
SCALAR_KINDS = frozenset({"null", "bool", "int", "float", "str"})

#: Files every archiver leaves behind, skipped wherever they are.
_LITTER_NAMES = frozenset({"__macosx", "thumbs.db", "desktop.ini"})


class BundleZipRefused(ValueError):
    """A zip with a ``bundle.json`` that cannot be imported as a bundle."""


def holds_bundle(zip_bytes: bytes) -> bool:
    """Whether the zip *zip_bytes* has a ``bundle.json`` at its top. False
    for a file that is no zip, and for a zip ``safe_archive.open_zip``
    refuses, one whose list of members takes more than
    ``safe_archive.MAX_ZIP_DIRECTORY_BYTES``."""
    import io

    from utk_curio.backend.app.common import safe_archive

    try:
        with safe_archive.open_zip(io.BytesIO(zip_bytes)) as zf:
            return any(info.filename == BUNDLE_FILE for info in zf.infolist())
    except (zipfile.BadZipFile, OSError, safe_archive.ArchiveRefused):
        return False


def _kind_of(value) -> str:
    from utk_curio.sandbox.util.codec import detect_kind

    return detect_kind(value)


def _check_parts(spec: Any) -> tuple[str, list[dict[str, Any]]]:
    """The container and the parts *spec*, the zip's ``bundle.json``, records,
    in index order, or :class:`BundleZipRefused`."""
    from utk_curio.sandbox.util.catalog_helpers import bundle_container

    if not isinstance(spec, dict) or not isinstance(spec.get("parts"), list) or not spec["parts"]:
        raise BundleZipRefused("its bundle.json lists no parts")
    if len(spec["parts"]) > MAX_BUNDLE_PARTS:
        raise BundleZipRefused(
            f"its bundle.json lists {len(spec['parts']):,} parts, more than the {MAX_BUNDLE_PARTS:,} Curio imports"
        )
    if spec.get("version") != 1:
        raise BundleZipRefused(f"its bundle.json is a version {spec.get('version')} bundle, and Curio reads version 1")
    parts = spec["parts"]
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get("index"), int) or isinstance(part.get("index"), bool):
            raise BundleZipRefused("its bundle.json lists a part with no index")
        if not isinstance(part.get("label"), str):
            raise BundleZipRefused(f"its bundle.json lists part {part['index']} with no label")
    if sorted(part["index"] for part in parts) != list(range(len(parts))):
        raise BundleZipRefused("its bundle.json numbers its parts other than 0, 1, 2 and on")
    parts = sorted(parts, key=lambda part: part["index"])
    try:
        bundle_container(spec, parts)
    except ValueError as exc:
        raise BundleZipRefused(str(exc)) from exc
    for part in parts:
        label, kind = part["label"], part.get("kind")
        if kind in FILE_KINDS:
            if "value" in part:
                raise BundleZipRefused(f"the part {label!r} is a {kind}, which is a file of the zip, not a value")
            name = part.get("file")
            if not isinstance(name, str) or not name:
                raise BundleZipRefused(f"the part {label!r} is a {kind} and names no file")
            if "/" in name or "\\" in name or name == BUNDLE_FILE:
                raise BundleZipRefused(f"bundle.json lists {name!r}, which is not a file at the top of the zip")
            endings = FILE_KINDS[kind][0]
            if not name.lower().endswith(endings):
                raise BundleZipRefused(
                    f"the part {label!r} is a {kind}, whose file ends in {' or '.join(endings)}, "
                    f"and its file is {name!r}"
                )
        elif kind in VALUE_KINDS:
            if "file" in part or "value" not in part:
                raise BundleZipRefused(f"the part {label!r} is a {kind}, which bundle.json holds as its value")
            if _kind_of(part["value"]) != kind:
                raise BundleZipRefused(f"the part {label!r} is a {kind}, and its value is not one")
        else:
            raise BundleZipRefused(f"the part {label!r} is a {kind!r}, which a bundle does not hold")
    files = [part["file"] for part in parts if part["kind"] in FILE_KINDS]
    if len(set(files)) != len(files):
        raise BundleZipRefused("its bundle.json lists one file for two parts")
    return spec.get("container") or "tuple", parts


def _members(zf: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """The files of the zip by name, every name checked, archivers' litter
    left out, or :class:`BundleZipRefused`."""
    from utk_curio.backend.app.common import safe_archive
    from utk_curio.backend.app.discovery.application import archives

    files = [info for info in zf.infolist() if not info.is_dir()]
    if len(files) > archives.MAX_ARCHIVE_MEMBERS:
        raise BundleZipRefused(
            f"it holds {len(files):,} files, more than the {archives.MAX_ARCHIVE_MEMBERS:,} Curio unpacks"
        )
    found: dict[str, zipfile.ZipInfo] = {}
    for info in files:
        try:
            segments = safe_archive.member_segments(info.filename)
        except safe_archive.ArchiveRefused as exc:
            raise BundleZipRefused(str(exc)) from exc
        if safe_archive.is_symlink(info):
            raise BundleZipRefused(f"archive member {info.filename!r} is a symbolic link")
        if safe_archive.is_encrypted(info):
            raise BundleZipRefused(f"archive member {info.filename!r} is password-protected")
        if any(segment.startswith(".") or segment.lower() in _LITTER_NAMES for segment in segments):
            continue
        found["/".join(segments)] = info
    return found


def unpack(archive: Path, work: Path) -> dict[str, Any]:
    """Check the zip at *archive* and stage its parts in *work*/``parts``,
    under minted names. Returns the dataset's ``bundle.json``, whose files
    name the staged parts under ``data/parts/``. A value ``bundle.json``
    holds is staged as compact JSON. Raises :class:`BundleZipRefused`
    saying what is wrong: a ``bundle.json`` larger than
    :data:`MAX_MANIFEST_BYTES`, as the zip's directory gives its size,
    before any of it is read, and a value whose compact JSON would take more
    than :data:`MAX_MANIFEST_BYTES`, before its file is written."""
    from utk_curio.backend.app.common import safe_archive
    from utk_curio.backend.app.datasets.domain.constants import TIFF_SIGNATURES
    from utk_curio.backend.app.discovery.application import archives
    from utk_curio.common import json_zlib

    try:
        zf = safe_archive.open_zip(archive)
    except safe_archive.ArchiveRefused as exc:
        raise BundleZipRefused(str(exc)) from exc
    except (zipfile.BadZipFile, OSError) as exc:
        raise BundleZipRefused(f"the zip could not be read ({exc})") from exc
    with zf:
        members = _members(zf)
        if members[BUNDLE_FILE].file_size > MAX_MANIFEST_BYTES:
            raise BundleZipRefused(f"its bundle.json is larger than {json_zlib.limit_in_words(MAX_MANIFEST_BYTES)}")
        budget = safe_archive.Budget(archives.caps())
        staged = work / "parts"
        staged.mkdir(parents=True)
        try:
            safe_archive.copy_member(zf, members[BUNDLE_FILE], work / BUNDLE_FILE, budget)
            spec = json_text.loads((work / BUNDLE_FILE).read_text(encoding="utf-8"))
        except safe_archive.ArchiveRefused as exc:
            raise BundleZipRefused(str(exc)) from exc
        except json_text.NestedTooDeep as exc:
            raise BundleZipRefused("its bundle.json is nested too deep to read") from exc
        except (UnicodeDecodeError, ValueError) as exc:
            raise BundleZipRefused("its bundle.json is not JSON") from exc
        container, parts = _check_parts(spec)
        listed = {part["file"] for part in parts if part["kind"] in FILE_KINDS}
        for name in members:
            if name != BUNDLE_FILE and name not in listed:
                raise BundleZipRefused(f"it holds {name!r}, which bundle.json does not list")
        stored = []
        for part in parts:
            kind = part["kind"]
            entry = {"index": part["index"], **({"key": part["key"]} if "key" in part else {}), "label": part["label"], "kind": kind}
            if kind in FILE_KINDS:
                if part["file"] not in members:
                    raise BundleZipRefused(f"bundle.json lists {part['file']!r}, which the zip does not hold")
                _endings, fmt, suffix = FILE_KINDS[kind]
                target = staged / f"{part['index']:02d}_{kind}{suffix}"
                try:
                    safe_archive.copy_member(zf, members[part["file"]], target, budget)
                except safe_archive.ArchiveRefused as exc:
                    raise BundleZipRefused(str(exc)) from exc
                if kind == "raster":
                    with open(target, "rb") as handle:
                        if handle.read(4) not in TIFF_SIGNATURES:
                            raise BundleZipRefused(f"the part {part['label']!r} is a raster, and {part['file']!r} is not a TIFF")
            else:
                fmt = "json"
                target = staged / f"{part['index']:02d}_{kind}.json"
                value = {"value": part["value"]} if kind in SCALAR_KINDS else part["value"]
                # Compact: indented, a value nested deep takes many times the
                # bytes its bundle.json gave it.
                text = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                if len(text) > MAX_MANIFEST_BYTES:
                    raise BundleZipRefused(
                        f"its part {part['label']!r}, as Curio keeps it, would be larger than "
                        f"{json_zlib.limit_in_words(MAX_MANIFEST_BYTES)}"
                    )
                target.write_bytes(text)
            entry.update(format=fmt, file=f"data/parts/{target.name}")
            stored.append(entry)
    return {"version": 1, "container": container, "parts": stored}


def install(user_key: str, archive: Path, *, title: str, source_updated_at: str | None = None,
            discovery_source: dict | None = None):
    """Add the bundle the zip at *archive* holds to the account's store, as an
    import (``installer._install_imported``), its ``bundle.json`` written as
    Curio keeps one: indented, naming the parts as they are stored. One that
    would take more than :data:`MAX_MANIFEST_BYTES` so is refused, as a
    node's bundle's is (``bundle._refuse_a_large_bundle_json``), and so is
    one nested deeper than Curio writes it indented, about 1,000 levels, as
    a part's ``key`` can be. Raises :class:`BundleZipRefused` before anything
    is stored."""
    import tempfile

    from utk_curio.backend.app.datasets.install.installer import _install_imported
    from utk_curio.common.json_zlib import limit_in_words

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        spec = unpack(archive, work)
        # Written as the bytes measured here: in text mode, a line break
        # takes two bytes on Windows.
        try:
            kept = json_text.dumps(spec, indent=2, ensure_ascii=False).encode("utf-8")
        except json_text.TooDeepToWrite as exc:
            # Indented, it is written by json's encoder in Python, a frame a
            # level: a part's key can nest deeper than the stack takes.
            raise BundleZipRefused("its bundle.json, as Curio keeps it, would be nested too deep to write") from exc
        if len(kept) > MAX_MANIFEST_BYTES:
            raise BundleZipRefused(
                f"its bundle.json, as Curio keeps it, would be larger than {limit_in_words(MAX_MANIFEST_BYTES)}"
            )

        def place(data_path: Path) -> None:
            parts = data_path.parent / "parts"
            parts.mkdir()
            for staged in sorted((work / "parts").iterdir()):
                shutil.move(str(staged), parts / staged.name)
            data_path.write_bytes(kept)

        count = len(spec["parts"])
        return _install_imported(
            user_key,
            place,
            BUNDLE_FILE,
            "bundle",
            title=title,
            source_updated_at=source_updated_at,
            discovery_source=discovery_source,
            description=f"A bundle of {count} part{'s' if count != 1 else ''} imported by the user.",
        )

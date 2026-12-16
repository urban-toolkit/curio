"""What the rows of a saved output's data file name, read from its file: the
media URLs they hold, which the output's media record keeps
(``backend/app/datasets/install/media_records.py``), and a carried table's
``path`` values, pointed at the account a copy goes into
(``backend/app/datasets/install/carry.py``).

The backend reads such a file in place only as far as the caps below allow,
each told from the file's own bytes before a row is read. Past them it asks
the read ``media.refs`` or ``carry.paths`` (``kinds.media_refs``,
``kinds.carry_paths``), made in a process of its own when isolation is on,
which reads the file with these functions, uncapped.
"""
from __future__ import annotations

import json
import os
import re
import struct

#: What a media URL starts with (``collections.media_url``).
MEDIA_URL_START = "/api/datasets/"

#: The most bytes of a Parquet file's footer the backend reads in place:
#: 16 MiB. Its length is the file's last 8 bytes (:func:`footer_length`).
MAX_FOOTER_BYTES = 16 << 20

#: The most bytes of text one row group of a Parquet file may hold for the
#: backend to read its media URLs in place: 64 MiB, as its footer tells it
#: (:func:`text_group_bytes`).
MAX_TEXT_GROUP_BYTES = 64 << 20

#: The most bytes of a Parquet file's decode sidecar the backend parses in
#: place: 1 MiB.
MAX_SIDECAR_BYTES = 1 << 20

#: The bytes Arrow holds for each value of a text column it reads as a
#: dictionary, beside the column's uncompressed bytes: the value's index,
#: and the offset of a value in the dictionary.
VALUE_BYTES = 8

#: The suffix of a Parquet file's decode sidecar, which names its object
#: columns stored as JSON text (``codec.PARQUET_DECODE_SIDECAR_SUFFIX``).
DECODE_SIDECAR_SUFFIX = ".decode.json"

#: The file ``carry.paths`` writes: the carried table with its paths pointed.
PATHS_FILE = "paths.parquet"

#: How many rows of a Parquet file are read at a time.
BATCH_ROWS = 65_536

#: How many bytes of a JSON file :func:`may_name_media` reads at a time.
CHUNK_BYTES = 1 << 20

#: A path in a run's own folder, ``<media>/kept/<name>/<the file>``: the
#: folder's name and the file's place in it.
RUN_FILE_RE = re.compile(r"^.*[/\\]kept[/\\](k[0-9a-f]{32})[/\\](.+)$")

#: A character of a media URL's start as JSON can write it by its code:
#: a backslash, ``u00``, and two hex digits from 20 to 7F.
_BY_ITS_CODE = re.compile(rb"\\u00[2-7][0-9A-Fa-f]")

#: How many bytes of one chunk :func:`may_name_media` reads again with the
#: next, so a text that spans two chunks is found: one less than the
#: longest it looks for.
_OVERLAP = len(MEDIA_URL_START) - 1


class PastTheCaps(Exception):
    """A Parquet file the backend does not read in place
    (:func:`refs_in_parquet`): its footer, a row group's text or its decode
    sidecar is past its cap, or a column holds text in lists, structs or
    maps. A read reads it (``kinds.media_refs``)."""


# ---------------------------------------------------------------------------
# The media URLs the rows hold
# ---------------------------------------------------------------------------

def may_name_media(path) -> bool:
    """Whether the bytes of the JSON file at *path* can name a media URL:
    they hold :data:`MEDIA_URL_START`, a backslash before a slash, or a
    character written by its code (:data:`_BY_ITS_CODE`), the forms JSON
    can write the characters of that start in. A JSON text whose bytes hold
    none of them holds no string that starts so, so no media URL
    (``collections.media_ref``). Read :data:`CHUNK_BYTES` at a time, none
    of it parsed."""
    start = MEDIA_URL_START.encode("ascii")
    held = b""
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK_BYTES)
            if not chunk:
                return False
            window = held + chunk
            if start in window or b"\\/" in window or (b"\\u00" in window and _BY_ITS_CODE.search(window)):
                return True
            held = window[-_OVERLAP:]


def refs_in_json(path, *, compressed=False) -> set:
    """``(collection, file id, run's folder or None)`` of each media URL the
    JSON file at *path* holds (``collections.media_refs``), parsed whole as
    UTF-8 after the mark a parse of JSON in the sandbox asks first
    (``geo_open.require``). With *compressed*, a dict or list output the
    store keeps compressed (``<id>.json.zlib``), decompressed first up to
    ``json_zlib.MAX_JSON_BYTES`` (``json_zlib.decompressed``), which raises
    for one that holds more."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.collections import media_refs

    geo_open.require("json")
    if compressed:
        from utk_curio.common import json_zlib

        text = json_zlib.decompressed(path, json_zlib.MAX_JSON_BYTES).decode("utf-8")
        return {tuple(ref) for ref in media_refs(json.loads(text))}
    with open(path, encoding="utf-8") as handle:
        return {tuple(ref) for ref in media_refs(json.load(handle))}


def footer_length(handle) -> int:
    """The length of the footer of the Parquet file open as *handle*, which
    its last 8 bytes tell: that length, then ``PAR1``. Raises ``ValueError``
    for a file that does not end so."""
    size = os.fstat(handle.fileno()).st_size
    if size < 12:
        raise ValueError("this file is too short to be a Parquet file")
    handle.seek(size - 8)
    tail = handle.read(8)
    if len(tail) != 8 or tail[4:] != b"PAR1":
        raise ValueError("this file does not end as a Parquet file does")
    return struct.unpack("<I", tail[:4])[0]


def text_group_bytes(metadata, columns) -> int:
    """The most bytes the text of one row group of the Parquet file whose
    footer is *metadata* takes once read, of its columns named *columns*,
    each read as a dictionary (:func:`refs_in_parquet`): each column
    chunk's uncompressed bytes, and :data:`VALUE_BYTES` for each of its
    values."""
    most = 0
    for index in range(metadata.num_row_groups):
        group = metadata.row_group(index)
        held = 0
        for at in range(group.num_columns):
            chunk = group.column(at)
            if chunk.path_in_schema in columns:
                held += chunk.total_uncompressed_size + VALUE_BYTES * chunk.num_values
        most = max(most, held)
    return most


def refs_in_parquet(path, *, capped=True) -> set:
    """``(collection, file id, run's folder or None)`` of each media URL the
    rows of the Parquet file at *path* hold: its text columns' values, the
    JSON of those its decode sidecar names as object columns, and the text
    of its columns of lists, structs and maps, read :data:`BATCH_ROWS` rows
    at a time, a text column as a dictionary, so a value many rows repeat is
    read once.

    With *capped*, as the backend reads it in place: a file whose footer is
    past :data:`MAX_FOOTER_BYTES`, whose row group holds more than
    :data:`MAX_TEXT_GROUP_BYTES` of text (:func:`text_group_bytes`), whose
    decode sidecar is past :data:`MAX_SIDECAR_BYTES`, or that holds text in
    lists, structs or maps raises :class:`PastTheCaps` before a row is
    read."""
    import pyarrow.parquet as pq

    with open(path, "rb") as handle:
        if capped and footer_length(handle) > MAX_FOOTER_BYTES:
            raise PastTheCaps(f"its footer is past {MAX_FOOTER_BYTES} bytes")
        handle.seek(0)
        metadata = pq.read_metadata(handle)
        schema = metadata.schema.to_arrow_schema()
        flat = [field.name for field in schema if _is_text(field.type)]
        nested = [field.name for field in schema if not _is_text(field.type) and _holds_text(field.type)]
        if not flat and not nested:
            return set()
        if capped and nested:
            raise PastTheCaps("a column holds text in lists, structs or maps")
        if capped and text_group_bytes(metadata, set(flat)) > MAX_TEXT_GROUP_BYTES:
            raise PastTheCaps(f"a row group holds more than {MAX_TEXT_GROUP_BYTES} bytes of text")
        encoded = _encoded_columns(path, capped=capped)
        handle.seek(0)
        parquet = pq.ParquetFile(handle, metadata=metadata, read_dictionary=flat)
        try:
            found: set = set()
            for batch in parquet.iter_batches(batch_size=BATCH_ROWS, columns=flat + nested):
                for name, column in zip(batch.schema.names, batch.columns):
                    found |= _refs_in_column(column, encoded=name in encoded)
            return found
        finally:
            parquet.close()


def _encoded_columns(path, *, capped) -> set:
    """The columns of the Parquet file at *path* stored as JSON text, as its
    decode sidecar (``<file>.decode.json``) names them; none when it has
    none, or one that cannot be read or does not parse. With *capped*, a
    sidecar past :data:`MAX_SIDECAR_BYTES` raises :class:`PastTheCaps`
    unparsed."""
    most = MAX_SIDECAR_BYTES + 1 if capped else -1
    try:
        with open(str(path) + DECODE_SIDECAR_SUFFIX, "rb") as handle:
            raw = handle.read(most)
    except OSError:
        return set()
    if capped and len(raw) > MAX_SIDECAR_BYTES:
        raise PastTheCaps(f"its decode sidecar is past {MAX_SIDECAR_BYTES} bytes")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return set()
    named = payload.get("encoded_object_columns") if isinstance(payload, dict) else None
    return {str(name) for name in named} if isinstance(named, list) else set()


def _is_text(kind) -> bool:
    """Whether a column of the Arrow type *kind* is text, or a dictionary
    of text."""
    import pyarrow as pa

    if pa.types.is_dictionary(kind):
        kind = kind.value_type
    return pa.types.is_string(kind) or pa.types.is_large_string(kind)


def _holds_text(kind) -> bool:
    """Whether a column of the Arrow type *kind* holds text: a string, or a
    list, struct, map or dictionary of them. A binary column, a feature's
    geometry among them, and a column of numbers hold no URL."""
    import pyarrow as pa

    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return True
    if pa.types.is_dictionary(kind):
        return _holds_text(kind.value_type)
    if pa.types.is_map(kind):
        return _holds_text(kind.key_type) or _holds_text(kind.item_type)
    if pa.types.is_list(kind) or pa.types.is_large_list(kind) or pa.types.is_fixed_size_list(kind):
        return _holds_text(kind.value_type)
    if pa.types.is_struct(kind):
        return any(_holds_text(kind.field(i).type) for i in range(kind.num_fields))
    return False


def _refs_in_column(column, *, encoded: bool) -> set:
    """The media URLs one batch of one column holds: a text column's values,
    a dictionary's values its rows use, the JSON they hold when *encoded*,
    or a nested column's values. Only the values that hold a media URL's
    start are read in Python."""
    import pyarrow as pa
    import pyarrow.compute as pc

    from utk_curio.sandbox.util.collections import media_ref, media_refs

    if pa.types.is_dictionary(column.type):
        column = column.dictionary.take(pc.unique(column.indices).drop_null())
    if not (pa.types.is_string(column.type) or pa.types.is_large_string(column.type)):
        return {tuple(ref) for ref in media_refs(column.to_pylist())}
    # JSON text holds a URL anywhere, a list's or a dict's; a URL column's
    # value is the URL.
    holds = pc.match_substring(column, MEDIA_URL_START) if encoded else pc.starts_with(column, MEDIA_URL_START)
    found: set = set()
    for value in pc.unique(pc.filter(column, holds)).to_pylist():
        if not isinstance(value, str):
            continue
        if encoded:
            try:
                found |= {tuple(ref) for ref in media_refs(json.loads(value))}
            except (ValueError, RecursionError):
                found |= {tuple(ref) for ref in media_refs(value)}
            continue
        ref = media_ref(value)
        if ref is not None:
            found.add(tuple(ref))
    return found


def named(refs) -> dict:
    """*refs*, ``(collection, file id, run's folder or None)`` each, as the
    read ``media.refs`` answers them: ``folders``, the runs' folders they
    name, and ``files``, each collection's files they name by the id of the
    file each is or was derived from, sorted."""
    files: dict = {}
    for collection, file_id, _kept in refs:
        if collection and file_id:
            files.setdefault(collection, set()).add(str(file_id).split("@", 1)[0])
    return {
        "folders": sorted({kept for _collection, _file, kept in refs if kept}),
        "files": {collection: sorted(ids) for collection, ids in sorted(files.items())},
    }


# ---------------------------------------------------------------------------
# A carried table's paths
# ---------------------------------------------------------------------------

def holds_text_paths(path):
    """Whether the Parquet file at *path* has a ``path`` column of text, as
    its schema says: True or False, read from a footer of at most
    :data:`MAX_FOOTER_BYTES`, or None for a footer past it, whose schema is
    not read here."""
    import pyarrow.parquet as pq

    with open(path, "rb") as handle:
        if footer_length(handle) > MAX_FOOTER_BYTES:
            return None
        handle.seek(0)
        return _text_paths(pq.read_schema(handle))


def _text_paths(schema) -> bool:
    """Whether the Arrow *schema*'s ``path`` column holds text."""
    import pyarrow as pa

    if "path" not in schema.names:
        return False
    kind = schema.field(schema.names.index("path")).type
    return pa.types.is_string(kind) or pa.types.is_large_string(kind)


def names_in(place: str) -> list | None:
    """The names of *place*, a file's place below a folder, one below the
    other: ``/`` between them, or this system's own separator (``os.sep``,
    ``os.altsep``), an empty or a ``.`` name left out, and a ``..`` taking
    off the name before it. None when a ``..`` would leave the folder."""
    for separator in (os.sep, os.altsep):
        if separator and separator != "/":
            place = place.replace(separator, "/")
    names: list = []
    for name in place.split("/"):
        if name == "..":
            if not names:
                return None
            names.pop()
        elif name not in ("", "."):
            names.append(name)
    return names


def path_in(kept_folder, kept: str, place: str) -> str | None:
    """The path of the file at *place* in the run's folder *kept* of the
    folder of runs' folders *kept_folder*, in an account's media folder, for
    its node to open, named with no filesystem call
    (``exec_folders.path_for_child``). *place* is the file's place below the
    run's folder (:func:`names_in`); None when it leaves the folder, or one
    of its names is not a plain one."""
    from utk_curio.sandbox.isolation import exec_folders

    names = names_in(place)
    if names is None:
        return None  # a place outside the run's folder: the value is left as it was
    try:
        return exec_folders.path_for_child(kept_folder, kept, *names)
    except exec_folders.LinkRefused:  # the value is left as it was
        return None


def pointed(value, kept_folder):
    """*value*, a ``path`` value of a carried table, pointed at the same
    file of the folder of runs' folders *kept_folder* when it lies in a
    run's own folder (:data:`RUN_FILE_RE`, :func:`path_in`); else as it
    was."""
    found = RUN_FILE_RE.match(value) if isinstance(value, str) else None
    if found is None:
        return value
    moved = path_in(kept_folder, found.group(1), found.group(2))
    return value if moved is None else moved


def paths_to_point(path, kept_folder) -> bool:
    """Whether a value of the ``path`` column of text of the Parquet file at
    *path* changes once pointed at *kept_folder* (:func:`pointed`), read
    :data:`BATCH_ROWS` rows at a time; False for a file with no such
    column."""
    import pyarrow.parquet as pq

    with pq.ParquetFile(path) as parquet:
        if not _text_paths(parquet.schema_arrow):
            return False
        for batch in parquet.iter_batches(batch_size=BATCH_ROWS, columns=["path"]):
            if any(pointed(value, kept_folder) != value for value in batch.column(0).to_pylist()):
                return True
    return False


def write_pointed(path, kept_folder, handle) -> None:
    """Write into the file open as *handle* the Parquet file at *path* with
    each ``path`` value pointed at *kept_folder* (:func:`pointed`), a row
    group at a time, its schema and its metadata as they were. Each write is
    the read's own (``reads.written_now``)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.sandbox.reads import written_now

    with pq.ParquetFile(path) as parquet:
        schema = parquet.schema_arrow
        at = schema.names.index("path")
        field = schema.field(at)
        with written_now():
            writer = pq.ParquetWriter(handle, schema)
        try:
            for index in range(parquet.metadata.num_row_groups):
                group = parquet.read_row_group(index)
                values = [pointed(value, kept_folder) for value in group.column(at).to_pylist()]
                with written_now():
                    writer.write_table(group.set_column(at, field, pa.array(values, type=field.type)))
        finally:
            with written_now():
                writer.close()

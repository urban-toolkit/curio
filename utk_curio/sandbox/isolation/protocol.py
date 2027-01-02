"""The manifest exchanged between the sandbox parent and an isolated child.

This module is the trust boundary. Everything a child sends back is written by
a process that just executed hostile-by-assumption user code, so the parent
treats it as attacker-controlled input and validates it here before acting on
any of it.

Two rules shape the design:

**JSON only, never pickle.** The obvious way to return a DataFrame from a child
is ``pickle``, and it would be a straight path back to the privilege we just
removed: ``pickle.loads`` executes constructor code chosen by whoever wrote the
stream. The manifest therefore carries only a kind tag, JSON scalars, and
*filenames*. Real payloads travel as parquet or JSON files in the scratch
directory, and the parent moves those bytes into the artifact store without
parsing them.

**Filenames, not paths.** A child that could name ``../../instance/urban_workflow.db``
or ``/etc/passwd`` as its output would turn the parent's own store-write into an
arbitrary file read. ``validate_scratch_filename`` accepts a single flat
filename and nothing else; the parent joins it to the scratch directory itself
and re-checks containment.

Both directions use the same module so the two sides cannot drift.
"""

import json
import os
import re


class ProtocolError(ValueError):
    """A manifest was malformed, oversized, or tried to escape the scratch dir.

    Raised by the parent. Callers turn it into a node failure reported in
    ``stderr`` like any other, never a 500.
    """


# ---------------------------------------------------------------------------
# Input specs: parent -> child
#
# Asymmetric with the response on purpose. The parent is trusted by the child,
# so the child parses these without validation; the parent is *not* trusted by
# the child's output, which is why everything below the response section is
# defensive. Keeping both shapes in one file is what stops them drifting.
#
# The parent stages real payloads as files in the child's scratch directory and
# names them here, so the child rebuilds the input without ever opening DuckDB:
#
#   {"kind": "none"}                       no input wired to this node
#   {"kind": "null"}
#   {"kind": "bool"|"int"|"float"|"str", "value": ...}
#   {"kind": "saved-scalar", "file": "in_0.json",
#    "as": "bool"|"int"|"float"|"str"|"null", "part": bool, "name": id}
#                                      a dataflow's saved scalar output, the
#                                      JSON its file holds ({"value": ...} for
#                                      a bundle's part), which only the child
#                                      parses
#   {"kind": "json", "file": "in_0.json"}                       list or dict
#   {"kind": "json", "file": "in_0.json", "stored": true,
#    "refs": [spec | null, ...]}       an input's stored list or dict, read as
#                                      stored_inputs.read_stored reads it; for
#                                      a node's one input whose wrapper names
#                                      outputs, "refs" holds each one's spec,
#                                      by its place in the wrapper
#   {"kind": "inline", "file": "in_0.json"}
#                                      an element an 'outputs' input holds
#                                      itself rather than naming a stored
#                                      output, such as the envelope of a layer
#                                      a Data Pool hands on, read as
#                                      stored_inputs.read_element reads it; a
#                                      Python node's raster in it names the
#                                      file staged beside it from the output
#                                      it was read from
#   {"kind": "dataframe", "file": "in_0.parquet",
#    "encoded_object_columns": [...], "frame_metadata": {"partLabel": ...}}
#                                      the label only when it has one
#   {"kind": "geodataframe", "file": "in_0.parquet",
#    "encoded_object_columns": [...], "frame_metadata": {...}}
#   {"kind": "raster", "file": "in_0.tif"}
#   {"kind": "sequence", "container": "list"|"tuple"|"gathered"|"tabs"|"tab",
#    "items": [spec, ...]}
#   {"kind": "mapping", "items": {"key": spec, ...}}
#
# 'sequence' with container 'tuple' is how a stored tuple arrives, and with
# 'list' the elements of an 'outputs' input (several inputs, or a Data Pool's
# several layers) and a stored list whose items are stored outputs of their
# own (a 'list_of_ids' row, staging._stage_row); the child rebuilds the right
# container so user code sees exactly what the in-process path would have
# handed it. With 'gathered' they are the inputs gathered on one circle of an
# 'outputs' input (stored_inputs.Gathered), a list too, and with 'tabs' or 'tab'
# those the node gets a Data Pool's tabs, or its one tab, in the place of
# (stored_inputs.PoolInputs).
# ---------------------------------------------------------------------------

INPUT_NONE = {"kind": "none"}


# The kinds a node output may carry. Mirrors codec.detect_kind's return values.
# 'unknown' is deliberately absent: detect_kind returns it for objects Curio
# cannot store, and both the child and save_to_duckdb refuse them
# (codec.cannot_hand_on), so a child claiming 'unknown' is either confused or
# probing.
VALID_KINDS = frozenset({
    "null", "bool", "int", "float", "str",
    "list", "dict", "dataframe", "geodataframe", "raster", "outputs",
})

# Kinds whose payload is a file in the scratch directory rather than an inline
# JSON value. Everything else must be inline and small. A list or dict that
# holds values JSON cannot carry (frames, rasters) names its items instead,
# each an output of its own: ``{"kind": "list", "items": [descriptor, ...]}``
# or ``{"kind": "dict", "items": {"key": descriptor, ...}}``.
FILE_BACKED_KINDS = frozenset({"dataframe", "geodataframe", "raster", "list", "dict"})
CONTAINER_KINDS = frozenset({"list", "dict"})

# A flat filename: no directory separators, no parent refs, no leading dot.
# The parent joins this to the scratch dir itself, so anything that could
# change the meaning of that join is rejected outright.
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Caps. These bound the parent's own work on a hostile manifest; they are not
# a substitute for the child's rlimits, which bound the child itself.
#
# The envelope cap must stay comfortably above the sum of the field caps, or a
# node that legitimately prints a lot would have its whole manifest rejected
# instead of having its output truncated. Worst case below is roughly
# 10 MB of stdout plus 256 KiB of stderr, against a 16 MiB envelope.
MAX_MANIFEST_BYTES = 16 << 20         # hard backstop against a runaway child
MAX_STDOUT_LINES = 5_000
MAX_STDOUT_LINE_CHARS = 2_000
MAX_STDERR_CHARS = 256 << 10
MAX_OUTPUTS_ITEMS = 256               # tuple fan-out from one node
MAX_OUTPUT_ITEMS_IN_ALL = 65_536      # items of one output, over every level
MAX_INLINE_STRING_CHARS = 1 << 20
MAX_IMPORT_STATEMENTS = 128
MAX_IMPORT_STATEMENT_CHARS = 500
MAX_OUTPUT_FILES = 256                # names curio_output_file gave one child


def validate_scratch_filename(name):
    """Return *name* if it is a safe flat filename, else raise ProtocolError.

    Rejects absolute paths, anything containing a separator, ``..``, NUL, and
    names that are empty or over-long. Note this does not touch the
    filesystem: :func:`resolve_in_scratch` does the containment check once the
    parent knows the scratch directory.
    """
    if not isinstance(name, str):
        raise ProtocolError(f"filename must be a string, got {type(name).__name__}")
    if not _SAFE_FILENAME.match(name):
        raise ProtocolError(f"unsafe filename in child manifest: {name!r}")
    # Belt and braces: the regex already excludes these, but this is the check
    # a future edit to the pattern must not silently drop.
    if name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ProtocolError(f"unsafe filename in child manifest: {name!r}")
    return name


def resolve_in_scratch(scratch_dir, name):
    """Join *name* to *scratch_dir*, proving the result stays inside it.

    Defends against the case the filename check alone cannot see: a symlink
    the child dropped in the scratch directory pointing somewhere else. The
    real path of the result must still be under the real scratch directory.
    """
    validate_scratch_filename(name)
    root = os.path.realpath(scratch_dir)
    candidate = os.path.realpath(os.path.join(root, name))
    if candidate != root and not candidate.startswith(root + os.sep):
        raise ProtocolError(
            f"child manifest names a file outside its scratch directory: {name!r}"
        )
    return candidate


def _check_inline_value(kind, value):
    """Validate an inline (non file-backed) payload for *kind*."""
    if kind == "null":
        if value is not None:
            raise ProtocolError("kind 'null' must carry a null value")
        return None
    if kind == "bool":
        if not isinstance(value, bool):
            raise ProtocolError(f"kind 'bool' carried {type(value).__name__}")
        return value
    if kind == "int":
        # bool is an int subclass; a bool here means the child mislabelled it.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProtocolError(f"kind 'int' carried {type(value).__name__}")
        return value
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ProtocolError(f"kind 'float' carried {type(value).__name__}")
        return float(value)
    if kind == "str":
        if not isinstance(value, str):
            raise ProtocolError(f"kind 'str' carried {type(value).__name__}")
        if len(value) > MAX_INLINE_STRING_CHARS:
            raise ProtocolError("inline string payload exceeds the size cap")
        return value
    raise ProtocolError(f"kind {kind!r} has no inline representation")


def validate_payload(payload):
    """Validate one output descriptor, recursing into ``outputs`` bundles and
    into lists and dicts that name their items, of which one output holds at
    most :data:`MAX_OUTPUT_ITEMS_IN_ALL`, whatever level they are on.

    Returns the normalized descriptor. Raises :class:`ProtocolError` on
    anything the parent should not act on.
    """
    return _validate_payload(payload, 0, _Items())


class _Items:
    """How many items the descriptors of one output have named so far. Each
    reader of a stored output reads all of them again."""

    def __init__(self):
        self.named = 0

    def take(self, items):
        self.named += len(items)
        if self.named > MAX_OUTPUT_ITEMS_IN_ALL:
            raise ProtocolError(f"output has more than {MAX_OUTPUT_ITEMS_IN_ALL:,} items in all")


def _validate_payload(payload, depth, taken):
    if depth > 3:
        # An output holds others three levels down at most, as a dict of a
        # table and a list with a dict of rasters for each of its rows does.
        # Unbounded recursion here is a denial-of-service on the parent.
        raise ProtocolError("output nesting is too deep")
    if not isinstance(payload, dict):
        raise ProtocolError(f"output descriptor must be an object, got {type(payload).__name__}")

    kind = payload.get("kind")
    if kind not in VALID_KINDS:
        raise ProtocolError(f"unknown output kind: {kind!r}")

    if kind == "outputs":
        items = payload.get("items")
        if not isinstance(items, list):
            raise ProtocolError("kind 'outputs' must carry an items list")
        if len(items) > MAX_OUTPUTS_ITEMS:
            raise ProtocolError(
                f"outputs bundle has {len(items)} items, over the {MAX_OUTPUTS_ITEMS} cap"
            )
        taken.take(items)
        return {
            "kind": "outputs",
            "items": [_validate_payload(item, depth + 1, taken) for item in items],
        }

    if kind in CONTAINER_KINDS and "items" in payload:
        return {"kind": kind, "items": _validate_items(kind, payload, depth, taken)}

    if kind in FILE_BACKED_KINDS:
        name = payload.get("file")
        if name is None:
            raise ProtocolError(f"kind {kind!r} must name a file")
        validate_scratch_filename(name)
        result = {"kind": kind, "file": name}
        meta = payload.get("meta")
        if meta is not None:
            if not isinstance(meta, (dict, list)):
                raise ProtocolError("output meta must be an object or array")
            result["meta"] = meta
        return result

    return {"kind": kind, "value": _check_inline_value(kind, payload.get("value"))}


def _validate_items(kind, payload, depth, taken):
    """The items of a list or dict that names its items rather than a file:
    a list of descriptors for a list, descriptors under text keys for a dict,
    at most :data:`MAX_OUTPUTS_ITEMS`, never beside a file."""
    items = payload["items"]
    if "file" in payload:
        raise ProtocolError(f"kind {kind!r} names a file or its items, not both")
    if not isinstance(items, list if kind == "list" else dict):
        raise ProtocolError(f"kind {kind!r} must carry its items as a {'list' if kind == 'list' else 'object'}")
    if len(items) > MAX_OUTPUTS_ITEMS:
        raise ProtocolError(f"{kind} has {len(items)} items, over the {MAX_OUTPUTS_ITEMS} cap")
    taken.take(items)
    if kind == "list":
        return [_validate_payload(item, depth + 1, taken) for item in items]
    if not all(isinstance(key, str) for key in items):
        raise ProtocolError("a dict's items must be keyed by strings")
    return {key: _validate_payload(item, depth + 1, taken) for key, item in items.items()}


def _validate_stdout(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ProtocolError("stdout must be a list of strings")
    if len(raw) > MAX_STDOUT_LINES:
        raw = raw[:MAX_STDOUT_LINES]
    lines = []
    for line in raw:
        if not isinstance(line, str):
            raise ProtocolError("stdout entries must be strings")
        lines.append(line[:MAX_STDOUT_LINE_CHARS])
    return lines


def _validate_imports(raw):
    """Import statements the child reports as having succeeded.

    These are replayed verbatim in a later child's prologue, so they are code.
    Restrict them to what the hoister can produce: a single-line ``import`` or
    ``from ... import ...`` statement, with no separators that would let a
    second statement ride along.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ProtocolError("imports must be a list of strings")
    statements = []
    for statement in raw[:MAX_IMPORT_STATEMENTS]:
        if not isinstance(statement, str):
            raise ProtocolError("import entries must be strings")
        if len(statement) > MAX_IMPORT_STATEMENT_CHARS:
            raise ProtocolError("import statement exceeds the size cap")
        if "\n" in statement or "\r" in statement or ";" in statement:
            raise ProtocolError(f"import statement is not a single statement: {statement!r}")
        if not (statement.startswith("import ") or statement.startswith("from ")):
            raise ProtocolError(f"not an import statement: {statement!r}")
        statements.append(statement)
    return statements


def _validate_output_files(raw):
    """The names ``curio_output_file`` gave the child: flat file names in its
    scratch directory, of which the parent keeps only the one a text output
    names (``util/output_files.keep_named_file``)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ProtocolError("outputFiles must be a list of file names")
    return [validate_scratch_filename(name) for name in raw[:MAX_OUTPUT_FILES]]


def parse_child_result(raw, *, scratch_dir=None):
    """Parse and validate the JSON a child wrote back.

    *raw* is the raw text (or bytes) of the manifest. When *scratch_dir* is
    given, every file-backed payload is additionally resolved and checked for
    containment, which is the check that catches a planted symlink.

    Returns a dict with keys ``ok``, ``stdout``, ``stderr``, ``output``,
    ``imports`` and ``outputFiles``. Raises :class:`ProtocolError` for
    anything malformed.
    """
    payload = _manifest_object(raw)

    stderr = payload.get("stderr") or ""
    if not isinstance(stderr, str):
        raise ProtocolError("stderr must be a string")
    stderr = stderr[:MAX_STDERR_CHARS]

    result = {
        "ok": bool(payload.get("ok")),
        "stdout": _validate_stdout(payload.get("stdout")),
        "stderr": stderr,
        "imports": _validate_imports(payload.get("imports")),
        "outputFiles": _validate_output_files(payload.get("outputFiles")),
        "output": None,
    }

    if result["ok"]:
        output = payload.get("output")
        if output is None:
            raise ProtocolError("a successful child manifest must carry an output")
        result["output"] = validate_payload(output)
        if scratch_dir is not None:
            _resolve_files(result["output"], scratch_dir)

    return result


def _manifest_object(raw):
    """The JSON object a child's manifest holds, *raw* being its text or
    bytes: refused when it is over the size cap, not UTF-8 text, not JSON,
    or not an object."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ProtocolError("child manifest exceeds the size cap")
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            # A pickle stream lands here: it is binary and not valid UTF-8.
            raise ProtocolError(f"child manifest is not UTF-8 text: {exc}") from exc
    if not isinstance(raw, str):
        raise ProtocolError(f"child manifest must be text, got {type(raw).__name__}")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ProtocolError("child manifest exceeds the size cap")

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"child manifest is not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ProtocolError("child manifest must be a JSON object")
    return payload


#: The most files one read leaves in its folder.
MAX_READ_FILES = 16
#: The longest code and media type a read's manifest may name.
MAX_READ_WORD_CHARS = 128


def _read_word(value, what):
    """*value*, text of one to :data:`MAX_READ_WORD_CHARS` characters, else
    :class:`ProtocolError` naming *what* it is."""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_READ_WORD_CHARS:
        raise ProtocolError(f"a read's {what} must be short text")
    return value


def parse_read_result(raw):
    """Parse and check the manifest a read's child wrote (``sandbox/reads``),
    as hostile as a node run's: ``{"ok": true, "json": <its answer>,
    "files": [{"name", "size", "media_type"}, ...]}``, or ``{"ok": false,
    "refused": {"status", "code", "message", "meta"}}``.

    A file is named by a flat name of the read's folder, once, with its size
    in bytes, at most :data:`MAX_READ_FILES` of them; the reader opens each
    as ``reads.ReadResult.open`` says. A refusal's status is one an HTTP
    route answers with (400 to 599), its message text, its ``meta`` an
    object or nothing. Raises :class:`ProtocolError` for anything else.
    """
    payload = _manifest_object(raw)
    if payload.get("ok") is True:
        files = payload.get("files") or []
        if not isinstance(files, list) or len(files) > MAX_READ_FILES:
            raise ProtocolError(f"a read names at most {MAX_READ_FILES} files, in a list")
        checked = []
        for entry in files:
            if not isinstance(entry, dict):
                raise ProtocolError("a read's file must be an object")
            size = entry.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise ProtocolError("a read's file size must be a whole number of bytes")
            checked.append({
                "name": validate_scratch_filename(entry.get("name")),
                "size": size,
                "media_type": _read_word(entry.get("media_type"), "media type"),
            })
        if len({entry["name"] for entry in checked}) != len(checked):
            raise ProtocolError("a read names one of its files twice")
        return {"ok": True, "json": payload.get("json"), "files": checked}
    return _refusal(payload)


def _refusal(payload):
    """The refusal *payload*, the manifest of a read's child or of a tool's
    call, holds, checked: ``{"ok": False, "refused": {"status", "code",
    "message", "meta"}}``."""
    refused = payload.get("refused")
    if not isinstance(refused, dict):
        raise ProtocolError("a read that failed must say why")
    status = refused.get("status")
    if isinstance(status, bool) or not isinstance(status, int) or not 400 <= status <= 599:
        raise ProtocolError("a read's refusal must carry an HTTP error status")
    message = refused.get("message")
    if not isinstance(message, str):
        raise ProtocolError("a read's refusal must carry its message as text")
    meta = refused.get("meta")
    if meta is not None and not isinstance(meta, dict):
        raise ProtocolError("a read's refusal meta must be an object")
    return {"ok": False, "refused": {
        "status": status, "code": _read_word(refused.get("code"), "code"),
        "message": message[:MAX_STDERR_CHARS], "meta": meta,
    }}


#: What the answer of a tool on lines says it read (``util/tool_calls.py``):
#: the texts of it, each of so many characters at most, and the counts.
_READ_TEXTS = ("layer", "workspace", "key")
_READ_COUNTS = ("edits", "editsUnmatched", "sharedIds")
MAX_LAYER_WORD_CHARS = 1_000


def parse_tool_result(raw, call):
    """Parse and check what the process of the call *call* of a package's tool
    wrote (``util/tool_calls.py``), the sandbox's own included, for the
    package's code ran in it: ``{"ok": true, "answer": <a read's answer>,
    "read": <the layer it was of>}``, or a refusal as a read's.

    The answer is what ``util/tool_answers.py`` takes of a tool, else the call
    is refused ``tool-answer`` in words that say what of it is none; one of
    more than ``tool_answers.MAX_BYTES``, ``tool-too-much``."""
    from utk_curio.sandbox.util import tool_answers

    if len(raw) > tool_answers.MAX_BYTES:
        return _tool_refused("tool-too-much", f"it answered more than {tool_answers.MAX_BYTES >> 20} MB",
                             megabytes=tool_answers.MAX_BYTES >> 20)
    try:
        payload = _manifest_object(raw)
        if payload.get("ok") is not True:
            return _refusal(payload)
        return {"ok": True, "answer": tool_answers.checked(payload.get("answer"), call),
                "read": _what_was_read(payload.get("read"), call)}
    # A BadAnswer and a ProtocolError among them.
    except (ValueError, RecursionError) as bad:
        why = tool_answers.cut(str(bad), tool_answers.MOST_WHY) or type(bad).__name__
        return _tool_refused("tool-answer", why, why=why)


def _tool_refused(code, words, **meta):
    return {"ok": False, "refused": {"status": 422, "code": code, "message": words, "meta": meta}}


def _what_was_read(read, call):
    """What the answer of the call *call* says it read, a text or a count each,
    nothing for a tool on an output."""
    if call.get("takes") != "lines":
        return {}
    if not isinstance(read, dict) or set(read) - {*_READ_TEXTS, *_READ_COUNTS}:
        raise ProtocolError("it does not say which layer it was of")
    texts = [read.get(name) for name in _READ_TEXTS if name in read or name != "workspace"]
    if not all(isinstance(text, str) and 0 < len(text) <= MAX_LAYER_WORD_CHARS for text in texts):
        raise ProtocolError("it does not name the layer it was of")
    if not all(isinstance(read.get(name), int) and not isinstance(read[name], bool) and read[name] >= 0
               for name in _READ_COUNTS):
        raise ProtocolError("it does not count the edits it read")
    return read


def _resolve_files(descriptor, scratch_dir):
    """Attach a checked absolute path to every file-backed descriptor."""
    items = descriptor.get("items")
    if items is not None:
        for item in items.values() if isinstance(items, dict) else items:
            _resolve_files(item, scratch_dir)
        return
    if "file" in descriptor:
        descriptor["path"] = resolve_in_scratch(scratch_dir, descriptor["file"])


def _overlay_on_the_wire(overlay_dir):
    """*overlay_dir* as the request carries it: one directory as text, several
    as a list of text in their order, none as None."""
    if not overlay_dir:
        return None
    if isinstance(overlay_dir, (list, tuple)):
        return [str(folder) for folder in overlay_dir if folder]
    return str(overlay_dir)


def build_exec_request(
    *,
    code,
    node_type,
    data_type,
    scratch_dir,
    input_spec,
    work_dir=None,
    overlay_dir=None,
    dataset_paths=None,
    session_imports=None,
    limits=None,
    wall_timeout=None,
    secrets=None,
    collections=None,
    media_dir=None,
    models=None,
    dataset_formats=None,
    package_modules=None,
    input_slots=None,
    model_weights=None,
    tiles=None,
    accounts=None,
    document_rules=None,
    server_runs=None,
):
    """Assemble the request the parent hands to the zygote.

    Kept here beside the response parser so the two halves of the wire format
    stay in one file.

    ``work_dir`` is the directory the child runs *in*, and it is the parent's
    decision rather than the child's. It is the launch directory, not the
    scratch directory: node code addresses its inputs by paths relative to the
    launch directory (``gpd.read_file("docs/examples/data/x.geojson")``), and
    the in-process path runs with that cwd, so running elsewhere silently broke
    every such node with "No such file or directory". Writes are still bounded
    by permissions, not by cwd -- the launch tree is root-owned and the child
    has dropped to its account's system account.

    ``overlay_dir`` is the calling user's node-library directory (#332). It is
    prepended to the child's ``sys.path`` AFTER the fork, so one user's install
    is importable by their nodes and nobody else's. None means the shared
    interpreter, which is what an unisolated instance and an older parent both
    mean. A list of directories is an editor's run of the dataflow's owner's
    dataflow: the editor's own first, then the owner's, read-only, put on the
    path in that order.

    ``package_modules`` is ``{"root", "names"}`` for a node whose package ships
    modules beside its templates (#468): ``root`` is the folder they were
    staged into, relative to ``scratch_dir``, which the child makes importable
    for the run. None for every other node.

    ``document_rules`` is the file, relative to ``scratch_dir``, of the rules
    of the document the node's code gives to a function of its package
    (``util/documents.py``). None for every other node.

    ``accounts`` are the storage keys of the accounts whose files the run
    opens, its own first (``util/own_files.py``).

    ``wall_timeout`` is enforced by the zygote, not by the parent. The zygote is
    the child's parent process, so while it holds an unreaped child the pid
    cannot be recycled and a kill is guaranteed to hit the right process. The
    sandbox killing a pid it does not own would race pid reuse and could signal
    something else entirely.
    """
    return {
        "code": code,
        "node_type": node_type,
        "data_type": data_type,
        "scratch_dir": str(scratch_dir),
        "work_dir": str(work_dir) if work_dir else None,
        "overlay_dir": _overlay_on_the_wire(overlay_dir),
        "input": input_spec,
        # The wired circles, in circle order: which input_k each value of the
        # input is (util/input_names.py). None leaves it to the input's shape.
        "input_slots": list(input_slots) if input_slots else None,
        "dataset_paths": dict(dataset_paths or {}),
        # {modelId: staged folder name}, relative to scratch_dir.
        "models": dict(models or {}),
        # {modelId: absolute folder}: weights a fetch names, kept under
        # --model-weights-dir, which the child reads in place, unstaged.
        "model_weights": dict(model_weights or {}),
        # {"root": staged folder, relative to scratch_dir, "names": [...]}.
        "package_modules": dict(package_modules) if package_modules else None,
        "document_rules": document_rules,
        # {datasetId: {"format", "layerType"}}: how curio_load_data reads each.
        "dataset_formats": dict(dataset_formats or {}),
        "collections": dict(collections or {}),
        # {datasetId: {"folder": the linked tiles, relative to scratch_dir,
        # "calls": {call_key: [[tile id, ending or None], ...]}}}.
        "tiles": dict(tiles or {}),
        # {digest of a setup: the folder of its runs}: curio_load_runs.
        "server_runs": dict(server_runs or {}),
        "media_dir": str(media_dir) if media_dir else None,
        "accounts": list(accounts or []),
        "session_imports": list(session_imports or []),
        "limits": dict(limits or {}),
        "wall_timeout": wall_timeout,
        # dev/116: connection-key values for the code's curio_secret() calls.
        # They cross the private parent->child pipe and nothing else; the child
        # pops them out of the request the moment it builds the callable.
        "secrets": dict(secrets or {}),
    }


def build_read_request(*, kind, inputs, options, scratch_dir, work_dir=None, limits=None, wall_timeout=None,
                       accounts=None):
    """Assemble the request of a read's child (``sandbox/reads``), which the
    zygote takes as it takes a node run's: a place at the memory budget
    *limits* names, *wall_timeout* as its deadline, *work_dir* the folder it
    runs in. ``child.main`` finds ``read`` and makes the read in place of a
    node's run: the read's *kind*, its *inputs* as staged in *scratch_dir*
    (the input specs above, ``{"kind": "staged-file", "file": ...}`` for a
    file staged with the files read beside it, and ``{"kind": "held-file",
    "held": ...}`` for a file the read takes open, its place among the
    descriptors the request is sent with), its *options*, plain JSON, and
    the *accounts* whose files it opens (``util/own_files.py``)."""
    return {
        "read": {
            "kind": kind, "inputs": list(inputs), "options": dict(options or {}), "accounts": list(accounts or []),
        },
        "scratch_dir": str(scratch_dir),
        "work_dir": str(work_dir) if work_dir else None,
        "limits": dict(limits or {}),
        "wall_timeout": wall_timeout,
    }


def build_tool_request(*, call, input_spec, data_type, scratch_dir, input_slots=None, package_modules=None,
                       accounts=None, work_dir=None, overlay_dir=None, limits=None, wall_timeout=None):
    """Assemble the request of a call of a package's tool, which the zygote
    takes as it takes a node run's, and which the sandbox's own process takes
    with isolation off. ``child.main`` finds ``tool`` and makes the call in
    place of a node's run (``util/tool_calls.py``): *call*, the function and
    what the backend says of the call; the node's input it is of, as a run's
    (*input_spec*, *data_type*, *input_slots*, *accounts*); and the package's
    modules, as staged in *scratch_dir* (*package_modules*)."""
    return {
        "tool": dict(call),
        "input": input_spec,
        "data_type": data_type,
        "input_slots": list(input_slots) if input_slots else None,
        "package_modules": dict(package_modules) if package_modules else None,
        "accounts": list(accounts or []),
        "scratch_dir": str(scratch_dir),
        "work_dir": str(work_dir) if work_dir else None,
        "overlay_dir": _overlay_on_the_wire(overlay_dir),
        "limits": dict(limits or {}),
        "wall_timeout": wall_timeout,
    }


def encode_request(request):
    """Serialize a request for the pipe. Compact, single line, UTF-8."""
    return json.dumps(request, separators=(",", ":")).encode("utf-8")


def decode_request(raw):
    """Child side: parse the request the parent sent.

    The child trusts the parent, so this is a plain parse. The asymmetry is
    deliberate and is the whole point of the boundary.
    """
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)

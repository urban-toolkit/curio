"""Every place in six backend packages where text leaves the server goes
through a choke that takes out every whole saved key of a dataflow's
members, or carries a reason why it needs none (``_support/sink_inventory.py``).

The finder walks every module of ``agents/``, ``discovery/``,
``execution/``, ``runs/``, ``collaboration/`` and ``common/`` under
``utk_curio/backend/app/`` with ``ast`` and lists its sink primitives:

* file writes: ``open`` and ``fdopen`` with a writing mode literal,
  ``write_text``, ``write_bytes``, ``os.write``, ``json.dump``, every call on
  ``owner_only_file``, the file writers of ``file_locks`` and
  ``safe_archive``, and the session writer ``_write`` in
  ``agents/repositories/sessions.py``;
* the room: ``emit``, ``tell_editors``, ``tell_owners``, ``roles``'
  ``set_user_role`` and a paced word's ``tell``;
* streamed responses: ``stream_with_context``, and a ``Response`` whose
  body is a stream or a generator;
* a blueprint whose JSON answers pass no ``sink_keys.scrubbed_response``;
* log handler setup: ``addHandler``, ``basicConfig`` and the handlers;
* model calls: ``run_chat_turn``, ``stream_chat_turn``,
  ``run_chat_completion``, ``stream_chat_completion`` and the private twins;
* rows: ``create_run``, ``update_run``, ``update_step``, ``db.session.add``
  in ``runs/`` and ``execution/``, a jobs store's ``finish``, and in
  ``discovery/`` each ``stage_message`` or ``error`` a job is given;
* readers of saved keys: a key store's ``resolve``, an LLM configuration
  store's ``record``, and the key readers named in ``_KEY_READERS``.

A new sink fails the first test: add its function to ``CHOKES`` when it
scrubs, else its ``(file, function, text)`` to ``REASONS`` with one line on
why it carries no member's saved key, or which choke feeds it. A choke
scrubs when it calls the scrubber (:data:`_SCRUBS`) itself, in a function
nested in it, through a function of its module that does, or as its
decorator.
"""

import ast
import functools
import re
from pathlib import Path
from typing import NamedTuple

from utk_curio.backend.tests._support.sink_inventory import CHOKES, REASONS

APP = Path(__file__).resolve().parents[1] / "app"

#: The packages under ``utk_curio/backend/app/`` whose sinks the inventory lists.
PACKAGES = ("agents", "discovery", "execution", "runs", "collaboration", "common")

#: A mode literal of ``open`` and ``fdopen``: its letters, then a tarfile
#: compression after ``:`` or ``|``. It writes when its letters hold w, a, x or +.
_MODE = re.compile(r"([rwxabtU+]{1,4})(?:[:|]\w*)?")
_ROOM = frozenset({"emit", "tell_editors", "tell_owners"})
_LOG_SETUP = frozenset({
    "addHandler", "basicConfig", "FileHandler", "RotatingFileHandler",
    "TimedRotatingFileHandler", "WatchedFileHandler", "StreamHandler",
})
_MODEL = frozenset({
    "run_chat_turn", "stream_chat_turn", "run_chat_completion", "stream_chat_completion",
    "_run_chat_turn", "_stream_chat_turn",
})
_RUN_ROWS = frozenset({"create_run", "update_run", "update_step"})
_KEY_READERS = frozenset({
    "_saved_key_values", "saved_key_values", "_exec_secrets_resolver", "value_for", "own_key", "key_for",
    "deployment_key", "credential_header", "deployment_endpoints",
})
#: The file writers of ``common/owner_only_file.py``, ``common/file_locks.py``
#: and ``common/safe_archive.py``, called by name or on their module; every
#: call on ``owner_only_file`` is a sink too.
_FILE_HELPERS = frozenset({
    "write_json", "interprocess_lock", "exclusive_lock", "shared_lock", "copy_member", "gunzip",
})
_HELPER_MODULES = ("", "owner_only_file", "file_locks", "safe_archive")
_JOB_ROW_FIELDS = frozenset({"stage_message", "error"})
#: The agents' session writer, whose callers in its module are sinks.
_SESSION_WRITER = ("agents/repositories/sessions.py", "_write")

#: The scrubber: the calls of ``common/sink_keys.py`` that take every saved
#: key out of a text or hand what does, and ``redaction``'s scrubber, called
#: on their module (or by name in ``sink_keys`` itself).
_SCRUBS = frozenset({"scrub", "keys", "Held", "failure_without", "scrubbed_response", "Scrubber", "scrub_units"})
_SCRUB_MODULES = ("sink_keys", "redaction")
_SINK_KEYS = "common/sink_keys.py"
#: The hook by which a blueprint's JSON answers pass the scrubber.
_ANSWERS_SCRUBBED = "sink_keys.scrubbed_response"
#: How a reason names the chokes it relies on: ``X, a choke`` and ``X and Y, chokes``.
_CHOKES_NAMED = re.compile(r"((?:[A-Za-z_][\w.]*(?:, | and | or ))*[A-Za-z_][\w.]*), (?:a choke|chokes)\b")
_NAMES_SPLIT = re.compile(r", | and | or ")


class Found(NamedTuple):
    """What one module holds: each sink primitive as ``(file, function,
    text)``, the dotted names of its functions, the functions a call of the
    scrubber lies in, and the names each function calls, its decorators
    among them."""

    primitives: list
    functions: set
    scrubbing: set
    calls: dict


class Audit(NamedTuple):
    """The inventory against the sinks found: primitives no choke holds and
    no reason names, reasons that name no primitive, chokes whose function
    is gone, chokes that do not scrub, and the names reasons call chokes
    that :data:`CHOKES` does not list."""

    missing: list
    stale_reasons: list
    gone_chokes: list
    unscrubbed: list
    unknown_chokes: list


def _text(source: str, node: ast.AST) -> str:
    """*node*'s source, each run of white space one space."""
    return " ".join((ast.get_source_segment(source, node) or "").split())


def _callee(call: ast.Call) -> tuple:
    """The name *call* calls, as written, and the object it is an attribute
    of (None for a bare name)."""
    if isinstance(call.func, ast.Name):
        return call.func.id, None
    if isinstance(call.func, ast.Attribute):
        return call.func.attr, call.func.value
    return "", None


def _last_name(node) -> str:
    """The last name of *node*: ``c`` of ``a.b.c`` and of ``a.b.c()``."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _writing_mode(node: ast.AST) -> bool:
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return False
    mode = _MODE.fullmatch(node.value)
    return mode is not None and any(letter in mode.group(1) for letter in "wax+")


def _opens_to_write(call: ast.Call, name: str, base) -> bool:
    """An ``open`` or ``fdopen`` whose mode, ``mode=`` or positional (a
    path's ``open`` takes it first), is a literal that writes."""
    modes = [keyword.value for keyword in call.keywords if keyword.arg == "mode"]
    first = 0 if name == "open" and base is not None else 1
    return any(_writing_mode(mode) for mode in modes + call.args[first:2])


def _streams(call: ast.Call, generators: frozenset) -> bool:
    """A response whose body, its first argument, is ``stream_with_context``
    or a generator: a generator expression or a call of a generator
    function of the module."""
    if not call.args:
        return False
    body = call.args[0]
    if isinstance(body, ast.GeneratorExp):
        return True
    return isinstance(body, ast.Call) and _callee(body)[0] in generators | {"stream_with_context"}


def _is_sink(call: ast.Call, file: str, source: str, generators: frozenset) -> bool:
    name, base = _callee(call)
    of = _last_name(base) if base is not None else ""
    base_text = _text(source, base) if base is not None else ""
    package = file.split("/", 1)[0]
    if name in ("open", "fdopen"):
        return _opens_to_write(call, name, base)
    return (
        (name in ("write_text", "write_bytes") and base is not None)
        or (name == "write" and of == "os")
        or (name == "dump" and of == "json")
        or of == "owner_only_file"
        or (name in _FILE_HELPERS and of in _HELPER_MODULES)
        or ((file, name) == _SESSION_WRITER and base is None)
        or name in _ROOM
        or (name == "set_user_role" and of != "room_state")
        or (name == "tell" and base is not None and bool(call.args))
        or name == "stream_with_context"
        or (name == "Response" and of in ("", "flask") and _streams(call, generators))
        or name in _LOG_SETUP
        or name in _MODEL
        or name in _RUN_ROWS
        or (name == "add" and base_text == "db.session" and package in ("runs", "execution"))
        or (name == "finish" and "job" in base_text.lower())
        or name in _KEY_READERS
        or (name == "resolve" and "store" in of.lower())
        or (name == "record" and ("store" in of.lower() or "llm_config" in base_text.lower()))
    )


def _scrubs(call: ast.Call, file: str) -> bool:
    """A call of the scrubber (:data:`_SCRUBS`)."""
    name, base = _callee(call)
    if name not in _SCRUBS:
        return False
    return _last_name(base) in _SCRUB_MODULES if base is not None else file == _SINK_KEYS


def _yields(function: ast.AST) -> bool:
    """Whether *function*'s own body, nested functions left out, yields."""
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))
    return False


class _Walk(ast.NodeVisitor):
    """Each sink primitive of a module with the dotted name of the function
    it lies in (``"<module>"`` outside any), the calls of the scrubber and
    of every name, and the module's blueprints."""

    def __init__(self, source: str, file: str, generators: frozenset):
        self.source = source
        self.file = file
        self.generators = generators
        self.scope = []
        self.found = Found([], set(), set(), {})
        self.blueprints = {}
        self.answered = set()

    def where(self) -> str:
        return ".".join(self.scope) or "<module>"

    def _calls(self, name: str) -> None:
        self.found.calls.setdefault(self.where(), set()).add(name)

    def _inside(self, node, function: bool) -> None:
        self.scope.append(node.name)
        if function:
            self.found.functions.add(self.where())
            for decorator in node.decorator_list:
                self._calls(_last_name(decorator))
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node) -> None:
        self._inside(node, True)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node) -> None:
        self._inside(node, False)

    def visit_Call(self, node) -> None:
        name, base = _callee(node)
        self._calls(name)
        if _scrubs(node, self.file):
            self.found.scrubbing.add(self.where())
        if name == "after_request" and base is not None and any(
            _text(self.source, argument) == _ANSWERS_SCRUBBED for argument in node.args
        ):
            self.answered.add(_text(self.source, base))
        if _is_sink(node, self.file, self.source, self.generators):
            self._keep(node)
        self.generic_visit(node)

    def visit_Assign(self, node) -> None:
        if not self.scope and isinstance(node.value, ast.Call) and _callee(node.value)[0] == "Blueprint":
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.blueprints[target.id] = node.value
        self._job_row(node, node.targets)

    def visit_AugAssign(self, node) -> None:
        self._job_row(node, [node.target])

    visit_AnnAssign = visit_AugAssign

    def _job_row(self, node, targets: list) -> None:
        """A discovery job's ``stage_message`` or ``error`` set."""
        if self.file.startswith("discovery/") and any(
            isinstance(part, ast.Attribute) and part.attr in _JOB_ROW_FIELDS and isinstance(part.ctx, ast.Store)
            for target in targets for part in ast.walk(target)
        ):
            self._keep(node)
        self.generic_visit(node)

    def _keep(self, node) -> None:
        self.found.primitives.append((self.file, self.where(), _text(self.source, node)))


def find_sinks(source: str, file: str) -> Found:
    """The sinks of module *source*, *file* its path under ``app/``. A
    blueprint made in it is one unless the module hands its answers to the
    scrubber (``<blueprint>.after_request(sink_keys.scrubbed_response)``)."""
    tree = ast.parse(source, filename=file)
    generators = frozenset(
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _yields(node)
    )
    walk = _Walk(source, file, generators)
    walk.visit(tree)
    for name, made in walk.blueprints.items():
        if name not in walk.answered:
            walk.found.primitives.append((file, "<module>", _text(source, made)))
    return walk.found


def _within(function: str, choke: str) -> bool:
    """Whether *function* is *choke* or a function nested in it."""
    return function == choke or function.startswith(choke + ".")


def scrubbing(module: Found) -> set:
    """The functions of *module* that scrub: each that holds a call of the
    scrubber, each that a function nested in it does, and each that calls,
    by its name or as its decorator, a function of the module that does."""
    found = set(module.scrubbing)
    while True:
        holding = {
            outer for function in found for outer in module.functions
            if function != outer and _within(function, outer)
        }
        names = {function.rsplit(".", 1)[-1] for function in found | holding}
        more = holding | {function for function, called in module.calls.items() if called & names}
        if more <= found:
            return found
        found |= more


def audit(found: dict, chokes: dict, reasons: dict) -> Audit:
    """*found*, ``{file: Found}``, against the inventory's tables."""
    primitives = [primitive for module in found.values() for primitive in module.primitives]

    def held(file: str, function: str) -> bool:
        return any(file == choke_file and _within(function, choke) for choke_file, choke in chokes)

    def exists(file: str, choke: str) -> bool:
        return file in found and choke in found[file].functions

    def scrubs(file: str, choke: str) -> bool:
        return any(_within(function, choke) for function in scrubbing(found[file]))

    choke_names = {choke.rsplit(".", 1)[-1] for _, choke in chokes}
    named = {
        (key, name) for key, reason in reasons.items()
        for names in _CHOKES_NAMED.findall(reason) for name in _NAMES_SPLIT.split(names)
    }
    return Audit(
        missing=sorted({key for key in primitives if key not in reasons and not held(*key[:2])}),
        stale_reasons=sorted(set(reasons) - set(primitives)),
        gone_chokes=sorted(key for key in chokes if not exists(*key)),
        unscrubbed=sorted(key for key in chokes if exists(*key) and not scrubs(*key)),
        unknown_chokes=sorted(item for item in named if item[1].rsplit(".", 1)[-1] not in choke_names),
    )


@functools.lru_cache(maxsize=None)
def _found() -> dict:
    """``{file: Found}`` for every module of :data:`PACKAGES`."""
    found = {}
    for package in PACKAGES:
        folder = APP / package
        assert folder.is_dir(), f"no package {package!r} under {APP}"
        for path in sorted(folder.rglob("*.py")):
            file = path.relative_to(APP).as_posix()
            found[file] = find_sinks(path.read_text(encoding="utf-8"), file)
    return found


def _listed(title: str, keys) -> str:
    return f"{title}:\n" + "\n".join(f"    {key!r}" for key in keys)


def test_every_sink_is_a_choke_or_has_a_reason():
    """Each sink primitive lies in a choke or has its reason, and each
    reason still names a sink the finder finds."""
    result = audit(_found(), CHOKES, REASONS)
    problems = []
    if result.missing:
        problems.append(_listed(
            "sinks in no choke and with no reason in tests/_support/sink_inventory.py", result.missing))
    if result.stale_reasons:
        problems.append(_listed("reasons in tests/_support/sink_inventory.py that name no sink", result.stale_reasons))
    assert not problems, "\n".join(problems)


def test_every_choke_is_there_and_scrubs():
    """Each choke names a function that exists and calls the scrubber."""
    result = audit(_found(), CHOKES, REASONS)
    problems = []
    if result.gone_chokes:
        problems.append(_listed("chokes whose function is gone", result.gone_chokes))
    if result.unscrubbed:
        problems.append(_listed("chokes that call no scrubber", result.unscrubbed))
    assert not problems, "\n".join(problems)


def test_every_choke_a_reason_relies_on_is_one():
    """A reason that says a choke feeds its sink names one of :data:`CHOKES`."""
    unknown = audit(_found(), CHOKES, REASONS).unknown_chokes
    assert not unknown, _listed("reasons naming a choke that CHOKES does not list", unknown)


_SAMPLE = '''
from flask import Blueprint

said_bp = Blueprint("said", __name__)


def keep(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read(path):
    with open(path) as handle:
        return handle.read()


def tell(sio, text):
    sio.emit("said", {"text": text})
'''


def test_the_guard_finds_each_new_sink_and_each_choke_that_scrubs():
    """The finder reports a sink no table names, a raw blueprint among them,
    a choke that calls no scrubber, and stale entries; a scrub in the choke,
    in a helper of its module or as its decorator clears it, and a blueprint
    whose answers pass the scrubber is no sink."""
    found = {"sample.py": find_sinks(_SAMPLE, "sample.py")}
    kept = ("sample.py", "keep", 'open(path, "w", encoding="utf-8")')
    told = ("sample.py", "tell", 'sio.emit("said", {"text": text})')
    made = ("sample.py", "<module>", 'Blueprint("said", __name__)')
    assert audit(found, {}, {}).missing == [made, kept, told]

    chokes = {("sample.py", "keep"): "the text it keeps"}
    listed = audit(found, chokes, {})
    assert listed.missing == [made, told]
    assert listed.unscrubbed == [("sample.py", "keep")]

    answered = _SAMPLE + "\nsaid_bp.after_request(sink_keys.scrubbed_response)\n"
    assert made not in audit({"sample.py": find_sinks(answered, "sample.py")}, chokes, {}).missing

    direct = _SAMPLE.replace("handle.write(text)", "handle.write(sink_keys.scrub(text))")
    helper = _SAMPLE.replace("handle.write(text)", "handle.write(_out(text))") + (
        "\n\ndef _out(text):\n    return sink_keys.keys()(text)\n")
    decorated = _SAMPLE.replace("def keep(", "@_kept_out\ndef keep(") + (
        "\n\ndef _kept_out(call):\n    def kept(*args):\n"
        "        return redaction.Scrubber(())(call(*args))\n    return kept\n")
    elsewhere = _SAMPLE.replace("handle.write(text)", "handle.write(other.scrub(text))")
    for source, scrubs in ((direct, True), (helper, True), (decorated, True), (elsewhere, False)):
        unscrubbed = audit({"sample.py": find_sinks(source, "sample.py")}, chokes, {}).unscrubbed
        assert unscrubbed == ([] if scrubs else [("sample.py", "keep")])

    stale = audit(found, {("sample.py", "gone"): "a function that is not there"},
                  {("sample.py", "tell", "sio.emit()"): "gone"})
    assert stale.gone_chokes == [("sample.py", "gone")]
    assert stale.stale_reasons == [("sample.py", "tell", "sio.emit()")]

    relied = audit(found, chokes, {told: "fed by sample.keep and sample.read, chokes", kept: "sent by x.keep, a choke"})
    assert relied.unknown_chokes == [(told, "sample.read")]

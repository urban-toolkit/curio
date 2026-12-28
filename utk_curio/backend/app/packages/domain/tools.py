"""The ``tools`` a package defines for Curio's agents, as its manifest declares them. Pure.

A tool is one function of the package's modules (``function``,
``<module>:<name>``) with an id an agent calls it by. The manifest says what
people read of it (``label``, ``description``), whether it reads or changes
(``effect``), what it is handed first (``takes``: a layer of lines a map draws,
or what a node gave) and its ``parameters``, each a JSON Schema of the few
keywords below, which it is given by name, those of ``required`` always. A read
that lists ``rows`` says what one is called and the kinds a call may ask for; a
change on lines that ``saves`` also turns on its Map Editor's Save output
dataset. Curio adds the parameters that say where a call works and which rows
it lists (:attr:`ToolManifest.added`).

What an agent is told of a tool is the package's ``tools.md``. That page, and
the module and the function each tool names, are files of the package's folder:
``repositories/tools.py`` checks them.
"""

from __future__ import annotations

import json
import keyword
import math
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from utk_curio.backend.app.packages.domain.package_id import TEMPLATE_ID_RE

#: The manifest's field.
FIELD = "tools"
#: The most tools a package defines, and the longest label and description.
MAX_TOOLS = 8
LABEL_MAX = 60
DESCRIPTION_MAX = 160
#: What a tool does, and what its function is handed first.
READ, CHANGE = EFFECTS = ("read", "change")
LINES, OUTPUT = TAKES = ("lines", "output")
#: The parameters Curio adds to a call, in the order it offers them, so no
#: tool declares one of these names: the node a call names, the view, the layer
#: and the column of ids it works on, the kind and the first of the rows it
#: lists, and the save of a change.
CURIO_PARAMETERS = ("nodeId", "view", "layer", "key", "kind", "from", "save")
#: What Curio's selection of the rows a tool lists takes for its own beside the
#: tool's parameters (``view.select``), so no tool that lists rows declares one.
SELECTION_PARAMETERS = ("tool", "kinds")
#: What Curio says in a read's answer beside what the function gives, so no
#: tool calls its rows by one of these names: the summary and the note, where
#: the call worked, what was read there, and the number the next answer starts
#: from.
ANSWER_FIELDS = ("summary", "note", "nodeId", "view", "editor", "layer", "key", "selects", "source", "next")

#: How deep a parameter's schema may nest, itself included, and the most
#: characters a tool's parameters take as JSON: every run that holds the tool
#: is offered them.
MAX_DEPTH = 5
MAX_PARAMETERS_CHARS = 8_000

_KEYS = ("id", "label", "description", "effect", "takes", "function", "parameters", "required", "rows", "saves")
_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_ROWS_RE = re.compile(r"[a-z][A-Za-z0-9]{0,31}")
_KIND_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")
#: What a schema of each type may say beside its ``type``.
_NUMBER = ("enum", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
_KEYWORDS = {
    "string": ("enum", "minLength", "maxLength"),
    "number": _NUMBER,
    "integer": _NUMBER,
    "boolean": ("enum",),
    "array": ("items", "minItems", "maxItems", "uniqueItems"),
    "object": ("properties", "required"),
}
#: The bounds that go together, the lower first, and those that count something.
_BOUNDS = (("minimum", "maximum"), ("exclusiveMinimum", "exclusiveMaximum"),
           ("minLength", "maxLength"), ("minItems", "maxItems"))
_COUNTS = frozenset({"minLength", "maxLength", "minItems", "maxItems"})


class ToolsError(ValueError):
    """Raised when a manifest's ``tools`` breaks the rules, naming the tool and the field."""


@dataclass(frozen=True)
class ToolRows:
    """The rows a read lists: what they are called in its answer, and the
    kinds of row a call may ask for, none when its rows have no kind."""

    name: str
    kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolManifest:
    """One tool of a package."""

    tool_id: str
    label: str
    description: str
    effect: str
    takes: str
    module: str
    function: str
    #: Its own parameters, JSON Schemas by name, as the manifest writes them.
    parameters: Mapping[str, dict] = field(default_factory=dict)
    #: Those a call must give.
    required: tuple[str, ...] = ()
    rows: ToolRows | None = None
    saves: bool = False

    @property
    def changes(self) -> bool:
        """Whether it changes the dataflow."""
        return self.effect == CHANGE

    @property
    def added(self) -> tuple[str, ...]:
        """The parameters Curio adds to a call of it: always the node; the view
        and the layer of a tool on lines, and of a change, which may select in
        one; the column of ids of those lines; the kind and the first of the
        rows a read lists; and the save of a change that ``saves``."""
        lines = self.takes == LINES
        added = {
            "nodeId": True, "view": lines or self.changes, "layer": lines or self.changes, "key": lines,
            "kind": self.rows is not None and bool(self.rows.kinds), "from": self.rows is not None,
            "save": self.saves,
        }
        return tuple(name for name in CURIO_PARAMETERS if added[name])

    @property
    def curios(self) -> dict[str, dict]:
        """The parameters Curio adds to a call of it (:attr:`added`), a JSON
        Schema each: a text, but for the kind of row, the number of the first
        one and the save."""
        others = {"kind": {"type": "string", "enum": list(self.rows.kinds) if self.rows is not None else []},
                  "from": {"type": "integer", "minimum": 1}, "save": {"type": "boolean"}}
        return {name: others.get(name, {"type": "string", "minLength": 1}) for name in self.added}

    @property
    def offered(self) -> dict[str, dict]:
        """Its own parameters as a model is offered them, in the keywords
        Curio's own tools use, which every endpoint reads: types, the values
        of a text, items and properties, the shapes of a ``oneOf`` as one
        object of every property they give. ``parameters`` keeps the shapes
        and the bounds, to check a call by, and the tool's page says them."""
        return {name: _offered(schema) for name, schema in self.parameters.items()}

    @property
    def offered_curios(self) -> dict[str, dict]:
        """The parameters Curio adds (:attr:`curios`), offered the same way."""
        return {name: _offered(schema) for name, schema in self.curios.items()}

    @property
    def said_by_curio(self) -> tuple[str, ...]:
        """What an answer of it says that its function does not give as a fact:
        Curio's own (:data:`ANSWER_FIELDS`), and its rows."""
        return (*ANSWER_FIELDS, *([self.rows.name] if self.rows is not None else ()))

    def problem_in(self, name: str, value: object) -> dict | None:
        """The JSON Schema of the parameter *name* of a call of it, one it
        takes, when *value* does not fit it, else None. An object holds the
        properties its schema names alone, and a number is a finite one."""
        import jsonschema

        schema = {**self.curios, **self.parameters}[name]
        try:
            json.dumps(value, allow_nan=False)
        except ValueError:
            return schema
        return None if jsonschema.Draft202012Validator(_closed(schema)).is_valid(value) else schema

    def entries_that_do_not_fit(self, name: str, value: object) -> tuple[list[int], dict]:
        """``(numbers, schema)``: of the list *value* given for the parameter
        *name*, the numbers, from 1, of the entries that do not fit, and the
        JSON Schema each is held to. No number for any other value, nor for a
        list that does not fit by itself, such as one too long."""
        import jsonschema

        schema = {**self.curios, **self.parameters}[name]
        items = schema.get("items", {})
        if not isinstance(value, list) or not items or not jsonschema.Draft202012Validator(
                {key: held for key, held in schema.items() if key != "items"}).is_valid(value):
            return [], items
        each = jsonschema.Draft202012Validator(_closed(items))
        return [number for number, one in enumerate(value, start=1) if not each.is_valid(one)], items


def parse_tools(raw: object, *, templates: Collection[str] = ()) -> tuple[ToolManifest, ...]:
    """The tools of a manifest's ``tools``, none when it is absent. *templates*
    are the ids of the package's templates, which no tool takes: a node type is
    named the same way as a tool. Raises :class:`ToolsError` naming the first
    problem and its place."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ToolsError(f"{FIELD} must be a list of tools")
    if len(raw) > MAX_TOOLS:
        raise ToolsError(f"{FIELD} lists {len(raw)} tools: a package defines at most {MAX_TOOLS}")
    tools: list[ToolManifest] = []
    for i, entry in enumerate(raw):
        tool = _tool(entry, f"{FIELD}[{i}]")
        if tool.tool_id in templates:
            raise ToolsError(f"{FIELD}[{i}].id {tool.tool_id!r} is a template's id: a tool takes one of its own")
        if any(tool.tool_id == other.tool_id for other in tools):
            raise ToolsError(f"{FIELD}[{i}].id {tool.tool_id!r} is another tool's: each tool has one of its own")
        tools.append(tool)
    return tuple(tools)


def _tool(raw: object, where: str) -> ToolManifest:
    if not isinstance(raw, dict):
        raise ToolsError(f"{where} must be an object")
    _only(raw, _KEYS, where)
    tool_id = raw.get("id")
    if not isinstance(tool_id, str) or not TEMPLATE_ID_RE.fullmatch(tool_id):
        raise ToolsError(f"{where}.id must match {TEMPLATE_ID_RE.pattern}, as a template's id does, not {tool_id!r}")
    effect, takes = _one_of(raw, "effect", EFFECTS, where), _one_of(raw, "takes", TAKES, where)
    module, function = _function(raw.get("function"), f"{where}.function")
    parameters = _parameters(raw.get("parameters", {}), f"{where}.parameters")
    if "rows" in raw and (taken := [name for name in SELECTION_PARAMETERS if name in parameters]):
        raise ToolsError(f"{where}.parameters declares {taken[0]}, which a selection of the rows it lists takes itself, "
                         f"as it does {' and '.join(name for name in SELECTION_PARAMETERS if name != taken[0])}")
    return ToolManifest(
        tool_id=tool_id,
        label=_plain_text(raw.get("label"), LABEL_MAX, f"{where}.label"),
        description=_plain_text(raw.get("description"), DESCRIPTION_MAX, f"{where}.description"),
        effect=effect,
        takes=takes,
        module=module,
        function=function,
        parameters=parameters,
        required=_required(raw.get("required", []), parameters, f"{where}.required"),
        rows=_rows(raw["rows"], effect, f"{where}.rows") if "rows" in raw else None,
        saves=_saves(raw.get("saves", False), effect, takes, f"{where}.saves"),
    )


def _only(raw: Mapping, allowed: Collection[str], where: str) -> None:
    others = sorted(str(key) for key in raw if key not in allowed)
    if others:
        raise ToolsError(f"{where} holds {', '.join(others)}, where it may hold {', '.join(allowed)}")


def _one_of(raw: Mapping, name: str, allowed: tuple[str, ...], where: str) -> str:
    value = raw.get(name)
    if value not in allowed:
        raise ToolsError(f"{where}.{name} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def _plain_text(raw: object, most: int, where: str) -> str:
    """A line people read: some text of at most *most* characters, all of them
    printable, so it is one line."""
    text = raw.strip() if isinstance(raw, str) else ""
    if not text or len(text) > most or not text.isprintable():
        raise ToolsError(f"{where} must be one line of plain text, at most {most} characters")
    return text


def _function(raw: object, where: str) -> tuple[str, str]:
    module, colon, function = raw.partition(":") if isinstance(raw, str) else ("", "", "")
    names = [*module.split("."), function]
    if not colon or not all(name.isidentifier() and not keyword.iskeyword(name) for name in names):
        raise ToolsError(f"{where} must be '<module>:<name>', a function of a module in the package's sources/, "
                         f"not {raw!r}")
    return module, function


def _rows(raw: object, effect: str, where: str) -> ToolRows:
    if effect != READ:
        raise ToolsError(f"{where}: only a tool that reads lists rows")
    if not isinstance(raw, dict):
        raise ToolsError(f"{where} must be an object")
    _only(raw, ("name", "kinds"), where)
    name = raw.get("name")
    if not isinstance(name, str) or not _ROWS_RE.fullmatch(name):
        raise ToolsError(f"{where}.name must match {_ROWS_RE.pattern}, such as problems, not {name!r}")
    if name in ANSWER_FIELDS:
        raise ToolsError(f"{where}.name {name} is what Curio calls another part of an answer, as it does "
                         f"{', '.join(other for other in ANSWER_FIELDS if other != name)}")
    if "kinds" not in raw:
        return ToolRows(name)
    kinds = raw["kinds"]
    if not _each_once(kinds) or not kinds or not all(
            isinstance(kind, str) and _KIND_RE.fullmatch(kind) for kind in kinds):
        raise ToolsError(f"{where}.kinds must list different kinds, each matching {_KIND_RE.pattern}")
    return ToolRows(name, tuple(kinds))


def _saves(raw: object, effect: str, takes: str, where: str) -> bool:
    if not isinstance(raw, bool):
        raise ToolsError(f"{where} must be true or false")
    if raw and (effect != CHANGE or takes != LINES):
        raise ToolsError(f"{where}: only a tool that changes {LINES} saves, in the Map Editor its changes go into")
    return raw


def _required(raw: object, properties: Mapping, where: str) -> tuple[str, ...]:
    if not _each_once(raw) or not all(isinstance(name, str) and name in properties for name in raw):
        raise ToolsError(f"{where} must list different names of the parameters beside it")
    return tuple(raw)


def _each_once(raw: object) -> bool:
    """Whether *raw* is a list no value of which is there twice, 1 and true
    being two values."""
    return isinstance(raw, list) and len({(type(value).__name__, repr(value)) for value in raw}) == len(raw)


# --- A tool's parameters -----------------------------------------------------------


def _parameters(raw: object, where: str) -> dict[str, dict]:
    if not isinstance(raw, dict):
        raise ToolsError(f"{where} must be an object, each parameter's JSON Schema by its name")
    for name in raw:
        if name in CURIO_PARAMETERS:
            raise ToolsError(f"{where} declares {name}, which Curio adds itself, as it does "
                             f"{', '.join(other for other in CURIO_PARAMETERS if other != name)}")
        if not _NAME_RE.fullmatch(name) or keyword.iskeyword(name):
            raise ToolsError(f"{where} declares {name!r}, which is no name of a Python parameter")
        _schema(raw[name], f"{where}.{name}", 1)
    chars = len(json.dumps(raw))
    if chars > MAX_PARAMETERS_CHARS:
        raise ToolsError(f"{where} takes {chars:,} characters: at most {MAX_PARAMETERS_CHARS:,}")
    return dict(raw)


def _schema(raw: object, where: str, depth: int) -> None:
    """Refuse *raw*, the JSON Schema of a parameter or of a part of one, unless
    it is of the few keywords a parameter takes (:data:`_KEYWORDS`, ``oneOf``)."""
    if not isinstance(raw, dict):
        raise ToolsError(f"{where} must be an object, a JSON Schema")
    if depth > MAX_DEPTH:
        raise ToolsError(f"{where} is nested more than {MAX_DEPTH} deep")
    if "description" in raw:
        raise ToolsError(f"{where} gives a description: what an agent is told of a parameter is in tools.md")
    if "oneOf" in raw:
        _shapes(raw, where, depth)
        return
    kind = raw.get("type")
    if not isinstance(kind, str) or kind not in _KEYWORDS:
        raise ToolsError(f"{where}.type must be one of {', '.join(_KEYWORDS)}, not {kind!r}")
    _only(raw, ("type", *_KEYWORDS[kind]), where)
    _bounds(raw, kind, where)
    if "enum" in raw and not (_each_once(raw["enum"]) and raw["enum"]
                              and all(_is_a(value, kind) for value in raw["enum"])):
        raise ToolsError(f"{where}.enum must list different values, each of the type {kind}")
    if kind == "array":
        if not isinstance(raw.get("uniqueItems", False), bool):
            raise ToolsError(f"{where}.uniqueItems must be true or false")
        _schema(raw.get("items"), f"{where}.items", depth + 1)
    if kind == "object":
        _properties(raw, where, depth)


def _properties(raw: Mapping, where: str, depth: int) -> None:
    properties = raw.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ToolsError(f"{where}.properties must be an object, each property's JSON Schema by its name")
    for name, schema in properties.items():
        if not _NAME_RE.fullmatch(name):
            raise ToolsError(f"{where}.properties: {name!r} must match {_NAME_RE.pattern}")
        _schema(schema, f"{where}.properties.{name}", depth + 1)
    _required(raw.get("required", []), properties, f"{where}.required")


def _shapes(raw: Mapping, where: str, depth: int) -> None:
    """A ``oneOf``: two or more shapes of one object. A property two shapes
    give has one type in both, so the call can be offered as one object."""
    _only(raw, ("oneOf",), where)
    shapes = raw["oneOf"]
    if not isinstance(shapes, list) or len(shapes) < 2:
        raise ToolsError(f"{where}.oneOf must list two or more objects")
    for i, shape in enumerate(shapes):
        _schema(shape, f"{where}.oneOf[{i}]", depth)
        if shape.get("type") != "object":
            raise ToolsError(f"{where}.oneOf[{i}] must be an object, one shape of the parameter")
    try:
        _offered(raw)
    except ToolsError as exc:
        raise ToolsError(f"{where}.oneOf {exc}") from None


def _bounds(raw: Mapping, kind: str, where: str) -> None:
    for low, high in _BOUNDS:
        for name in (low, high):
            if name not in raw:
                continue
            value = raw[name]
            counts = name in _COUNTS
            if not _is_a(value, "integer" if counts else "number") or (counts and value < 0):
                raise ToolsError(f"{where}.{name} must be a {'whole number from 0' if counts else 'number'}")
        if low in raw and high in raw and raw[low] > raw[high]:
            raise ToolsError(f"{where}: its {low} is above its {high}")


def _is_a(value: object, kind: str) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and (kind == "number" or isinstance(value, int))
    except OverflowError:  # A whole number past the largest a number can be.
        return False


def _closed(schema: Mapping) -> dict:
    """*schema* with each object in it holding the properties it names alone,
    so a value fits one shape of a ``oneOf``."""
    found = dict(schema)
    if "oneOf" in found:
        found["oneOf"] = [_closed(shape) for shape in found["oneOf"]]
    if isinstance(found.get("items"), dict):
        found["items"] = _closed(found["items"])
    if isinstance(found.get("properties"), dict):
        found["properties"] = {name: _closed(inner) for name, inner in found["properties"].items()}
        found["additionalProperties"] = False
    return found


# --- What a model is offered --------------------------------------------------------


def _offered(schema: Mapping) -> dict:
    """*schema* by its types, with the values a text takes, its items and its
    properties, and the shapes of each ``oneOf`` in it as one object."""
    if "oneOf" in schema:
        first, *others = [_offered(shape) for shape in schema["oneOf"]]
        for other in others:
            first = _either(first, other, "")
        return first
    found = {"type": schema["type"]}
    if schema["type"] == "string" and "enum" in schema:
        found["enum"] = list(schema["enum"])
    if "items" in schema:
        found["items"] = _offered(schema["items"])
    if "properties" in schema:
        found["properties"] = {name: _offered(inner) for name, inner in schema["properties"].items()}
        if schema.get("required"):
            found["required"] = list(schema["required"])
    return found


def _either(one: Mapping, other: Mapping, path: str) -> dict:
    """The schema of a value that fits *one* or *other*, two offered ones of
    one type: every property of either, required when both require it, and
    every value either lists, when both list some."""
    if one["type"] != other["type"]:
        raise ToolsError(f"gives {path} two types, {one['type']} and {other['type']}")
    found: dict = {"type": one["type"]}
    if "enum" in one and "enum" in other:
        found["enum"] = [*one["enum"], *(value for value in other["enum"] if value not in one["enum"])]
    if one["type"] == "array":
        found["items"] = _either(one["items"], other["items"], f"{path}[]")
    if one["type"] == "object":
        mine, theirs = one["properties"], other["properties"]
        found["properties"] = {
            name: _either(mine[name], theirs[name], f"{path}.{name}".lstrip("."))
            if name in mine and name in theirs else mine.get(name) or theirs[name]
            for name in dict.fromkeys([*mine, *theirs])
        }
        if required := [name for name in one.get("required", []) if name in other.get("required", [])]:
            found["required"] = required
    return found

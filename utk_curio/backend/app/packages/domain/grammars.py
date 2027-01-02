"""The ``grammars`` a package brings: documents in the package's own words, which its nodes hold and run. Pure.

A manifest names each grammar with the file of its rules (``schema``, a `JSON
Schema <https://json-schema.org/>`_ in the package's ``grammars/``) and the
function of the package's modules that takes a document of it (``run``,
``<module>:<name>``). A template that names one of them (``grammarId``) makes
nodes whose document is the argument of that function as they run
(``execution/document_call.py``).

Two readers work through the rules: the editor of whoever types (Monaco) and
the sandbox, as the node runs (``sandbox/util/documents.py``). Curio's server
never does: a pattern among them can be made to run for hours, and a few
processes serve everybody. It reads their shape alone, :func:`rules_problem`:
the keywords both readers know, each with a value of its kind, and references
that stay inside the file. ``repositories/grammars.py`` reads the files.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import unquote

from utk_curio.backend.app.packages.domain.function_nodes import named_function
from utk_curio.backend.app.packages.domain.package_id import TEMPLATE_ID_RE

#: The manifest's field, and the folder of the files it names.
FIELD = "grammars"
GRAMMARS_DIR = "grammars"
#: The grammars of Curio's own, which no package brings.
CURIOS = ("vega-lite", "autk-grammar")
#: The most bytes of a grammar's rules: every run of its nodes is sent them.
MAX_RULES_BYTES = 256 * 1024
#: The most grammars of one package: every page is sent the rules of each.
MAX_GRAMMARS = 8
#: How deep the rules may nest, and how many references may follow one another.
MAX_DEPTH = 40
#: What the sandbox calls the check of a document in its node's code
#: (``sandbox/util/documents.py``), a name no grammar's function takes.
CHECK_NAME = "checked"


class GrammarsError(ValueError):
    """Raised when a manifest's ``grammars`` breaks the rules, naming the grammar and the field."""


@dataclass(frozen=True)
class GrammarManifest:
    """One grammar of a package."""

    grammar_id: str
    #: The file of its rules, package-relative: ``grammars/<name>.json``.
    schema: str
    module: str
    function: str

    @property
    def run(self) -> str:
        """The function that takes its documents, ``<module>:<name>``."""
        return f"{self.module}:{self.function}"


def parse_grammars(raw: object) -> dict[str, GrammarManifest]:
    """The grammars of a manifest's ``grammars``, by id, none when it is
    absent. Raises :class:`GrammarsError` naming the first problem and its place."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise GrammarsError(f"{FIELD} must be an object, each grammar by its id")
    if len(raw) > MAX_GRAMMARS:
        raise GrammarsError(f"{FIELD} holds {len(raw)} grammars: a package brings at most {MAX_GRAMMARS}")
    return {grammar_id: _grammar(grammar_id, entry, f"{FIELD}.{grammar_id}") for grammar_id, entry in raw.items()}


def _grammar(grammar_id: str, raw: object, where: str) -> GrammarManifest:
    if not TEMPLATE_ID_RE.fullmatch(grammar_id):
        raise GrammarsError(f"{where}: a grammar's id must match {TEMPLATE_ID_RE.pattern}")
    if grammar_id in CURIOS:
        raise GrammarsError(f"{where} is a grammar of Curio's: a package's takes a name of its own")
    if not isinstance(raw, dict) or set(raw) != {"schema", "run"}:
        raise GrammarsError(f"{where} must hold schema, the file of its rules, and run, the function that takes a "
                            "document of it, and nothing else")
    schema, function = raw["schema"], named_function(raw["run"])
    parts = schema.split("/") if isinstance(schema, str) else []
    if len(parts) != 2 or parts[0] != GRAMMARS_DIR or not parts[1].endswith(".json") or parts[1].startswith("."):
        raise GrammarsError(f"{where}.schema must be a file in the package's {GRAMMARS_DIR}/, such as "
                            f"{GRAMMARS_DIR}/{grammar_id}.schema.json, not {schema!r}")
    if function is None:
        raise GrammarsError(f"{where}.run must be '<module>:<name>', a function of a module in the package's sources/, "
                            f"not {raw['run']!r}")
    if function[1] == CHECK_NAME:
        raise GrammarsError(f"{where}.run names {CHECK_NAME}, which Curio calls the check of a document: give the "
                            "function another name")
    return GrammarManifest(grammar_id, schema, *function)


# --- The shape of a grammar's rules ------------------------------------------------


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _are_texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _are_names(value: object) -> bool:
    return _are_texts(value) and len(set(value)) == len(value)


#: What a value can be called in ``type``.
TYPES = ("string", "number", "integer", "boolean", "array", "object", "null")


def _is_type(value: object) -> bool:
    if isinstance(value, list):
        return bool(value) and _are_names(value) and all(item in TYPES for item in value)
    return value in TYPES


_COUNT, _NUMBER, _TEXT = (_is_count, "a whole number from 0"), (_is_number, "a number"), (_is_text, "a text")
#: The keywords both readers know whose value holds no rules, each with what
#: its value must be. ``enumDescriptions`` is the editor's: what each choice of
#: the ``enum`` beside it means, which it shows with the choice.
_PLAIN: Mapping[str, tuple[Callable[[object], bool], str]] = {
    "type": (_is_type, f"one or several of {', '.join(TYPES)}"),
    "enum": (lambda value: isinstance(value, list) and bool(value), "a list of the values it takes"),
    "const": (lambda value: True, "a value"),
    "required": (_are_names, "a list of different names"),
    "dependentRequired": (
        lambda value: isinstance(value, dict) and all(map(_are_names, value.values())), "a list of names by each name"),
    "minimum": _NUMBER, "maximum": _NUMBER, "exclusiveMinimum": _NUMBER, "exclusiveMaximum": _NUMBER,
    "multipleOf": (lambda value: _is_number(value) and value > 0, "a number above 0"),
    "minLength": _COUNT, "maxLength": _COUNT, "minItems": _COUNT, "maxItems": _COUNT,
    "minProperties": _COUNT, "maxProperties": _COUNT,
    "uniqueItems": (lambda value: isinstance(value, bool), "true or false"),
    "pattern": _TEXT,
    "title": _TEXT, "description": _TEXT, "$comment": _TEXT,
    "enumDescriptions": (_are_texts, "a text for each choice of enum"),
    "default": (lambda value: True, "a value"),
    "examples": (lambda value: isinstance(value, list), "a list of values"),
}
#: Those whose value is rules, a list of rules, or rules by name.
_RULES = ("not", "if", "then", "else", "items", "additionalProperties", "propertyNames")
_LISTS = ("allOf", "anyOf", "oneOf", "prefixItems")
_BY_NAME = ("properties", "patternProperties", "$defs", "definitions")
#: Those of the whole file alone.
_ROOT = ("$schema", "$id")
#: Every keyword a grammar's rules are written in.
KEYWORDS = tuple(sorted((*_PLAIN, *_RULES, *_LISTS, *_BY_NAME, *_ROOT, "$ref")))


def rules_problem(rules: object) -> str | None:
    """Why *rules*, a grammar's file as parsed, are none that both readers
    work through alike, with the place, or None. No pattern is tried, and each
    part of the file is looked at once."""
    if not isinstance(rules, dict):
        return "the rules must be an object, a JSON Schema"
    walk = _Walk(rules)
    try:
        walk.look_at(rules, (), 1)
        for part, way in walk.references:
            walk.follow(part, way)
        if "$schema" in _properties_at_root(rules):
            return ("properties.$schema: a document that names its own rules loses these in the editor, so they give "
                    "it no $schema")
    except GrammarsError as exc:
        return str(exc)
    return None


#: The way to a part of the rules: each step as a message writes it, ``.crop`` or ``[2]``.
_Way = tuple[str, ...]


def _place(way: _Way) -> str:
    return "".join(way).removeprefix(".") or "the rules"


class _Walk:
    """One walk through the rules *root*."""

    def __init__(self, root: dict):
        self.root = root
        #: The parts that are rules, each by its identity: a reference leads to one of them.
        self.parts: set[int] = set()
        #: The parts that hold a reference, each with the way to it.
        self.references: list[tuple[dict, _Way]] = []
        #: What a reference leads to, by its text: the keywords there, and how many references follow one another.
        self.known: dict[str, tuple[frozenset[str], int]] = {}

    def look_at(self, rules: object, way: _Way, depth: int) -> None:
        if isinstance(rules, bool):
            return
        if not isinstance(rules, dict):
            raise GrammarsError(f"{_place(way)} must be rules: an object, or true or false")
        if depth > MAX_DEPTH:
            raise GrammarsError(f"{_place(way)} is nested more than {MAX_DEPTH} deep")
        self.parts.add(id(rules))
        for keyword, value in rules.items():
            here = (*way, f".{keyword}")
            if keyword in _PLAIN:
                fits, what = _PLAIN[keyword]
                if not fits(value):
                    raise GrammarsError(f"{_place(here)} must be {what}")
            elif keyword in _RULES:
                self.look_at(value, here, depth + 1)
            elif keyword in _LISTS:
                if not isinstance(value, list) or not value:
                    raise GrammarsError(f"{_place(here)} must be a list of rules")
                for index, inner in enumerate(value):
                    self.look_at(inner, (*here, f"[{index}]"), depth + 1)
            elif keyword in _BY_NAME:
                if not isinstance(value, dict):
                    raise GrammarsError(f"{_place(here)} must be an object, rules by name")
                for name, inner in value.items():
                    self.look_at(inner, (*here, f".{name}"), depth + 1)
            elif keyword == "$ref":
                self.references.append((rules, here))
            elif keyword not in _ROOT or way:
                raise GrammarsError(f"{_place(here)} is no keyword that both the editor and the check read: {', '.join(KEYWORDS)}")
            elif not isinstance(value, str):
                raise GrammarsError(f"{_place(here)} must be a text")
        if "enumDescriptions" in rules and len(rules["enumDescriptions"]) != len(rules.get("enum", ())):
            raise GrammarsError(f"{_place(way)}: enumDescriptions must say what each choice of its enum means, one text for each")

    def follow(self, part: dict, way: _Way) -> None:
        """Refuse the ``$ref`` of *part* when it leads outside the file, to
        what are no rules, or round in a circle, and when it stands beside a
        keyword that what it refers to has too: the editor takes one of the
        two, and the check both."""
        both = sorted(self._leads_to(part["$ref"], way, ())[0].intersection(part))
        if both:
            raise GrammarsError(f"{_place(way)}: {', '.join(both)} stands beside it and in {part['$ref']} too, and the "
                                "editor would read one of the two alone")

    def _leads_to(self, ref: object, way: _Way, behind: tuple[str, ...]) -> tuple[frozenset[str], int]:
        """What stands where *ref*, at *way*, leads, through the references
        that follow one another there (:attr:`known`). *behind* are those
        that led to it."""
        if not isinstance(ref, str) or not (ref == "#" or ref.startswith("#/")):
            raise GrammarsError(f"{_place(way)} must lead to a part of the same file, such as #/$defs/period, not {ref!r}")
        if ref in behind:
            raise GrammarsError(f"{_place(way)}: {ref} leads back to itself")
        if ref not in self.known:
            found = _part(self.root, ref)
            if not isinstance(found, bool) and id(found) not in self.parts:
                raise GrammarsError(f"{_place(way)}: there are no rules at {ref} in the file")
            keywords, following = frozenset(found if isinstance(found, dict) else ()), 1
            if "$ref" in keywords and len(behind) < MAX_DEPTH:
                further, after = self._leads_to(found["$ref"], way, (*behind, ref))
                keywords, following = keywords - {"$ref"} | further, after + 1
            self.known[ref] = keywords, following
        if len(behind) + self.known[ref][1] > MAX_DEPTH:
            raise GrammarsError(f"{_place(way)} leads through more than {MAX_DEPTH} references, one after the other")
        return self.known[ref]


def _part(root: dict, ref: str) -> object:
    """What ``#/a/b`` names in *root*, or None."""
    found: object = root
    for step in ref[2:].split("/") if ref != "#" else ():
        name = unquote(step).replace("~1", "/").replace("~0", "~")
        if isinstance(found, list) and name.isdigit() and int(name) < len(found):
            found = found[int(name)]
        elif isinstance(found, dict) and name in found:
            found = found[name]
        else:
            return None
    return found


def _properties_at_root(rules: dict) -> Mapping:
    """The names the rules give a document's own keys, its references followed."""
    found: dict = {}
    at: object = rules
    for _ in range(MAX_DEPTH):
        if not isinstance(at, dict):
            break
        found.update(at.get("properties", {}))
        if "$ref" not in at:
            break
        at = _part(rules, at["$ref"])
    return found

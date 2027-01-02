"""The check of a document before a function of its package takes it, and the words its node stops with.

A package's grammar (``backend/app/packages/domain/grammars.py``) gives the
rules of its documents, a JSON Schema, which come with the request of a run
(``document_rules``). The node's code is one call, ``return
plan(checked({...}))`` (``execution/document_call.py``), and ``checked`` is made
here (:func:`checker`), for such a run alone: it hands on a document that fits
the rules, and stops the node otherwise with every mistake at once, each with
its place. A value that is no JSON, a table, a layer or a raster that a chip
brought, is not asked: what it holds is the function's to say.

The rules are the package's, and a pattern among them can be made to run for
hours, so nothing but the process that runs the node works through them.

Such a node also shows the message of an error that its package defines, with
no traceback of a call that nobody wrote there (:func:`words_of`).

The words of a wrong choice and of a wrong name, :func:`wrong_choice` and
:func:`wrong_name`, are the editor's too, which underlines the same place
(``src/utils/references/documentWords.ts``): ``documentWords.cases.json`` beside
that module holds the cases both sides run.
"""

from __future__ import annotations

import json
import re

#: The most mistakes one stop lists, and the most choices one names.
MOST_SAID = 20
MOST_CHOICES = 24
#: The longest value a mistake quotes.
MOST_QUOTED = 60

_TYPES = {"string": "a text", "number": "a number", "integer": "a whole number", "boolean": "true or false",
          "array": "a list", "object": "an object", "null": "null"}
_PLAIN_NAME_RE = re.compile(r"[A-Za-z_][\w-]*")


class DocumentRefused(ValueError):
    """A document that its grammar's rules do not take: a line for each mistake."""


def checker(rules):
    """``checked`` for a node whose document the JSON Schema *rules* is of."""

    def checked(document):
        found = problems_in(document, rules)
        if found:
            raise DocumentRefused("\n".join(found))
        return document

    return checked


def words_of(error, modules) -> str | None:
    """What a node whose document runs shows of *error*, in place of its
    traceback: the message of a document its rules refuse, and of an error
    whose class one of *modules*, the modules its package ships, defines. None
    for an error the package did not foresee, which shows whole."""
    if isinstance(error, DocumentRefused) or type(error).__module__.partition(".")[0] in modules:
        return str(error) or type(error).__name__
    return None


def problems_in(document, rules) -> list[str]:
    """Every mistake the JSON Schema *rules* finds in *document*, each once, in
    the document's order, and those of one place by their keyword: a name that
    is none before one that is missing."""
    try:
        errors = sorted(_validator(rules).iter_errors(document), key=lambda error: str(error.validator))
    except re.error as error:
        return [f"the rules of this document hold a pattern that Python cannot read, {_quoted(str(error.pattern))}: {error.msg}"]
    mistakes = [mistake for error in errors for mistake in _mistakes(error)]
    mistakes.sort(key=lambda mistake: _order(document, mistake[0]))
    found = list(dict.fromkeys(f"{_place(path)}: {words}" for path, words in mistakes))
    return found if len(found) <= MOST_SAID else [*found[:MOST_SAID], f"and {len(found) - MOST_SAID} more"]


# --- What is asked -----------------------------------------------------------------


def _is_json(value) -> bool:
    return value is None or isinstance(value, (bool, int, float, str, list, dict))


def _holds_more(value) -> bool:
    """Whether *value* is, or holds at any depth, a value that is no JSON."""
    if isinstance(value, dict):
        return any(map(_holds_more, value.values()))
    if isinstance(value, list):
        return any(map(_holds_more, value))
    return not _is_json(value)


def _validator(rules):
    """The validator of *rules*, whose every keyword leaves a value that is no
    JSON alone, and those that compare or exclude a whole value one that holds
    such a value. It fetches nothing. The names the whole file has for itself
    are left out: each reference stays in it, and one to all of it, ``#``,
    would be worked through by the draft that ``$schema`` names."""
    from jsonschema import Draft202012Validator as draft
    from jsonschema.exceptions import ValidationError
    from jsonschema.validators import extend
    from referencing import Registry

    def leaving(keyword, ask):
        def asked(validator, wanted, value, schema):
            if not _is_json(value):
                return ()
            if keyword in ("enum", "const", "uniqueItems", "not", "if") and _holds_more(value):
                return ()
            if keyword == "oneOf" and _holds_more(value):
                return draft.VALIDATORS["anyOf"](validator, wanted, value, schema)
            if keyword == "pattern" and isinstance(value, str) and value.endswith("\n"):
                value += "\n"  # Python's ``$`` also stands before the line break that ends a text, and a rule's does not.
            if keyword == "properties" and isinstance(value, dict):
                # A name whose rules are false has no place here, which the draft says of the whole object.
                out = [name for name, fits in wanted.items() if fits is False and name in value]
                left = {name: fits for name, fits in wanted.items() if name not in out}
                return [*(ask(validator, left, value, schema) or ()),
                        *(ValidationError("", validator="false", path=(name,), instance=value[name], schema=False) for name in out)]
            return ask(validator, wanted, value, schema) or ()

        return asked

    own = {name: value for name, value in rules.items() if name not in ("$schema", "$id")}
    return extend(draft, {keyword: leaving(keyword, ask) for keyword, ask in draft.VALIDATORS.items()})(own, registry=Registry())


# --- Its words ---------------------------------------------------------------------


def _place(path) -> str:
    """Where a mistake is, as code reads the document: ``beds[2].crop``."""
    text = ""
    for step in path:
        if isinstance(step, int):
            text += f"[{step}]"
        elif _PLAIN_NAME_RE.fullmatch(step):
            text += f".{step}" if text else step
        else:
            text += f"[{json.dumps(step, ensure_ascii=False)}]"
    return text or "the document"


def _order(document, path) -> tuple:
    """Where the value at *path* stands in *document*, for a sort."""
    order, value = [], document
    for step in path:
        if isinstance(value, dict):
            order.append(list(value).index(step) if step in value else len(value))
            value = value.get(step)
        else:
            order.append(step)
            value = value[step]
    return tuple(order)


def _as_json(value) -> str:
    """*value* as the editor writes it, and what is no JSON in it by its type's name."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=lambda other: type(other).__name__)


def _quoted(value) -> str:
    """*value* as a mistake quotes it: a text in single quotes, any other value
    as JSON writes it, cut when it is long."""
    text = value if isinstance(value, str) else _as_json(value)
    text = text if len(text) <= MOST_QUOTED else f"{text[:MOST_QUOTED]}..."
    return f"'{text}'" if isinstance(value, str) else text


def _listed(values) -> str:
    """*values* in a row, a text without quotes, the first MOST_CHOICES of them."""
    words = [value if isinstance(value, str) else _as_json(value) for value in values]
    more = len(words) - MOST_CHOICES
    return ", ".join(words[:MOST_CHOICES]) + (f" and {more} more" if more > 0 else "")


def _distance(one: str, other: str) -> int:
    """How many letters added, left out or changed make *one* into *other*."""
    row = list(range(len(other) + 1))
    for i, letter in enumerate(one, start=1):
        before, row[0] = row[0], i
        for j, another in enumerate(other, start=1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (letter != another))
    return row[-1]


def _near(word, words) -> str:
    """" Did you mean <one of *words*>?" for the one nearest to *word*, when it
    is near: the same but for its case or a third of its letters, or the only
    one that starts with it. Else nothing."""
    if not isinstance(word, str) or not word or len(word) > MOST_QUOTED:
        return ""
    words, low = [other for other in words if isinstance(other, str)], word.lower()
    found = min(words, key=lambda other: _distance(low, other.lower()), default=None)
    if found is not None and _distance(low, found.lower()) > len(word) // 3:
        starting = [other for other in words if other.lower().startswith(low)]
        found = starting[0] if len(starting) == 1 else None
    return f" Did you mean {found}?" if found is not None else ""


def wrong_choice(value, choices) -> str:
    """What is said of *value* where the rules take one of *choices*."""
    return f"{_quoted(value)} is not one of its choices.{_near(value, choices)} It takes {_listed(choices)}"


def wrong_name(name: str, names) -> str:
    """What is said of *name*, a name of an object that the rules give *names*."""
    names = sorted(names)
    takes = f" It takes {_listed(names)}" if names else ""
    return f"there is no {_quoted(name)} here.{_near(name, names)}{takes}"


def _choices(rules) -> list | None:
    """The values *rules* take when they take some values alone: those of an
    ``enum``, a ``const``, or an ``anyOf`` or ``oneOf`` of such rules."""
    if not isinstance(rules, dict):
        return None
    if "enum" in rules:
        return list(rules["enum"])
    if "const" in rules:
        return [rules["const"]]
    for keyword in ("anyOf", "oneOf"):
        each = [_choices(shape) for shape in rules.get(keyword, ())]
        if each and None not in each:
            return [value for values in each for value in values]
    return None


def _count(value, one: str, many: str) -> str:
    return f"{value} {one if value == 1 else many}"


def _mistakes(error) -> list[tuple[tuple, str]]:
    """``(path, words)`` of each mistake the validator's *error* stands for, in
    Curio's words: one for each name that is missing or that is none, and for
    a value that fits none of several shapes, those of the shape it is nearest
    to."""
    path = tuple(error.absolute_path)
    if error.validator not in ("anyOf", "oneOf"):
        return [(path, words) for words in _words(error)]
    choices = _choices({error.validator: error.validator_value})
    if choices is not None:
        return [(path, wrong_choice(error.instance, choices))]
    shapes: dict[int | None, list] = {}
    for inner in error.context:
        # A shape that is false, which nothing fits, has no place of its own.
        shapes.setdefault(inner.schema_path[0] if inner.schema_path else None, []).append(inner)
    if not shapes:
        return [(path, "it fits more than one of the shapes it can take")]
    # The nearest: one it is the right kind of value for, with the fewest mistakes.
    nearest = min(shapes.items(), key=lambda shape: (shape[0] is None, any(
        inner.validator == "type" and not inner.relative_path for inner in shape[1]), len(shape[1])))[1]
    return [mistake for inner in nearest for mistake in _mistakes(inner)]


def _words(error) -> list[str]:
    """What is wrong where the validator found *error*, a keyword's that takes
    no shapes."""
    keyword, wanted, value, rules = error.validator, error.validator_value, error.instance, error.schema
    if keyword in ("enum", "const"):
        return [wrong_choice(value, _choices(rules))]
    if keyword == "additionalProperties":
        names = list(rules.get("properties", {}))
        patterns = rules.get("patternProperties", {})
        return [wrong_name(name, names) for name in value
                if name not in names and not any(re.search(pattern, name) for pattern in patterns)]
    if keyword == "required":
        # One error for each name that is missing: each says all of them, once.
        return [f"{_quoted(name)} is missing" for name in wanted if name not in value]
    if keyword == "dependentRequired":
        return [f"{_quoted(needed)} is missing, which {_quoted(name)} needs"
                for name, needs in wanted.items() if name in value for needed in needs if needed not in value]
    said = {
        "type": lambda: f"{_quoted(value)} is not " + " or ".join(
            _TYPES[kind] for kind in (wanted if isinstance(wanted, list) else [wanted])),
        "minimum": lambda: f"{_quoted(value)} is below {wanted}, the least it takes",
        "maximum": lambda: f"{_quoted(value)} is above {wanted}, the most it takes",
        "exclusiveMinimum": lambda: f"{_quoted(value)} is not above {wanted}",
        "exclusiveMaximum": lambda: f"{_quoted(value)} is not below {wanted}",
        "multipleOf": lambda: f"{_quoted(value)} is no multiple of {wanted}",
        "minLength": lambda: f"{_quoted(value)} is shorter than {_count(wanted, 'character', 'characters')}",
        "maxLength": lambda: f"{_quoted(value)} is longer than {_count(wanted, 'character', 'characters')}",
        "minItems": lambda: f"it holds {len(value)}, and takes at least {wanted}",
        "maxItems": lambda: f"it holds {len(value)}, and takes at most {wanted}",
        "items": lambda: f"it holds {len(value)}, and takes at most {len(rules.get('prefixItems', ()))}",
        "minProperties": lambda: f"it holds {_count(len(value), 'name', 'names')}, and takes at least {wanted}",
        "maxProperties": lambda: f"it holds {_count(len(value), 'name', 'names')}, and takes at most {wanted}",
        "uniqueItems": lambda: "it holds the same value twice",
        "pattern": lambda: f"{_quoted(value)} is not written as it has to be: {_described(rules, wanted)}",
        "not": lambda: _described(wanted, "it is what the rules leave out"),
    }.get(keyword)
    return [said() if said is not None else "it cannot be here"]


def _described(rules, otherwise: str) -> str:
    """What *rules* say of themselves, else *otherwise*."""
    described = rules.get("description") if isinstance(rules, dict) else None
    return described.strip().rstrip(".") if isinstance(described, str) and described.strip() else otherwise

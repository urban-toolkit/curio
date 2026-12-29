"""A page of tools: what an agent is told of each tool, one section each, by the tool's id.

Curio's own tools have the base entry's ``tools.md``
(``agents/agent.curio.builtin@1/tools.md``, read by ``application/tools.py``),
and a node package that defines tools has a ``tools.md`` of its own, each tool
by its id in the package (``packages/repositories/tools.py`` checks it,
``application/run_tools.py`` reads it for a run). Both have this form:

- ``## <id>``: the tool's section, whose first part is its description;
- ``### Native``: the description a run on native tools gets in its place;
- ``### Parameters``: one ``- <path>: <text>`` line per parameter, by its path
  in the tool's parameters (:func:`paths_of`);
- ``### Messages``: one ``- <message>: <text>`` line per message of Curio's
  the tool says in its own words, by the message's id in ``messages.md``;
- ``## parameters``: the texts of the parameters several of the page's tools
  take, parameter lines alone.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType

from utk_curio.backend.app.agents.domain import agent_text

#: The section of a page with the texts of the parameters several tools take.
SHARED_PARAMETERS = "parameters"
#: The most characters of a description a run on native tools gets (OpenAI's limit).
NATIVE_DESCRIPTION_MAX = 1024

_SUBSECTION_RE = re.compile(r"^### (.+?)[ \t]*$", re.MULTILINE)
_SUBSECTIONS = ("Native", "Parameters", "Messages")
_NAME = r"[A-Za-z][A-Za-z0-9_]*(?:\[\])?"
_PARAMETER_RE = re.compile(rf"^- (?P<name>{_NAME}(?:\.{_NAME})*): (?P<text>\S.*)$")
_MESSAGE_RE = re.compile(r"^- (?P<name>[a-z][a-z0-9-]*(?:\.[a-z0-9-]+)+): (?P<text>\S.*)$")
_NONE: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True)
class ToolText:
    """What a page says of one tool."""

    description: str
    #: What a run on native tools gets in place of the description, or None.
    native_description: str | None
    #: The text of each parameter, by its path in the tool's parameters.
    parameters: Mapping[str, str]
    #: The tool's own words for messages of Curio's, by the message's id.
    messages: Mapping[str, str] = _NONE


@lru_cache(maxsize=64)
def read(text: str, where: str) -> Mapping[str, ToolText]:
    """Every section of the page *text*, by name; *where* names the page in an
    error. Raises ``agent_text.AgentTextError`` when it breaks the form."""
    return MappingProxyType({
        name: _tool_text(name, body, f"{where}, section {name}")
        for name, body in agent_text.split_sections(text, where).items()
    })


def _tool_text(name: str, body: str, where: str) -> ToolText:
    """One section of a page. The section ``parameters`` is parameter lines
    alone."""
    lead, *rest = ("", "Parameters", body) if name == SHARED_PARAMETERS else _SUBSECTION_RE.split(body)
    parts = dict(zip(rest[0::2], rest[1::2]))
    if set(parts) - set(_SUBSECTIONS) or len(parts) != len(rest) // 2:
        raise agent_text.AgentTextError(
            f"{where}: a tool's subsections are {', '.join(_SUBSECTIONS[:-1])} and {_SUBSECTIONS[-1]}, "
            f"each at most once, not {rest[0::2]}"
        )
    return ToolText(
        lead.strip("\n"),
        parts.get("Native", "").strip("\n") or None,
        _lines(parts.get("Parameters", ""), _PARAMETER_RE, "parameter", where),
        _lines(parts.get("Messages", ""), _MESSAGE_RE, "message", where),
    )


def _lines(body: str, form: re.Pattern, what: str, where: str) -> Mapping[str, str]:
    """The ``- <name>: <text>`` lines of *body*, by name, each name once."""
    found: dict[str, str] = {}
    for line in body.splitlines():
        if not line.strip():
            continue
        match = form.match(line)
        if match is None:
            raise agent_text.AgentTextError(f"{where}: {line!r} is no '- <{what}>: <text>' line")
        if match["name"] in found:
            raise agent_text.AgentTextError(f"{where} gives the {what} {match['name']!r} twice")
        found[match["name"]] = match["text"]
    return MappingProxyType(found)


def paths_of(parameters: Mapping[str, dict]) -> frozenset[str]:
    """The path of each parameter of *parameters*, JSON Schemas by name, and
    of each one inside it, as a page names them: ``nodes.ref`` is the ``ref``
    of each entry of ``nodes``, and ``widgets[]`` an entry of ``widgets``."""
    found: set[str] = set()

    def walk(schema: Mapping, path: str) -> None:
        found.add(path)
        if isinstance(schema.get("items"), dict):
            walk(schema["items"], f"{path}[]")
        for name, inner in (schema.get("properties") or {}).items():
            walk(inner, f"{path.removesuffix('[]')}.{name}")

    for name, schema in parameters.items():
        walk(schema, name)
    return frozenset(found)


def described(schema: Mapping, path: str, texts: Mapping[str, str]) -> dict:
    """*schema*, the parameter at *path*, with the text *texts* gives it, and
    each parameter inside it, as its ``description``. A copy."""
    found = dict(schema)
    if isinstance(found.get("items"), dict):
        found["items"] = described(found["items"], f"{path}[]", texts)
    if isinstance(found.get("properties"), dict):
        found["properties"] = {
            name: described(inner, f"{path.removesuffix('[]')}.{name}", texts)
            for name, inner in found["properties"].items()
        }
    if path in texts:
        found["description"] = texts[path]
    return found

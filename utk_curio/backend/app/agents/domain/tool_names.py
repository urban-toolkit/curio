"""A tool's id, and its name on the wire and back: providers allow only letters, digits, ``_`` and ``-`` in a native tool name.

A tool of Curio's is named by a dotted id, as a capability is
(``node.output.read``). A tool a node package defines
(``packages/domain/tools.py``) is named by its package and its own id there,
``<packageId>/<toolId>``, as a node type names a package's template. An
agent's manifest names a package's skill the same way (:func:`of_package`).

Domain rule of the agents package (memo dev/142; re-derived on enh/agent-catalog): cut from
``application/tools.py`` so the test provider, an infrastructure module, can read it without
reaching up into the application layer. It imports nothing of Curio's, so every module that
reads an id takes its form from here.
"""

from __future__ import annotations

import re

# Semantic capability id: two or more dot-separated lowercase segments, e.g.
# 'node.explain', 'dataset.fetch.author', 'package.recommend'. Deliberately
# excludes underscores, slashes, '.txt' and '.md' so a prompt filename can never
# double as a capability id. A tool of Curio's has the same form.
CAPABILITY_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)+$")

#: One segment of a package's id, and a tool's own id in its package: the
#: forms a package's folder and its templates' ids have
#: (``packages/domain/package_id.py``).
_SEGMENT = r"[a-z][a-z0-9-]{0,62}"
#: A package's id.
PACKAGE_ID_RE = re.compile(rf"^{_SEGMENT}(?:\.{_SEGMENT}){{1,5}}$")
#: A tool's id: one of Curio's, or ``<packageId>/<toolId>``.
TOOL_ID_RE = re.compile(
    rf"^(?:[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)+|{_SEGMENT}(?:\.{_SEGMENT}){{1,5}}/{_SEGMENT})$"
)

#: The native name of delegation: one tool whose ``capability`` names what to
#: delegate. It has no dot, so no tool id encodes to it.
DELEGATE_TOOL = "delegate"

#: The most characters a provider takes in a native tool name.
WIRE_NAME_MAX = 64


def wire_name(tool_id: str) -> str:
    """*tool_id* as a native tool name. Providers allow only letters, digits,
    ``_`` and ``-`` in a name, so each ``.`` becomes ``__`` and the ``/`` of a
    package's tool ``___``; a tool id has no ``_``, so :func:`tool_id_of`
    reverses it."""
    return tool_id.replace("/", "___").replace(".", "__")


def tool_id_of(name: object) -> str | None:
    """The tool id a native name encodes, or None when it encodes none."""
    if not isinstance(name, str):
        return None
    tool_id = name.replace("___", "/").replace("__", ".")
    return tool_id if TOOL_ID_RE.match(tool_id) else None


def of_package(named: str) -> tuple[str, str] | None:
    """``(package id, name)`` of a package's tool or skill, as an agent's
    manifest names it, ``<packageId>/<name>``; None for a name of any other
    form, one of Curio's among them."""
    package_id, slash, name = named.partition("/")
    return (package_id, name) if slash and name and PACKAGE_ID_RE.match(package_id) else None

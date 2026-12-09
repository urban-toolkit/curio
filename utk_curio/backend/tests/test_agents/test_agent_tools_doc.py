"""docs/AGENT-TOOLS.md lists every agent tool, one row each: its id, the label
an agent's details window shows, what it does, its kind and the catalog agents
that use it. The rows are held here to the tool registry and the manifests
Curio ships, so a tool added, relabeled or granted to another agent changes
its row in the same change.

The kind is the registry's: a read tool reads, an install tool
(``editors.ACCOUNT_INSTALL_TOOLS``) proposes, and any other mutate tool
changes the dataflow. The agents that use a tool are the catalog agents, the
ones with a chat, whose manifests it is granted to, in the roster's order:
the helpers run only as modes, which have no tools. skill.read is no
manifest's: every chat that lists skills holds it.
"""

from __future__ import annotations

import re
from pathlib import Path

from utk_curio.backend.app.agents.application import editors
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.domain import builtin

REPO_ROOT = Path(__file__).resolve().parents[4]
PAGE = REPO_ROOT / "docs" / "AGENT-TOOLS.md"

#: skill.read's Used by cell.
EVERY_CHAT = "Every agent's chat"

#: The kinds, in the order the table lists them.
KINDS = ("Reads", "Changes", "Proposes")

_ROW = re.compile(r"^\| `([a-z][a-z.]*)` \|")


def _rows() -> list[list[str]]:
    """The tool table's rows, each its cells, in the page's order."""
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in PAGE.read_text(encoding="utf-8").splitlines()
        if _ROW.match(line)
    ]


def _by_id() -> dict[str, list[str]]:
    return {row[0].strip("`"): row for row in _rows()}


def _kind(tool_id: str) -> str:
    if agents_tools.REGISTRY[tool_id].effect == "read":
        return "Reads"
    return "Proposes" if tool_id in editors.ACCOUNT_INSTALL_TOOLS else "Changes"


def _used_by(tool_id: str) -> list[str]:
    if tool_id == agents_tools.SKILL_TOOL:
        return [EVERY_CHAT]
    return [
        manifest.name
        for manifest in builtin.list_builtin_manifests()
        if manifest.catalog is not None and manifest.catalog.listed
        and tool_id in agents_tools.resolve_grants(manifest.tools)
    ]


def test_every_tool_has_one_row_of_five_cells():
    ids = [row[0].strip("`") for row in _rows()]
    assert len(ids) == len(set(ids)), ids
    assert sorted(ids) == sorted(agents_tools.REGISTRY)
    assert [row for row in _rows() if len(row) != 5] == []


def test_each_row_has_the_label_an_agents_details_show():
    rows = _by_id()
    wrong = {
        tool_id: (rows[tool_id][1], contract.label)
        for tool_id, contract in agents_tools.REGISTRY.items()
        if tool_id in rows and rows[tool_id][1] != contract.label
    }
    assert wrong == {}


def test_each_row_has_its_kind_and_the_table_lists_reads_then_changes_then_proposals():
    rows = _by_id()
    wrong = {
        tool_id: (row[3], _kind(tool_id))
        for tool_id, row in rows.items()
        if tool_id in agents_tools.REGISTRY and row[3] != _kind(tool_id)
    }
    assert wrong == {}
    kinds = [row[3] for row in _rows()]
    assert all(kind in KINDS for kind in kinds), kinds
    assert kinds == sorted(kinds, key=KINDS.index)


def test_each_row_names_the_catalog_agents_granted_it():
    rows = _by_id()
    wrong = {
        tool_id: (row[4], _used_by(tool_id))
        for tool_id, row in rows.items()
        if tool_id in agents_tools.REGISTRY and row[4].split(", ") != _used_by(tool_id)
    }
    assert wrong == {}


def test_no_manifest_names_skill_read():
    """skill.read's row says every chat holds it, which stays true only while
    it is granted by a chat's skills and never by a manifest."""
    named = [
        manifest.agent_id
        for manifest in builtin.list_builtin_manifests()
        if any(requirement.id == agents_tools.SKILL_TOOL for requirement in manifest.tools)
    ]
    assert named == []

"""Every agent tool as docs/AGENT-TOOLS.md lists it, held to the code.

``AGENT_TOOLS`` is the page's table without its "What it does" column: each
tool's id, the label an agent's details window shows, its kind and the catalog
agents that use it, in the page's order. The tests here hold it to the tool
registry and the manifests Curio ships, and Jest's ``agentToolsDocs.test.ts``
holds the page's table to it (the unit tests' image ships no guides). So a
tool added, relabeled or granted to another agent fails here until this list
says so, and there until the page does.

The kind is the registry's: a read tool reads, an install tool
(``editors.ACCOUNT_INSTALL_TOOLS``) proposes, and any other mutate tool
changes the dataflow. The agents that use a tool are the catalog agents, the
ones with a chat, whose manifests it is granted to, in the roster's order:
the helpers run only as modes, which have no tools. skill.read is no
manifest's: every chat that lists skills holds it.
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import editors
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.domain import builtin

#: skill.read's Used by.
EVERY_CHAT = "Every agent's chat"
#: The Used by of a tool no catalog agent is granted: only an imported
#: agent's manifest can name it.
NO_CATALOG_AGENT = "An agent you import that asks for it"

#: The kinds, in the order the page lists them.
KINDS = ("Reads", "Changes", "Proposes")

#: (id, label, kind, used by), one line each, as the page's table has them.
AGENT_TOOLS = (
    ("dataflow.read", "Read the dataflow", "Reads", "Researcher, Node Builder, Dataset Finder, Dataflow Builder, Evaluator, View Analyst, Network Fixer"),
    ("node.read", "Read a node", "Reads", "Researcher, Node Builder, Dataflow Builder, Evaluator, View Analyst, Network Fixer"),
    ("node.runtime.read", "Read a node's last run", "Reads", "Researcher, Node Builder, Dataflow Builder, Evaluator, View Analyst, Network Fixer"),
    ("node.history.read", "Read a node's history", "Reads", "Node Builder, Dataflow Builder"),
    ("dashboard.read", "Read the dashboard", "Reads", "Evaluator, View Analyst"),
    ("dashboard.try", "Try the dashboard's controls", "Reads", "Evaluator, View Analyst"),
    ("node.output.read", "Read a node's output", "Reads", "Evaluator, View Analyst, Network Fixer"),
    ("view.picture", "See a chart or map", "Reads", "Evaluator, View Analyst, Network Fixer"),
    ("node.output.picture", "See an image a node made", "Reads", "Evaluator, View Analyst"),
    ("dataflow.try", "Try other values", "Reads", "Evaluator"),
    ("node.check", "Check a node's output", "Reads", "Evaluator"),
    ("network.check", "Check a network of lines", "Reads", "Network Fixer"),
    ("catalog.search", "Search the Data Catalog", "Reads", "Node Builder, Dataset Finder"),
    ("models.search", "Search the Model Catalog", "Reads", "Node Builder"),
    ("scenarios.search", "Search the Scenario Catalog", "Reads", "Dataflow Builder"),
    ("packages.catalog", "Search the Node Catalog", "Reads", "Node Builder"),
    ("packages.resolve", "Check a package's dependencies and permissions", "Reads", "Node Builder"),
    ("examples.read", "Read worked examples", "Reads", "Dataflow Builder"),
    ("skill.read", "Read a skill", "Reads", "Every agent's chat"),
    ("web.search", "Search the web", "Reads", "Researcher"),
    ("web.fetch", "Read a web page", "Reads", "Researcher"),
    ("discovery.sources", "List the data portals", "Reads", "Dataset Finder"),
    ("discovery.search", "Search the data portals", "Reads", "Dataset Finder"),
    ("dashboard.write", "Change the dashboard", "Changes", "View Analyst"),
    ("view.select", "Select in a chart or map", "Changes", "View Analyst, Network Fixer"),
    ("network.fix", "Fix a network of lines", "Changes", "Network Fixer"),
    ("node.content.write", "Write a node's content", "Changes", "Node Builder"),
    ("node.settings.write", "Change a node's settings", "Changes", "Node Builder, Dataflow Builder"),
    ("node.create", "Add a node", "Changes", "Researcher, Node Builder, Dataflow Builder"),
    ("dataflow.plan.write", "Write a plan", "Changes", "Dataflow Builder"),
    ("scenario.duplicate", "Duplicate a scenario", "Changes", "Dataflow Builder"),
    ("dataset.install", "Propose adding a dataset", "Proposes", "Dataset Finder"),
    ("package.install", "Propose a package install", "Proposes", "Researcher, Node Builder"),
    ("package.draft.apply", "Propose a package draft", "Proposes", "Researcher, Node Builder, Dataflow Builder"),
    ("discovery.acquire", "Propose a download or an endpoint", "Proposes", "Dataset Finder"),
)


def _kind(tool_id: str) -> str:
    if agents_tools.REGISTRY[tool_id].effect == "read":
        return "Reads"
    return "Proposes" if tool_id in editors.ACCOUNT_INSTALL_TOOLS else "Changes"


def _used_by(tool_id: str) -> str:
    if tool_id == agents_tools.SKILL_TOOL:
        return EVERY_CHAT
    return ", ".join(
        manifest.name
        for manifest in builtin.list_builtin_manifests()
        if manifest.catalog is not None and manifest.catalog.listed
        and tool_id in agents_tools.resolve_grants(manifest.tools)
    ) or NO_CATALOG_AGENT


def test_every_tool_is_listed_once():
    ids = [tool_id for tool_id, _label, _kind_, _used in AGENT_TOOLS]
    assert len(ids) == len(set(ids)), ids
    assert sorted(ids) == sorted(agents_tools.REGISTRY)


def test_each_tool_has_the_label_an_agents_details_show():
    wrong = {
        tool_id: (label, agents_tools.REGISTRY[tool_id].label)
        for tool_id, label, _kind_, _used in AGENT_TOOLS
        if tool_id in agents_tools.REGISTRY and label != agents_tools.REGISTRY[tool_id].label
    }
    assert wrong == {}


def test_each_tool_has_its_kind_and_the_list_runs_reads_then_changes_then_proposals():
    wrong = {
        tool_id: (kind, _kind(tool_id))
        for tool_id, _label, kind, _used in AGENT_TOOLS
        if tool_id in agents_tools.REGISTRY and kind != _kind(tool_id)
    }
    assert wrong == {}
    kinds = [kind for _id, _label, kind, _used in AGENT_TOOLS]
    assert all(kind in KINDS for kind in kinds), kinds
    assert kinds == sorted(kinds, key=KINDS.index)


def test_each_tool_names_the_catalog_agents_granted_it():
    wrong = {
        tool_id: (used, _used_by(tool_id))
        for tool_id, _label, _kind_, used in AGENT_TOOLS
        if tool_id in agents_tools.REGISTRY and used != _used_by(tool_id)
    }
    assert wrong == {}


def test_no_manifest_names_skill_read():
    """skill.read's Used by says every chat holds it, which stays true only
    while it is granted by a chat's skills and never by a manifest."""
    named = [
        manifest.agent_id
        for manifest in builtin.list_builtin_manifests()
        if any(requirement.id == agents_tools.SKILL_TOOL for requirement in manifest.tools)
    ]
    assert named == []

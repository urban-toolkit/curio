"""The tools a run may call, Curio's own and those of node packages, as one map of contracts.

A chat run is granted, told of, offered and answered by the contracts of one
map (``tools.Contracts``), by id: Curio's own (``tools.REGISTRY``), and one for
each tool of a package the run holds (``tools.PackageTool``), named
``<packageId>/<toolId>``. So what lists a run's tools, offers them, parses a
call or runs one asks the map, wherever a tool comes from.

Who holds a package's tool:

- **Reads.** Every agent on a dataflow that uses the package holds its tools
  that read, from the copy the package's nodes run from
  (``packages.dataflow_tools``).
- **Changes.** An agent that changes dataflows (:func:`changes_dataflows`)
  holds the package's tools that change, too.
- **Named tools.** An agent whose manifest names a package's tool holds it in
  every dataflow, from the package as it ships with Curio
  (``packages.shipped_tools``).
- **For an editor** the owner invited, a run holds the tools of the packages
  she added to the dataflow, as it holds their skills
  (``askers.holds_package``).

An id is one entry of the map. The tool an agent's manifest names is the
shipped package's, whatever copy of it the dataflow uses, so the agent does the
same in every dataflow.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import network_fixes, networks, tool_names
from utk_curio.backend.app.packages import service as packages_services

log = logging.getLogger(__name__)

#: The key of a run's loop context that holds its map.
CONTRACTS = "contracts"
#: Curio's tool that selects the rows other tools list.
SELECT = "view.select"


def _contracts(packages: Iterable[packages_services.PackageTools]) -> dict[str, tools.PackageTool]:
    """The contract of each tool of *packages*, by its id."""
    found: dict[str, tools.PackageTool] = {}
    for package in packages:
        for tool in package.tools:
            tool_id = f"{package.manifest.package_id}/{tool.tool_id}"
            found[tool_id] = tools.PackageTool(
                id=tool_id, contract_version=package.manifest.version, label=tool.label,
                effect="mutate" if tool.changes else "read", tool=tool, package=package,
            )
    return found


def named_by(manifest) -> dict[str, tools.PackageTool]:
    """The tools of packages the agent *manifest* defines names, by id, each
    from the package as it ships with Curio. One that no shipped package
    defines is left out: the agent's runs go without it."""
    named = [req.id for req in getattr(manifest, "tools", None) or ()]
    packages = dict.fromkeys(ref[0] for ref in map(tool_names.of_package, named) if ref is not None)
    held = _contracts(filter(None, map(packages_services.shipped_tools, packages)))
    return {tool_id: held[tool_id] for tool_id in named if tool_id in held}


def held_by_agent(manifest) -> tools.Contracts:
    """The contracts an agent's own manifest can be granted: Curio's, and
    those of the packages' tools it names (:func:`named_by`)."""
    return {**tools.REGISTRY, **named_by(manifest)}


def changes_dataflows(manifest, held: tools.Contracts | None = None) -> bool:
    """Whether the agent *manifest* defines changes dataflows: its manifest
    names a tool, of Curio's or of a package, that lands a change (*held*, else
    :func:`held_by_agent`). A tool that proposes an install changes no
    dataflow."""
    held = held_by_agent(manifest) if held is None else held
    return any(held[tool_id].lands for tool_id in tools.resolve_grants(getattr(manifest, "tools", None) or (), held))


def shipped(tool_id: str) -> tools.ToolContract | None:
    """The contract of the tool *tool_id* where no run holds one: Curio's own,
    or a package's as the package ships with Curio. None for any other."""
    ref = tool_names.of_package(tool_id)
    if ref is None:
        return tools.REGISTRY.get(tool_id)
    package = packages_services.shipped_tools(ref[0])
    return _contracts([package]).get(tool_id) if package is not None else None


def for_chat(user_key: str, project_id: str, manifest, spec, *, asker=None) -> tuple[tools.Contracts, list[str]]:
    """The map of a chat run of the agent *manifest* defines, on the dataflow
    *spec*, *project_id*, which *user_key* stores, for *asker*, else the
    request's account; and the ids the run is granted: its manifest's tools in
    their order, then the reads of the dataflow's packages, then their changes
    when the agent changes dataflows."""
    own = held_by_agent(manifest)
    holds = agents_askers.holds_package(user_key, project_id, asker)
    used = _contracts(
        package for package in packages_services.dataflow_tools(user_key, spec) if holds(package.manifest.dir_name)
    )
    granted = tools.resolve_grants(getattr(manifest, "tools", None) or (), own)
    effects = ("read", "mutate") if changes_dataflows(manifest, own) else ("read",)
    granted += [tool_id for effect in effects for tool_id, contract in used.items()
                if contract.effect == effect and tool_id not in granted]
    held = {**used, **own}
    listing = [held[tool_id] for tool_id in granted if _lists_rows_of_lines(held[tool_id])]
    if listing:
        held[SELECT] = tools.selecting_the_rows_of(held[SELECT], listing, checks=networks.TOOL in granted)
    return held, granted


def _lists_rows_of_lines(contract: tools.ToolContract) -> bool:
    """Whether *contract* is that of a package's tool that lists rows of the
    lines a map draws, which ``view.select`` selects (``problems.tool``)."""
    return isinstance(contract, tools.PackageTool) and contract.tool.takes == "lines" and contract.tool.rows is not None


# --- A run's map, where its calls are read and run ----------------------------------


def of_run(loop_ctx: Mapping) -> tools.Contracts:
    """The map of the run whose loop context is *loop_ctx*: Curio's own
    contracts for a run that was handed none."""
    held = loop_ctx.get(CONTRACTS)
    return tools.REGISTRY if held is None else held


def mutating(loop_ctx: Mapping) -> frozenset[str]:
    """The ids of the run's map whose call changes the dataflow or proposes an
    install, a package's change among them."""
    return frozenset(tool_id for tool_id, contract in of_run(loop_ctx).items() if contract.effect == "mutate")


def changes_lines(loop_ctx: Mapping) -> bool:
    """Whether the run is granted a tool that changes the lines a map draws:
    ``network.fix``, or a package's change on lines, which may also select."""
    held = of_run(loop_ctx)
    return any(tool_id == network_fixes.TOOL or (
        isinstance(contract := held.get(tool_id), tools.PackageTool) and contract.lands and contract.tool.takes == "lines")
        for tool_id in loop_ctx.get("granted") or ())
